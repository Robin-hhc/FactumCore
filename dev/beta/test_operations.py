"""Fast checks for the inventory and evidence gates. No runtime is installed here."""

from argparse import Namespace
from contextlib import nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import operations, storage
else:
    import operations, storage


class CommandsTest(unittest.TestCase):
    def test_first_search_requires_only_the_cold_library_to_publish_and_pin_the_read(self):
        report = {'cli_version': '0.26.43', 'mcp_version': '0.4.21'}
        for old in [{'cli_version': '0.26.42'}, {'mcp_version': '0.4.20'}]:
            operations.validate_first_search({**report, **old})
        with self.assertRaises(ValueError):
            operations.validate_first_search(report)
        proof = {'warm_before': 'a', 'cold_before': 'missing',
                 'revisions': ['a', 'b', 'b'], 'read_revision': 'b', 'card_id': 'shared'}
        operations.validate_first_search({**report, 'first_search': proof})
        for key, bad in [('cold_before', 'empty'), ('cold_before', 'unavailable'),
                         ('revisions', ['a', 'b', 'c']), ('warm_before', 'x'), ('read_revision', 'a')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                operations.validate_first_search({**report, 'first_search': {**proof, key: bad}})

    def test_batch_preserves_request_identity_in_reverse_order(self):
        client = object.__new__(operations.Stdio)
        replies = iter([{'method': 'notifications/progress'}, {'id': 9, 'result': 'A'},
                        {'id': 7, 'result': 'B'}])
        client.receive = lambda _timeout: next(replies)
        self.assertEqual(client.collect([7, 9]), ['B', 'A'])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            client.collect([1, 1])
        client.receive = lambda _timeout: {'id': 7, 'result': 'B'}
        with self.assertRaisesRegex(RuntimeError, 'Unexpected'):
            client.collect([7, 9])

    def test_multi_root_requires_independent_evidence_on_one_initialized_session(self):
        proof = {'pid': 42, 'initializations': 1, 'roots': ['a' * 32, 'b' * 32],
                 'sequence': ['seven', 'three', 'seven'], 'parallel': ['three', 'seven'] * 2,
                 'sources': [7, 3], 'rejected': ['missing', 'unbound'], 'recovered': 'seven'}
        operations.validate_multi_root(proof)
        for key, bad in [('initializations', 2), ('pid', 0), ('roots', ['a' * 32] * 2),
                         ('sequence', ['seven'] * 3), ('parallel', ['seven', 'three'] * 2),
                         ('sources', [7, 7]), ('rejected', ['missing']), ('recovered', 'three')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                operations.validate_multi_root({**proof, key: bad})

    def test_completed_business_calls_still_require_a_clean_shutdown(self):
        runner = operations.Matrix(Namespace(run=self.base / 'shutdown', deployment='linux',
                                             node='node', mcp='mcp'))
        runner.env = {}
        runner.report['command_map'] = {'system-info': 'knowledge_system_info'}
        with patch.object(operations, 'Stdio') as client:
            session = client.return_value
            session.send.return_value = {'tools': [{'name': 'knowledge_system_info'}]}
            session.stream.returncode = 1
            with self.assertRaisesRegex(RuntimeError, 'shutdown failed'), runner.connected(runner.library):
                pass
            with self.assertRaisesRegex(ValueError, 'business error'), runner.connected(runner.library):
                raise ValueError('business error')
            self.assertEqual(session.close.call_count, 2)
            self.assertEqual(runner.report['mcp_exits'], [1])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()

    def test_discovers_new_commands_aliases_and_multi_section_actions(self):
        lines = {
            'future': '{list,refresh,added}',
            'panel': 'ACTION\n\nRaw materials: raw-save, raw-mkdir, raw-rmdir.\n'
                     'Upload intake: intake-preflight, intake-save.',
            'source': '[ACTION]\n\nActions: list (default), extract.',
            'query': '[TEXT | search TEXT | read CARD_ID]',
            'new-command': '[--flag]',
        }
        listing = '\n'.join(f'  {name:<17} Summary' for name in lines)
        actual = operations.cli_commands(listing, lambda key: f'usage: knowledge {key} {lines[key]}')
        self.assertEqual(set(actual), {
            '--version', 'future list', 'future refresh', 'future added',
            'panel raw-save', 'panel raw-mkdir', 'panel raw-rmdir', 'panel intake-preflight',
            'panel intake-save', 'source', 'source list', 'source extract', 'query', 'query search', 'query read',
            'new-command',
        })
        with self.assertRaises(ValueError):
            operations.cli_commands('  group  Summary', lambda _: 'usage: knowledge group ACTION')

    def test_registration_and_undocumented_aliases_are_independent_of_help(self):
        runtime = Path(__file__).resolve().parents[2] / 'himate/himate-tools/knowledge-cli/runtime'
        with self.assertRaisesRegex(ValueError, 'registration differs'):
            operations.declared_cli(runtime, ['read'])
        groups = ('doctor setup install-command search read library usage raw source ingest repo maintain '
                  'patrol workflow query panel review lint apply status').split()
        full = operations.declared_cli(runtime, groups)
        for action in ('source resolve-source', 'maintain references', 'maintain audit-references',
                       'panel raw-save', 'panel intake-save', 'raw preflight', 'ingest check', 'usage settings'):
            self.assertIn(action, full)
        self.assertNotIn('usage collector', full)

    def test_only_business_calls_receive_the_explicit_target(self):
        root = self.base / 'library A'
        for call in ('read shared', 'doctor', 'query search Aster', 'maintain reindex',
                     'usage upload', 'usage summary', 'usage configure', 'usage settings',
                     'repo commit', 'raw save', 'workflow status'):
            with self.subTest(call=call):
                self.assertEqual(operations.root_option(tuple(call.split()), root), ['--knowledge-root', str(root)])
        for call in ('--version', 'setup --dependencies-only', 'install-command --bin-dir /bin',
                     'doctor --environment-only --dependencies-only', 'usage run', 'usage schedule', 'usage collector'):
            with self.subTest(call=call):
                self.assertEqual(operations.root_option(tuple(call.split()), root), [])

    def test_unscoped_check_cannot_run_below_an_existing_library(self):
        for subdir in ('docs-raw', 'knowledge', 'child'):
            (self.base / subdir).mkdir()
        target = self.base / 'child/matrix'
        with self.assertRaisesRegex(ValueError, 'outside any knowledge library'):
            operations.Matrix(Namespace(run=target, deployment='linux'))
        self.assertFalse(target.exists())

    def test_rootless_probes_require_specific_cli_and_mcp_errors(self):
        runner = operations.Matrix(Namespace(run=self.base / 'isolated', deployment='linux',
                                             cli='cli', node='node', mcp='mcp'))
        runner.env = {'HOME': str(runner.work / 'HOME')}
        rejected = {'schema_version': '2.0', 'record_kind': 'result', 'status': 'error', 'phase': 'invalid',
                    'data': {}, 'diagnostics': [{'code': 'KNOWLEDGE_ROOT_UNAVAILABLE'}]}
        cli = Namespace(returncode=2, stdout=json.dumps(rejected))
        mcp = Namespace(returncode=1, stderr='knowledge-mcp: KNOWLEDGE_UNCONFIGURED: Provide --knowledge-root')
        with patch.object(operations.subprocess, 'run', side_effect=[cli, mcp]) as probe:
            self.assertEqual(runner.missing_root(),
                             {'cli': 'KNOWLEDGE_ROOT_UNAVAILABLE', 'mcp': 'KNOWLEDGE_UNCONFIGURED'})
            self.assertEqual(probe.call_args_list[0].args[0], ('cli', 'read', 'shared', '--json'))
            self.assertEqual(probe.call_args_list[1].args[0], ('node', 'mcp'))
            for call in probe.call_args_list:
                self.assertEqual(call.kwargs['cwd'], runner.work)
                self.assertEqual(call.kwargs['env'], runner.env)
        for outputs in ([cli, Namespace(returncode=1, stderr='unrelated error')],
                        [Namespace(returncode=0, stdout=json.dumps(rejected))]):
            with patch.object(operations.subprocess, 'run', side_effect=outputs), self.assertRaises(AssertionError):
                runner.missing_root()

    def test_malformed_or_truncated_success_does_not_pass(self):
        result = {'schema_version': '2.0', 'record_kind': 'result', 'status': 'ok',
                  'phase': 'ready', 'data': {}, 'diagnostics': []}
        self.assertEqual(operations.checked_result(result), result)
        for key in result:
            with self.subTest(key=key), self.assertRaises(ValueError):
                operations.checked_result({name: value for name, value in result.items() if name != key})
        for bad in [None, [], {}, {'status': 'ready'}, dict(result, data=[]),
                    dict(result, diagnostics=['error']), dict(result, phase='')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                operations.checked_result(bad)

    def test_duplicate_registration_is_not_coverage(self):
        for file in ('server.js', 'operations.js'):
            (self.base / file).write_text("  ['op', 'knowledge_op', {}]", encoding='utf-8')
        with self.assertRaises(ValueError):
            operations.mcp_definitions(self.base)
        (self.base / 'operations.js').write_text('  ["new-op", "knowledge_new_op", {}]', encoding='utf-8')
        self.assertEqual(operations.mcp_definitions(self.base), {'op': 'knowledge_op', 'new-op': 'knowledge_new_op'})

    def test_workflow_controls_are_in_the_installed_inventory(self):
        source = Path(__file__).resolve().parents[2] / 'himate/himate-tools/knowledge-mcp/src'
        declared = operations.mcp_definitions(source)
        actions = ('claim', 'status', 'release', 'recover', 'discard')
        for action in actions:
            self.assertEqual(declared['workflow-' + action], 'knowledge_workflow_' + action)
        commands = operations.cli_commands('  workflow  Control tasks', lambda _:
            'usage: knowledge workflow {status,claim,release,discard,recover} [--run-id ID]')
        self.assertEqual(set(commands), {'--version'} | {'workflow ' + action for action in actions})

    def test_feedback_submission_and_retry_are_scoped_and_receipts_are_minimal(self):
        source = Path(__file__).resolve().parents[2] / 'himate/himate-tools/knowledge-mcp/src'
        runner = operations.Matrix(Namespace(run=self.base / 'isolated', deployment='linux'))
        runner.report.update(advertised_cli=[], command_map={})
        self.assertIsNone(runner.exercise_feedback(None))
        runner.report.update(advertised_cli=['usage settings'], command_map=operations.mcp_definitions(source))
        self.assertEqual(runner.report['command_map']['usage-settings'], 'knowledge_usage_settings')
        totals = {'searches': 4, 'empty_searches': 0, 'reads': 5, 'citations': 1}
        for extra in ({}, {'note': 'leaked'}, {'token': 'leaked'}, {'acknowledged_event_ids': []},
                      {'totals': {**totals, 'reads': 6}}):
            def host(name, request):
                if name == 'usage_summary':
                    return {'totals': totals}
                self.assertEqual(name, 'usage_sync')
                return {'totals': totals, 'acknowledged_event_ids': [e['event_id'] for e in request['events']], **extra}

            ack = {'totals': totals, 'acknowledged_event_ids': ['feedback:issue', 'feedback:accurate']}
            with patch.object(runner, 'cli', return_value=ack) as cli, \
                    patch.object(runner, 'tool', side_effect=host) as tool:
                if extra:
                    with self.assertRaisesRegex(AssertionError, 'host feedback acknowledgement'):
                        runner.exercise_feedback(tool)
                    continue
                events = runner.exercise_feedback(tool)
                self.assertEqual([e['type'] for e in events], ['feedback', 'feedback'])
                self.assertEqual([e['verdict'] for e in events], ['issue', 'accurate'])
                tool.assert_called_with('usage_sync', {'events': events})
                cli.assert_called_with('usage', 'sync', request={'events': events})
                self.assertNotIn(events[0]['note'], json.dumps(runner.report))

    def test_new_packages_cannot_hide_both_settings_operations(self):
        report = {'advertised_cli': [], 'advertised_mcp': [], 'collector': {}}
        operations.validate_feedback({**report, 'cli_version': '0.26.43', 'mcp_version': '0.4.21'})
        for cli, mcp in [('0.26.44', '0.4.22'), ('0.26.45-rc.1', '0.4.23'), ('0.27.0', '0.5.0')]:
            with self.subTest(cli=cli, mcp=mcp), self.assertRaisesRegex(ValueError, 'Missing feedback'):
                operations.validate_feedback({**report, 'cli_version': cli, 'mcp_version': mcp})

    def test_feedback_gate_keeps_matched_older_pairs_and_requires_fresh_receipts(self):
        report = {'advertised_cli': [], 'advertised_mcp': [], 'collector': {}}
        operations.validate_feedback(report)
        report['advertised_cli'].append('usage settings')
        with self.assertRaisesRegex(ValueError, 'Mismatched feedback'):
            operations.validate_feedback(report)
        report['advertised_mcp'].append('knowledge_usage_settings')
        with self.assertRaisesRegex(ValueError, 'Missing feedback'):
            operations.validate_feedback(report)
        report['collector']['feedback'] = {'total': 2, 'accurate': 1, 'issue': 1}
        with self.assertRaisesRegex(ValueError, 'Missing feedback'):
            operations.validate_feedback(report)
        report['collector']['settings_checked'] = True
        with self.assertRaisesRegex(ValueError, 'shared reporting'):
            operations.validate_feedback(report)
        proof = {'task': ['08:00', 'needs_setup', 'ready', 'disabled', 'ready'],
                 'local_reads': [17, 6, 3], 'wifi_reads': [16, 16, 18], 'ble_reads': 3,
                 'after_switch': {'old_reads': 18, 'new_reads': 4, 'other_reads': 0, 'test_reads': 0,
                                  'old_feedback': 1, 'new_feedback': 1, 'unconfirmed': 0},
                 'daily': [1, 1, 0]}
        report['collector']['shared'] = proof
        operations.validate_feedback(report)
        for key, bad in [('task', ['16:00', 'needs_setup', 'ready', 'disabled', 'ready']),
                         ('task', ['08:00', 'needs_setup', 'ready', 'ready', 'ready']),
                         ('wifi_reads', [16, 32, 34]), ('local_reads', [18, 18, 3]),
                         ('daily', [2, 1, 0]), ('daily', [1, 1, 1])]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'shared reporting'):
                report['collector']['shared'] = {**proof, key: bad}
                operations.validate_feedback(report)
        for key in proof['after_switch']:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'shared reporting'):
                changed = {**proof['after_switch'], key: proof['after_switch'][key] + 1}
                report['collector']['shared'] = {**proof, 'after_switch': changed}
                operations.validate_feedback(report)

    def test_added_tools_and_expected_blocks_cannot_replace_success(self):
        report = {'advertised_cli': ['read'], 'advertised_mcp': ['knowledge_op'], 'steps': [
            {'name': 'read', 'channel': 'cli', 'outcome': 'PASS'},
            {'name': 'knowledge_op', 'channel': 'mcp', 'outcome': 'EXPECTED_BLOCK'},
        ]}
        self.assertFalse(operations.coverage(report))
        self.assertEqual(report['missing_mcp'], ['knowledge_op'])
        report['steps'].append({'name': 'knowledge_op', 'channel': 'mcp', 'outcome': 'PASS'})
        self.assertTrue(operations.coverage(report))
        report['advertised_cli'].append('future added')
        self.assertFalse(operations.coverage(report))
        self.assertEqual(report['missing_cli'], ['future added'])
        report['advertised_cli'] = ['read']
        report['steps'].append({'name': 'read', 'channel': 'cli', 'outcome': 'FAIL'})
        self.assertFalse(operations.coverage(report))

    def test_machine_status_and_error_code_must_both_match(self):
        runner = operations.Matrix(Namespace(run=self.base / 'fresh', deployment='linux'))
        error = {'status': 'error', 'phase': 'invalid', 'diagnostics': [{'code': 'MISSING'}]}

        def invoke(step):
            step['is_error'] = True
            return error

        runner.record('mcp', 'operation', invoke, expected='MISSING')
        with self.assertRaises(AssertionError):
            runner.record('mcp', 'operation', invoke, expected='OTHER')
        with self.assertRaises(AssertionError):
            runner.record('mcp', 'operation', invoke)
        error.update(status='ok', phase='listed', diagnostics=[])
        with self.assertRaises(AssertionError):
            runner.record('mcp', 'operation', invoke)
        report = json.loads((runner.work / 'commands.json').read_text(encoding='utf-8'))
        self.assertEqual([step['outcome'] for step in report['steps']], ['EXPECTED_BLOCK', 'FAIL', 'FAIL', 'FAIL'])

    def test_refuse_existing_or_relative_target(self):
        with self.assertRaises(FileExistsError):
            operations.Matrix(Namespace(run=self.base, deployment='linux'))
        with self.assertRaises(ValueError):
            operations.Matrix(Namespace(run='not-owned', deployment='linux'))

    @unittest.skipUnless(sys.platform == 'linux', 'Linux child environment')
    def test_children_cannot_inherit_binding_or_git_targets(self):
        with patch.dict(os.environ, {'GIT_DIR': '/business/.git', 'KNOWLEDGE_MCP_CONFIG_JSON': 'external',
                                     'HOME': '/business', 'HTTPS_PROXY': 'external', 'PATH': '/business/bin'}), \
                operations.isolated_environment(self.base, Path('/usr/bin/node')) as env:
            self.assertEqual(env['HOME'], str(self.base / 'HOME'))
            self.assertEqual(env['GIT_CEILING_DIRECTORIES'], str(self.base.parent))
            self.assertEqual(os.environ['HOME'], '/business')
            self.assertNotIn('/business', env['PATH'])
            self.assertFalse({'GIT_DIR', 'KNOWLEDGE_MCP_CONFIG_JSON', 'HTTPS_PROXY'} & env.keys())

    @unittest.skipUnless(sys.platform == 'linux', 'Linux execution host')
    def test_isolated_node_allows_weekly_reclaim_after_success_or_error(self):
        # The shared executable belongs to neither run. An apostrophe and spaces
        # exercise quoting of the executable independently of the tool arguments.
        node = self.base / "shared team's node"
        node.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit "$1"\n', encoding='utf-8')
        node.chmod(0o700)
        original = node.read_bytes()
        storage.lab.initialize(self.base)
        sources = self.base / 'sources.json'
        storage.lab.json_write(sources, {'prepared': True})
        starts = {side: storage.begin(self.base, side, side, sources) for side in ('linux', 'ssh')}
        preflight = self.base / 'preflight.json'
        storage.lab.json_write(preflight, {
            'status': 'READY_FOR_CLEANUP', 'issues': {}, 'sourcesDigest': storage.lab.digest(sources),
            'storage': {side: json.loads((Path(start['report']) / 'before.json').read_text(encoding='utf-8'))
                        for side, start in starts.items()},
        })
        for side, status in [('linux', 0), ('ssh', 17)]:
            work = Path(starts[side]['work'])
            with self.assertRaises(subprocess.CalledProcessError) if status else nullcontext():
                with operations.isolated_environment(work, node) as env:
                    args = [str(status), 'argument with spaces', '$HOME', '', '*']
                    result = subprocess.run(['node', *args], cwd=work, env=env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertEqual(result.stdout.splitlines(), args)
                    result.check_returncode()
            self.assertFalse(os.path.lexists(work / 'bin/node'))
        for side in starts:
            self.assertFalse(storage.finish(self.base, side, preflight, stopped=True)['applied'])
            receipt = storage.finish(self.base, side, preflight, stopped=True, apply=True)
            self.assertEqual(receipt['status'], 'RECLAIMED')
            self.assertFalse(Path(starts[side]['work']).exists())
            self.assertEqual(node.read_bytes(), original)
            if side == 'linux':
                self.assertTrue(Path(starts['ssh']['work']).is_dir())

    @unittest.skipUnless(sys.platform == 'linux', 'Linux execution host')
    def test_replaced_launcher_even_to_same_target_is_preserved(self):
        node = Path(sys.executable)
        link = self.base / 'bin/node'
        with self.assertRaisesRegex(ValueError, 'launcher was replaced'):
            with operations.isolated_environment(self.base, node):
                link.unlink()
                link.symlink_to(node)
        self.assertEqual(link.readlink(), node)

    @unittest.skipUnless(sys.platform == 'linux', 'Linux execution host')
    def test_overlapping_runs_cannot_remove_each_others_launchers(self):
        node = Path(sys.executable)
        first, second = self.base / 'one', self.base / 'two'
        first.mkdir()
        second.mkdir()
        with operations.isolated_environment(first, node):
            with self.assertRaises(FileExistsError):
                with operations.isolated_environment(first, node):
                    self.fail('Unexpected reuse of an active work directory')
            with operations.isolated_environment(second, node):
                self.assertTrue((second / 'bin/node').samefile(node))
            self.assertFalse(os.path.lexists(second / 'bin/node'))
            self.assertTrue((first / 'bin/node').samefile(node))


if __name__ == '__main__':
    unittest.main()
