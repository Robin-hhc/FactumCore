"""Exercise the installed Knowledge CLI and stdio MCP on a Linux execution host.

Run locally or via SSH with a new --run directory. The deployment label does
not attest to transport or UI coverage. Drafts and reviews are scripted, the
collector runs on loopback and crontab is a private file adapter.
"""

import argparse
import ast
from contextlib import contextmanager, ExitStack, suppress
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cli_commands(help_text, command_help):
    """Parse public help from the executable, independently of the scripted calls."""
    commands = {'--version'}
    groups = re.findall(r'^  ([a-z][\w-]+) +\S', help_text, re.M)
    if not groups or len(set(groups)) != len(groups):
        raise ValueError('Cannot identify CLI command groups')
    for group in groups:
        text = command_help(group)
        usage, _, description = text.partition('\n\n')
        usage = ' '.join(usage.split())
        prefix = f'usage: knowledge {group} '
        if not usage.startswith(prefix):
            raise ValueError(f'Unknown help format for {group}')
        syntax = usage[len(prefix):]
        choices = re.match(r'\[?\{([^}]+)\}', syntax)
        if choices:
            actions = [item.strip() for item in choices[1].split(',')]
        elif syntax.startswith(('ACTION', '[ACTION]')):
            if syntax.startswith('[ACTION]'):
                commands.add(group)
            rows = re.findall(r'^[\w ]+: ([a-z, ()-]+)\.$', description, re.M)
            actions = [item.strip().removesuffix(' (default)') for row in rows for item in row.split(',')]
        elif group == 'query':
            commands.add(group)
            actions = re.findall(r'\| ([a-z][\w-]+) ', syntax)
        else:
            commands.add(group)
            continue
        if syntax.startswith('[{'):
            commands.add(group)
        if not actions or any(not re.fullmatch(r'(?:--)?[a-z][\w-]*', item) for item in actions):
            raise ValueError(f'Cannot enumerate CLI actions for {group}')
        commands.update(f'{group} {action}' for action in actions)
    return sorted(commands)


def declared_cli(runtime, advertised):
    """Cross-check help against registration and include unlisted compatibility actions."""
    def module(file):
        return ast.parse((runtime / file).read_text(encoding='utf-8-sig'))

    cli = module('himate_knowledge/cli.py')
    tables = {node.targets[0].id: node.value for node in cli.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    registered = {ast.literal_eval(key) for key in tables['COMMAND_HELP'].keys}
    listed = {item.split()[0] for item in advertised} - {'--version'}
    if registered != listed:
        raise ValueError(f'CLI registration differs from --help: {sorted(registered ^ listed)}')

    def actions(body):
        for statement in body:
            for node in ast.walk(statement):
                if not isinstance(node, ast.Compare) or not isinstance(node.left, ast.Name) or node.left.id != 'action':
                    continue
                value = node.comparators[0]
                for element in getattr(value, 'elts', [value]):
                    if isinstance(element, ast.Constant) and isinstance(element.value, str):
                        yield element.value

    commands = set(advertised)
    for group, table in [('raw', 'RAW_ACTIONS'), ('library', 'LIBRARY_ACTIONS')]:
        commands.update(f'{group} {item}' for item in ast.literal_eval(tables[table]))
    # The public CLI dispatches source/patrol/panel through the governance code.
    for group, file, function in [
        ('source', 'governance/contracts/library.py', 'sources'),
        ('patrol', 'governance/contracts/library.py', 'patrol'),
        ('panel', 'governance/contracts/panel.py', 'run'),
        ('usage', 'himate_knowledge/usage_reporting.py', 'dispatch'),
        ('repo', 'himate_knowledge/repository.py', 'run'),
    ]:
        handler = next(node for node in module(file).body if isinstance(node, ast.FunctionDef) and node.name == function)
        for item in actions(handler.body):
            if (group, item) != ('usage', 'collector'):  # Retired command, explicit refusal tested below.
                commands.add(f'{group} {item}')
    for branch in (node for node in ast.walk(cli) if isinstance(node, ast.If)):
        test = branch.test
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == 'command'
                and isinstance(test.ops[0], ast.Eq) and isinstance(test.comparators[0], ast.Constant)):
            group = test.comparators[0].value
            commands.update(f'{group} {item}' for item in actions(branch.body))
    return sorted(commands)


def checked_result(value):
    if not (isinstance(value, dict) and value.get('schema_version') == '2.0' and value.get('record_kind') == 'result'
            and isinstance(value.get('status'), str) and isinstance(value.get('phase'), str) and value['phase'].strip()
            and isinstance(value.get('data'), dict) and isinstance(value.get('diagnostics'), list)
            and all(isinstance(item, dict) for item in value['diagnostics'])):
        raise ValueError('Expected a complete Knowledge 2.0 result envelope')
    return value


def root_option(args, root):
    """Keep machine setup and account-level tasks independent of the library."""
    if (args[0] in ('--version', 'setup', 'install-command')
            or (args[0] == 'doctor' and '--environment-only' in args)
            or args[:2] in (('usage', 'run'), ('usage', 'schedule'), ('usage', 'collector'))):
        return []
    return ['--knowledge-root', str(root)]


def mcp_definitions(source):
    # Host defaults intentionally omit some tools. Request every operation
    # declared by this exact installed package, then compare with tools/list.
    entries = []
    for name in ('server.js', 'operations.js'):
        text = (source / name).read_text(encoding='utf-8')
        entries.extend(re.findall(r"""\[\s*['"]([\w-]+)['"]\s*,\s*['"](knowledge_[\w-]+)['"]""", text))
        # The host-only workflow tools are generated from one action list.
        if name == 'operations.js' and 'workflowControls' in text:
            declaration = re.search(r'export\s+const\s+workflowControls\s*=\s*(\[[^\]]+\])', text)
            if not declaration:
                raise ValueError('Cannot enumerate MCP workflow controls')
            for action in ast.literal_eval(declaration[1]):
                entries.append(('workflow-' + action, 'knowledge_workflow_' + action))
    if not entries or len(set(dict(entries).values())) != len(entries):
        raise ValueError('Missing or duplicate MCP declarations')
    return dict(entries)


def coverage(report):
    """Count only actual successes. Expected refusals cannot hide an untested action."""
    passed = True
    for channel in ('cli', 'mcp'):
        expected = set(report.get('advertised_' + channel, []))
        exercised = {row['name'] for row in report['steps']
                     if row['channel'] == channel and row['outcome'] == 'PASS'}
        report[channel] = sorted(exercised)
        report['missing_' + channel] = sorted(expected - exercised)
        report['unexpected_' + channel] = sorted(exercised - expected)
        passed = passed and bool(expected) and expected == exercised
    return passed and all(row['outcome'] in {'PASS', 'EXPECTED_BLOCK'} for row in report['steps'])


