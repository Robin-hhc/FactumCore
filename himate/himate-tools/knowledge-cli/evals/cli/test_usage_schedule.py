"""Public daily scheduler adapter, with owned fixtures and no real OS tasks."""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import pytest


SOURCE = Path(__file__).resolve().parents[2]


@pytest.fixture
def schedule(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE / "runtime"))
    account = tmp_path / "account"
    account.mkdir()
    monkeypatch.setenv("HOME", str(account))
    monkeypatch.setenv("USERPROFILE", str(account))
    module = importlib.import_module("himate_knowledge.usage_schedule")
    monkeypatch.setattr(module, "_windows_identity", lambda: "s-1-5-21-1000")
    monkeypatch.setattr(module, "_windows_user_sid", lambda name:
        name.casefold() if name and name.upper().startswith("S-1-") else "s-1-5-21-1000" if name else None)
    return module


@pytest.fixture
def tool(tmp_path):
    root = tmp_path / "tools R&D 中文 space"
    root.mkdir()
    (root / "knowledge.py").write_text("# trusted test launcher\n", encoding="utf-8")
    (root / ".install.json").write_text(json.dumps({"package": "@himate/knowledge-cli"}), encoding="utf-8")
    return root


def argv(tool):
    executable = tool / "python executable.exe"
    executable.write_bytes(b"test-only executable")
    return [str(executable), "-E", "-B", str(tool / "knowledge.py"), "usage", "run", "--json"]


class WindowsTasks:
    def __init__(self):
        self.tasks = {}
        self.calls = []
        self.fail_create = False
        self.fail_delete = False
        self.query_error = None

    def __call__(self, command, **options):
        assert options["capture_output"] and options["text"] and options["timeout"] <= 30
        self.calls.append((command, options))
        action = command[1].lower()
        name = command[command.index("/TN") + 1]
        if action == "/query":
            if self.query_error:
                return subprocess.CompletedProcess(command, 1, "", self.query_error)
            if name not in self.tasks:
                return subprocess.CompletedProcess(command, 1, "", "ERROR: The system cannot find the file specified.")
            return subprocess.CompletedProcess(command, 0, self.tasks[name], "")
        if action == "/create":
            if self.fail_create:
                return subprocess.CompletedProcess(command, 1, "", "ERROR: Access is denied.")
            task = ET.fromstring(Path(command[command.index("/XML") + 1]).read_text(encoding="utf-8"))
            # Native Task Scheduler normalizes RegistrationInfo.URI; it is
            # not an arbitrary owner field even when creation accepts one.
            task.find('.//{*}URI').text = '\\' + name
            self.tasks[name] = ET.tostring(task, encoding='unicode')
            return subprocess.CompletedProcess(command, 0, "SUCCESS", "")
        if action == "/delete":
            if self.fail_delete:
                return subprocess.CompletedProcess(command, 1, "", "ERROR: Access is denied.")
            self.tasks.pop(name, None)
            return subprocess.CompletedProcess(command, 0, "SUCCESS", "")
        raise AssertionError(command)


class CronTasks:
    def __init__(self, current=""):
        self.current = current
        self.calls = []
        self.fail_write = False

    def __call__(self, command, **options):
        self.calls.append((command, options))
        if command[-1] == "-l":
            return subprocess.CompletedProcess(command, 0 if self.current else 1,
                                               self.current, "" if self.current else "no crontab for test-account")
        assert command[-1] == "-"
        if self.fail_write:
            return subprocess.CompletedProcess(command, 1, "", "permission denied")
        self.current = options["input"]
        return subprocess.CompletedProcess(command, 0, "", "")


def test_status_of_unconfigured_account_is_read_only(schedule, tool):
    def unexpected(*args, **kwargs):
        raise AssertionError("A new account has no registered OS task to query")
    result = schedule.run("status", tool, runner=unexpected, platform="win32")
    assert result["installed"] is False
    assert not (tool / "state").exists()


def test_windows_registers_daily_task_with_quoted_stable_argv(schedule, tool):
    tasks, command = WindowsTasks(), argv(tool)
    result = schedule.run("install", tool, argv=command, runner=tasks, platform="win32")
    assert result["installed"] is True and result["time"] == "08:00"
    assert len(tasks.tasks) == 1
    xml = ET.fromstring(tasks.tasks[result["task_name"]])
    namespace = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    assert xml.find(".//t:Command", namespace).text == command[0]
    arguments = xml.find(".//t:Arguments", namespace).text
    assert arguments == subprocess.list2cmdline(command[1:])
    assert "--json" in arguments and "usage run" in arguments
    assert xml.find(".//t:DaysInterval", namespace).text == "1"
    assert xml.find(".//t:StartBoundary", namespace).text.endswith("T08:00:00")
    assert xml.find(".//t:StartWhenAvailable", namespace).text == "true"
    assert xml.find(".//t:Hidden", namespace).text == "true"
    assert xml.find(".//t:MultipleInstancesPolicy", namespace).text == "IgnoreNew"
    # Use the same synthetic Windows launcher for both calls on POSIX hosts.
    status = schedule.run("status", tool, argv=command, runner=tasks, platform="win32")
    assert status["installed"] is True and status["time"] == "08:00"
    assert status["argv"] == command
    assert status["current_entry"] is True


