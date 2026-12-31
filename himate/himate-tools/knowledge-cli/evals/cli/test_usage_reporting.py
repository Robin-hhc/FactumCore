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


def test_first_upload_after_split_keeps_account_ack_and_reuses_collector_source(modules, receiver, tmp_path):
    from urllib.request import urlopen

    usage, reporting, root = modules
    configure(reporting, root, receiver)
    usage.record(root, SOURCE, 'search', {'matches': []})
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    # Recreate the on-disk layout just before upgrade, with an acknowledged snapshot.
    state = tmp_path / 'account/.himate/knowledge/state'
    local = root / 'artifacts/usage.sqlite'
    old = state / 'usage.sqlite'
    assert not old.exists()
    local.rename(old)
    before = old.read_bytes()
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 0
    assert local.is_file() and (state / 'usage-reporting.sqlite').is_file()
    assert receiver[2].encode() not in local.read_bytes()
    assert not (local.parent / 'usage-reporting.sqlite').exists()
    usage.record(root, SOURCE, 'search', {'matches': []})
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    assert old.read_bytes() == before
    with urlopen(receiver[1] + '/api/summary?days=7', timeout=5) as response:
        report = json.load(response)
    assert len(report['sources']) == 1
    assert report['totals']['searches'] == 2


def test_two_roots_keep_distinct_counters_and_recover_independently(modules, receiver):
    from urllib.request import urlopen

    usage, reporting, x = modules
    _, url, _ = receiver
    y = x.with_name('second')
    y.mkdir()
    (y / 'config.yml').write_text('knowledge: test\n', encoding='utf-8')
    (y / 'docs-raw').mkdir()
    (y / 'knowledge').mkdir()
    now = datetime.now(timezone.utc)

    def summary(name):
        with urlopen(f'{url}/api/summary?days=7&environment=test&knowledge_base_id={name}', timeout=5) as response:
            return json.load(response)

    for root, name in ((x, 'X'), (y, 'Y')):
        reporting.configure(root, SOURCE, {'collector_url': url, 'token': receiver[2],
                                          'knowledge_base_id': name, 'environment': 'test', 'schedule': True},
                            scheduler=lambda *args, **kwargs: {'installed': True})
        # Host receipts can have identical IDs on separate roots. Replaying
        # each batch must count each real event exactly once in its own root.
        events = [{'type': kind, 'event_id': kind, 'card_id': 'same', 'title': name,
                   'occurred_at': int(now.timestamp() * 1000)} for kind in ('cache_read', 'citation')]
        for _ in range(2):
            usage.sync(root, SOURCE, {'events': events})
    unavailable = x.with_name('detached')
    x.rename(unavailable)
    first = reporting.run_due(SOURCE, now=now)
    assert (first['failed'], first['uploaded_days']) == (1, 1)
    assert summary('X')['sources'] == []
    assert summary('Y')['totals']['citations'] == 1
    unavailable.rename(x)
    recovered = reporting.run_due(SOURCE, now=now + timedelta(days=1))
    assert (recovered['failed'], recovered['uploaded_days']) == (0, 1)
    for root, name in ((x, 'X'), (y, 'Y')):
        report = summary(name)
        assert report['totals'] == {'reads': 1, 'citations': 1, 'searches': 0, 'empty_searches': 0}
        assert [row['root_key'] for row in report['sources']] == [usage.root_key(root)]
        assert report['rankings']['citations'][0]['title'] == name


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


