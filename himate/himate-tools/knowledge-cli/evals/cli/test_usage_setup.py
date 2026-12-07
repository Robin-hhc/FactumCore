"""Reporting installation and read-only diagnosis, isolated from OS and production state."""
import importlib
import json
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE / "runtime"))
    account = tmp_path / "account"
    account.mkdir()
    monkeypatch.setenv("HOME", str(account))
    monkeypatch.setenv("USERPROFILE", str(account))
    module = importlib.import_module("himate_knowledge.usage_setup")
    tool = tmp_path / "tools"
    tool.mkdir()
    (tool / "knowledge.py").write_text("# isolated launcher")
    (tool / ".install.json").write_text('{"package":"@himate/knowledge-cli"}')
    root = tmp_path / "library"
    root.mkdir()
    (root / "config.yml").write_text("knowledge: test\n")
    (root / "docs-raw").mkdir()
    (root / "knowledge").mkdir()
    return module, tool, root


def config(**changes):
    return {"collector_url": "http://127.0.0.1:1", "token": "private-fixture-token", "knowledge_base_id": "wifi", **changes}


class Tasks:
    def __init__(self):
        self.installed = False
        self.time = "16:00"
        self.valid = True
        self.calls = []
        self.failure = None

    def run(self, action, tool_root, **options):
        self.calls.append(action)
        if self.failure:
            raise self.failure
        if action == "install":
            self.installed = True
            self.valid = True
            self.time = options.get("time", self.time)
        if action == "remove":
            self.installed = False
        return {"installed": self.installed, "matches_registration": self.valid,
                "enabled": self.valid, "daily": self.valid, "matches_time": self.valid,
                "current_entry": self.valid, "time": self.time, "task_name": "owned-fixture-task"}


def saved(module, tool, root, tasks, **changes):
    module.reporting.configure(root, tool, config(**changes), scheduler=tasks.run)
    tasks.calls.clear()


def test_unconfigured_doctor_is_read_only_and_optional(setup, monkeypatch):
    module, tool, root = setup
    def unexpected(*args, **kwargs):
        raise AssertionError("No task or upload is needed for an unconfigured account")
    monkeypatch.setattr(module.schedule, "run", unexpected)
    monkeypatch.setattr(module.reporting, "send_snapshot", unexpected)
    assert module.inspect_reporting(tool, root)["status"] == "not_configured"
    assert module.inspect_reporting(tool)["required"] is False
    assert not (tool / "state").exists()


def test_desired_configuration_is_diagnosed_without_saving_secrets(setup):
    module, tool, root = setup
    result = module.inspect_reporting(tool, root, config())
    assert result["status"] == "needs_setup"
    assert result["required"] is True
    assert result["diagnostics"][0]["code"] == "USAGE_REPORTING_SETUP_REQUIRED"
    assert "private-fixture-token" not in json.dumps(result)
    assert not (tool / "state").exists()


def test_invalid_configuration_never_echoes_secret_input(setup):
    module, tool, root = setup
    result = module.inspect_reporting(tool, root, config(collector_url="http://private-fixture-token@host"))
    assert result["status"] == "blocked"
    assert "private-fixture-token" not in json.dumps(result)
    assert not (tool / "state").exists()


@pytest.mark.parametrize("changes,status", [({"enabled": False}, "disabled"), ({"schedule": False}, "manual")])
def test_disabled_and_manual_profiles_do_not_require_system_task(setup, monkeypatch, changes, status):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks, **changes)
    def unexpected(*args, **kwargs):
        raise AssertionError("This profile does not need a daily task")
    monkeypatch.setattr(module.schedule, "run", unexpected)
    assert module.inspect_reporting(tool, root)["status"] == status
    assert module.prepare_reporting(tool, root)["changed"] is False


def test_missing_owned_task_is_repaired_once_and_repeated_setup_is_idle(setup, monkeypatch):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks)
    tasks.installed = False
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    assert module.inspect_reporting(tool, root)["status"] == "needs_setup"
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "ready" and result["changed"] is True
    assert tasks.calls.count("install") == 1
    assert result["initial_upload"]["status"] == "no_data"
    assert module.prepare_reporting(tool, root)["changed"] is False
    assert tasks.calls.count("install") == 1


@pytest.mark.parametrize("field", ["matches_registration", "enabled", "daily", "matches_time", "current_entry"])
def test_stale_or_disabled_daily_task_needs_setup(setup, monkeypatch, field):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks)
    status = tasks.run("status", tool)
    status[field] = False
    monkeypatch.setattr(module.schedule, "run", lambda *args, **kwargs: status)
    assert module.inspect_reporting(tool, root)["status"] == "needs_setup"


def test_foreign_task_and_scheduler_permission_failures_are_not_overwritten(setup, monkeypatch):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks)
    tasks.failure = module.NodeError("USAGE_SCHEDULE_CONFLICT", "Unrelated task")
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "blocked"
    assert result["diagnostics"][0]["code"] == "USAGE_SCHEDULE_CONFLICT"
    assert "install" not in tasks.calls


def test_account_multi_root_checks_and_repairs_only_one_daily_task(setup, monkeypatch):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks, time="09:00")
    other = root.parent / "second-library"
    other.mkdir()
    (other / "config.yml").write_text("knowledge: test\n")
    (other / "docs-raw").mkdir()
    (other / "knowledge").mkdir()
    saved(module, tool, other, tasks, time="17:30")
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    assert module.inspect_reporting(tool)["status"] == "ready"
    assert tasks.calls == ["status"]
    tasks.calls.clear()
    tasks.installed = False
    result = module.prepare_reporting(tool)
    assert result["status"] == "ready" and tasks.calls.count("install") == 1
    assert tasks.time == "17:30"


