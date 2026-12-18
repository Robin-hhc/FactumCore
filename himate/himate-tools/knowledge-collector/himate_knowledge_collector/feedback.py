"""Latest card votes, local dashboard and recoverable CSV mirror."""

from contextlib import closing
import csv
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import tempfile
import threading

from .errors import CollectorError
from .protocol import FEEDBACK_REASONS, snapshot_digest, validate_feedback


FILENAME = "knowledge-feedback.csv"
SCHEMA = """
    CREATE TABLE IF NOT EXISTS feedback(
        knowledge_base_id TEXT NOT NULL, environment TEXT NOT NULL, store_id TEXT NOT NULL,
        root_key TEXT NOT NULL, feedback_id TEXT NOT NULL, revision INTEGER NOT NULL,
        digest TEXT NOT NULL, card_id TEXT NOT NULL, content_revision TEXT NOT NULL,
        verdict TEXT NOT NULL, name TEXT, title TEXT, reason TEXT, note TEXT,
        occurred_at INTEGER, received_at TEXT NOT NULL,
        PRIMARY KEY(knowledge_base_id, environment, store_id, root_key, feedback_id));
    CREATE INDEX IF NOT EXISTS feedback_window ON feedback(occurred_at, environment, knowledge_base_id);
"""


def ingest(db, payload):
    try:
        item = validate_feedback(payload)
        digest = snapshot_digest(payload)
    except CollectorError as exc:
        raise CollectorError("INVALID_FEEDBACK", exc.message) from exc
    key = (payload["knowledge_base_id"], payload["environment"], payload["source"]["store_id"],
           payload["source"]["root_key"], item["feedback_id"])
    revision = item["revision"]
    target = item["card_id"], item["content_revision"]
    db.execute("BEGIN IMMEDIATE")
    current = db.execute("""SELECT revision, digest, card_id, content_revision FROM feedback
        WHERE knowledge_base_id=? AND environment=? AND store_id=? AND root_key=? AND feedback_id=?""",
                         key).fetchone()
    if current and revision < current[0]:
        status = "stale"
    elif current and (target != current[2:] or (revision == current[0] and digest != current[1])):
        raise CollectorError("FEEDBACK_CONFLICT", "Conflicting feedback revision or card identity")
    elif current and revision == current[0]:
        status = "duplicate"
    else:
        # Keep the version fence even for a withdrawal delivered before its initial vote.
        fields = (None,) * 5 if item["verdict"] == "withdrawn" else (
            payload["knowledge_base_name"], item["title"], item["reason"], item["note"], item["occurred_at"])
        db.execute("""INSERT OR REPLACE INTO feedback
            (knowledge_base_id,environment,store_id,root_key,feedback_id,revision,digest,card_id,
             content_revision,verdict,name,title,reason,note,occurred_at,received_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (*key, revision, digest, *target, item["verdict"], *fields, datetime.now(timezone.utc).isoformat()))
        status = "accepted"
    db.commit()
    return {"status": status, "feedback_id": item["feedback_id"], "revision": revision, "digest": digest}


def _rows(db, selection="1=1", args=()):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute("SELECT * FROM feedback WHERE occurred_at IS NOT NULL AND " + selection
                          + " ORDER BY occurred_at DESC, feedback_id", args)


def summary(db, selection, args):
    cards = {}
    totals = {"total": 0, "accurate": 0, "issue": 0}
    latest = None
    for row in _rows(db, selection, args):
        key = row["knowledge_base_id"], row["environment"], row["card_id"], row["content_revision"]
        card = cards.setdefault(key, {
            "knowledge_base_id": key[0], "environment": key[1], "card_id": key[2], "content_revision": key[3],
            "knowledge_base_name": row["name"], "title": row["title"], "accurate": 0, "issue": 0, "entries": [],
        })
        card["entries"].append({key: row[key] for key in ("occurred_at", "verdict", "reason", "note")})
        card[row["verdict"]] += 1
        totals[row["verdict"]] += 1
        totals["total"] += 1
        if not latest or row["received_at"] > latest:
            latest = row["received_at"]
    ranked = sorted(cards.values(), key=lambda c: (-c["issue"], -c["entries"][0]["occurred_at"], c["card_id"]))
    return {"schema_version": "1.0", "totals": totals, "cards": ranked, "last_received_at": latest,
            "reasons": FEEDBACK_REASONS}


def write_csv(db, stream, field, zone, selection="1=1", args=()):
    writer = csv.writer(stream)
    writer.writerow(("知识库ID", "知识库", "环境", "知识卡ID", "标题", "内容版本", "评价", "原因", "补充说明",
                     "评价时间（北京时间）", "反馈ID", "修订号"))
    for row in _rows(db, selection, args):
        stamp = datetime.fromtimestamp(row["occurred_at"] / 1000, zone).isoformat(timespec="milliseconds")
        writer.writerow([field(value) for value in (
            row["knowledge_base_id"], row["name"], row["environment"], row["card_id"], row["title"],
            row["content_revision"], "准确" if row["verdict"] == "accurate" else "有问题",
            FEEDBACK_REASONS.get(row["reason"], ""), row["note"], stamp, row["feedback_id"], row["revision"])])


class CsvMirror:
    """Coalesce updates off the request thread. A locked file never affects the database ACK."""

    def __init__(self, directory, database, field, zone):
        self.path = directory / FILENAME
        self.database, self.field, self.zone = database, field, zone
        self._dirty = threading.Event()
        self._closed = threading.Event()
        self._writing = False
        # Recover even when the last process exited between SQL commit and replace.
        with closing(self.database(directory)) as db:
            if db.execute("SELECT 1 FROM feedback LIMIT 1").fetchone():
                self.request()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    @property
    def pending(self):
        return self._dirty.is_set() or self._writing

    def request(self):
        self._dirty.set()

    def close(self):
        self._closed.set()
        self._dirty.set()
        self._worker.join()

    def _run(self):
        while self._dirty.wait():
            if self._closed.wait(.2):
                return
            self._writing = True
            self._dirty.clear()
            try:
                self._replace()
            except (OSError, sqlite3.Error, CollectorError):
                self.request()
                self._closed.wait(5)
            finally:
                self._writing = False

    def _replace(self):
        directory = self.path.parent
        if self.path.is_symlink():
            raise OSError("Feedback CSV must be a local file")
        with closing(self.database(directory)) as db:
            temp = tempfile.NamedTemporaryFile(mode="w", dir=directory, prefix=".feedback-",
                                               encoding="utf-8-sig", newline="", delete=False)
            try:
                with temp:
                    write_csv(db, temp, self.field, self.zone)
                os.replace(temp.name, self.path)
            finally:
                Path(temp.name).unlink(missing_ok=True)
