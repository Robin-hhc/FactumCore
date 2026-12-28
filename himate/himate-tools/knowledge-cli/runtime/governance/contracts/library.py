"""Direct catalog search, source lookup and serial patrol commands."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import stat
import subprocess
from uuid import uuid4

import yaml

from .catalog import Catalog, atomic_write
from . import indexing, ingest, panel, source_resources
from .validation import ContractError, _workspace_no_links, safe_path, validate_id


SEARCH_VERSION = "card-v2"
SEARCH_COLUMNS = [("token", 1), ("card_id", 2), ("field", 3)]
SEARCH_WEIGHTS = {"title": 8, "tags": 5, "body": 1}


def _signature(catalog):
    return ingest.sha(json.dumps([tuple(row) for row in catalog.connection.execute(
        "SELECT id,sha256 FROM cards ORDER BY id")], separators=(",", ":")).encode())


def search_stale(catalog):
    db = catalog.connection
    return not _search_ready(db) or bool(_search_changes(db))


def _search_ready(db):
    objects = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
    if not {"search_state", "search_terms", "search_card_inputs", "search_terms_card"}.issubset(objects):
        return False
    state = db.execute("SELECT value FROM search_state WHERE key='format'").fetchone()
    columns = [(row["name"], row["pk"]) for row in db.execute("PRAGMA table_info(search_terms)")]
    return state is not None and state[0] == SEARCH_VERSION and columns == SEARCH_COLUMNS


def _search_changes(db):
    return {row[0] for row in db.execute("""
        SELECT c.id FROM cards c LEFT JOIN search_card_inputs i ON c.id=i.id WHERE i.sha256 IS NOT c.sha256
        UNION ALL
        SELECT i.id FROM search_card_inputs i WHERE NOT EXISTS (SELECT 1 FROM cards c WHERE c.id=i.id)
    """)}


def _search_fields(card):
    metadata = card["metadata"]
    body = [card["body"]]
    if card["legacy"]:
        # Retain old declared lookup terms, without interpreting their Claims
        # as search qualifications or multiplying scores by Claim count.
        body.extend([metadata.get("summary", ""), *metadata.get("aliases", []),
                     *metadata.get("search_terms", [])])
        for claim in metadata.get("claims", []):
            body.extend(claim.get("search_terms", []))
    return {"title": card["title"], "tags": " ".join(metadata.get("tags", [])), "body": "\n".join(body)}


def _search_counts(db):
    return dict(db.execute("SELECT COUNT(*) AS cards,COALESCE(SUM(terms),0) AS terms FROM search_card_inputs").fetchone())


def _create_search(db):
    db.execute("CREATE TABLE IF NOT EXISTS search_state(key TEXT PRIMARY KEY,value TEXT)")
    db.execute("""CREATE TABLE search_terms(
        token TEXT,card_id TEXT,field TEXT,PRIMARY KEY(token,card_id,field))""")
    db.execute("CREATE INDEX search_terms_card ON search_terms(card_id)")
    db.execute("CREATE TABLE search_card_inputs(id TEXT PRIMARY KEY, sha256 TEXT, terms INTEGER)")


def _schema(db):
    return {name: " ".join(sql.split()) for name, sql in db.execute(
        "SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT GLOB 'sqlite_*'")}


def _existing_index(db):
    """Never let first publication fall through to a repair or schema upgrade."""
    schema = _schema(db)
    if any(name.lower().startswith("panel_") for name in schema):
        if not panel._index_ready(db) or not _search_ready(db):
            raise panel.unavailable()
        overview = json.loads(db.execute("SELECT overview FROM panel_state").fetchone()[0])
        if not isinstance(overview, dict) or not overview.get("view_revision"):
            raise panel.unavailable()
        return {**_search_counts(db), "mode": "unchanged", "updated_cards": 0}
    # A direct search may have built just the working catalog and token
    # index. Compare to the real DDL without migrating the user's database.
    with closing(sqlite3.connect(":memory:")) as expected:
        Catalog.create_schema(expected)
        if "search_state" in schema:
            _create_search(expected)
        if schema != _schema(expected) or ("search_state" in schema and not _search_ready(db)):
            raise panel.unavailable()
    if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
        raise panel.unavailable()
    return None


def initial_index(root):
    """Read-only first-publication check, repeated under the workflow write guard."""
    try:
        path = safe_path(root, "artifacts/knowledge.sqlite", ["artifacts"])
        _workspace_no_links(path)
        for suffix in ("-journal", "-wal", "-shm"):
            try:
                path.with_name(path.name + suffix).lstat()
            except FileNotFoundError:
                continue
            raise panel.unavailable()
        try:
            info = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(info.st_mode) or not info.st_size:
                raise panel.unavailable()
            with closing(sqlite3.connect(indexing.sqlite_readonly_uri(path, immutable=False), uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.execute("BEGIN")
                existing = _existing_index(db)
                if existing is not None:
                    return existing
        if next(Catalog.scan_cards(root), None) is None:
            raise panel.unavailable("empty")
        return None
    except (sqlite3.Error, OSError, json.JSONDecodeError) as error:
        raise panel.unavailable() from error


def build_search(catalog, *, panel_sources=None, full=False):
    """Bring the search and optional published view up to date in one transaction."""
    db = catalog.connection
    with catalog.transaction():
        reset_search = full or not _search_ready(db)
        if reset_search:
            db.execute("DROP TABLE IF EXISTS search_terms")
            db.execute("DROP TABLE IF EXISTS search_card_inputs")
            _create_search(db)
            cards = catalog.all_cards()
        else:
            changed = sorted(_search_changes(db))
            db.executemany("DELETE FROM search_terms WHERE card_id=?", ((identity,) for identity in changed))
            db.executemany("DELETE FROM search_card_inputs WHERE id=?", ((identity,) for identity in changed))
            cards = [card for identity in changed if (card := catalog.get_card(identity)) is not None]
        for card in cards:
            rows = [(term, card["id"], field) for field, text in _search_fields(card).items()
                    for term in indexing.lexical(text)]
            db.executemany("INSERT INTO search_terms VALUES(?,?,?)", rows)
            db.execute("INSERT INTO search_card_inputs VALUES(?,?,?)", (card["id"], card["sha256"], len(rows)))
        if reset_search or cards or changed:
            db.executemany("INSERT OR REPLACE INTO search_state VALUES(?,?)",
                           (("format", SEARCH_VERSION), ("cards", _signature(catalog))))
        result = _search_counts(db)
        if panel_sources is not None:
            result.update(panel.publish(catalog, {card["id"]: card for card in cards},
                                        panel_sources, SEARCH_WEIGHTS, full))
    return result


def _query_options(request, *, read):
    if "purpose" in request or "context" in request:
        raise ContractError("QUERY_PARAMETERS_REMOVED",
                            "purpose/context are removed; search by query and optional tags, then read the card's conditions")
    allowed = {"card_id", "view_revision"} if read else {"query", "tags", "top_k", "include_deprecated"}
    if set(request) - allowed:
        raise ContractError("INVALID_QUERY_REQUEST", "Unsupported fields: " + ", ".join(sorted(set(request) - allowed)))
    if read:
        validate_id(request.get("card_id"))
        if "view_revision" in request and (not isinstance(request["view_revision"], str) or not request["view_revision"]):
            raise ContractError("INVALID_QUERY_REQUEST", "view_revision must be a nonempty string")
        return
    if not isinstance(request.get("query"), str) or not request["query"].strip():
        raise ContractError("QUERY_REQUIRED", "Pass a nonempty query")
    tags = request.get("tags", [])
    if not isinstance(tags, list) or any(not isinstance(tag, str) or not tag.strip() for tag in tags):
        raise ContractError("INVALID_QUERY_TAGS", "tags must be an array of nonempty strings")
    top_k = request.get("top_k", 10)
    if type(top_k) is not int or not 1 <= top_k <= 100:
        raise ContractError("INVALID_TOP_K", "top_k must be 1..100")
    if type(request.get("include_deprecated", False)) is not bool:
        raise ContractError("INVALID_INCLUDE_DEPRECATED", "include_deprecated must be a boolean")


def query(root, request, *, read=False):
    _query_options(request, read=read)
    if read and "view_revision" in request:
        return panel.read_card(root, request["card_id"], request["view_revision"]), "read"
    with Catalog.open(root) as catalog:
        if read:
            card = catalog.get_card(request.get("card_id"))
            if card is None:
                raise ContractError("CARD_NOT_FOUND", str(request.get("card_id")))
            detail = panel.card_detail(card, catalog.files_for(card["id"]))
            return panel.reading_detail(detail, catalog.connection, published=False), "read"
        text = request.get("query", "")
        groups = indexing.term_groups(text)
        if not groups:
            raise ContractError("QUERY_REQUIRED", "Pass a nonempty query")
        if search_stale(catalog):
            build_search(catalog)
        terms = sorted(set().union(*groups))
        placeholders = ",".join("?" for _ in terms)
        rows = list(catalog.connection.execute(
            f"SELECT token,card_id,field FROM search_terms WHERE token IN ({placeholders})", terms))
        hits = {}
        for row in rows:
            hits.setdefault(row["card_id"], []).append(dict(row))
        matches = []
        requested_tags = {indexing.normalize_tag(tag) for tag in request.get("tags", [])}
        for identity, found in hits.items():
            card = catalog.get_card(identity)
            tags = {indexing.normalize_tag(tag) for tag in card["metadata"].get("tags", [])}
            if not requested_tags.issubset(tags):
                continue
            lifecycle = card["metadata"].get("lifecycle", "stable")
            if lifecycle == "draft" or lifecycle == "deprecated" and not request.get("include_deprecated", False):
                continue
            present = {row["token"] for row in found}
            if not all(group & present for group in groups):
                continue
            matches.append({"card_id": identity, "title": card["title"], "path": card["path"],
                            "tags": card["metadata"].get("tags", []), "lifecycle": lifecycle,
                            "score": sum(SEARCH_WEIGHTS[row["field"]] for row in found)})
        top_k = request.get("top_k", 10)
        matches.sort(key=lambda item: (-item["score"], item["card_id"]))
        result = {"matches": matches[:top_k],
                  "truncated": len(matches) > top_k,
                  "report_ref": f"artifacts/query/{uuid4().hex}.json"}
        ingest.write_json(safe_path(root, result["report_ref"]), result)
        return result, "searched"


def _resolve_source(root, source, request):
    identity = source["source_id"]
    snapshot_id = request.get("snapshot_id")
    snapshot = None
    expected = request.get("hash")
    if expected is not None and (not isinstance(expected, str) or len(expected) != 64
                                 or any(character not in "0123456789abcdef" for character in expected)):
        raise ContractError("INVALID_SOURCE_HASH", "Use a lowercase SHA-256")
    if snapshot_id is not None:
        validate_id(snapshot_id)
        if request.get("commit") is not None:
            raise ContractError("SOURCE_SNAPSHOT_MISMATCH", "Choose snapshot_id or commit")
        snapshot = next((row for row in source_resources.read_source_lock(root)["snapshots"]
                         if row["snapshot_id"] == snapshot_id and row["source_id"] == identity), None)
        if snapshot is None:
            raise ContractError("SOURCE_SNAPSHOT_MISMATCH", str(snapshot_id))
        data, commit = ingest.recover_bound_source(root, source, snapshot)
    elif expected is None and request.get("commit") is None:
        try:
            data = ingest.source_path(root, source).read_bytes()
        except FileNotFoundError as error:
            raise ContractError("SOURCE_MISSING", source["path"]) from error
        commit = None
    else:
        try:
            data, commit = ingest.old_source(root, source, commit=request.get("commit"), expected_hash=expected)
        except ContractError as error:
            if expected is None or request.get("commit") is not None or error.code not in {
                    "GIT_SOURCE_UNAVAILABLE", "OLD_SOURCE_UNAVAILABLE"}:
                raise
            try:
                data = ingest.source_path(root, source).read_bytes()
            except FileNotFoundError:
                raise error from None
            commit = None
    observed = ingest.sha(data)
    if expected is not None and expected != observed:
        raise ContractError("SOURCE_HASH_MISMATCH", "Requested source version is unavailable", identity)
    suffix = Path(source["path"]).suffix
    component = ingest.sha(identity.encode("utf-8"))[:20]
    reference = f"artifacts/sources/{component}-{observed}{suffix}"
    target = safe_path(root, reference, ["artifacts/sources"])
    atomic_write(target, data)
    result = {"source_id": identity, "original_ref": reference, "hash": observed, "commit": commit}
    if snapshot_id is not None:
        result["snapshot_id"] = snapshot_id
    try:
        if source["kind"] != "code" and suffix.lower() not in {".md", ".txt", ".pdf", ".docx"}:
            from . import source_read

            reading = source_read.create(root, source, data, options=request.get("parser"))
            result.update({key: reading[key] for key in ("read_id", "expires_at", "parsed")})
            result["text_ref"] = reading["parsed"]["text_ref"]
        else:
            if source["kind"] == "code":
                extractor = (snapshot or {}).get("extraction", {}).get("extractor") or ingest.code_extractor(source)
                text = source_resources.extract_code_text(data, extractor)[0]
                result["encoding"] = source_resources.code_encoding(extractor)
            else:
                text = source_resources.extract_document(data, suffix.lower())[0]
            text_ref = reference + ".txt"
            safe_path(root, text_ref).write_text(text, encoding="utf-8")
            result["text_ref"] = text_ref
    except (ValueError, ImportError, ContractError) as error:
        result["gap"] = str(error)
    return result, "resolved"


def sources(root, action, request):
    if action in {"renew", "release", "cleanup"}:
        from . import source_read

        if action == "renew":
            return source_read.renew(root, request.get("read_id"),
                                     ttl_seconds=request.get("ttl_seconds", 1800)), "renewed"
        if action == "release":
            return source_read.release(root, request.get("read_id")), "released"
        return source_read.cleanup(root), "cleaned"
    if action in {"resolve", "resolve-source"}:
        identity = request.get("source_id", request.get("doc_id", request.get("code_id")))
        with Catalog.open(root, refresh=False) as catalog:
            source = catalog.get_file(identity)
        if source is None:
            raise ContractError("UNKNOWN_SOURCE_ID", str(identity))
        return _resolve_source(root, source, request)
    if action == "extract":
        from . import source_read

        unknown = set(request) - {"source_id", "doc_id", "source", "parser", "page_range", "page_start", "page_end", "page_preview"}
        if unknown:
            raise ContractError("INVALID_INPUT", "Unknown source extract fields: " + ", ".join(sorted(unknown)))
        identity = request.get("source_id", request.get("doc_id", request.get("source")))
        # Conversion can be expensive. Copy the registered identity, then
        # release SQLite before reading or converting the document.
        with Catalog.open(root, refresh=False) as catalog:
            source = catalog.get_file(identity)
        if source is None:
            raise ContractError("UNKNOWN_SOURCE_ID", str(identity))
        if source["kind"] == "code":
            raise ContractError("DOCUMENT_SOURCE_REQUIRED", "Use a registered document for source extract")
        page_preview = request.get("page_preview", True)
        if type(page_preview) is not bool:
            raise ContractError("INVALID_INPUT", "page_preview must be a boolean")
        page_range = None
        legacy_bounds = "page_start" in request or "page_end" in request
        if legacy_bounds and "page_range" in request:
            raise ContractError("INVALID_PAGE_RANGE", "Use page_range or page_start/page_end")
        if legacy_bounds or "page_range" in request:
            bounds = [request.get("page_start"), request.get("page_end")] if legacy_bounds else request["page_range"]
            if (not isinstance(bounds, (list, tuple)) or len(bounds) != 2
                    or any(type(number) is not int for number in bounds) or not 1 <= bounds[0] <= bounds[1]
                    or Path(source["path"]).suffix.lower() != ".pdf"):
                raise ContractError("INVALID_PAGE_RANGE", "Use PDF page_range: [start, end] with inclusive positive page numbers")
            page_range = tuple(bounds)
        try:
            data = ingest.source_path(root, source).read_bytes()
        except FileNotFoundError as error:
            raise ContractError("SOURCE_MISSING", source["path"]) from error
        return source_read.create(root, source, data, options=request.get("parser"),
                                  page_range=page_range, page_preview=page_preview), "extracted"
    with Catalog(root) as catalog:
        if action == "register":
            kind = request.get("kind", "raw")
            path = request.get("path", request.get("source_path"))
            candidate = {"kind": "raw" if kind == "doc" else kind, "path": path,
                         "repo": request.get("repo", request.get("repo_id", ""))}
            actual = ingest.source_path(root, candidate)
            if not actual.is_file():
                raise ContractError("SOURCE_MISSING", str(path))
            row = catalog.register(kind, path, candidate["repo"], request.get("source_id"),
                                   encoding=request.get("encoding"))
            return {"source": row}, "registered"
        if action == "list":
            if request.get("card_id"):
                return {"files": catalog.files_for(request["card_id"])}, "listed"
            identity = request.get("source_id", request.get("doc_id", request.get("code_id")))
            if identity:
                return {"source": catalog.get_file(identity),
                        "cards": [{"id": row["id"], "path": row["path"], "title": row["title"]}
                                  for row in catalog.cards_for(identity)]}, "listed"
            return {"files": catalog.list_files(request.get("kind"), request.get("referenced", False))}, "listed"
        if action == "configure":
            path = request.get("path")
            source_resources._dbox_location(root, path)
            config = safe_path(root, source_resources.DBOX_CONFIG)
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(yaml.safe_dump({"schema_version": "1.0", "path": path}, sort_keys=False), encoding="utf-8")
            return {"path": source_resources.DBOX_CONFIG, "configured": True}, "configured"
    raise ContractError("INVALID_ACTION", "Use source register, list, extract, renew, release, cleanup, resolve or configure")


def patrol(root, action, request):
    if action == "sync":
        sync = request.get("sync")
        if sync:
            if not isinstance(sync, dict) or not isinstance(sync.get("argv"), list) or not sync["argv"]:
                raise ContractError("INVALID_SYNC", "sync requires explicit argv and cwd")
            if not all(isinstance(word, str) for word in sync["argv"]) or not isinstance(sync.get("cwd"), str):
                raise ContractError("INVALID_SYNC", "sync requires explicit argv and cwd")
            result = subprocess.run(sync["argv"], cwd=sync["cwd"], capture_output=True, encoding="utf-8",
                                    errors="replace", timeout=sync.get("timeout_seconds", 600))
            if result.returncode:
                raise ContractError("SYNC_FAILED", result.stderr or result.stdout)
        return {"synchronized": bool(sync)}, "synced"
    if action == "reindex":
        full = request.get("full", False)
        initialize = request.get("initialize_only", False)
        if (set(request) - {"full", "initialize_only"} or type(full) is not bool
                or type(initialize) is not bool or (initialize and "full" in request)):
            raise ContractError("INVALID_REINDEX_REQUEST", "Use either Boolean full or Boolean initialize_only")
        if initialize:
            existing = initial_index(root)
            if existing is not None:
                return existing, "reindexed"
        with Catalog.open(root, refresh=False) as catalog:
            if initialize:
                # Recheck after BEGIN IMMEDIATE, before refreshing or publishing.
                existing = _existing_index(catalog.connection)
                if existing is not None:
                    return existing, "reindexed"
            if full:
                catalog.rebuild()
            else:
                catalog.refresh()
            if initialize and not catalog.connection.execute(
                    "SELECT 1 FROM cards WHERE COALESCE(json_extract(metadata,'$.lifecycle'),'')!='draft' LIMIT 1").fetchone():
                raise panel.unavailable("empty")
            return build_search(catalog, panel_sources={}, full=full), "reindexed"
    with Catalog.open(root) as catalog:
        if action == "plan":
            pending = ingest.observe(root, catalog, include_code=True, first=True)
            if pending:
                selected = pending[0]
                maintenance = selected["kind"] == "code"
                return {"next_file": {"source_id": selected["id"], "kind": selected["kind"], "path": selected["path"],
                                      "change": selected["change"],
                                      "task_type": "card_maintenance" if maintenance else "document_ingest"},
                        "pending_at_least": len(pending)}, "needs_maintenance" if maintenance else "needs_ingest"
            if search_stale(catalog) or panel.stale(catalog):
                return {"pending": 0}, "needs_reindex"
            return {"pending": 0}, "unchanged"
        if action == "complete":
            pending = ingest.observe(root, catalog, include_code=True)
            result = {"remaining": len(pending), "completed_at": datetime.now(timezone.utc).isoformat()}
            ingest.write_json(safe_path(root, "artifacts/patrol/latest.json"), result)
            return result, "completed"
    raise ContractError("INVALID_ACTION", "Use patrol sync, plan, reindex or complete")


def audit(root):
    gaps = []
    with Catalog(root) as catalog:
        for source in catalog.list_files(referenced=True):
            try:
                path = ingest.source_path(root, source)
                if not path.is_file():
                    gaps.append({"source_id": source["id"], "code": "SOURCE_MISSING", "path": source["path"]})
            except (ValueError, OSError, ContractError) as error:
                gaps.append({"source_id": source["id"], "code": getattr(error, "code", "SOURCE_UNAVAILABLE"),
                             "message": str(error)})
    return {"findings": gaps}, "failed" if gaps else "passed"
