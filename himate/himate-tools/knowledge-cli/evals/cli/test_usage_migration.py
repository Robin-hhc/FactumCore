"""Read the pre-split account format without relying on the new usage writer."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import sqlite3

import pytest

from integration import test_single_file_cli as support


knowledge = support.knowledge
STORE_ID = "a" * 32


def day(timestamp):
    return timestamp.astimezone(timezone(timedelta(hours=8))).date().isoformat()


@pytest.fixture
def legacy(knowledge, tmp_path, monkeypatch):
    home = tmp_path / "account"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    store = home / ".himate/knowledge/state/usage.sqlite"
    store.parent.mkdir(parents=True)
    key = hashlib.sha256(os.path.normcase(str(knowledge.resolve())).encode()).hexdigest()
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=60)
    event = {"type": "citation", "event_id": "old", "card_id": "alpha", "occurred_at": int(now.timestamp() * 1000)}
    digest = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with closing(sqlite3.connect(store)) as db, db:
        db.executescript("""
            CREATE TABLE usage_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE usage_roots(root_key TEXT PRIMARY KEY, recorded_since TEXT, revision INTEGER);
            CREATE TABLE usage_days(root_key TEXT, day TEXT, searches INTEGER, empty_searches INTEGER,
                reads INTEGER, citations INTEGER, PRIMARY KEY(root_key,day));
            CREATE TABLE usage_cards(root_key TEXT, day TEXT, card_id TEXT, title TEXT, reads INTEGER,
                citations INTEGER, PRIMARY KEY(root_key,day,card_id));
            CREATE TABLE usage_receipts(root_key TEXT, event_id TEXT, digest TEXT, type TEXT, occurred_at INTEGER,
                PRIMARY KEY(root_key,event_id));
        """)
        db.executemany("INSERT INTO usage_meta VALUES(?,?)", [("schema_version", "1.0"), ("store_id", STORE_ID)])
        for root, title in ((key, "Alpha"), ("b" * 64, "Private sibling card")):
            db.execute("INSERT INTO usage_roots VALUES(?,?,4)", (root, since.isoformat()))
            db.execute("INSERT INTO usage_days VALUES(?,?,1,1,0,0)", (root, day(since)))
            db.execute("INSERT INTO usage_days VALUES(?,?,1,0,1,1)", (root, day(now)))
            db.execute("INSERT INTO usage_cards VALUES(?,?,'alpha',?,1,1)", (root, day(now), title))
            db.execute("INSERT INTO usage_receipts VALUES(?,'old',?,'citation',?)",
                       (root, digest, event["occurred_at"]))
    store.with_name("usage-gap-" + key).touch()
    return store, event, {"store_id": STORE_ID, "root_key": key, "recorded_since": since.isoformat(), "revision": 4}


def call(root, action, **request):
    code, result = support.invoke(root, "usage", action, request=request)
    assert code == 0, result
    return result["data"]


@pytest.mark.parametrize("first", ["summary", "export", "sync"])
def test_first_access_preserves_source_receipts_history_but_not_gap_for_selected_root(knowledge, legacy, first):
    old, event, source = legacy
    before = old.read_bytes()
    options = {"export": {"knowledge_base_id": "wifi"}, "summary": {}, "sync": {"events": [event]}}
    result = call(knowledge, first, **options[first])
    if first == "export":
        assert result["snapshots"][0]["source"] == source
    else:
        assert result["sources"] == [{**source, "kind": "cli"}]
    local = knowledge / "artifacts/usage.sqlite"
    assert local.is_file() and not local.samefile(old)
    assert not local.with_name("usage-gap-" + source["root_key"]).is_file()
    with closing(sqlite3.connect(local.as_uri() + "?mode=ro", uri=True)) as db:
        for table in ("usage_roots", "usage_days", "usage_cards", "usage_receipts"):
            assert db.execute(f"SELECT DISTINCT root_key FROM {table}").fetchall() == [(source["root_key"],)]
    assert old.read_bytes() == before
    old.write_bytes(b"unavailable after successful migration")
    snapshots = call(knowledge, "export", **options["export"])["snapshots"]
    assert len(snapshots) == 2 and snapshots[0]["totals"]["empty_searches"] == 1
    assert all(row["source"] == source and not row["coverage"]["incomplete"] for row in snapshots)
    assert snapshots[1]["cards"] == [{"card_id": "alpha", "title": "Alpha", "reads": 1, "citations": 1}]
    receipt = call(knowledge, "sync", events=[event])
    assert receipt["acknowledged_event_ids"] == ["old"]
    assert receipt["sources"] == [{**source, "kind": "cli"}]
    assert receipt["totals"] == {"searches": 1, "empty_searches": 0, "reads": 1, "citations": 1}
    assert receipt["coverage"] == {"citations": "observed", "incomplete": False}


def test_parallel_first_sync_migrates_once_and_preserves_new_events(knowledge, legacy):
    old, event, source = legacy
    before = old.read_bytes()

    def sync(i):
        new = {**event, "type": "cache_read", "event_id": f"new:{i}"}
        return call(knowledge, "sync", events=[event, new])["acknowledged_event_ids"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(sync, range(4))) == [["old", f"new:{i}"] for i in range(4)]
    saved = call(knowledge, "summary")
    assert saved["sources"] == [{**source, "kind": "cli", "revision": 8}]
    assert saved["totals"] == {"searches": 1, "empty_searches": 0, "reads": 5, "citations": 1}
    assert old.read_bytes() == before


def test_direct_search_migrates_before_adding_the_first_new_count(knowledge, legacy):
    old, _, source = legacy
    before = old.read_bytes()
    code, result = support.invoke(knowledge, "search", "unmatched", "--usage-origin", "tool")
    assert code == 0 and result["data"]["matches"] == []
    saved = call(knowledge, "summary")
    assert saved["sources"] == [{**source, "kind": "cli", "revision": 5}]
    assert saved["totals"] == {"searches": 2, "empty_searches": 1, "reads": 1, "citations": 1}
    assert old.read_bytes() == before


def test_unreadable_legacy_source_does_not_create_an_empty_replacement(knowledge, legacy):
    old, event, source = legacy
    with closing(sqlite3.connect(old)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        code, result = support.invoke(knowledge, "usage", "sync", request={"events": [event]})
        assert code == 2 and result["diagnostics"][0]["code"] == "USAGE_UNAVAILABLE"
        assert "acknowledged_event_ids" not in result["data"]
    assert call(knowledge, "summary")["sources"] == [{**source, "kind": "cli"}]
    assert (knowledge / "artifacts/usage.sqlite").is_file()
