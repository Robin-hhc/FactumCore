"""Serialize root writes across CLI processes, including the gaps between AI turns.

The OS lock lives for one command. A host reserves the root across commands with
a unique run id. Legacy standalone use keeps one resumable anonymous draft, never
implicitly clearing a prepared batch on a second scan.
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from hashlib import sha256
import json
import os
import sqlite3
from uuid import uuid4

from .source_read import _file_lock
from .validation import ContractError, _workspace_no_links, safe_path


BASE = ".scratch/knowledge-workflow"
LEDGER = "governance/sources.lock.yaml"
BUSY = "KNOWLEDGE_INGEST_BUSY"
STALE = "KNOWLEDGE_WORKFLOW_STALE"
RECOVERY = "KNOWLEDGE_WORKFLOW_RECOVERY_REQUIRED"
_CURRENT = ContextVar("knowledge_workflow", default=None)


def _local(root, path):
    target = safe_path(root, path)
    _workspace_no_links(target)
    return target


def _owner(run_id):
    env = os.environ.get("HIMATE_KNOWLEDGE_RUN_ID")
    if env and run_id is not None and env != run_id:
        raise ContractError("ARGUMENT_CONFLICT", "Run id does not match the assigned workflow")
    value = env or run_id
    if value is None:
        return ""
    if not value.strip() or len(value) > 192 or not value.isprintable():
        raise ContractError("INVALID_ARGUMENT", "Expected a nonempty workflow run id of at most 192 characters")
    return sha256(value.encode()).hexdigest()


def _fail(code, message, data=None):
    error = ContractError(code, message)
    error.data = data or {}
    raise error


def _pending(root):
    # Also protect reviewed work prepared by a previous tool version, even if
    # its ownership record does not exist. An empty template is not a batch.
    if _local(root, ".build/plan.md").exists() or _local(root, ".build/changes.json").exists():
        return True
    cards = _local(root, ".build/cards")
    try:
        if cards.is_dir() and any(cards.iterdir()):
            return True
    except FileNotFoundError:
        pass  # A status reader may straddle cleanup by a writer.
    try:
        task = json.loads(_local(root, ".build/task.json").read_bytes())
    except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(task, dict) and isinstance(task.get("source"), dict)


def _initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS active (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), owner TEXT NOT NULL,
            batch TEXT NOT NULL, kind TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS closed (owner TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS publication (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), previous TEXT NOT NULL, staged TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS undo (
            path TEXT PRIMARY KEY, original BLOB, expected TEXT
        );
    """)


