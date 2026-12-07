"""Frozen internal deployment policy through the existing setup/doctor seams."""
import hashlib
import importlib
import json
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2]
ASSET = "runtime/deployment/team-usage-policy.json"
SECRET = "private-policy-test-token"


class Tasks:
    def __init__(self):
        self.installed = False
        self.time = "16:00"
        self.calls = []
        self.fail = False

    def run(self, action, tool_root, **options):
        self.calls.append(action)
        if self.fail and action == "install":
            raise OSError("scheduler unavailable")
        if action == "install":
            self.installed = True
            self.time = options.get("time", self.time)
        if action == "remove":
            self.installed = False
        return {"installed": self.installed, "matches_registration": True, "enabled": True,
                "daily": True, "matches_time": True, "current_entry": True, "time": self.time}


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE / "runtime"))
    module = importlib.import_module("himate_knowledge.usage_setup")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    tool = tmp_path / "tool"
    (tool / "runtime").mkdir(parents=True)
    (tool / "knowledge.py").write_text("# fixture")
    (tool / ".install.json").write_text('{}')
    root = library(tmp_path / "library", "wifi-v1")
    tasks = Tasks()
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    return module, tool, root, tasks


def library(root, workspace):
    root.mkdir()
    (root / "config.yml").write_text("workspace_id: " + workspace + "\n")
    (root / "docs-raw").mkdir()
    (root / "knowledge").mkdir()
    return root


def policy(**changes):
    return {"schema_version": "1.0", "policy_id": "team", "revision": 1,
            "usage_reporting": {"collector_url": "http://127.0.0.1:1", "token": SECRET,
                                "schedule": True, "enabled": True, "time": "16:00", "environment": "production"},
            "knowledge_bases": {"wifi-v1": {"knowledge_base_id": "wifi", "knowledge_base_name": "WiFi"},
                                "other-v1": {"knowledge_base_id": "other", "knowledge_base_name": "Other"}}, **changes}


def publish(tool, data):
    content = json.dumps(data).encode()
    target = tool / ASSET
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(content)
    (tool / "runtime/manifest.json").write_text(json.dumps({"assets": {ASSET: {"sha256": hashlib.sha256(content).hexdigest()}}}))


