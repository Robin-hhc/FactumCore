"""Internal paired archives, npm publication gates and clean-account installs."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

TOOL = Path(__file__).resolve().parents[2]
ROOT = TOOL.parents[2]
spec = importlib.util.spec_from_file_location("knowledge_tools_release", ROOT / "dev/package_knowledge_tools.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
TOKEN = "synthetic-team-upload-token-not-a-real-secret"


def policy():
    return {"schema_version": "1.0", "policy_id": "company-knowledge", "revision": 1,
            "usage_reporting": {"collector_url": "http://127.0.0.1:58980", "token": TOKEN,
                                "schedule": True, "time": "16:00", "enabled": True, "environment": "production"},
            "knowledge_bases": {"himate-wifi-v1": {"knowledge_base_id": "wifi-mp", "knowledge_base_name": "WiFi"}}}


@pytest.fixture(scope="module")
def releases(tmp_path_factory):
    if not shutil.which("node"):
        pytest.skip("Node.js and npm are required")
    base = tmp_path_factory.mktemp("paired-release")
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def do_PUT(self):
            requests.append("PUT")
            self.send_response(500)
            self.end_headers()
        def do_GET(self):
            requests.append("GET")
            self.send_response(404)
            self.end_headers()
        def log_message(self, *_args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    registry = "http://127.0.0.1:" + str(server.server_port) + "/"
    private_input = base / "publisher-input.json"
    release.write_json(private_input, policy())
    before = {name: release.digest(TOOL / name) for name in ("package.json", "runtime/manifest.json")}
    ordinary = release.pack(base / "ordinary")
    internal = release.pack(base / "internal", team_policy=private_input, registry=registry)
    assert before == {name: release.digest(TOOL / name) for name in before}
    assert not (TOOL / release.POLICY).exists()
    try:
        yield {"base": base, "ordinary": ordinary, "internal": internal, "registry": registry,
               "requests": requests, "policy": private_input}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def unpack(releases, kind, target, index=0):
    package = releases[kind]["packages"][index]
    release.extract(releases["base"] / kind / package["artifact"], target)
    return release.read_json(target / "package.json")


def npm_environment(tmp_path, registry):
    home = tmp_path / "home"
    home.mkdir()
    user, global_ = tmp_path / "user.npmrc", tmp_path / "global.npmrc"
    user.write_text("//127.0.0.1:" + str(registry.split(":")[-1].rstrip("/")) + "/:_authToken=fixture-npm-auth\n", encoding="utf-8")
    global_.touch()
    environment = {key: value for key, value in os.environ.items() if not key.upper().startswith("NPM_CONFIG_")}
    environment.update(HOME=str(home), USERPROFILE=str(home), NPM_CONFIG_USERCONFIG=str(user),
                       NPM_CONFIG_GLOBALCONFIG=str(global_), NPM_CONFIG_CACHE=str(tmp_path / "npm-cache"),
                       NPM_CONFIG_PREFIX=str(tmp_path / "prefix"), NPM_CONFIG_AUDIT="false", NPM_CONFIG_FUND="false",
                       HIMATE_KNOWLEDGE_PYTHON=sys.executable)
    return environment, home


def test_paired_archives_have_only_one_manifest_bound_policy(releases, tmp_path):
    ordinary = tmp_path / "ordinary"
    pkg = unpack(releases, "ordinary", ordinary)
    assert pkg["publishConfig"]["access"] == "public"
    assert not pkg.get("private")
    assert not (ordinary / release.POLICY).exists()
    internal = tmp_path / "internal"
    pkg = unpack(releases, "internal", internal)
    asset = internal / release.POLICY
    assert release.read_json(asset)["usage_reporting"]["token"] == TOKEN
    assert release.read_json(internal / "runtime/manifest.json")["assets"][release.POLICY]["sha256"] == release.digest(asset)
    assert pkg["private"] is True
    assert pkg["publishConfig"]["registry"] == pkg["publishConfig"]["@himate:registry"] == releases["registry"]
    mcp = tmp_path / "mcp"
    metadata = unpack(releases, "internal", mcp, index=1)
    assert metadata["private"] is True
    assert metadata["knowledgeCompatibility"]["cli"]["version"] == pkg["version"]
    assert not (mcp / release.POLICY).exists()
    assert TOKEN not in (releases["base"] / "internal/knowledge-tools-release.json").read_text(encoding="utf-8")


def test_folder_policy_is_platform_stable_and_private_to_the_cli(releases, tmp_path):
    data = {**policy(), "schema_version": "2.0", "revision": 2}
    private_input = tmp_path / "folder-policy.json"
    release.write_json(private_input, data)
    with pytest.raises(release.ReleaseError, match="Invalid team usage"):
        release.pack(tmp_path / "ambiguous", team_policy=private_input, registry=releases["registry"])

    del data["knowledge_bases"]
    private_input.write_bytes(json.dumps(data, indent=4).replace("\n", "\r\n").encode("utf-8"))
    output = tmp_path / "internal-folder"
    bundle = release.pack(output, team_policy=private_input, registry=releases["registry"])
    cli, mcp = tmp_path / "cli", tmp_path / "mcp"
    for item, target in zip(bundle["packages"], (cli, mcp)):
        release.extract(output / item["artifact"], target)
    asset = cli / release.POLICY
    expected = (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    assert asset.read_bytes() == expected
    assert bundle["policy_sha256"] == release.digest(asset)
    assert release.read_json(cli / "runtime/manifest.json")["assets"][release.POLICY]["sha256"] == release.digest(asset)
    assert (cli / "runtime/himate_knowledge/usage_feedback.py").is_file()
    assert not (mcp / release.POLICY).exists()
    assert TOKEN not in json.dumps(bundle)
    assert TOKEN not in (mcp / "package.json").read_text(encoding="utf-8")


def test_checked_publisher_defaults_to_dry_run_without_upload(releases, tmp_path, monkeypatch):
    environment, _ = npm_environment(tmp_path, releases["registry"])
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    result = release.publish(releases["base"] / "internal")
    assert result["status"] == "dry_run"
    assert "PUT" not in releases["requests"]


def test_raw_directory_and_tarball_cannot_bypass_internal_publish_gate(releases, tmp_path):
    environment, _ = npm_environment(tmp_path, releases["registry"])
    stage = tmp_path / "stage"
    unpack(releases, "internal", stage)
    command = release.npm_command()
    directory = subprocess.run([*command, "publish", str(stage), "--dry-run", "--force", "--registry", releases["registry"]],
                               env=environment, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert directory.returncode != 0
    assert "checked-bundle publisher" in directory.stdout + directory.stderr
    archive = releases["base"] / "internal" / releases["internal"]["packages"][0]["artifact"]
    raw = subprocess.run([*command, "publish", str(archive), "--ignore-scripts", "--force", "--registry", releases["registry"]],
                         env=environment, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert raw.returncode != 0
    assert "EPRIVATE" in raw.stderr
    assert "PUT" not in releases["requests"]
    assert TOKEN not in directory.stdout + directory.stderr + raw.stdout + raw.stderr


@pytest.mark.parametrize("mode", ["unregistered", "changed", "missing"])
def test_install_rejects_policy_identity_before_switching(releases, tmp_path, mode):
    stage = tmp_path / "stage"
    unpack(releases, "internal" if mode != "unregistered" else "ordinary", stage)
    target = stage / release.POLICY
    if mode == "missing":
        target.unlink()
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{}", encoding="utf-8")
    environment, home = npm_environment(tmp_path, releases["registry"])
    installed = home / ".himate/knowledge"
    installed.mkdir(parents=True)
    previous = installed / "knowledge.py"
    previous.write_text("previous entrypoint", encoding="utf-8")
    run = subprocess.run([shutil.which("node"), str(stage / "distribution/npm/install.js")], env=environment,
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert run.returncode != 0
    if mode == "changed":
        assert "Runtime digest mismatch" in run.stderr
    else:
        assert "policy must match runtime manifest" in run.stderr
    assert previous.read_text(encoding="utf-8") == "previous entrypoint"
    assert not (installed / "runtime").exists()
    assert TOKEN not in run.stdout + run.stderr


def test_npm_cold_install_and_upgrade_preserve_usage_state(releases, tmp_path):
    environment, home = npm_environment(tmp_path, releases["registry"])
    command = release.npm_command()
    for kind in ("ordinary", "internal"):
        archive = releases["base"] / kind / releases[kind]["packages"][0]["artifact"]
        result = subprocess.run([*command, "install", "--global", str(archive), "--registry", releases["registry"],
                                 "--allow-scripts=@himate/knowledge-cli"], env=environment,
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert result.returncode == 0, "Isolated npm installation failed"
        installed = home / ".himate/knowledge"
        state = installed / "state/usage.sqlite"
        if kind == "ordinary":
            assert not state.exists()
            state.parent.mkdir()
            state.write_bytes(b"preserved-usage-state")
            (installed / "state/usage-schedule.json").write_bytes(b"preserved-task-receipt")
        else:
            assert state.read_bytes() == b"preserved-usage-state"
            assert (installed / "state/usage-schedule.json").read_bytes() == b"preserved-task-receipt"
            assert (installed / release.POLICY).is_file()
            assert release.read_json(installed / "runtime/manifest.json")["assets"][release.POLICY]["sha256"] == release.digest(installed / release.POLICY)
        assert TOKEN not in result.stdout + result.stderr


@pytest.mark.parametrize("registry", ["https://registry.npmjs.org", "https://registry.npmjs.org.",
    "https://REGISTRY.NPMJS.ORG.:443", "https://registry.npmjs.com.:4873",
    "https://registry.%6e%70%6d%6a%73.org", "https://registry.npmjs.org\\archive", "https://registry.npmjs。org",
    "https://user:password@internal.invalid", "file:///tmp/npm"])
def test_public_or_credentialed_registry_is_rejected_before_npm(registry):
    with pytest.raises(release.ReleaseError):
        release.registry_url(registry)


def test_source_policy_input_and_mismatched_pair_are_rejected(releases, tmp_path):
    with pytest.raises(release.ReleaseError, match="outside Git"):
        release.pack(tmp_path / "out", team_policy=ROOT / "package.json", registry=releases["registry"])
    with pytest.raises(release.ReleaseError, match="matching stable"):
        release.pair({"name": release.NAMES[0], "version": "0.26.27"},
                     {"name": release.NAMES[1], "version": "0.4.4", "knowledgeCompatibility": {"cli": {"version": "0.26.26"}}})


@pytest.mark.parametrize("mode", ["json", "schema", "duplicate"])
def test_invalid_policy_cannot_be_frozen_or_echoed(releases, tmp_path, mode):
    stage = tmp_path / "stage"
    pkg = unpack(releases, "ordinary", stage)
    target = stage / release.POLICY
    target.parent.mkdir(parents=True)
    value = policy()
    if mode == "json":
        contents = '{"token":"' + TOKEN
    elif mode == "schema":
        value["unknown"] = TOKEN
        contents = json.dumps(value)
    else:
        contents = json.dumps(value).replace('"revision": 1', '"revision": 1, "revision": 2')
    target.write_text(contents, encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid team usage deployment policy") as error:
        release.freeze_runtime(ROOT, stage, pkg["version"])
    assert TOKEN not in str(error.value)


def test_release_cli_rejects_bad_policy_without_logging_its_contents(releases, tmp_path):
    private_input = tmp_path / "invalid-private.json"
    private_input.write_text('{"token":"' + TOKEN, encoding="utf-8")
    result = subprocess.run([sys.executable, str(ROOT / "dev/package_knowledge_tools.py"), "pack",
                             "--output-dir", str(tmp_path / "out"), "--team-policy", str(private_input),
                             "--registry", releases["registry"]],
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode != 0
    assert TOKEN not in result.stdout + result.stderr
    assert not (tmp_path / "out").exists()


def test_changed_archive_fails_before_any_publication(releases, tmp_path):
    bundle = tmp_path / "changed-bundle"
    shutil.copytree(releases["base"] / "internal", bundle)
    archive = bundle / releases["internal"]["packages"][0]["artifact"]
    with archive.open("ab") as output:
        output.write(b"changed after packaging")
    with pytest.raises(release.ReleaseError, match="identity"):
        release.publish(bundle)
    assert "PUT" not in releases["requests"]


def test_release_output_cannot_be_created_in_source_tree():
    output = ROOT / ".scratch/forbidden-knowledge-release-output"
    with pytest.raises(release.ReleaseError, match="outside Git"):
        release.pack(output)
    assert not output.exists()


def test_ordinary_prepublication_guard_preserves_existing_public_contract():
    result = subprocess.run([shutil.which("node"), str(TOOL / "distribution/npm/publish-guard.js")],
                            capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0
