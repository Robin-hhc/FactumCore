"""Client-side cumulative-day contracts for mapped (v1) and folder (v2) sources."""

from datetime import date, datetime
import hashlib
import json
import re
import unicodedata

from .protocol import NodeError


SCHEMA_VERSION = "1.0"
MAX_BODY = 16 * 1024 * 1024
MAX_CARDS = 100000
MAX_COUNT = 9007199254740991
METRICS = ("searches", "empty_searches", "reads", "citations")


def _invalid(message):
    raise NodeError("INVALID_USAGE_SNAPSHOT", message)


def _object(value, required, label):
    if not isinstance(value, dict) or set(value) != set(required):
        _invalid("Invalid " + label + " fields")
    return value


def _text(value, limit, label, *, identifier=True):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        _invalid("Invalid " + label)
    if identifier and any(unicodedata.category(char) == "Cc" for char in value):
        _invalid("Invalid " + label)
    return value


def _count(value, label):
    if type(value) is not int or not 0 <= value <= MAX_COUNT:
        _invalid("Invalid " + label)
    return value


def snapshot_digest(payload):
    """Hash complete incoming content; retries keep exactly this identity."""
    try:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, UnicodeError) as error:
        raise NodeError("INVALID_USAGE_SNAPSHOT", "Snapshot is not valid UTF-8 JSON") from error
    return hashlib.sha256(encoded).hexdigest()


def folder_name(value):
    name = _text(value, 160, "knowledge_base_id")
    if (name != name.strip() or name in {".", ".."} or "/" in name or "\\" in name
            or any(unicodedata.category(c) == "Cs" for c in name)):
        _invalid("Expected a single knowledge folder name")
    return name


def validate_snapshot(payload):
    """Return a detached, validated snapshot without silently dropping fields."""
    keys = {"schema_version", "knowledge_base_id", "knowledge_base_name", "environment",
            "source", "coverage", "day", "totals", "cards"}
    if isinstance(payload, dict) and payload.get("schema_version") == "2.0":
        if folder_name(payload.get("knowledge_base_id")) != payload.get("knowledge_base_name"):
            _invalid("Folder label does not match identity")
        if "previous_knowledge_base_id" in payload:
            keys.add("previous_knowledge_base_id")
            old = payload["previous_knowledge_base_id"]
            if (not isinstance(old, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", old)
                    or old == payload["knowledge_base_id"]):
                _invalid("Invalid previous_knowledge_base_id")
    _object(payload, keys, "snapshot")
    if payload["schema_version"] not in (SCHEMA_VERSION, "2.0"):
        _invalid("Unsupported snapshot schema")
    _text(payload["knowledge_base_id"], 160, "knowledge_base_id")
    _text(payload["knowledge_base_name"], 512, "knowledge_base_name", identifier=False)
    environment = _text(payload["environment"], 32, "environment")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", environment) or environment == "all":
        _invalid("Invalid environment")
    source = _object(payload["source"], ("store_id", "root_key", "revision", "recorded_since"), "source")
    if not isinstance(source["store_id"], str) or not re.fullmatch(r"[0-9a-f]{32}", source["store_id"]):
        _invalid("Invalid store_id")
    if not isinstance(source["root_key"], str) or not re.fullmatch(r"[0-9a-f]{64}", source["root_key"]):
        _invalid("Invalid root_key")
    _count(source["revision"], "revision")
    recorded = _text(source["recorded_since"], 64, "recorded_since")
    try:
        timestamp = datetime.fromisoformat(recorded.replace("Z", "+00:00"))
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("Missing timezone")
    except ValueError as error:
        raise NodeError("INVALID_USAGE_SNAPSHOT", "Invalid recorded_since") from error
    coverage = _object(payload["coverage"], ("citations", "incomplete"), "coverage")
    if coverage["citations"] not in ("observed", "unobserved") or type(coverage["incomplete"]) is not bool:
        _invalid("Invalid coverage")
    day = payload["day"]
    try:
        if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
            raise ValueError("Invalid day")
    except ValueError as error:
        raise NodeError("INVALID_USAGE_SNAPSHOT", "Invalid day") from error
    totals = _object(payload["totals"], METRICS, "totals")
    for field in METRICS:
        _count(totals[field], field)
    if totals["empty_searches"] > totals["searches"]:
        _invalid("empty_searches exceeds searches")
    cards = payload["cards"]
    if not isinstance(cards, list) or len(cards) > MAX_CARDS:
        _invalid("Invalid cards array")
    seen = set()
    reads = citations = 0
    for card in cards:
        _object(card, ("card_id", "title", "reads", "citations"), "card")
        identity = _text(card["card_id"], 256, "card_id")
        if identity in seen:
            _invalid("Duplicate card_id")
        seen.add(identity)
        _text(card["title"], 512, "title", identifier=False)
        reads += _count(card["reads"], "card reads")
        citations += _count(card["citations"], "card citations")
    if reads != totals["reads"] or citations != totals["citations"]:
        _invalid("Card counts do not match day totals")
    if coverage["citations"] == "unobserved" and citations:
        _invalid("Unobserved citations cannot have counts")
    # The JSON copy rejects non-JSON values and prevents callers mutating data
    # after validation. Array order is preserved for the exact wire digest.
    snapshot_digest(payload)
    return json.loads(json.dumps(payload, ensure_ascii=False, allow_nan=False))


def counts_digest(payload):
    """Labels/coverage can change independently of the counting revision."""
    return snapshot_digest({"totals": payload["totals"], "cards": sorted(
        ({key: card[key] for key in ("card_id", "reads", "citations")} for card in payload["cards"]),
        key=lambda card: card["card_id"])})
