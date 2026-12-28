"""Execution-side reporting preferences. The inventory contains paths, never counts."""
from __future__ import annotations

import json
from pathlib import Path
import hashlib

from . import usage_deployment, usage_schedule
from .protocol import NodeError


def read(db):
    if db is not None and db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='reporting_settings'").fetchone():
        row = db.execute('SELECT preferences FROM reporting_settings WHERE id=1').fetchone()
        if row:
            return json.loads(row[0])
    return {}


def effective(state):
    default = state.get('default', {})
    config = state.get('custom') or default.get('usage_reporting')
    if not config:
        return None
    return {**config, 'enabled': config['enabled'] and not state.get('disabled', False)}


def for_root(state, root):
    config = effective(state)
    if config is None:
        return None
    name = Path(root).name
    return {**config, 'knowledge_base_id': name, 'knowledge_base_name': name, 'identity_mode': 'folder', '_shared': True}


def ledger(key, config):
    # Disabled periods remain local. Shared uploads use a stable scope across
    # address changes, but never mix different checkouts or environments.
    if not config or config.get('identity_mode') != 'folder':
        return key
    if not config['enabled']:
        return key + ':local'
    return key + ':' + report_scope(config, key)


def report_scope(config, key):
    # Only legacy per-root profiles own an endpoint. The shared profile picks
    # its URL and token under the upload lease, independently of the counters.
    owner = 'shared' if config.get('_shared') else config['collector_url']
    identity = [owner, config['knowledge_base_id'], config['environment'], key]
    return hashlib.sha256(json.dumps(identity).encode('utf-8')).hexdigest()


def store_identity(store, bucket):
    return hashlib.sha256((store + bucket).encode()).hexdigest()[:32] if ':' in bucket else store


def register(root, tool_root, key):
    """Read-only fast path after first use. No scheduler, network or project scan."""
    from . import usage_reporting as report
    root = Path(root).resolve(strict=True)
    with report._db(tool_root) as db:
        state = read(db)
        if db is not None:
            row = db.execute('SELECT config FROM profiles WHERE root_key=?', (key,)).fetchone()
            if row:
                return ledger(key, json.loads(row[0]))
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='usage_sources'").fetchone() and db.execute(
                    'SELECT 1 FROM usage_sources WHERE root_key=?', (key,)).fetchone():
                return ledger(key, for_root(state, root))
    with report._db(tool_root, write=True) as db:
        row = db.execute('SELECT config FROM profiles WHERE root_key=?', (key,)).fetchone()
        if row:
            return ledger(key, json.loads(row[0]))
        db.execute('INSERT OR IGNORE INTO usage_sources VALUES(?,?)', (key, str(root)))
        return ledger(key, for_root(read(db), root))


def store(db, state):
    db.execute('INSERT OR REPLACE INTO reporting_settings VALUES(1,?)', (json.dumps(state),))


def _schedule(tool_root, state, before):
    config = effective(state)
    if config and config['enabled'] and config['schedule']:
        from .usage_setup import _healthy_task
        if not _healthy_task(usage_schedule.run('status', tool_root), config['time']):
            usage_schedule.run('install', tool_root, time=config['time'])
            if not _healthy_task(usage_schedule.run('status', tool_root), config['time']):
                raise NodeError('USAGE_SCHEDULE_FAILED', '未能确认统计上报计划任务。')
    elif before:
        from .usage_setup import _profiles
        profiles = _profiles(tool_root, None, None)
        if not any(e['config']['enabled'] and e['config']['schedule'] for e in profiles):
            usage_schedule.run('remove', tool_root)


def deployment(tool_root, policy, prepare=False):
    """Install the shared task even before a knowledge root is selected."""
    from . import usage_reporting as report
    from .usage_setup import _diagnostic, _healthy_task, REPAIR_CODE
    with report._db(tool_root) as db:
        saved = read(db)
    state = dict(saved)
    if policy:
        usage_deployment.check_revision(policy, report._deployment_state(tool_root)[1].get(policy['policy_id']))
        state['default'] = policy
    config = effective(state)
    automated = bool(config and config['enabled'] and config['schedule'])
    status = 'ready' if automated else 'manual' if config and config['enabled'] else 'disabled'
    clock = config['time'] if config else usage_schedule.DEFAULT_TIME
    changed = saved != state
    diagnostics = []
    needs_setup = changed
    if automated and not changed:
        try:
            needs_setup = not _healthy_task(usage_schedule.run('status', tool_root), clock)
        except NodeError as error:
            if error.code != 'USAGE_SCHEDULE_UNAVAILABLE' or prepare:
                raise
            needs_setup = True
    if needs_setup:
        if prepare:
            with report._lease(tool_root):
                with report._db(tool_root) as db:
                    if read(db) != saved:
                        raise NodeError('USAGE_UPLOAD_BUSY', '上报设置已变更，请重试。')
                # Keep the desired destination available for local recording if
                # the scheduler is missing. Doctor will continue to report it.
                with report._db(tool_root, write=True) as db:
                    store(db, state)
                    if effective(saved) != config:
                        db.execute('DELETE FROM attempts WHERE root_key IN (SELECT root_key FROM usage_sources)')
                    if policy:
                        db.execute('INSERT OR REPLACE INTO deployment_policies VALUES(?,?,?)',
                                   (policy['policy_id'], policy['revision'], policy['digest']))
                        # Only the old team policy is superseded. Respect an
                        # explicit manual profile or an unrelated installation.
                        db.execute('DELETE FROM profiles WHERE root_key IN (SELECT root_key FROM deployment_profiles WHERE policy_id=?)',
                                   (policy['policy_id'],))
                        db.execute('DELETE FROM deployment_profiles WHERE policy_id=?', (policy['policy_id'],))
                _schedule(tool_root, state, saved)
            changed = True
        else:
            status = 'needs_setup'
            diagnostics.append(_diagnostic(REPAIR_CODE, '请在执行端通过 setup 准备统计配置和每日任务。'))
    result = dict(status=status, required=automated, configured=bool(effective(saved) or prepare),
                  profiles=[], diagnostics=diagnostics, scope='execution')
    if prepare:
        result['changed'] = changed
    if state.get('default'):
        item = state['default']
        result['deployment'] = dict(policy_id=item['policy_id'], revision=item['revision'],
            applied=status != 'needs_setup', status='needs_setup' if status=='needs_setup' else 'applied',
            effective_time=clock, time_source='policy', profiles=[])
    return result


