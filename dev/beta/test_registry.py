"""Run standalone with --verdaccio, --packages CLI MCP and --next CLI MCP for a real npm smoke test."""
import argparse
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from beta import registry
else:
    from . import registry


def archive(root, name, version, *, entries=None, **metadata):
    info = {"name": name, "version": version, **metadata}
    target = root / (name.split("/")[-1] + ".tgz")
    with tarfile.open(target, "w:gz") as tgz:
        for filename, content in {"package.json": json.dumps(info).encode(), **(entries or {})}.items():
            member = tarfile.TarInfo("package/" + filename)
            member.size = len(content)
            tgz.addfile(member, io.BytesIO(content))
    return target


class RegistryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        self.root = self.base / "run"
        self.entry = self.base / "server/bin/verdaccio"
        self.entry.parent.mkdir(parents=True)
        self.entry.touch()
        self.manifest = self.entry.parent.parent / "package.json"
        self.manifest.write_text(json.dumps({"name": "verdaccio", "version": registry.VERSION}))
        self.site = registry.Registry(self.root, self.entry)
        self.cli, self.mcp = registry.tools.NAMES

    def test_no_scoped_proxy_or_inherited_registry(self):
        config = registry._config(24801)
        self.assertEqual(config["listen"], "127.0.0.1:24801")
        self.assertEqual(list(config["packages"]), ["@himate/*", "**"])
        self.assertNotIn("proxy", config["packages"]["@himate/*"])
        self.assertEqual(config["packages"]["**"]["proxy"], "npmjs")
        with patch.object(os, "environ", {**os.environ, "NPM_TOKEN": "secret", "NODE_OPTIONS": "--require=test",
                                           "npm_config_registry": "https://wrong.invalid/"}):
            env = registry._environment(self.root, "http://127.0.0.1:24801")
        self.assertNotIn("NPM_TOKEN", env)
        self.assertNotIn("NODE_OPTIONS", env)
        self.assertNotIn("https://wrong.invalid/", env.values())

    def test_existing_state_and_wrong_server_are_rejected(self):
        self.root.mkdir()
        marker = self.root / "untouched"
        marker.touch()
        with patch.object(registry.tools, "npm_command", return_value=["node"]):
            with self.assertRaises(registry.RegistryError):
                self.site.__enter__()
        self.assertTrue(marker.exists())
        self.manifest.write_text('{"name":"verdaccio","version":"5"}')
        with self.assertRaisesRegex(registry.RegistryError, "6.11.4"):
            self.site.__enter__()

    def test_failed_start_closes_only_our_child_and_credentials(self):
        with patch.object(registry.tools, "npm_command", return_value=["node"]), \
                patch.object(subprocess, "Popen") as child, \
                patch.object(self.site, "_login", side_effect=registry.RegistryError("startup")):
            child.return_value.poll.return_value = None
            with self.assertRaisesRegex(registry.RegistryError, "startup"):
                self.site.__enter__()
            child.return_value.terminate.assert_called_once()
            child.return_value.wait.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_reject_redirecting_metadata_before_any_publish(self):
        files = [archive(self.base, self.cli, "1.2.3"),
                 archive(self.base, self.mcp, "2.3.4", publishConfig={"registry": "https://wrong.invalid"})]
        self.site._server = Mock()
        self.site._server.poll.return_value = None
        self.site._home = self.base
        with patch.object(subprocess, "run") as run, self.assertRaises(registry.RegistryError):
            self.site.publish(files)
        run.assert_not_called()

    def test_origin_version_and_archive_hash_must_all_match(self):
        version = "1.2.3"
        digest = registry._digest(b"archive")
        route = f"/{self.cli}/-/knowledge-cli-{version}.tgz"
        dist = {"tarball": self.site.url + route, "integrity": digest["integrity"]}
        pkg = {"name": self.cli, "version": version, "dist": dist}
        meta = {"name": self.cli, "versions": {version: pkg}, "dist-tags": {"latest": version}}
        with patch.object(self.site, "_request", side_effect=[json.dumps(meta), b"archive"]):
            self.site._verify(self.cli, {version: digest})
        with patch.object(self.site, "_request", side_effect=[json.dumps(meta), b"corrupt"]), \
                self.assertRaises(registry.RegistryError):
            self.site._verify(self.cli, {version: digest})
        for obj, key, unexpected in ((dist, "tarball", "https://wrong.invalid/" + route),
                                     (dist, "integrity", "wrong"), (meta["dist-tags"], "latest", "2.0.0")):
            with patch.dict(obj, {key: unexpected}), patch.object(self.site, "_request",
                    return_value=json.dumps(meta)) as fetch, self.assertRaises(registry.RegistryError):
                self.site._verify(self.cli, {version: digest})
            fetch.assert_called_once()

    def prepare_publisher(self):
        self.site._home = self.base
        self.site._server = Mock()
        self.site._server.poll.return_value = None
        self.site._npm = ["node", "npm-cli.js"]
        self.site._env = {}
        self.root.mkdir()
        return [archive(self.base, self.cli, "1.2.3"), archive(self.base, self.mcp, "2.3.4")]

    def test_only_identical_bytes_may_reuse_a_version(self):
        files = self.prepare_publisher()
        with patch.object(self.site, "_verify"), patch.object(registry.tools, "pair"), \
                patch.object(subprocess, "run", return_value=Mock(returncode=0)) as run:
            self.assertTrue(all(row["published"] for row in self.site.publish(files)))
            self.assertFalse(any(row["published"] for row in self.site.publish(files)))
            archive(self.base, self.cli, "1.2.4")
            archive(self.base, self.mcp, "2.3.4", description="altered")
            with self.assertRaisesRegex(registry.RegistryError, "different bytes"):
                self.site.publish(files)
            archive(self.base, self.cli, "1.2.2")
            with self.assertRaisesRegex(registry.RegistryError, "downgrade"):
                self.site.publish(files)
            self.assertEqual(run.call_count, 2)

    def legacy(self, version="0.26.22", name=None, manifest="0.26.22", **metadata):
        return archive(self.root, name or self.cli, version,
                       bin={"knowledge": "distribution/npm/knowledge.js"},
                       scripts={"postinstall": "node distribution/npm/install.js"},
                       entries={"distribution/npm/knowledge.js": b"", "distribution/npm/install.js": b"",
                                "knowledge.py": b"", "runtime/manifest.json": json.dumps({"version": manifest}).encode()},
                       **metadata)

    def test_legacy_archive_does_not_change_release_rounds_or_latest(self):
        files = self.prepare_publisher()
        legacy = self.legacy()
        with patch.object(self.site, "_verify"), patch.object(registry.tools, "pair") as check, \
                patch.object(subprocess, "run", return_value=Mock(returncode=0)) as run:
            self.site.publish(files, legacy_cli=legacy)
            self.assertEqual([Path(c.args[0][3]).name for c in run.call_args_list],
                             ["package-2.tgz", "package-0.tgz", "package-1.tgz"])
            self.assertEqual(list(self.site._versions[self.cli]), ["0.26.22", "1.2.3"])
            with self.assertRaisesRegex(registry.RegistryError, "first round"):
                self.site.publish(files, legacy_cli=legacy)
            archive(self.base, self.cli, "1.2.4")
            self.site.publish(files)
            self.assertEqual(check.call_count, 2)
            self.assertEqual(list(self.site._versions[self.cli]), ["0.26.22", "1.2.3", "1.2.4"])
            record = registry.tools.read_json(self.root / "registry.json")
            self.assertEqual([len(r) for r in record["rounds"]], [2, 2])
            self.assertEqual(record["legacyCli"], {"name": self.cli, "version": "0.26.22", "published": True,
                                                  **registry._digest(legacy.read_bytes())})

    def test_legacy_cannot_replace_pair_or_bypass_package_checks(self):
        files = self.prepare_publisher()
        with patch.object(subprocess, "run") as run, patch.object(registry.tools, "pair"):
            for bad in [{"version": "0.26.21"}, {"name": self.mcp}, {"manifest": "0.26.23"},
                        {"private": True}, {"publishConfig": {"registry": "https://wrong.invalid"}}]:
                with self.subTest(bad=bad), self.assertRaises(registry.RegistryError):
                    self.site.publish(files, legacy_cli=self.legacy(**bad))
            with self.assertRaises(registry.RegistryError):
                self.site.publish(files[:1], legacy_cli=self.legacy())
            archive(self.base, self.cli, "0.26.22")
            with self.assertRaisesRegex(registry.RegistryError, "predate"):
                self.site.publish(files, legacy_cli=self.legacy())
            run.assert_not_called()


