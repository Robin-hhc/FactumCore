#!/usr/bin/env python3
"""Manage reusable test resources and owned acceptance runs; never sweep old data."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time
from uuid import uuid4

SOURCE = Path(__file__).resolve().parents[1]
REQUIREMENTS = SOURCE / "himate/himate-tools/knowledge-cli/runtime/requirements.lock.txt"
RUNNER = SOURCE / "himate/himate-tools/knowledge-cli/evals/run_acceptance.py"
SCHEMA = 1
DIRECTORIES = ("envs", "fixtures", "hosts", "runs", "reports")
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z")


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def new_lease():
    """Only the creating caller gets the token. The shared lab only sees its digest."""
    token = secrets.token_hex(32)
    return token, sha256(token.encode()).hexdigest()


def verify_lease(row, token):
    expected = row.get("lease_digest")
    if (not token or not isinstance(expected, str) or not expected.isascii()
            or not compare_digest(expected, sha256(token.encode()).hexdigest())):
        raise ValueError("Missing or mismatched run token. Keep this run for its owner")


def current_agent():
    # Ordinary test runs are single-command. Distinguish sessions sharing one OS account.
    identity = (os.environ.get("FACTUM_AGENT_ID") or os.environ.get("CODEX_THREAD_ID")
                or os.environ.get("CODEX_SESSION_ID"))
    return sha256(identity.encode()).hexdigest() if identity else None


def check_agent(row):
    if row.get("agent") and row["agent"] != current_agent():
        raise ValueError("Run belongs to a different agent session")


def no_links(path):
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Linked managed paths are not accepted: " + str(part))


def json_write(path, value):
    temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main_repository():
    try:
        common = subprocess.check_output(["git", "-C", str(SOURCE), "rev-parse", "--git-common-dir"],
                                         text=True, stderr=subprocess.DEVNULL).strip()
        directory = Path(common)
        return (SOURCE / directory if not directory.is_absolute() else directory).resolve().parent
    except (OSError, subprocess.CalledProcessError):
        return SOURCE


def root_path(value):
    raw = value or os.environ.get("FACTUM_TEST_ROOT")
    project = main_repository()
    root = Path(raw) if raw else project / ".lab"
    if not root.is_absolute():
        raise ValueError("Test root must be an absolute path")
    root = Path(os.path.abspath(root))
    if root == Path(root.anchor) or root == project or root in project.parents:
        raise ValueError("Test root must be separate from the source root and its ancestors")
    no_links(root)
    return root


def load_lab(root):
    no_links(root / "lab.json")
    data = json.loads((root / "lab.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA or not data.get("owner_id"):
        raise ValueError("Unrecognized lab registry")
    if Path(data.get("project_root", "")).resolve() != main_repository():
        raise ValueError("Lab belongs to another project")
    for name in DIRECTORIES:
        no_links(root / name)
    return data


class RegistryBusy(ValueError):
    pass


@contextmanager
def registry_lock(root, *, wait=0):
    path = root / ".lab.lock"
    no_links(path)
    deadline = time.monotonic() + wait
    while True:
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise RegistryBusy("Lab registry is being updated; inspect .lab.lock if its owner exited") from None
            time.sleep(0.05)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        path.unlink()


def initialize(root):
    root.mkdir(parents=True, exist_ok=True)
    with registry_lock(root):
        if (root / "lab.json").exists():
            return load_lab(root)
        for name in DIRECTORIES:
            no_links(root / name)
            (root / name).mkdir(exist_ok=True)
        data = {"schema_version": SCHEMA, "owner_id": uuid4().hex,
                "project_root": str(main_repository()), "resources": {}, "defaults": {}}
        json_write(root / "lab.json", data)
        return data


def python_environment():
    # Use the same import/home/site selection for probes and acceptance children.
    selectors = {"FACTUM_RUN_TOKEN", "PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PYTHONNOUSERSITE", "PYTHONSAFEPATH",
                 "PYTHONSTARTUP", "PYTHONPLATLIBDIR", "PYTHONEXECUTABLE", "PYTHONCASEOK",
                 "__PYVENV_LAUNCHER__", "_PYTHON_SYSCONFIGDATA_NAME", "_PYTHON_PROJECT_BASE"}
    return {**{key: value for key, value in os.environ.items() if key.upper() not in selectors},
            "PYTHONDONTWRITEBYTECODE": "1"}


def run_json(command, environment=None):
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=45,
                               env=environment)
    if completed.returncode:
        raise ValueError("Resource probe failed: " + completed.stderr.strip()[-700:])
    return json.loads(completed.stdout)


def probe_python(executable):
    code = """