def status(tool_root, root=None, *, check_schedule=False, inspection=None):
    from . import usage_reporting as report
    with report._db(tool_root) as db:
        state = read(db)
        rows = list(db.execute('''SELECT a.last_error,a.last_success_at FROM usage_sources s
            LEFT JOIN attempts a ON s.root_key=a.root_key
            WHERE NOT EXISTS (SELECT 1 FROM profiles p WHERE p.root_key=s.root_key)''')) if db is not None and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='usage_sources'").fetchone() else []
    config = effective(state) or {}
    errors = [entry[0] for entry in rows if entry[0]]
    data = dict(mode='disabled' if state.get('disabled') else 'custom' if state.get('custom') else 'default',
                configured=bool(config), enabled=bool(config.get('enabled')), schedule=bool(config.get('schedule')),
                token_configured=bool(config.get('token')), collector_url=config.get('collector_url'),
                time=config.get('time', usage_schedule.DEFAULT_TIME), registered=len(rows), failed=len(errors),
                last_error=next(iter(errors), None), last_success_at=max((e[1] for e in rows if e[1]),default=None),
                status='unconfigured' if not config else 'disabled' if not config['enabled'] else 'failed' if errors else 'ok')

    if check_schedule:
        if inspection is None:
            from .usage_setup import inspect_reporting
            inspection = inspect_reporting(tool_root)
        diagnostics = inspection.get('diagnostics') or []
        data['schedule_status'] = inspection['status']
        data['schedule_error'] = diagnostics[0]['code'] if diagnostics else None
    if root is not None and data['enabled']:
        from . import usage
        profile = report._profile(root, tool_root)
        if profile and profile['enabled'] and profile.get('_shared'):
            data['report_scope'] = report_scope(profile, usage.root_key(root))
    return data


def manage(tool_root, request, root=None):
    from . import usage_reporting as report
    action, mode = request.get('action'), request.get('mode')
    bad = NodeError('INVALID_USAGE_REQUEST', '请选择有效的上报操作。自定义地址需要单独填写上传凭据。')
    keys = {'action'}
    if action == 'status' and type(request.get('check_schedule')) is bool:
        keys.add('check_schedule')
    if action == 'save':
        keys.add('mode')
        if mode == 'custom':
            keys.update(('collector_url','token'))
        elif mode not in ('default','disabled'):
            raise bad
    if set(request) != keys:
        raise bad
    if action == 'repair':
        # Trusted hosts can restore the shared task. No package installation,
        # network requests or activation of a disabled/per-root configuration.
        from .usage_setup import prepare_reporting
        inspection = prepare_reporting(tool_root, shared_only=True)
        return {**status(tool_root, root, check_schedule=True, inspection=inspection),
                'usage_reporting': inspection}
    if action in ('save','enable'):
        with report._lease(tool_root):
            with report._db(tool_root) as db:
                old = read(db)
            state = {**old, 'disabled': mode == 'disabled'}
            if mode == 'custom':
                default = state.get('default', {}).get('usage_reporting', {})
                cfg = report._configuration(dict(collector_url=request['collector_url'], token=request['token'],
                       knowledge_base_id='validation', time=default.get('time',usage_schedule.DEFAULT_TIME),
                       environment=default.get('environment','production')), None)
                state['custom'] = {k:v for k,v in cfg.items() if not k.startswith('knowledge_base_')}
            elif mode == 'default':
                state.pop('custom', None)
            if action == 'enable' and not effective(state):
                raise bad
            try:
                _schedule(tool_root, state, old)
            except NodeError as error:
                # Keep the requested profile so setup can provision cron later.
                if error.code != 'USAGE_SCHEDULE_UNAVAILABLE':
                    raise
            with report._db(tool_root, write=True) as db:
                store(db, state)
                if effective(old) != effective(state):
                    db.execute('DELETE FROM attempts WHERE root_key IN (SELECT root_key FROM usage_sources)')
    elif action in ('upload','test'):
        with report._db(tool_root) as db:
            config = effective(read(db))
        if not config or not config['enabled']:
            raise NodeError('USAGE_REPORTING_NOT_CONFIGURED','请先启用统计上报。')
        if action == 'upload':
            report.run_due(tool_root, manual=True)
        else:
            try:
                answer = report.send_snapshot(config['collector_url'], config['token'], {}, endpoint='/api/check')
                if not isinstance(answer,dict) or answer.get('status') != 'ok':
                    raise ValueError()
            except Exception as err:
                raise NodeError(report._upload_error(err), '无法确认接收端，请核对执行端网络、上报地址和凭据。') from None
            return {**status(tool_root, root, check_schedule=True), 'status':'ok'}
    elif action != 'status':
        raise bad
    return status(tool_root, root, check_schedule=action != 'status' or request.get('check_schedule', False))
