"""Authenticated LAN ingest and a read-only dashboard at a configured origin."""

from contextlib import closing
import csv
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import unicodedata
from urllib.parse import parse_qs, urlsplit

from . import feedback
from .errors import CollectorError
from .protocol import MAX_BODY, METRICS, counts_digest, snapshot_digest, validate_snapshot


DAY_ZONE = timezone(timedelta(hours=8))
KEYS = ("knowledge_base_id", "environment", "store_id", "root_key", "day")


def _safe_directory(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise CollectorError("USAGE_COLLECTOR_INVALID", "Collector data directory must be absolute")
    if os.name == "nt":
        import ctypes
        if path.anchor.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) == 4:
            raise CollectorError("USAGE_COLLECTOR_INVALID", "Collector storage needs a local disk")
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and getattr(part.lstat(), "st_file_attributes", 0) & 0x400):
            raise CollectorError("USAGE_COLLECTOR_INVALID", "Collector storage cannot contain linked paths")
        if part.exists() and not part.is_dir():
            raise CollectorError("USAGE_COLLECTOR_INVALID", "Collector storage needs an ordinary directory")
    for name in ("config.json", "collection.sqlite", "collection.sqlite-wal", "collection.sqlite-shm"):
        child = path / name
        if child.is_symlink() or (child.exists() and (not child.is_file()
                or getattr(child.lstat(), "st_file_attributes", 0) & 0x400)):
            raise CollectorError("USAGE_COLLECTOR_INVALID", "Collector files must be ordinary local files")
    return path


def _configuration(directory):
    try:
        config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
        token = config["ingest_token"]
        if config.get("schema_version") != "1.0" or not isinstance(token, str) or len(token) < 32:
            raise ValueError("Invalid collector config")
        return config
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CollectorError("USAGE_COLLECTOR_INVALID", "Collector configuration is unavailable or invalid") from error


def _database(directory):
    _safe_directory(directory)
    return sqlite3.connect(directory / "collection.sqlite", timeout=5)


