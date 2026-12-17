"""Explicit daily reporting of account-local cumulative usage; never on query paths."""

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

from . import usage, usage_feedback
from .protocol import NodeError


def _now(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def _database(tool_root):
    path = usage._path(tool_root).with_name('usage-reporting.sqlite')
    if path.is_symlink() or (path.exists() and getattr(path.lstat(), 'st_file_attributes', 0) & 0x400):
        raise NodeError('USAGE_REPORTING_UNAVAILABLE', 'Reporting state must use an ordinary local file')
    return path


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
                usage_feedback.initialize(db)
                db.execute('''CREATE TABLE IF NOT EXISTS deployment_profiles(root_key TEXT PRIMARY KEY,
                    policy_id TEXT NOT NULL,revision INTEGER NOT NULL,digest TEXT NOT NULL,workspace_id TEXT NOT NULL)''')
                db.execute('''CREATE TABLE IF NOT EXISTS deployment_policies(policy_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,digest TEXT NOT NULL)''')
                yield db
                db.execute('COMMIT')
            except Exception:
                db.execute('ROLLBACK')
                raise
        else:
            yield db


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
        return json.loads(row['config']) if row else None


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
    if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', identity):
        raise NodeError('INVALID_USAGE_REQUEST', 'knowledge_base_id must be a stable identifier')
    if not isinstance(name, str) or not name.strip() or len(name) > 256 or any(ord(c) < 32 for c in name):
        raise NodeError('INVALID_USAGE_REQUEST', 'knowledge_base_name must be a nonempty label')
    if environment not in {'production', 'test', 'development'}:
        raise NodeError('INVALID_USAGE_REQUEST', 'environment must be production, test or development')
    return {'knowledge_base_id': identity, 'knowledge_base_name': name, 'environment': environment}


def export_snapshots(root, tool_root, request):
    """Read every recorded day and its complete card list in one SQLite snapshot."""
    if not isinstance(request, dict) or set(request) - {'knowledge_base_id', 'knowledge_base_name', 'environment'}:
        raise NodeError('INVALID_USAGE_REQUEST', 'Unsupported export options')
    root = _root(root)
    identity = _identity(request)
    path, key = usage._path(tool_root), usage.root_key(root)
    if not path.exists():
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
            # through slow exports would block the existing 50 ms writers.
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0.05)) as live:
                live.backup(db, pages=64, progress=progress, sleep=0.005)
            db.execute('BEGIN')
            usage._read_version(db)
            source = db.execute('SELECT revision,recorded_since FROM usage_roots WHERE root_key=?', (key,)).fetchone()
            if not source:
                return {'snapshots': [], 'state': 'not_recorded'}
            store = db.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()[0]
            observed = bool(db.execute("SELECT 1 FROM usage_receipts WHERE root_key=? AND type='citation' LIMIT 1", (key,)).fetchone())
            rows = db.execute('SELECT day,searches,empty_searches,reads,citations FROM usage_days WHERE root_key=? ORDER BY day', (key,)).fetchall()
            for day, searches, empty, reads, citations in rows:
                cards = [dict(zip(('card_id', 'title', 'reads', 'citations'), row)) for row in db.execute(
                    'SELECT card_id,title,reads,citations FROM usage_cards WHERE root_key=? AND day=? ORDER BY card_id', (key, day))]
                payload = {'schema_version': '1.0', **identity,
                           'source': {'store_id': store, 'root_key': key, 'revision': source[0], 'recorded_since': source[1]},
                           'coverage': {'citations': 'observed' if observed else 'unobserved',
                                        'incomplete': path.with_name('usage-gap-' + key).exists()},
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
    clock = config.get('time', '16:00')
    if not isinstance(clock, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', clock):
        raise NodeError('INVALID_USAGE_REQUEST', 'time must be HH:MM')
    return {**identity, 'collector_url': address.removesuffix('/api/ingest').rstrip('/'), 'token': token,
            'enabled': config.get('enabled', True), 'schedule': config.get('schedule', True), 'time': clock}


def configure(root, tool_root, request, *, scheduler=None):
    root = _root(root)
    config = _configuration(request, _profile(root, tool_root))
    key = usage.root_key(root)
    with _lease(tool_root):
        from . import usage_schedule
        schedule = scheduler or usage_schedule.run
        if config['schedule'] and config['enabled']:
            schedule('install', tool_root, time=config['time'])
        else:
            with _db(tool_root) as db:
                other = [json.loads(row[0]) for row in db.execute('SELECT config FROM profiles WHERE root_key<>?', (key,))]
            if not any(item['enabled'] and item['schedule'] for item in other):
                schedule('remove', tool_root)
        with _db(tool_root, write=True) as db:
            db.execute('INSERT OR REPLACE INTO profiles VALUES(?,?,?)', (key, str(root), json.dumps(config, ensure_ascii=False)))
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
        result['configuration'] = {k: v for k, v in config.items() if k != 'token'}
        result['token_configured'] = bool(config['token'])
        owned = _deployment_state(tool_root)[0].get(usage.root_key(root))
        if owned:
            result['deployment'] = {key: owned[key] for key in ('policy_id', 'revision', 'workspace_id')}
        with _db(tool_root) as db:
            key = usage.root_key(root)
            result.update(usage_feedback.status(db, key, _target(config, key)))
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
    return hashlib.sha256(json.dumps(selected, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def _target(config, key):
    return hashlib.sha256(json.dumps([config['collector_url'], config['knowledge_base_id'],
                                    config['environment'], key]).encode('utf-8')).hexdigest()


def sync_feedback(root, tool_root, request):
    key = usage.root_key(_root(root))
    if not request.get('events'):
        config = _profile(root, tool_root)
        return usage_feedback.record(None, tool_root, key, config, _target(config, key) if config else None, request)
    # Check the destination in the same transaction as the enqueue.
    with _db(tool_root, write=True) as db:
        row = db.execute('SELECT config FROM profiles WHERE root_key=?', (key,)).fetchone()
        config = json.loads(row['config']) if row else None
        return usage_feedback.record(db, tool_root, key, config, _target(config, key) if config else None, request)


def _upload_error(failure):
    if isinstance(failure, HTTPError):
        return 'USAGE_UPLOAD_HTTP_' + str(failure.code)
    if isinstance(failure, (URLError, OSError, TimeoutError)):
        return 'USAGE_UPLOAD_UNREACHABLE'
    return getattr(failure, 'code', 'USAGE_UPLOAD_FAILED')


def _upload_feedback(tool_root, config, key, owner):
    target = _target(config, key)
    with _db(tool_root) as db:
        rows = db.execute('''SELECT feedback_id,revision,payload FROM feedback_outbox
            WHERE root_key=? AND target=? AND payload IS NOT NULL ORDER BY rowid''', (key, target)).fetchall()
    uploaded, error = 0, None
    for row in rows:
        issue = None
        try:
            payload = json.loads(row['payload'])
            ack = send_snapshot(config['collector_url'], config['token'], payload, endpoint='/api/feedback')
            usage_feedback.verify_ack(ack, payload)
            uploaded += 1
        except Exception as failure:
            issue = error = _upload_error(failure)
        # The user may have edited or withdrawn the vote during the POST.
        # Retain the revision fence after success, but discard the free text.
        with _db(tool_root, write=True) as db:
            db.execute('''UPDATE feedback_outbox SET error=?,payload=?
                WHERE root_key=? AND target=? AND feedback_id=? AND revision=?''',
                       (issue, row['payload'] if issue else None, key, target, row['feedback_id'], row['revision']))
            db.execute('UPDATE upload_lock SET expires=? WHERE owner=?', (time.time() + 120, owner))
        if issue and issue not in ('USAGE_UPLOAD_HTTP_400', 'USAGE_UPLOAD_HTTP_409'):
            break  # Offline, unsupported or unauthenticated receivers affect all votes.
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
            snapshots = export_snapshots(root, tool_root, {k: config[k] for k in ('knowledge_base_id', 'knowledge_base_name', 'environment')})['snapshots']
            target = _target(config, key)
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
                if confirmed and confirmed['digest'] == digest:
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
        uploaded_feedback, feedback_error = _upload_feedback(tool_root, config, key, owner)
        error = error or feedback_error
        _record_attempt(tool_root, key, timestamp, daily=daily, error=error, success=error is None)
    return {'status': 'failed' if error else 'uploaded', 'uploaded_days': uploaded, 'skipped_days': skipped,
            'uploaded_feedback': uploaded_feedback, 'feedback_error': feedback_error,
            'error': error, 'retry': 'next_daily_run_or_manual_upload' if error else None}


def run_due(tool_root, *, now=None):
    timestamp = _now(now)
    with _db(tool_root) as db:
        profiles = list(db.execute('SELECT root,config FROM profiles ORDER BY root_key')) if db is not None else []
    results = []
    for row in profiles:
        config = json.loads(row['config'])
        if not config['enabled'] or not config['schedule']:
            continue
        try:
            result = upload(Path(row['root']), tool_root, now=timestamp, daily=True)
        except Exception as error:
            result = {'status': 'failed', 'uploaded_days': 0, 'error': getattr(error, 'code', 'USAGE_UPLOAD_FAILED')}
        results.append({'knowledge_base_id': config['knowledge_base_id'], **result})
    return {'status': 'failed' if any(r['status'] == 'failed' for r in results) else 'completed',
            'attempted': sum(r['status'] != 'skipped' for r in results),
            'failed': sum(r['status'] == 'failed' for r in results),
            'uploaded_feedback': sum(r.get('uploaded_feedback', 0) for r in results),
            'uploaded_days': sum(r['uploaded_days'] for r in results), 'results': results}


def dispatch(action, root, tool_root, request):
    if action == 'feedback-sync':
        return sync_feedback(root, tool_root, request), 'synced'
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
        return usage_schedule.run(request.get('action', 'status'), tool_root, time=request.get('time', '16:00')), 'scheduled'
    if action == 'collector':
        raise NodeError('USAGE_COLLECTOR_MOVED',
                        'The receiver and dashboard are now a standalone knowledge-collector application. '
                        'Run python /path/to/knowledge-collector/collector.py --input receiver.json --json '
                        'on the receiving computer; keep its existing data_dir. The Knowledge CLI only sends usage data.')
    raise NodeError('INVALID_ACTION', 'Unknown usage reporting action')
