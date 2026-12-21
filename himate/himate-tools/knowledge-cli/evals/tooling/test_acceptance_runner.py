"""Runner selection, incomplete execution and advisory reporting use no business fixtures."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest


EVALS = Path(__file__).resolve().parents[1]


def test_development_layout_anchors_the_package_and_manifest_roots():
    from support.contracts import CAPABILITIES_ROOT, KNOWLEDGE_ROOT, ROOT, TOOL_ROOT
    assert TOOL_ROOT == EVALS.parent
    assert ROOT == TOOL_ROOT.parent.parent.parent
    assert (TOOL_ROOT / "knowledge.py").is_file()
    assert (CAPABILITIES_ROOT / "skills/hs-knowledge-source/SKILL.md").is_file()
    assert (CAPABILITIES_ROOT / "workflows/hs-knowledge-ingest/workflow.yaml").is_file()
    assert not (TOOL_ROOT / "skills").exists()
    assert not (TOOL_ROOT / "workflows").exists()
    if KNOWLEDGE_ROOT.is_dir():
        assert (KNOWLEDGE_ROOT / "config.yml").is_file()
        assert not (KNOWLEDGE_ROOT / "knowledge.py").exists()
    assert not (TOOL_ROOT / "config.yml").exists()


@pytest.mark.parametrize("relative", [
    "himate-knowledge-wifi-mp", "himate/himate-knowledge-wifi-mp", "groups/private-knowledge",
])
def test_workspace_metadata_preserves_flat_nested_and_custom_fixture_roots(tmp_path, relative):
    from support.contracts import copy_workspace_metadata
    source, workspace = tmp_path / "source", tmp_path / "consumer"
    source.mkdir()
    workspace.mkdir()
    prefix = "/himate/himate-knowledge-wifi-mp/"
    original = (prefix + ".build/*\n!" + prefix + ".build/README.md\n/main/*\n").encode()
    (source / ".gitignore").write_bytes(original)
    (source / ".gitattributes").write_bytes((prefix + "** -text\n/config.yml -text\n").encode())
    copy_workspace_metadata(workspace, workspace / relative, source_root=source,
                            source_knowledge_root=source / "himate/himate-knowledge-wifi-mp")
    expected = ("/" + relative + "/").encode()
    assert (workspace / ".gitignore").read_bytes() == original.replace(prefix.encode(), expected)
    assert (workspace / ".gitattributes").read_bytes() == expected + b"** -text\n/config.yml -text\n"
    assert (source / ".gitignore").read_bytes() == original


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(EVALS))
    spec = importlib.util.spec_from_file_location("acceptance_runner_test_subject", EVALS / "run_acceptance.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def workspace(tmp_path):
    for label in ("one", "two", "contracts"):
        directory = tmp_path / "evals" / label
        directory.mkdir(parents=True)
        (directory / "test_smoke.py").write_text("", encoding="utf-8")
    return tmp_path


def test_full_is_directory_selection_and_covers_new_files(runner, tmp_path):
    root = workspace(tmp_path)
    groups = runner.select_groups(root, "full", None)
    assert [item[1] for item in groups] == ["contracts", "one", "two"]
    assert all(all(path.is_dir() for path in item[2]) for item in groups)
    (groups[0][2][0] / "test_future.py").write_text("", encoding="utf-8")
    assert runner.select_groups(root, "full", ["one"]) == groups[1:2]


def test_quick_selects_a_real_smoke_file_and_rejects_unknown_selection(runner, tmp_path):
    root = workspace(tmp_path)
    selected = runner.select_groups(root, "quick", ["one"])
    assert selected == [(1, "one", (root / "evals/one/test_smoke.py",))]
    with pytest.raises(ValueError, match="Unknown group"):
        runner.select_groups(root, "full", ["missing"])


def test_real_quick_selectors_exist_and_cover_all_current_groups(runner):
    full = runner.select_groups(runner.ROOT, "full", None)
    quick = runner.select_groups(runner.ROOT, "quick", None)
    assert {item[1] for item in quick} == {item[1] for item in full}
    assert all(Path(str(path).split("::", 1)[0]).is_file() for _, _, paths in quick for path in paths)


def write_junit(path):
    path.write_text('<testsuites><testsuite tests="2" failures="0" errors="0" skipped="1">'
                    '<testcase classname="contracts.test_demo.Suite" name="test_a" time="2.5" />'
                    '<testcase classname="contracts.test_demo" name="test_b[x]" time="0.5"><skipped /></testcase>'
                    '</testsuite></testsuites>', encoding="utf-8")


def test_junit_identifies_cases_and_aggregates_total_timing(runner, tmp_path):
    tests = tmp_path / "evals/contracts"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("", encoding="utf-8")
    xml = tmp_path / "results.xml"
    write_junit(xml)
    counts, cases = runner.read_junit(xml, "domain-and-integration", (tests,), tmp_path)
    assert counts == {"tests": 2, "failures": 0, "errors": 0, "skipped": 1}
    assert cases[0]["nodeid"] == "evals/contracts/test_demo.py::Suite::test_a"
    assert cases[1]["outcome"] == "skipped"
    _, selected = runner.read_junit(xml, "domain-and-integration", (str(tests / "test_demo.py") + "::Suite::test_a",), tmp_path)
    assert selected[0]["nodeid"] == cases[0]["nodeid"]
    metrics = runner.performance_report([{**counts, "seconds": 4.0, "cases": cases}], 4.2)
    assert metrics["suite_wall_seconds"] == 4.2
    assert metrics["group_wall_seconds_sum"] == 4.0
    assert metrics["test_seconds_sum"] == 3.0
    assert metrics["selected_tests"] == 2
    assert metrics["slowest_files"][0]["seconds"] == 3.0
    assert metrics["advisory"] is True
    assert "setup/call/teardown" in metrics["unavailable_metrics"]


@pytest.mark.parametrize("relative", ["contracts/test_demo.py", "stages/source/test_demo.py"])
def test_junit_resolves_root_relative_classnames_after_test_classification(runner, tmp_path, relative):
    source = tmp_path / "evals" / relative
    source.parent.mkdir(parents=True)
    source.write_text("", encoding="utf-8")
    classname = relative.removesuffix(".py").replace("/", ".")
    report = tmp_path / "junit.xml"
    report.write_text('<testsuite tests="1"><testcase classname="' + classname + '.Suite" name="test_value[x]" /></testsuite>', encoding="utf-8")
    counts, cases = runner.read_junit(report, "classified-tests", (source,), tmp_path)
    assert counts["tests"] == 1
    assert cases[0]["nodeid"] == "evals/" + relative + "::Suite::test_value[x]"


@pytest.mark.parametrize("kind", ["timeout", "missing_xml", "malformed_xml", "spawn_error"])
def test_incomplete_group_retains_output_and_fails(runner, monkeypatch, tmp_path, kind):
    def execute(*args, **kwargs):
        if kind == "spawn_error":
            raise OSError("cannot launch fixture")
        if kind == "malformed_xml":
            (tmp_path / "00.xml").write_text("<broken", encoding="utf-8")
        return (124 if kind == "timeout" else 0, b"partial stdout", b"partial stderr", kind == "timeout")

    monkeypatch.setattr(runner, "execute_pytest", execute)
    result = runner.run_group((0, "fixture", (tmp_path / "tests",)), tmp_path, {})
    assert result["exit_code"] != 0
    assert result["diagnostic"]
    assert (tmp_path / "00.stdout.txt").exists()
    assert (tmp_path / "00.stderr.txt").exists()
    if kind != "spawn_error":
        assert (tmp_path / "00.stdout.txt").read_bytes() == b"partial stdout"


def test_group_keeps_pytest_cache_under_its_external_results(runner, monkeypatch, tmp_path):
    source = tmp_path / "source"
    tests = source / "evals/fixture"
    tests.mkdir(parents=True)
    test_file = tests / "test_cache.py"
    test_file.write_text("def test_value():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    output = tmp_path / "external-results"
    output.mkdir()
    monkeypatch.setattr(runner, "ROOT", source)

    result = runner.run_group((0, "fixture", (tests,)), output,
                              dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))

    assert result["exit_code"] == 0 and result["tests"] == 1, result
    assert not list(source.rglob(".pytest_cache"))
    assert (output / "pytest-cache/fixture/v/cache/nodeids").is_file()


def test_group_consumes_temporary_location_without_exposing_control_to_tests(runner, monkeypatch, tmp_path):
    source = tmp_path / "source"
    tests = source / "evals/fixture"
    tests.mkdir(parents=True)
    (tests / "test_environment.py").write_text(
        "import os\n"
        "def test_child_environment():\n"
        "    assert 'HIMATE_ACCEPTANCE_TEMP_ROOT' not in os.environ\n", encoding="utf-8")
    output, temporary = tmp_path / "reports", tmp_path / "work"
    output.mkdir()
    monkeypatch.setattr(runner, "ROOT", source)
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HIMATE_ACCEPTANCE_TEMP_ROOT=str(temporary))

    result = runner.run_group((0, "fixture", (tests,)), output, environment)

    assert result["exit_code"] == 0 and result["tests"] == 1, result
    assert (temporary / "pytest-cache/fixture/v/cache/nodeids").is_file()
    assert not (output / "pytest-cache").exists()
    assert environment["HIMATE_ACCEPTANCE_TEMP_ROOT"] == str(temporary)


def test_timeout_stops_process_tree_and_collects_partial_output(runner, monkeypatch):
    class Process:
        returncode = 124

        def __init__(self):
            self.calls = 0

        def wait(self, timeout):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired("fixture", timeout)
            return self.returncode

    process = Process()
    stopped = []

    def launch(*args, **kwargs):
        assert kwargs["stdout"] != subprocess.PIPE and kwargs["stderr"] != subprocess.PIPE
        kwargs["stdout"].write(b"partial and flushed")
        kwargs["stderr"].write(b"stderr")
        return process

    monkeypatch.setattr(runner.subprocess, "Popen", launch)
    monkeypatch.setattr(runner, "stop_process_tree", lambda p: stopped.append(p))
    result = runner.execute_pytest(["fixture"], {}, 0.01)
    assert stopped == [process]
    assert result == (124, b"partial and flushed", b"stderr", True)


def test_real_timeout_keeps_flushed_stdout_and_stderr_without_pipe_readers(runner):
    command = [sys.executable, "-u", "-c", "import sys, threading; print('ready', flush=True); "
               "print('error ready', file=sys.stderr, flush=True); threading.Event().wait()"]
    code, stdout, stderr, timed_out = runner.execute_pytest(command, dict(os.environ), 2)
    assert code == 124 and timed_out is True
    assert stdout.strip() == b"ready" and stderr.strip() == b"error ready"


@pytest.mark.parametrize("failure", ["exit", "timeout", "oserror"])
def test_windows_taskkill_failure_falls_back_to_direct_kill(runner, monkeypatch, failure):
    process = SimpleNamespace(pid=12345, kill=lambda: killed.append(True))
    killed = []

    def taskkill(*args, **kwargs):
        assert args[0] == ["taskkill", "/PID", "12345", "/T", "/F"]
        assert kwargs["timeout"] == 10
        if failure == "timeout":
            raise subprocess.TimeoutExpired("taskkill", 10)
        if failure == "oserror":
            raise OSError("not available")
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(runner, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(runner.subprocess, "run", taskkill)
    runner.stop_process_tree(process)
    assert killed == [True]


@pytest.mark.parametrize("kill_error", [False, True])
def test_timeout_cleanup_has_bounded_waits_when_process_will_not_exit(runner, monkeypatch, kill_error):
    waits, kills = [], []

    class Process:
        def wait(self, timeout):
            waits.append(timeout)
            raise subprocess.TimeoutExpired("fixture", timeout)

        def kill(self):
            kills.append(True)
            if kill_error:
                raise OSError("already gone or inaccessible")

    def launch(*args, **kwargs):
        kwargs["stdout"].write(b"partial")
        kwargs["stderr"].write(b"diagnostic")
        return Process()

    monkeypatch.setattr(runner.subprocess, "Popen", launch)
    monkeypatch.setattr(runner, "stop_process_tree", lambda process: None)
    result = runner.execute_pytest(["fixture"], {}, 0.01)
    assert result[:2] == (124, b"partial") and result[3] is True
    assert result[2].startswith(b"diagnostic")
    assert waits == [0.01, 10, 5] and kills == [True]


def report_fixture():
    return {"passed": True, "profile": "full", "jobs": 3,
            "environment": {"python_version": "3.11.1", "python_implementation": "CPython",
                            "system": "fixture", "release": "one", "machine": "x64",
                            "processor": "fixture-cpu", "cpu_count": 4},
            "selection": [{"group": "one", "paths": ["tests"]}],
            "performance": {"suite_wall_seconds": 10.0, "test_cases": [
                {"group": "one", "nodeid": "tests/test_a.py::test_a", "seconds": 2.0, "outcome": "passed"}]}}


@pytest.mark.parametrize("prefix", ["", "himate/himate-knowledge-tools/"])
def test_baseline_comparison_is_advisory_and_uses_matching_inventory(runner, tmp_path, prefix):
    baseline = report_fixture()
    baseline["selection"][0]["paths"][0] = prefix + baseline["selection"][0]["paths"][0]
    test_case = baseline["performance"]["test_cases"][0]
    test_case["nodeid"] = prefix + test_case["nodeid"]
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(baseline), encoding="utf-8")
    current = report_fixture()
    current["performance"]["suite_wall_seconds"] = 20.0
    current["performance"]["test_cases"][0]["seconds"] = 8.0
    comparison = runner.compare_baseline(current, path)
    assert comparison["advisory"] is True
    assert comparison["suite_wall"]["delta_seconds"] == 10.0
    assert comparison["slowdowns"][0]["delta_seconds"] == 6.0
    assert current["passed"] is True
    current["performance"]["test_cases"].append({"group": "one", "nodeid": "new", "seconds": 1.0})
    comparison = runner.compare_baseline(current, path)
    assert comparison["suite_wall"] is None
    assert comparison["matched_tests"] == 1 and comparison["added_tests"] == 1


@pytest.mark.parametrize("kind", ["old_schema", "different_environment", "different_hardware", "unreadable", "malformed", "invalid_timing"])
def test_unavailable_baseline_never_invalidates_results(runner, tmp_path, kind):
    current = report_fixture()
    path = tmp_path / "baseline.json"
    baseline = report_fixture()
    if kind == "old_schema":
        baseline = {"schema_version": "2.0", "passed": True, "groups": []}
    if kind == "different_environment":
        baseline["environment"]["machine"] = "another"
    if kind == "different_hardware":
        baseline["environment"]["cpu_count"] = 99
    if kind == "invalid_timing":
        baseline["performance"]["suite_wall_seconds"] = float("nan")
    if kind != "unreadable":
        path.write_text("{broken" if kind == "malformed" else json.dumps(baseline), encoding="utf-8")
    comparison = runner.compare_baseline(current, path)
    assert comparison["status"] == "unavailable"
    assert comparison["reason"]
    assert current["passed"] is True


def test_main_keeps_all_group_results_when_one_group_times_out(runner, monkeypatch, tmp_path, capsys):
    root = workspace(tmp_path / "root")
    capabilities = tmp_path / "separate capability tree"
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "runtime_environment", lambda root: {})
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k hidden_filter")

    def run_group(item, *args):
        assert "PYTEST_ADDOPTS" not in args[1]
        assert args[1]["HIMATE_TEST_CAPABILITIES_ROOT"] == str(capabilities.resolve())
        return {"group": item[1], "exit_code": 124 if item[0] == 0 else 0, "seconds": 0.1,
                "tests": 0, "failures": 0, "errors": 0, "skipped": 0, "cases": [],
                "diagnostic": "timed out" if item[0] == 0 else None}

    monkeypatch.setattr(runner, "run_group", run_group)
    output = tmp_path / "output"
    assert runner.main(["--output-dir", str(output), "--capabilities-root", str(capabilities)]) == 2
    report = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert len(report["groups"]) == 3 and report["passed"] is False
    assert report["profile"] == "full" and report["selection_scope"] == "full_suite"
    assert "[1/3]" in capsys.readouterr().out


def test_json_integer_outside_float_range_cannot_break_soft_comparison(runner, tmp_path):
    baseline = report_fixture()
    baseline["performance"]["suite_wall_seconds"] = 10**400
    path = tmp_path / "oversized-baseline.json"
    path.write_text(json.dumps(baseline), encoding="utf-8")
    current = report_fixture()
    assert runner.compare_baseline(current, path)["status"] == "unavailable"
    assert current["passed"] is True


def small_suite(runner, monkeypatch, tmp_path, *, fail=False):
    source = tmp_path / "source"
    tests = source / "evals/contracts"
    tests.mkdir(parents=True)
    (tests / "test_small.py").write_text(
        "def test_small(tmp_path):\n"
        "    (tmp_path / 'evidence.txt').write_text('small fixture')\n"
        f"    assert {not fail!r}\n", encoding="utf-8")
    monkeypatch.setattr(runner, "ROOT", source)
    monkeypatch.setattr(runner, "runtime_environment", lambda root: {})
    return source


def test_separate_temporary_files_are_removed_after_success_but_reports_remain(runner, monkeypatch, tmp_path):
    source = small_suite(runner, monkeypatch, tmp_path)
    output, temporary = tmp_path / "reports", tmp_path / "run-work"
    monkeypatch.setenv("NODE_COMPILE_CACHE", str(tmp_path / "outside-cache"))
    (source / "evals/contracts/test_cache.py").write_text(
        "import os, tempfile\n"
        "from pathlib import Path\n"
        "def test_caches_are_managed():\n"
        f"    work = Path({str(temporary)!r})\n"
        "    assert Path(tempfile.gettempdir()) == work\n"
        "    assert {Path(os.environ[k]) for k in ('TEMP','TMP','TMPDIR')} == {work}\n"
        "    cache = Path(os.environ['NODE_COMPILE_CACHE'])\n"
        "    assert cache.parent == work\n"
        "    cache.mkdir(exist_ok=True)\n"
        "    (cache / 'entry').write_text('cache')\n", encoding="utf-8")
    code = runner.main(["--output-dir", str(output), "--temp-dir", str(temporary),
                        "--cleanup-temp", "on-success", "--jobs", "1"])
    report = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert code == 0 and report["passed"] is True
    assert report["storage"]["cleanup_status"] == "removed"
    assert report["storage"]["temp_dir"] == str(temporary)
    assert not temporary.exists()
    assert not (tmp_path / "outside-cache").exists()
    assert (output / "00.xml").is_file()
    assert (output / "00.stdout.txt").is_file()
    assert not (output / "t").exists()
    assert not (output / "pytest-cache").exists()


def test_failed_group_keeps_separate_temporary_evidence(runner, monkeypatch, tmp_path):
    small_suite(runner, monkeypatch, tmp_path, fail=True)
    output, temporary = tmp_path / "reports", tmp_path / "run-work"
    code = runner.main(["--output-dir", str(output), "--temp-dir", str(temporary),
                        "--cleanup-temp", "on-success", "--jobs", "1"])
    report = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert code == 2 and report["passed"] is False
    assert report["storage"]["cleanup_status"] == "retained"
    assert list(temporary.rglob("evidence.txt"))
    assert (output / "00.xml").is_file()


def test_separate_temporary_files_are_retained_by_default(runner, monkeypatch, tmp_path):
    small_suite(runner, monkeypatch, tmp_path)
    output, temporary = tmp_path / "reports", tmp_path / "run-work"
    assert runner.main(["--output-dir", str(output), "--temp-dir", str(temporary), "--jobs", "1"]) == 0
    report = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert report["storage"]["cleanup_policy"] == "never"
    assert report["storage"]["cleanup_status"] == "retained"
    assert list(temporary.rglob("evidence.txt"))


@pytest.mark.parametrize("layout", ["same", "temporary_contains_reports", "reports_contains_temporary", "source", "knowledge"])
def test_managed_temporary_root_rejects_overlap_and_business_paths(runner, monkeypatch, tmp_path, layout):
    source = small_suite(runner, monkeypatch, tmp_path)
    output, temporary = tmp_path / "reports", tmp_path / "run-work"
    if layout == "same":
        temporary = output
    elif layout == "temporary_contains_reports":
        output = temporary / "reports"
    elif layout == "reports_contains_temporary":
        temporary = output / "work"
    elif layout == "source":
        temporary = source / "work"
    else:
        knowledge = tmp_path / "domain-wiki"
        (knowledge / "docs-raw").mkdir(parents=True)
        (knowledge / "knowledge").mkdir()
        (knowledge / "config.yml").write_text("schema_version: '2.0'", encoding="utf-8")
        temporary = knowledge / "work"
    with pytest.raises(SystemExit) as error:
        runner.main(["--output-dir", str(output), "--temp-dir", str(temporary), "--cleanup-temp", "on-success"])
    assert error.value.code == 2
    assert not temporary.exists()
    assert not output.exists()


def test_cleanup_requires_a_separate_new_temporary_root(runner, monkeypatch, tmp_path):
    small_suite(runner, monkeypatch, tmp_path)
    output = tmp_path / "reports"
    with pytest.raises(SystemExit) as error:
        runner.main(["--output-dir", str(output), "--cleanup-temp", "on-success"])
    assert error.value.code == 2 and not output.exists()
    temporary = tmp_path / "existing-work"
    temporary.mkdir()
    previous = temporary / "previous.txt"
    previous.write_text("keep existing evidence", encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        runner.main(["--output-dir", str(output), "--temp-dir", str(temporary), "--cleanup-temp", "on-success"])
    assert error.value.code == 2 and previous.read_text(encoding="utf-8") == "keep existing evidence"


def directory_link(source, link):
    if os.name == "nt":
        import shutil
        node = shutil.which("node")
        if not node:
            pytest.skip("Windows directory-junction check needs the available Node.js")
        result = subprocess.run([node, "-e", "require('fs').symlinkSync(process.argv[1],process.argv[2],'junction')",
                                 str(source), str(link)], capture_output=True, timeout=10)
        if result.returncode:
            pytest.skip("Directory junction creation is unavailable")
    else:
        link.symlink_to(source, target_is_directory=True)


def test_temporary_root_rejects_linked_parent_without_touching_target(runner, monkeypatch, tmp_path):
    small_suite(runner, monkeypatch, tmp_path)
    external = tmp_path / "external"
    external.mkdir()
    linked = tmp_path / "linked"
    directory_link(external, linked)
    with pytest.raises(SystemExit) as error:
        runner.main(["--output-dir", str(tmp_path / "reports"), "--temp-dir", str(linked / "work")])
    assert error.value.code == 2
    assert external.is_dir() and not (external / "work").exists()


def test_successful_cleanup_unlinks_nested_directory_link_but_keeps_external_files(runner, monkeypatch, tmp_path):
    small_suite(runner, monkeypatch, tmp_path)
    output, temporary = tmp_path / "reports", tmp_path / "run-work"
    external = tmp_path / "external"
    external.mkdir()
    original = external / "original.txt"
    original.write_text("user material", encoding="utf-8")

    def group(item, report_dir, environment):
        directory_link(external, temporary / "outside-link")
        (report_dir / "00.stdout.txt").write_text("passed", encoding="utf-8")
        return {"group": item[1], "exit_code": 0, "seconds": 0.01, "tests": 1, "failures": 0,
                "errors": 0, "skipped": 0, "cases": [], "timed_out": False, "diagnostic": None}

    monkeypatch.setattr(runner, "run_group", group)
    assert runner.main(["--output-dir", str(output), "--temp-dir", str(temporary),
                        "--cleanup-temp", "on-success", "--jobs", "1"]) == 0
    assert not temporary.exists()
    assert original.read_text(encoding="utf-8") == "user material"
    assert (output / "summary.json").is_file()


@pytest.mark.parametrize("problem", ["owner_changed", "file_busy"])
def test_temporary_cleanup_failure_is_reported_and_retains_reports(runner, monkeypatch, tmp_path, problem):
    small_suite(runner, monkeypatch, tmp_path)
    output, temporary = tmp_path / "reports", tmp_path / "run-work"
    busy = temporary / "busy.txt"

    def group(item, report_dir, environment):
        busy.write_text("retain this fixture", encoding="utf-8")
        if problem == "owner_changed":
            (temporary / ".factum-acceptance-owner.json").write_text("{}", encoding="utf-8")
        return {"group": item[1], "exit_code": 0, "seconds": 0.01, "tests": 1, "failures": 0,
                "errors": 0, "skipped": 0, "cases": [], "timed_out": False, "diagnostic": None}

    unlink = Path.unlink

    def file_access(path, *args, **kwargs):
        if problem == "file_busy" and path.name == busy.name and path.samefile(busy):
            raise PermissionError("fixture is busy")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(runner, "run_group", group)
    monkeypatch.setattr(Path, "unlink", file_access)
    assert runner.main(["--output-dir", str(output), "--temp-dir", str(temporary),
                        "--cleanup-temp", "on-success", "--jobs", "1"]) == 2
    report = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert report["storage"]["cleanup_status"] == "failed"
    assert report["storage"]["cleanup_error"]
    assert report["passed"] is False
    assert busy.read_text(encoding="utf-8") == "retain this fixture"


def test_timed_out_group_never_reclaims_its_temporary_files(runner, monkeypatch, tmp_path):
    small_suite(runner, monkeypatch, tmp_path)
    output, temporary = tmp_path / "reports", tmp_path / "run-work"

    def group(item, report_dir, environment):
        (temporary / "partial.txt").write_text("partial fixture", encoding="utf-8")
        return {"group": item[1], "exit_code": 124, "seconds": 0.01, "tests": 0, "failures": 0,
                "errors": 0, "skipped": 0, "cases": [], "timed_out": True,
                "diagnostic": "Process exit not confirmed"}

    monkeypatch.setattr(runner, "run_group", group)
    assert runner.main(["--output-dir", str(output), "--temp-dir", str(temporary),
                        "--cleanup-temp", "on-success", "--jobs", "1"]) == 2
    report = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert report["storage"]["cleanup_status"] == "retained"
    assert (temporary / "partial.txt").is_file()
