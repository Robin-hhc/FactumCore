"""One account-owned daily upload task; no MCP process or credentials required."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from uuid import uuid4
import xml.etree.ElementTree as ET

from .protocol import NodeError
from .usage import account_file


DEFAULT_TIME = "08:00"
OWNER = "himate-knowledge-usage"
TASK_NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"
ET.register_namespace("", TASK_NAMESPACE)


def _context(tool_root):
    root = Path(tool_root).resolve(strict=True)
    state = account_file(root, "usage-schedule.json").parent
    identity = hashlib.sha256(os.path.normcase(str(state)).encode("utf-8")).hexdigest()[:16]
    return root, state, "HiMate-Knowledge-Usage-" + identity


def _receipt_path(state):
    path = state / "usage-schedule.json"
    if path.is_symlink() or (path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "每日任务登记不能使用链接文件")
    return path


def _receipt(state):
    try:
        result = json.loads(_receipt_path(state).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise NodeError("USAGE_SCHEDULE_FAILED", "无法读取每日上报任务登记，请检查工具状态目录") from error
    if not isinstance(result, dict) or result.get("owner") != OWNER or result.get("schema_version") != "1.0":
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "每日任务登记不属于当前工具，未修改系统任务")
    return result


def _save(state, value):
    target = _receipt_path(state)
    temporary = state / ("usage-schedule-" + uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True)
            stream.write("\n")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _locked(state):
    state.mkdir(parents=True, exist_ok=True)
    path = state / "usage-schedule.lock"
    if path.is_symlink() or (path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "每日任务锁不能使用链接文件")
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise NodeError("USAGE_SCHEDULE_BUSY", "另一个进程正在配置每日上报任务，请稍后重试") from error
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _time(value):
    if not isinstance(value, str) or re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value) is None:
        raise NodeError("INVALID_USAGE_SCHEDULE", "每日上报时间必须是 HH:MM，例如 08:00")
    return value


def _argv(root, value, platform):
    if value is None:
        # Resolving a venv's interpreter symlink switches its dependency context
        # to the base Python. Keep the installed interpreter's absolute spelling.
        executable = Path(os.path.abspath(sys.executable))
        if platform == "win32":
            windowless = executable.with_name("pythonw.exe")
            if not windowless.is_file():
                raise NodeError("USAGE_SCHEDULE_UNAVAILABLE", "Windows 每日后台上报需要同一 Python 安装中的 pythonw.exe")
            executable = windowless
        value = [str(executable), "-E", "-B", str(root / "knowledge.py"), "usage", "run", "--json"]
    if (not isinstance(value, (list, tuple)) or len(value) != 7
            or any(not isinstance(item, str) or any(char in item for char in "\0\r\n") for item in value)
            or list(value[1:3]) != ["-E", "-B"] or list(value[4:]) != ["usage", "run", "--json"]
            or not Path(value[0]).is_absolute() or not Path(value[0]).is_file()
            or not Path(value[3]).is_absolute() or Path(value[3]).resolve() != root / "knowledge.py"
            or not (root / "knowledge.py").is_file()):
        raise NodeError("INVALID_USAGE_SCHEDULE", "每日任务仅能运行当前工具的绝对路径 usage run 入口")
    return list(value)


def _execute(runner, argv, *, input=None):
    try:
        return runner(argv, input=input, text=True, capture_output=True, timeout=20, check=False)
    except FileNotFoundError as error:
        raise NodeError("USAGE_SCHEDULE_UNAVAILABLE", "执行端缺少系统任务工具；Windows 需要任务计划程序，Linux 需要 crontab") from error
    except (OSError, subprocess.SubprocessError) as error:
        raise NodeError("USAGE_SCHEDULE_FAILED", "系统任务操作未完成，请检查当前账户的调度权限后重试") from error


def _checked(runner, argv, *, input=None):
    result = _execute(runner, argv, input=input)
    if result.returncode:
        raise NodeError("USAGE_SCHEDULE_FAILED", "无法配置每日上报任务，请检查当前账户的系统调度权限")
    return result.stdout


def _schtasks():
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/schtasks.exe")


def _windows_query(runner, name):
    result = _execute(runner, [_schtasks(), "/Query", "/TN", name, "/XML"])
    if result.returncode:
        if re.search(r"cannot find|does not exist|找不到指定|不存在", result.stderr or result.stdout or "", re.I):
            return None
        raise NodeError("USAGE_SCHEDULE_FAILED", "无法检查每日上报任务，请检查当前账户的任务计划权限")
    try:
        return ET.fromstring(result.stdout)
    except ET.ParseError as error:
        raise NodeError("USAGE_SCHEDULE_FAILED", "任务计划程序未返回有效的任务登记") from error


def _task_value(task, tag):
    selected = task.find(".//{" + TASK_NAMESPACE + "}" + tag)
    return selected.text if selected is not None else None


def _windows_owned(task, name):
    # Task Scheduler rewrites URI to the registered task path. Description is
    # retained, so use it as the ownership marker together with that path.
    return (_task_value(task, "URI") == "\\" + name
            and _task_value(task, "Description") == OWNER + ":" + name)


def _windows_identity():
    # Read the actual process account, independent of USERNAME/USERDOMAIN.
    command = str(Path(_schtasks()).with_name("whoami.exe"))
    try:
        result = subprocess.run([command, "/user", "/fo", "csv", "/nh"], capture_output=True,
                                encoding="utf-8", errors="replace", timeout=8, check=False,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        sid = re.search(r'"(S-1-[0-9-]+)"', result.stdout, re.I)
        if result.returncode == 0 and sid:
            return sid[1].casefold()
    except (OSError, subprocess.SubprocessError):
        pass
    raise NodeError("USAGE_SCHEDULE_FAILED", "无法核对当前任务执行账户，请检查系统身份查询权限。")


def _windows_user_sid(name):
    if re.fullmatch(r"S-1-[0-9-]+", name or "", re.I):
        return name.casefold()
    if not name:
        return None
    # Task Scheduler may return a SID or a domain-qualified username.
    import ctypes
    from ctypes import wintypes
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    lookup = api.LookupAccountNameW
    lookup.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPVOID,
                       ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR,
                       ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
    lookup.restype = wintypes.BOOL
    sid_size, domain_size, kind = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    lookup(None, name, None, ctypes.byref(sid_size), None, ctypes.byref(domain_size), ctypes.byref(kind))
    if not sid_size.value or sid_size.value > 4096 or domain_size.value > 32768:
        return None
    sid, domain = ctypes.create_string_buffer(sid_size.value), ctypes.create_unicode_buffer(domain_size.value)
    if not lookup(None, name, sid, ctypes.byref(sid_size), domain, ctypes.byref(domain_size), ctypes.byref(kind)):
        return None
    converted = wintypes.LPWSTR()
    convert = api.ConvertSidToStringSidW
    convert.argtypes = [wintypes.LPVOID, ctypes.POINTER(wintypes.LPWSTR)]
    convert.restype = wintypes.BOOL
    if not convert(sid, ctypes.byref(converted)):
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [wintypes.LPVOID]
    kernel.LocalFree.restype = wintypes.LPVOID
    try:
        return converted.value.casefold()
    finally:
        kernel.LocalFree(ctypes.cast(converted, wintypes.LPVOID))


def _windows_xml(name, command, selected_time):
    tag = lambda value: "{" + TASK_NAMESPACE + "}" + value
    root = ET.Element(tag("Task"), version="1.4")
    registration = ET.SubElement(root, tag("RegistrationInfo"))
    ET.SubElement(registration, tag("Author")).text = "HiMate Knowledge"
    ET.SubElement(registration, tag("URI")).text = "\\" + name
    ET.SubElement(registration, tag("Description")).text = OWNER + ":" + name
    triggers = ET.SubElement(root, tag("Triggers"))
    daily = ET.SubElement(triggers, tag("CalendarTrigger"))
    ET.SubElement(daily, tag("StartBoundary")).text = datetime.now().date().isoformat() + "T" + selected_time + ":00"
    ET.SubElement(daily, tag("Enabled")).text = "true"
    ET.SubElement(ET.SubElement(daily, tag("ScheduleByDay")), tag("DaysInterval")).text = "1"
    principals = ET.SubElement(root, tag("Principals"))
    principal = ET.SubElement(principals, tag("Principal"), id="Author")
    username = getpass.getuser()
    account_domain = os.environ.get("USERDOMAIN")
    ET.SubElement(principal, tag("UserId")).text = account_domain + "\\" + username if account_domain else username
    ET.SubElement(principal, tag("LogonType")).text = "InteractiveToken"
    ET.SubElement(principal, tag("RunLevel")).text = "LeastPrivilege"
    settings = ET.SubElement(root, tag("Settings"))
    for key, value in (("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
                       ("StopIfGoingOnBatteries", "false"), ("StartWhenAvailable", "true"),
                       ("Enabled", "true"), ("Hidden", "true"), ("ExecutionTimeLimit", "PT30M")):
        ET.SubElement(settings, tag(key)).text = value
    actions = ET.SubElement(root, tag("Actions"), Context="Author")
    action = ET.SubElement(actions, tag("Exec"))
    ET.SubElement(action, tag("Command")).text = command[0]
    ET.SubElement(action, tag("Arguments")).text = subprocess.list2cmdline(command[1:])
    return ET.tostring(root, encoding="unicode", xml_declaration=False)


def _windows(action, state, name, command, selected_time, receipt, runner):
    task = _windows_query(runner, name)
    if task is not None and not _windows_owned(task, name):
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "同名系统任务不属于当前工具，未覆盖或删除")
    if action == "status":
        installed = task is not None
        result = {"installed": installed}
        if installed:
            tag = lambda value: "{" + TASK_NAMESPACE + "}" + value
            actions, triggers = task.find(tag("Actions")), task.find(tag("Triggers"))
            daily = triggers.find(tag("CalendarTrigger")) if triggers is not None else None
            boundary = daily.find(tag("StartBoundary")) if daily is not None else None
            try:
                clock = datetime.fromisoformat(boundary.text.replace("Z", "+00:00")).strftime("%H:%M")
            except (AttributeError, TypeError, ValueError):
                clock = None
            settings = task.find(tag("Settings"))
            # Native Task Scheduler omits Enabled when it equals its true default.
            enabled = lambda parent: parent is not None and parent.findtext(tag("Enabled"), "true") in {"true", "1"}
            principals = task.find(tag("Principals"))
            principal = principals.find(tag("Principal")) if principals is not None else None
            account_matches = (principal is not None and len(principals) == 1
                and principal.findtext(tag("LogonType")) == "InteractiveToken"
                and principal.findtext(tag("RunLevel"), "LeastPrivilege") == "LeastPrivilege"
                and _windows_user_sid(principal.findtext(tag("UserId"))) == _windows_identity())
            result.update(
                matches_account=account_matches,
                matches_registration=(account_matches and actions is not None and len(actions) == 1
                    and _task_value(task, "Command") == receipt["argv"][0]
                    and _task_value(task, "Arguments") == subprocess.list2cmdline(receipt["argv"][1:])),
                enabled=enabled(settings) and enabled(daily),
                daily=(triggers is not None and len(triggers) == 1 and daily is not None
                    and daily.findtext(tag("ScheduleByDay") + "/" + tag("DaysInterval")) == "1"
                    and daily.findtext(tag("Repetition") + "/" + tag("Interval")) is None),
                matches_time=clock == receipt["time"],
            )
        return result
    if action == "remove":
        if task is not None:
            _checked(runner, [_schtasks(), "/Delete", "/TN", name, "/F"])
        return {"installed": False}
    xml_file = state / ("usage-task-" + uuid4().hex + ".xml")
    try:
        xml_file.write_text(_windows_xml(name, command, selected_time), encoding="utf-8")
        _checked(runner, [_schtasks(), "/Create", "/TN", name, "/XML", str(xml_file), "/F"])
    finally:
        xml_file.unlink(missing_ok=True)
    actual = _windows_query(runner, name)
    if actual is None or not _windows_owned(actual, name):
        raise NodeError("USAGE_SCHEDULE_FAILED", "系统任务创建后无法确认，请重新检查任务计划程序")
    return {"installed": True}


def _cron_text(runner):
    result = _execute(runner, ["crontab", "-l"])
    if result.returncode:
        if re.search(r"no crontab|没有.*crontab|无.*crontab", result.stderr or "", re.I):
            return ""
        raise NodeError("USAGE_SCHEDULE_FAILED", "无法读取当前账户的 crontab，请检查系统调度权限")
    return result.stdout


def _cron_parts(current, name):
    begin, end = "# BEGIN " + name + "\n", "# END " + name + "\n"
    if current.count(begin) > 1 or current.count(end) > 1 or (begin in current) != (end in current):
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "每日上报任务区块不完整，未修改其他系统任务")
    if begin not in current:
        return current, "", ""
    start, finish = current.index(begin), current.index(end) + len(end)
    if current.index(end) < start:
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "每日上报任务区块顺序无效，未修改系统任务")
    return current[:start], current[start:finish], current[finish:]


def _cron_content(state, name, command, selected_time):
    hour, minute = selected_time.split(":")
    environment = ["env", "HOME=" + str(Path.home()), "USERPROFILE=" + os.environ.get("USERPROFILE", str(Path.home()))]
    shell = "cd " + shlex.quote(str(state)) + " && " + shlex.join(environment + command)
    shell += " >> " + shlex.quote(str(state / "usage-upload.log")) + " 2>&1"
    # cron treats percent specially before parsing shell quotes.
    shell = shell.replace("%", "\\%")
    return "# BEGIN " + name + "\n" + f"{int(minute)} {int(hour)} * * * " + shell + "\n# END " + name + "\n"


def _linux(action, state, name, command, selected_time, receipt, runner):
    current = _cron_text(runner)
    prefix, block, suffix = _cron_parts(current, name)
    # An otherwise empty pair of our own markers is a deleted job, not an
    # edited job. Keep both sides of the surrounding crontab intact.
    empty = block and receipt and not any(line.strip() for line in block.splitlines()[1:-1])
    if block and not empty and (not receipt or block != receipt.get("content")):
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "每日上报区块已被修改，请先核对当前账户的 crontab")
    if action == "status":
        lines = block.splitlines()
        fields = lines[1].split(maxsplit=5) if len(lines) == 3 else []
        hour, minute = receipt["time"].split(":")
        return {"installed": bool(block and not empty), "matches_registration": bool(block and not empty),
                "enabled": bool(fields) and not lines[1].startswith("#"),
                "daily": len(fields) == 6 and fields[2:5] == ["*", "*", "*"],
                "matches_time": len(fields) == 6 and fields[:2] == [str(int(minute)), str(int(hour))]}
    if action == "remove":
        if block:
            _checked(runner, ["crontab", "-"], input=prefix + suffix)
        return {"installed": False}
    if not block and prefix and not prefix.endswith("\n"):
        prefix += "\n"
    content = _cron_content(state, name, command, selected_time)
    _checked(runner, ["crontab", "-"], input=prefix + content + suffix)
    _, actual, _ = _cron_parts(_cron_text(runner), name)
    if actual != content:
        raise NodeError("USAGE_SCHEDULE_FAILED", "crontab 写入后无法确认每日任务，请重新检查")
    return {"installed": True, "content": content}


def run(action, tool_root, *, time=DEFAULT_TIME, argv=None, runner=None, platform=None):
    """Install, inspect or remove this account's daily uploader task.

    runner is a subprocess.run-compatible callable for isolated OS acceptance.
    No collector address, token or knowledge-root path is included in the action.
    """
    if action not in {"install", "status", "remove"}:
        raise NodeError("INVALID_USAGE_SCHEDULE", "每日上报任务支持 install、status 或 remove")
    selected_time = _time(time)
    selected_platform = platform or sys.platform
    if selected_platform not in {"win32", "linux"}:
        raise NodeError("USAGE_SCHEDULE_UNAVAILABLE", "每日上报暂仅支持 Windows 和 Linux")
    root, state, name = _context(tool_root)
    receipt = _receipt(state)
    if receipt and (receipt.get("task_name") != name or receipt.get("platform") != selected_platform):
        raise NodeError("USAGE_SCHEDULE_CONFLICT", "每日任务登记与当前执行账户或系统不一致")
    result = {"installed": False, "task_name": name, "platform": selected_platform,
              "backend": "task_scheduler" if selected_platform == "win32" else "cron", "timezone": "system"}
    if action == "status":
        result.update(matches_registration=False, enabled=False, daily=False,
                      matches_time=False, current_entry=False)
    if action in {"status", "remove"} and receipt is None:
        return result
    command = _argv(root, argv, selected_platform) if action == "install" else receipt["argv"]
    handler = _windows if selected_platform == "win32" else _linux
    runner = runner or subprocess.run
    if action == "status":
        _time(receipt["time"])
        return {**result, "time": receipt["time"], "argv": command,
                "current_entry": command == _argv(root, argv, selected_platform),
                **handler(action, state, name, command, selected_time, receipt, runner)}
    with _locked(state):
        receipt = _receipt(state)
        update = handler(action, state, name, command, selected_time, receipt, runner)
        if action == "remove":
            _receipt_path(state).unlink(missing_ok=True)
            return {**result, **update}
        registered = {**result, **update, "time": selected_time, "argv": command,
                      "owner": OWNER, "schema_version": "1.0"}
        _save(state, registered)
        return {key: value for key, value in registered.items()
                if key not in {"owner", "schema_version", "content"}}
