"""Only disposable lab directories, never the user's registered test runs."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import storage
else:
    import storage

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
        self.assertTrue(self.payload.exists())

    def test_link_blocks_cleanup(self):
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(self.report), str(self.work / "linked"))
        else:
            (self.work / "linked").symlink_to(self.report, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "Linked"):
            self.finish(stopped=True, apply=True)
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
