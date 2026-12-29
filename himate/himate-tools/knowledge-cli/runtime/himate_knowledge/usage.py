"""Knowledge-root usage counts, independent from the published knowledge index."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from contextlib import closing, contextmanager
import hashlib
import json
import os
import re
import sqlite3
import stat
import unicodedata
from uuid import uuid4

from .execution import managed_home
from .protocol import NodeError


SCHEMA_VERSION = "1.0"
DAY_ZONE = timezone(timedelta(hours=8))
WRITE_TIMEOUT = 0.05
# A host flush may race other hosts creating the same checkout. Bound that
# contention independently of interactive queries and read-only summaries.
SYNC_TIMEOUT = 1.0
# Direct CLI events have no host retry queue. Wait only on lock contention.
DIRECT_WRITE_TIMEOUT = 0.15


def root_key(root):
    """Identify one actual checkout without storing its absolute path."""
    return hashlib.sha256(os.path.normcase(str(root.resolve(strict=True))).encode("utf-8")).hexdigest()


def _check_entry(path, *, directory=False, transient=False):
    # Another writer can remove a rollback journal at COMMIT. Inspect metadata
    # once so that normal journal rotation cannot look like an unsafe file.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    except OSError as error:
        raise NodeError("USAGE_UNAVAILABLE", "Cannot inspect usage storage") from error
    # On Linux a journal can be unlinked during lstat itself (zero links).
    if transient and stat.S_ISREG(info.st_mode) and info.st_nlink == 0:
        return
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or getattr(info, "st_file_attributes", 0) & 0x400:
        raise NodeError("USAGE_UNAVAILABLE", "Usage storage needs ordinary local files and directories")


def _local_file(path):
    """Never follow a checkout link or write SQLite through a Windows network drive."""
    if os.name == "nt":
        import ctypes
        if path.anchor.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) == 4:
            raise NodeError("USAGE_UNAVAILABLE", "Usage storage cannot use a network profile")
    for part in reversed(path.parents):
        _check_entry(part, directory=True)
    _check_entry(path)
    return path


def account_file(tool_root, name):
    """Keep private reporting credentials and the daily schedule out of the checkout."""
    return _local_file(managed_home(tool_root) / "state" / name)


def _store_path(root):
    path = _local_file(root / "artifacts/usage.sqlite")
    for suffix in ("-journal", "-wal", "-shm"):
        _check_entry(path.with_name(path.name + suffix), transient=True)
    return path


def _gap(path, key):
    return path.with_name("usage-gap-" + key)


def _touch_gap(marker):
    marker.parent.mkdir(parents=True, exist_ok=True)
    try:
        marker.touch(exist_ok=False)
    except FileExistsError:
        pass


def mark_incomplete(root, tool_root):
    """A read-only checkout can block both a counter and its local gap flag."""
    key = root_key(root)
    try:
        _touch_gap(_gap(_store_path(root), key))
    except (OSError, NodeError):
        _touch_gap(account_file(tool_root, "usage-gap-" + key))


def _has_gap(path, tool_root, key):
    try:
        return _gap(path, key).exists() or account_file(tool_root, "usage-gap-" + key).exists()
    except (OSError, NodeError):
        # An inaccessible fallback must not hide a readable local summary.
        return True


def _read_version(db):
    version = db.execute("SELECT value FROM usage_meta WHERE key='schema_version'").fetchone()
    if version is None or version[0] != SCHEMA_VERSION:
        raise NodeError("USAGE_UNAVAILABLE", "Unsupported usage storage schema")


def _initialize(db):
    db.execute("CREATE TABLE usage_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    db.executemany("INSERT INTO usage_meta VALUES(?,?)", (
        ("schema_version", SCHEMA_VERSION), ("store_id", uuid4().hex),
    ))
    db.execute("""CREATE TABLE usage_roots(
        root_key TEXT PRIMARY KEY,recorded_since TEXT NOT NULL,revision INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE usage_days(
        root_key TEXT NOT NULL,day TEXT NOT NULL,searches INTEGER NOT NULL DEFAULT 0,
        empty_searches INTEGER NOT NULL DEFAULT 0,reads INTEGER NOT NULL DEFAULT 0,
        citations INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(root_key,day))""")
    db.execute("""CREATE TABLE usage_cards(
        root_key TEXT NOT NULL,day TEXT NOT NULL,card_id TEXT NOT NULL,title TEXT NOT NULL,
        reads INTEGER NOT NULL,citations INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(root_key,day,card_id))""")
    db.execute("CREATE INDEX usage_card_label ON usage_cards(root_key,card_id,day DESC)")
    db.execute("""CREATE TABLE usage_receipts(
        root_key TEXT NOT NULL,event_id TEXT NOT NULL,digest TEXT NOT NULL,type TEXT NOT NULL,
        occurred_at INTEGER NOT NULL,PRIMARY KEY(root_key,event_id))""")
    db.execute("CREATE INDEX usage_receipt_kind ON usage_receipts(root_key,type)")


@contextmanager
def _legacy(path, key):
    """One read-only snapshot. Never attach the account database to a checkout."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=WRITE_TIMEOUT)) as source:
        source.execute("BEGIN")
        _read_version(source)
        row = source.execute("SELECT recorded_since, revision FROM usage_roots WHERE root_key=?", (key,)).fetchone()
        yield source, row


def _import_history(db, path, tool_root, key):
    old = account_file(tool_root, "usage.sqlite")
    if _gap(old, key).exists():
        try:
            _gap(path, key).touch(exist_ok=False)
        except FileExistsError:
            pass
    if not old.exists():
        return
    with _legacy(old, key) as (source, row):
        if row is None:
            return
        identity = source.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()
        if not identity:
            raise NodeError("USAGE_UNAVAILABLE", "Legacy usage store identity is missing")
        # The collector replaces cumulative snapshots using store_id + root_key.
        # Keep both as well as the revision and receipt digests across the split.
        db.execute("UPDATE usage_meta SET value=? WHERE key='store_id'", identity)
        db.execute("INSERT INTO usage_roots VALUES(?,?,?)", (key, *row))
        for table, columns in (
            ("usage_days", "root_key,day,searches,empty_searches,reads,citations"),
            ("usage_cards", "root_key,day,card_id,title,reads,citations"),
            ("usage_receipts", "root_key,event_id,digest,type,occurred_at"),
        ):
            rows = source.execute(f"SELECT {columns} FROM {table} WHERE root_key=?", (key,))
            params = ",".join("?" for _ in columns.split(","))
            db.executemany(f"INSERT INTO {table}({columns}) VALUES({params})", rows)


@contextmanager
def _writer(path, tool_root, key, *, timeout=WRITE_TIMEOUT):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=timeout, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            # Check under the same lock as the first write. Other processes see
            # either no schema or a completely migrated database, never a prefix.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
                _read_version(db)
            else:
                _initialize(db)
                _import_history(db, path, tool_root, key)
            yield db
            db.execute("COMMIT")
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise


def readable_store(root, tool_root):
    """First summary/export migrates this root only. Unused roots stay read-only."""
    path, key = _store_path(root), root_key(root)
    try:
        if not path.exists() or not path.stat().st_size:
            old = account_file(tool_root, "usage.sqlite")
            if old.exists():
                with _legacy(old, key) as (_, row):
                    present = row is not None
                if present:
                    with _writer(path, tool_root, key, timeout=DIRECT_WRITE_TIMEOUT):
                        pass
            if not path.exists() or not path.stat().st_size:
                return None, key, _has_gap(path, tool_root, key)
        return path, key, _has_gap(path, tool_root, key)
    except (sqlite3.Error, OSError) as error:
        raise NodeError("USAGE_UNAVAILABLE", "Usage history could not be opened or migrated") from error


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


def _register(root, tool_root, key):
    from . import usage_settings
    return usage_settings.register(root, tool_root, key)


def record(root, tool_root, operation, data, *, now=None):
    """Commit one successful CLI operation, without query text or card content."""
    if operation not in {"search", "read"}:
        raise ValueError("Unknown usage operation")
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    key = root_key(root)
    bucket = _register(root, tool_root, key)
    with _writer(_store_path(root), tool_root, key, timeout=DIRECT_WRITE_TIMEOUT) as db:
        _increment(db, bucket, operation, data, timestamp)


def _events(value):
    if not isinstance(value, list) or len(value) > 500:
        raise NodeError("INVALID_USAGE_REQUEST", "events must be an array with at most 500 entries")
    unique = {}
    for event in value:
        if not isinstance(event, dict):
            raise NodeError("INVALID_USAGE_REQUEST", "Expected an event object")
        if event.get("type") != "feedback" and set(event) - {"event_id", "type", "card_id", "title", "occurred_at"}:
            raise NodeError("INVALID_USAGE_REQUEST", "Unsupported usage event fields")
        identity, card = event.get("event_id"), event.get("card_id")
        if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", identity):
            raise NodeError("INVALID_USAGE_REQUEST", "Invalid usage event_id")
        if (not isinstance(card, str) or not card.strip() or len(card) > 256
                or any(unicodedata.category(char) == "Cc" for char in card)):
            raise NodeError("INVALID_USAGE_REQUEST", "Invalid usage card_id")
        if not isinstance(event.get("type"), str) or event["type"] not in {"cache_read", "citation", "feedback"}:
            raise NodeError("INVALID_USAGE_REQUEST", "Usage event type must be cache_read, citation or feedback")
        if "title" in event and (not isinstance(event["title"], str) or len(event["title"]) > 512):
            raise NodeError("INVALID_USAGE_REQUEST", "Invalid usage title")
        occurred = event.get("occurred_at")
        if type(occurred) is not int:
            raise NodeError("INVALID_USAGE_REQUEST", "occurred_at must be UTC Unix milliseconds")
        try:
            timestamp = datetime.fromtimestamp(occurred / 1000, timezone.utc)
        except (ValueError, OverflowError, OSError) as error:
            raise NodeError("INVALID_USAGE_REQUEST", "occurred_at is outside the supported date range") from error
        if event["type"] == "feedback":
            from .usage_feedback import validate
            validate(event)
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
        bucket = _register(root, tool_root, key) if events or incomplete else key
        if events:
            with _writer(_store_path(root), tool_root, key, timeout=SYNC_TIMEOUT) as db:
                for identity, (event, digest, timestamp) in events.items():
                    saved = db.execute("SELECT digest FROM usage_receipts WHERE root_key=? AND event_id=?",
                                       (key, identity)).fetchone()
                    if saved:
                        if saved[0] != digest:
                            raise NodeError("USAGE_EVENT_CONFLICT", "The event_id already has another payload")
                        continue
                    db.execute("INSERT INTO usage_receipts VALUES(?,?,?,?,?)",
                               (key, identity, digest, event["type"], event["occurred_at"]))
                    if event["type"] == "feedback":
                        from .usage_feedback import record as feedback
                        feedback(db, bucket, event)
                    else:
                        operation = "read" if event["type"] == "cache_read" else "citation"
                        _increment(db, bucket, operation, event, timestamp)
        if incomplete:
            # A host can lose an event before it reaches this CLI store. Keep
            # that known gap even after its surviving event queue is empty.
            mark_incomplete(root, tool_root)
            # A cache-only host may have lost its first events. Register a
            # zero-count, explicitly incomplete source so it is reportable;
            # this does not manufacture a successful operation or revision.
            timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
            with _writer(_store_path(root), tool_root, key, timeout=SYNC_TIMEOUT) as db:
                created = db.execute('INSERT OR IGNORE INTO usage_roots VALUES(?,?,0)',
                                     (bucket, timestamp.isoformat())).rowcount
                if created:
                    day = timestamp.astimezone(DAY_ZONE).date().isoformat()
                    db.execute('INSERT OR IGNORE INTO usage_days VALUES(?,?,0,0,0,0)', (bucket, day))
        result = summary(root, tool_root, options, now=now, timeout=SYNC_TIMEOUT)
    except (sqlite3.Error, OSError) as error:
        raise NodeError("USAGE_UNAVAILABLE", "Knowledge-root usage events could not be saved") from error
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


def summary(root, tool_root, request, *, now=None, timeout=WRITE_TIMEOUT):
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
    path, key, incomplete = readable_store(root, tool_root)
    result["coverage"]["incomplete"] = incomplete
    if path is None:
        return result
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=timeout)) as db:
            db.execute("BEGIN")
            _read_version(db)
            # root_key is fixed-length lowercase hex. Include all the root's
            # destination partitions in its local view, even offline intervals.
            pattern = key + "*"
            source = db.execute("SELECT SUM(revision),MIN(recorded_since) FROM usage_roots WHERE root_key GLOB ?", (pattern,)).fetchone()
            if source[0] is None:
                return result
            store = db.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()
            if store is None:
                raise NodeError("USAGE_UNAVAILABLE", "Usage store identity is missing")
            bounds = (pattern, result["window"]["start_date"], result["window"]["end_date"])
            totals = db.execute("""SELECT COALESCE(SUM(searches),0),COALESCE(SUM(empty_searches),0),
                COALESCE(SUM(reads),0),COALESCE(SUM(citations),0)
                FROM usage_days WHERE root_key GLOB ? AND day BETWEEN ? AND ?""", bounds).fetchone()
            recorded_day = datetime.fromisoformat(source[1]).astimezone(DAY_ZONE).date().isoformat()
            observed = db.execute("SELECT 1 FROM usage_receipts WHERE root_key=? AND type='citation' LIMIT 1", (key,)).fetchone()
            day_counts = {day: (searches, empty, reads, citations) for day, searches, empty, reads, citations in db.execute("""
                SELECT day,SUM(searches),SUM(empty_searches),SUM(reads),SUM(citations) FROM usage_days WHERE root_key GLOB ? AND day BETWEEN ? AND ? GROUP BY day
            """, bounds)}
            for day in result["daily"]:
                if day["date"] >= recorded_day:
                    day["searches"], day["empty_searches"], day["reads"], day["citations"] = day_counts.get(day["date"], (0, 0, 0, 0))
                    if not observed:
                        day["citations"] = None
            # SQLite takes the bare title from the row supplying the single MAX.
            # Break same-day ties by rowid across destinations. A correlated
            # lookup per card cannot use the card_id index after a root range.
            rows = db.execute("""SELECT card_id,title,SUM(reads) AS reads,SUM(citations) AS citations,
                MAX(day || printf('%020d',rowid))
                FROM usage_cards WHERE root_key GLOB ? AND day BETWEEN ? AND ?
                GROUP BY card_id ORDER BY reads DESC,card_id""", bounds).fetchall()
            cards = [{"card_id": identity, "title": label, "reads": reads, "citations": citations}
                     for identity, label, reads, citations, _ in rows]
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
        raise NodeError("USAGE_UNAVAILABLE", "Knowledge-root usage statistics could not be read") from error
    return result
