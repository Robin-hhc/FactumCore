"""One ephemeral loopback Verdaccio per beta acceptance, with immutable npm pairs."""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256, sha512
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

if not __package__:  # python dev/beta/registry.py
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if not __package__ or __package__ == "beta":  # python dev/<entry>.py
    import package_knowledge_tools as tools
else:
    from dev import package_knowledge_tools as tools


HOST = "127.0.0.1"
VERSION = "6.11.4"
LEGACY_CLI = "0.26.22"  # Standalone baseline for the migration regression.
MAX_BYTES = 64 * 1024 * 1024


class RegistryError(RuntimeError):
    pass


def _config(port):
    return {
        "listen": f"{HOST}:{port}", "storage": "./storage", "web": {"enable": False},
        "auth": {"htpasswd": {"file": "./users", "max_users": 1, "algorithm": "bcrypt"}},
        "uplinks": {"npmjs": {"url": "https://registry.npmjs.org/", "timeout": "10s"}},
        # Order matters. A missing private package must stay a local 404.
        "packages": {
            "@himate/*": {"access": "$all", "publish": "$authenticated"},
            "**": {"access": "$all", "publish": "nobody", "proxy": "npmjs"},
        },
    }


def _environment(home, url):
    # No inherited npm tokens, scoped registries, NODE_OPTIONS or HTTP proxies.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "WINDIR", "LANG", "LC_ALL",
    }}
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home),
               TMP=str(home), TEMP=str(home), TMPDIR=str(home), VERDACCIO_PUBLIC_URL=url,
               NPM_CONFIG_USERCONFIG=str(home / "client.npmrc"),
               NPM_CONFIG_GLOBALCONFIG=str(home / "global.npmrc"),
               NPM_CONFIG_CACHE=str(home / "cache"), NPM_CONFIG_PREFIX=str(home / "prefix"),
               NPM_CONFIG_REGISTRY=url + "/", NPM_CONFIG_UPDATE_NOTIFIER="false",
               NPM_CONFIG_AUDIT="false", NPM_CONFIG_FUND="false", NO_PROXY=HOST + ",localhost")
    return env


def _stage_pair(files, directory, legacy_cli=None):
    """Validate the complete release and any extra migration input before npm writes."""
    files = list(files)
    if len(files) != 2:
        raise RegistryError("Expected one CLI archive and one MCP archive.")
    if legacy_cli is not None:
        files.append(legacy_cli)
    staged = {}
    historical = []
    for i, source in enumerate(map(Path, files)):
        if source.suffix != ".tgz" or not source.is_file() or source.stat().st_size > MAX_BYTES:
            raise RegistryError("Expected a regular knowledge npm archive.")
        archive = directory / f"package-{i}.tgz"
        shutil.copyfile(source, archive)
        unpacked = directory / f"inspect-{i}"
        tools.extract(archive, unpacked)
        pkg = tools.read_json(unpacked / "package.json")
        # A tarball can otherwise override --registry via its own publishConfig.
        if (pkg.get("name") not in tools.NAMES or pkg.get("private") or "knowledgeDistribution" in pkg
                or pkg.get("publishConfig", {}) not in ({}, {"access": "public"})
                or (unpacked / tools.POLICY).exists()):
            raise RegistryError("Expected an ordinary, registry-independent knowledge release.")
        if i == 2:  # Extra CLI, never a substitute for either release package.
            if (pkg["name"] != tools.NAMES[0] or pkg.get("version") != LEGACY_CLI
                    or pkg.get("bin") != {"knowledge": "distribution/npm/knowledge.js"}
                    or pkg.get("scripts") != {"postinstall": "node distribution/npm/install.js"}
                    or not all((unpacked / p).is_file() for p in (
                        "distribution/npm/knowledge.js", "distribution/npm/install.js", "knowledge.py", "runtime/manifest.json"))
                    or tools.read_json(unpacked / "runtime/manifest.json").get("version") != LEGACY_CLI):
                raise RegistryError(f"Expected the standalone knowledge CLI {LEGACY_CLI}.")
            historical.append((pkg["name"], LEGACY_CLI, archive))
        else:
            staged[pkg["name"]] = (pkg, archive)
    if set(staged) != set(tools.NAMES):
        raise RegistryError("Expected one CLI archive and one MCP archive.")
    tools.pair(*(staged[name][0] for name in tools.NAMES))
    pair = [(name, staged[name][0]["version"], staged[name][1]) for name in tools.NAMES]
    if historical and tuple(map(int, pair[0][1].split("."))) <= tuple(map(int, LEGACY_CLI.split("."))):
        raise RegistryError("Legacy CLI must predate the previous release.")
    return historical + pair


