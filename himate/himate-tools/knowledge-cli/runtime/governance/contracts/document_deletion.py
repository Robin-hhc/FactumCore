"""Fixed inputs and review binding for a deleted document in the P lane.

The existing P publisher owns writes, deletions, links and index recovery.
This module only fixes the deletion event and checks its allowed candidates.
"""

from pathlib import PurePosixPath
from difflib import SequenceMatcher
from urllib.parse import unquote, urlsplit
from uuid import uuid4
import os
import re

from . import ingest
from .catalog import Catalog
from .validation import ContractError, safe_path


def _content(root, source):
    try:
        return ingest.source_path(root, source).read_bytes()
    except FileNotFoundError:
        return None


def _links_to(card, ids, paths):
    if any(item["card_id"] in ids for item in card["metadata"].get("card_ref", [])):
        return True
    for relation in card["metadata"].get("relations", []):
        if relation.get("target_card_id") in ids:
            return True
    for link in ingest.markdown_structure(card["raw"])["links"]:
        parsed = urlsplit(link["target"] or "")
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        target = os.path.normpath((PurePosixPath(card["path"]).parent / unquote(parsed.path)).as_posix())
        if target.replace("\\", "/") in paths:
            return True
    return False


def prepare(root, task):
    with Catalog(root) as catalog:
        if not safe_path(root, "docs-raw").is_dir():
            raise ContractError("SOURCE_INPUT_UNAVAILABLE", "The raw document directory is unavailable")
        direct = [catalog.get_card(row["id"]) for row in catalog.cards_for(task["source"]["source_id"])]
        direct_ids = {item["id"] for item in direct}
        direct_paths = {item["path"] for item in direct}
        inbound = [card for card in catalog.all_cards()
                   if card["id"] not in direct_ids and _links_to(card, direct_ids, direct_paths)]
        frozen = []
        for card in direct + inbound:
            reference = ".build/materials/cards/" + ingest.sha(card["id"].encode()) + ".md"
            path = safe_path(root, reference, [".build/materials"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(card["raw"])
            frozen.append({"id": card["id"], "path": card["path"], "title": card["title"],
                           "sha256": ingest.sha(card["raw"]), "original_ref": reference})
        sources = {}
        for identity in sorted({ref["doc_id"] for card in direct + inbound for ref in card["doc_ref"]} | {task["source"]["source_id"]}):
            source = catalog.get_file(identity)
            data = _content(root, source)
            if identity == task["source"]["source_id"] and data is not None:
                raise ContractError("SOURCE_CHANGED", "The deleted document was restored; prepare again", identity)
            value = {"source_id": identity, "kind": source["kind"], "path": source["path"],
                     "exists": data is not None, "hash": ingest.sha(data) if data is not None else None}
            if data is not None:
                reference = ".build/materials/remaining/" + ingest.sha(identity.encode()) + PurePosixPath(source["path"]).suffix
                path = safe_path(root, reference, [".build/materials"])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                value["original_ref"] = reference
            sources[identity] = value
        task["affected_cards"] = frozen[:len(direct)]
        task["document_deletion"] = {
            "event_id": uuid4().hex, "link_cards": frozen[len(direct):], "sources": sources,
            "remaining_doc_ids": {card["id"]: sorted({ref["doc_id"] for ref in card["doc_ref"]
                                                     if sources[ref["doc_id"]]["exists"]}) for card in direct},
        }
        catalog.set_maintenance_input(task)
    return task


def digest(root, task, drafts, deletes):
    return ingest.sha(ingest.canonical_bytes({
        "task": task, "plan": ingest.sha(safe_path(root, ".build/plan.md").read_bytes()),
        "cards": {card["path"]: ingest.sha(card["raw"]) for card in drafts}, "deletes": sorted(deletes),
    }))


def validate(root, catalog, task, drafts, deletes, *, published=False):
    fixed = catalog.maintenance_input()
    if not fixed or not fixed.get("document_deletion") or task != fixed:
        raise ContractError("DOCUMENT_DELETION_CHANGED", "Prepare the document deletion event again")
    if not safe_path(root, "docs-raw").is_dir():
        raise ContractError("SOURCE_INPUT_UNAVAILABLE", "The raw document directory is unavailable")
    event = fixed["document_deletion"]
    for identity, expected in event["sources"].items():
        source = catalog.get_file(identity)
        if source is None or source["kind"] != expected["kind"] or source["path"] != expected["path"]:
            raise ContractError("SOURCE_IDENTITY_CHANGED", "A related source identity changed", identity)
        data = _content(root, source)
        if (data is not None) != expected["exists"] or (ingest.sha(data) if data is not None else None) != expected["hash"]:
            raise ContractError("SOURCE_CHANGED", "Prepare the current document deletion and remaining sources again", identity)
        if expected.get("original_ref") and ingest.sha(safe_path(root, expected["original_ref"], [".build/materials"]).read_bytes()) != expected["hash"]:
            raise ContractError("SOURCE_CHANGED", "A fixed remaining-source material changed", identity)
    direct = {item["id"]: item for item in fixed["affected_cards"]}
    permitted = {item["id"]: item for item in [*direct.values(), *event["link_cards"]]}
    replacements = {item["id"]: item for item in drafts}
    if set(deletes) - {item["path"] for item in direct.values()}:
        raise ContractError("DOCUMENT_DELETION_SCOPE", "Only directly associated cards may be deleted")
    for identity, remaining in event["remaining_doc_ids"].items():
        if not remaining and direct[identity]["path"] not in deletes:
            raise ContractError("DOCUMENT_DELETION_REQUIRED", "A card without any remaining original document source must be deleted", direct[identity]["path"])
    deleted_ids = {item["id"] for item in direct.values() if item["path"] in deletes}
    for candidate in drafts:
        if candidate["id"] not in permitted or candidate["path"] != permitted[candidate["id"]]["path"]:
            raise ContractError("DOCUMENT_DELETION_SCOPE", "Only fixed associated cards and incoming links may be changed", candidate["path"])
        if candidate["id"] in direct and {ref["doc_id"] for ref in candidate["doc_ref"]} - set(event["remaining_doc_ids"][candidate["id"]]):
            raise ContractError("DOCUMENT_DELETION_SCOPE", "Use only the card's fixed remaining original document sources", candidate["path"])
        if candidate["id"] not in direct:
            original = ingest.parse_card(safe_path(root, permitted[candidate["id"]]["original_ref"], [".build/materials"]).read_bytes(), candidate["path"])
            link_fields = {"relations", "card_ref"}
            if ({key: value for key, value in original["metadata"].items() if key not in link_fields}
                    != {key: value for key, value in candidate["metadata"].items() if key not in link_fields}):
                raise ContractError("DOCUMENT_DELETION_SCOPE", "Incoming-link repair must preserve the card's other metadata", candidate["path"])
            for key, field in (("relations", "target_card_id"), ("card_ref", "card_id")):
                expected = [item for item in original["metadata"].get(key, []) if item.get(field) not in deleted_ids]
                if candidate["metadata"].get(key, []) != expected:
                    raise ContractError("DOCUMENT_DELETION_SCOPE", "Only relations to deleted cards may be removed", candidate["path"])
            before = re.split(r"\n[ \t]*\n", original["body"].replace("\r\n", "\n").strip())
            after = re.split(r"\n[ \t]*\n", candidate["body"].replace("\r\n", "\n").strip())
            for operation, first, last, new_first, new_last in SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes():
                if operation != "equal" and (new_last - new_first > last - first or first == last or any(not _links_to(
                        {"path": original["path"], "metadata": {}, "raw": block.encode()}, deleted_ids, deletes)
                        for block in before[first:last])):
                    raise ContractError("DOCUMENT_DELETION_SCOPE", "Incoming-link repair may change only paragraphs containing deleted-card links", candidate["path"])
    for identity, item in permitted.items():
        path = safe_path(root, item["path"], ["knowledge"])
        data = path.read_bytes() if path.is_file() else None
        unchanged = data is not None and ingest.sha(data) == item["sha256"]
        copied = published and identity in replacements and data == replacements[identity]["raw"]
        if published and not copied and identity in replacements:
            from . import evidence_review
            marker = safe_path(root, evidence_review.CHECK, [".build"])
            checked = ingest.read_json(marker) if marker.is_file() else {}
            copied = data == evidence_review.stamp([replacements[identity]], checked.get("versions", {}))[0]["raw"]
        removed = published and item["path"] in deletes and data is None
        if not (unchanged or copied or removed):
            raise ContractError("DOCUMENT_CARD_CHANGED", "An associated card changed; prepare again", item["path"])
        if ingest.sha(safe_path(root, item["original_ref"], [".build/materials"]).read_bytes()) != item["sha256"]:
            raise ContractError("DOCUMENT_CARD_CHANGED", "A fixed original card changed", item["path"])
    actual_direct = {row["id"] for row in catalog.cards_for(fixed["source"]["source_id"])}
    if actual_direct - direct.keys():
        raise ContractError("DOCUMENT_CARD_CHANGED", "New associated cards require a new deletion task")
    direct_paths = {item["path"] for item in direct.values()}
    current = catalog.all_cards()
    if any(card["id"] not in permitted and _links_to(card, direct, direct_paths) for card in current):
        raise ContractError("DOCUMENT_CARD_CHANGED", "New incoming links require a new deletion task")
    missing = {identity for identity, source in event["sources"].items() if not source["exists"]}
    final = {card["id"]: card for card in current if card["path"] not in deletes}
    final.update(replacements)
    for card in final.values():
        if any(ref["doc_id"] == fixed["source"]["source_id"]
               or card["id"] in replacements and ref["doc_id"] in missing for ref in card["doc_ref"]):
            raise ContractError("DELETED_DOCUMENT_REFERENCED", "Remove the withdrawn document contribution or delete its unsupported card", card["path"])