def initialize(data_dir):
    """Create receiver state; disclose its write token only on first creation."""
    directory = _safe_directory(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    created = False
    token = None
    try:
        descriptor = os.open(directory / "config.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        _configuration(directory)
    else:
        token = secrets.token_urlsafe(32)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({"schema_version": "1.0", "ingest_token": token}, stream)
            stream.write("\n")
        created = True
    with closing(_database(directory)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS snapshots(
                knowledge_base_id TEXT NOT NULL, environment TEXT NOT NULL,
                store_id TEXT NOT NULL, root_key TEXT NOT NULL, day TEXT NOT NULL,
                revision INTEGER NOT NULL, counts_digest TEXT NOT NULL, digest TEXT NOT NULL,
                body TEXT NOT NULL, received_at TEXT NOT NULL,
                PRIMARY KEY(knowledge_base_id,environment,store_id,root_key,day));
            CREATE INDEX IF NOT EXISTS snapshots_window ON snapshots(environment,day,knowledge_base_id);
            CREATE TABLE IF NOT EXISTS sources(
                knowledge_base_id TEXT NOT NULL, environment TEXT NOT NULL,
                store_id TEXT NOT NULL, root_key TEXT NOT NULL, revision INTEGER NOT NULL,
                name TEXT NOT NULL, recorded_since TEXT NOT NULL, citations TEXT NOT NULL,
                incomplete INTEGER NOT NULL, received_at TEXT NOT NULL,
                PRIMARY KEY(knowledge_base_id,environment,store_id,root_key));
        """)
        db.execute("""CREATE TABLE IF NOT EXISTS folder_sources(
            environment TEXT NOT NULL, store_id TEXT NOT NULL, root_key TEXT NOT NULL,
            folder TEXT NOT NULL, previous TEXT,
            PRIMARY KEY(environment,store_id,root_key))""")
        feedback.initialize(db)
        db.commit()
    return {"created": created, "data_dir": str(directory),
            "database": str(directory / "collection.sqlite"), "token": token}


def status(data_dir):
    """Inspect receiver initialization without returning its upload secret."""
    directory = _safe_directory(data_dir)
    initialized = (directory / "config.json").is_file()
    if initialized:
        _configuration(directory)
    return {"initialized": initialized, "data_dir": str(directory),
            "database": str(directory / "collection.sqlite"), "token_configured": initialized}


def _resolve_library(db, payload, source):
    """Bind one physical source on v2 adoption, inside the snapshot transaction."""
    identity = payload["knowledge_base_id"]
    previous = payload.get("previous_knowledge_base_id")
    bound = db.execute("SELECT folder, previous FROM folder_sources WHERE environment=? "
                       "AND store_id=? AND root_key=?", source).fetchone()
    if bound:
        folder, legacy = bound
        # Late v1 reports may still be in flight after upgrading the sender.
        if ((payload["schema_version"] == "1.0" and identity in (folder, legacy))
                or (identity == folder and previous in (None, legacy))):
            return folder, folder
        raise CollectorError("USAGE_SNAPSHOT_CONFLICT", "Source already belongs to a different knowledge folder")
    if payload["schema_version"] == "1.0":
        return identity, payload["knowledge_base_name"]

    owners = db.execute("SELECT knowledge_base_id FROM sources WHERE environment=? "
                        "AND store_id=? AND root_key=?", source).fetchall()
    if len(owners) > 1 or (owners and owners[0][0] not in (identity, previous)):
        raise CollectorError("USAGE_SNAPSHOT_CONFLICT", "Existing source has ambiguous or undeclared ownership")
    if owners:
        old = owners[0][0]
        # Keep original payloads and digests intact. Analytics use the migrated
        # SQL identity, including for old days that the sender never replays.
        db.execute("UPDATE snapshots SET knowledge_base_id=? WHERE knowledge_base_id=? "
                   "AND environment=? AND store_id=? AND root_key=?", (identity, old, *source))
        db.execute("UPDATE sources SET knowledge_base_id=?, name=? WHERE knowledge_base_id=? "
                   "AND environment=? AND store_id=? AND root_key=?", (identity, identity, old, *source))
    db.execute("INSERT INTO folder_sources VALUES(?,?,?,?,?)", (*source, identity, previous))
    return identity, identity


def _snapshot_rows(db, selection, args, order=""):
    query = ("SELECT s.body,s.received_at,f.folder FROM (SELECT * FROM snapshots WHERE " + selection + ") s "
             "LEFT JOIN folder_sources f USING(environment,store_id,root_key) " + order)
    for body, received, folder in db.execute(query, args):
        value = json.loads(body)
        if folder:
            value.update(knowledge_base_id=folder, knowledge_base_name=folder)
        yield value, received


def _ingest(directory, payload):
    value = validate_snapshot(payload)
    physical = (value["environment"], value["source"]["store_id"], value["source"]["root_key"])
    revision = value["source"]["revision"]
    digest, counted = snapshot_digest(value), counts_digest(value)
    received = datetime.now(timezone.utc).isoformat()
    recorded = datetime.fromisoformat(value["source"]["recorded_since"].replace("Z", "+00:00"))
    recorded = recorded.astimezone(timezone.utc).isoformat()
    with closing(_database(directory)) as db:
        db.execute("BEGIN IMMEDIATE")
        folder, label = _resolve_library(db, value, physical)
        identity = (folder, *physical, value["day"])
        previous = db.execute("SELECT revision,counts_digest,digest FROM snapshots WHERE "
                              "knowledge_base_id=? AND environment=? AND store_id=? AND root_key=? AND day=?",
                              identity).fetchone()
        if previous and previous[0] == revision and previous[1] != counted:
            raise CollectorError("USAGE_SNAPSHOT_CONFLICT", "This source revision already has different day counts")
        applied = not previous or (revision >= previous[0] and digest != previous[2])
        if applied:
            body = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            db.execute("""INSERT INTO snapshots VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(knowledge_base_id,environment,store_id,root_key,day) DO UPDATE SET
                revision=excluded.revision,counts_digest=excluded.counts_digest,digest=excluded.digest,
                body=excluded.body,received_at=excluded.received_at""", (*identity, revision, counted, digest, body, received))
        elif previous and previous[0] == revision:
            db.execute("UPDATE snapshots SET received_at=? WHERE knowledge_base_id=? AND environment=? "
                       "AND store_id=? AND root_key=? AND day=?", (received, *identity))
        # Source health is metadata. A delayed old day cannot reset a newer
        # source identity or clear an already reported collection gap.
        db.execute("""INSERT INTO sources VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(knowledge_base_id,environment,store_id,root_key) DO UPDATE SET
            revision=MAX(sources.revision,excluded.revision),
            name=CASE WHEN excluded.revision>=sources.revision THEN excluded.name ELSE sources.name END,
            recorded_since=MIN(sources.recorded_since,excluded.recorded_since),
            citations=CASE WHEN sources.citations='observed' OR excluded.citations='observed'
                          THEN 'observed' ELSE 'unobserved' END,
            incomplete=MAX(sources.incomplete,excluded.incomplete),received_at=excluded.received_at""",
            (*identity[:4], revision, label, recorded,
             value["coverage"]["citations"], int(value["coverage"]["incomplete"]), received))
        db.commit()
    return {"status": "ok", "knowledge_base_id": value["knowledge_base_id"], "environment": identity[1],
            "source": {"store_id": identity[2], "root_key": identity[3], "revision": revision},
            "day": identity[4], "digest": digest, "applied": applied,
            "stored_revision": max(revision, previous[0]) if previous else revision}


def _query(query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {"days", "start", "end", "knowledge_base_id", "environment"} or any(
            len(v) != 1 for v in values.values()):
        raise CollectorError("INVALID_USAGE_REQUEST", "Unsupported dashboard filters")
    if "start" in values or "end" in values:
        try:
            start = date.fromisoformat(values["start"][0])
            end = date.fromisoformat(values["end"][0])
            if ("days" in values or start.isoformat() != values["start"][0] or end.isoformat() != values["end"][0]
                    or start.year < 1970 or end == date.max or not 0 <= (end - start).days < 366):
                raise ValueError
        except (KeyError, ValueError) as error:
            raise CollectorError("INVALID_USAGE_REQUEST", "Choose a date range of 1 to 366 days") from error
    else:
        days = values.get("days", ["7"])[0]
        if days not in ("1", "7", "30", "90"):
            raise CollectorError("INVALID_USAGE_REQUEST", "Choose 1, 7, 30 or 90 days")
        end = datetime.now(DAY_ZONE).date()
        start = end - timedelta(days=int(days) - 1)
    knowledge = values.get("knowledge_base_id", [""])[0]
    environment = values.get("environment", ["production"])[0]
    if len(knowledge) > 160 or len(environment) > 32 or any(
            unicodedata.category(char) == "Cc" for char in knowledge + environment):
        raise CollectorError("INVALID_USAGE_REQUEST", "Invalid dashboard filter")
    return start, end, knowledge, environment


def _selection(knowledge, environment):
    conditions, args = [], []
    if knowledge:
        conditions.append("knowledge_base_id=?")
        args.append(knowledge)
    if environment != "all":
        conditions.append("environment=?")
        args.append(environment)
    return (" AND ".join(conditions) or "1=1"), args


def _catalog(db):
    rows = db.execute("""SELECT knowledge_base_id, environment, name, MAX(received_at)
        FROM (SELECT knowledge_base_id, environment, name, received_at FROM sources
              UNION ALL
              SELECT knowledge_base_id, environment, name, received_at FROM feedback_events)
        GROUP BY knowledge_base_id, environment ORDER BY name, knowledge_base_id""")
    return [{"knowledge_base_id": row[0], "environment": row[1], "name": row[2], "last_received_at": row[3]}
            for row in rows]


def _aggregate(rows, start, days):
    """Stream one snapshot at a time, retaining just counters and per-card totals."""
    daily = {(start + timedelta(days=i)).isoformat(): {"date": (start + timedelta(days=i)).isoformat(),
              **dict.fromkeys(METRICS, 0)} for i in range(days)}
    totals, cards = dict.fromkeys(METRICS, 0), {}
    for value, _ in rows:
        for metric in METRICS:
            count = value["totals"][metric]
            totals[metric] += count
            daily[value["day"]][metric] += count
        for card in value["cards"]:
            key = (value["knowledge_base_id"], value["environment"], card["card_id"])
            current = cards.setdefault(key, {"knowledge_base_id": key[0], "environment": key[1],
                "card_id": key[2], "title": card["title"], "knowledge_base_name": value["knowledge_base_name"],
                "reads": 0, "citations": 0})
            current["reads"] += card["reads"]
            current["citations"] += card["citations"]
    return list(daily.values()), totals, cards


def _summary(directory, query):
    start, end, knowledge, environment = _query(query)
    selection, args = _selection(knowledge, environment)
    with closing(_database(directory)) as db:
        db.execute("BEGIN")
        window = (*args, start.isoformat(), end.isoformat())
        rows = _snapshot_rows(db, selection + " AND day BETWEEN ? AND ?", window)
        daily, totals, cards = _aggregate(rows, start, (end - start).days + 1)
        source_rows = db.execute("SELECT knowledge_base_id,environment,store_id,root_key,revision,name,"
                                 "recorded_since,citations,incomplete,received_at FROM sources WHERE "
                                 + selection + """ AND EXISTS (
                                   SELECT 1 FROM snapshots s WHERE s.knowledge_base_id=sources.knowledge_base_id
                                   AND s.environment=sources.environment AND s.store_id=sources.store_id
                                   AND s.root_key=sources.root_key AND s.day BETWEEN ? AND ?)
                                 ORDER BY received_at DESC""", window).fetchall()
        catalog = _catalog(db)
    sources = [{"knowledge_base_id": row[0], "environment": row[1], "store_id": row[2], "root_key": row[3],
                "revision": row[4], "knowledge_base_name": row[5], "recorded_since": row[6],
                "coverage": {"citations": row[7], "incomplete": bool(row[8])}, "last_received_at": row[9]}
               for row in source_rows]
    observed = any(source["coverage"]["citations"] == "observed" for source in sources)
    unobserved = any(source["coverage"]["citations"] == "unobserved" for source in sources)
    citation_coverage = "partial" if observed and unobserved else "observed" if observed else "unobserved"
    incomplete = any(source["coverage"]["incomplete"] for source in sources)
    if not observed:
        for day in daily:
            day["citations"] = None
    rankings = {metric: sorted((card for card in cards.values() if card[metric]),
                               key=lambda card: (-card[metric], card["knowledge_base_id"], card["card_id"]))[:10]
                for metric in ("reads", "citations")}
    return {"schema_version": "1.0", "state": "partial" if incomplete or citation_coverage == "partial"
            else "ready" if sources else "not_recorded",
            "timezone": "+08:00", "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
            "totals": totals, "daily": daily, "rankings": rankings, "sources": sources,
            "coverage": {"citations": citation_coverage, "incomplete": incomplete},
            "last_received_at": sources[0]["last_received_at"] if sources else None,
            "knowledge_bases": catalog}


def _csv_field(value):
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def _csv_export(directory, query):
    start, end, knowledge, environment = _query(query)
    selection, args = _selection(knowledge, environment)
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("知识库ID", "知识库", "环境", "统计源", "日期", "检索", "空检索", "读取", "引用", "引用观测", "已知缺口", "接收时间"))
    with closing(_database(directory)) as db:
        rows = _snapshot_rows(db, selection + " AND day BETWEEN ? AND ?",
                              (*args, start.isoformat(), end.isoformat()),
                              "ORDER BY day,knowledge_base_id,store_id,root_key")
        for value, received in rows:
            writer.writerow([_csv_field(item) for item in (value["knowledge_base_id"], value["knowledge_base_name"],
                value["environment"], value["source"]["store_id"] + ":" + value["source"]["root_key"], value["day"],
                *(value["totals"][metric] for metric in METRICS), value["coverage"]["citations"],
                value["coverage"]["incomplete"], received)])
    return "\ufeff" + stream.getvalue()


def _feedback_view(directory, query, *, export):
    start, end, knowledge, environment = _query(query)
    selection, args = _selection(knowledge, environment)
    selection += " AND occurred_at>=? AND occurred_at<?"
    epoch = date(1970, 1, 1)
    start_ms = (start - epoch).days * 86400000 - 8 * 3600000
    args.extend([start_ms, start_ms + ((end - start).days + 1) * 86400000])
    with closing(_database(directory)) as db:
        if export:
            stream = io.StringIO(newline="")
            feedback.write_csv(db, stream, _csv_field, DAY_ZONE, selection, args)
            return "\ufeff" + stream.getvalue()
        return {**feedback.summary(db, selection, args), "knowledge_bases": _catalog(db),
                "window": {"start_date": start.isoformat(), "end_date": end.isoformat()}}


class CollectorServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    mirror = None

    def server_close(self):
        super().server_close()
        if self.mirror:
            self.mirror.close()


def _dashboard_origin(value):
    """One explicit origin for browser access, independent of the bind address."""
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(
            r"https?://[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]{1,5})?/?", value):
        raise CollectorError("COLLECTOR_ARGUMENTS_INVALID", "Expected an HTTP(S) origin without path or credentials")
    try:
        url = urlsplit(value)
        port = url.port
        if port == 0 or url.hostname == "0.0.0.0":
            raise ValueError
    except ValueError as error:
        raise CollectorError("COLLECTOR_ARGUMENTS_INVALID", "Invalid dashboard host or port") from error
    standard = 443 if url.scheme == "https" else 80
    authority = url.hostname + (f":{port}" if port and port != standard else "")
    return authority, f"{url.scheme}://{authority}"


def create_server(data_dir, host="127.0.0.1", port=58980, *, dashboard_origin=None):
    """Serving writes on a LAN interface alone never opts the dashboard into LAN access."""
    dashboard = _dashboard_origin(dashboard_origin)
    initialize(data_dir)
    directory = _safe_directory(data_dir)
    token = _configuration(directory)["ingest_token"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "KnowledgeUsage/1.0"

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *_args):
            # Headers, payloads and token-bearing requests are never logged.
            pass

        def _respond(self, code, value, content_type="application/json; charset=utf-8", *, nonce=None):
            if content_type.startswith("application/json"):
                value = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            data = value.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if nonce:
                self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; "
                                 "script-src 'nonce-" + nonce + "'; style-src 'nonce-" + nonce + "'; "
                                 "img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(data)

        def _error(self, code, name, message):
            self._respond(code, {"status": "error", "code": name, "message": message})

        def _origin_allowed(self):
            origins = self.headers.get_all("Origin", [])
            if not origins:
                return True
            host = self.headers.get("Host", "").lower()
            return origins == ["http://" + host] or bool(
                dashboard and host == dashboard[0] and origins == [dashboard[1]])

        def _allow_read(self):
            hosts = self.headers.get_all("Host", [])
            host = hosts[0].lower() if len(hosts) == 1 else ""
            port = self.server.server_address[1]
            suffix = "" if port == 80 else f":{port}"
            local = (ipaddress.ip_address(self.client_address[0]).is_loopback
                     and host in {name + suffix for name in ("localhost", "127.0.0.1", "[::1]")})
            # Never use X-Forwarded-* headers to authorize browser access.
            if local and self._origin_allowed():
                return True
            if dashboard and host == dashboard[0] and self.headers.get_all("Origin", []) in ([], [dashboard[1]]):
                return True
            self._error(403, "COLLECTOR_ORIGIN_REJECTED", "Use the configured dashboard address")
            return False

        def do_GET(self):
            if not self._allow_read():
                return
            request = urlsplit(self.path)
            try:
                if request.path == "/":
                    nonce = secrets.token_urlsafe(18)
                    self._respond(200, DASHBOARD.replace("__NONCE__", nonce), "text/html; charset=utf-8", nonce=nonce)
                elif request.path == "/api/summary":
                    self._respond(200, _summary(directory, request.query))
                elif request.path == "/api/export.csv":
                    self._respond(200, _csv_export(directory, request.query), "text/csv; charset=utf-8")
                elif request.path == "/api/feedback":
                    value = _feedback_view(directory, request.query, export=False)
                    self._respond(200, {**value, "csv_pending": self.server.mirror.pending})
                elif request.path == "/api/feedback.csv":
                    self._respond(200, _feedback_view(directory, request.query, export=True), "text/csv; charset=utf-8")
                elif request.path == "/health":
                    self._respond(200, {"status": "ok"})
                else:
                    self._error(404, "NOT_FOUND", "This resource is not available")
            except CollectorError as error:
                self._error(400, error.code, error.message)
            except (sqlite3.Error, OSError, ValueError):
                self._error(503, "COLLECTOR_UNAVAILABLE", "Local statistics are temporarily unavailable")

        def do_POST(self):
            is_feedback = self.path == "/api/feedback"
            is_check = self.path == "/api/check"
            if self.path != "/api/ingest" and not is_feedback and not is_check:
                self._error(404, "NOT_FOUND", "This resource is not available")
                return
            if not self._origin_allowed():
                self._error(403, "COLLECTOR_ORIGIN_REJECTED", "Cross-origin uploads are not accepted")
                return
            supplied = self.headers.get("Authorization", "")
            if not secrets.compare_digest(supplied.encode("utf-8"), ("Bearer " + token).encode("utf-8")):
                self._error(401, "COLLECTOR_UNAUTHORIZED", "A valid upload token is required")
                return
            invalid = "INVALID_USAGE_REQUEST" if is_check else (
                "INVALID_FEEDBACK" if is_feedback else "INVALID_USAGE_SNAPSHOT")
            try:
                if (self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1
                        or not re.fullmatch("[0-9]{1,16}", self.headers["Content-Length"])):
                    self._error(400, invalid, "A bounded Content-Length is required")
                    return
                size = int(self.headers["Content-Length"])
                if is_check and size > 1024:
                    self._error(413, invalid, "Expected an empty object")
                    return
                if is_feedback and size > 64 * 1024:
                    self._error(413, "FEEDBACK_TOO_LARGE", "Feedback exceeds the 64 KiB limit")
                    return
                if size > MAX_BODY:
                    self._error(413, "USAGE_SNAPSHOT_TOO_LARGE", "Upload exceeds the 16 MiB limit")
                    return
                if size <= 0 or self.headers.get_content_type() != "application/json":
                    self._error(400, invalid, "Expected a JSON payload")
                    return
                raw = self.rfile.read(size)
                if len(raw) != size:
                    self._error(400, invalid, "Upload body is incomplete")
                    return
                def unique(pairs):
                    value = {}
                    for key, item in pairs:
                        if key in value:
                            raise ValueError("Duplicate field")
                        value[key] = item
                    return value
                payload = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
                if is_check:
                    if payload != {}:
                        self._error(400, invalid, "Expected an empty object")
                        return
                    self._respond(200, {"status": "ok"})
                elif is_feedback:
                    with closing(_database(directory)) as db:
                        ack, inserted = feedback.ingest(db, payload)
                    if inserted:
                        self.server.mirror.request()
                    self._respond(200, ack)
                else:
                    self._respond(200, _ingest(directory, payload))
            except CollectorError as error:
                conflict = error.code in ("USAGE_SNAPSHOT_CONFLICT", "FEEDBACK_CONFLICT")
                self._error(409 if conflict else 400, error.code, error.message)
            except (ValueError, UnicodeError, RecursionError):
                self._error(400, invalid, "Upload is not valid JSON")
            except (sqlite3.Error, OSError):
                self._error(503, "COLLECTOR_UNAVAILABLE", "Upload could not be committed; retry it later")

    server = CollectorServer((host, port), Handler)
    try:
        server.mirror = feedback.CsvMirror(directory, _database, _csv_field, DAY_ZONE)
    except Exception:
        server.server_close()
        raise
    return server


DASHBOARD = (Path(__file__).parent / "web" / "index.html").read_text(encoding="utf-8")