def test_default_windows_action_uses_pythonw_when_available(schedule, tool, monkeypatch):
    python = tool / "python.exe"
    python.write_bytes(b"test")
    windowless = tool / "pythonw.exe"
    windowless.write_bytes(b"test")
    monkeypatch.setattr(schedule.sys, "executable", str(python))
    tasks = WindowsTasks()
    result = schedule.run("install", tool, runner=tasks, platform="win32")
    assert result["argv"] == [str(windowless), "-E", "-B", str(tool / "knowledge.py"), "usage", "run", "--json"]


def test_windows_task_uses_one_account_separator(schedule, tool, monkeypatch):
    monkeypatch.setenv('USERDOMAIN', 'TEAM-PC')
    monkeypatch.setattr(schedule.getpass, 'getuser', lambda: 'worker')
    tasks = WindowsTasks()
    result = schedule.run('install', tool, argv=argv(tool), runner=tasks, platform='win32')
    xml = ET.fromstring(tasks.tasks[result['task_name']])
    assert xml.find('.//{*}UserId').text == 'TEAM-PC\\worker'


@pytest.mark.skipif(os.name == "nt", reason="POSIX venv interpreter symlink")
def test_linux_preserves_virtualenv_interpreter_path(schedule, tool, monkeypatch):
    interpreter = tool / "venv-python"
    interpreter.symlink_to(schedule.sys.executable)
    monkeypatch.setattr(schedule.sys, "executable", str(interpreter))
    result = schedule.run("install", tool, runner=CronTasks(), platform="linux")
    assert result["argv"][0] == str(interpreter)


def test_windows_reinstall_updates_one_task_and_remove_only_that_task(schedule, tool):
    tasks, command = WindowsTasks(), argv(tool)
    first = schedule.run("install", tool, argv=command, runner=tasks, platform="win32")
    tasks.tasks["Unrelated-Team-Task"] = "untouched"
    second = schedule.run("install", tool, time="09:15", argv=command, runner=tasks, platform="win32")
    assert first["task_name"] == second["task_name"]
    assert len(tasks.tasks) == 2 and second["time"] == "09:15"
    assert schedule.run("remove", tool, runner=tasks, platform="win32")["installed"] is False
    assert tasks.tasks == {"Unrelated-Team-Task": "untouched"}
    assert schedule.run("remove", tool, runner=tasks, platform="win32")["installed"] is False


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_daily_registration_is_shared_until_the_last_library_opts_out(schedule, tool, tmp_path, platform):
    reporting = importlib.import_module('himate_knowledge.usage_reporting')
    tasks = WindowsTasks() if platform == 'win32' else CronTasks()
    command = argv(tool)

    def register(action, root, **kwargs):
        return schedule.run(action, root, argv=command, platform=platform, runner=tasks, **kwargs)

    def task_count():
        return len(tasks.tasks) if platform == 'win32' else tasks.current.count('usage run')

    roots = [tmp_path / 'X', tmp_path / 'Y']
    for root in roots:
        root.mkdir()
        (root / 'config.yml').write_text('knowledge: test\n', encoding='utf-8')
        (root / 'docs-raw').mkdir()
        (root / 'knowledge').mkdir()
        reporting.configure(root, tool, {'collector_url': 'http://127.0.0.1:1', 'token': 'a' * 48,
                                         'knowledge_base_id': root.name, 'environment': 'test', 'schedule': True},
                            scheduler=register)
        assert task_count() == 1
    reporting.configure(roots[0], tool, {'schedule': False}, scheduler=register)
    assert task_count() == 1
    reporting.configure(roots[1], tool, {'schedule': False}, scheduler=register)
    assert task_count() == 0


def test_windows_failed_registration_is_not_saved_as_installed(schedule, tool):
    tasks = WindowsTasks()
    tasks.fail_create = True
    with pytest.raises(ValueError) as failure:
        schedule.run("install", tool, argv=argv(tool), runner=tasks, platform="win32")
    assert failure.value.code == "USAGE_SCHEDULE_FAILED"
    assert not tasks.tasks
    assert schedule.run("status", tool, runner=tasks, platform="win32")["installed"] is False


