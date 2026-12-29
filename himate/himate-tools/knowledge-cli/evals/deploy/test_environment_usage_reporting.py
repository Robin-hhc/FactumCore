"""Environment readiness and reporting readiness share doctor, not pip repair."""

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


SOURCE = Path(__file__).resolve().parents[2]


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE / 'runtime'))
    environment = importlib.import_module('himate_knowledge.environment')
    reporting = importlib.import_module('himate_knowledge.usage_setup')
    base = {'status': 'ready', 'python': '/python', 'python_version': '3.12.10',
            'toolkit_version': 'test', 'tool_root': str(SOURCE), 'diagnostics': [], 'command': None}
    monkeypatch.setattr(environment, '_try_report', lambda *a, **kw: {**base, 'diagnostics': []})
    return environment, reporting, base


def test_reporting_only_check_preserves_environment_contract_and_never_installs(modules, monkeypatch, capsys):
    environment, reporting, _ = modules
    gap = {'code': 'USAGE_REPORTING_SETUP_REQUIRED', 'message': 'Daily task missing'}
    expected = {'status': 'needs_setup', 'required': True, 'diagnostics': [gap]}
    monkeypatch.setattr(reporting, 'inspect_reporting', lambda *a: expected)
    monkeypatch.setattr(reporting, 'prepare_reporting', lambda *a: pytest.fail('check mutated deployment'))
    assert environment.run_environment(SOURCE, {'version': 'test'}, 'check', output='json') == 0
    result = json.loads(capsys.readouterr().out)
    assert result['status'] == 'ready'
    assert result['environment_status'] == 'ready'
    assert result['diagnostics'] == []
    assert result['usage_reporting'] == expected


def test_reporting_only_setup_skips_pip_and_keeps_offline_upload_deferred(modules, monkeypatch, capsys):
    environment, reporting, _ = modules
    calls = []
    expected = {'status': 'ready', 'required': True, 'changed': True, 'diagnostics': [],
                'initial_upload': {'status': 'deferred'}}
    monkeypatch.setattr(environment, '_install', lambda *a, **kw: pytest.fail('reporting installed pip'))
    monkeypatch.setattr(reporting, 'prepare_reporting', lambda *a: calls.append(a) or expected)
    assert environment.run_environment(SOURCE, {'version': 'test'}, 'install', output='json',
                                       knowledge_root=Path('/library'), reporting_request={'enabled': True}) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['status'] == 'ready'
    assert result['usage_reporting'] == expected
    assert calls == [(SOURCE, Path('/library'), {'enabled': True})]


@pytest.mark.parametrize("case", ["install", "no_sudo", "denied", "conflict", "windows", "already_installed", "off"])
def test_cron_provisioning_only_when_setup_needs_it(case, modules, monkeypatch, capsys):
    env, reporting, _ = modules
    calls, attempts = [], []
    def ensure(*args):
        attempts.append(args)
        if case == "off":
            return dict(status="disabled", diagnostics=[])
        if len(attempts) == 2:
            return dict(status="ready", diagnostics=[])
        code = "USAGE_SCHEDULE_CONFLICT" if case == "conflict" else "USAGE_SCHEDULE_UNAVAILABLE"
        return dict(status="blocked", diagnostics=[dict(code=code)])

    def install(argv, **kw):
        calls.append(argv)
        assert argv == [env.SUDO, "-n", "--", env.APT_GET, "install", "-y", "--no-install-recommends", "--no-remove", "cron"]
        assert kw["stdin"] == env.subprocess.DEVNULL and kw["check"]
        if case == "denied":
            raise env.subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(env, "sys", SimpleNamespace(platform="win32" if case == "windows" else "linux"))
    monkeypatch.setattr(env, "os", SimpleNamespace(geteuid=lambda: 1000, X_OK=1,
                        access=lambda p, x: not (case == "no_sudo" and p == env.SUDO),
                        path=SimpleNamespace(isfile=lambda path: False)))
    monkeypatch.setattr(env, "shutil", SimpleNamespace(which=lambda _: case == "already_installed"))
    monkeypatch.setattr(env, "child_environment", lambda: {})
    monkeypatch.setattr(env.subprocess, "run", install)
    monkeypatch.setattr(reporting, "prepare_reporting", ensure)
    monkeypatch.setattr(reporting, "inspect_reporting", ensure)
    output = []
    monkeypatch.setattr(env, "_emit", lambda data, *a, **kw: output.append(data))
    assert env.run_environment(SOURCE, {"version": "test"}, "check", output="json") == 0
    assert not calls
    attempts.clear()
    assert env.run_environment(SOURCE, {"version": "test"}, "install", output="json") == 0
    assert len(calls) == int(case in ("install", "denied"))
    assert len(attempts) == (2 if case == "install" else 1)
    assert output[-1]["status"] == "ready"
    assert output[-1]["usage_reporting"]["status"] == {"install": "ready", "off": "disabled"}.get(case, "blocked")


def test_missing_runtime_does_not_start_reporting_deployment(modules, monkeypatch, capsys):
    environment, reporting, _ = modules
    monkeypatch.setattr(environment, '_try_report', lambda *a, **kw: None)
    monkeypatch.setattr(reporting, 'prepare_reporting', lambda *a: pytest.fail('base setup failed'))
    monkeypatch.setattr(reporting, 'inspect_reporting', lambda *a: {
        'status': 'not_configured', 'required': False, 'diagnostics': []})
    assert environment.run_environment(SOURCE, {'version': 'test'}, 'install', output='json') == 1
    result = json.loads(capsys.readouterr().out)
    assert result['status'] == 'failed'
    assert result['usage_reporting']['status'] == 'not_configured'


def test_dependency_child_verification_excludes_reporting_gap(modules, monkeypatch):
    environment, _, _ = modules
    gap = {'code': 'USAGE_REPORTING_SETUP_REQUIRED', 'message': 'Daily task missing'}
    payload = {'status': 'needs_install', 'environment_status': 'ready', 'toolkit_version': 'test',
               'tool_root': str(SOURCE), 'python': environment.sys.executable,
               'diagnostics': [gap], 'usage_reporting': {'status': 'needs_setup', 'diagnostics': [gap]}}
    monkeypatch.setattr(environment.subprocess, 'run', lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout=json.dumps(payload)))
    report = environment._fresh_report(SOURCE, 'test', None, dependencies_only=True)
    assert report['status'] == 'ready'
    assert report['diagnostics'] == []
    assert 'usage_reporting' not in report
