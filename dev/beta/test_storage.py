"""Only disposable lab directories, never the user's registered test runs."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import storage, weekly
else:
    import storage
    import weekly

lab = storage.lab


class StorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        lab.initialize(self.root)
        self.sources = self.root / "sources.json"
        lab.json_write(self.sources, {"prepared": "2026-01-01T00:00:00Z"})
        self.side = "windows" if os.name == "nt" else "ssh"
        outcome = storage.begin(self.root, "test", self.side, self.sources)
        self.token = outcome["cleanup_token"]
        self.report = Path(outcome["report"])
        self.work = Path(outcome["work"])
        self.payload = self.work / "scratch"
        self.payload.write_bytes(b"sample")
        self.preflight = self.root / "preflight.json"
        self.approval = {"status": "READY_FOR_CLEANUP", "sourcesDigest": lab.digest(self.sources), "issues": {},
                         "storage": {"test": json.loads((self.report / "before.json").read_text(encoding="utf-8"))}}
        lab.json_write(self.preflight, self.approval)

    def finish(self, **kwargs):
        return storage.finish(self.root, "test", self.preflight, **kwargs)

    @unittest.skipUnless(os.name == "nt", "Windows MAX_PATH")
    def test_extended_names_preserve_unc_share_and_existing_prefix(self):
        for plain, extended in [(r"\\host\share\目录", r"\\?\UNC\host\share\目录"),
                                (r"C:\work", r"\\?\C:\work")]:
            self.assertEqual(lab.traversal_path(Path(plain)), Path(extended))
            self.assertEqual(lab.traversal_path(Path(extended)), Path(extended))

    @unittest.skipUnless(os.name == "nt", "Windows MAX_PATH")
    def test_deep_plugin_tree_is_counted_and_reclaimed_without_changing_run_identity(self):
        # Build the fixture even when Windows long paths are disabled.
        plugin = self.work / "plugins"
        extended = Path("\\\\?\\" + str(plugin))
        self.addCleanup(shutil.rmtree, extended, ignore_errors=True)
        deep = extended.joinpath(*(["工具模板-connector-preview"] * 12))
        deep.mkdir(parents=True)
        file = deep / "connector-preview-session.mjs"
        self.assertGreater(len(str(file)), 300)
        file.write_bytes(b"export default 123")
        other = storage.begin(self.root, "other", self.side, self.sources)
        run = self.work.parent
        preview = self.finish(stopped=True)
        self.assertEqual(preview["path"], str(run))
        self.assertEqual(preview["bytes"], (run / "run.json").stat().st_size + 6 + file.stat().st_size)
        self.assertEqual(lab.directory_usage(run), {"logical_bytes": preview["bytes"], "skipped": 0})
        receipt = self.finish(stopped=True, apply=True)
        self.assertEqual(receipt["logicalBytes"], preview["bytes"])
        self.assertFalse(run.exists())
        self.assertTrue(Path(other["work"]).exists())

    def abort(self, **kwargs):
        return storage.abort(self.root, "test", **{"token": self.token, "stopped": True,
                                                  "reason": "CI job interrupted", **kwargs})

    def test_abort_preview_then_reclaim_only_this_id_and_never_pass_beta(self):
        other = storage.begin(self.root, "other", self.side, self.sources)
        lab.json_write(self.preflight, {"status": "INCOMPLETE"})
        run = self.work.parent
        row = json.loads((run / "run.json").read_text(encoding="utf-8"))
        self.assertIn("lease_digest", row)
        self.assertNotIn(self.token, json.dumps(row))
        self.assertNotIn("lease_digest", row["storage"])
        self.assertFalse(self.abort()["applied"])
        self.assertTrue(self.payload.exists())
        self.assertFalse((self.report / "abort.json").exists())
        result = self.abort(apply=True)
        self.assertEqual(result["status"], "ABORTED")
        self.assertEqual(result["reason"], "CI job interrupted")
        self.assertGreaterEqual(result["logicalBytes"], 6)
        self.assertFalse(run.exists())
        self.assertTrue(Path(other["work"]).exists())
        self.assertTrue(self.sources.exists())
        self.assertFalse((self.report / "storage.json").exists())
        self.assertEqual(weekly.read(self.report / "abort.json"), result)
        for entry in self.report.iterdir():
            self.assertNotIn(self.token, entry.read_text(encoding="utf-8"))

        # Even a renamed abort receipt fails the real weekly evidence gate.
        evidence = self.root / "storage" / "test"
        evidence.mkdir(parents=True)
        lab.json_write(evidence / "before.json", row["storage"])
        lab.json_write(evidence / "storage.json", result)
        for cell in weekly.CELLS:
            (self.root / cell).mkdir()
            lab.json_write(self.root / cell / "registry.json", {"startedAt": storage.now()})
        with self.assertRaisesRegex(ValueError, "Invalid cleanup receipt"):
            weekly.audit_storage(self.root, {"prepared": row["storage"]["startedAt"]}, lab.digest(self.sources), False)

    def test_abort_requires_matching_token_confirmation_reason_and_independent_registration(self):
        other = storage.begin(self.root, "other", self.side, self.sources)
        for options in ({"token": None}, {"token": ""}, {"token": other["cleanup_token"]},
                        {"stopped": False}, {"reason": "  "}, {"reason": self.token}):
            with self.assertRaises(ValueError):
                self.abort(apply=True, **options)
        before = self.report / "before.json"
        lab.json_write(before, weekly.read(Path(other["report"]) / "before.json"))
        with self.assertRaisesRegex(ValueError, "registration"):
            self.abort(apply=True)
        before.unlink()
        with self.assertRaisesRegex(ValueError, "registration"):
            self.abort(apply=True)
        self.assertTrue(self.payload.exists())
        self.assertFalse((self.report / "abort.json").exists())

    def test_legacy_registration_only_supports_normal_preflight(self):
        manifest = self.work.parent / "run.json"
        row = weekly.read(manifest)
        del row["lease_digest"]
        del row["work_identity"]
        lab.json_write(manifest, row)
        with self.assertRaises(ValueError):
            self.abort(apply=True)
        self.assertTrue(self.payload.exists())
        self.assertEqual(self.finish(stopped=True, apply=True)["status"], "RECLAIMED")

    def test_both_paths_recheck_work_identity_and_host_references(self):
        self.abort()
        other = Path(storage.begin(self.root, "other", self.side, self.sources)["work"])
        host = self.root / "hosts" / "retained"
        host.mkdir()
        lab.json_write(host / "launch.json", {"schemaVersion": 1, "site": str(self.work / "site")})
        with self.assertRaisesRegex(ValueError, "host"):
            self.abort(apply=True)
        with self.assertRaisesRegex(ValueError, "host"):
            self.finish(stopped=True, apply=True)
        (host / "launch.json").unlink()
        temporary = self.root / "swap"
        self.work.rename(temporary)
        other.rename(self.work)
        temporary.rename(other)
        with self.assertRaisesRegex(ValueError, "replaced"):
            self.abort(apply=True)
        with self.assertRaisesRegex(ValueError, "replaced"):
            self.finish(stopped=True, apply=True)
        self.assertTrue(self.work.exists())
        self.assertEqual((other / "scratch").read_bytes(), b"sample")

    def test_abort_rechecks_ownership_and_pin_after_preview(self):
        self.abort()
        with lab.registry_lock(self.root), self.assertRaisesRegex(ValueError, "registry"):
            self.abort(apply=True)
        manifest = self.work.parent / "run.json"
        row = weekly.read(manifest)
        for changes in ({"pinned": True}, {"pid": os.getpid()}, {"status": "running"},
                        {"purpose": "workflow-acceptance"}, {"owner_id": "foreign"},
                        {"work_identity": None}, {"storage": None}):
            lab.json_write(manifest, {**row, **changes})
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.abort(apply=True)
        lab.json_write(manifest, row)
        (self.work.parent / "unexpected").mkdir()
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            self.abort(apply=True)
        self.assertTrue(self.payload.exists())
        self.assertFalse((self.report / "abort.json").exists())

    def test_abort_cli_env_or_explicit_token_and_default_preview(self):
        argv = ["storage.py", "--root", str(self.root), "--id", "test", "abort",
                "--reason", "interrupted", "--stopped"]
        with patch.object(os, "environ", {**os.environ, "FACTUM_RUN_TOKEN": self.token}), patch.object(storage.sys, "argv", argv), \
                redirect_stdout(StringIO()) as out:
            storage.main()
        self.assertFalse(json.loads(out.getvalue())["applied"])
        with patch.object(os, "environ", {**os.environ, "FACTUM_RUN_TOKEN": self.token}), \
                patch.object(storage.sys, "argv", [*argv, "--app"]), \
                redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            storage.main()
        self.assertEqual(error.exception.code, 2)
        self.assertTrue(self.payload.exists())
        with patch.object(os, "environ", {**os.environ, "FACTUM_RUN_TOKEN": "wrong"}), \
                patch.object(storage.sys, "argv", [*argv, "--token", self.token, "--apply"]), \
                redirect_stdout(StringIO()) as out:
            storage.main()
        self.assertNotIn(self.token, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["status"], "ABORTED")

    def test_preview_then_delete_only_registered_run_and_keep_evidence(self):
        self.assertFalse(self.finish(stopped=True)["applied"])
        self.assertTrue(self.payload.is_file())
        self.assertFalse((self.report / "storage.json").exists())
        result = self.finish(stopped=True, apply=True)
        self.assertFalse(self.work.parent.exists())
        self.assertEqual(result["status"], "RECLAIMED")
        self.assertGreaterEqual(result["logicalBytes"], 6)
        self.assertTrue(all((self.report / name).exists() for name in ("before.json", "storage.json")))
        self.assertTrue(self.sources.exists())
        with self.assertRaises(ValueError):
            storage.begin(self.root, "test", self.side, self.sources)

    def test_another_agent_cannot_use_even_a_valid_preflight_or_abort_token(self):
        with patch.object(lab, "current_agent", return_value="owner"):
            created = storage.begin(self.root, "parallel", self.side, self.sources)
        record = weekly.read(Path(created["report"]) / "before.json")
        lab.json_write(self.preflight, {**self.approval, "storage": {"parallel": record}})
        with patch.object(lab, "current_agent", return_value="other"):
            with self.assertRaisesRegex(ValueError, "different agent"):
                storage.finish(self.root, "parallel", self.preflight, True, apply=True)
            with self.assertRaisesRegex(ValueError, "different agent"):
                storage.abort(self.root, "parallel", created["cleanup_token"], True, "cancelled", apply=True)
        self.assertTrue(Path(created["work"]).is_dir())
        with patch.object(lab, "current_agent", return_value="owner"):
            receipt = storage.finish(self.root, "parallel", self.preflight, True, apply=True)
        self.assertEqual(receipt["status"], "RECLAIMED")
        self.assertEqual(self.payload.read_bytes(), b"sample")

    def test_no_generic_clean_or_reuse_of_old_directories(self):
        with self.assertRaises(ValueError):
            lab.clean(self.root, "test", True)
        with self.assertRaises(ValueError):
            self.finish(stopped=False, apply=True)
        (self.root / "runs/other").mkdir()
        with self.assertRaises(ValueError):
            storage.begin(self.root, "other", self.side, self.sources)
        with self.assertRaises(ValueError):
            storage.begin(self.root, "../work", self.side, self.sources)
        self.assertTrue(self.payload.exists())

    def test_failed_or_unrelated_preflight_retains_state(self):
        for patch in ({"status": "INCOMPLETE"}, {"sourcesDigest": "wrong"}, {"storage": {}},
                      {"issues": {"cell": "blocked"}}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                lab.json_write(self.preflight, {**self.approval, **patch})
                self.finish(stopped=True, apply=True)
        self.assertTrue(self.payload.exists())

    def test_never_remove_pinned_active_foreign_or_shared_data(self):
        run, _, row = lab.read_run(self.root, lab.load_lab(self.root), "test")
        for patch in ({"pinned": True}, {"pid": os.getpid()}, {"status": "running"},
                      {"purpose": "workflow-acceptance"}, {"owner_id": "foreign"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                lab.json_write(run / "run.json", {**row, **patch})
                self.finish(stopped=True, apply=True)
        lab.json_write(run / "run.json", row)
        data = lab.load_lab(self.root)
        data["resources"]["shared"] = {"site": str(self.work)}
        lab.json_write(self.root / "lab.json", data)
        with self.assertRaisesRegex(ValueError, "resource"):
            self.finish(stopped=True, apply=True)
        with self.assertRaisesRegex(ValueError, "resource"):
            self.abort(apply=True)
        self.assertTrue(self.payload.exists())

    def test_link_blocks_cleanup(self):
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(self.report), str(self.work / "linked"))
        else:
            (self.work / "linked").symlink_to(self.report, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Linked"):
            self.finish(stopped=True, apply=True)
        with self.assertRaisesRegex(ValueError, "Linked"):
            self.abort(apply=True)
        self.assertTrue(self.payload.exists())

    def test_linux_same_volume_mount_with_escaped_name(self):
        with patch.object(storage.sys, "platform", "linux"), patch.object(
                Path, "read_bytes", return_value=rb"1 2 8:1 /other /tmp/my\040run/work/bind rw - ext4 /dev/test rw"):
            with self.assertRaisesRegex(ValueError, "Mount inside run"):
                storage.check_mounts(Path("/tmp/my run"))
            storage.check_mounts(Path("/tmp/my"))

    @unittest.skipUnless(os.name == "posix", "Linux npm links")
    def test_only_internal_npm_launcher_links(self):
        commands = self.work / "bin"
        commands.mkdir()
        (commands / "knowledge").symlink_to("../scratch")
        outside = commands / "foreign"
        outside.symlink_to(os.path.relpath(self.sources, commands))
        with self.assertRaisesRegex(ValueError, "Linked"):
            self.finish(stopped=True, apply=True)
        outside.unlink()
        self.finish(stopped=True, apply=True)
        self.assertTrue(self.sources.is_file())
        self.assertFalse(self.work.exists())


if __name__ == "__main__":
    unittest.main()
