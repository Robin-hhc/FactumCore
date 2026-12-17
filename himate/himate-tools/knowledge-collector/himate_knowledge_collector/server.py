"""Authenticated LAN ingest and a local-only team usage dashboard."""

from contextlib import closing
import csv
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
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
        db.executescript(feedback.SCHEMA)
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


def _ingest(directory, payload):
    value = validate_snapshot(payload)
    identity = (value["knowledge_base_id"], value["environment"], value["source"]["store_id"],
                value["source"]["root_key"], value["day"])
    revision = value["source"]["revision"]
    digest, counted = snapshot_digest(value), counts_digest(value)
    received = datetime.now(timezone.utc).isoformat()
    recorded = datetime.fromisoformat(value["source"]["recorded_since"].replace("Z", "+00:00"))
    recorded = recorded.astimezone(timezone.utc).isoformat()
    with closing(_database(directory)) as db:
        db.execute("BEGIN IMMEDIATE")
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
            (*identity[:4], revision, value["knowledge_base_name"], recorded,
             value["coverage"]["citations"], int(value["coverage"]["incomplete"]), received))
        db.commit()
    return {"status": "ok", "knowledge_base_id": identity[0], "environment": identity[1],
            "source": {"store_id": identity[2], "root_key": identity[3], "revision": revision},
            "day": identity[4], "digest": digest, "applied": applied,
            "stored_revision": max(revision, previous[0]) if previous else revision}


