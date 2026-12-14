"""Linux-only checks for portable weekly input material. No business data used."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux execution host only")
class FixtureTest(unittest.TestCase):
    def test_fresh_repos_and_safe_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "fixtures"

            def run(phase, ok=True):
                receipt = subprocess.run([sys.executable, "-B", Path(__file__).with_name("fixture.py"), phase, root],
                                         capture_output=True, text=True, timeout=45)
                self.assertEqual(receipt.returncode == 0, ok, receipt.stderr)

            def git(repo, *args):
                return subprocess.check_output(["git", "-C", repo, *args],
                                               env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})

            run("prepare")
            run("prepare", False)
            for case in ("a", "b"):
                for kind in ("code", "library"):
                    repo = root / case / kind
                    self.assertTrue((repo / ".git").is_dir())
                    self.assertFalse(git(repo, "remote"))
                    self.assertFalse(git(repo, "status", "--porcelain"))
                    self.assertEqual(git(repo, "rev-list", "--count", "origin/master..HEAD").strip(), b"0")
                items = json.loads((repo / "governance/sources.lock.yaml").read_text())["resources"]
                for row in items:
                    if row["kind"] == "raw":
                        body = git(repo, "show", row["source_commit"] + ":" + row["path"])
                        self.assertEqual(hashlib.sha256(body).hexdigest(), row["processed_hash"])
            code = root / "a/code/tx_runtime.c"
            before = code.read_bytes()
            run("semantic", False)
            run("relocate")
            self.assertTrue(code.read_bytes().endswith(before))
            run("relocate", False)
            run("semantic")
            self.assertIn(b"PEER_BUSY_ACK_MS_V1 84u", code.read_bytes())
            run("semantic", False)
            self.assertEqual((root / "b/code/tx_runtime.c").read_bytes(), before)
            self.assertFalse(git(root / "a/library", "status", "--porcelain"))


if __name__ == "__main__":
    unittest.main()
