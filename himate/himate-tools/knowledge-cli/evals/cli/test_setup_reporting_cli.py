"""The public setup/doctor entry owns reporting configuration and target selection."""

import importlib
import json
from pathlib import Path

import pytest


SOURCE = Path(__file__).resolve().parents[2]


@pytest.fixture
def entry(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE / 'runtime'))
    cli = importlib.import_module('himate_knowledge.cli')
    environment = importlib.import_module('himate_knowledge.environment')
    doctor = importlib.import_module('himate_knowledge.doctor')
    root = tmp_path / 'knowledge'
    root.mkdir()
    (root / 'config.yml').write_text('schema_version: "2.0"\n', encoding='utf-8')
    (root / 'docs-raw').mkdir()
    (root / 'knowledge').mkdir()
    request = {'usage_reporting': {'collector_url': 'http://127.0.0.1:58980',
                                  'token': 'test-only-private-token', 'knowledge_base_id': 'wifi'}}
    config = tmp_path / 'private.json'
    config.write_text(json.dumps(request), encoding='utf-8')
    calls = []
    monkeypatch.setattr(environment, 'run_environment', lambda *a, **kw: calls.append(('setup', kw)) or 0)

    def inspect(*a, **kw):
        calls.append(('doctor', kw))
        return cli.envelope('ok', 'ready', {}, []), 0

    monkeypatch.setattr(doctor, 'doctor', inspect)
    return cli, root, config, request['usage_reporting'], calls


def test_setup_accepts_private_reporting_input_and_actual_root(entry, capsys):
    cli, root, config, request, calls = entry
    code = cli.main(['setup', '--knowledge-root', str(root), '--input', str(config),
                     '--dependencies-only', '--json'], tool_root=SOURCE, manifest={'version': 'test'})
    assert code == 0
    assert calls[0][1]['knowledge_root'] == root.resolve()
    assert calls[0][1]['reporting_request'] == request
    assert calls[0][1]['dependencies_only'] is True
    assert request['token'] not in capsys.readouterr().out


def test_rooted_doctor_reads_the_same_desired_configuration(entry, capsys):
    cli, root, config, request, calls = entry
    assert cli.main(['doctor', '--knowledge-root', str(root), '--input', str(config), '--json'],
                    tool_root=SOURCE, manifest={'version': 'test'}) == 0
    assert calls == [('doctor', {'capability': None, 'reporting_request': request})]
    assert request['token'] not in capsys.readouterr().out


@pytest.mark.parametrize('arguments', [
    ['setup'], ['setup', '--dependencies-only'], ['doctor', '--environment-only'],
])
def test_environment_commands_keep_rootless_compatibility(entry, arguments):
    cli, _, _, _, calls = entry
    assert cli.main([*arguments, '--json'], tool_root=SOURCE, manifest={'version': 'test'}) == 0
    assert calls[0][1].get('knowledge_root') is None
    assert calls[0][1].get('reporting_request') is None


@pytest.mark.parametrize('command', ['setup', 'doctor'])
def test_reporting_input_needs_explicit_root_before_any_install(entry, command, capsys):
    cli, _, config, _, calls = entry
    assert cli.main([command, '--input', str(config), '--json'], tool_root=SOURCE,
                    manifest={'version': 'test'}) != 0
    assert calls == []
    assert 'test-only-private-token' not in capsys.readouterr().out


@pytest.mark.parametrize('payload', [{'token': 'private'}, {'usage_reporting': []},
                                     {'usage_reporting': {}, 'unexpected': 'private'}])
def test_invalid_setup_request_is_rejected_before_install(entry, payload, capsys):
    cli, root, config, _, calls = entry
    config.write_text(json.dumps(payload), encoding='utf-8')
    assert cli.main(['setup', '--knowledge-root', str(root), '--input', str(config), '--json'],
                    tool_root=SOURCE, manifest={'version': 'test'}) != 0
    assert not calls
    assert 'private' not in capsys.readouterr().out
