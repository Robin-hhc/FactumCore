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

from .protocol import NodeError
from .usage_collection_protocol import MAX_BODY, METRICS, counts_digest, snapshot_digest, validate_snapshot


DAY_ZONE = timezone(timedelta(hours=8))
KEYS = ("knowledge_base_id", "environment", "store_id", "root_key", "day")


def _safe_directory(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise NodeError("USAGE_COLLECTOR_INVALID", "Collector data directory must be absolute")
    if os.name == "nt":
        import ctypes
        if path.anchor.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) == 4:
            raise NodeError("USAGE_COLLECTOR_INVALID", "Collector storage needs a local disk")
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and getattr(part.lstat(), "st_file_attributes", 0) & 0x400):
            raise NodeError("USAGE_COLLECTOR_INVALID", "Collector storage cannot contain linked paths")
        if part.exists() and not part.is_dir():
            raise NodeError("USAGE_COLLECTOR_INVALID", "Collector storage needs an ordinary directory")
    for name in ("config.json", "collection.sqlite", "collection.sqlite-wal", "collection.sqlite-shm"):
        child = path / name
        if child.is_symlink() or (child.exists() and (not child.is_file()
                or getattr(child.lstat(), "st_file_attributes", 0) & 0x400)):
            raise NodeError("USAGE_COLLECTOR_INVALID", "Collector files must be ordinary local files")
    return path


def _configuration(directory):
    try:
        config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
        token = config["ingest_token"]
        if config.get("schema_version") != "1.0" or not isinstance(token, str) or len(token) < 32:
            raise ValueError("Invalid collector config")
        return config
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise NodeError("USAGE_COLLECTOR_INVALID", "Collector configuration is unavailable or invalid") from error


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
            raise NodeError("USAGE_SNAPSHOT_CONFLICT", "This source revision already has different day counts")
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
        raise NodeError("INVALID_USAGE_REQUEST", "Unsupported dashboard filters")
    days = values.get("days", ["7"])[0]
    if days not in ("1", "7", "30", "90"):
        raise NodeError("INVALID_USAGE_REQUEST", "Choose 1, 7, 30 or 90 days")
    knowledge = values.get("knowledge_base_id", [""])[0]
    environment = values.get("environment", ["production"])[0]
    if len(knowledge) > 160 or len(environment) > 32 or any(
            unicodedata.category(char) == "Cc" for char in knowledge + environment):
        raise NodeError("INVALID_USAGE_REQUEST", "Invalid dashboard filter")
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
        catalog = db.execute("SELECT knowledge_base_id,environment,name,MAX(received_at) FROM sources "
                             "GROUP BY knowledge_base_id,environment ORDER BY name,knowledge_base_id").fetchall()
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
            "knowledge_bases": [{"knowledge_base_id": row[0], "environment": row[1],
                                 "name": row[2], "last_received_at": row[3]} for row in catalog]}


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


class CollectorServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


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
                elif request.path == "/health":
                    self._respond(200, {"status": "ok"})
                else:
                    self._error(404, "NOT_FOUND", "This resource is not available")
            except NodeError as error:
                self._error(400, error.code, error.message)
            except (sqlite3.Error, OSError, ValueError):
                self._error(503, "COLLECTOR_UNAVAILABLE", "Local statistics are temporarily unavailable")

        def do_POST(self):
            if self.path != "/api/ingest":
                self._error(404, "NOT_FOUND", "This resource is not available")
                return
            if not self._origin_allowed():
                self._error(403, "COLLECTOR_ORIGIN_REJECTED", "Cross-origin uploads are not accepted")
                return
            supplied = self.headers.get("Authorization", "")
            if not secrets.compare_digest(supplied.encode("utf-8"), ("Bearer " + token).encode("utf-8")):
                self._error(401, "COLLECTOR_UNAUTHORIZED", "A valid upload token is required")
                return
            try:
                if self.headers.get("Transfer-Encoding") or not self.headers.get("Content-Length", "").isdigit():
                    self._error(400, "INVALID_USAGE_SNAPSHOT", "A bounded Content-Length is required")
                    return
                size = int(self.headers["Content-Length"])
                if size > MAX_BODY:
                    self._error(413, "USAGE_SNAPSHOT_TOO_LARGE", "Upload exceeds the 16 MiB limit")
                    return
                if size <= 0 or self.headers.get_content_type() != "application/json":
                    self._error(400, "INVALID_USAGE_SNAPSHOT", "Expected a JSON snapshot")
                    return
                raw = self.rfile.read(size)
                if len(raw) != size:
                    self._error(400, "INVALID_USAGE_SNAPSHOT", "Upload body is incomplete")
                    return
                def unique(pairs):
                    value = {}
                    for key, item in pairs:
                        if key in value:
                            raise ValueError("Duplicate field")
                        value[key] = item
                    return value
                payload = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
                self._respond(200, _ingest(directory, payload))
            except NodeError as error:
                self._error(409 if error.code == "USAGE_SNAPSHOT_CONFLICT" else 400, error.code, error.message)
            except (ValueError, UnicodeError, RecursionError):
                self._error(400, "INVALID_USAGE_SNAPSHOT", "Upload is not a valid JSON snapshot")
            except (sqlite3.Error, OSError):
                self._error(503, "COLLECTOR_UNAVAILABLE", "Upload could not be committed; retry it later")

    return CollectorServer((host, port), Handler)