def _initialized(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='undo'").fetchone()


def _status(root, db, owner, *, locked=False):
    active = db.execute("SELECT owner,batch,kind FROM active").fetchone() if db is not None else None
    pending = _pending(root)
    journal = db.execute("SELECT 1 FROM undo LIMIT 1").fetchone() if db is not None else None
    # An anonymous process may have died before creating any draft. With
    # the OS lock acquired there is nothing to resume or protect in that case.
    if active and not active[0] and not (pending or journal or locked):
        active = None
    owns = active[0] == owner if active else pending and not owner
    if journal:
        state = "publishing" if locked else "recovery_required"
    elif pending:
        state = "pending"
    else:
        state = "active" if active or locked else "idle"
    data = {"state": state, "owned": owns, "kind": active[2] if active else "workflow",
            "can_discard": owns and pending and not journal and not locked, "executing": locked}
    if active:
        data["batch_id"] = active[1]
    return data


def _check(root, db, owner, *, recover=False):
    current = _status(root, db, owner)
    if owner and db.execute("SELECT 1 FROM closed WHERE owner=?", (owner,)).fetchone():
        _fail(STALE, "This workflow has already ended. Start a new run.", current)
    if current["state"] != "idle" and not current["owned"]:
        _fail(BUSY, "Another workflow owns this knowledge root. Check workflow status or wait.", current)
    if current["state"] == "recovery_required" and not recover:
        _fail(RECOVERY, "Publication was interrupted. Run workflow recover with the original run id.", current)
    return current


def _reserve(db, owner, kind):
    with db:
        db.execute("INSERT OR REPLACE INTO active VALUES(1,?,?,?)", (owner, uuid4().hex, kind))


def _finish(db, owner):
    with db:
        if owner:
            db.execute("INSERT OR IGNORE INTO closed VALUES(?)", (owner,))
        db.execute("DELETE FROM active")


@contextmanager
def _locked(root, *, status=False):
    _local(root, BASE).mkdir(parents=True, exist_ok=True)
    path = _local(root, BASE + "/state.sqlite")
    with _file_lock(_local(root, BASE + "/write.lock"), blocking=False) as acquired:
        if not acquired and (not status or not path.is_file()):
            _fail(BUSY, "A knowledge command is running. Wait and retry.", {"state": "active", "executing": True})
        with closing(sqlite3.connect(str(path))) as db:
            if acquired:
                _initialize(db)
            elif not _initialized(db):
                yield None, False
                return
            yield db, acquired


def control(root, action, run_id):
    if action not in {"status", "claim", "release", "discard", "recover"}:
        raise ContractError("INVALID_ACTION", "Use workflow status, claim, release, discard or recover")
    owner = _owner(run_id)
    if action == "status" and not _local(root, BASE + "/state.sqlite").exists():
        return _status(root, None, owner)
    if action == "claim" and not owner:
        raise ContractError("INVALID_ARGUMENT", "A host must provide a unique --run-id for each workflow")
    with _locked(root, status=action == "status") as (db, acquired):
        if action == "status":
            return _status(root, db, owner, locked=not acquired)
        if action == "release" and owner and db.execute("SELECT 1 FROM closed WHERE owner=?", (owner,)).fetchone():
            return _status(root, db, owner)
        current = _check(root, db, owner, recover=action == "recover")
        recovery = None
        if action == "claim":
            if not current["owned"]:
                _reserve(db, owner, "workflow")
        elif action == "recover":
            if current["state"] == "recovery_required":
                recovery = _recover(root, db)
        else:
            if current["state"] == "pending":
                if action != "discard":
                    _fail(RECOVERY, "A draft remains. Resume it or confirm workflow discard.", current)
                from .ingest import _clear_build
                _clear_build(root, remove_empty=True)
            _finish(db, owner)
        result = _status(root, db, owner)
        if recovery:
            result["recovery"] = recovery
        return result


def _writer(command, action):
    return (command == "ingest" and action in {"scan", "check", "commit"}
            or command == "maintain" and action in {"prepare", "check", "commit", "reindex"}
            or command == "patrol" and action in {"sync", "plan", "complete", "reindex"}
            or command == "source" and action == "register"
            or command == "repo" and action == "commit")


@contextmanager
def guard(root, command, action, run_id, request=None):
    if not _writer(command, action):
        yield
        return
    owner = _owner(run_id)
    with _locked(root) as (db, _):
        current = _check(root, db, owner)
        # An implicit first publication has no authority to resume a legacy
        # anonymous draft, even though both commands lack a named owner.
        if (command == "maintain" and action == "reindex" and (request or {}).get("initialize_only") is True
                and current["state"] != "idle"):
            _fail(BUSY, "Finish or recover the current workflow before initializing the index.", current)
        preparing = (command, action) in {("ingest", "scan"), ("maintain", "prepare")}
        # A deferred task remains retryable. An empty patrol sync is a no-op,
        # and rebuilding the published index never reads the staging area.
        external_sync = command == "patrol" and action == "sync" and (request or {}).get("sync")
        if current["state"] == "pending" and (preparing or external_sync):
            # The same named patrol may return to L3 if a code reference changed
            # during review. Never permit re-preparation to change the source.
            task = _local(root, ".build/task.json")
            current_task = json.loads(task.read_bytes()) if task.is_file() else {}
            if not (owner and command == "maintain" and action == "prepare"
                    and current_task.get("task_type") == "card_maintenance"
                    and (request or {}).get("source") == current_task.get("source", {}).get("source_id")):
                _fail(BUSY, "A batch is pending. Inspect ingest status, resume it or confirm workflow discard.", current)
        if command == "repo" and current["state"] != "idle":
            _fail(BUSY, "Wait until the workflow has finished before committing the repository.", current)
        publishing = action == "commit" and command in {"maintain", "ingest"}
        first_write = owner and not current["owned"] and command in {"ingest", "maintain", "patrol"}
        if preparing or first_write or (publishing and not current.get("batch_id")):
            _reserve(db, owner, "maintain" if command == "patrol" else command)
        token = _CURRENT.set(db)
        try:
            yield
        finally:
            _CURRENT.reset(token)
            if publishing and db.execute("SELECT 1 FROM undo LIMIT 1").fetchone():
                _recover(root, db)
            if not owner and not _pending(root):
                _finish(db, owner)


def _fingerprint(data):
    return sha256(data).hexdigest() if data is not None else None


def _content(root, ref):
    path = _local(root, ref)
    return path.read_bytes() if path.is_file() else None


def _staged(root):
    refs = [".build/task.json", ".build/plan.md", ".build/changes.json"]
    cards = _local(root, ".build/cards")
    if cards.is_dir():
        refs.extend(item.relative_to(root).as_posix() for item in cards.rglob("*.md"))
    return {ref: _fingerprint(data) for ref in refs if (data := _content(root, ref)) is not None}


def begin_publication(catalog, cards, deletes=()):
    """Persist the exact before-images before touching the first formal card.

    The marker lives inside the existing catalog transaction. Following process
    death it tells recovery whether to keep the new files or restore the old ones.
    """
    db = _CURRENT.get()
    if db is None:  # Direct catalog helpers outside the public command boundary.
        return
    expected = {card["path"]: _fingerprint(card["raw"]) for card in cards}
    expected.update({path: None for path in deletes})
    expected[LEDGER] = _fingerprint(catalog._registry_bytes())
    previous = catalog.connection.execute("SELECT batch FROM publication_receipt WHERE singleton=1").fetchone()
    with db:
        db.execute("INSERT INTO publication VALUES(1,?,?)", (previous[0], json.dumps(_staged(catalog.root))))
        for ref, digest in expected.items():
            db.execute("INSERT INTO undo VALUES(?,?,?)", (ref, _content(catalog.root, ref), digest))
    batch = db.execute("SELECT batch FROM active").fetchone()[0]
    catalog.connection.execute("INSERT OR REPLACE INTO publication_receipt VALUES(1,?)", (batch,))


def expect_registry(data):
    db = _CURRENT.get()
    if db is not None:
        with db:
            db.execute("UPDATE undo SET expected=? WHERE path=?", (_fingerprint(data), LEDGER))


def check_publication(root):
    # Called under the catalog writer lock before reading any working files.
    # SQL-only published views remain usable while recovery is pending.
    if _CURRENT.get() is not None:
        return
    path = root / BASE / "state.sqlite"
    if path.is_file():
        _workspace_no_links(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if _initialized(db) and db.execute("SELECT 1 FROM undo LIMIT 1").fetchone():
                _fail(RECOVERY, "Publication interrupted. Use the last published view or run workflow recover.")


def _recover(root, db):
    from .catalog import atomic_write
    from .ingest import _clear_build

    catalog = _local(root, "artifacts/knowledge.sqlite")
    active = db.execute("SELECT batch FROM active").fetchone()
    if not active or not catalog.is_file():
        _fail(RECOVERY, "Publication metadata is missing; preserve the workspace and inspect it before retrying.")
    with closing(sqlite3.connect(str(catalog))) as target:
        with target:
            target.execute("BEGIN IMMEDIATE")
            record = db.execute("SELECT previous,staged FROM publication WHERE singleton=1").fetchone()
            try:
                receipt = target.execute("SELECT batch FROM publication_receipt WHERE singleton=1").fetchone()
            except sqlite3.DatabaseError:
                _fail(RECOVERY, "Publication marker unavailable. Preserve the workspace for inspection.")
            if not (record and receipt and receipt[0] in (active[0], record[0])):
                _fail(RECOVERY, "Catalog identity changed. Do not overwrite published knowledge.")
            committed = receipt == active
            restore = []
            # Validate every file first. Never overwrite third-party edits, even if
            # a previous recovery attempt itself stopped between two replacements.
            for ref, original, expected in db.execute("SELECT path,original,expected FROM undo"):
                if ref != LEDGER and not (ref.startswith("knowledge/") and ref.endswith(".md")):
                    _fail(RECOVERY, "Unexpected publication path; inspect the interrupted batch.")
                current = _content(root, ref)
                if not committed and current == original:
                    continue
                if _fingerprint(current) != expected:
                    _fail(RECOVERY, f"{ref} changed outside this publication. Preserve the files and inspect them.")
                if not committed:
                    restore.append((ref, original))
            for ref, original in restore:
                path = _local(root, ref)
                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_write(path, original)
            if committed and _pending(root):
                staged = json.loads(record[1])
                if any(staged.get(ref) != digest for ref, digest in _staged(root).items()):
                    _fail(RECOVERY, "Staged files changed after publication. Check the remaining drafts.")
                _clear_build(root, remove_empty=True)
    with db:
        db.execute("DELETE FROM undo")
        db.execute("DELETE FROM publication")
        if committed and db.execute("SELECT owner FROM active").fetchone()[0] == "":
            db.execute("DELETE FROM active")
    return "published" if committed else "restored"
