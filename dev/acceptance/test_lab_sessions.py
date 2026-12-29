"""Exercise cleanup in a dedicated registry with multiple independent users."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lab


class SessionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "lab"
        self.data = lab.initialize(self.root)

    def start(self, name="sample", pin=False):
        session = lab.begin_session(self.root, name, pin)
        Path(session["work"], "scratch").write_text("test")
        Path(session["report"], "answer.txt").write_text("evidence")
        return session

    def finish(self, session, **kwargs):
        settings = dict(stopped=True, evidence="answer.txt", token=session["cleanup_token"],
                        purpose="manual", apply=True)
        return lab.finish_session(self.root, session["run_id"], **{**settings, **kwargs})

    def test_parallel_claim_and_release(self):
        barrier = threading.Barrier(4)

        def start(name):
            barrier.wait(timeout=10)
            try:
                return self.start(name)
            except ValueError as exc:
                self.assertIn("new run ID", str(exc))

        with ThreadPoolExecutor(4) as pool:
            sessions = list(filter(None, pool.map(start, ["a", "a", "b", "c"])))
            self.assertEqual(len(sessions), 3)
            a, b, c = sessions
            with self.assertRaises(ValueError):
                self.finish(b, token=a["cleanup_token"])
            results = list(pool.map(self.finish, [a, b]))
        self.assertEqual([item["run_id"] for item in results], ["a", "b"])
        self.assertEqual(Path(c["work"], "scratch").read_text(), "test")
        self.assertFalse((self.root / ".lab.lock").exists())
        with self.assertRaises(ValueError):
            self.start("a")  # Archived evidence reserves a used ID.

    def test_confirmation_evidence_and_pin_are_independent(self):
        row = self.start(pin=True)
        work, report = Path(row["work"]), Path(row["report"])
        original = (work.parent / "run.json").read_bytes()
        token = row["cleanup_token"]
        for kwargs in [dict(token=""), dict(token=None), dict(stopped=False), dict(evidence=None),
                       dict(evidence="environment.json"), dict(evidence="missing"), dict(reason="both"),
                       dict(evidence=work / "scratch"), dict(evidence=None, reason=token)]:
            with self.assertRaises(ValueError):
                self.finish(row, release_pin=True, **kwargs)
        self.assertFalse(self.finish(row, release_pin=True, apply=False)["applied"])
        self.assertEqual((work.parent / "run.json").read_bytes(), original)
        self.assertFalse((report / "cleanup.json").exists())
        with self.assertRaises(ValueError):
            self.finish(row)
        with self.assertRaises(ValueError):
            lab.pin_run(self.root, "sample", True, "wrong")
        lab.pin_run(self.root, "sample", False, token)
        with self.assertRaises(ValueError):
            self.finish(row, release_pin=True)
        lab.pin_run(self.root, "sample", True, token)
        with self.assertRaises(ValueError):
            lab.clean(self.root, "sample", True)
        self.finish(row)
        self.assertFalse(work.parent.exists())
        receipt = json.loads((report / "cleanup.json").read_text())
        self.assertEqual(receipt["sha256"], lab.digest(report / "answer.txt"))
        self.assertNotIn(token.encode(), original)
        for item in report.iterdir():
            self.assertNotIn(token, item.read_text())

    def test_registered_host_uses_stopped_run(self):
        row = self.start()
        host = self.root / "hosts" / "cold"
        host.mkdir()
        for pinned in (False, True):
            lab.json_write(host / "launch.json", {"schemaVersion": 1, "pinned": pinned,
                           "site": str(Path(row["work"], "app"))})
            with self.assertRaisesRegex(ValueError, "host"):
                self.finish(row)
        self.assertTrue(Path(row["work"], "scratch").is_file())

    def test_swapped_work_and_linked_checkout_are_rejected(self):
        first, second = self.start("one"), self.start("two")
        a, b = Path(first["work"]), Path(second["work"])
        a.rename(a.with_name("old"))
        b.rename(a)
        a.with_name("old").rename(b)
        for row in (first, second):
            with self.assertRaisesRegex(ValueError, "replaced"):
                self.finish(row)
        other = self.start()
        Path(other["work"], ".git").write_text("gitdir: /shared/.git")
        with self.assertRaisesRegex(ValueError, "worktrees"):
            self.finish(other)

    def test_cleanup_failure_retains_registration_for_retry(self):
        row = self.start()
        registration = Path(row["work"]).parent / "run.json"
        original = registration.read_bytes()
        with patch.object(lab.shutil, "rmtree", side_effect=PermissionError("busy")) as remove:
            with self.assertRaises(PermissionError):
                self.finish(row)
            self.assertTrue(Path(row["work"]).samefile(remove.call_args.args[0]))
        self.assertEqual(registration.read_bytes(), original)
        self.assertFalse(Path(row["report"], "cleanup.json").exists())
        self.assertEqual(self.finish(row, evidence=None, reason="cancelled")["outcome"], "abandoned")

    def test_cli_owner_separation_and_status(self):
        def invoke(agent, *args, token=""):
            return subprocess.run([sys.executable, "-B", lab.__file__, "--root", self.root, *args],
                                  capture_output=True, text=True, timeout=20,
                                  env={**os.environ, "FACTUM_AGENT_ID": agent, "FACTUM_RUN_TOKEN": token})
        start = invoke("a", "begin")
        self.assertEqual(start.returncode, 0, start.stderr)
        session = json.loads(start.stdout)
        token = session["cleanup_token"]
        with patch.object(os, "environ", {**os.environ, "FACTUM_RUN_TOKEN": token}):
            self.assertNotIn("FACTUM_RUN_TOKEN", lab.python_environment())
        args = ("finish", "--run", session["run_id"], "--stopped", "--reason", "cancelled")
        self.assertEqual(invoke("b", *args, "--apply", token=token).returncode, 2)
        self.assertEqual(invoke("a", *args, "--app", token=token).returncode, 2)
        self.assertNotIn(token, invoke("b", "status").stdout)
        self.assertFalse(json.loads(invoke("a", *args, token=token).stdout)["applied"])
        self.assertTrue(json.loads(invoke("a", *args, "--apply", token=token).stdout)["applied"])

    def test_old_interrupted_or_malformed_runs_only_reported(self):
        live = self.start("live")
        for name, state in [("old", "failed"), ("unknown", "running"), ("bad", [])]:
            row = self.start(name)
            path = Path(row["work"]).parent / "run.json"
            original = json.loads(path.read_text())
            lab.json_write(path, {**original, "created_at": "2020-01-01T00:00:00Z",
                                  "status": state, "resource_id": None})
        (self.root / "runs" / "historical").write_bytes(b"archive")
        with patch.object(lab, "directory_usage", side_effect=AssertionError("unexpected disk scan")):
            result = lab.status(self.root)
        self.assertEqual(result["retention"]["check_interrupted"], ["unknown"])
        self.assertEqual(result["retention"]["review_only"], ["old", "unknown"])
        self.assertEqual(result["unmanaged_run_entries"], 2)
        result = lab.status(self.root, usage=True)
        self.assertGreater(result["usage"]["runs_logical_bytes"]["unmanaged"], 7)
        self.assertTrue(Path(live["work"]).is_dir())
        self.assertEqual(len(list((self.root / "runs").iterdir())), 5)

    def test_link_to_other_work_does_not_get_counted_or_removed(self):
        a, b = self.start("a"), self.start("b")
        link = Path(a["work"], "other")
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(b["work"], str(link))
        else:
            link.symlink_to(b["work"], target_is_directory=True)
        self.assertEqual(lab.directory_usage(link.parent), {"logical_bytes": 4, "skipped": 1})
        with self.assertRaises(ValueError):
            self.finish(a)
        self.assertTrue(Path(b["work"], "scratch").is_file())

    @unittest.skipUnless(os.name == "nt", "Windows read-only object handling")
    def test_readonly_shared_object_not_modified(self):
        a, b = self.start("a"), self.start("b")
        original = Path(b["work"], "scratch")
        link = Path(a["work"], "object")
        os.link(original, link)
        original.chmod(stat.S_IREAD)
        self.addCleanup(original.chmod, stat.S_IWRITE)
        with self.assertRaisesRegex(ValueError, "Shared read-only"):
            self.finish(a)
        self.assertFalse(original.stat().st_mode & stat.S_IWRITE)
        self.assertEqual(original.read_text(), "test")