def test_legacy_gap_only_sync_does_not_replay_confirmed_history(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    usage.record(root, SOURCE, 'search', {'matches': []})
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    before = usage.summary(root, SOURCE, {})
    acknowledgment = usage.sync(root, SOURCE, {'events': [], 'incomplete': True})
    assert acknowledgment['acknowledged_incomplete'] is True
    assert acknowledgment['totals'] == before['totals']
    assert acknowledgment['sources'] == before['sources']
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 0
    from urllib.request import urlopen
    with urlopen(receiver[1] + '/api/summary?days=7') as response:
        summary = json.load(response)
    assert summary['state'] == 'ready' and not summary['coverage']['incomplete']
    second = usage.sync(root, SOURCE, {'events': [], 'incomplete': False})
    assert not second['coverage']['incomplete']
    assert 'acknowledged_incomplete' not in second


def test_confirmations_from_old_flagged_snapshots_survive_upgrade(modules, receiver):
    usage, reporting, root = modules
    configure(reporting, root, receiver)
    usage.record(root, SOURCE, 'search', {'matches': []})
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1
    config = reporting._profile(root, SOURCE)
    old, = reporting.export_snapshots(root, SOURCE, reporting._snapshot_request(config), config=config)['snapshots']
    old['coverage']['incomplete'] = True
    with reporting._db(SOURCE, write=True) as db:
        db.execute('UPDATE confirmations SET digest=?', (reporting._content_hash(old),))
    assert reporting.upload(root, SOURCE)['skipped_days'] == 1
    usage.record(root, SOURCE, 'search', {'matches': []})
    assert reporting.upload(root, SOURCE)['uploaded_days'] == 1


@pytest.mark.parametrize('flag', [1, None, 'true'])
def test_gap_flag_requires_explicit_boolean(modules, flag):
    usage, _, root = modules
    with pytest.raises(Exception) as error:
        usage.sync(root, SOURCE, {'events': [], 'incomplete': flag})
    assert error.value.code == 'INVALID_USAGE_REQUEST'
    assert usage.summary(root, SOURCE, {})['coverage']['incomplete'] is False


def test_legacy_empty_sync_neither_registers_nor_creates_statistics(modules):
    usage, reporting, root = modules
    receipt = usage.sync(root, SOURCE, {'events': [], 'incomplete': True})
    assert receipt['acknowledged_incomplete'] and receipt['acknowledged_event_ids'] == []
    assert receipt['sources'] == [] and receipt['state'] == 'not_recorded'
    assert not (root / 'artifacts/usage.sqlite').exists()
    with reporting._db(SOURCE) as db:
        assert db is None or not db.execute('SELECT 1 FROM usage_sources').fetchall()


def test_existing_zero_revision_stays_inactive_until_first_real_event(modules):
    usage, reporting, root = modules
    key = usage.root_key(root)
    with usage._writer(usage._store_path(root), SOURCE, key) as db:
        db.execute("INSERT INTO usage_roots VALUES(?, '2020-01-01T10:00:00+00:00', 0)", (key,))
        db.execute("INSERT INTO usage_days VALUES(?, '2020-01-01', 0,0,0,0)", (key,))
    assert usage.summary(root, SOURCE, {})['state'] == 'not_recorded'
    assert not reporting.export_snapshots(root, SOURCE, {'knowledge_base_id': 'wifi'})['snapshots']
    now = datetime.now(timezone.utc)
    event = {'type': 'cache_read', 'event_id': 'read', 'card_id': 'a', 'occurred_at': int(now.timestamp() * 1000)}
    for _ in range(2):
        result = usage.sync(root, SOURCE, {'events': [event], 'incomplete': True})
        assert result['acknowledged_event_ids'] == ['read'] and result['acknowledged_incomplete']
        assert result['totals']['reads'] == 1
    snapshot, = reporting.export_snapshots(root, SOURCE, {'knowledge_base_id': 'wifi'})['snapshots']
    assert snapshot['source']['revision'] == 1 and not snapshot['source']['recorded_since'].startswith('2020')
    assert snapshot['totals']['reads'] == 1


def test_public_cli_gap_only_ack_and_export(modules):
    _, _, root = modules
    code, acknowledgment = cli('sync', {'events': [], 'incomplete': True}, root=root)
    assert code == 0 and acknowledgment['data']['acknowledged_incomplete'] is True
    assert acknowledgment['data']['acknowledged_event_ids'] == []
    code, exported = cli('export', {'knowledge_base_id': 'wifi'}, root=root)
    assert code == 0
    assert exported['data']['snapshots'] == []