@contextmanager
def isolated_environment(work, node):
    home = work / 'HOME'
    home.mkdir(mode=0o700)
    private_bin = work / 'bin'
    private_bin.mkdir(mode=0o700)
    # Do not inherit GIT_DIR, GIT_CONFIG_*, proxies, Python paths, scheduler
    # settings, npm configuration or an operator's knowledge profile.
    env = {
        'HOME': str(home), 'XDG_CONFIG_HOME': str(home / '.config'),
        'PATH': f'{private_bin}:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'TMPDIR': str(work),
        'HIMATE_KNOWLEDGE_PYTHON': sys.executable, 'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONUTF8': '1', 'PIP_NO_INDEX': '1', 'PIP_CONFIG_FILE': os.devnull,
        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_ALLOW_PROTOCOL': '',
        'GIT_CEILING_DIRECTORIES': str(work.parent),
        'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1'
    }
    # Keep /usr/bin/env node pinned without exposing other commands from the
    # installation. B16 rejects external links, so this one lives only for the
    # duration of the probe. Pin both Linux inodes in case a path is replaced.
    with ExitStack() as handles:
        directory = os.open(private_bin, os.O_DIRECTORY | os.O_NOFOLLOW)
        handles.callback(os.close, directory)
        os.symlink(node, 'node', dir_fd=directory)
        link = os.open('node', os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
        handles.callback(os.close, link)
        if os.readlink('', dir_fd=link) != os.fspath(node):
            raise ValueError('Unexpected private Node launcher. Inspect before running.')
        try:
            yield env
        finally:
            with suppress(FileNotFoundError):
                current = os.stat('node', dir_fd=directory, follow_symlinks=False)
                if not os.path.samestat(current, os.fstat(link)):
                    raise ValueError('Private Node launcher was replaced. Inspect before cleanup.')
                os.unlink('node', dir_fd=directory)


def first_search_supported(report):
    def version(package):
        return tuple(map(int, report[package + '_version'].split('-', 1)[0].split('.')))
    return version('cli') >= (0, 26, 43) and version('mcp') >= (0, 4, 21)


def validate_first_search(report):
    if not first_search_supported(report):
        return
    proof = report.get('first_search') or {}
    revisions = proof.get('revisions')
    if (proof.get('cold_before') != 'missing'
            or not isinstance(revisions, list) or len(revisions) != 3
            or not all(isinstance(r, str) and r for r in revisions)
            or revisions[0] != proof.get('warm_before') or revisions[1] != revisions[2]
            or proof.get('read_revision') != revisions[1] or proof.get('card_id') != 'shared'):
        raise ValueError('Missing or inconsistent first search evidence')


def validate_multi_root(proof):
    """Require a single live connection, distinct roots and independent evidence."""
    expected = {
        'initializations': 1, 'sequence': ['seven', 'three', 'seven'],
        'parallel': ['three', 'seven', 'three', 'seven'],
        'rejected': ['missing', 'unbound'], 'recovered': 'seven', 'sources': [7, 3],
    }
    if (not isinstance(proof, dict) or type(proof.get('pid')) is not int or proof['pid'] <= 0
            or type(proof.get('initializations')) is not int
            or any(proof.get(key) != value for key, value in expected.items())):
        raise ValueError('Incomplete multi-root stdio evidence')
    roots = proof.get('roots')
    if (not isinstance(roots, list) or len(roots) != 2 or roots[0] == roots[1]
            or not all(isinstance(root, str) and re.fullmatch('[0-9a-f]{32}', root) for root in roots)):
        raise ValueError('Invalid multi-root identities')


def validate_feedback(report):
    cli = 'usage settings' in report['advertised_cli']
    mcp = 'knowledge_usage_settings' in report['advertised_mcp']
    if cli != mcp:
        raise ValueError('Mismatched feedback interfaces in the candidate CLI and MCP')
    if not cli:
        def version(package):
            number = report.get(package + '_version', '0.0.0')
            return tuple(map(int, re.split(r'[-+]', number, 1)[0].split('.')))
        if version('cli') >= (0, 26, 44) and version('mcp') >= (0, 4, 22):
            raise ValueError('Missing feedback interfaces in both candidate packages')
        return  # A matched older pair may omit both settings operations.
    collector = report['collector']
    if (collector.get('feedback') != {'total': 2, 'accurate': 1, 'issue': 1}
            or collector.get('settings_checked') is not True):
        raise ValueError('Missing feedback recovery, deduplication or reporting settings evidence')
    expected = {
        'task': ['08:00', 'needs_setup', 'ready', 'disabled', 'ready'],
        'local_reads': [17, 6, 3], 'wifi_reads': [16, 16, 18], 'ble_reads': 3,
        'after_switch': {'old_reads': 18, 'new_reads': 4, 'other_reads': 0, 'test_reads': 0,
                         'old_feedback': 1, 'new_feedback': 1, 'unconfirmed': 0},
        'daily': [1, 1, 0],
    }
    if collector.get('shared') != expected:
        raise ValueError('Missing or inconsistent shared reporting, daily repair or destination evidence')


class Stdio:
    def __init__(self, command, cwd, stderr, env):
        self.stream = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=stderr)
        self.reader = selectors.DefaultSelector()
        self.reader.register(self.stream.stdout, selectors.EVENT_READ)
        self.remaining = b""
        self.counter = 0
        self.initializations = 0

    def receive(self, timeout):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.remaining:
            if not self.reader.select(max(deadline - time.monotonic(), 0)):
                raise TimeoutError("MCP response timed out")
            chunk = os.read(self.stream.stdout.fileno(), 65536)
            if not chunk:
                raise RuntimeError(f"MCP exited {self.stream.poll()}")
            self.remaining += chunk
        line, self.remaining = self.remaining.split(b"\n", 1)
        return json.loads(line)

    def submit(self, method, params=None, *, notify=False):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notify:
            self.counter += 1
            message["id"] = self.counter
        self.stream.stdin.write(json.dumps(message).encode() + b"\n")
        self.stream.stdin.flush()
        if method == 'initialize':
            self.initializations += 1
        return message.get('id')

    def collect(self, ids, timeout=180):
        deadline = time.monotonic() + timeout
        pending = set(ids)
        if len(pending) != len(ids):
            raise ValueError('Duplicate MCP request id')
        replies = {}
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Missing MCP responses')
            result = self.receive(remaining)
            if 'id' not in result and 'method' in result:
                continue  # notifications can interleave with responses
            key = result.get('id')
            if key not in pending:
                raise RuntimeError(f'Unexpected MCP response id {key}')
            pending.remove(key)
            if 'error' in result:
                raise RuntimeError(json.dumps(result['error'], ensure_ascii=False))
            replies[key] = result['result']
        return [replies[key] for key in ids]

    def send(self, method, params=None, *, notify=False, timeout=180):
        key = self.submit(method, params, notify=notify)
        if not notify:
            return self.collect([key], timeout)[0]

    def close(self):
        self.stream.stdin.close()
        try:
            self.stream.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.stream.terminate()
            self.stream.wait(timeout=5)
        self.reader.close()
        self.stream.stdout.close()


