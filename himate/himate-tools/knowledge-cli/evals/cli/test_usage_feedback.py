"""One event per explicit user action. Real per-root SQLite with controlled ACK loss."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
import threading

import pytest

SOURCE = Path(__file__).resolve().parents[2]


@pytest.fixture
def copies(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE / 'runtime'))
    for name in ('HOME', 'USERPROFILE'):
        monkeypatch.setenv(name, str(tmp_path / 'isolated'))
    r = importlib.import_module('himate_knowledge.usage_reporting')
    schedule = importlib.import_module('himate_knowledge.usage_schedule')
    monkeypatch.setattr(schedule, 'run', lambda *a, **kw: dict(installed=True, matches_registration=True,
                        enabled=True, daily=True, matches_time=True, current_entry=True, time='08:00'))
    roots = [tmp_path / folder / name for folder, name in (('release','wifi'), ('trunk','wifi'), ('demo','蓝牙'))]
    for root in roots:
        (root / 'knowledge').mkdir(parents=True)
        (root / 'docs-raw').mkdir()
        (root / 'config.yml').write_text('workspace_id: wifi\n')
    return (r, *roots)


def command(r, action='status', **kw):
    return r.dispatch('settings', None, SOURCE, dict(action=action, **kw))[0]


def event(identity='a', **kw):
    return dict({'event_id': identity, 'type': 'feedback', 'card_id': 'mld', 'title': 'MLD',
                 'verdict': 'issue', 'reason': 'outdated', 'note': 'check clause 7',
                 'occurred_at': int(datetime.now(timezone.utc).timestamp()*1000)}, **kw)


def save(r, address='http://localhost:9999', token='private'):
    data = command(r, 'save', mode='custom', collector_url=address, token=token)
    assert token not in json.dumps(data) and data['mode'] == 'custom'


def test_shared_daily_repair_is_explicit_and_idempotent(copies, monkeypatch):
    r, root, *_ = copies
    task = {}
    calls = []
    def scheduler(action, tool_root, **kw):
        calls.append(action)
        if action == 'install':
            task.update(installed=True, matches_registration=True, enabled=True, daily=True,
                        matches_time=True, current_entry=True, time=kw['time'])
        elif action == 'remove':
            task.clear()
        return dict(task)
    monkeypatch.setattr(r.usage_settings.usage_schedule, 'run', scheduler)
    assert command(r, 'repair')['schedule_status'] == 'not_configured'
    save(r)
    assert task['time'] == '08:00'
    task.clear()
    calls.clear()
    assert command(r)['schedule']
    assert not calls
    assert command(r, check_schedule=True)['schedule_status'] == 'needs_setup'
    assert calls == ['status']
    result = command(r, 'repair')
    assert result['schedule_status'] == result['usage_reporting']['status'] == 'ready'
    assert result['schedule_error'] is None and task['time'] == '08:00'
    assert not command(r, 'repair')['usage_reporting']['changed']
    assert calls.count('install') == 1
    command(r, 'save', mode='disabled')
    assert not task
    calls.clear()
    assert command(r, 'repair')['schedule_status'] == 'disabled'
    assert calls == []
    for bad in (dict(action='repair', check_schedule=True), dict(check_schedule='false')):
        with pytest.raises(r.NodeError):
            command(r, **bad)


def test_missing_scheduler_is_repairable_but_disable_wins(copies, monkeypatch):
    r, *_ = copies
    def missing(*a, **kw):
        raise r.NodeError('USAGE_SCHEDULE_UNAVAILABLE', 'crontab')
    monkeypatch.setattr(r.usage_settings.usage_schedule, 'run', missing)
    save(r)
    assert command(r, check_schedule=True)['schedule_status'] == 'needs_setup'
    result = command(r, 'repair')
    assert result['schedule_status'] == 'blocked'
    assert result['schedule_error'] == 'USAGE_SCHEDULE_UNAVAILABLE'
    assert result['enabled']
    assert command(r, 'save', mode='disabled')['schedule_status'] == 'disabled'
    assert command(r, 'repair')['schedule_status'] == 'disabled'


def test_at_eight_only_changed_dates_and_unconfirmed_days_are_uploaded(copies, monkeypatch):
    r, root, *_ = copies
    save(r)
    protocol = importlib.import_module('himate_knowledge.usage_collection_protocol')
    def at(day, hour):
        return datetime(2026, 12, day, hour, tzinfo=r.usage.DAY_ZONE)
    def read(day, hour):
        r.usage.record(root, SOURCE, 'read', {'card_id': 'mld'}, now=at(day, hour))
    sent = []
    offline = False
    def sender(url, token, payload):
        if offline:
            raise OSError('offline')
        sent.append((payload['day'], payload['totals']['reads']))
        return dict(status='ok', applied=True, digest=protocol.snapshot_digest(payload),
                    source={k:payload['source'][k] for k in ('store_id','root_key','revision')},
                    **{k:payload[k] for k in ('knowledge_base_id','environment','day')})
    monkeypatch.setattr(r, 'send_snapshot', sender)
    read(19, 23)
    read(20, 7)
    assert r.run_due(SOURCE, now=at(20, 8))['uploaded_days'] == 2
    assert sorted(sent) == [('2026-12-19', 1), ('2026-12-20', 1)]
    sent.clear()
    read(20, 9)
    assert r.run_due(SOURCE, now=at(20, 10))['attempted'] == 0
    offline = True
    assert r.run_due(SOURCE, now=at(21, 8))['uploaded_days'] == 0
    read(21, 10)
    offline = False
    assert r.run_due(SOURCE, now=at(22, 8))['uploaded_days'] == 2
    assert sorted(sent) == [('2026-12-20', 2), ('2026-12-21', 1)]
    assert r.run_due(SOURCE, now=at(23, 8))['uploaded_days'] == 0
    assert len(sent) == 2


def test_event_counts_and_replay(copies):
    r, a, b, _ = copies
    save(r)
    first = event()
    second = dict(first, event_id='b')
    payload = {'events': [first, first, second]}
    for root in (a, a, b):
        result = r.usage.sync(root, SOURCE, payload)
        assert result['acknowledged_event_ids'] == ['a','b']
        assert not any(result['totals'].values())
        assert first['note'] not in json.dumps(result)
        assert r.upload_status(root,SOURCE)['pending_feedback'] == 2
    assert command(r)['registered'] == 2
    with pytest.raises(r.NodeError, match='different|another payload'):
        r.usage.sync(a, SOURCE, {'events':[dict(first,note='other')]})
    with r._db(SOURCE) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'feedback%'").fetchone()


@pytest.mark.parametrize('bad', [dict(reason=''), dict(note='x'*121), dict(verdict='withdrawn'),
                                 dict(note='\x00'), dict(body='secret'), dict(report_scope='bad'), dict(report_scope=1), dict(reason=[]), dict(title='')])
def test_reject_malformed(copies,bad):
    r,a,*_ = copies
    save(r)
    with pytest.raises(r.NodeError):
        r.usage.sync(a,SOURCE,{'events':[event(**bad)]})
    assert command(r)['registered'] == 0


def test_address_change_keeps_pending_days_and_excludes_local_only_reads(copies, monkeypatch):
    r, a, *_ = copies
    save(r)
    def read(n):
        for _ in range(n):
            r.usage.record(a, SOURCE, 'read', {'card_id':'mld'})
    read(2)
    r.usage.sync(a, SOURCE, {'events':[event()]})
    command(r, 'save', mode='disabled')
    read(4)
    assert not command(r)['enabled']
    save(r, 'http://other:4321', 'second')
    read(1)
    sent = []
    def sender(url, token, payload, **kwargs):
        sent.append((url, token, payload))
        raise OSError('offline')
    monkeypatch.setattr(r, 'send_snapshot', sender)
    assert r.run_due(SOURCE)['failed'] == 1
    assert len(sent) == 2
    assert all((url, token) == ('http://other:4321', 'second') for url, token, _ in sent)
    assert sent[0][2]['totals']['reads'] == 3
    assert sent[1][2]['feedback']['event_id'] == 'a'
    assert r.upload_status(a, SOURCE)['pending_feedback'] == 1
    assert r.usage.summary(a, SOURCE, {})['totals']['reads'] == 7
    save(r)
    r.upload(a, SOURCE)
    assert sent[2][2] == sent[0][2] and sent[3][2] == sent[1][2]


def test_confirmations_survive_address_changes_and_delayed_citations(copies, monkeypatch):
    r, a, *_ = copies
    save(r)
    protocol = importlib.import_module('himate_knowledge.usage_collection_protocol')
    requests = []
    def sender(url, token, payload, *, endpoint=None):
        requests.append((url, payload))
        ack = dict(status='ok', digest=protocol.snapshot_digest(payload))
        if endpoint == '/api/feedback':
            return dict(ack, event_id=payload['feedback']['event_id'])
        return dict(ack, applied=True,
                    source={k:payload['source'][k] for k in ('store_id','root_key','revision')},
                    **{k:payload[k] for k in ('knowledge_base_id','environment','day')})
    monkeypatch.setattr(r, 'send_snapshot', sender)
    first = datetime(2026, 12, 21, 10, tzinfo=r.usage.DAY_ZONE)
    later = first.replace(day=22)
    r.usage.record(a, SOURCE, 'search', {'matches':[]}, now=first)
    r.usage.sync(a, SOURCE, {'events':[event('first')]})
    command(r, 'upload')
    assert len(requests) == 2
    r.usage.record(a, SOURCE, 'read', {'card_id':'mld'}, now=later)
    save(r, 'http://other:4321', 'new-secret')
    def cached(identity, kind):
        return dict(event_id=identity, type=kind, card_id='mld', occurred_at=int(later.timestamp()*1000))
    r.usage.sync(a, SOURCE, {'events':[cached('c','citation'), cached('r','cache_read')]})
    command(r, 'upload')
    assert len(requests) == 3
    url, new = requests[-1]
    assert url == 'http://other:4321' and new['day'] == '2026-12-22'
    assert new['totals']['reads'] == 2 and new['totals']['citations'] == 1
    assert new['source']['store_id'] == requests[0][1]['source']['store_id']
    save(r)
    command(r, 'upload')
    assert len(requests) == 3
    r.usage.record(a, SOURCE, 'read', {'card_id':'mld'}, now=later)
    command(r, 'upload')
    assert len(requests) == 4 and requests[-1][1]['totals']['reads'] == 3


def test_multi_source_durable_acks_and_concurrent_updates(copies,monkeypatch):
    r,a,b,c=copies
    save(r)
    for root,count in [(a,10),(b,6),(c,3)]:
        for _ in range(count):
            r.usage.record(root,SOURCE,'read',{'card_id':'mld','title':root.parent.name})
        assert r.usage.summary(root,SOURCE,{})['totals']['reads']==count
    with ThreadPoolExecutor(5) as pool:
        payload = {'events':[event()]}
        list(pool.map(lambda _: r.usage.sync(a,SOURCE,payload),range(8)))
    rows={}
    feedback={}
    protocol=importlib.import_module('himate_knowledge.usage_collection_protocol')
    def sender(url, token, payload, *, endpoint=None):
        digest=protocol.snapshot_digest(payload)
        source=payload['source']
        if endpoint=='/api/feedback':
            identity=payload['feedback']['event_id']
            if identity not in feedback:
                feedback[identity]=payload
                raise OSError('lost ACK')
            return dict(status='ok',event_id=identity,digest=digest)
        rows[(payload['knowledge_base_id'],source['root_key'])]=payload['totals']['reads']
        return dict(status='ok',applied=True,digest=digest,source={k:source[k] for k in ('store_id','root_key','revision')},
                    **{k:payload[k] for k in ('knowledge_base_id','environment','day')})
    monkeypatch.setattr(r,'send_snapshot',sender)
    assert command(r,'upload')['failed']==1
    assert command(r,'upload')['failed']==0
    assert len(feedback)==1
    assert sum(v for (name,_),v in rows.items() if name=='wifi')==16
    assert sum(rows.values())==19
    for _ in range(2):
        r.usage.record(a,SOURCE,'read',{'card_id':'mld'})
    assert r.run_due(SOURCE)['uploaded_days']==1
    assert r.run_due(SOURCE)['attempted']==0
    assert sum(rows.values())==21
    b.rename(b.parent/'gone')
    assert command(r,'upload')['failed']==1


def test_delayed_feedback_uses_current_address_with_stable_scope(copies):
    r, a, *_ = copies
    save(r)
    status = r.dispatch('settings', a, SOURCE, {'action':'status'})[0]
    delayed = event(report_scope=status['report_scope'])
    r.usage.record(a, SOURCE, 'read', {'card_id':'mld'})
    assert r.export_snapshots(a, SOURCE, {'knowledge_base_id':'wifi'})['snapshots'][0]['totals']['reads'] == 1
    save(r, 'http://other:4321')
    r.usage.sync(a, SOURCE, {'events':[delayed]})
    assert r.dispatch('settings', a, SOURCE, {'action':'status'})[0]['report_scope'] == status['report_scope']
    assert r.upload_status(a, SOURCE)['pending_feedback'] == 1
    save(r)
    r.usage.sync(a, SOURCE, {'events':[delayed]})
    pending = r.usage_feedback.pending(a, r.usage.root_key(a), r._profile(a, SOURCE))
    assert len(pending) == 1 and 'report_scope' not in pending[0]['feedback']


def test_legacy_profile_cannot_interrupt_other_checkouts_or_copy_token(copies):
    r, a, b, _ = copies
    save(r)
    def unexpected(*args, **kwargs):
        pytest.fail('legacy operation must not replace or remove the shared task')
    with pytest.raises(r.NodeError, match='explicit token'):
        r.configure(a, SOURCE, {'collector_url':'http://other:4321'}, scheduler=unexpected)
    r.configure(a, SOURCE, {'schedule':False}, scheduler=unexpected)
    for root in (a, b):
        r.usage.record(root, SOURCE, 'read', {'card_id':'mld'})
        r.usage.sync(root, SOURCE, {'events':[event()]})
        assert r.upload_status(root, SOURCE)['pending_feedback'] == 1
        assert r.export_snapshots(root, SOURCE, {'knowledge_base_id':'wifi'})['snapshots'][0]['totals']['reads'] == 1
    assert command(r)['registered'] == 1
    assert 'report_scope' not in r.dispatch('settings', a, SOURCE, {'action':'status'})[0]
    r.configure(a, SOURCE, {'enabled':False}, scheduler=unexpected)
    assert r._profile(b, SOURCE)['enabled']


def test_concurrent_cold_registration_is_lossless(copies):
    r, a, *_ = copies
    start = threading.Barrier(8)
    def write(i):
        start.wait(timeout=10)
        r.usage.sync(a, SOURCE, {'events':[event(identity=str(i), verdict='accurate', note='', reason='')]})
    with ThreadPoolExecutor(8) as workers:
        list(workers.map(write, range(8)))
    assert command(r)['registered'] == 1
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(r.usage._store_path(a))) as db:
        assert db.execute('SELECT count(*) FROM usage_feedback').fetchone()[0] == 8


def test_same_day_write_during_send_is_not_acked_early(copies):
    r, a, *_ = copies
    save(r)
    reads = []
    def increment():
        r.usage.record(a, SOURCE, 'read', {'card_id':'mld'})
    def send(url, token, payload):
        protocol = importlib.import_module('himate_knowledge.usage_collection_protocol')
        reads.append(payload['totals']['reads'])
        if len(reads) == 1:
            increment()
        return dict(status='ok', applied=True, digest=protocol.snapshot_digest(payload),
                    source={k:payload['source'][k] for k in ('store_id','root_key','revision')},
                    **{k:payload[k] for k in ('knowledge_base_id','environment','day')})
    increment()
    for _ in range(3):
        assert r.upload(a, SOURCE, sender=send)['status'] == 'uploaded'
    assert reads == [1, 2]
