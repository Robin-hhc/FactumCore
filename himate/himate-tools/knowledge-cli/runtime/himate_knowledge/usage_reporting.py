"""Explicit daily reporting of per-root cumulative usage; never on query paths."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from . import usage, usage_feedback, usage_settings
from .protocol import NodeError
from .usage_schedule import DEFAULT_TIME


def _now(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _database(tool_root):
    try:
        return usage.account_file(tool_root, 'usage-reporting.sqlite')
    except NodeError as error:
        raise NodeError('USAGE_REPORTING_UNAVAILABLE', 'Reporting state must use an ordinary local file') from error


@contextmanager
def _db(tool_root, *, write=False):
    path = _database(tool_root)
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path if write else path.as_uri() + '?mode=ro',
                                 uri=not write, timeout=1, isolation_level=None)) as db:
        if write:
            os.chmod(path, 0o600)
        db.row_factory = sqlite3.Row
        if write:
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('CREATE TABLE IF NOT EXISTS profiles(root_key TEXT PRIMARY KEY,root TEXT NOT NULL,config TEXT NOT NULL)')
                db.execute('''CREATE TABLE IF NOT EXISTS confirmations(
                    target TEXT NOT NULL,store_id TEXT NOT NULL,day TEXT NOT NULL,digest TEXT NOT NULL,
                    revision INTEGER NOT NULL,PRIMARY KEY(target,store_id,day))''')
                db.execute('''CREATE TABLE IF NOT EXISTS attempts(root_key TEXT PRIMARY KEY,
                    last_attempt_at TEXT,last_success_at TEXT,last_daily_attempt TEXT,last_error TEXT)''')
                db.execute('CREATE TABLE IF NOT EXISTS upload_lock(id INTEGER PRIMARY KEY,owner TEXT NOT NULL,expires REAL NOT NULL)')
                db.execute('''CREATE TABLE IF NOT EXISTS deployment_profiles(root_key TEXT PRIMARY KEY,
                    policy_id TEXT NOT NULL,revision INTEGER NOT NULL,digest TEXT NOT NULL,workspace_id TEXT NOT NULL)''')
                db.execute('''CREATE TABLE IF NOT EXISTS deployment_policies(policy_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,digest TEXT NOT NULL)''')
                db.execute('CREATE TABLE IF NOT EXISTS usage_sources(root_key TEXT PRIMARY KEY,root TEXT NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS reporting_settings(id INTEGER PRIMARY KEY,preferences TEXT NOT NULL)')
                yield db
                db.execute('COMMIT')
            except Exception:
                db.execute('ROLLBACK')
                raise
        else:
            # The file can appear before a concurrent first writer commits the schema.
            yield db if db.execute("SELECT 1 FROM sqlite_master WHERE name='profiles'").fetchone() else None


@contextmanager
def _lease(tool_root):
    owner = uuid4().hex
    with _db(tool_root, write=True) as db:
        row = db.execute('SELECT expires FROM upload_lock WHERE id=1').fetchone()
        if row and row['expires'] > time.time():
            raise NodeError('USAGE_UPLOAD_BUSY', 'Another reporting operation is running; retry later')
        db.execute('INSERT OR REPLACE INTO upload_lock VALUES(1,?,?)', (owner, time.time() + 120))
    try:
        yield owner
    finally:
        with _db(tool_root, write=True) as db:
            db.execute('DELETE FROM upload_lock WHERE id=1 AND owner=?', (owner,))


def _profile(root, tool_root):
    with _db(tool_root) as db:
        if db is None:
            return None
        row = db.execute('SELECT config FROM profiles WHERE root_key=?', (usage.root_key(root),)).fetchone()
        return json.loads(row['config']) if row else usage_settings.for_root(usage_settings.read(db), root)


def _deployment_state(tool_root):
    """Read ownership from the original reporting DB, including pre-migration DBs."""
    with _db(tool_root) as db:
        if db is None:
            return {}, {}
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        owners = {row['root_key']: dict(row) for row in db.execute('SELECT * FROM deployment_profiles')} if 'deployment_profiles' in tables else {}
        policies = {row['policy_id']: dict(row) for row in db.execute('SELECT * FROM deployment_policies')} if 'deployment_policies' in tables else {}
        return owners, policies


def _root(root):
    root = Path(root).resolve(strict=True)
    if not (root / 'config.yml').is_file() or not all((root / name).is_dir() for name in ('docs-raw', 'knowledge')):
        raise NodeError('KNOWLEDGE_ROOT_INVALID', 'Choose a knowledge root containing config.yml, docs-raw and knowledge')
    if os.name == 'nt':
        import ctypes
        if root.anchor.startswith('\\\\') or ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root.anchor)) == 4:
            raise NodeError('USAGE_REPORTING_REMOTE_REQUIRED', 'Use the existing SSH connection to configure/report on the Linux execution account')
    return root


def _identity(request):
    identity = request.get('knowledge_base_id')
    name = request.get('knowledge_base_name', identity)
    environment = request.get('environment', 'production')
    if request.get('identity_mode') == 'folder':
        from .usage_collection_protocol import folder_name
        if folder_name(identity) != name:
            raise NodeError('INVALID_USAGE_REQUEST', 'Expected the actual knowledge folder name')
    elif not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', identity):
        raise NodeError('INVALID_USAGE_REQUEST', 'knowledge_base_id must be a stable identifier')
    if not isinstance(name, str) or not name.strip() or len(name) > 256 or any(ord(c) < 32 for c in name):
        raise NodeError('INVALID_USAGE_REQUEST', 'knowledge_base_name must be a nonempty label')
    if environment not in {'production', 'test', 'development'}:
        raise NodeError('INVALID_USAGE_REQUEST', 'environment must be production, test or development')
    return {'knowledge_base_id': identity, 'knowledge_base_name': name, 'environment': environment}


def _snapshot_request(config):
    return {key: config[key] for key in ('knowledge_base_id', 'knowledge_base_name', 'environment',
                                         'identity_mode', 'previous_knowledge_base_id') if key in config}


def export_snapshots(root, tool_root, request, *, config=None):
    """Read every recorded day and its complete card list in one SQLite snapshot."""
    if not isinstance(request, dict) or request != _snapshot_request(request):
        raise NodeError('INVALID_USAGE_REQUEST', 'Unsupported export options')
    root = _root(root)
    if config is None:
        config = _profile(root, tool_root)
    identity = _identity(request)
    version = '1.0'
    if request.get('identity_mode') == 'folder':
        if identity['knowledge_base_id'] != root.name:
            raise NodeError('INVALID_USAGE_REQUEST', 'Knowledge folder changed. Run setup on this root.')
        version = '2.0'
        if 'previous_knowledge_base_id' in request:
            identity['previous_knowledge_base_id'] = request['previous_knowledge_base_id']
    elif 'identity_mode' in request or 'previous_knowledge_base_id' in request:
        raise NodeError('INVALID_USAGE_REQUEST', 'Invalid reporting identity')
    path, key = usage.readable_store(root, tool_root)
    if path is None:
        return {'snapshots': [], 'state': 'not_recorded'}
    from .usage_collection_protocol import validate_snapshot
    snapshots = []
    try:
        with closing(sqlite3.connect(':memory:')) as db:
            deadline = time.monotonic() + 30
            def progress(_status, _remaining, _total):
                if time.monotonic() > deadline:
                    raise NodeError('USAGE_EXPORT_BUSY', 'Usage snapshot is busy; retry reporting later')
            # SQLite backup takes brief page locks, releasing the live store
            # before card serialization/validation. Holding a read transaction
            # through slow exports would block concurrent writers.
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0.05)) as live:
                live.backup(db, pages=64, progress=progress, sleep=0.005)
            db.execute('BEGIN')
            usage._read_version(db)
            bucket = usage_settings.ledger(key, config)
            source = db.execute('SELECT revision,recorded_since FROM usage_roots WHERE root_key=?', (bucket,)).fetchone()
            if not source or not source[0]:
                return {'snapshots': [], 'state': 'not_recorded'}
            store = db.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()[0]
            store = usage_settings.store_identity(store, bucket)
            observed = bool(db.execute("SELECT 1 FROM usage_receipts WHERE root_key=? AND type='citation' LIMIT 1", (key,)).fetchone())
            rows = db.execute('SELECT day,searches,empty_searches,reads,citations FROM usage_days WHERE root_key=? ORDER BY day', (bucket,)).fetchall()
            for day, searches, empty, reads, citations in rows:
                if not (searches or reads or citations):  # Older hosts created placeholder days.
                    continue
                cards = [dict(zip(('card_id', 'title', 'reads', 'citations'), row)) for row in db.execute(
                    'SELECT card_id,title,reads,citations FROM usage_cards WHERE root_key=? AND day=? ORDER BY card_id', (bucket, day))]
                payload = {'schema_version': version, **identity,
                           'source': {'store_id': store, 'root_key': key, 'revision': source[0], 'recorded_since': source[1]},
                           'coverage': {'citations': 'observed' if observed else 'unobserved',
                                        'incomplete': False},
                           'day': day, 'totals': {'searches': searches, 'empty_searches': empty, 'reads': reads, 'citations': citations},
                           'cards': cards}
                snapshots.append(validate_snapshot(payload))
    except (sqlite3.Error, OSError, ValueError) as error:
        raise NodeError('USAGE_UNAVAILABLE', 'Local usage history could not be exported') from error
    return {'snapshots': snapshots, 'state': 'ready'}


def _configuration(request, previous):
    allowed = {'collector_url', 'token', 'knowledge_base_id', 'knowledge_base_name', 'environment', 'schedule', 'time', 'enabled'}
    if not isinstance(request, dict) or set(request) - allowed:
        raise NodeError('INVALID_USAGE_REQUEST', 'Unsupported reporting configuration')
    config = {**(previous or {}), **request}
    if 'knowledge_base_id' in request and request['knowledge_base_id'] != (previous or {}).get('knowledge_base_id'):
        config.pop('identity_mode', None)
        config.pop('previous_knowledge_base_id', None)
    identity = _identity(config)
    address, token = config.get('collector_url'), config.get('token')
    if not isinstance(address, str) or any(ord(c) < 33 for c in address):
        raise NodeError('INVALID_USAGE_REQUEST', 'collector_url must be an HTTP(S) receiver address')
    try:
        parsed = urlsplit(address)
        valid = (parsed.scheme in {'http', 'https'} and parsed.hostname and parsed.port != 0
                 and parsed.username is None and parsed.password is None and not parsed.query and not parsed.fragment
                 and parsed.path in {'', '/', '/api/ingest'})
    except ValueError:
        valid = False
    if not valid:
        raise NodeError('INVALID_USAGE_REQUEST', 'collector_url must be an HTTP(S) receiver address without credentials or query')
    if not isinstance(token, str) or not token.strip() or len(token) > 512 or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise NodeError('INVALID_USAGE_REQUEST', 'A valid receiver upload token is required')
    for name in ('enabled', 'schedule'):
        if name in config and type(config[name]) is not bool:
            raise NodeError('INVALID_USAGE_REQUEST', name + ' must be boolean')
    clock = config.get('time', DEFAULT_TIME)
    if not isinstance(clock, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', clock):
        raise NodeError('INVALID_USAGE_REQUEST', 'time must be HH:MM')
    address = address.removesuffix('/api/ingest').rstrip('/')
    if config.get('identity_mode') == 'folder':
        identity['identity_mode'] = 'folder'
        if ('previous_knowledge_base_id' in config and address == previous.get('collector_url')
                and identity['environment'] == previous.get('environment')):
            identity['previous_knowledge_base_id'] = config['previous_knowledge_base_id']
    return {**identity, 'collector_url': address, 'token': token,
            'enabled': config.get('enabled', True), 'schedule': config.get('schedule', True), 'time': clock}


def configure(root, tool_root, request, *, scheduler=None):
    root = _root(root)
    key = usage.root_key(root)
    with _lease(tool_root):
        from . import usage_schedule
        schedule = scheduler or usage_schedule.run
        previous = _profile(root, tool_root)
        config = _configuration(request, previous)
        if previous and previous['collector_url'] != config['collector_url'] and 'token' not in request:
            raise NodeError('INVALID_USAGE_REQUEST', 'A new collector address requires an explicit token')
        with _db(tool_root) as db:
            shared = usage_settings.effective(usage_settings.read(db))
            other = [json.loads(row[0]) for row in db.execute('SELECT config FROM profiles WHERE root_key<>?', (key,))]
        if not (shared and shared['enabled'] and shared['schedule']):
            if config['schedule'] and config['enabled']:
                schedule('install', tool_root, time=config['time'])
            elif not any(item['enabled'] and item['schedule'] for item in other):
                schedule('remove', tool_root)
        with _db(tool_root, write=True) as db:
            db.execute('INSERT OR REPLACE INTO profiles VALUES(?,?,?)', (key, str(root), json.dumps(config, ensure_ascii=False)))
            db.execute('DELETE FROM attempts WHERE root_key=?', (key,))
            # An explicit manual configuration takes ownership even when its
            # values happen to equal the previously deployed policy.
            db.execute('DELETE FROM deployment_profiles WHERE root_key=?', (key,))
    return upload_status(root, tool_root)


def upload_status(root, tool_root):
    root = _root(root)
    config = _profile(root, tool_root)
    result = {'configured': config is not None, 'enabled': bool(config and config['enabled']),
              'last_attempt_at': None, 'last_success_at': None, 'last_daily_attempt': None, 'last_error': None}
    if config:
        result['configuration'] = {k: v for k, v in config.items() if k not in ('token', '_shared')}
        result['token_configured'] = bool(config['token'])
        owned = _deployment_state(tool_root)[0].get(usage.root_key(root))
        if owned:
            result['deployment'] = {key: owned[key] for key in ('policy_id', 'revision', 'workspace_id')}
        with _db(tool_root) as db:
            key = usage.root_key(root)
            result['pending_feedback'] = usage_feedback.pending(root, key, config, count=True)
            row = db.execute('SELECT * FROM attempts WHERE root_key=?', (key,)).fetchone()
            if row:
                result.update({k: row[k] for k in result if k in row.keys()})
    return result


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_snapshot(address, token, payload, *, endpoint='/api/ingest'):
    request = Request(address + endpoint, data=json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8'), method='POST',
                      headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token})
    with build_opener(_NoRedirect).open(request, timeout=8) as response:
        content = response.read(65537)
        if len(content) > 65536:
            raise ValueError('Oversized acknowledgment')
        return json.loads(content)


def _content_hash(payload):
    selected = json.loads(json.dumps(payload))
    selected['source'].pop('revision')
    if payload['schema_version'] == '2.0':
        # A late first citation or an older event changes source-wide metadata.
        # Only the affected day should be sent again, even after a URL change.
        selected['source'].pop('recorded_since')
        selected['coverage'].pop('citations')
    return hashlib.sha256(json.dumps(selected, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def _upload_error(failure):
    if isinstance(failure, HTTPError):
        return 'USAGE_UPLOAD_HTTP_' + str(failure.code)
    if isinstance(failure, (URLError, OSError, TimeoutError)):
        return 'USAGE_UPLOAD_UNREACHABLE'
    return getattr(failure, 'code', 'USAGE_UPLOAD_FAILED')


def _upload_feedback(root, tool_root, config, owner):
    uploaded, error = 0, None
    try:
        for payload in usage_feedback.pending(root, usage.root_key(root), config):
            ack = send_snapshot(config['collector_url'], config['token'], payload, endpoint='/api/feedback')
            usage_feedback.confirm(root, config, payload, ack)
            uploaded += 1
            with _db(tool_root, write=True) as db:
                db.execute('UPDATE upload_lock SET expires=? WHERE owner=?', (time.time()+120,owner))
    except Exception as failure:
        error = _upload_error(failure)
    return uploaded, error


def _record_attempt(tool_root, key, timestamp, *, daily=False, error=None, success=False):
    with _db(tool_root, write=True) as db:
        db.execute('INSERT OR IGNORE INTO attempts(root_key) VALUES(?)', (key,))
        db.execute('UPDATE attempts SET last_attempt_at=?,last_error=? WHERE root_key=?', (timestamp.isoformat(), error, key))
        if daily:
            db.execute('UPDATE attempts SET last_daily_attempt=? WHERE root_key=?',
                       (timestamp.astimezone(usage.DAY_ZONE).date().isoformat(), key))
        if success:
            db.execute('UPDATE attempts SET last_success_at=? WHERE root_key=?', (timestamp.isoformat(), key))


def upload(root, tool_root, request=None, *, now=None, sender=None, daily=False):
    if request not in (None, {}):
        raise NodeError('INVALID_USAGE_REQUEST', 'Upload accepts no endpoint or identity overrides; configure first')
    root, timestamp = _root(root), _now(now)
    key, uploaded, skipped, error = usage.root_key(root), 0, 0, None
    from .usage_collection_protocol import snapshot_digest
    with _lease(tool_root) as owner:
        config = _profile(root, tool_root)
        if not config or not config['enabled']:
            raise NodeError('USAGE_REPORTING_NOT_CONFIGURED', 'Enable usage reporting for this execution account and knowledge root first')
        if daily:
            with _db(tool_root) as db:
                row = db.execute('SELECT last_daily_attempt FROM attempts WHERE root_key=?', (key,)).fetchone()
                if row and row[0] == timestamp.astimezone(usage.DAY_ZONE).date().isoformat():
                    return {'status': 'skipped', 'reason': 'already_attempted_today', 'uploaded_days': 0, 'skipped_days': 0}
        _record_attempt(tool_root, key, timestamp, daily=daily)
        try:
            snapshots = export_snapshots(root, tool_root, _snapshot_request(config), config=config)['snapshots']
            target = usage_settings.report_scope(config, key)
            if snapshots:
                with _db(tool_root) as db:
                    latest = db.execute('SELECT MAX(revision) FROM confirmations WHERE target=? AND store_id=?',
                                        (target, snapshots[0]['source']['store_id'])).fetchone()[0]
                if latest is not None and snapshots[0]['source']['revision'] < latest:
                    raise NodeError('USAGE_SOURCE_REVISION_ROLLED_BACK', 'Local statistics were restored to an older revision; review this source before reporting')
            for payload in snapshots:
                digest, store = _content_hash(payload), payload['source']['store_id']
                with _db(tool_root) as db:
                    confirmed = db.execute('SELECT digest,revision FROM confirmations WHERE target=? AND store_id=? AND day=?',
                                           (target, store, payload['day'])).fetchone()
                if confirmed and payload['source']['revision'] < confirmed['revision']:
                    raise NodeError('USAGE_SOURCE_REVISION_ROLLED_BACK', 'Local statistics were restored to an older revision; review this source before reporting')
                # The old digest included a root-wide flag. Upgrading alone
                # must not resend confirmed history, even to a new address.
                if confirmed and (confirmed['digest'] == digest or confirmed['digest'] == _content_hash(
                        {**payload, 'coverage': {**payload['coverage'], 'incomplete': True}})):
                    skipped += 1
                    continue
                ack = (sender or send_snapshot)(config['collector_url'], config['token'], payload)
                expected = {'status': 'ok', 'knowledge_base_id': payload['knowledge_base_id'], 'environment': payload['environment'],
                            'source': payload['source'], 'day': payload['day'], 'digest': snapshot_digest(payload)}
                # recorded_since is metadata; ACK source identity is deliberately narrow.
                expected['source'] = {k: payload['source'][k] for k in ('store_id', 'root_key', 'revision')}
                if not isinstance(ack, dict) or any(ack.get(k) != v for k, v in expected.items()) or type(ack.get('applied')) is not bool:
                    raise NodeError('USAGE_UPLOAD_ACK_INVALID', 'Receiver did not confirm this exact source/day snapshot')
                stored_revision = ack.get('stored_revision', payload['source']['revision'])
                if type(stored_revision) is not int or stored_revision < payload['source']['revision']:
                    raise NodeError('USAGE_UPLOAD_ACK_INVALID', 'Receiver returned an invalid saved revision')
                if stored_revision > payload['source']['revision']:
                    raise NodeError('USAGE_SOURCE_REVISION_ROLLED_BACK', 'Receiver has newer statistics for this source; review the restored local database')
                with _db(tool_root, write=True) as db:
                    db.execute('INSERT OR REPLACE INTO confirmations VALUES(?,?,?,?,?)',
                               (target, store, payload['day'], digest, payload['source']['revision']))
                    db.execute('UPDATE upload_lock SET expires=? WHERE owner=?', (time.time() + 120, owner))
                uploaded += 1
        except Exception as failure:
            error = _upload_error(failure)
        uploaded_feedback, feedback_error = _upload_feedback(root, tool_root, config, owner)
        error = error or feedback_error
        _record_attempt(tool_root, key, timestamp, daily=daily, error=error, success=error is None)
    return {'status': 'failed' if error else 'uploaded', 'uploaded_days': uploaded, 'skipped_days': skipped,
            'uploaded_feedback': uploaded_feedback, 'feedback_error': feedback_error,
            'error': error, 'retry': 'next_daily_run_or_manual_upload' if error else None}


def registered_root_missing(root, key):
    """An account task must never follow a removed checkout to another root."""
    try:
        return usage.root_key(Path(root)) != key
    except FileNotFoundError:
        return True


def run_due(tool_root, *, now=None, manual=False):
    timestamp = _now(now)
    with _db(tool_root) as db:
        profiles = [] if manual or db is None else list(db.execute('SELECT root_key,root,config FROM profiles ORDER BY root_key'))
        state = usage_settings.read(db)
        if usage_settings.effective(state):
            for row in db.execute('SELECT root_key,root FROM usage_sources WHERE root_key NOT IN (SELECT root_key FROM profiles)'):
                profiles.append({**dict(row), 'config': json.dumps(usage_settings.for_root(state, row['root']))})
    results = []
    for row in profiles:
        config = json.loads(row['config'])
        if not config['enabled'] or not manual and not config['schedule']:
            continue
        try:
            if registered_root_missing(row['root'], row['root_key']):
                # Report an unavailable source without losing its pending days
                # or preventing other checkouts from delivering their data.
                result = {'status': 'failed', 'error': 'USAGE_DEPLOYMENT_ROOT_UNAVAILABLE', 'uploaded_days': 0}
            else:
                result = upload(Path(row['root']), tool_root, now=timestamp, daily=not manual)
        except Exception as error:
            result = {'status': 'failed', 'uploaded_days': 0, 'error': getattr(error, 'code', 'USAGE_UPLOAD_FAILED')}
        if result.get('status') == 'failed' and 'uploaded_feedback' not in result:
            _record_attempt(tool_root, row['root_key'], timestamp, error=result['error'])
        results.append({'knowledge_base_id': config['knowledge_base_id'], **result})
    return {'status': 'failed' if any(r['status'] == 'failed' for r in results) else 'completed',
            'attempted': sum(r['status'] != 'skipped' for r in results),
            'failed': sum(r['status'] == 'failed' for r in results),
            'uploaded_feedback': sum(r.get('uploaded_feedback', 0) for r in results),
            'uploaded_days': sum(r['uploaded_days'] for r in results), 'results': results}


def dispatch(action, root, tool_root, request):
    if action == 'settings':
        return usage_settings.manage(tool_root, request, root), 'listed'
    if action == 'export':
        return export_snapshots(root, tool_root, request), 'exported'
    if action == 'configure':
        return configure(root, tool_root, request), 'configured'
    if action == 'upload':
        data = upload(root, tool_root, request)
        return data, 'failed' if data['status'] == 'failed' else 'uploaded'
    if action == 'upload-status':
        if request:
            raise NodeError('INVALID_USAGE_REQUEST', 'upload-status accepts an empty request')
        return upload_status(root, tool_root), 'listed'
    if action == 'run':
        if request:
            raise NodeError('INVALID_USAGE_REQUEST', 'run uses saved account configuration')
        data = run_due(tool_root)
        return data, 'failed' if data['failed'] else 'completed'
    if action == 'schedule':
        from . import usage_schedule
        if set(request) - {'action', 'time'}:
            raise NodeError('INVALID_USAGE_REQUEST', 'Unsupported schedule options')
        return usage_schedule.run(request.get('action', 'status'), tool_root, time=request.get('time', DEFAULT_TIME)), 'scheduled'
    if action == 'collector':
        raise NodeError('USAGE_COLLECTOR_MOVED',
                        'The receiver and dashboard are now a standalone knowledge-collector application. '
                        'Run python /path/to/knowledge-collector/collector.py --input receiver.json --json '
                        'on the receiving computer; keep its existing data_dir. The Knowledge CLI only sends usage data.')
    raise NodeError('INVALID_ACTION', 'Unknown usage reporting action')
