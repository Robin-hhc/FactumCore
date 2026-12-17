"""Daily reporting through actual local HTTP, isolated account and cumulative counts."""

from datetime import datetime, timedelta, timezone
import importlib
import json
from pathlib import Path
import threading
import os
import subprocess
import sys

import pytest

SOURCE = Path(__file__).resolve().parents[2]
COLLECTOR = SOURCE.parent / 'knowledge-collector'


@pytest.fixture
def modules(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SOURCE / 'runtime'))
    home = tmp_path / 'account'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    root = tmp_path / 'knowledge'
    root.mkdir()
    (root / 'config.yml').write_text('knowledge: test\n', encoding='utf-8')
    (root / 'docs-raw').mkdir()
    (root / 'knowledge').mkdir()
    return (importlib.import_module('himate_knowledge.usage'),
            importlib.import_module('himate_knowledge.usage_reporting'), root)


def test_export_all_history_and_late_citation_without_exposing_paths(modules):
    usage, reporting, root = modules
    old = datetime(2026, 9, 1, 1, tzinfo=timezone.utc)
    usage.record(root, SOURCE, 'search', {'matches': []}, now=old)
    usage.record(root, SOURCE, 'read', {'card_id': 'a', 'title': 'Alpha'}, now=old)
    request = {'knowledge_base_id': 'wifi', 'knowledge_base_name': 'WiFi'}
    snapshots = reporting.export_snapshots(root, SOURCE, request)['snapshots']
    assert [s['day'] for s in snapshots] == ['2026-09-01']
    assert snapshots[0]['totals'] == {'searches': 1, 'empty_searches': 1, 'reads': 1, 'citations': 0}
    assert snapshots[0]['cards'] == [{'card_id': 'a', 'title': 'Alpha', 'reads': 1, 'citations': 0}]
    assert str(root) not in json.dumps(snapshots)
    usage.sync(root, SOURCE, {'events': [{'event_id': 'late', 'type': 'citation', 'card_id': 'a',
                                         'occurred_at': int(old.timestamp() * 1000)}]})
    after = reporting.export_snapshots(root, SOURCE, request)['snapshots']
    assert after[0]['totals']['citations'] == 1
    assert after[0]['source']['revision'] > snapshots[0]['source']['revision']