def test_windows_query_permission_failure_does_not_overwrite_existing_task(schedule, tool):
    tasks = WindowsTasks()
    tasks.query_error = "ERROR: Access is denied."
    with pytest.raises(ValueError) as failure:
        schedule.run("install", tool, argv=argv(tool), runner=tasks, platform="win32")
    assert failure.value.code == "USAGE_SCHEDULE_FAILED"
    assert all(command[1].lower() != "/create" for command, _ in tasks.calls)


def test_windows_does_not_overwrite_foreign_task(schedule, tool):
    tasks = WindowsTasks()
    result = schedule.run("install", tool, argv=argv(tool), runner=tasks, platform="win32")
    tasks.tasks[result["task_name"]] = "<Task><RegistrationInfo><URI>unrelated</URI></RegistrationInfo></Task>"
    with pytest.raises(ValueError) as failure:
        schedule.run("install", tool, argv=argv(tool), runner=tasks, platform="win32")
    assert failure.value.code == "USAGE_SCHEDULE_CONFLICT"
    with pytest.raises(ValueError):
        schedule.run("remove", tool, runner=tasks, platform="win32")
    assert tasks.tasks[result["task_name"]].endswith("</Task>")


def test_linux_cron_keeps_other_entries_and_quotes_paths(schedule, tool):
    current = "MAILTO=ops@example.invalid\n5 1 * * * /srv/existing-job\n"
    tasks, command = CronTasks(current), argv(tool)
    result = schedule.run("install", tool, time="09:17", argv=command, runner=tasks, platform="linux")
    assert result["backend"] == "cron" and result["installed"] is True
    assert tasks.current.startswith(current)
    assert "17 9 * * * " in tasks.current
    assert "'" in tasks.current and "tools R&D 中文 space" in tasks.current
    assert "usage run --json" in tasks.current
    assert "HOME=" in tasks.current
    assert schedule.run("status", tool, runner=tasks, platform="linux")["installed"] is True
    schedule.run("install", tool, time="18:30", argv=command, runner=tasks, platform="linux")
    assert tasks.current.count("# BEGIN HiMate-Knowledge-Usage-") == 1
    assert "30 18 * * * " in tasks.current
    schedule.run("remove", tool, runner=tasks, platform="linux")
    assert tasks.current == current


def test_linux_restores_deleted_line_without_changing_other_entries(schedule, tool):
    other = "5 1 * * * /srv/other-job\n"
    tasks = CronTasks(other)
    def invoke(action):
        return schedule.run(action, tool, argv=argv(tool), runner=tasks, platform="linux")
    invoke("install")
    expected = tasks.current
    assert "0 8 * * * " in expected
    tasks.current = "".join(line for line in expected.splitlines(keepends=True) if not line.startswith("0 8 "))
    assert not invoke("status")["installed"]
    invoke("install")
    assert tasks.current == expected
    tasks.current = expected.replace("0 8 *", "0 7 *")
    with pytest.raises(ValueError) as conflict:
        invoke("install")
    assert conflict.value.code == "USAGE_SCHEDULE_CONFLICT"
    assert tasks.current.startswith(other + "# BEGIN ") and "0 7 *" in tasks.current


def test_linux_cron_escapes_percent_before_cron_shell_processing(schedule, tool):
    command = argv(tool)
    special = tool / "python%name"
    special.write_bytes(b"test")
    command[0] = str(special)
    tasks = CronTasks()
    schedule.run("install", tool, argv=command, runner=tasks, platform="linux")
    assert "python\\%name" in tasks.current


def test_linux_failed_write_does_not_claim_registered(schedule, tool):
    tasks = CronTasks("# existing\n")
    tasks.fail_write = True
    with pytest.raises(ValueError) as failure:
        schedule.run("install", tool, argv=argv(tool), runner=tasks, platform="linux")
    assert failure.value.code == "USAGE_SCHEDULE_FAILED"
    assert tasks.current == "# existing\n"
    assert schedule.run("status", tool, runner=tasks, platform="linux")["installed"] is False


def test_missing_linux_crontab_reports_prerequisite(schedule, tool):
    def missing(*args, **kwargs):
        raise FileNotFoundError("crontab")
    with pytest.raises(ValueError) as failure:
        schedule.run("install", tool, argv=argv(tool), runner=missing, platform="linux")
    assert failure.value.code == "USAGE_SCHEDULE_UNAVAILABLE"


@pytest.mark.parametrize("value", ["24:00", "16:60", "4:00", "09:00\n", "bad", None])
def test_invalid_time_never_runs_os_command(schedule, tool, value):
    tasks = WindowsTasks()
    with pytest.raises(ValueError) as failure:
        schedule.run("install", tool, time=value, argv=argv(tool), runner=tasks, platform="win32")
    assert failure.value.code == "INVALID_USAGE_SCHEDULE"
    assert tasks.calls == []


