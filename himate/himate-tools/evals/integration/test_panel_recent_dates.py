"""Recent-card dates come from the published card-file inputs, not query time."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import sqlite3

import pytest

from integration import test_single_file_cli as support


knowledge = support.knowledge


@pytest.fixture
def dated_cards(knowledge):
    (knowledge / 'docs-raw/specs/original.md').write_text('# Original\n', encoding='utf-8')
    assert support.invoke(knowledge, 'source', 'register', request={
        'path': 'docs-raw/specs/original.md', 'source_id': 'doc-a',
    })[0] == 0
    midnight = int(datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp()) * 1_000_000_000
    timestamps = {'a': midnight - 100, 'b': midnight + 800, 'c': midnight + 200, 'd': midnight + 800}
    cards = {}
    for identity, timestamp in timestamps.items():
        card = support._panel_card(knowledge, identity, [{'doc_id': 'doc-a', 'line_start': 1, 'line_end': 1}],
                                   f'# Card {identity.upper()}\n')
        os.utime(card, ns=(timestamp, timestamp))
        assert card.stat().st_mtime_ns == timestamp
        cards[identity] = card
    assert support.invoke(knowledge, 'maintain', 'reindex')[0] == 0
    return cards


def test_recent_card_dates_use_published_mtime_with_utc_day_and_nanosecond_order(knowledge, dated_cards):
    code, report = support.invoke(knowledge, 'library', 'overview')
    assert code == 0, report
    overview = report['data']
    assert overview['recent_cards'] == [
        {'id': 'b', 'title': 'Card B', 'type': 'rule', 'updated_at': '2026-12-02T00:00:00Z'},
        {'id': 'd', 'title': 'Card D', 'type': 'rule', 'updated_at': '2026-12-02T00:00:00Z'},
        {'id': 'c', 'title': 'Card C', 'type': 'rule', 'updated_at': '2026-12-02T00:00:00Z'},
        {'id': 'a', 'title': 'Card A', 'type': 'rule', 'updated_at': '2026-12-01T23:59:59Z'},
    ]
    index = knowledge / 'artifacts/knowledge.sqlite'
    before = (index.stat().st_mtime_ns, sha256(index.read_bytes()).hexdigest())
    # Make the live files unavailable without touching the already published inputs.
    for card in dated_cards.values():
        card.rename(card.with_suffix('.offline'))
    assert support._panel(knowledge, 'overview', {'view_revision': overview['view_revision']}) == overview
    assert before == (index.stat().st_mtime_ns, sha256(index.read_bytes()).hexdigest())


def test_old_overview_json_gets_dates_from_published_inputs_without_republishing(knowledge, dated_cards):
    index = knowledge / 'artifacts/knowledge.sqlite'
    with sqlite3.connect(index) as db:
        version, raw = db.execute('SELECT version,overview FROM panel_state').fetchone()
        old = json.loads(raw)
        for card in old['recent_cards']:
            card.pop('updated_at', None)
        legacy = json.dumps(old)
        db.execute('UPDATE panel_state SET overview=?', (legacy,))
    before = (index.stat().st_mtime_ns, sha256(index.read_bytes()).hexdigest())
    for card in dated_cards.values():
        # A different live mtime must not replace the published date or ordering.
        os.utime(card, ns=(2_000_000_000_000_000_000, 2_000_000_000_000_000_000))
    code, report = support.invoke(knowledge, 'library', 'overview', request={'view_revision': old['view_revision']})
    assert code == 0, report
    result = report['data']
    assert result['view_revision'] == old['view_revision']
    assert [(card['id'], card['updated_at']) for card in result['recent_cards']] == [
        ('b', '2026-12-02T00:00:00Z'), ('d', '2026-12-02T00:00:00Z'),
        ('c', '2026-12-02T00:00:00Z'), ('a', '2026-12-01T23:59:59Z'),
    ]
    assert before == (index.stat().st_mtime_ns, sha256(index.read_bytes()).hexdigest())
    with sqlite3.connect(index) as db:
        assert db.execute('SELECT version,overview FROM panel_state').fetchone() == (version, legacy)