class Matrix:
    def __init__(self, args):
        self.args = args
        self.work = Path(args.run)
        if not self.work.is_absolute() or self.work.resolve() != self.work:
            raise ValueError('--run must be a new absolute directory without symlinks or traversal')
        # Rootless negative tests must never fall back to an operator's library.
        if any((p / 'governance/sources.lock.yaml').is_file()
               or ((p / 'knowledge').is_dir() and (p / 'docs-raw').is_dir()) for p in self.work.parents):
            raise ValueError('--run must be outside any knowledge library')
        self.work.mkdir(mode=0o700)
        self.library = self.work / 'library'
        self.report = {'deployment': args.deployment, 'fixture': str(self.library),
                       'startedAt': datetime.now(timezone.utc).isoformat(),
                       'scope': 'Linux execution host, scripted CLI and full host stdio profile',
                       'status': 'RUNNING', 'steps': []}

    def save(self):
        write(self.work / 'commands.json', json.dumps(self.report, ensure_ascii=False, indent=2) + '\n')

    def prepare(self):
        cli_package = self.args.cli.parents[2]
        mcp_package = self.args.mcp.parents[1]
        for package, name, entry in ((cli_package, 'cli', 'distribution/npm/knowledge.js'),
                                     (mcp_package, 'mcp', 'bin/knowledge-mcp.js')):
            metadata = json.loads((package / 'package.json').read_text(encoding='utf-8'))
            if metadata['name'] != '@himate/knowledge-' + name or package / entry != getattr(self.args, name):
                raise ValueError(f'Expected an npm installation for --{name}')
            self.report[name + '_version'] = metadata['version']
            self.report[name + '_entry_sha256'] = digest(package / entry)
        if (cli_package / 'runtime/deployment/team-usage-policy.json').exists():
            raise ValueError('Use a test build without an external usage endpoint')
        # Reuse the installed npm launcher and its unmodified postinstall, but
        # isolate its installation and account state. Each fixture root owns its usage DB.
        subprocess.run([self.args.node, cli_package / 'distribution/npm/install.js'],
                       cwd=self.work, env=self.env, check=True, capture_output=True, timeout=60)
        self.report['manifest_sha256'] = digest(self.work / 'HOME/.himate/knowledge/runtime/manifest.json')

        def help_for(*argv):
            return subprocess.check_output([self.args.cli, *argv], cwd=self.work, env=self.env,
                                           encoding='utf-8', timeout=30)
        self.report['cli_help'] = cli_commands(help_for('--help'), lambda name: help_for('help', name))
        self.report['advertised_cli'] = declared_cli(cli_package / 'runtime', self.report['cli_help'])
        self.report['command_map'] = mcp_definitions(mcp_package / 'src')
        self.save()

    def record(self, channel, name, invoke, expected=None):
        started = time.monotonic()
        step = {'channel': channel, 'name': name, 'outcome': 'FAIL'}
        if expected:
            step['expected_error'] = expected
        try:
            result = invoke(step)
            codes = [item.get('code') for item in result.get('diagnostics', [])]
            data = result.get('data') or {}
            if data.get('error'):
                codes.append(data['error'])
            step.update(status=result.get('status'), phase=result.get('phase'), codes=codes)
            if expected:
                offline = expected == 'USAGE_UPLOAD_UNREACHABLE'
                status, phase, exit_code = ('failed', 'failed', 1) if offline else ('error', 'invalid', 2)
                assert (step['status'], step['phase'], codes) == (status, phase, [expected]), step
                assert step.get('exit_code', exit_code) == exit_code and step.get('is_error', True), step
                step['outcome'] = 'EXPECTED_BLOCK'
            else:
                assert step.get('exit_code', 0) == 0 and step.get('is_error', False) is False, step
                assert not result.get('cli_exit_code') and step['status'] == 'ok', step
                assert step['phase'] not in (None, 'blocked', 'failed', 'invalid', 'error') and not data.get('error'), step
                step['outcome'] = 'PASS'
            return data
        finally:
            step['milliseconds'] = round((time.monotonic() - started) * 1000)
            self.report['steps'].append(step)
            self.save()

    def cli(self, *args, request=None, expected=None, root=None):
        def invoke(step):
            options = [] if args == ('--version',) else ['--json']
            options += root_option(args, root or self.library)
            if request is not None:
                options += ['--input', '-']
            output = subprocess.run([self.args.cli, *args, *options], cwd=self.work, env=self.env,
                                    encoding='utf-8', input=None if request is None else json.dumps(request),
                                    capture_output=True, timeout=180)
            step.update(exit_code=output.returncode, stdout_sha256=hashlib.sha256(output.stdout.encode()).hexdigest())
            if args == ('--version',):
                assert output.stdout.strip() == 'knowledge ' + self.report['cli_version']
                return {'status': 'ok', 'phase': 'version'}
            response = json.loads(output.stdout.strip())
            if args[0] == 'setup' or '--environment-only' in args:
                assert response.get('status') == 'ready' and response.get('toolkit_version') == self.report['cli_version']
                assert response.get('tool_root') == str(self.work / 'HOME/.himate/knowledge')
                return {'status': 'ok', 'phase': 'ready', 'data': response}
            return checked_result(response)
        name = args[0]
        if len(args) > 1 and (args[0] in ('source', 'repo', 'usage', 'library', 'raw', 'panel', 'maintain', 'ingest', 'patrol', 'workflow')
                              or args[:2] in (('query', 'read'), ('query', 'search'))):
            name += ' ' + args[1]
        return self.record('cli', name, invoke, expected)

    def tool(self, name, values=None, *, expected=None):
        def invoke(step):
            result = self.client.send('tools/call', {'name': f'knowledge_{name}', 'arguments': values or {}})
            step.update(request_id=self.client.counter, is_error=result.get('isError', False),
                        result_sha256=hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest())
            return checked_result(result['structuredContent'])
        return self.record('mcp', f'knowledge_{name}', invoke, expected)

    def fixture(self):
        shim = self.work / 'bin' / 'crontab'
        write(shim, '#!/bin/sh\nset -eu\nfile="$HOME/acceptance-crontab"\n'
              'case "$1" in\n-l) if [ -f "$file" ]; then cat "$file"; else echo "no crontab" >&2; exit 1; fi ;;\n'
              '-) cat > "$file" ;;\n*) exit 2 ;;\nesac\n')
        shim.chmod(0o700)
        self.report['scheduler_environment'] = 'owned crontab adapter fixture'
        (self.work / 'empty-hooks').mkdir()
        self.cli('--version')
        self.cli('doctor', '--environment-only', '--dependencies-only')
        self.seed(self.library, 7, 'seven')
        self.other = self.work / 'alternate' / 'library'
        self.seed(self.other, 3, 'three', publish=not first_search_supported(self.report))

    def seed(self, root, count, word, *, publish=True):
        code = root.parent / 'code'
        body = f'# Aster retry\n\nAster retries exactly {word} times.\n'
        write(root / 'config.yml', "schema_version: '2.0'\nworkspace_id: full-operations\ncode_root: ../code\nmodules:\n- path: radio\n")
        write(root / 'governance/sources.lock.yaml', "schema_version: '2.0'\nresources: []\nsnapshots: []\n")
        write(root / '.gitignore', '.build/\n.scratch/\nartifacts/\n')
        write(root / 'docs-raw/specs/aster.md', body)
        write(code / 'radio/retry.c', f'int retries(void) {{ return {count}; }}\n')
        (root / 'knowledge/rules').mkdir(parents=True)
        empty_hooks = self.work / 'empty-hooks'
        for repo in (root, code):
            def git(*words):
                subprocess.run(['git', '-C', str(repo), *words], text=True, check=True, capture_output=True, env=self.env, timeout=20)
            git('init', '--quiet', '--initial-branch=master')
            git('config', 'user.name', 'Synthetic Acceptance')
            git('config', 'user.email', 'acceptance@example.invalid')
            git('config', 'core.hooksPath', str(empty_hooks))
            git('add', '.')
            git('commit', '--quiet', '-m', 'Synthetic baseline')
            git('update-ref', 'refs/remotes/origin/master', 'HEAD')
        self.cli('source', 'register', root=root, request={'path': 'docs-raw/specs/aster.md', 'source_id': 'doc-aster'})
        self.cli('source', 'register', root=root, request={'kind': 'code', 'path': 'code/radio/retry.c', 'source_id': 'code-retry'})
        write(root / 'knowledge/rules/shared.md', '---\n' + json.dumps({'id': 'shared', 'tags': ['radio'],
              'doc_ref': [{'doc_id': 'doc-aster', 'line_start': 1, 'line_end': 3}],
              'code_ref': [{'code_id': 'code-retry', 'line_start': 1, 'line_end': 1, 'symbol': 'retries'}]})
              + '\n---\n' + body)
        if publish:
            self.cli('maintain', 'reindex', root=root)

    @contextmanager
    def connected(self, root, *, run_id=None, roots=None, initialize_on_search=False):
        with (self.work / 'mcp.stderr').open('a', encoding='utf-8') as stderr:
            config = self.work / 'host-profile.json'
            declared = self.report['command_map']
            if roots:
                declarations = {op: declared[op] for op in
                                ('system-info', 'published-search', 'published-read', 'source-resolve')}
                profile = {'profile': 'model', 'allowed_operations': list(declarations),
                           'knowledge_roots': [{'name': p.parent.name, 'knowledge_root': str(p)} for p in roots]}
                if initialize_on_search:
                    profile['initialize_on_search'] = True
            elif run_id is None:
                # Even if requested, a connection without an assigned run must hide controls.
                profile = {'profile': 'host', 'allowed_operations': list(declared)}
                declarations = {op: name for op, name in declared.items() if not op.startswith('workflow-')}
            else:
                declarations = {op: name for op, name in declared.items()
                                if op.startswith('workflow-') or op == 'system-info'}
                profile = {'profile': 'host', 'workflow_run_id': run_id, 'allowed_operations': list(declarations)}
            write(config, json.dumps(profile))
            target = [] if roots else ['--knowledge-root', str(root)]
            self.client = Stdio([self.args.node, self.args.mcp, *target, '--config', str(config)],
                                self.work, stderr, self.env)
            try:
                self.client.send('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                                'clientInfo': {'name': 'beta-acceptance', 'version': '1'}})
                self.client.send('notifications/initialized', notify=True)
                names = []
                options = {}
                while True:
                    page = self.client.send('tools/list', options)
                    names.extend(tool['name'] for tool in page['tools'])
                    cursor = page.get('nextCursor')
                    if not cursor:
                        break
                    if not page['tools'] or len(names) >= len(declarations):
                        raise ValueError('MCP tools/list pagination did not finish')
                    options = {'cursor': cursor}
                if sorted(names) != sorted(declarations.values()):
                    raise ValueError('tools/list differs from the installed MCP declarations for this profile')
                self.report['advertised_mcp'] = sorted(set(self.report.get('advertised_mcp', [])) | set(names))
                self.save()
                yield
            finally:
                self.client.close()
            # A late usage-sync failure is only reported on shutdown. Check
            # after finally so a failed business call keeps its own error.
            code = self.client.stream.returncode
            self.report.setdefault('mcp_exits', []).append(code)
            if code != 0:
                raise RuntimeError(f'MCP shutdown failed ({code}). Check mcp.stderr.')

    def missing_root(self):
        # These are the only deliberately unscoped library requests.
        def probe(*args):
            return subprocess.run(args, cwd=self.work, env=self.env, encoding='utf-8',
                                  input='', capture_output=True, timeout=30)
        cli = probe(self.args.cli, 'read', 'shared', '--json')
        refusal = checked_result(json.loads(cli.stdout))
        codes = [item['code'] for item in refusal['diagnostics']]
        assert (cli.returncode, refusal['status'], refusal['phase'], codes) == (
            2, 'error', 'invalid', ['KNOWLEDGE_ROOT_UNAVAILABLE']), refusal
        mcp = probe(self.args.node, self.args.mcp)
        assert mcp.returncode == 1 and 'KNOWLEDGE_UNCONFIGURED' in mcp.stderr and '--knowledge-root' in mcp.stderr, mcp
        return {'cli': codes[0], 'mcp': 'KNOWLEDGE_UNCONFIGURED'}

    def run_tools(self):
        # Test a legacy per-installation record only under this fresh, private HOME.
        old = self.work / 'HOME/.himate/knowledge/state/binding.json'
        assert not old.exists()
        evidence = {'clean': self.missing_root(), 'cli': [], 'mcp': []}
        old.parent.mkdir(parents=True, exist_ok=True)
        with old.open('x', encoding='utf-8') as stream:
            json.dump({'knowledge_root': str(self.other)}, stream)
        before = digest(old)
        evidence['legacy'] = self.missing_root()
        if first_search_supported(self.report):
            self.exercise_first_search()

        for root, word in [(self.library, 'seven'), (self.other, 'three'), (self.library, 'seven')]:
            cli = self.cli('read', 'shared', root=root)
            with self.connected(root):
                context = self.tool('read_context')
                assert context['knowledge_root'] == str(root), context
                mcp = self.tool('read', {'card_id': 'shared', 'view_revision': context['view_revision']})
            for name, data in [('cli', cli), ('mcp', mcp)]:
                assert data['card_id'] == 'shared' and f'exactly {word} times.' in data['body'], data
                evidence[name].append(word)
        self.exercise_multi_root()
        with self.connected(self.library):
            self.exercise_tools()
        self.direct_cli()
        if 'workflow claim' in self.report['advertised_cli'] or 'workflow-claim' in self.report['command_map']:
            self.exercise_workflows()
        assert set(self.report['advertised_mcp']) == set(self.report['command_map'].values())
        assert digest(old) == before, 'Commands changed the old installation state'
        self.report['root_isolation'] = evidence

    def exercise_first_search(self):
        # B has formal cards but has never been published. Do not open the
        # workbench or prepare B with a manual refresh before this check.
        a, b = self.library, self.other
        before = self.cli('library', 'overview', root=a)['view_revision']
        cold = self.cli('library', 'overview', root=b, expected='PANEL_VIEW_UNAVAILABLE')
        assert cold.get('index_state') == 'missing', cold
        with self.connected(None, roots=(a, b), initialize_on_search=True):
            info = self.tool('system_info')
            assert info['capabilities']['search_initialization'] is True
            hits = [self.tool('search', {'knowledge_root': str(root), 'query': 'Aster'})
                    for root in (a, b, b)]
            for root, hit in zip((a, b, b), hits, strict=True):
                assert hit['knowledge_root'] == str(root) and hit['matches'][0]['card_id'] == 'shared'
            read = self.tool('read', {'knowledge_root': str(b), 'card_id': 'shared',
                                      'view_revision': hits[1]['view_revision']})
            assert read['root_id'] == hits[1]['root_id'] != hits[0]['root_id']
            assert 'exactly three times' in read['body'] and read['citation_markdown']
            self.report['first_search'] = {
                'warm_before': before, 'cold_before': cold['index_state'],
                'revisions': [hit['view_revision'] for hit in hits],
                'read_revision': read['view_revision'], 'card_id': read['card_id']}
            validate_first_search(self.report)
            self.save()

    def exercise_multi_root(self):
        roots = (self.library, self.other)
        with self.connected(None, roots=roots):
            client = self.client
            pid = client.stream.pid
            info = self.tool('system_info')
            ids = {r['knowledge_root']: r['root_id'] for r in info['knowledge_roots']}
            assert set(ids) == set(map(str, roots))
            proof = {'pid': pid, 'roots': [ids[str(p)] for p in roots], 'sources': [], 'rejected': []}
            requests = []
            for root in roots:
                result = self.tool('search', {'knowledge_root': str(root), 'query': 'Aster'})
                assert result['root_id'] == ids[str(root)] and result['matches'][0]['card_id'] == 'shared'
                requests.append({'knowledge_root': str(root), 'card_id': 'shared',
                                 'view_revision': result['view_revision']})
                source = self.tool('source_resolve', {'knowledge_root': str(root), 'source_id': 'code-retry'})
                ref = (root / source['text_ref']).resolve(strict=True)
                assert ref.is_relative_to(root) and source['root_id'] == ids[str(root)]
                proof['sources'].append(int(re.search(r'return (\d+);', ref.read_text(encoding='utf-8'))[1]))

            def observed(index, data):
                request = requests[index]
                assert data['knowledge_root'] == request['knowledge_root']
                assert data['root_id'] == ids[request['knowledge_root']]
                assert data['card_id'] == 'shared' and data['view_revision'] == request['view_revision']
                return re.search(r'exactly (\w+) times\.', data['body'])[1]

            proof['sequence'] = [observed(i, self.tool('read', requests[i])) for i in (0, 1, 0)]
            order = (1, 0, 1, 0)
            batch = [client.submit('tools/call', {'name': 'knowledge_read', 'arguments': requests[i]})
                     for i in order]
            replies = client.collect(batch)
            assert all(not r.get('isError') for r in replies)
            proof['parallel'] = [observed(i, checked_result(r['structuredContent'])['data'])
                                 for i, r in zip(order, replies, strict=True)]
            for label, target in [('missing', {}), ('unbound', {'knowledge_root': str(self.work)})]:
                result = client.send('tools/call', {'name': 'knowledge_search', 'arguments': {
                    'query': 'Aster', **target}})
                assert result.get('isError') and 'knowledge_root' in json.dumps(result).lower(), result
                proof['rejected'].append(label)
            proof['recovered'] = observed(0, self.tool('read', requests[0]))
            assert client is self.client and client.stream.pid == pid and client.stream.poll() is None
            proof['initializations'] = client.initializations
            validate_multi_root(proof)
            self.report['multi_root_isolation'] = proof
            self.save()

    def exercise_workflows(self):
        # Use only our disposable alternate library. The business connection
        # keeps its ordinary permissions. Each control session owns one run.
        for channel in ('cli', 'mcp'):
            for finish in ('release', 'discard'):
                run_id = f'beta-{channel}-{finish}'
                with self.connected(self.other, run_id=run_id):
                    def control(action):
                        if channel == 'cli':
                            return self.cli('workflow', action, '--run-id', run_id, root=self.other)
                        return self.tool('workflow_' + action)

                    assert control('claim')['owned']
                    assert control('recover')['state'] == 'active'  # Safe no-op without a journal.
                    if finish == 'discard':
                        source = f'docs-raw/specs/{run_id}.md'
                        write(self.other / source, '# Isolated draft\n\nAn unpublished fixture.\n')
                        self.cli('ingest', 'scan', '--run-id', run_id, root=self.other, request={'source': source})
                    state = control('status')
                    assert state['owned'] and state['can_discard'] == (finish == 'discard'), state
                    assert control(finish)['state'] == 'idle'
                    assert self.cli('workflow', 'status', root=self.other)['state'] == 'idle'
                    if finish == 'discard':
                        assert (self.other / source).is_file()

    def exercise_tools(self):
        tool = self.tool
        info = tool('system_info')
        assert info['context']['knowledge_root'] == str(self.library), info
        assert info['cli']['runtime_version'] == self.report['cli_version']
        assert info['package_version'] == self.report['mcp_version']
        tool('read_context')
        tool('overview')
        tool('cards')
        tool('graph', {'scope': 'global'})
        found = tool('search', {'query': 'Aster retry'})
        assert any(item['card_id'] == 'shared' for item in found['matches']), found
        assert 'exactly seven' in tool('read', {'card_id': 'shared', 'view_revision': found['view_revision']})['body']
        tool('read_path', {'path': 'knowledge/rules/shared.md'})
        tool('refresh')
        tool('doctor')
        tool('environment_check')
        tool('environment_install')
        tool('usage_summary', {'days': 7})
        event = {'event_id': 'acceptance-citation', 'type': 'citation', 'card_id': 'shared',
                 'title': 'Aster retry', 'occurred_at': int(time.time() * 1000)}
        recorded = tool('usage_sync', {'events': [event]})
        repeated = tool('usage_sync', {'events': [event]})
        assert recorded['totals'] == repeated['totals'], 'Retry duplicated a usage event'
        tool('usage_export', {'knowledge_base_id': 'isolated-acceptance', 'environment': 'test'})
        tool('usage_upload_status')
        tool('usage_upload', expected='USAGE_REPORTING_NOT_CONFIGURED')
        self.collector(tool)
        tool('source_list')
        tool('source_resolve', {'source_id': 'doc-aster'})
        material = tool('source_extract', {'source_id': 'doc-aster'})
        if material.get('read_id'):
            tool('source_renew', {'read_id': material['read_id'], 'ttl_seconds': 120})
            tool('source_release', {'read_id': material['read_id']})
        tool('raw_list', {'path': '', 'limit': 40})
        tool('raw_path', {'path': 'specs/aster.md'})
        tool('raw_mkdir', {'path': 'empty-category'})
        tool('raw_rmdir', {'path': 'empty-category'})
        stage = self.work / 'staging.md'
        write(stage, '# Upload intake\n\nAn isolated fixture with unusual whitespace.\n')
        entry = {'staged_path': str(stage), 'expected_size': stage.stat().st_size, 'expected_sha256': digest(stage)}
        tool('raw_save', {**entry, 'path': 'specs/raw-upload.md'})
        tool('intake_categories')
        name = 'intake.md'
        tool('intake_preflight', {'files': [{'path': name, 'staged_path': str(stage),
              'size': stage.stat().st_size, 'sha256': digest(stage), 'sample': True}]})
        tool('intake_save', {'category': 'specs', 'document_path': name, 'files': [{**entry, 'path': name}]})
        for path in ('docs-raw/specs/raw-upload.md', f'docs-raw/specs/{name}'):
            assert digest(self.library / path) == digest(stage), path
        tool('source_register', {'path': 'docs-raw/specs/raw-upload.md', 'kind': 'doc'})
        task = tool('ingest_scan', {'source': 'docs-raw/specs/raw-upload.md'})
        tool('ingest_status')
        if task.get('source'):
            self.plan(task)
        tool('ingest_check')
        tool('ingest_commit', {'reason': 'The isolated source is a test duplicate and warrants no new card.'})
        tool('patrol_sync')
        tool('patrol_plan')
        tool('maintain_audit')
        maintain = tool('maintain_prepare', {'source': 'code-retry'})
        if maintain.get('task_type') == 'card_maintenance' and maintain.get('mode') != 'mechanical':
            self.plan(maintain)
        tool('maintain_check')
        tool('maintain_commit', {'reason': 'The isolated maintenance fixture requires no card changes.'})
        tool('patrol_reindex', {'full': False})
        tool('patrol_complete')
        tool('repo_status')
        tool('repo_commit', {'approved': True, 'upload': False, 'message': 'test: isolated comprehensive acceptance fixture'})
        tool('prepare_update')

    def exercise_feedback(self, tool):
        """Two actions on the same card survive a replay, without increasing usage totals."""
        if 'usage settings' not in self.report['advertised_cli'] and 'usage-settings' not in self.report['command_map']:
            return None  # A matched pair of older packages has no event support.
        event = {'event_id': 'feedback:issue', 'type': 'feedback', 'card_id': 'shared', 'title': 'Aster retry',
                 'verdict': 'issue', 'reason': 'missing_condition', 'note': 'Synthetic retry condition',
                 'occurred_at': int(time.time() * 1000)}
        events = [event, dict(event, event_id='feedback:accurate', verdict='accurate', reason='', note='')]
        request = {'events': events}
        totals = tool('usage_summary', {})['totals']
        for channel, ack in [('host', tool('usage_sync', request)), ('CLI', self.cli('usage', 'sync', request=request))]:
            assert (ack.get('acknowledged_event_ids') == [item['event_id'] for item in events]
                    and ack.get('totals') == totals and not {'note', 'token'}.intersection(ack)), (
                f'Unexpected {channel} feedback acknowledgement')
        return events

    @contextmanager
    def receiver(self, name, offline=None):
        """Two independent loopback collectors, with no credentials on the command line."""
        data_dir = self.work / (name + '-data')
        command = [sys.executable, self.args.collector]
        initial = subprocess.check_output([*command, 'init', '--data-dir', str(data_dir), '--json'], text=True,
                                          env=self.env, cwd=self.work, timeout=20)
        token = json.loads(initial)['data']['token']
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
            address = f'http://127.0.0.1:{port}'
            if offline:
                offline(address, token)
        urlopen = build_opener(ProxyHandler({})).open

        def get(path):
            with urlopen(address + '/api/' + path, timeout=5) as response:
                return json.load(response)

        with (self.work / (name + '.log')).open('w', encoding='utf-8') as log:
            process = subprocess.Popen([*command, 'serve', '--data-dir', str(data_dir),
                                        '--host', '127.0.0.1', '--port', str(port), '--json'], stdout=log, stderr=log,
                                        env=self.env, cwd=self.work)
            try:
                for _ in range(50):
                    try:
                        with urlopen(address + '/health', timeout=1):
                            break
                    except OSError:
                        time.sleep(0.05)
                else:
                    raise RuntimeError('Loopback collector unavailable')
                assert process.poll() is None, 'collector startup failed'
                yield address, token, get
            finally:
                process.terminate()
                process.wait(timeout=10)

    def collector(self, tool):
        feedback = None

        def offline(address, token):
            nonlocal feedback
            self.cli('usage', 'configure', request={'collector_url': address, 'token': token,
                     'knowledge_base_id': 'isolated-acceptance', 'environment': 'test', 'schedule': True})
            assert self.cli('usage', 'schedule').get('installed') is True
            feedback = self.exercise_feedback(tool)
            result = self.cli('usage', 'upload', expected='USAGE_UPLOAD_UNREACHABLE')
            assert result.get('error') == 'USAGE_UPLOAD_UNREACHABLE', result
            if feedback:
                assert result['feedback_error'] == 'USAGE_UPLOAD_UNREACHABLE'
                assert tool('usage_upload_status')['pending_feedback'] == 2

        with self.receiver('collector', offline) as (address, token, get):
            first, repeated = tool('usage_upload'), tool('usage_upload')
            assert first.get('uploaded_days', 0) > 0, first
            assert repeated.get('uploaded_days') == 0 and repeated.get('skipped_days', 0) > 0, repeated
            self.cli('usage', 'upload')
            self.cli('usage', 'run')
            self.cli('usage', 'run')
            summary = get('summary?environment=test')
            self.report['collector'] = {'first_upload': first['uploaded_days'],
                                        'repeated_upload': repeated['uploaded_days'],
                                        'dashboard_reachable': bool(summary)}
            if feedback:
                assert first['uploaded_feedback'] == 2 and repeated['uploaded_feedback'] == 0
                assert tool('usage_upload_status')['pending_feedback'] == 0
                result = get('feedback?knowledge_base_id=isolated-acceptance&environment=test')
                assert result['totals'] == {'total': 2, 'accurate': 1, 'issue': 1}
                card, = result['cards']
                assert card['card_id'] == feedback[0]['card_id']
                expected = [{k: item[k] for k in ('verdict', 'reason', 'note', 'occurred_at')} for item in feedback]
                assert sorted(card['entries'], key=lambda row: row['verdict']) == expected[::-1]
                # Stop the legacy per-root task before testing shared task ownership.
                self.cli('usage', 'configure', request={'enabled': False})
                proof = self.shared_reporting(tool, address, token, get, feedback)
                self.report['collector'].update(feedback=result['totals'], settings_checked=True, shared=proof)
            validate_feedback(self.report)
            self.save()

    def shared_reporting(self, tool, address, token, get, feedback):
        def settings(action, **options):
            return tool('usage_settings', {'action': action, **options})

        configured = self.cli('usage', 'settings', request={
            'action': 'save', 'mode': 'custom', 'collector_url': address, 'token': token})
        status = settings('status', check_schedule=True)
        assert configured == status and status['mode'] == 'custom' and status['token_configured']
        assert token not in json.dumps(status) and settings('test')['status'] == 'ok'

        # Delete just the owned fixture, never the execution host's real crontab.
        tab = self.work / 'HOME/acceptance-crontab'
        original = tab.read_bytes()
        assert original.count(b'0 8 * * * ') == 1
        tab.write_bytes(b'')
        task = [status['time'], settings('status', check_schedule=True)['schedule_status']]
        assert not tab.read_bytes()
        task.append(settings('repair')['schedule_status'])
        assert not settings('repair')['usage_reporting']['changed'] and tab.read_bytes() == original

        roots = [self.work / project / name for project, name in
                 [('alpha', 'wifi'), ('beta', 'wifi'), ('gamma', 'ble')]]
        now = feedback[0]['occurred_at']
        yesterday = now - 86_400_000

        def sync(root, events):
            return self.cli('usage', 'sync', root=root, request={'events': events})['totals']['reads']

        def reads(root, batch, count, timestamp):
            return sync(root, [{'event_id': f'{batch}:{i}', 'card_id': 'shared', 'type': 'cache_read',
                                'title': 'Aster retry', 'occurred_at': timestamp} for i in range(count)])

        for root, count in zip(roots, [10, 6, 3]):
            self.seed(root, 7, 'seven')
            assert reads(root, 'first', count, yesterday) == count
        scope = self.cli('usage', 'settings', root=roots[0], request={'action': 'status'})['report_scope']
        issue, accurate = [dict(event, report_scope=scope) for event in feedback]
        assert sync(roots[0], [issue]) == 10

        def aggregate(fetch, name='wifi', environment='production'):
            return fetch(f'summary?environment={environment}&knowledge_base_id={name}')['totals']['reads']

        wifi = []
        for attempt in range(3):
            if attempt == 2:
                assert reads(roots[0], 'increment', 2, yesterday) == 12
            assert settings('upload')['failed'] == 0
            wifi.append(aggregate(get))

        # The confirmed date stays at A. Unsent reads and one feedback event follow
        # the next upload to B. A read while reporting is disabled stays local.
        assert reads(roots[0], 'pending', 4, now) == 16
        assert sync(roots[0], [accurate]) == 16
        settings('save', mode='disabled')
        task.append(settings('repair')['schedule_status'])
        assert not tab.read_bytes()
        assert reads(roots[0], 'private', 1, now) == 17
        with self.receiver('collector-next') as (next_address, next_token, get_next):
            task.append(settings('save', mode='custom', collector_url=next_address,
                                 token=next_token)['schedule_status'])
            assert tab.read_bytes() == original
            assert self.cli('usage', 'settings', root=roots[0], request={'action': 'status'})['report_scope'] == scope
            assert sync(roots[0], [issue, accurate]) == 17
            daily = self.cli('usage', 'run')
            again = self.cli('usage', 'run')
            assert settings('upload')['failed'] == 0
            pending = self.cli('usage', 'upload-status', root=roots[0])['pending_feedback']
            old_votes = get('feedback?knowledge_base_id=wifi')['totals']
            new_votes = get_next('feedback?knowledge_base_id=wifi')['totals']
            assert old_votes == {'total': 1, 'issue': 1, 'accurate': 0}
            assert new_votes == {'total': 1, 'issue': 0, 'accurate': 1}
            assert settings('save', mode='default')['mode'] == 'default'
            return {
                'task': task, 'wifi_reads': wifi, 'ble_reads': aggregate(get, 'ble'),
                'local_reads': [self.cli('usage', 'summary', root=root)['totals']['reads'] for root in roots],
                'daily': [daily['uploaded_days'], daily['uploaded_feedback'], again['attempted']],
                'after_switch': {
                    'old_reads': aggregate(get), 'new_reads': aggregate(get_next),
                    'other_reads': aggregate(get_next, 'ble'), 'test_reads': aggregate(get_next, 'wifi', 'test'),
                    'old_feedback': old_votes['total'], 'new_feedback': new_votes['total'],
                    'unconfirmed': pending,
                },
            }

    def direct_cli(self):
        cli = self.cli
        cli('doctor')
        cli('setup', '--dependencies-only')
        cli('install-command', '--bin-dir', str(self.work / 'new-bin'))
        cli('search', 'Aster retry')
        cli('read', 'shared')
        cli('query', 'Aster retry')
        cli('query', 'search', 'Aster retry')
        cli('query', 'read', 'shared')
        for group in ('library', 'panel'):
            cli(group, 'overview')
            cli(group, 'cards')
            cli(group, 'graph', request={'scope': 'global'})
            cli(group, 'search', request={'query': 'Aster retry'})
            cli(group, 'read', request={'card_id': 'shared'})
        cli('raw', 'list', request={'path': ''})
        cli('raw', 'path', request={'path': 'specs/aster.md'})
        cli('raw', 'mkdir', request={'path': 'cli-empty-category'})
        cli('raw', 'rmdir', request={'path': 'cli-empty-category'})
        stage = self.work / 'cli-staging.md'
        write(stage, '# CLI upload\n\nA second isolated test original.\n')
        entry = {'staged_path': str(stage), 'expected_size': stage.stat().st_size, 'expected_sha256': digest(stage)}
        cli('raw', 'save', request={**entry, 'path': 'specs/cli-direct.md'})
        cli('raw', 'categories')
        cli('raw', 'preflight', request={'files': [{'path': 'cli-package.md', 'staged_path': str(stage),
             'size': stage.stat().st_size, 'sha256': digest(stage), 'sample': False}]})
        cli('raw', 'save-package', request={'category': 'specs', 'document_path': 'cli-package.md',
             'files': [{**entry, 'path': 'cli-package.md'}]})
        cli('panel', 'raw-list', request={'path': ''})
        cli('panel', 'raw-path', request={'path': 'specs/aster.md'})
        cli('panel', 'raw-mkdir', request={'path': 'panel-empty'})
        cli('panel', 'raw-rmdir', request={'path': 'panel-empty'})
        cli('panel', 'raw-save', request={**entry, 'path': 'specs/panel-direct.md'})
        cli('panel', 'intake-categories')
        cli('panel', 'intake-preflight', request={'files': [{'path': 'panel.md', 'staged_path': str(stage),
             'size': stage.stat().st_size, 'sha256': digest(stage), 'sample': False}]})
        cli('panel', 'intake-save', request={'category': 'specs', 'document_path': 'panel.md',
             'files': [{**entry, 'path': 'panel.md'}]})
        for name in ('cli-direct', 'cli-package', 'panel-direct', 'panel'):
            assert digest(self.library / f'docs-raw/specs/{name}.md') == digest(stage)
        cli('source')
        cli('source', 'list')
        cli('source', 'resolve', request={'source_id': 'doc-aster'})
        cli('source', 'resolve-source', request={'source_id': 'doc-aster'})
        material = cli('source', 'extract', request={'source_id': 'doc-aster'})
        if material.get('read_id'):
            cli('source', 'renew', request={'read_id': material['read_id'], 'ttl_seconds': 120})
            cli('source', 'release', request={'read_id': material['read_id']})
        cli('source', 'cleanup')
        cli('source', 'configure', request={'path': str(self.work / 'code')})
        cli('maintain')
        cli('maintain', 'audit')
        cli('maintain', 'references')
        cli('maintain', 'audit-references')
        cli('maintain', 'lint')
        cli('lint')
        source = self.work / 'code/radio/retry.c'
        write(source, '/* Isolated source relocation */\n' + source.read_text(encoding='utf-8'))
        task = cli('maintain', 'prepare', request={'source': 'code-retry'})
        if task.get('task_type') == 'card_maintenance' and task.get('source'):
            if task.get('mode') != 'mechanical':
                self.plan(task)
            cli('maintain', 'check')
            cli('maintain', 'commit', request={'reason': 'The isolated code evidence has been relocated.'})
        cli('status')
        cli('usage', 'summary', request={'days': 7})
        cli('usage', 'sync', request={'events': []})
        cli('usage', 'export', request={'knowledge_base_id': 'isolated-acceptance', 'environment': 'test'})
        cli('usage', 'upload-status')
        cli('usage', 'collector', expected='USAGE_COLLECTOR_MOVED')
        task = cli('ingest', 'scan', request={'source': 'docs-raw/specs/intake.md'})
        if task.get('source'):
            self.plan(task)
            cli('review')
            cli('apply', request={'reason': 'Synthetic duplicate; no additional card required.'})
        task = cli('ingest', 'scan', request={'source': 'docs-raw/specs/cli-direct.md'})
        if task.get('source'):
            self.plan(task)
            cli('ingest', 'status')
            cli('ingest', 'check')
            cli('ingest', 'commit', request={'reason': 'Finished reviewing the isolated original.'})
        cli('patrol', 'sync')
        cli('patrol', 'plan')
        cli('patrol', 'reindex', request={'full': False})
        cli('patrol', 'complete')
        cli('repo', 'status')
        cli('repo', 'commit', request={'approved': True, 'upload': False,
             'message': 'test: finish direct CLI acceptance fixture'})

    def plan(self, task):
        data = {'cards': []}
        if 'document_review' in task:
            scope = task['document_review']
            data['source_units'] = [[scope['start_unit'], scope['end_unit']]]
        write(self.library / '.build/plan.md', '---\n' + json.dumps(data) + '\n---\nScripted fixture review.\n')

    def run(self):
        try:
            for key in ('cli', 'node', 'mcp', 'collector'):
                file = Path(getattr(self.args, key)).resolve(strict=True)
                if not file.is_file():
                    raise ValueError(f'Expected a file for --{key}')
                setattr(self.args, key, file)
            with isolated_environment(self.work, self.args.node) as self.env:
                self.prepare()
                self.fixture()
                self.run_tools()
            if not coverage(self.report):
                raise ValueError('Execution did not cover the advertised CLI and MCP interfaces')
            self.report['status'] = 'PASS'
        except Exception as error:
            self.report['status'] = 'FAIL'
            self.report['error'] = f'{type(error).__name__}: {str(error)[:500]}'
            coverage(self.report)
        self.save()
        return self.report['status'] == 'PASS'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, help='Absolute directory to create under an existing test root')
    parser.add_argument('--deployment', choices=('linux', 'windows-ssh'), required=True)
    for key in ('cli', 'node', 'mcp'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--collector', help='Path to the standalone collector.py for a detached runner')
    args = parser.parse_args()
    if not sys.platform.startswith('linux') or not __debug__:
        parser.error('Run on the Linux execution host with Python assertions enabled')
    if not args.collector:
        args.collector = Path(__file__).resolve().parents[2] / 'himate/himate-tools/knowledge-collector/collector.py'
    matrix = Matrix(args)
    passed = matrix.run()
    print(matrix.report['status'], matrix.work / 'commands.json', matrix.report.get('error', ''))
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