import importlib.metadata, json, pathlib, platform, sys
from packaging.requirements import Requirement
issues=[]
for line in pathlib.Path(sys.argv[1]).read_text(encoding='utf-8').splitlines():
    line=line.strip()
    if not line or line.startswith('#'): continue
    requirement=Requirement(line)
    if requirement.marker and not requirement.marker.evaluate(): continue
    try: actual=importlib.metadata.version(requirement.name)
    except importlib.metadata.PackageNotFoundError: actual=None
    if actual is None or not requirement.specifier.contains(actual, prereleases=True):
        issues.append({'package':requirement.name,'actual':actual,'expected':str(requirement.specifier)})
paths=sorted({str(pathlib.Path(p).resolve()) for p in [sys.prefix,sys.base_prefix,*sys.path]
              if p and pathlib.Path(p).is_absolute() and pathlib.Path(p).exists()})
print(json.dumps({'version':platform.python_version(),'platform':sys.platform,'arch':platform.machine(),
                  'prefix':sys.prefix,'base_prefix':sys.base_prefix,'external_paths':paths,'issues':issues}))
"""
    data = run_json([str(executable), "-B", "-c", code, str(REQUIREMENTS)], python_environment())
    if tuple(map(int, data["version"].split(".")[:2])) not in [(3, 10), (3, 11), (3, 12)]:
        raise ValueError("Prepared Python must be 3.10, 3.11 or 3.12")
    if data["issues"]:
        raise ValueError("Python does not satisfy requirements lock: " + json.dumps(data["issues"]))
    return {**data, "kind": "python", "executable": str(executable),
            "requirements_sha256": digest(REQUIREMENTS), "owned": False, "read_only": True}


def probe_node(site, executable):
    lock = json.loads((site / "package-lock.json").read_text(encoding="utf-8"))
    package = json.loads((site / "package.json").read_text(encoding="utf-8"))
    modules = (site / "node_modules").resolve(strict=True)
    for name in {**package.get("dependencies", {}), **package.get("devDependencies", {})}:
        expected = lock.get("packages", {}).get("node_modules/" + name, {}).get("version")
        installed = modules / name / "package.json"
        if not expected or not installed.is_file() or json.loads(installed.read_text(encoding="utf-8")).get("version") != expected:
            raise ValueError("Node dependencies do not match package-lock: " + name)
    installed_lock = modules / ".package-lock.json"
    installed_packages = json.loads(installed_lock.read_text(encoding="utf-8")).get("packages", {})
    if not installed_packages:
        raise ValueError("Node installation lock is missing or empty")
    for name, installed in installed_packages.items():
        expected = lock.get("packages", {}).get(name)
        if expected is None or installed.get("version") != expected.get("version") or (
                installed.get("integrity") and expected.get("integrity") and installed["integrity"] != expected["integrity"]):
            raise ValueError("Node installation lock differs from source package-lock: " + name)
    data = run_json([str(executable), "-p", "JSON.stringify({version:process.version,abi:process.versions.modules,platform:process.platform,arch:process.arch})"])
    return {**data, "kind": "node", "executable": str(executable), "site": str(site),
            "node_modules": str(modules), "package_lock_sha256": digest(site / "package-lock.json"),
            "installed_lock_sha256": digest(installed_lock),
            "owned": False, "read_only": True}


def register(root, resource, make_default):
    lock = resource.get("requirements_sha256") or resource["package_lock_sha256"]
    identity = "-".join([resource["kind"], resource["platform"], resource["arch"], resource["version"], lock[:12]])
    with registry_lock(root):
        data = load_lab(root)
        previous = data["resources"].get(identity)
        if previous and any(previous[k] != value for k, value in resource.items() if k in previous):
            raise ValueError("Resource key already describes a different path; keep existing resources stable")
        data["resources"][identity] = resource
        if make_default or resource["kind"] not in data["defaults"]:
            data["defaults"][resource["kind"]] = identity
        json_write(root / "lab.json", data)
    return {"resource_id": identity, **resource}


def checked_id(value):
    if not RUN_ID.fullmatch(value) or value.endswith(".") or Path(value).is_reserved():
        raise ValueError("Run id must be one safe directory name (letters/digits, dot, dash or underscore)")
    return value


def run_paths(root, identity):
    identity = checked_id(identity)
    run, report = root / "runs" / identity, root / "reports" / identity
    no_links(run)
    no_links(report)
    return run, report


def fresh_id():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]


def work_identity(path):
    no_links(path)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        raise ValueError("Cannot verify the identity of the work directory")
    return [info.st_dev, info.st_ino]


def begin_session(root, identity, keep_temp=False):
    """Reserve one new work/report pair. Never adopt a pre-existing directory."""
    identity = identity or fresh_id()
    with registry_lock(root, wait=5):
        data = load_lab(root)
        run, report = run_paths(root, identity)
        if run.exists() or report.exists():
            raise ValueError("Use a new run ID. Existing runs and reports are preserved")
        token, fingerprint = new_lease()
        work = run / "work"
        run.mkdir()
        report.mkdir()
        work.mkdir()
        row = {"schema_version": SCHEMA, "owner_id": data["owner_id"], "run_id": identity,
               "run_dir": str(run), "report_dir": str(report), "purpose": "manual", "agent": current_agent(),
               "status": "prepared", "pinned": keep_temp, "initial_pin": keep_temp,
               "created_at": datetime.now(timezone.utc).isoformat(), "process_cleanup_confirmed": False,
               "work_identity": work_identity(work), "lease_digest": fingerprint}
        json_write(run / "run.json", row)
        json_write(report / "environment.json", row)
        return {"run_id": identity, "work": str(work), "report": str(report), "cleanup_token": token}


def finish_session(root, identity, *, token, purpose, stopped, apply=False, reason=None,
                   evidence=None, release_pin=False):
    """Finalize only the identified experiment. Business results are never altered."""
    with registry_lock(root, wait=5):
        run, report, row = read_run(root, load_lab(root), identity)
        if purpose not in {"manual", "workflow-acceptance"} or row.get("purpose") != purpose:
            raise ValueError("Use the matching run's finish command")
        verify_lease(row, token)
        if not stopped or row["status"] != "prepared" or not report.is_dir():
            raise ValueError("Requires a prepared run, retained report and confirmation of shutdown")
        if row.get("pinned") and not (release_pin and row.get("initial_pin") is True):
            raise ValueError("Run is pinned. Check the retention decision before release")
        if bool(evidence) == bool(reason and reason.strip()) or (reason and token in reason):
            raise ValueError("Supply one retained evidence file or an explicit reason for abandoning the run")
        receipt = {"outcome": "abandoned" if not evidence else "finished",
                   "stopped_confirmed": True, "at": datetime.now(timezone.utc).isoformat()}
        if evidence:
            path = Path(os.path.abspath(report / evidence))
            if not path.is_relative_to(report) or path in (report / "environment.json", report / "cleanup.json"):
                raise ValueError("Evidence must be a separate file inside this run's report")
            no_links(path)
            if not path.is_file() or not path.stat().st_size:
                raise ValueError("Missing or empty evidence file")
            receipt.update(evidence=str(path.relative_to(report)), sha256=digest(path))
        else:
            receipt["reason"] = reason.strip()
        return clean_owned_run(root, identity, apply, stopped_session=row, receipt=receipt)


def read_run(root, data, identity):
    run, report = run_paths(root, identity)
    no_links(run / "run.json")
    manifest = json.loads((run / "run.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA or manifest.get("owner_id") != data["owner_id"] or manifest.get("run_id") != identity:
        raise ValueError("Run ownership is not verified")
    if manifest.get("run_dir") != str(run) or manifest.get("report_dir") != str(report):
        raise ValueError("Run paths differ from the managed layout")
    return run, report, manifest


def code_revision():
    head = subprocess.check_output(["git", "-C", str(SOURCE), "rev-parse", "HEAD"], text=True).strip()
    status = subprocess.check_output(["git", "-C", str(SOURCE), "status", "--porcelain=v1"], text=True).splitlines()
    return {"head": head, "worktree_status": status, "runner_sha256": digest(RUNNER)}


def run_environment(root, run):
    # RunStorage must create work itself. The containing run already exists.
    env = python_environment()
    env.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(run)))
    # Fixtures without their own .git must not discover the outer checkout.
    ceilings = env.get("GIT_CEILING_DIRECTORIES", "")
    if str(root) not in ceilings.split(os.pathsep):
        env["GIT_CEILING_DIRECTORIES"] = str(root) + (os.pathsep + ceilings if ceilings else "")
    return env


def accept(root, args):
    data = load_lab(root)
    key = args.python or data["defaults"].get("python")
    resource = data["resources"].get(key, {})
    if resource.get("kind") != "python" or resource.get("requirements_sha256") != digest(REQUIREMENTS):
        raise ValueError("Register a prepared Python for the current requirements lock first")
    current = probe_python(Path(resource["executable"]))
    if any(current.get(k) != resource.get(k) for k in ["version", "platform", "arch", "external_paths"]):
        raise ValueError("Registered Python environment changed; register a new resource")
    identity = args.run or fresh_id()
    revision = code_revision()
    run, report = run_paths(root, identity)
    manifest = {"schema_version": SCHEMA, "owner_id": data["owner_id"], "run_id": identity,
                "run_dir": str(run), "report_dir": str(report), "status": "running", "pid": os.getpid(),
                "pinned": args.keep_temp, "resource_id": key, "resource": resource, "agent": current_agent(),
                "code_revision": revision, "created_at": datetime.now(timezone.utc).isoformat()}
    with registry_lock(root, wait=5):
        if run.exists() or report.exists():
            raise ValueError("Run id already exists; existing evidence is retained")
        run.mkdir()
        json_write(run / "run.json", manifest)
    command = [resource["executable"], str(RUNNER), "--output-dir", str(report), "--temp-dir", str(run / "work"),
               "--cleanup-temp", "never" if args.keep_temp else "on-success", "--profile", args.profile, "--jobs", str(args.jobs)]
    for name in ["baseline", "capabilities_root"]:
        if getattr(args, name): command += ["--" + name.replace("_", "-"), str(getattr(args, name))]
    if args.groups: command += ["--groups", *args.groups]
    code, error, summary = 2, None, {}
    try:
        code = subprocess.run(command, cwd=SOURCE, env=run_environment(root, run)).returncode
        result = json.loads((report / "summary.json").read_text(encoding="utf-8"))
        if (not isinstance(result, dict) or not isinstance(result.get("passed"), bool)
                or not isinstance(result.get("storage"), dict)
                or result["storage"].get("temp_dir") != str(run / "work")):
            raise ValueError("Runner did not produce a managed storage result")
        summary = result
        if code == 0 and summary["passed"] and not args.keep_temp and (
                summary["storage"].get("cleanup_status") != "removed" or os.path.lexists(run / "work")):
            raise ValueError("Runner did not confirm temporary cleanup; retaining the run")
    except (OSError, ValueError, KeyboardInterrupt) as exc:
        code, error = 2, str(exc) or "Run interrupted"
    finally:
        passed = code == 0 and summary.get("passed") is True
        if not passed and code == 0:
            code = 2
        manifest.update(status="passed" if passed else "failed", pid=None, error=error,
                        process_cleanup_confirmed=error is None and "storage" in summary and not any(
                            g.get("timed_out") or g.get("cleanup_unconfirmed") for g in summary.get("groups", [])),
                        completed_at=datetime.now(timezone.utc).isoformat(), storage=summary.get("storage"))
        # This writer owns the running record. Publish the final state last so
        # pin/clean can never see an ended run without its archived report.
        row = read_run(root, data, identity)[2]
        if row.get("pid") != os.getpid() or row.get("created_at") != manifest["created_at"]:
            raise ValueError("Run registration changed during test")
        report.mkdir(exist_ok=True)
        if (run / "work").is_dir():
            manifest["work_identity"] = work_identity(run / "work")
        json_write(report / "environment.json", manifest)
        json_write(run / "run.json", manifest)
    if passed and not args.keep_temp and manifest["process_cleanup_confirmed"]:
        try:
            with registry_lock(root, wait=5):
                clean_owned_run(root, identity, True, completed_receipt=manifest)
        except RegistryBusy:
            print("Cleanup pending, registry busy: " + str(run), file=sys.stderr)
            json_write(report / "cleanup.json", {"run_id": identity, "applied": False,
                       "reason": "registry_busy", "path": str(run)})
    return code


def windows_process_api():
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel, ctypes.get_last_error


def windows_pid_alive(pid):
    import ctypes
    from ctypes import wintypes
    kernel, last_error = windows_process_api()
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return last_error() != 87  # ERROR_INVALID_PARAMETER means no such process; otherwise retain.
    try:
        code = wintypes.DWORD()
        return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
    finally:
        kernel.CloseHandle(handle)


def pid_alive(pid):
    if pid is None: return False
    try:
        pid = int(pid)
        if pid <= 0 or pid > 0xFFFFFFFF: return True
        if os.name == "nt": return windows_pid_alive(pid)
        os.kill(pid, 0)
        return True
    except (TypeError, ValueError, OverflowError):
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def pin_run(root, identity, release, token=None):
    with registry_lock(root):
        data = load_lab(root)
        run, report, row = read_run(root, data, identity)
        check_agent(row)
        if row.get("lease_digest"):
            verify_lease(row, token)
            row["initial_pin"] = False
        if row.get("status") == "running" or pid_alive(row.get("pid")):
            raise ValueError("Use run --keep-temp before launch; running runs cannot be pinned or released")
        row["pinned"] = not release
        json_write(run / "run.json", row)
        if report.exists(): json_write(report / "environment.json", row)
        return {"run_id": identity, "pinned": row["pinned"]}


def clean(root, identity, apply):
    with registry_lock(root):
        return clean_owned_run(root, identity, apply)


def check_host_references(root, run):
    """A stopped or unpinned persistent host can still depend on a test installation."""
    for directory in (root / "hosts").iterdir():
        if not directory.is_dir():
            continue
        configuration = directory / "launch.json"
        no_links(configuration)
        if not configuration.is_file():
            continue
        host = json.loads(configuration.read_text(encoding="utf-8-sig"))
        if not isinstance(host, dict) or host.get("schemaVersion") != 1:
            raise ValueError("Inspect unrecognized host configuration: " + str(configuration))
        for key in ("site", "home", "data", "executionHome", "codexHome", "codexLauncher",
                    "toolkit", "npmBin", "npmPrefix", "python", "knowledgeRoot", "workspace",
                    "stateFile", "stopFile", "legacyRoot"):
            value = host.get(key)
            if isinstance(value, str) and Path(value).is_absolute():
                location = Path(value).resolve()
                if location.is_relative_to(run):
                    raise ValueError(f"Run overlaps registered host {directory.name} ({key})")


def check_mounts(run):
    # ismount() misses bind mounts of another directory on the same Linux disk.
    if sys.platform.startswith("linux"):
        mounts = Path("/proc/self/mountinfo").read_bytes().splitlines()
        if not mounts:
            raise ValueError("Cannot verify mounted directories")
        for line in mounts:
            fields = line.split()
            if len(fields) < 6:
                raise ValueError("Malformed mountinfo")
            mount = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), fields[4])
            if Path(os.fsdecode(mount)).is_relative_to(run):
                raise ValueError("Mount inside run. Inspect before cleanup")


def remove_readonly_file(operation, name, error):
    # Git creates read-only objects on Windows. Never chmod a shared hardlink.
    if os.name == "nt" and operation in (os.unlink, os.remove) and isinstance(error[1], PermissionError):
        path = Path(name)
        no_links(path)
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & stat.S_IWRITE:
            path.chmod(info.st_mode | stat.S_IWRITE)
            operation(name)
            return
    raise error[1]


def runner_cleanup(manifest, run, report):
    """Only regular CLI runs with a matching receipt may clean test fixtures."""
    storage = manifest.get("storage") or {}
    if (manifest.get("purpose") or not storage.get("owner_sha256")
            or storage.get("cleanup_status") == "removed"):
        return None
    work = run / "work"
    summary = report / "summary.json"
    no_links(summary)
    if (storage.get("work_identity") != manifest.get("work_identity")
            or not manifest.get("work_identity") or storage.get("temp_dir") != str(work)
            or storage.get("report_dir") != str(report)
            or json.loads(summary.read_text(encoding="utf-8")).get("storage") != storage):
        raise ValueError("Runner receipt changed. Keep for inspection")
    # Weekly control archives and manual sessions do not ship the CLI test runner.
    from functools import partial
    from runpy import run_path
    cleanup = run_path(str(RUNNER.parent / "support/run_storage.py"))["cleanup_temporary"]
    return partial(cleanup, work, report, manifest["work_identity"], storage["owner_sha256"])


def traversal_path(path):
    """Use extended names only for Windows tree I/O, never for run identity or receipts."""
    if os.name != "nt" or not path.is_absolute():
        return path
    name = str(path)
    if name.startswith(("\\\\?\\", "\\\\.\\")):
        return path
    return Path("\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name)


def clean_owned_run(root, identity, apply, *, stopped_weekly=None, completed_receipt=None,
                    stopped_session=None, receipt=None):
    data = load_lab(root)
    run, report, manifest = read_run(root, data, identity)
    check_agent(manifest)
    if ((manifest.get("pinned") and stopped_session is None)
            or manifest.get("status") == "running" or pid_alive(manifest.get("pid"))):
        raise ValueError("Pinned or active runs cannot be cleaned")
    if stopped_session is not None:
        if (stopped_session != manifest or not manifest.get("work_identity")
                or set(item.name for item in run.iterdir()) != {"work", "run.json"}):
            raise ValueError("Run contents changed. Keep for inspection")
    elif stopped_weekly is not None:
        if (manifest.get("purpose") != "weekly-beta" or manifest.get("status") != "prepared"
                or manifest.get("storage") != stopped_weekly):
            raise ValueError("Mismatched weekly run")
    elif manifest.get("purpose") or manifest.get("lease_digest") or not manifest.get("process_cleanup_confirmed"):
        raise ValueError("Process cleanup was not confirmed; inspect this run manually")
    elif completed_receipt is None and any(p.name not in {"work", "run.json"} for p in run.iterdir()):
        raise ValueError("Unexpected files outside work. Keep this run for inspection")
    if completed_receipt is not None:
        if (manifest != completed_receipt or manifest["status"] != "passed"
                or (report / "environment.json").read_bytes() != (run / "run.json").read_bytes()):
            raise ValueError("Run receipt changed; inspect before cleanup")
        if any(item.name != "run.json" for item in run.iterdir()):
            print("Retaining unexpected files in " + str(run), file=sys.stderr)
            json_write(report / "cleanup.json", {"run_id": identity, "applied": False,
                       "reason": "unexpected_files", "path": str(run)})
            return
    if "work_identity" in manifest and work_identity(run / "work") != manifest["work_identity"]:
        raise ValueError("Work directory was replaced. Inspect before cleanup")
    check_host_references(root, run)
    if stopped_weekly is None:
        check_mounts(run)
    for resource in data["resources"].values():
        paths = [resource.get(k) for k in ["executable", "node_modules", "site", "prefix", "base_prefix"]]
        paths += resource.get("external_paths", [])
        for value in filter(None, paths):
            path = Path(value).resolve()
            if path == run or run in path.parents or path in run.parents:
                raise ValueError("Run overlaps a registered resource; resources are never cleanup targets")
    cleanup = runner_cleanup(manifest, run, report)
    todo, total = [run], 0
    while todo:
        directory = todo.pop()
        with os.scandir(traversal_path(directory)) as entries:
            for entry in entries:
                if cleanup is not None and directory == run and entry.name == "work":
                    total += cleanup(apply=False)
                    continue
                # Linux npm creates relative bin links into the same disposable
                # prefix. Never traverse them. rmtree removes only the link.
                if stopped_weekly is not None and os.name == "posix" and entry.is_symlink():
                    path = Path(entry.path)
                    if (path.parent.name in {"bin", ".bin"} and not path.readlink().is_absolute()
                            and path.resolve().is_relative_to(run / "work") and path.is_file()):
                        continue
                no_links(Path(entry.path))
                if entry.name == ".git" and entry.is_file(follow_symlinks=False):
                    raise ValueError("Remove linked Git worktrees with git worktree first")
                if entry.is_dir(follow_symlinks=False):
                    if os.path.ismount(entry.path):
                        raise ValueError("Mounted directory in run: " + entry.path)
                    todo.append(Path(entry.path))
                else:
                    # Windows DirEntry may cache old attributes for a second hardlink.
                    info = Path(entry.path).lstat() if os.name == "nt" else entry.stat(follow_symlinks=False)
                    if os.name == "nt" and not info.st_mode & stat.S_IWRITE and info.st_nlink > 1:
                        raise ValueError("Shared read-only file. Inspect before cleanup")
                    total += info.st_size
    result = {"run_id": identity, "path": str(run), "bytes": total, "applied": apply, "report_retained": str(report)}
    if receipt is not None:
        result.update(receipt)
    if apply:
        check_host_references(root, run)
        if read_run(root, data, identity)[2] != manifest:
            raise ValueError("Run changed during inspection")
        no_links(report / "cleanup.json")
        if "work_identity" in manifest and work_identity(run / "work") != manifest["work_identity"]:
            raise ValueError("Work directory changed during inspection")
        report.mkdir(exist_ok=True)
        # Keep the registration for a retry if a file is in use. Never sweep
        # siblings that may have appeared while deleting a large work directory.
        if cleanup is not None:
            cleanup(apply=True)
        elif completed_receipt is None and (run / "work").exists():
            shutil.rmtree(traversal_path(run / "work"), onerror=remove_readonly_file)
        if any(child.name != "run.json" for child in run.iterdir()):
            raise ValueError("Unexpected files appeared. Registration retained")
        (run / "run.json").unlink()
        run.rmdir()
        json_write(report / "cleanup.json", result)
    return result


def directory_usage(directory):
    """Read-only, logical bytes. Do not follow links, take a registry lock or change retention."""
    pending = [traversal_path(directory)]
    size = skipped = 0
    while pending:
        path = pending.pop()
        try:
            info = os.lstat(path)
            # Windows directory mount points are reparse points. Asking for the
            # volume path of every node_modules directory dominates a full scan.
            if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                    or (os.name != "nt" and os.path.ismount(path))):
                skipped += 1
            elif stat.S_ISDIR(info.st_mode):
                with os.scandir(path) as entries:
                    for entry in entries:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            item = entry.stat(follow_symlinks=False)
                            if getattr(item, "st_file_attributes", 0) & 0x400:
                                skipped += 1
                            else:
                                size += item.st_size
                        else:
                            skipped += 1
            elif stat.S_ISREG(info.st_mode):
                size += info.st_size
        except OSError:
            skipped += 1
    return {"logical_bytes": size, "skipped": skipped}


def usage_report(root, runs, data):
    entries = {row["run_id"]: row for row in runs}
    totals = Counter()
    skipped = 0
    for path in (root / "runs").iterdir():
        usage = directory_usage(path)
        skipped += usage["skipped"]
        row = entries.get(path.name)
        if row:
            row.update(usage)
        state = ("pinned" if row["pinned"] else row["status"]) if row else "unmanaged"
        totals[state] += usage["logical_bytes"]
    areas = {p.name: directory_usage(p) for p in root.iterdir() if p.name != "runs" and p.is_dir()}
    referenced = set(data["defaults"].values()) | {row.get("resource_id") for row in runs}
    try:
        records = subprocess.check_output(["git", "-C", str(SOURCE), "worktree", "list", "--porcelain", "-z"],
                                          stderr=subprocess.DEVNULL)
        trees = [os.fsdecode(line[9:]) for line in records.split(b"\0") if line.startswith(b"worktree ")]
    except (OSError, subprocess.CalledProcessError):
        trees = None
    return {"areas": areas, "runs_logical_bytes": dict(totals), "runs_skipped": skipped,
            "git_worktrees": trees,
            "review_resources_without_default_or_run": sorted(set(data["resources"]) - referenced)}


def status(root, *, usage=False):
    data = load_lab(root)
    runs = []
    unmanaged = 0
    review = []
    now = datetime.now(timezone.utc)
    for path in sorted((root / "runs").iterdir()):
        try:
            no_links(path / "run.json")
            if not path.is_dir() or not (path / "run.json").is_file():
                unmanaged += 1
                continue
            _, _, row = read_run(root, data, path.name)
            if not isinstance(row.get("status"), str) or not isinstance(row.get("resource_id"), (str, type(None))):
                raise ValueError("Invalid run status or resource")
            item = {k: row.get(k) for k in ["run_id", "status", "pinned", "resource_id"]}
            storage = row.get("storage")
            stamp = row.get("completed_at") or row.get("created_at") or (storage.get("startedAt") if isinstance(storage, dict) else None)
            try:
                item["age_days"] = (now - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).days
            except (ValueError, AttributeError, TypeError):
                item["age_days"] = None
            if row.get("status") == "running":
                reason = None if pid_alive(row.get("pid")) else "check_interrupted"
            elif row.get("pinned"):
                reason = "pinned"
            elif row.get("status") == "failed":
                reason = "failed"
            elif row.get("status") == "prepared":
                reason = "pending_finish"
            elif any(child.name != "run.json" for child in path.iterdir()):
                reason = "work_retained"
            elif row.get("status") == "passed" and (root / "reports" / path.name / "cleanup.json").is_file():
                reason = "check_cleanup"
            else:
                reason = None
            if reason:
                item["retained"] = reason
                if reason == "check_interrupted" or (item["age_days"] or 0) >= 7:
                    review.append(path.name)
            runs.append(item)
        except (OSError, ValueError):
            unmanaged += 1
    disk = shutil.disk_usage(root)
    hosts = []
    for directory in sorted((root / "hosts").iterdir()):
        configuration = directory / "launch.json"
        try:
            no_links(configuration)
            if not configuration.is_file(): continue
            host = json.loads(configuration.read_text(encoding="utf-8"))
            if isinstance(host, dict) and host.get("schemaVersion") == 1:
                hosts.append({"name": directory.name, "configuration": str(configuration),
                              "port": host.get("port"), "pinned": host.get("pinned", False)})
        except (OSError, ValueError):
            continue
    result = {"root": str(root), "project_root": data["project_root"], "resources": data["resources"],
              "defaults": data["defaults"], "runs": runs, "hosts": hosts, "unmanaged_run_entries": unmanaged,
              "free_bytes": disk.free, "directories": {name: str(root / name) for name in DIRECTORIES},
              "retention": {"review_only": review, "pinned": sum(bool(r["pinned"]) for r in runs),
                            "by_status": dict(Counter(r["status"] for r in runs)),
                            "check_interrupted": [r["run_id"] for r in runs if r.get("retained") == "check_interrupted"]}}
    if usage:
        result["usage"] = usage_report(root, runs, data)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", help="Absolute test root, or FACTUM_TEST_ROOT; default is .lab in the main repository")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("status").add_argument("--usage", action="store_true",
                                               help="Also measure logical sizes (slow, read-only)")
    begin = commands.add_parser("begin", help="Register a new disposable manual test")
    begin.add_argument("--run")
    begin.add_argument("--keep-temp", action="store_true")
    finish = commands.add_parser("finish", allow_abbrev=False, help="Preview or explicitly release a manual test")
    finish.add_argument("--run", required=True)
    finish.add_argument("--stopped", required=True, action="store_true", help="All jobs stopped and evidence saved")
    action = finish.add_mutually_exclusive_group(required=True)
    action.add_argument("--evidence", type=Path, help="Nonempty file under this run's report")
    action.add_argument("--reason", help="Reason for abandoning the run without a completed result")
    finish.add_argument("--release-pin", action="store_true")
    finish.add_argument("--apply", action="store_true")
    python = commands.add_parser("register-python")
    python.add_argument("--executable", type=Path, required=True)
    python.add_argument("--default", action="store_true")
    node = commands.add_parser("register-node")
    node.add_argument("--site", type=Path, required=True)
    node.add_argument("--executable", type=Path)
    node.add_argument("--default", action="store_true")
    run = commands.add_parser("run")
    run.add_argument("--run")
    run.add_argument("--python", help="Registered resource id; default uses the default Python")
    run.add_argument("--groups", nargs="+")
    run.add_argument("--profile", choices=("quick", "full"), default="full")
    run.add_argument("--jobs", type=int, choices=(1, 2, 3), default=3)
    run.add_argument("--baseline", type=Path)
    run.add_argument("--capabilities-root", type=Path)
    run.add_argument("--keep-temp", action="store_true")
    cleanup = commands.add_parser("clean", allow_abbrev=False)
    cleanup.add_argument("--run", required=True)
    cleanup.add_argument("--apply", action="store_true")
    pin = commands.add_parser("pin", allow_abbrev=False)
    pin.add_argument("--run", required=True)
    pin.add_argument("--release", action="store_true")
    for command in (finish, pin):
        command.add_argument("--token", default=os.environ.get("FACTUM_RUN_TOKEN"))
    args = parser.parse_args(argv)
    try:
        root = root_path(args.root)
        if args.command == "init": result = initialize(root)
        elif args.command == "status": result = status(root, usage=args.usage)
        elif args.command == "begin": result = begin_session(root, args.run, args.keep_temp)
        elif args.command == "finish":
            result = finish_session(root, args.run, token=args.token, purpose="manual", stopped=args.stopped,
                                    apply=args.apply, reason=args.reason, evidence=args.evidence,
                                    release_pin=args.release_pin)
        elif args.command == "register-python":
            if not args.executable.is_absolute(): raise ValueError("Python executable must be absolute")
            result = register(root, probe_python(args.executable.resolve(strict=True)), args.default)
        elif args.command == "register-node":
            executable = args.executable or Path(shutil.which("node") or "")
            if not args.site.is_absolute() or not executable.is_absolute(): raise ValueError("Node site and executable must be absolute")
            result = register(root, probe_node(args.site.resolve(strict=True), executable.resolve(strict=True)), args.default)
        elif args.command == "run": return accept(root, args)
        elif args.command == "clean": result = clean(root, args.run, args.apply)
        else: result = pin_run(root, args.run, args.release, args.token)
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