def _digest(data):
    return {"sha256": sha256(data).hexdigest(),
            "integrity": "sha512-" + base64.b64encode(sha512(data).digest()).decode("ascii")}


class Registry:
    """Use a new empty root. Only registry.json survives normal or failed runs."""

    def __init__(self, root: Path, verdaccio: Path, port: int = 0):
        if type(port) is not int or not 0 <= port <= 65535:
            raise RegistryError("Invalid loopback port.")
        self.root = Path(root).absolute()
        self.entry = Path(verdaccio).resolve(strict=True)
        self.port = port
        self._server = self._work = None
        self._versions = {name: {} for name in tools.NAMES}
        self._rounds = []
        self._legacy = None
        self.started = datetime.now(timezone.utc).isoformat()

    @property
    def url(self):
        return f"http://{HOST}:{self.port}"

    def __enter__(self):
        package = tools.read_json(self.entry.parent.parent / "package.json")
        if (package.get("name"), package.get("version")) != ("verdaccio", VERSION):
            raise RegistryError(f"Use the registered Verdaccio {VERSION} bin entry.")
        self._npm = tools.npm_command()
        self.root.mkdir(parents=True, exist_ok=True)
        if self._work or any(self.root.iterdir()) or self.root.resolve() != self.root:
            raise RegistryError("Registry needs its own empty, unlinked acceptance directory.")
        with socket.socket() as probe:
            if os.name == "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind((HOST, self.port))
            self.port = probe.getsockname()[1]
        self._work = tempfile.TemporaryDirectory(prefix=".verdaccio-", dir=self.root)
        try:
            self._home = Path(self._work.name)
            self._env = _environment(self._home, self.url)
            tools.write_json(self._home / "config.yaml", _config(self.port))
            self._server = subprocess.Popen(
                [self._npm[0], str(self.entry), "--config", "config.yaml", "--listen", f"{HOST}:{self.port}"],
                cwd=self._home, env=self._env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._login()
            return self
        except BaseException:
            self.close()
            raise

    def _alive(self):
        if self._server is None or self._server.poll() is not None:
            raise RegistryError("The isolated Verdaccio process is not running.")

    def _request(self, path, data=None):
        self._alive()
        # No proxy handling or redirects, even for tarballs returned by npm.
        conn = HTTPConnection(HOST, self.port, timeout=4)
        try:
            if data is None:
                conn.request("GET", path)
            else:
                conn.request("PUT", path, json.dumps(data), {"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status not in (200, 201):
                raise RegistryError(f"Unexpected loopback registry response ({response.status}).")
            result = response.read(MAX_BYTES + 1)
            if len(result) > MAX_BYTES:
                raise RegistryError("Oversized loopback registry response.")
            return result
        finally:
            conn.close()

    def _login(self):
        deadline = time.monotonic() + 15
        while True:
            try:
                self._request("/-/ping")
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RegistryError("Verdaccio did not become ready in time.") from None
                time.sleep(.15)
        user = "beta" + secrets.token_hex(8)
        record = self._request("/-/user/org.couchdb.user:" + user,
                               {"name": user, "password": secrets.token_hex(32)})
        token = json.loads(record).get("token")
        # Verify this listener wrote our one-off account in the owned directory.
        if not token or not (self._home / "users").read_text().startswith(user + ":"):
            raise RegistryError("Could not verify the private registry account.")
        rc = self._home / "client.npmrc"
        rc.write_text(f"registry={self.url}/\n@himate:registry={self.url}/\n"
                      f"//{HOST}:{self.port}/:_authToken={token}\n", encoding="utf-8")
        rc.chmod(0o600)

    def _verify(self, name, versions):
        metadata = json.loads(self._request("/" + name.replace("/", "%2f")))
        actual = metadata.get("versions", {})
        if (metadata.get("name") != name or set(actual) != set(versions)
                or metadata.get("dist-tags", {}).get("latest") != next(reversed(versions))):
            raise RegistryError("Unexpected published versions or latest tag.")
        for version, digest in versions.items():
            package = actual[version]
            dist = package.get("dist", {})
            path = f"/{name}/-/{name.split('/')[-1]}-{version}.tgz"
            if (package.get("name") != name or package.get("version") != version
                    or dist.get("tarball") != self.url + path or dist.get("integrity") != digest["integrity"]
                    or _digest(self._request(path)) != digest):
                raise RegistryError("Published archive origin, identity or hash mismatch.")

    def publish(self, files, *, legacy_cli=None):
        """Append the next release without replacing or downgrading either package."""
        self._alive()
        if legacy_cli is not None and self._rounds:
            raise RegistryError("The migration archive can only be supplied before the first round.")
        with tempfile.TemporaryDirectory(dir=self._home) as staging:
            archives = _stage_pair(files, Path(staging), legacy_cli)
            planned = []
            for name, version, archive in archives:
                versions = self._versions[name]
                digest = _digest(archive.read_bytes())
                if versions:
                    previous = next(reversed(versions))
                    if tuple(map(int, version.split("."))) < tuple(map(int, previous.split("."))):
                        raise RegistryError("A beta run cannot downgrade an npm release.")
                    if version in versions and versions[version] != digest:
                        raise RegistryError("An npm version cannot be reused with different bytes.")
                planned.append({"name": name, "version": version, **digest, "published": version not in versions})
            for row, (_, _, archive) in zip(planned, archives):
                if row["published"]:
                    self._alive()
                    command = [*self._npm, "publish", str(archive), "--registry=" + self.url + "/",
                               "--ignore-scripts", "--access=public", "--fetch-retries=0", "--fetch-timeout=10000"]
                    result = subprocess.run(command, cwd=self._home, env=self._env, timeout=25,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, check=False)
                    if result.returncode:
                        raise RegistryError("npm publish to the isolated registry failed.")
            for row in planned:
                versions = self._versions[row["name"]]
                versions[row["version"]] = {k: row[k] for k in ("sha256", "integrity")}
            for name, versions in self._versions.items():
                self._verify(name, versions)
            if legacy_cli is not None:
                self._legacy = planned.pop(0)
            self._rounds.append(planned)
            self._record("ready" if len(self._rounds) == 1 else "promoted")
            return planned

    def _record(self, status):
        # Watchers never see a partially written release or a credential.
        pending = self.root / ".registry.json.tmp"
        receipt = {"status": status, "registry": self.url, "verdaccio": VERSION, "startedAt": self.started,
                   "rounds": self._rounds}
        if self._legacy is not None:
            receipt["legacyCli"] = self._legacy
        tools.write_json(pending, receipt)
        pending.replace(self.root / "registry.json")

    def close(self):
        if self._server is not None and self._server.poll() is None:
            self._server.terminate()
            try:
                self._server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._server.kill()
                self._server.wait(timeout=5)
        if self._work is not None:
            self._work.cleanup()

    def __exit__(self, *exc):
        self.close()
        self._record("failed" if exc[0] else "stopped")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="New empty directory for this run")
    parser.add_argument("--verdaccio", type=Path, required=True, help=f"Verdaccio {VERSION} bin/verdaccio")
    parser.add_argument("--port", type=int, default=0, help="Loopback port, 0 selects a free port")
    parser.add_argument("--packages", nargs=2, type=Path, required=True, metavar=("CLI", "MCP"))
    parser.add_argument("--next", nargs=2, type=Path, metavar=("CLI", "MCP"))
    parser.add_argument("--legacy-cli", type=Path, help=f"Extra standalone CLI {LEGACY_CLI} for upgrade tests")
    parser.add_argument("--timeout", type=int, default=14400, help="Maximum lifetime in seconds")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.legacy_cli is not None and not args.next:
        parser.error("--legacy-cli requires --next")
    deadline = time.monotonic() + args.timeout
    try:
        with Registry(args.root, args.verdaccio, args.port) as registry:
            registry.publish(args.packages, legacy_cli=args.legacy_cli)
            print("ready", registry.url, "Create 'promote' or 'stop' in", registry.root, flush=True)
            while time.monotonic() < deadline:
                registry._alive()
                try:
                    if (registry.root / "stop").is_file():
                        break
                    promote = registry.root / "promote"
                    if promote.is_file():
                        if not args.next:
                            raise RegistryError("No further beta pair was supplied.")
                        promote.unlink()
                        registry.publish(args.next)
                        args.next = None
                        print("promoted", registry.url, flush=True)
                    time.sleep(.25)
                except KeyboardInterrupt:
                    break
            else:
                raise RegistryError("Registry timed out before stop.")
        print("stopped")
        return 0
    except RegistryError as error:
        print(error, file=sys.stderr)
    except Exception:
        # Tool errors may contain local config or authorization details.
        print("Registry failed. Check the isolated directory, launcher and archive pair.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
