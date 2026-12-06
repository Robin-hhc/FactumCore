"""Account-local usage counts, independent from the published knowledge index."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from contextlib import closing, contextmanager
import hashlib
import json
import os
import re
import sqlite3
import unicodedata
from uuid import uuid4

from .execution import managed_home
from .protocol import NodeError


SCHEMA_VERSION = "1.0"
DAY_ZONE = timezone(timedelta(hours=8))
WRITE_TIMEOUT = 0.05


def root_key(root):
    """Identify one actual checkout without storing its absolute path."""
    return hashlib.sha256(os.path.normcase(str(root.resolve(strict=True))).encode("utf-8")).hexdigest()


def _path(tool_root):
    path = managed_home(tool_root) / "state/usage.sqlite"
    if os.name == "nt":
        import ctypes
        if path.anchor.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) == 4:
            raise NodeError("USAGE_UNAVAILABLE", "Usage storage cannot use a network profile")
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and getattr(part.lstat(), "st_file_attributes", 0) & 0x400):
            raise NodeError("USAGE_UNAVAILABLE", "Usage storage needs an ordinary local directory")
        if part != path and part.exists() and not part.is_dir():
            raise NodeError("USAGE_UNAVAILABLE", "Usage storage parent is not a directory")
    return path


def mark_incomplete(root, tool_root):
    """Preserve a best-effort gap flag when the database is temporarily locked."""
    marker = _path(tool_root).with_name("usage-gap-" + root_key(root))
    marker.parent.mkdir(parents=True, exist_ok=True)
    try:
        marker.touch(exist_ok=False)
    except FileExistsError:
        pass


def _read_version(db):
    version = db.execute("SELECT value FROM usage_meta WHERE key='schema_version'").fetchone()
    if version is None or version[0] != SCHEMA_VERSION:
        raise NodeError("USAGE_UNAVAILABLE", "Unsupported usage storage schema")


@contextmanager
def _writer(tool_root):
    path = _path(tool_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=WRITE_TIMEOUT, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("CREATE TABLE IF NOT EXISTS usage_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            if db.execute("SELECT COUNT(*) FROM usage_meta").fetchone()[0] == 0:
                db.executemany("INSERT INTO usage_meta VALUES(?,?)", (
                    ("schema_version", SCHEMA_VERSION), ("store_id", uuid4().hex),
                ))
            _read_version(db)
            db.execute("""CREATE TABLE IF NOT EXISTS usage_roots(
                root_key TEXT PRIMARY KEY,recorded_since TEXT NOT NULL,revision INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS usage_days(
                root_key TEXT NOT NULL,day TEXT NOT NULL,searches INTEGER NOT NULL DEFAULT 0,
                empty_searches INTEGER NOT NULL DEFAULT 0,reads INTEGER NOT NULL DEFAULT 0,
                citations INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(root_key,day))""")
            db.execute("""CREATE TABLE IF NOT EXISTS usage_cards(
                root_key TEXT NOT NULL,day TEXT NOT NULL,card_id TEXT NOT NULL,title TEXT NOT NULL,
                reads INTEGER NOT NULL,citations INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(root_key,day,card_id))""")
            db.execute("CREATE INDEX IF NOT EXISTS usage_card_label ON usage_cards(root_key,card_id,day DESC)")
            db.execute("""CREATE TABLE IF NOT EXISTS usage_receipts(
                root_key TEXT NOT NULL,event_id TEXT NOT NULL,digest TEXT NOT NULL,type TEXT NOT NULL,
                occurred_at INTEGER NOT NULL,PRIMARY KEY(root_key,event_id))""")
            db.execute("CREATE INDEX IF NOT EXISTS usage_receipt_kind ON usage_receipts(root_key,type)")
            yield db
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise


def _increment(db, key, operation, data, timestamp):
    day = timestamp.astimezone(DAY_ZONE).date().isoformat()
    db.execute("INSERT OR IGNORE INTO usage_roots VALUES(?,?,0)", (key, timestamp.isoformat()))
    search = int(operation == "search")
    empty = int(operation == "search" and not data["matches"])
    read, citation = int(operation == "read"), int(operation == "citation")
    db.execute("""INSERT INTO usage_days VALUES(?,?,?,?,?,?)
        ON CONFLICT(root_key,day) DO UPDATE SET searches=searches+excluded.searches,
        empty_searches=empty_searches+excluded.empty_searches,reads=reads+excluded.reads,
        citations=citations+excluded.citations""", (key, day, search, empty, read, citation))
    if read or citation:
        identity = data["card_id"]
        title = data.get("title")
        if not title:
            previous = db.execute("""SELECT title FROM usage_cards WHERE root_key=? AND card_id=?
                ORDER BY day DESC LIMIT 1""", (key, identity)).fetchone()
            title = previous[0] if previous else identity
        db.execute("""INSERT INTO usage_cards VALUES(?,?,?,?,?,?)
            ON CONFLICT(root_key,day,card_id) DO UPDATE SET title=excluded.title,
            reads=reads+excluded.reads,citations=citations+excluded.citations""",
                   (key, day, identity, title, read, citation))
    db.execute("""UPDATE usage_roots SET revision=revision+1,
        recorded_since=MIN(recorded_since,?) WHERE root_key=?""", (timestamp.isoformat(), key))


def record(root, tool_root, operation, data, *, now=None):
    """Commit one successful CLI operation, without query text or card content."""
    if operation not in {"search", "read"}:
        raise ValueError("Unknown usage operation")
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with _writer(tool_root) as db:
        _increment(db, root_key(root), operation, data, timestamp)


def _events(value):
    if not isinstance(value, list) or len(value) > 500:
        raise NodeError("INVALID_USAGE_REQUEST", "events must be an array with at most 500 entries")
    unique = {}
    for event in value:
        if not isinstance(event, dict) or set(event) - {"event_id", "type", "card_id", "title", "occurred_at"}:
            raise NodeError("INVALID_USAGE_REQUEST", "Unsupported usage event fields")
        identity, card = event.get("event_id"), event.get("card_id")
        if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", identity):
            raise NodeError("INVALID_USAGE_REQUEST", "Invalid usage event_id")
        if (not isinstance(card, str) or not card.strip() or len(card) > 256
                or any(unicodedata.category(char) == "Cc" for char in card)):
            raise NodeError("INVALID_USAGE_REQUEST", "Invalid usage card_id")
        if not isinstance(event.get("type"), str) or event["type"] not in {"cache_read", "citation"}:
            raise NodeError("INVALID_USAGE_REQUEST", "Usage event type must be cache_read or citation")
        if "title" in event and (not isinstance(event["title"], str) or len(event["title"]) > 512):
            raise NodeError("INVALID_USAGE_REQUEST", "Invalid usage title")
        occurred = event.get("occurred_at")
        if type(occurred) is not int:
            raise NodeError("INVALID_USAGE_REQUEST", "occurred_at must be UTC Unix milliseconds")
        try:
            timestamp = datetime.fromtimestamp(occurred / 1000, timezone.utc)
        except (ValueError, OverflowError, OSError) as error:
            raise NodeError("INVALID_USAGE_REQUEST", "occurred_at is outside the supported date range") from error
        digest = hashlib.sha256(json.dumps(event, sort_keys=True, ensure_ascii=False,
                                         separators=(",", ":")).encode("utf-8")).hexdigest()
        if identity in unique and unique[identity][1] != digest:
            raise NodeError("USAGE_EVENT_CONFLICT", "One event_id has conflicting payloads")
        unique[identity] = (event, digest, timestamp)
    return unique


def sync(root, tool_root, request, *, now=None):
    options = {key: value for key, value in request.items() if key not in {"events", "incomplete"}}
    _options(options)
    incomplete = request.get("incomplete", False)
    if type(incomplete) is not bool:
        raise NodeError("INVALID_USAGE_REQUEST", "incomplete must be boolean")
    events = _events(request.get("events"))
    key = root_key(root)
    try:
        if events:
            with _writer(tool_root) as db:
                for identity, (event, digest, timestamp) in events.items():
                    saved = db.execute("SELECT digest FROM usage_receipts WHERE root_key=? AND event_id=?",
                                       (key, identity)).fetchone()
                    if saved:
                        if saved[0] != digest:
                            raise NodeError("USAGE_EVENT_CONFLICT", "The event_id already has another payload")
                        continue
                    db.execute("INSERT INTO usage_receipts VALUES(?,?,?,?,?)",
                               (key, identity, digest, event["type"], event["occurred_at"]))
                    operation = "read" if event["type"] == "cache_read" else "citation"
                    _increment(db, key, operation, event, timestamp)
        if incomplete:
            # A host can lose an event before it reaches this CLI store. Keep
            # that known gap even after its surviving event queue is empty.
            mark_incomplete(root, tool_root)
            # A cache-only host may have lost its first events. Register a
            # zero-count, explicitly incomplete source so it is reportable;
            # this does not manufacture a successful operation or revision.
            timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
            with _writer(tool_root) as db:
                created = db.execute('INSERT OR IGNORE INTO usage_roots VALUES(?,?,0)',
                                     (key, timestamp.isoformat())).rowcount
                if created:
                    day = timestamp.astimezone(DAY_ZONE).date().isoformat()
                    db.execute('INSERT OR IGNORE INTO usage_days VALUES(?,?,0,0,0,0)', (key, day))
        result = summary(root, tool_root, options, now=now)
    except (sqlite3.Error, OSError) as error:
        raise NodeError("USAGE_UNAVAILABLE", "Account-local usage events could not be saved") from error
    result["acknowledged_event_ids"] = list(events)
    if incomplete:
        result["acknowledged_incomplete"] = True
    return result


def _options(request):
    if set(request) - {"days", "limit", "include_card_counts"}:
        raise NodeError("INVALID_USAGE_REQUEST", "Usage summary accepts days, limit and include_card_counts")
    days, limit = request.get("days", 7), request.get("limit", 5)
    include = request.get("include_card_counts", False)
    if type(days) is not int or days not in {1, 7, 30}:
        raise NodeError("INVALID_USAGE_REQUEST", "days must be 1, 7 or 30")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise NodeError("INVALID_USAGE_REQUEST", "limit must be 1..100")
    if type(include) is not bool:
        raise NodeError("INVALID_USAGE_REQUEST", "include_card_counts must be a boolean")
    return days, limit, include


def summary(root, tool_root, request, *, now=None):
    days, limit, include = _options(request)
    today = (now or datetime.now(timezone.utc)).astimezone(DAY_ZONE).date()
    start = today - timedelta(days=days - 1)
    result = {
        "schema_version": SCHEMA_VERSION,
        "state": "not_recorded",
        "timezone": "+08:00",
        "window": {"start_date": start.isoformat(), "end_date": today.isoformat()},
        "totals": {"searches": 0, "empty_searches": 0, "reads": 0, "citations": 0},
        "daily": [{"date": (start + timedelta(days=offset)).isoformat(), "searches": None, "empty_searches": None,
                   "reads": None, "citations": None}
                  for offset in range(days)],
        "rankings": {"reads": [], "citations": []},
        "sources": [],
        "coverage": {"citations": "unobserved", "incomplete": False},
    }
    if include:
        result["card_counts"] = []
    path = _path(tool_root)
    key = root_key(root)
    result["coverage"]["incomplete"] = path.with_name("usage-gap-" + key).exists()
    if not path.exists():
        return result
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=WRITE_TIMEOUT)) as db:
            db.execute("BEGIN")
            _read_version(db)
            source = db.execute("SELECT revision,recorded_since FROM usage_roots WHERE root_key=?", (key,)).fetchone()
            if source is None:
                return result
            store = db.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()
            if store is None:
                raise NodeError("USAGE_UNAVAILABLE", "Usage store identity is missing")
            bounds = (key, result["window"]["start_date"], result["window"]["end_date"])
            totals = db.execute("""SELECT COALESCE(SUM(searches),0),COALESCE(SUM(empty_searches),0),
                COALESCE(SUM(reads),0),COALESCE(SUM(citations),0)
                FROM usage_days WHERE root_key=? AND day BETWEEN ? AND ?""", bounds).fetchone()
            recorded_day = datetime.fromisoformat(source[1]).astimezone(DAY_ZONE).date().isoformat()
            observed = db.execute("SELECT 1 FROM usage_receipts WHERE root_key=? AND type='citation' LIMIT 1", (key,)).fetchone()
            day_counts = {day: (searches, empty, reads, citations) for day, searches, empty, reads, citations in db.execute("""
                SELECT day,searches,empty_searches,reads,citations FROM usage_days WHERE root_key=? AND day BETWEEN ? AND ?
            """, bounds)}
            for day in result["daily"]:
                if day["date"] >= recorded_day:
                    day["searches"], day["empty_searches"], day["reads"], day["citations"] = day_counts.get(day["date"], (0, 0, 0, 0))
                    if not observed:
                        day["citations"] = None
            rows = db.execute("""SELECT card_id,
                (SELECT title FROM usage_cards label WHERE label.root_key=counts.root_key
                    AND label.card_id=counts.card_id ORDER BY day DESC LIMIT 1),SUM(reads) AS reads,
                SUM(citations) AS citations
                FROM usage_cards counts WHERE root_key=? AND day BETWEEN ? AND ?
                GROUP BY card_id ORDER BY reads DESC,card_id""", bounds).fetchall()
            cards = [{"card_id": identity, "title": label, "reads": reads, "citations": citations}
                     for identity, label, reads, citations in rows]
            result.update(state="ready", sources=[{
                "store_id": store[0], "root_key": key, "kind": "cli",
                "revision": source[0], "recorded_since": source[1],
            }])
            result["totals"].update(zip(("searches", "empty_searches", "reads", "citations"), totals))
            result["rankings"]["reads"] = [card for card in cards if card["reads"] > 0][:limit]
            result["rankings"]["citations"] = sorted(
                (card for card in cards if card["citations"] > 0), key=lambda card: (-card["citations"], card["card_id"]))[:limit]
            result["coverage"]["citations"] = "observed" if observed else "unobserved"
            if include:
                result["card_counts"] = cards
    except (sqlite3.Error, OSError, ValueError) as error:
        raise NodeError("USAGE_UNAVAILABLE", "Account-local usage statistics could not be read") from error
    return result