def test_relative_or_secret_bearing_action_is_rejected(schedule, tool):
    tasks = WindowsTasks()
    with pytest.raises(ValueError):
        schedule.run("install", tool, argv=["python", "usage", "run"], runner=tasks, platform="win32")
    with pytest.raises(ValueError):
        schedule.run("install", tool, argv=argv(tool) + ["--token", "secret"], runner=tasks, platform="win32")
    assert tasks.calls == []


@pytest.mark.parametrize("change,field", [("settings-disabled", "enabled"), ("trigger-disabled", "enabled"),
    ("interval", "daily"), ("clock", "matches_time"), ("action", "matches_registration")])
def test_windows_read_only_status_detects_owned_task_drift(schedule, tool, change, field):
    tasks, command = WindowsTasks(), argv(tool)
    first = schedule.run("install", tool, argv=command, runner=tasks, platform="win32")
    xml = ET.fromstring(tasks.tasks[first["task_name"]])
    if change == "settings-disabled": xml.find('.//{*}Settings/{*}Enabled').text = "false"
    if change == "trigger-disabled": xml.find('.//{*}CalendarTrigger/{*}Enabled').text = "false"
    if change == "interval": xml.find('.//{*}DaysInterval').text = "2"
    if change == "clock": xml.find('.//{*}StartBoundary').text = "2026-12-06T09:00:00"
    if change == "action": xml.find('.//{*}Arguments').text += " --unexpected"
    tasks.tasks[first["task_name"]] = ET.tostring(xml, encoding="unicode")
    calls = len(tasks.calls)
    status = schedule.run("status", tool, argv=command, runner=tasks, platform="win32")
    assert status["installed"] is True and status[field] is False
    assert len(tasks.calls) == calls + 1 and tasks.calls[-1][0][1] == "/Query"
    repaired = schedule.run("install", tool, argv=command, runner=tasks, platform="win32")
    assert repaired["installed"] is True
    status = schedule.run("status", tool, argv=command, runner=tasks, platform="win32")
    assert all(status[key] for key in ("enabled", "daily", "matches_time", "matches_registration", "current_entry"))


def test_status_compares_current_interpreter_without_rewriting_receipt(schedule, tool):
    tasks, command = CronTasks(), argv(tool)
    schedule.run("install", tool, argv=command, runner=tasks, platform="linux")
    current = tasks.current
    other = argv(tool)
    other[0] = str(tool / "upgraded-python")
    Path(other[0]).write_bytes(b"test executable")
    status = schedule.run("status", tool, argv=other, runner=tasks, platform="linux")
    assert status["installed"] is True and status["current_entry"] is False
    assert status["matches_registration"] is True and tasks.current == current


@pytest.mark.parametrize("omit", ["Settings", "CalendarTrigger", "both"])
def test_native_default_enabled_fields_may_be_omitted(schedule, tool, omit):
    tasks, command = WindowsTasks(), argv(tool)
    first = schedule.run("install", tool, argv=command, runner=tasks, platform="win32")
    xml = ET.fromstring(tasks.tasks[first["task_name"]])
    for parent in ("Settings", "CalendarTrigger"):
        if omit in {parent, "both"}:
            node = xml.find('.//{*}' + parent)
            node.remove(node.find('{*}Enabled'))
    tasks.tasks[first["task_name"]] = ET.tostring(xml, encoding="unicode")
    status = schedule.run("status", tool, argv=command, runner=tasks, platform="win32")
    assert all(status[key] for key in ("enabled", "daily", "matches_time", "matches_registration"))


@pytest.mark.parametrize("sid,logon,expected", [
    ("S-1-5-21-1000", "InteractiveToken", True),
    ("S-1-5-18", "ServiceAccount", False),
    ("S-1-5-21-2000", "InteractiveToken", False),
    ("S-1-5-21-1000", "Password", False),
])
def test_task_account_and_logon_must_match_actual_execution_account(schedule, tool, sid, logon, expected):
    tasks, command = WindowsTasks(), argv(tool)
    first = schedule.run("install", tool, argv=command, runner=tasks, platform="win32")
    xml = ET.fromstring(tasks.tasks[first["task_name"]])
    xml.find('.//{*}Principal/{*}UserId').text = sid
    xml.find('.//{*}Principal/{*}LogonType').text = logon
    tasks.tasks[first["task_name"]] = ET.tostring(xml, encoding="unicode")
    status = schedule.run("status", tool, argv=command, runner=tasks, platform="win32")
    assert status["matches_account"] is expected
    assert status["matches_registration"] is expected