def real_smoke(args):
    """Exercise the operator CLI with real archives, without modifying the caller's npm setup."""
    tool = Path(registry.__file__).resolve()
    with tempfile.TemporaryDirectory(prefix="beta-registry-smoke-") as work:
        run = Path(work).resolve()
        root = run / "registry"
        extra = ["--legacy-cli", args.legacy_cli] if args.legacy_cli else []
        child = subprocess.Popen([sys.executable, "-B", str(tool), "--root", str(root), *extra,
                                  "--verdaccio", args.verdaccio, "--packages", *args.packages,
                                  "--next", *args.next, "--timeout", "180"])

        def wait(status):
            deadline = time.monotonic() + 75
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise RuntimeError("Registry exited early")
                if (root / "registry.json").exists():
                    report = registry.tools.read_json(root / "registry.json")
                    if report["status"] == status:
                        return report
                time.sleep(.2)
            raise TimeoutError(status)

        try:
            first = wait("ready")
            url = first["registry"]
            port = int(url.rsplit(":", 1)[1])
            if url != f"http://127.0.0.1:{port}":
                raise RuntimeError("Unexpected registry address")
            for phase in ("ready", "promoted"):
                if phase == "promoted":
                    (root / "promote").touch()
                report = wait(phase)
                if report["registry"] != url:
                    raise RuntimeError("Registry changed between rounds")
                client = run / phase
                client.mkdir()
                for row in report["rounds"][-1]:
                    command = [*registry.tools.npm_command(), "view", row["name"], "version", "--json",
                               "--registry=" + url + "/", "--fetch-timeout=5000", "--fetch-retries=0"]
                    result = subprocess.run(command, env=registry._environment(client, url), cwd=client,
                                            capture_output=True, check=True, timeout=15)
                    if json.loads(result.stdout) != row["version"]:
                        raise RuntimeError("npm view did not resolve the promoted version")
                    print(phase, row["name"], row["version"], row["sha256"], flush=True)
        finally:
            if child.poll() is None and root.is_dir():
                (root / "stop").touch()
            child.wait(timeout=20)
        if (child.returncode or registry.tools.read_json(root / "registry.json")["status"] != "stopped"
                or {f.name for f in root.iterdir()} - {"registry.json", "stop"}):
            raise RuntimeError("Registry did not shut down cleanly")
        with socket.socket() as probe:
            probe.settimeout(2)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError("Registry port not released")


if __name__ == "__main__":
    if "--verdaccio" in sys.argv:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--verdaccio", required=True)
        parser.add_argument("--packages", nargs=2, required=True)
        parser.add_argument("--next", nargs=2, required=True)
        parser.add_argument("--legacy-cli")
        real_smoke(parser.parse_args())
    else:
        unittest.main()