def test_setup_configures_and_records_offline_first_upload_as_deferred(setup, monkeypatch):
    module, tool, root = setup
    tasks = Tasks()
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    module.reporting.usage.record(root, tool, "search", {"matches": []})
    before = module.reporting.export_snapshots(root, tool, {"knowledge_base_id": "wifi"})["snapshots"][0]["source"]
    sent = []
    def offline(*args, **kwargs):
        sent.append(1)
        raise OSError("receiver offline")
    monkeypatch.setattr(module.reporting, "send_snapshot", offline)
    result = module.prepare_reporting(tool, root, config())
    assert result["status"] == "ready"
    assert result["initial_upload"]["status"] == "deferred"
    assert len(sent) == 1
    assert "private-fixture-token" not in json.dumps(result)
    assert module.inspect_reporting(tool, root)["status"] == "ready"
    after = module.reporting.export_snapshots(root, tool, {"knowledge_base_id": "wifi"})["snapshots"][0]["source"]
    assert before == after


def test_healthy_setup_does_not_upload_or_register_again(setup, monkeypatch):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks)
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    monkeypatch.setattr(module.reporting, "upload", lambda *a, **k: pytest.fail("Healthy setup must not upload again"))
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "ready" and result["changed"] is False
    assert tasks.calls == ["status"]


@pytest.mark.parametrize("code", ["USAGE_SCHEDULE_FAILED", "USAGE_SCHEDULE_UNAVAILABLE"])
def test_unavailable_or_denied_scheduler_is_blocked_without_reinstall(setup, monkeypatch, code):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks)
    tasks.failure = module.NodeError(code, "Scheduler is unavailable")
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    result = module.prepare_reporting(tool, root)
    assert result["status"] == "blocked" and result["diagnostics"][0]["code"] == code
    assert tasks.calls == ["status"]


def test_doctor_does_not_change_saved_configuration_or_retry_offline_receiver(setup, monkeypatch):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks)
    path = module.reporting._database(tool)
    before = path.read_bytes()
    monkeypatch.setattr(module.schedule, "run", tasks.run)
    monkeypatch.setattr(module.reporting, "upload", lambda *args, **kwargs: pytest.fail("Doctor must not upload"))
    result = module.inspect_reporting(tool, root, config(token="different-private-token"))
    assert result["status"] == "needs_setup" and path.read_bytes() == before
    assert "different-private-token" not in json.dumps(result)
    assert "private-fixture-token" not in json.dumps(result)


def test_setup_first_upload_uses_real_http_and_preserves_counts_on_repeat(setup, monkeypatch, tmp_path):
    import threading
    from urllib.request import urlopen
    module, tool, root = setup
    # The receiver is an independent HTTP peer; only this test imports it.
    monkeypatch.syspath_prepend(str(SOURCE.parent / "knowledge-collector"))
    collector = importlib.import_module("himate_knowledge_collector.server")
    credentials = collector.initialize(tmp_path / "receiver")
    server = collector.create_server(tmp_path / "receiver", host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        tasks = Tasks()
        monkeypatch.setattr(module.schedule, "run", tasks.run)
        module.reporting.usage.record(root, tool, "read", {"card_id": "a", "title": "Card A"})
        address = "http://127.0.0.1:" + str(server.server_address[1])
        result = module.prepare_reporting(tool, root, config(collector_url=address, token=credentials["token"]))
        assert result["status"] == "ready" and result["initial_upload"]["status"] == "uploaded"
        assert result["initial_upload"]["results"][0]["uploaded_days"] == 1
        assert credentials["token"] not in json.dumps(result)
        assert module.prepare_reporting(tool, root)["changed"] is False
        assert tasks.calls.count("install") == 1
        with urlopen(address + "/api/summary?days=7") as response:
            summary = json.load(response)
        assert summary["totals"]["reads"] == 1
        assert summary["rankings"]["reads"][0]["card_id"] == "a"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("has_other_profile", [False, True])
def test_unconfigured_ordinary_doctor_layout_does_not_require_knowledge_directory(setup, monkeypatch, has_other_profile):
    module, tool, root = setup
    if has_other_profile:
        tasks = Tasks()
        saved(module, tool, root, tasks, enabled=False)
    skeleton = root.parent / "ordinary-doctor-root"
    skeleton.mkdir()
    (skeleton / "config.yml").write_text("knowledge: test\n")
    (skeleton / "docs-raw").mkdir()
    def no_reporting_root(*args, **kwargs):
        raise AssertionError("An unconfigured root must retain ordinary doctor's layout contract")
    monkeypatch.setattr(module.reporting, "_root", no_reporting_root)
    result = module.inspect_reporting(tool, skeleton)
    assert result["status"] == "not_configured" and not result["required"]


def test_explicit_configuration_and_saved_profiles_still_require_reporting_root(setup, monkeypatch):
    module, tool, root = setup
    tasks = Tasks()
    saved(module, tool, root, tasks, enabled=False)
    def remote_root(*args, **kwargs):
        raise module.NodeError("USAGE_REPORTING_REMOTE_REQUIRED", "Use existing SSH execution target")
    monkeypatch.setattr(module.reporting, "_root", remote_root)
    assert module.inspect_reporting(tool, root)["diagnostics"][0]["code"] == "USAGE_REPORTING_REMOTE_REQUIRED"
    other = root.parent / "new-reporting-root"
    other.mkdir()
    assert module.inspect_reporting(tool, other, config())["diagnostics"][0]["code"] == "USAGE_REPORTING_REMOTE_REQUIRED"
