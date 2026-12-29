"""Immutable, per-checkout card feedback. Stored beside usage event receipts."""
from contextlib import closing
import json
import re
import sqlite3
import unicodedata

from .protocol import NodeError
from .usage_collection_protocol import snapshot_digest

REASONS = ('wrong', 'outdated', 'missing_condition', 'evidence', 'other')
FIELDS = {'event_id','type','title','card_id','occurred_at','verdict','reason','note'}


def validate(event):
    note = event.get('note')
    verdict = event.get('verdict')
    if (set(event) - {'report_scope'} != FIELDS
            or ('report_scope' in event and (not isinstance(event['report_scope'], str)
                or not re.fullmatch('[a-f0-9]{64}', event['report_scope'])))
            or verdict not in ('accurate','issue')
            or not isinstance(event.get('title'), str) or not event['title'].strip()
            or not isinstance(note, str) or len(note) > 120
            or any(unicodedata.category(c) in ('Cc','Cs') and c not in '\t\r\n' for c in note)
            or any(unicodedata.category(c) in ('Cc','Cs') for c in event['card_id']+event['title'])
            or (verdict == 'issue' and event['reason'] not in REASONS)
            or (verdict == 'accurate' and (event['reason'] or note or event['reason'] != ''))
            or event['occurred_at'] <= 0):
        raise NodeError('INVALID_FEEDBACK','Invalid feedback event, verdict, reason or note')


def record(db, bucket, event):
    db.execute('''CREATE TABLE IF NOT EXISTS usage_feedback(
        bucket TEXT NOT NULL, event_id TEXT NOT NULL, event TEXT NOT NULL,
        confirmed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(bucket,event_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS pending_feedback ON usage_feedback(bucket) WHERE confirmed=0')
    # An offline submission keeps its checkout and environment. The receiving
    # address is selected at upload time. Do not send this internal scope.
    if 'report_scope' in event:
        bucket = bucket.split(':', 1)[0] + ':' + event['report_scope']
    data = {k:v for k,v in event.items() if k not in ('type', 'report_scope')}
    db.execute('INSERT INTO usage_feedback(bucket,event_id,event) VALUES(?,?,?)',
               (bucket, event['event_id'], json.dumps(data,ensure_ascii=False)))


def pending(root, key, config, *, count=False):
    from . import usage, usage_settings
    path = usage._store_path(root)
    if not path.exists():
        return 0 if count else []
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='usage_feedback'").fetchone():
            return 0 if count else []
        bucket = usage_settings.ledger(key,config)
        where = ' FROM usage_feedback WHERE bucket=? AND confirmed=0'
        if count:
            return db.execute('SELECT count(*)'+where,(bucket,)).fetchone()[0]
        store = db.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()[0]
        store = usage_settings.store_identity(store, bucket)
        return [dict(schema_version='2.0',source=dict(store_id=store,root_key=key),
                     feedback=json.loads(row[0]), **{k:config[k] for k in
                     ('knowledge_base_id','knowledge_base_name','environment')})
                for row in db.execute('SELECT event'+where+' ORDER BY rowid',(bucket,))]


def confirm(root, config, payload, ack):
    from . import usage, usage_settings
    eid = payload['feedback']['event_id']
    if (not isinstance(ack,dict) or ack.get('status') != 'ok' or ack.get('event_id') != eid
            or ack.get('digest') != snapshot_digest(payload)):
        raise NodeError('FEEDBACK_ACK_INVALID','Receiver did not confirm this feedback event')
    key = payload['source']['root_key']
    path = usage._store_path(root)
    bucket = usage_settings.ledger(key,config)
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=1)) as db, db:
        store = db.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()[0]
        if usage_settings.store_identity(store, bucket) != payload['source']['store_id']:
            raise NodeError('FEEDBACK_SOURCE_CHANGED', 'Feedback database changed during upload')
        db.execute("""UPDATE usage_feedback SET confirmed=1 WHERE bucket=? AND event_id=?
                      AND (SELECT value FROM usage_meta WHERE key='store_id')=?""",
                   (bucket,eid,store))