@pytest.fixture
def receiver(tmp_path, monkeypatch):
    # This is a test peer, not a runtime dependency of the CLI reporter.
    monkeypatch.syspath_prepend(str(COLLECTOR))
    collector = importlib.import_module('himate_knowledge_collector.server')
    directory = tmp_path / 'receiver'
    credentials = collector.initialize(directory)
    server = collector.create_server(directory, host='127.0.0.1', port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, 'http://127.0.0.1:' + str(server.server_address[1]), credentials['token']
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def configure(reporting, root, receiver, **extra):
    _, url, token = receiver
    return reporting.configure(root, SOURCE, {'collector_url': url, 'token': token,
                                             'knowledge_base_id': 'wifi', 'schedule': False, **extra})


def configure_daily(reporting, root, address, token):
    return reporting.configure(root, SOURCE, {'collector_url': address, 'token': token,
                                             'knowledge_base_id': 'wifi', 'schedule': True},
                               scheduler=lambda *args, **kwargs: {'installed': args[0] == 'install'})


def test_http_upload_duplicate_and_cumulative_replacement(modules, receiver):
    usage, reporting, root = modules
    result = configure(reporting, root, receiver)
    assert receiver[2] not in json.dumps(result)
    usage.record(root, SOURCE, 'search', {'matches': []})
    first = reporting.upload(root, SOURCE)
    assert first['uploaded_days'] == 1
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 0
    usage.record(root, SOURCE, 'search', {'matches': []})
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    from urllib.request import urlopen
    with urlopen(receiver[1] + '/api/summary?days=7') as response:
        summary = json.load(response)
    assert summary['totals']['searches'] == 2
    status = reporting.upload_status(root, SOURCE)
    assert status['last_success_at'] and receiver[2] not in json.dumps(status)


def test_daily_fence_and_offline_backlog_next_day(modules, receiver):
    usage, reporting, root = modules
    _, url, token = receiver
    configure(reporting, root, receiver)
    start = datetime(2026, 12, 6, 1, tzinfo=timezone.utc)
    usage.record(root, SOURCE, 'search', {'matches': []}, now=start)
    configure_daily(reporting, root, 'http://127.0.0.1:1', token)
    failed = reporting.run_due(SOURCE, now=start)
    assert failed['failed'] == 1
    assert reporting.run_due(SOURCE, now=start)['attempted'] == 0
    configure_daily(reporting, root, url, token)
    usage.record(root, SOURCE, 'read', {'card_id': 'b', 'title': 'Beta'}, now=start + timedelta(days=1))
    recovered = reporting.run_due(SOURCE, now=start + timedelta(days=1))
    assert recovered['failed'] == 0 and recovered['uploaded_days'] == 2
    assert reporting.run_due(SOURCE, now=start + timedelta(days=1))['attempted'] == 0


def test_ack_loss_replays_without_double_count(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    usage.record(root, SOURCE, 'read', {'card_id': 'b', 'title': 'Beta'})
    def lose_ack(*args, **kwargs):
        reporting.send_snapshot(*args, **kwargs)
        raise OSError('reply lost')
    assert reporting.upload(root, SOURCE, sender=lose_ack)['status'] == 'failed'
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    from urllib.request import urlopen
    with urlopen(receiver[1] + '/api/summary?days=7') as response:
        summary = json.load(response)
    assert summary['totals']['reads'] == 1


def test_receiver_power_off_then_same_endpoint_returns_next_day(modules, tmp_path, monkeypatch):
    usage, reporting, root = modules
    import socket
    monkeypatch.syspath_prepend(str(COLLECTOR))
    usage_collector = importlib.import_module('himate_knowledge_collector.server')
    with socket.socket() as reserve:
        reserve.bind(('127.0.0.1', 0))
        port = reserve.getsockname()[1]
    directory = tmp_path / 'offline-receiver'
    token = usage_collector.initialize(directory)['token']
    configure_daily(reporting, root, f'http://127.0.0.1:{port}', token)
    today = datetime(2026, 12, 6, 1, tzinfo=timezone.utc)
    usage.record(root, SOURCE, 'search', {'matches': []}, now=today - timedelta(days=60))
    assert reporting.run_due(SOURCE, now=today)['failed'] == 1
    assert reporting.run_due(SOURCE, now=today)['attempted'] == 0
    server = usage_collector.create_server(directory, port=port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        usage.record(root, SOURCE, 'search', {'matches': []}, now=today)
        restored = reporting.run_due(SOURCE, now=today + timedelta(days=1))
        assert restored['uploaded_days'] == 2 and restored['failed'] == 0
        assert reporting.upload(root, SOURCE)['uploaded_days'] == 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_bad_ack_cannot_advance_confirmed_hash(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    usage.record(root, SOURCE, 'search', {'matches': []})
    def wrong_source(*args):
        receipt = reporting.send_snapshot(*args)
        receipt['day'] = '2000-01-01'
        return receipt
    assert reporting.upload(root, SOURCE, sender=wrong_source)['error'] == 'USAGE_UPLOAD_ACK_INVALID'
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1


def test_failed_upload_survives_new_module_process_state(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    usage.record(root, SOURCE, 'search', {'matches': []})
    def offline(*args):
        raise OSError('offline')
    assert reporting.upload(root, SOURCE, sender=offline)['status'] == 'failed'
    reloaded = importlib.reload(reporting)
    assert reloaded.upload_status(root, SOURCE)['last_error'] == 'USAGE_UPLOAD_UNREACHABLE'
    assert reloaded.upload(root, SOURCE)['uploaded_days'] == 1


@pytest.mark.parametrize('change', [
    {'collector_url': 'file:///etc/passwd'}, {'collector_url': 'http://user:secret@localhost/'},
    {'collector_url': 'http://localhost/?token=secret'}, {'knowledge_base_id': ''},
    {'token': ''}, {'enabled': 'yes'}, {'time': '25:00'},
])
def test_invalid_configuration_does_not_create_state(modules, receiver, change):
    _, reporting, root = modules
    _, url, token = receiver
    with pytest.raises(Exception):
        reporting.configure(root, SOURCE, {'collector_url': url, 'token': token, 'knowledge_base_id': 'wifi',
                                           'schedule': False, **change})
    assert reporting.upload_status(root, SOURCE)['configured'] is False


def test_schedule_failure_does_not_enable_reporting(modules, receiver, monkeypatch):
    _, reporting, root = modules
    scheduler = importlib.import_module('himate_knowledge.usage_schedule')
    def unavailable(*args, **kwargs):
        raise OSError('scheduler unavailable')
    monkeypatch.setattr(scheduler, 'run', unavailable)
    _, url, token = receiver
    with pytest.raises(Exception):
        reporting.configure(root, SOURCE, {'collector_url': url, 'token': token, 'knowledge_base_id': 'wifi'})
    assert reporting.upload_status(root, SOURCE)['configured'] is False


def cli(action, request=None, *, root=None):
    arguments = [sys.executable, '-B', str(SOURCE / 'knowledge.py'), 'usage', action, '--json']
    if root is not None:
        arguments += ['--knowledge-root', str(root)]
    if request is not None:
        arguments += ['--input', '-']
    process = subprocess.run(arguments, input=None if request is None else json.dumps(request),
                             capture_output=True, text=True, encoding='utf-8', timeout=30,
                             env={**os.environ, 'PYTHONUTF8': '1', 'PYTHONDONTWRITEBYTECODE': '1'})
    assert 'Traceback' not in process.stderr
    return process.returncode, json.loads(process.stdout)


def test_public_cli_configure_export_upload_status_and_rootless_run(modules, receiver):
    usage, _, root = modules
    _, address, token = receiver
    code, response = cli('configure', {'collector_url': address, 'token': token,
                                     'knowledge_base_id': 'wifi', 'schedule': False}, root=root)
    assert code == 0 and response['phase'] == 'configured'
    assert token not in json.dumps(response)
    usage.record(root, SOURCE, 'search', {'matches': []})
    code, exported = cli('export', {'knowledge_base_id': 'wifi'}, root=root)
    assert code == 0 and exported['data']['snapshots'][0]['totals']['searches'] == 1
    code, uploaded = cli('upload', root=root)
    assert code == 0 and uploaded['data']['uploaded_days'] == 1
    code, status = cli('upload-status', root=root)
    assert code == 0 and status['data']['last_success_at']
    assert token not in json.dumps(status)
    code, daily = cli('run')
    assert code == 0 and daily['data']['attempted'] == 0
    configure_daily(__import__('himate_knowledge.usage_reporting', fromlist=['configure']), root, address, token)
    assert cli('run')[1]['data']['attempted'] == 1
    assert cli('run')[1]['data']['attempted'] == 0
    assert cli('run', root=root)[0] == 2


def test_legacy_collector_entry_guides_to_independent_program_without_side_effects(modules, tmp_path):
    directory = tmp_path / 'collector-cli'
    for action in ('init', 'status', 'serve'):
        code, response = cli('collector', {'action': action, 'data_dir': str(directory)})
        assert code != 0
        diagnostic = response['diagnostics'][0]
        assert diagnostic['code'] == 'USAGE_COLLECTOR_MOVED'
        assert 'collector.py' in diagnostic['message']
        assert not directory.exists()


def test_switch_to_manual_removes_last_task_and_skips_daily(modules, receiver):
    usage, reporting, root = modules
    _, address, token = receiver
    actions = []
    def scheduler(action, *args, **kwargs):
        actions.append(action)
        return {'installed': action == 'install'}
    reporting.configure(root, SOURCE, {'collector_url': address, 'token': token, 'knowledge_base_id': 'wifi'}, scheduler=scheduler)
    usage.record(root, SOURCE, 'search', {'matches': []})
    reporting.configure(root, SOURCE, {'schedule': False}, scheduler=scheduler)
    assert actions == ['install', 'remove']
    assert reporting.run_due(SOURCE)['attempted'] == 0
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1


def test_export_processing_does_not_lock_live_accounting(modules, monkeypatch):
    usage, reporting, root = modules
    from himate_knowledge import usage_collection_protocol
    usage.record(root, SOURCE, 'search', {'matches': []})
    entered, release = threading.Event(), threading.Event()
    actual = usage_collection_protocol.validate_snapshot
    def delayed_validation(payload):
        entered.set()
        assert release.wait(timeout=5)
        return actual(payload)
    monkeypatch.setattr(usage_collection_protocol, 'validate_snapshot', delayed_validation)
    failures = []
    def exporting():
        try:
            reporting.export_snapshots(root, SOURCE, {'knowledge_base_id': 'wifi'})
        except Exception as error:
            failures.append(error)
    thread = threading.Thread(target=exporting)
    thread.start()
    assert entered.wait(timeout=5)
    try:
        # The exporter may process a large historical day, while new queries
        # must still commit under the existing 50 ms accounting budget.
        usage.record(root, SOURCE, 'search', {'matches': []})
    finally:
        release.set()
        thread.join(timeout=5)
    assert failures == []
    assert usage.summary(root, SOURCE, {})['totals']['searches'] == 2


def test_host_gap_only_sync_reaches_export_and_receiver(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    usage.record(root, SOURCE, 'search', {'matches': []})
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    before = usage.summary(root, SOURCE, {})
    acknowledgment = usage.sync(root, SOURCE, {'events': [], 'incomplete': True})
    assert acknowledgment['acknowledged_incomplete'] is True
    assert acknowledgment['totals'] == before['totals']
    assert acknowledgment['sources'] == before['sources']
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 0
    from urllib.request import urlopen
    with urlopen(receiver[1] + '/api/summary?days=7') as response:
        summary = json.load(response)
    assert summary['state'] == 'partial' and summary['coverage']['incomplete'] is True
    # false never erases known lost accounting, and old callers keep their
    # original response shape without an unsolicited ACK field.
    second = usage.sync(root, SOURCE, {'events': [], 'incomplete': False})
    assert second['coverage']['incomplete'] is True
    assert 'acknowledged_incomplete' not in second


def test_gap_is_not_acknowledged_when_marker_cannot_persist(modules, monkeypatch):
    usage, _, root = modules
    usage.record(root, SOURCE, 'search', {'matches': []})
    def cannot_save(*args):
        raise OSError('controlled disk failure')
    monkeypatch.setattr(usage, 'mark_incomplete', cannot_save)
    with pytest.raises(Exception) as error:
        usage.sync(root, SOURCE, {'events': [], 'incomplete': True})
    assert error.value.code == 'USAGE_UNAVAILABLE'


@pytest.mark.parametrize('flag', [1, None, 'true'])
def test_gap_flag_requires_explicit_boolean(modules, flag):
    usage, _, root = modules
    with pytest.raises(Exception) as error:
        usage.sync(root, SOURCE, {'events': [], 'incomplete': flag})
    assert error.value.code == 'INVALID_USAGE_REQUEST'
    assert usage.summary(root, SOURCE, {})['coverage']['incomplete'] is False


def test_first_gap_without_surviving_events_is_reported_as_incomplete(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    receipt = usage.sync(root, SOURCE, {'events': [], 'incomplete': True})
    assert receipt['acknowledged_incomplete'] is True
    assert receipt['sources'][0]['revision'] == 0
    assert receipt['totals'] == dict.fromkeys(('searches', 'empty_searches', 'reads', 'citations'), 0)
    snapshot = reporting.export_snapshots(root, SOURCE, {'knowledge_base_id': 'wifi'})['snapshots']
    assert len(snapshot) == 1 and snapshot[0]['coverage']['incomplete'] is True
    assert snapshot[0]['cards'] == []
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    from urllib.request import urlopen
    with urlopen(receiver[1] + '/api/summary?days=7') as response:
        data = json.load(response)
    assert data['state'] == 'partial' and data['coverage']['incomplete'] is True
    assert all(value == 0 for value in data['totals'].values())


def test_public_cli_gap_only_ack_and_export(modules):
    _, _, root = modules
    code, acknowledgment = cli('sync', {'events': [], 'incomplete': True}, root=root)
    assert code == 0 and acknowledgment['data']['acknowledged_incomplete'] is True
    assert acknowledgment['data']['acknowledged_event_ids'] == []
    code, exported = cli('export', {'knowledge_base_id': 'wifi'}, root=root)
    assert code == 0
    assert exported['data']['snapshots'][0]['coverage']['incomplete'] is True


def vote(**changes):
    return {'feedback_id': 'a' * 32, 'revision': 1, 'card_id': 'demo', 'title': '聚合条件',
            'content_revision': 'c' * 64, 'verdict': 'issue', 'reason': 'missing_condition',
            'note': '补充能力协商条件。', 'occurred_at': int(datetime.now(timezone.utc).timestamp() * 1000), **changes}


def feedback_summary(receiver):
    from urllib.request import urlopen
    with urlopen(receiver[1] + '/api/feedback?days=7&environment=production') as response:
        return json.load(response)


def test_feedback_stays_local_until_manual_upload_and_never_increments_usage(modules, receiver):
    _, reporting, root = modules
    assert cli('feedback-sync', {'events': []}, root=root)[1]['data'] == {
        'reporting': 'disabled', 'destination': None, 'acknowledged': []}
    configure(reporting, root, receiver)
    info = cli('feedback-sync', {'events': []}, root=root)[1]['data']
    assert info['reporting'] == 'manual' and len(info['destination']) == 64
    event = vote()
    request = {'destination': info['destination'], 'events': [event]}
    for _ in range(2):
        code, received = cli('feedback-sync', request, root=root)
        assert code == 0 and received['phase'] == 'synced'
        assert received['data']['acknowledged'] == [{'feedback_id': event['feedback_id'], 'revision': 1}]
        assert receiver[2] not in str(received) and event['note'] not in str(received)
    assert feedback_summary(receiver)['totals']['total'] == 0
    assert cli('upload-status', root=root)[1]['data']['pending_feedback'] == 1
    assert cli('upload', root=root)[1]['data']['uploaded_feedback'] == 1
    assert cli('upload', root=root)[1]['data']['uploaded_feedback'] == 0
    assert feedback_summary(receiver)['cards'][0]['entries'][0]['note'] == event['note']
    assert reporting.export_snapshots(root, SOURCE, {'knowledge_base_id': 'wifi'})['snapshots'] == []
    with reporting._db(SOURCE) as db:
        assert db.execute('SELECT payload FROM feedback_outbox').fetchone()[0] is None


def test_daily_feedback_edits_withdrawal_and_late_retries(modules, receiver):
    _, reporting, root = modules
    configure_daily(reporting, root, receiver[1], receiver[2])
    info = reporting.sync_feedback(root, SOURCE, {'events': []})
    assert info['reporting'] == 'scheduled'
    now = datetime.now(timezone.utc)
    issue = vote()
    accurate = vote(revision=2, verdict='accurate', reason='', note='')
    withdrawn = vote(revision=3, verdict='withdrawn', reason='', note='')
    for index, event in enumerate([issue, accurate, withdrawn]):
        reporting.sync_feedback(root, SOURCE, {'destination': info['destination'], 'events': [event, issue]})
        result = reporting.run_due(SOURCE, now=now + timedelta(days=index))
        assert result['uploaded_feedback'] == 1 and result['uploaded_days'] == 0
        assert reporting.run_due(SOURCE, now=now + timedelta(days=index))['attempted'] == 0
        assert feedback_summary(receiver)['totals'] == {
            'total': int(index != 2), 'issue': int(index == 0), 'accurate': int(index == 1)}
    reporting.sync_feedback(root, SOURCE, {'destination': info['destination'], 'events': [accurate]})
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 0


def test_feedback_failures_do_not_replay_usage_and_late_ack_cannot_erase_edit(modules, receiver, monkeypatch):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    target = reporting.sync_feedback(root, SOURCE, {'events': []})['destination']
    usage.record(root, SOURCE, 'read', {'card_id': 'demo'})
    reporting.sync_feedback(root, SOURCE, {'events': [vote()], 'destination': target})
    real_send = reporting.send_snapshot

    def bad_ack(*args, **kwargs):
        ack = real_send(*args, **kwargs)
        if 'feedback' in args[2]:
            ack['digest'] = '0' * 64
        return ack

    monkeypatch.setattr(reporting, 'send_snapshot', bad_ack)
    result = reporting.upload(root, SOURCE)
    assert result['uploaded_days'] == 1 and result['feedback_error'] == 'FEEDBACK_ACK_INVALID'
    assert reporting.upload_status(root, SOURCE)['pending_feedback'] == 1

    def edit_during_post(*args, **kwargs):
        assert 'feedback' in args[2]
        reporting.sync_feedback(root, SOURCE, {'destination': target, 'events': [vote(revision=2, note='新说明')]})
        return real_send(*args, **kwargs)

    monkeypatch.setattr(reporting, 'send_snapshot', edit_during_post)
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 1
    assert reporting.upload_status(root, SOURCE)['pending_feedback'] == 1
    monkeypatch.setattr(reporting, 'send_snapshot', real_send)
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 1
    assert feedback_summary(receiver)['cards'][0]['entries'][0]['note'] == '新说明'
    assert reporting.upload_status(root, SOURCE)['pending_feedback'] == 0


def test_feedback_requires_original_profile_and_pins_pending_destination(modules, receiver):
    _, reporting, root = modules
    configure(reporting, root, receiver)
    target = reporting.sync_feedback(root, SOURCE, {'events': []})['destination']
    request = {'destination': target, 'events': [vote()]}
    reporting.sync_feedback(root, SOURCE, request)
    configure(reporting, root, receiver, environment='test')
    with pytest.raises(reporting.NodeError) as changed:
        reporting.sync_feedback(root, SOURCE, request)
    assert changed.value.code == 'FEEDBACK_DESTINATION_CHANGED'
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 0
    assert reporting.upload_status(root, SOURCE)['held_feedback'] == 1
    configure(reporting, root, receiver, enabled=False, environment='production')
    with pytest.raises(reporting.NodeError) as disabled:
        reporting.sync_feedback(root, SOURCE, request)
    assert disabled.value.code == 'USAGE_REPORTING_NOT_CONFIGURED'
    configure(reporting, root, receiver, enabled=True)
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 1


def test_feedback_conflict_and_invalid_input_roll_back_batch(modules):
    _, reporting, root = modules
    configure(reporting, root, (None, 'http://127.0.0.1:1', 'test'))
    target = reporting.sync_feedback(root, SOURCE, {'events': []})['destination']
    original = vote()
    for changes in ({'revision': True}, {'note': 'x' * 121}, {'reason': ''}, {'reason': ['other']},
                    {'card_id': 'bad\nid'}, {'question': 'private'}, {'occurred_at': 0}, {'verdict': 'accurate'},
                    {'note': 'changed'}, {'revision': 2, 'content_revision': 'b' * 64}):
        with pytest.raises(reporting.NodeError):
            reporting.sync_feedback(root, SOURCE, {'destination': target, 'events': [original, {**original, **changes}]})
    assert reporting.upload_status(root, SOURCE)['pending_feedback'] == 0


def test_feedback_http_unavailable_keeps_queue_and_usage_failure_does_not_block_retry(modules, receiver, monkeypatch):
    usage, reporting, root = modules
    configure_daily(reporting, root, receiver[1], receiver[2])
    target = reporting.sync_feedback(root, SOURCE, {'events': []})['destination']
    usage.record(root, SOURCE, 'read', {'card_id': 'demo'})
    event = vote(note='逐条定位，等待补传。')
    reporting.sync_feedback(root, SOURCE, {'destination': target, 'events': [event]})
    real_send = reporting.send_snapshot

    def old_collector(address, token, payload, **kwargs):
        if kwargs.get('endpoint') == '/api/feedback':
            raise reporting.HTTPError(address, 404, 'not found', {}, None)
        return real_send(address, token, payload, **kwargs)

    monkeypatch.setattr(reporting, 'send_snapshot', old_collector)
    now = datetime.now(timezone.utc)
    first = reporting.run_due(SOURCE, now=now)
    assert first['uploaded_days'] == 1 and first['uploaded_feedback'] == 0
    status = reporting.upload_status(root, SOURCE)
    assert status['pending_feedback'] == 1 and status['feedback_error'] == 'USAGE_UPLOAD_HTTP_404'
    assert event['note'] not in json.dumps(status, ensure_ascii=False)
    assert feedback_summary(receiver)['totals']['total'] == 0

    def fail_usage(address, token, payload, **kwargs):
        if 'feedback' not in payload:
            raise OSError('daily counts temporarily unavailable')
        return real_send(address, token, payload, **kwargs)

    monkeypatch.setattr(reporting, 'send_snapshot', fail_usage)
    usage.record(root, SOURCE, 'search', {'matches': []})
    second = reporting.run_due(SOURCE, now=now + timedelta(days=1))
    assert second['uploaded_days'] == 0 and second['uploaded_feedback'] == 1
    assert feedback_summary(receiver)['totals']['issue'] == 1
    monkeypatch.setattr(reporting, 'send_snapshot', real_send)
    last = reporting.upload(root, SOURCE)
    assert last['uploaded_days'] == 1 and last['uploaded_feedback'] == 0


def test_feedback_before_usage_database_initialization_and_after_legacy_upgrade(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    with reporting._db(SOURCE, write=True) as db:
        db.execute('DROP TABLE feedback_outbox')
    status = reporting.upload_status(root, SOURCE)
    assert status['pending_feedback'] == 0 and status['held_feedback'] == 0
    assert not usage._path(SOURCE).exists()
    target = reporting.sync_feedback(root, SOURCE, {'events': []})['destination']
    assert not usage._path(SOURCE).exists()
    reporting.sync_feedback(root, SOURCE, {'destination': target, 'events': [vote()]})
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 1
    assert feedback_summary(receiver)['totals']['total'] == 1


def test_feedback_same_name_across_checkouts_cannot_reuse_destination(modules, receiver):
    _, reporting, root = modules
    other = root.parent / 'other-checkout'
    (other / 'knowledge').mkdir(parents=True)
    (other / 'docs-raw').mkdir()
    (other / 'config.yml').write_text('knowledge: test\n', encoding='utf-8')
    for directory in (root, other):
        configure(reporting, directory, receiver)
    first, second = (reporting.sync_feedback(directory, SOURCE, {'events': []})['destination']
                     for directory in (root, other))
    request = {'destination': first, 'events': [vote()]}
    reporting.sync_feedback(root, SOURCE, request)
    with pytest.raises(reporting.NodeError) as wrong_root:
        reporting.sync_feedback(other, SOURCE, request)
    assert wrong_root.value.code == 'FEEDBACK_DESTINATION_CHANGED'
    assert reporting.upload(other, SOURCE)['uploaded_feedback'] == 0
    reporting.sync_feedback(other, SOURCE, {'destination': second, 'events': [
        vote(verdict='accurate', reason='', note='')]})
    assert reporting.upload(other, SOURCE)['uploaded_feedback'] == 1
    assert reporting.upload_status(root, SOURCE)['pending_feedback'] == 1
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 1
    assert feedback_summary(receiver)['totals'] == {'total': 2, 'issue': 1, 'accurate': 1}


def test_feedback_daily_lease_blocks_manual_upload_but_not_new_votes(modules, receiver, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    _, reporting, root = modules
    configure_daily(reporting, root, receiver[1], receiver[2])
    destination = reporting.sync_feedback(root, SOURCE, {'events': []})['destination']
    reporting.sync_feedback(root, SOURCE, {'destination': destination, 'events': [vote()]})
    entered, resume = threading.Event(), threading.Event()
    real_send = reporting.send_snapshot

    def hold_post(*args, **kwargs):
        entered.set()
        assert resume.wait(timeout=10)
        return real_send(*args, **kwargs)

    monkeypatch.setattr(reporting, 'send_snapshot', hold_post)
    with ThreadPoolExecutor(max_workers=1) as pool:
        daily = pool.submit(reporting.run_due, SOURCE)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(reporting.NodeError) as busy:
                reporting.upload(root, SOURCE)
            assert busy.value.code == 'USAGE_UPLOAD_BUSY'
            withdrawn = vote(revision=2, verdict='withdrawn', reason='', note='')
            reporting.sync_feedback(root, SOURCE, {'destination': destination, 'events': [withdrawn]})
        finally:
            resume.set()
        assert daily.result()['uploaded_feedback'] == 1
    assert reporting.upload_status(root, SOURCE)['pending_feedback'] == 1
    assert reporting.upload(root, SOURCE)['uploaded_feedback'] == 1
    assert feedback_summary(receiver)['totals']['total'] == 0
