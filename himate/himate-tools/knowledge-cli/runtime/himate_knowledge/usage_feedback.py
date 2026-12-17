"""Account-local feedback outbox. Revisions replace a vote, never usage counts."""

from datetime import datetime
import json
import re
import unicodedata

from . import usage
from .protocol import NodeError
from .usage_collection_protocol import MAX_COUNT, snapshot_digest


FIELDS = {'feedback_id', 'revision', 'card_id', 'title', 'content_revision',
          'verdict', 'reason', 'note', 'occurred_at'}
REASONS = ('wrong', 'outdated', 'missing_condition', 'evidence', 'other')


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS feedback_outbox(
        root_key TEXT NOT NULL, target TEXT NOT NULL, feedback_id TEXT NOT NULL,
        revision INTEGER NOT NULL, digest TEXT NOT NULL, store_id TEXT NOT NULL,
        card_id TEXT NOT NULL, content_revision TEXT NOT NULL, payload TEXT, error TEXT,
        PRIMARY KEY(root_key,target,feedback_id))''')
    db.execute('''CREATE INDEX IF NOT EXISTS feedback_pending ON feedback_outbox(root_key,target)
                  WHERE payload IS NOT NULL''')


def _text(value, limit, *, note=False):
    return isinstance(value, str) and len(value) <= limit and (note or value.strip()) and all(
        (note and ch in '\t\r\n') or unicodedata.category(ch) not in ('Cc', 'Cs') for ch in value)


def _validate(event):
    if (not isinstance(event, dict) or set(event) != FIELDS
            or not isinstance(event['feedback_id'], str) or not re.fullmatch('[0-9a-f]{32}', event['feedback_id'])
            or not isinstance(event['content_revision'], str) or not re.fullmatch('[0-9a-f]{64}', event['content_revision'])
            or not _text(event['card_id'], 256) or not _text(event['title'], 512)
            or not _text(event['note'], 120, note=True)
            or event['verdict'] not in ('accurate', 'issue', 'withdrawn')
            or (event['verdict'] == 'issue' and event['reason'] not in REASONS)
            or (event['verdict'] != 'issue' and (event['reason'] != '' or event['note']))
            or any(type(event[k]) is not int or not 0 < event[k] <= MAX_COUNT for k in ('revision', 'occurred_at'))):
        raise NodeError('INVALID_FEEDBACK', 'Invalid card feedback fields, verdict or reason')
    try:
        datetime.fromtimestamp(event['occurred_at'] / 1000, usage.DAY_ZONE)
    except (ValueError, OverflowError, OSError) as error:
        raise NodeError('INVALID_FEEDBACK', 'Invalid feedback time') from error


def record(db, tool_root, key, config, target, request):
    events = request.get('events')
    if set(request) - {'events', 'destination'} or not isinstance(events, list) or len(events) > 500:
        raise NodeError('INVALID_FEEDBACK', 'Provide up to 500 feedback events and the original destination')
    enabled = config and config['enabled']
    result = {'reporting': ('scheduled' if config['schedule'] else 'manual') if enabled else 'disabled',
              'destination': target if enabled else None, 'acknowledged': []}
    if not events:
        return result
    if not enabled:
        raise NodeError('USAGE_REPORTING_NOT_CONFIGURED', 'Feedback requires an enabled usage reporting profile')
    if request.get('destination') != target:
        raise NodeError('FEEDBACK_DESTINATION_CHANGED', 'Reopen the card to confirm the reporting destination')
    for event in events:
        _validate(event)
    # Obtain the existing account identity even when this is the first action
    # on a new installation. Never manufacture a read or an empty usage day.
    with usage._writer(tool_root) as store:
        store_id = store.execute("SELECT value FROM usage_meta WHERE key='store_id'").fetchone()[0]
    for event in events:
        identity, revision = event['feedback_id'], event['revision']
        digest = snapshot_digest(event)
        row = db.execute('SELECT * FROM feedback_outbox WHERE root_key=? AND target=? AND feedback_id=?',
                         (key, target, identity)).fetchone()
        result['acknowledged'].append({'feedback_id': identity, 'revision': revision})
        if row:
            if (row['card_id'] != event['card_id'] or row['content_revision'] != event['content_revision']
                    or (row['revision'] == revision and row['digest'] != digest)):
                raise NodeError('FEEDBACK_CONFLICT', 'A feedback ID cannot refer to conflicting card versions or votes')
            if row['revision'] >= revision:
                continue
        # Freeze the entire envelope for ACK loss, profile renames and retries.
        source = {'store_id': row['store_id'] if row else store_id, 'root_key': key}
        payload = {'schema_version': '1.0', 'source': source, 'feedback': event,
                   **{k: config[k] for k in ('knowledge_base_id', 'knowledge_base_name', 'environment')}}
        db.execute('INSERT OR REPLACE INTO feedback_outbox VALUES(?,?,?,?,?,?,?,?,?,NULL)',
                   (key, target, identity, revision, digest, source['store_id'], event['card_id'],
                    event['content_revision'], json.dumps(payload, ensure_ascii=False)))
    return result


def status(db, key, target):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feedback_outbox'").fetchone():
        return {'pending_feedback': 0, 'held_feedback': 0, 'feedback_error': None}
    counts = db.execute('''SELECT COUNT(*),COUNT(CASE WHEN target=? THEN 1 END),
        MAX(CASE WHEN target=? THEN error END)
        FROM feedback_outbox WHERE root_key=? AND payload IS NOT NULL''', (target, target, key)).fetchone()
    return {'pending_feedback': counts[1], 'held_feedback': counts[0] - counts[1], 'feedback_error': counts[2]}


def verify_ack(ack, payload):
    event = payload['feedback']
    if (not isinstance(ack, dict) or ack.get('status') not in ('accepted', 'duplicate', 'stale')
            or ack.get('feedback_id') != event['feedback_id'] or type(ack.get('revision')) is not int
            or ack['revision'] != event['revision'] or ack.get('digest') != snapshot_digest(payload)):
        raise NodeError('FEEDBACK_ACK_INVALID', 'Receiver did not confirm this feedback revision')