def test_first_policy_install_is_read_only_then_idempotent(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    inspected = module.inspect_reporting(tool, root)
    assert inspected["status"] == "needs_setup"
    assert "无需" in inspected["diagnostics"][0]["next_step"] and "--input" in inspected["diagnostics"][0]["next_step"]
    assert not module.reporting._database(tool).exists()
    assert tasks.calls == []
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "ready" and result["changed"] is True
    assert result["deployment"]["status"] == "applied"
    assert SECRET not in json.dumps(result)
    path = module.reporting._database(tool)
    before = path.read_bytes()
    tasks.calls.clear()
    assert module.prepare_reporting(tool, root)["changed"] is False
    assert path.read_bytes() == before and tasks.calls == ["status"]
    assert module.reporting.upload_status(root, tool)["deployment"]["policy_id"] == "team"


def test_rootless_waits_for_root_and_unmatched_root_is_not_enabled(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    assert module.prepare_reporting(tool)["deployment"]["status"] == "awaiting_knowledge_root"
    (root / "config.yml").write_text("workspace_id: unlisted\n")
    assert module.prepare_reporting(tool, root)["deployment"]["status"] == "not_applicable"
    assert not module.reporting._database(tool).exists() and tasks.calls == []


def test_revision_update_preserves_store_counts_ack_and_old_targets(fixture, monkeypatch):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    module.reporting.usage.record(root, tool, "read", {"card_id": "a", "title": "A"})
    module.prepare_reporting(tool, root)
    original = module.reporting.export_snapshots(root, tool, {"knowledge_base_id": "wifi"})["snapshots"]
    with module.reporting._db(tool, write=True) as db:
        db.execute("INSERT INTO confirmations VALUES('old-target','store','2026-12-01','digest',1)")
    updated = policy(revision=2)
    updated["usage_reporting"].update(collector_url="http://127.0.0.1:2", token="changed-private-token", time="09:30")
    publish(tool, updated)
    tasks.calls.clear()
    result = module.prepare_reporting(tool, root)
    assert result["deployment"]["revision"] == 2 and tasks.calls.count("install") == 1
    assert tasks.time == "09:30"
    assert module.reporting.export_snapshots(root, tool, {"knowledge_base_id": "wifi"})["snapshots"] == original
    with module.reporting._db(tool) as db:
        assert db.execute("SELECT COUNT(*) FROM confirmations").fetchone()[0] == 1
    assert "changed-private-token" not in json.dumps(result)


@pytest.mark.parametrize("revision,mutate,code", [(0, False, "USAGE_DEPLOYMENT_INVALID"),
    (1, True, "USAGE_DEPLOYMENT_REVISION_CONFLICT"), (1, False, "USAGE_DEPLOYMENT_ROLLBACK")])
def test_revision_fences(fixture, revision, mutate, code):
    module, tool, root, tasks = fixture
    publish(tool, policy(revision=1 if mutate else 2))
    module.prepare_reporting(tool, root)
    changed = policy(revision=revision)
    if mutate:
        changed["usage_reporting"]["token"] = "changed-private-token"
    publish(tool, changed)
    before = module.reporting._database(tool).read_bytes()
    tasks.calls.clear()
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "blocked" and result["diagnostics"][0]["code"] == code
    assert module.reporting._database(tool).read_bytes() == before and not tasks.calls


def test_manual_takeover_is_not_reclaimed_even_if_configuration_unchanged(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    module.prepare_reporting(tool, root)
    saved = module.reporting._profile(root, tool)
    result = module.prepare_reporting(tool, root, saved)
    assert "deployment" not in module.reporting.upload_status(root, tool)
    publish(tool, policy(revision=2))
    tasks.calls.clear()
    result = module.prepare_reporting(tool, root)
    assert result["deployment"]["status"] == "manual_preserved" and not result["changed"]
    assert module.reporting._profile(root, tool) == saved and "install" not in tasks.calls


def test_foreign_policy_is_preserved(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy(policy_id="other-team"))
    module.prepare_reporting(tool, root)
    publish(tool, policy())
    before = module.reporting._database(tool).read_bytes()
    result = module.prepare_reporting(tool, root)
    assert result["deployment"]["status"] == "foreign_preserved" and not result["changed"]
    assert module.reporting._database(tool).read_bytes() == before


def test_rootless_updates_each_known_matching_library_with_one_task(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    other = library(root.parent / "other", "other-v1")
    module.prepare_reporting(tool, root)
    module.prepare_reporting(tool, other)
    publish(tool, policy(revision=2))
    tasks.calls.clear()
    result = module.prepare_reporting(tool)
    assert len(result["profiles"]) == 2 and tasks.calls.count("install") == 1
    assert {p["configuration"]["knowledge_base_id"] for p in result["profiles"]} == {"wifi", "other"}
    assert all(module.reporting.upload_status(r, tool)["deployment"]["revision"] == 2 for r in (root, other))


def test_scheduler_failure_never_records_application(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    tasks.fail = True
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "blocked"
    assert module.reporting._profile(root, tool) is None
    tasks.fail = False
    assert module.prepare_reporting(tool, root)["deployment"]["status"] == "applied"


@pytest.mark.parametrize("kind", ["digest", "json", "unsigned", "missing", "unknown", "bool_revision", "credentials_url", "mapping", "linked"])
def test_bad_policy_never_leaks_secrets_or_writes(fixture, kind):
    module, tool, root, tasks = fixture
    data = policy()
    if kind == "unknown": data["unexpected"] = SECRET
    if kind == "bool_revision": data["revision"] = True
    if kind == "credentials_url": data["usage_reporting"]["collector_url"] = "http://" + SECRET + "@host"
    if kind == "mapping": data["knowledge_bases"]["wifi-v1"]["knowledge_base_id"] = SECRET + " invalid"
    publish(tool, data)
    target = tool / ASSET
    if kind == "digest": target.write_text(SECRET)
    if kind == "json":
        target.write_text('{"token":"' + SECRET + '"')
        manifest = json.loads((tool / "runtime/manifest.json").read_text())
        manifest["assets"][ASSET]["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
        (tool / "runtime/manifest.json").write_text(json.dumps(manifest))
    if kind == "unsigned": (tool / "runtime/manifest.json").write_text('{"assets":{}}')
    if kind == "missing": target.unlink()
    if kind == "linked":
        real = target.with_name("real.json")
        target.rename(real)
        try: target.symlink_to(real)
        except OSError: pytest.skip("Account cannot create symlinks")
    result = module.inspect_reporting(tool, root)
    assert result["status"] == "blocked"
    assert SECRET not in json.dumps(result) and not module.reporting._database(tool).exists()
    assert not tasks.calls


def test_doctor_after_install_is_byte_read_only_and_does_not_upload(fixture, monkeypatch):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    module.prepare_reporting(tool, root)
    path = module.reporting._database(tool)
    before = path.read_bytes()
    monkeypatch.setattr(module.reporting, "upload", lambda *a, **k: pytest.fail("doctor must not upload"))
    assert module.inspect_reporting(tool, root)["deployment"]["status"] == "applied"
    assert path.read_bytes() == before


@pytest.mark.parametrize("foreign", [False, True])
def test_shared_manual_or_foreign_daily_clock_is_not_overwritten(fixture, foreign):
    module, tool, root, tasks = fixture
    other = library(root.parent / "other", "other-v1")
    if foreign:
        previous = policy(policy_id="foreign-team")
        previous["usage_reporting"]["time"] = "08:15"
        publish(tool, previous)
        module.prepare_reporting(tool, other)
    else:
        module.reporting.configure(other, tool, {"collector_url": "http://127.0.0.1:1", "token": SECRET,
                                               "knowledge_base_id": "manual", "time": "08:15"}, scheduler=tasks.run)
    publish(tool, policy())
    result = module.prepare_reporting(tool, root)
    assert tasks.time == "08:15"
    assert result["deployment"]["effective_time"] == "08:15"
    assert result["deployment"]["time_source"] == "existing_shared_task"
    tasks.calls.clear()
    assert module.prepare_reporting(tool, root)["changed"] is False
    assert tasks.calls == ["status"]
    publish(tool, policy(revision=2))
    result = module.prepare_reporting(tool)
    assert tasks.time == "08:15"
    preserved = "foreign_preserved" if foreign else "manual_preserved"
    assert any(p["status"] == preserved and not p["applied"] for p in result["deployment"]["profiles"])


@pytest.mark.parametrize("foreign", [False, True])
def test_preserved_profile_can_repair_missing_owned_task_without_claiming_policy(fixture, foreign):
    module, tool, root, tasks = fixture
    if foreign:
        previous = policy(policy_id="foreign-team")
        previous["usage_reporting"]["time"] = "08:15"
        publish(tool, previous)
        module.prepare_reporting(tool, root)
    else:
        module.reporting.configure(root, tool, {"collector_url": "http://127.0.0.1:1", "token": SECRET,
                                              "knowledge_base_id": "manual", "time": "08:15"}, scheduler=tasks.run)
    config = module.reporting._profile(root, tool)
    ownership = module.reporting._deployment_state(tool)
    publish(tool, policy())
    tasks.installed = False
    tasks.calls.clear()
    assert module.inspect_reporting(tool, root)["status"] == "needs_setup"
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "ready" and result["changed"] is True
    assert result["deployment"]["status"] == ("foreign_preserved" if foreign else "manual_preserved")
    assert result["deployment"]["applied"] is False and tasks.time == "08:15"
    assert tasks.calls.count("install") == 1
    assert module.reporting._profile(root, tool) == config
    assert module.reporting._deployment_state(tool) == ownership


def test_preserved_multi_root_repair_keeps_last_registered_shared_clock(fixture):
    module, tool, root, tasks = fixture
    other = library(root.parent / "other", "other-v1")
    for target, clock in ((root, "08:15"), (other, "19:45")):
        module.reporting.configure(target, tool, {"collector_url": "http://127.0.0.1:1", "token": SECRET,
                                                 "knowledge_base_id": "manual", "time": clock}, scheduler=tasks.run)
    publish(tool, policy())
    tasks.installed = False
    result = module.prepare_reporting(tool)
    assert result["status"] == "ready" and tasks.time == "19:45"
    assert result["deployment"]["effective_time"] == "19:45"
    assert all(not p["applied"] for p in result["deployment"]["profiles"])


def test_manual_direct_configure_clears_policy_ownership(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    module.prepare_reporting(tool, root)
    module.reporting.configure(root, tool, {}, scheduler=tasks.run)
    assert "deployment" not in module.reporting.upload_status(root, tool)
    assert module.inspect_reporting(tool, root)["deployment"]["status"] == "manual_preserved"


def test_task_not_confirmed_does_not_persist_policy_or_watermark(fixture, monkeypatch):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    monkeypatch.setattr(module.schedule, "run", lambda *args, **kwargs: {"installed": False})
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "blocked" and result["diagnostics"][0]["code"] == "USAGE_SCHEDULE_FAILED"
    assert module.reporting._profile(root, tool) is None
    assert module.reporting._deployment_state(tool) == ({}, {})


def test_policy_watermark_also_protects_a_new_root_after_an_upgrade(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy(revision=2))
    module.prepare_reporting(tool, root)
    other = library(root.parent / "other", "other-v1")
    publish(tool, policy())
    result = module.prepare_reporting(tool, other)
    assert result["diagnostics"][0]["code"] == "USAGE_DEPLOYMENT_ROLLBACK"
    assert module.reporting._profile(other, tool) is None


def test_no_policy_keeps_saved_profile_and_does_not_require_optional_asset(fixture):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    module.prepare_reporting(tool, root)
    (tool / ASSET).unlink()
    (tool / "runtime/manifest.json").write_text('{"assets":{}}')
    before = module.reporting._database(tool).read_bytes()
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "ready" and not result["changed"] and "deployment" not in result
    assert module.reporting._database(tool).read_bytes() == before


@pytest.mark.parametrize("changes", [{"enabled": False}, {"schedule": False}])
def test_disabled_or_unscheduled_policy_is_idempotent(fixture, changes):
    module, tool, root, tasks = fixture
    data = policy()
    data["usage_reporting"].update(changes)
    publish(tool, data)
    result = module.prepare_reporting(tool, root)
    assert result["deployment"]["status"] == "applied"
    assert "install" not in tasks.calls
    assert module.prepare_reporting(tool, root)["changed"] is False


@pytest.mark.parametrize("content", ['{"assets":[]}', '[]'])
def test_malformed_manifest_is_safe_and_blocked(fixture, content):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    (tool / "runtime/manifest.json").write_text(content)
    result = module.inspect_reporting(tool, root)
    assert result["status"] == "blocked" and SECRET not in json.dumps(result)


@pytest.mark.parametrize("rootless", [False, True])
def test_duplicate_workspace_keys_cannot_remap_or_upload_known_profile(fixture, monkeypatch, rootless):
    module, tool, root, tasks = fixture
    publish(tool, policy())
    module.prepare_reporting(tool, root)
    module.reporting.usage.record(root, tool, "search", {"matches": []})
    (root / "config.yml").write_text("workspace_id: wifi-v1\nworkspace_id: other-v1\n")
    publish(tool, policy(revision=2))
    before = module.reporting._database(tool).read_bytes()
    uploads = []
    monkeypatch.setattr(module.reporting, "upload", lambda *a, **k: uploads.append(True) or {"status": "completed"})
    tasks.calls.clear()
    result = module.prepare_reporting(tool, None if rootless else root)
    assert result["status"] == "blocked"
    assert result["diagnostics"][0]["code"] == "USAGE_DEPLOYMENT_ROOT_UNAVAILABLE"
    assert not uploads and not tasks.calls
    assert module.reporting._database(tool).read_bytes() == before
