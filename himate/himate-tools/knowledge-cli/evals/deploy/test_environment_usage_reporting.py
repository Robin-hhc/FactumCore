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
    assert result['status'] == 'needs_install'
    assert result['environment_status'] == 'ready'
    assert result['diagnostics'] == [gap]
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