def _query(query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {"days", "knowledge_base_id", "environment"} or any(len(v) != 1 for v in values.values()):
        raise CollectorError("INVALID_USAGE_REQUEST", "Unsupported dashboard filters")
    days = values.get("days", ["7"])[0]
    if days not in ("1", "7", "30", "90"):
        raise CollectorError("INVALID_USAGE_REQUEST", "Choose 1, 7, 30 or 90 days")
    knowledge = values.get("knowledge_base_id", [""])[0]
    environment = values.get("environment", ["production"])[0]
    if len(knowledge) > 160 or len(environment) > 32 or any(
            unicodedata.category(char) == "Cc" for char in knowledge + environment):
        raise CollectorError("INVALID_USAGE_REQUEST", "Invalid dashboard filter")
    return int(days), knowledge, environment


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
              SELECT knowledge_base_id, environment, name, received_at FROM feedback WHERE occurred_at IS NOT NULL)
        GROUP BY knowledge_base_id, environment ORDER BY name, knowledge_base_id""")
    return [{"knowledge_base_id": row[0], "environment": row[1], "name": row[2], "last_received_at": row[3]}
            for row in rows]


def _summary(directory, query):
    days, knowledge, environment = _query(query)
    end = datetime.now(DAY_ZONE).date()
    start = end - timedelta(days=days - 1)
    selection, args = _selection(knowledge, environment)
    with closing(_database(directory)) as db:
        selected = db.execute("SELECT body FROM snapshots WHERE " + selection + " AND day BETWEEN ? AND ?",
                              (*args, start.isoformat(), end.isoformat())).fetchall()
        source_rows = db.execute("SELECT knowledge_base_id,environment,store_id,root_key,revision,name,"
                                 "recorded_since,citations,incomplete,received_at FROM sources WHERE "
                                 + selection + " ORDER BY received_at DESC", args).fetchall()
        catalog = _catalog(db)
    sources = [{"knowledge_base_id": row[0], "environment": row[1], "store_id": row[2], "root_key": row[3],
                "revision": row[4], "knowledge_base_name": row[5], "recorded_since": row[6],
                "coverage": {"citations": row[7], "incomplete": bool(row[8])}, "last_received_at": row[9]}
               for row in source_rows]
    daily = {(start + timedelta(days=i)).isoformat(): {"date": (start + timedelta(days=i)).isoformat(),
              **dict.fromkeys(METRICS, 0)} for i in range(days)}
    totals, cards = dict.fromkeys(METRICS, 0), {}
    for (body,) in selected:
        value = json.loads(body)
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
    observed = any(source["coverage"]["citations"] == "observed" for source in sources)
    unobserved = any(source["coverage"]["citations"] == "unobserved" for source in sources)
    citation_coverage = "partial" if observed and unobserved else "observed" if observed else "unobserved"
    incomplete = any(source["coverage"]["incomplete"] for source in sources)
    if not observed:
        for day in daily.values():
            day["citations"] = None
    rankings = {metric: sorted((card for card in cards.values() if card[metric]),
                               key=lambda card: (-card[metric], card["knowledge_base_id"], card["card_id"]))[:10]
                for metric in ("reads", "citations")}
    return {"schema_version": "1.0", "state": "partial" if incomplete or citation_coverage == "partial"
            else "ready" if sources else "not_recorded",
            "timezone": "+08:00", "window": {"start_date": start.isoformat(), "end_date": end.isoformat()},
            "totals": totals, "daily": list(daily.values()), "rankings": rankings, "sources": sources,
            "coverage": {"citations": citation_coverage, "incomplete": incomplete},
            "last_received_at": sources[0]["last_received_at"] if sources else None,
            "knowledge_bases": catalog}


def _csv_field(value):
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def _csv_export(directory, query):
    days, knowledge, environment = _query(query)
    end = datetime.now(DAY_ZONE).date()
    start = end - timedelta(days=days - 1)
    selection, args = _selection(knowledge, environment)
    with closing(_database(directory)) as db:
        rows = db.execute("SELECT body,received_at FROM snapshots WHERE " + selection + " AND day BETWEEN ? AND ? "
                          "ORDER BY day,knowledge_base_id,store_id,root_key", (*args, start.isoformat(), end.isoformat())).fetchall()
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("知识库ID", "知识库", "环境", "统计源", "日期", "检索", "空检索", "读取", "引用", "引用观测", "已知缺口", "接收时间"))
    for body, received in rows:
        value = json.loads(body)
        writer.writerow([_csv_field(item) for item in (value["knowledge_base_id"], value["knowledge_base_name"],
            value["environment"], value["source"]["store_id"] + ":" + value["source"]["root_key"], value["day"],
            *(value["totals"][metric] for metric in METRICS), value["coverage"]["citations"],
            value["coverage"]["incomplete"], received)])
    return "\ufeff" + stream.getvalue()


def _feedback_view(directory, query, *, export):
    days, knowledge, environment = _query(query)
    today = datetime.now(DAY_ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    start, end = today - timedelta(days=days - 1), today + timedelta(days=1)
    selection, args = _selection(knowledge, environment)
    selection += " AND occurred_at>=? AND occurred_at<?"
    args.extend([int(start.timestamp()) * 1000, int(end.timestamp()) * 1000])
    with closing(_database(directory)) as db:
        if export:
            stream = io.StringIO(newline="")
            feedback.write_csv(db, stream, _csv_field, DAY_ZONE, selection, args)
            return "\ufeff" + stream.getvalue()
        return {**feedback.summary(db, selection, args), "knowledge_bases": _catalog(db),
                "window": {"start_date": start.date().isoformat(), "end_date": today.date().isoformat()}}


class CollectorServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    mirror = None

    def server_close(self):
        super().server_close()
        if self.mirror:
            self.mirror.close()


def create_server(data_dir, host="127.0.0.1", port=58980):
    """Create, but do not start, the receiver. Dashboard reads stay local."""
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
            origin = self.headers.get("Origin")
            return not origin or origin == "http://" + self.headers.get("Host", "")

        def _local_read(self):
            try:
                local = ipaddress.ip_address(self.client_address[0]).is_loopback
                requested = urlsplit("//" + self.headers.get("Host", ""))
                host = requested.hostname
                port = requested.port or 80
                trusted = host in ("localhost", "127.0.0.1", "::1") and port == self.server.server_address[1]
            except ValueError:
                local = trusted = False
            if not local or not trusted or not self._origin_allowed():
                self._error(403, "COLLECTOR_LOCAL_ONLY", "The statistics dashboard is only available on this computer")
                return False
            return True

        def do_GET(self):
            if not self._local_read():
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
            if self.path != "/api/ingest" and not is_feedback:
                self._error(404, "NOT_FOUND", "This resource is not available")
                return
            if not self._origin_allowed():
                self._error(403, "COLLECTOR_ORIGIN_REJECTED", "Cross-origin uploads are not accepted")
                return
            supplied = self.headers.get("Authorization", "")
            if not secrets.compare_digest(supplied.encode("utf-8"), ("Bearer " + token).encode("utf-8")):
                self._error(401, "COLLECTOR_UNAUTHORIZED", "A valid upload token is required")
                return
            invalid = "INVALID_FEEDBACK" if is_feedback else "INVALID_USAGE_SNAPSHOT"
            try:
                if self.headers.get("Transfer-Encoding") or not self.headers.get("Content-Length", "").isdigit():
                    self._error(400, invalid, "A bounded Content-Length is required")
                    return
                size = int(self.headers["Content-Length"])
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
                if is_feedback:
                    with closing(_database(directory)) as db:
                        ack = feedback.ingest(db, payload)
                    if ack["status"] == "accepted":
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