DASHBOARD = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Knowledge · 团队使用统计</title><style nonce="__NONCE__">
:root{color-scheme:light;--bg:#f5f7fa;--surface:#fff;--ink:#182333;--muted:#697687;--line:#e4e9f0;--blue:#3c74da;--teal:#199b8d;--amber:#c58a37;--violet:#8b68c7}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}button,select,a{font:inherit}main{max-width:1340px;margin:auto;padding:36px 40px 60px}header{display:flex;align-items:center;justify-content:space-between;gap:24px;margin-bottom:28px}.brand{font-size:12px;letter-spacing:.14em;color:var(--muted);font-weight:600}h1{font-size:27px;line-height:1.3;letter-spacing:-.03em;margin:7px 0 8px;font-weight:650}.subtitle{margin:0;color:var(--muted)}.live{color:var(--teal);font-size:12px;white-space:nowrap}.live:before{content:'●';font-size:8px;margin-right:7px}.toolbar{display:flex;flex-wrap:wrap;gap:12px;align-items:end;margin-bottom:24px}.field{display:grid;gap:6px;color:var(--muted);font-size:12px}.field:first-child{min-width:230px}select,button,.export{min-height:38px;padding:8px 13px;border:1px solid var(--line);border-radius:8px;background:var(--surface);color:var(--ink)}select{min-width:126px}.spacer{flex:1}button{cursor:pointer}button:hover,.export:hover{border-color:#b8c8df;background:#f8faff}.export{text-decoration:none;display:inline-flex;align-items:center;gap:7px}.note{border:1px solid var(--line);background:#fff;border-radius:9px;padding:12px 16px;color:var(--muted);margin-bottom:20px}.note.warn{background:#fffaf1;border-color:#eadbbf;color:#80612f}.note.error{background:#fff6f5;border-color:#efd2d0;color:#a64d44}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:20px}.metric,.panel{border:1px solid var(--line);background:var(--surface);border-radius:12px}.metric{padding:20px 22px}.metric .label{color:var(--muted);font-size:13px;display:flex;align-items:center;gap:8px}.dot{display:inline-block;width:7px;height:7px;border-radius:50%;flex:none}.metric .number{font-size:33px;font-weight:650;letter-spacing:-.04em;margin:8px 0 0;font-variant-numeric:tabular-nums}.metric small{font-size:11px;color:var(--muted)}.panel{padding:22px 24px;margin-bottom:20px}.panel h2{font-size:15px;margin:0;font-weight:600}.panel-head{display:flex;justify-content:space-between;align-items:center;gap:15px;margin-bottom:20px}.panel-head p{color:var(--muted);font-size:12px;margin:0}.legend{display:flex;flex-wrap:wrap;gap:18px;color:var(--muted);font-size:12px}.legend span{display:inline-flex;align-items:center;gap:6px}.chart-wrap{height:280px;position:relative}canvas{display:block;width:100%;height:100%}.chart-tooltip{position:absolute;pointer-events:none;z-index:2;background:var(--ink);color:white;padding:9px 12px;border-radius:8px;font-size:12px;box-shadow:0 4px 20px #18233320}.rankings{display:grid;grid-template-columns:1fr 1fr;gap:20px}.rankings .panel{min-width:0}.ranking{list-style:none;padding:0;margin:0}.rank-row{display:grid;grid-template-columns:24px minmax(0,1fr) auto;gap:10px;padding:13px 0;border-bottom:1px solid #f0f3f7;align-items:start}.rank-row:last-child{border:0}.rank-num{font-size:12px;color:#8996a5;font-variant-numeric:tabular-nums}.rank-label{overflow:hidden}.rank-title{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13px}.rank-meta{font-size:11px;color:var(--muted);margin-top:2px}.rank-count{font-weight:600;font-variant-numeric:tabular-nums}.empty{color:var(--muted);text-align:center;padding:42px 16px;font-size:13px}table{width:100%;border-collapse:collapse;text-align:left;font-size:12px}th{color:var(--muted);font-weight:500;padding:0 10px 12px;border-bottom:1px solid var(--line)}td{padding:13px 10px;border-bottom:1px solid #f0f3f7}th:first-child,td:first-child{padding-left:0}tr:last-child td{border-bottom:0}.badge{display:inline-block;border-radius:5px;padding:2px 7px;background:#edf8f5;color:#237d6d;font-size:11px}.badge.warn{background:#fcf3e3;color:#a27429}.source-id{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;color:var(--muted);font-size:11px}.foot{margin-top:20px;font-size:12px;color:var(--muted);display:flex;justify-content:space-between;gap:12px}.table-scroll{overflow-x:auto}@media(max-width:800px){main{padding:24px 18px}.metrics{grid-template-columns:repeat(2,1fr)}.rankings{grid-template-columns:1fr}header{align-items:start}.panel{padding:18px}.legend{gap:10px}.panel-head{align-items:start;flex-direction:column}}
</style></head><body><main>
<header><div><div class="brand">KNOWLEDGE / TEAM ANALYTICS</div><h1>知识被使用的每一天</h1><p class="subtitle">汇总各知识库的检索、阅读与引用情况</p></div><span class="live" id="connection">本机接收端</span></header>
<div class="toolbar"><label class="field">知识库<select id="knowledge"><option value="">全部知识库</option></select></label><label class="field">环境<select id="environment"><option value="production">正式环境</option><option value="test">测试环境</option><option value="all">全部环境</option></select></label><label class="field">时间范围<select id="days"><option value="7">近 7 天</option><option value="30">近 30 天</option><option value="90">近 90 天</option></select></label><div class="spacer"></div><button id="refresh" type="button">刷新数据</button><a class="export" id="export" href="/api/export.csv" download="knowledge-usage.csv">↓ 导出 CSV</a></div>
<div class="note" id="notice" role="status">正在读取已接收的数据…</div><section class="metrics" id="metrics"></section>
<section class="panel"><div class="panel-head"><div><h2>每日使用趋势</h2><p id="window">按北京时间自然日统计</p></div><div class="legend" id="legend"></div></div><div class="chart-wrap" id="chartWrap"><canvas id="chart" aria-label="每日检索、空检索、读取与引用趋势"></canvas><div class="chart-tooltip" id="tooltip" hidden></div></div></section>
<div class="rankings"><section class="panel"><div class="panel-head"><h2>热门读取卡</h2><p>按实际工具读取次数</p></div><ol class="ranking" id="reads"></ol></section><section class="panel"><div class="panel-head"><h2>热门引用卡</h2><p>按完成回答中的引用次数</p></div><ol class="ranking" id="citations"></ol></section></div>
<section class="panel"><div class="panel-head"><h2>统计来源</h2><p id="sourceCount">0 个来源</p></div><div class="table-scroll"><table><thead><tr><th>知识库</th><th>统计源</th><th>环境</th><th>最后接收时间</th><th>采集状态</th></tr></thead><tbody id="sources"></tbody></table></div><div class="empty" id="noSources" hidden>尚未收到数据。配置用户端的接收地址和上传凭据后，每日任务会自动上报。</div></section>
<footer class="foot"><span>仅汇总已收到的数据，离线来源将在后续上报时补齐。</span><span id="updated">—</span></footer>
</main><script nonce="__NONCE__">
(() => {'use strict';
const $=id=>document.getElementById(id), fmt=n=>new Intl.NumberFormat('zh-CN').format(n), metrics=[['searches','检索次数','#3c74da'],['empty_searches','空检索次数','#c58a37'],['reads','知识卡读取','#199b8d'],['citations','知识卡引用','#8b68c7']];
let current=null, requestId=0, busy=false;
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e}
function dot(color){const e=node('i',undefined,'dot');e.style.background=color;return e}
function time(value){return value?new Date(value).toLocaleString('zh-CN',{hour12:false}):'尚未收到'}
function parameters(){return new URLSearchParams({days:$('days').value,knowledge_base_id:$('knowledge').value,environment:$('environment').value})}
function rankings(id,rows){const target=$(id);target.replaceChildren();if(!rows.length){target.append(node('li',id==='citations'&&current.coverage.citations==='unobserved'?'尚未观测到引用数据':'当前范围内暂无记录','empty'));return}rows.forEach((card,i)=>{const row=node('li',undefined,'rank-row'),label=node('div',undefined,'rank-label'),title=node('div',card.title,'rank-title');title.title=card.title;label.append(title,node('div',card.knowledge_base_name+' · '+card.card_id,'rank-meta'));row.append(node('span',String(i+1).padStart(2,'0'),'rank-num'),label,node('span',fmt(card[id]),'rank-count'));target.append(row)})}
function paint(){if(!current)return;const canvas=$('chart'),rect=canvas.getBoundingClientRect(),dpr=window.devicePixelRatio||1,w=rect.width,h=rect.height;canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);const c=canvas.getContext('2d');c.scale(dpr,dpr);const pad={left:46,right:14,top:12,bottom:30},cw=w-pad.left-pad.right,ch=h-pad.top-pad.bottom,rows=current.daily;const max=Math.max(4,...rows.flatMap(r=>metrics.map(([key])=>Number(r[key])||0))),step=Math.pow(10,Math.floor(Math.log10(max))),top=Math.ceil(max/step)*step;c.font='11px -apple-system,BlinkMacSystemFont,Segoe UI,sans-serif';c.fillStyle='#8996a5';for(let i=0;i<=4;i++){const y=pad.top+ch*(1-i/4);c.strokeStyle='#edf1f5';c.lineWidth=1;c.beginPath();c.moveTo(pad.left,y);c.lineTo(w-pad.right,y);c.stroke();c.textAlign='right';c.fillText(fmt(Math.round(top*i/4)),pad.left-10,y+4)}const x=i=>pad.left+cw*(rows.length===1?.5:i/(rows.length-1));c.textAlign='center';const spacing=Math.max(1,Math.ceil(rows.length/7));rows.forEach((r,i)=>{if(i%spacing===0||i===rows.length-1)c.fillText(r.date.slice(5).replace('-','/'),x(i),h-5)});metrics.forEach(([key,,color])=>{c.strokeStyle=color;c.fillStyle=color;c.lineWidth=2;c.lineJoin='round';c.beginPath();let started=false;rows.forEach((r,i)=>{if(r[key]===null){started=false;return}const y=pad.top+ch*(1-r[key]/top);if(started)c.lineTo(x(i),y);else c.moveTo(x(i),y);started=true});c.stroke();if(rows.length<=14)rows.forEach((r,i)=>{if(r[key]===null)return;c.beginPath();c.arc(x(i),pad.top+ch*(1-r[key]/top),2.5,0,Math.PI*2);c.fill()})});canvas.dataset.left=pad.left;canvas.dataset.width=cw}
function render(data){current=data;const selected=$('knowledge').value,choices=new Map;data.knowledge_bases.forEach(k=>choices.set(k.knowledge_base_id,k.name));$('knowledge').replaceChildren(node('option','全部知识库'));$('knowledge').firstChild.value='';choices.forEach((name,id)=>{const option=node('option',name);option.value=id;$('knowledge').append(option)});if(choices.has(selected))$('knowledge').value=selected;const env=$('environment').value;for(const k of data.knowledge_bases){if(!Array.from($('environment').options).some(o=>o.value===k.environment)){const option=node('option',k.environment);option.value=k.environment;$('environment').append(option)}}$('environment').value=env;$('metrics').replaceChildren();metrics.forEach(([key,label,color])=>{const box=node('article',undefined,'metric'),heading=node('div',undefined,'label');heading.append(dot(color),node('span',label));const unknown=key==='citations'&&data.coverage.citations==='unobserved';box.append(heading,node('div',unknown?'—':fmt(data.totals[key]),'number'),node('small',unknown?'当前来源尚未观测引用':key==='citations'&&data.coverage.citations==='partial'?'仅包含已观测来源':'当前所选范围累计'));$('metrics').append(box)});$('legend').replaceChildren();metrics.forEach(([,label,color])=>{const entry=node('span');entry.append(dot(color),node('span',label));$('legend').append(entry)});const empty=data.state==='not_recorded';$('notice').className='note'+(data.coverage.incomplete||data.coverage.citations==='partial'?' warn':'');$('notice').textContent=empty?'还没有收到所选环境的数据。用户端成功上报后会在这里显示。':data.coverage.citations==='partial'?'引用次数仅包含已观测来源，其余来源尚未观测。'+(data.coverage.incomplete?' 部分来源另有采集缺口。':''):data.coverage.incomplete?'部分来源报告了采集缺口，当前数据可能不完整。请结合下方来源状态查看。':'已按统计来源去重汇总。用户端每日上报，离线积压会在后续成功上报时补齐。';$('window').textContent=data.window.start_date+' — '+data.window.end_date+' · 北京时间';rankings('reads',data.rankings.reads);rankings('citations',data.rankings.citations);$('sources').replaceChildren();data.sources.forEach(s=>{const tr=node('tr');tr.append(node('td',s.knowledge_base_name));const source=node('td',s.store_id.slice(0,8)+' · '+s.root_key.slice(0,8),'source-id');source.title=s.store_id+' / '+s.root_key;tr.append(source,node('td',s.environment),node('td',time(s.last_received_at)));const state=node('td'),warn=s.coverage.incomplete,label=warn?'有采集缺口':s.coverage.citations==='unobserved'?'引用未观测':'已接收';state.append(node('span',label,'badge'+(warn?' warn':'')));tr.append(state);$('sources').append(tr)});$('noSources').hidden=!!data.sources.length;$('sourceCount').textContent=data.sources.length+' 个统计来源';$('updated').textContent='最后接收：'+time(data.last_received_at);$('export').href='/api/export.csv?'+parameters();paint()}
async function load(){const id=++requestId;busy=true;$('refresh').disabled=true;try{const response=await fetch('/api/summary?'+parameters(),{cache:'no-store'});const data=await response.json();if(!response.ok)throw new Error(data.message||'暂时无法读取统计');if(id!==requestId)return;render(data);$('connection').textContent='本机接收端'}catch(e){if(id!==requestId)return;$('notice').className='note error';$('notice').textContent='读取失败，请点击刷新重试。'+e.message;$('connection').textContent='等待重新连接'}finally{if(id===requestId){busy=false;$('refresh').disabled=false}}}
['knowledge','environment','days'].forEach(id=>$(id).addEventListener('change',load));$('refresh').addEventListener('click',load);window.addEventListener('resize',paint);$('chart').addEventListener('mousemove',event=>{if(!current)return;const rect=event.currentTarget.getBoundingClientRect(),left=Number(event.currentTarget.dataset.left),width=Number(event.currentTarget.dataset.width);const index=Math.max(0,Math.min(current.daily.length-1,Math.round((event.clientX-rect.left-left)/width*(current.daily.length-1)))),row=current.daily[index],tip=$('tooltip');tip.replaceChildren(node('div',row.date));metrics.forEach(([key,label])=>tip.append(node('div',label+'：'+(row[key]===null?'未观测':fmt(row[key])))));tip.hidden=false;tip.style.left=Math.min(Math.max(0,event.clientX-rect.left+12),Math.max(0,rect.width-155))+'px';tip.style.top='16px'});$('chart').addEventListener('mouseleave',()=>{$('tooltip').hidden=true});document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!busy)load()});load();
})();
</script></body></html>'''
