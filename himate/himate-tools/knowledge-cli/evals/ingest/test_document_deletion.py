"""Deleted raw documents use the existing document P publication lane."""

import hashlib
import json
from pathlib import Path
import sys

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "support"))
from contracts import module, write_plan


def fixture(tmp_path, *, shared=False, inbound=False):
    root = tmp_path / "library"
    for name in ("docs-raw", "knowledge", "governance"):
        (root / name).mkdir(parents=True)
    (root / "config.yml").write_text(yaml.safe_dump({
        "schema_version": "2.0", "workspace_id": "deletion", "code_root": "../code", "modules": [],
    }), encoding="utf-8")
    for identity in ("a", "b"):
        path = root / ("docs-raw/" + identity + ".md")
        path.write_text("# " + identity + "\n\n" + ("Capacity 32.\n" if identity == "a" else "Power saving.\n"))
        with module("catalog").Catalog(root) as catalog:
            catalog.register("raw", path.relative_to(root).as_posix(), source_id="doc-" + identity)
            catalog.mark_processed("doc-" + identity, hashlib.sha256(path.read_bytes()).hexdigest())
    refs = ["doc-a", "doc-b"] if shared else ["doc-a"]
    (root / "knowledge/facts.md").write_bytes(card("facts", refs, "Capacity 32. Power saving."))
    if inbound:
        (root / "knowledge/links.md").write_bytes(card("links", ["doc-b"], "See [facts](facts.md)."))
    return root


def card(identity, docs, body, *, related=()):
    metadata = {"id": identity, "doc_ref": [
        {"doc_id": doc, "line_start": 1, "line_end": 3} for doc in docs], "code_ref": []}
    if related:
        metadata["card_ref"] = [{"card_id": target} for target in related]
    return ("---\n" + yaml.safe_dump(metadata) + "---\n# " + identity + "\n\n" + body + "\n").encode()


def prepare(root):
    (root / "docs-raw/a.md").unlink()
    selection, phase = module("library").patrol(root, "plan", {})
    assert phase == "needs_ingest", selection
    assert selection["next_file"]["task_type"] == "document_ingest"
    task, phase = module("ingest").scan(root, {"source": "doc-a"})
    assert phase == "prepared", task
    assert task["source"]["change"] == "deleted" and task["source"]["exists"] is False
    return task


def deletion_plan(root, *, inbound=False):
    write_plan(root, [("links", "knowledge/links.md")] if inbound else [])
    if inbound:
        (root / ".build/cards/links.md").write_bytes(card("links", ["doc-b"], "Facts were withdrawn."))
    (root / ".build/changes.json").write_text(json.dumps({"delete": ["knowledge/facts.md"]}))


def test_sole_document_deletion_publishes_and_can_be_restored(tmp_path):
    root = fixture(tmp_path)
    original = (root / "docs-raw/a.md").read_bytes()
    prepare(root)
    deletion_plan(root)
    checked, phase = module("ingest").check(root, {})
    assert phase == "passed", checked
    receipt, phase = module("ingest").commit(root, {})
    assert phase == "completed" and receipt["deleted"] == ["knowledge/facts.md"]
    assert not (root / "knowledge/facts.md").exists()
    with module("catalog").Catalog(root) as catalog:
        assert catalog.get_file("doc-a")["processed_exists"] is False
    assert module("library").patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}
    (root / "docs-raw/a.md").write_bytes(original)
    selected, phase = module("library").patrol(root, "plan", {})
    assert phase == "needs_ingest" and selected["next_file"]["source_id"] == "doc-a"
    task, phase = module("ingest").scan(root, {"source": "doc-a"})
    assert phase == "prepared" and task["source"]["exists"] is True


def test_shared_card_is_rewritten_from_remaining_document(tmp_path):
    root = fixture(tmp_path, shared=True)
    prepare(root)
    write_plan(root, [("facts", "knowledge/facts.md")])
    (root / ".build/cards/facts.md").write_bytes(card("facts", ["doc-b"], "Power saving."))
    checked, phase = module("ingest").check(root, {})
    assert phase == "passed", checked
    assert module("ingest").commit(root, {})[1] == "completed"
    final = (root / "knowledge/facts.md").read_text()
    assert "doc-a" not in final and "Capacity 32" not in final and "Power saving." in final


def test_withdrawal_can_preserve_existing_legacy_relations_on_inbound_cards_only(tmp_path):
    root = fixture(tmp_path)
    ingest = module("ingest")
    (root / "knowledge/kept.md").write_bytes(card("kept", ["doc-b"], "Power management."))
    legacy = b"relations: [{type: related_to, target_card_id: kept}]\n"
    original = card("links", ["doc-b"], "Advice.", related=["facts"])
    (root / "knowledge/links.md").write_bytes(original.replace(b"---\n", b"---\n" + legacy, 1))
    prepare(root)
    deletion_plan(root)
    write_plan(root, [("links", "knowledge/links.md")])
    candidate = root / ".build/cards/links.md"
    repaired = card("links", ["doc-b"], "Advice.").replace(b"---\n", b"---\n" + legacy, 1)
    candidate.write_bytes(repaired.replace(b"id: kept", b"id: other"))
    assert ingest.check(root, {})[0]["findings"][0]["code"] == "DOCUMENT_DELETION_SCOPE"
    candidate.write_bytes(repaired)
    assert ingest.check(root, {})[1] == "passed"
    assert ingest.commit(root, {})[1] == "completed"
    assert (root / "knowledge/links.md").read_bytes() == repaired


def test_deletion_freezes_incoming_card_refs_and_removes_only_deleted_targets(tmp_path):
    root = fixture(tmp_path)
    ingest = module("ingest")
    (root / "knowledge/links.md").write_bytes(card("links", ["doc-b"], "Advice.", related=["facts", "kept"]))
    (root / "knowledge/kept.md").write_bytes(card("kept", ["doc-b"], "Power management."))
    task = prepare(root)
    assert [item["id"] for item in task["document_deletion"]["link_cards"]] == ["links"]
    deletion_plan(root)
    assert ingest.check(root, {})[0]["findings"][0]["code"] == "UNKNOWN_CARD_REF"
    write_plan(root, [("links", "knowledge/links.md")])
    candidate = root / ".build/cards/links.md"
    candidate.write_bytes(card("links", ["doc-b"], "Advice."))
    assert ingest.check(root, {})[0]["findings"][0]["code"] == "DOCUMENT_DELETION_SCOPE"
    candidate.write_bytes(card("links", ["doc-b"], "Rewritten.", related=["kept"]))
    assert ingest.check(root, {})[0]["findings"][0]["code"] == "DOCUMENT_DELETION_SCOPE"
    candidate.write_bytes(card("links", ["doc-b"], "Advice.", related=["kept"]))
    assert ingest.check(root, {})[1] == "passed"
    late = root / "knowledge/late.md"
    late.write_bytes(card("late", ["doc-b"], "Another link.", related=["facts"]))
    with pytest.raises(ingest.ContractError, match="DOCUMENT_CARD_CHANGED"):
        ingest.commit(root, {})
    late.unlink()
    assert ingest.commit(root, {})[1] == "completed"
    assert not (root / "knowledge/facts.md").exists()
    with module("catalog").Catalog(root) as catalog:
        assert catalog.get_card("links")["card_ref"] == [{"card_id": "kept"}]


def test_deletion_reuses_final_overlay_link_checks(tmp_path):
    root = fixture(tmp_path, inbound=True)
    prepare(root)
    deletion_plan(root)
    checked, phase = module("ingest").check(root, {})
    assert phase == "failed" and any(x["code"] == "BROKEN_CARD_LINK" for x in checked["findings"])
    deletion_plan(root, inbound=True)
    assert module("ingest").check(root, {})[1] == "passed"
    assert module("ingest").commit(root, {})[1] == "completed"


@pytest.mark.parametrize("edit", ["source-restored", "card-edited", "remaining-source-edited", "delete-list-edited"])
def test_deletion_commit_rejects_stale_review(tmp_path, edit):
    root = fixture(tmp_path, shared=True)
    prepare(root)
    write_plan(root, [("facts", "knowledge/facts.md")])
    proposed = card("facts", ["doc-b"], "Power saving.")
    (root / ".build/cards/facts.md").write_bytes(proposed)
    assert module("ingest").check(root, {})[1] == "passed"
    if edit == "source-restored":
        (root / "docs-raw/a.md").write_text("Restored.\n")
    elif edit == "card-edited":
        (root / "knowledge/facts.md").write_bytes(card("facts", ["doc-a", "doc-b"], "Another author's edit."))
    elif edit == "remaining-source-edited":
        (root / "docs-raw/b.md").write_text("Changed evidence.\n")
    else:
        (root / ".build/changes.json").write_text(json.dumps({"delete": ["knowledge/facts.md"]}))
    with pytest.raises(module("ingest").ContractError):
        module("ingest").commit(root, {})


def test_old_missing_document_review_does_not_skip_document_withdrawal(tmp_path):
    root = fixture(tmp_path)
    (root / "docs-raw/a.md").unlink()
    with module("catalog").Catalog(root) as catalog:
        catalog.mark_reference_reviewed("doc-a", None, False)
    selected, phase = module("library").patrol(root, "plan", {})
    assert phase == "needs_ingest" and selected["next_file"]["source_id"] == "doc-a"


def test_retained_card_cannot_keep_withdrawn_document_reference(tmp_path):
    root = fixture(tmp_path, shared=True)
    prepare(root)
    write_plan(root, [])
    checked, phase = module("ingest").check(root, {})
    assert phase == "failed" and any(x["code"] == "DELETED_DOCUMENT_REFERENCED" for x in checked["findings"])


def test_partial_publication_can_retry_same_reviewed_deletion(tmp_path, monkeypatch):
    root = fixture(tmp_path, inbound=True)
    prepare(root)
    deletion_plan(root, inbound=True)
    assert module("ingest").check(root, {})[1] == "passed"
    library = module("library")
    original = library.build_search
    def fail(*args, **kwargs):
        raise OSError("Synthetic index interruption")
    monkeypatch.setattr(library, "build_search", fail)
    with pytest.raises(OSError, match="Synthetic index"):
        module("ingest").commit(root, {})
    assert not (root / "knowledge/facts.md").exists()
    monkeypatch.setattr(library, "build_search", original)
    assert module("ingest").commit(root, {})[1] == "completed"


def test_deletion_commit_requires_p4_even_without_card_candidates(tmp_path):
    root = fixture(tmp_path)
    prepare(root)
    deletion_plan(root)
    with pytest.raises(module("ingest").ContractError, match="DOCUMENT_REVIEW_NOT_CHECKED"):
        module("ingest").commit(root, {})
    assert (root / "knowledge/facts.md").exists()


@pytest.mark.parametrize("tamper", ["task", "material", "unrelated-delete", "unrelated-write"])
def test_fixed_deletion_inputs_and_scope_cannot_be_expanded(tmp_path, tamper):
    root = fixture(tmp_path, shared=True)
    (root / "knowledge/unrelated.md").write_bytes(card("unrelated", ["doc-b"], "Unrelated knowledge."))
    task = prepare(root)
    deletion_plan(root)
    if tamper == "task":
        task["affected_cards"].append({"id": "unrelated", "path": "knowledge/unrelated.md"})
        (root / ".build/task.json").write_text(json.dumps(task))
    elif tamper == "material":
        remaining = task["document_deletion"]["sources"]["doc-b"]["original_ref"]
        (root / remaining).write_text("Invented evidence.")
    elif tamper == "unrelated-delete":
        (root / ".build/changes.json").write_text(json.dumps({"delete": ["knowledge/unrelated.md"]}))
    else:
        write_plan(root, [("unrelated", "knowledge/unrelated.md")])
        (root / ".build/cards/unrelated.md").write_bytes(card("unrelated", ["doc-b"], "Invented replacement."))
    result, phase = module("ingest").check(root, {})
    assert phase == "failed", result
    assert not (root / ".build/document-review-check.json").exists()


def test_new_incoming_link_after_review_prevents_deletion(tmp_path):
    root = fixture(tmp_path)
    prepare(root)
    deletion_plan(root)
    assert module("ingest").check(root, {})[1] == "passed"
    (root / "knowledge/late.md").write_bytes(card("late", ["doc-b"], "See [facts](facts.md)."))
    with pytest.raises(module("ingest").ContractError, match="DOCUMENT_CARD_CHANGED"):
        module("ingest").commit(root, {})


def test_multiple_locators_from_one_document_do_not_count_as_remaining_source(tmp_path):
    root = fixture(tmp_path)
    metadata = {"id": "facts", "doc_ref": [{"doc_id": "doc-a", "line_start": n, "line_end": n}
                                           for n in (1, 3)], "code_ref": []}
    (root / "knowledge/facts.md").write_text("---\n" + yaml.safe_dump(metadata) + "---\n# Facts\n\nCapacity 32.\n")
    prepare(root)
    deletion_plan(root)
    assert module("ingest").check(root, {})[1] == "passed"
    assert module("ingest").commit(root, {})[1] == "completed"


def test_processed_missing_document_with_live_references_is_reopened(tmp_path):
    root = fixture(tmp_path)
    (root / "docs-raw/a.md").unlink()
    with module("catalog").Catalog(root) as catalog:
        catalog.mark_processed("doc-a", None, False)
    selected, phase = module("library").patrol(root, "plan", {})
    assert phase == "needs_ingest" and selected["next_file"]["source_id"] == "doc-a"


def test_document_deletion_task_cannot_be_published_through_maintenance(tmp_path):
    root = fixture(tmp_path)
    prepare(root)
    deletion_plan(root)
    assert module("ingest").check(root, {})[1] == "passed"
    with pytest.raises(module("ingest").ContractError, match="MAINTENANCE_TASK_CHANGED"):
        module("ingest").maintenance_commit(root, {})
    assert (root / "knowledge/facts.md").exists()


def test_deletion_retry_accepts_only_the_system_stamped_checked_candidate(tmp_path, monkeypatch):
    from ingest.test_reference_maintenance import fixture as reference_fixture
    root, _ = reference_fixture(tmp_path)
    document = root / "docs-raw/b.md"
    document.write_text("# B\n\nPower saving.\n")
    with module("catalog").Catalog(root) as catalog:
        catalog.register("raw", "docs-raw/b.md", source_id="doc-b")
        catalog.mark_processed("doc-b", hashlib.sha256(document.read_bytes()).hexdigest())
    original = module("cards_v3").parse_card((root / "knowledge/waiting.md").read_bytes(), "knowledge/waiting.md")
    shared_metadata = {**original["metadata"], "doc_ref": [*original["doc_ref"], {"doc_id": "doc-b", "line_start": 1, "line_end": 3}]}
    (root / "knowledge/waiting.md").write_bytes(("---\n" + yaml.safe_dump(shared_metadata) + "---\n" + original["body"]).encode())
    (root / "docs-raw/design.md").unlink()
    assert module("ingest").scan(root, {"source": "doc-design"})[1] == "prepared"
    original = module("cards_v3").parse_card((root / "knowledge/waiting.md").read_bytes(), "knowledge/waiting.md")
    metadata = {**original["metadata"], "doc_ref": [{"doc_id": "doc-b", "line_start": 1, "line_end": 3}]}
    proposed = ("---\n" + yaml.safe_dump(metadata) + "---\n# Waiting\n\nPower saving.\n").encode()
    write_plan(root, [("waiting", "knowledge/waiting.md")])
    (root / ".build/cards/waiting.md").write_bytes(proposed)
    (root / ".build/changes.json").write_text(json.dumps({"delete": ["knowledge/independent.md"]}))
    checked, phase = module("ingest").check(root, {})
    assert phase == "passed", checked
    library = module("library")
    normal = library.build_search
    def fail(*args, **kwargs):
        raise OSError("Synthetic stamped-card interruption")
    monkeypatch.setattr(library, "build_search", fail)
    with pytest.raises(OSError, match="Synthetic stamped"):
        module("ingest").commit(root, {})
    assert (root / "knowledge/waiting.md").read_bytes() != proposed
    assert b"evidence_version" in (root / "knowledge/waiting.md").read_bytes()
    monkeypatch.setattr(library, "build_search", normal)
    assert module("ingest").commit(root, {})[1] == "completed"


def test_document_restored_during_p1_cannot_be_fixed_as_a_deletion(tmp_path, monkeypatch):
    root = fixture(tmp_path)
    document = root / "docs-raw/a.md"
    original = document.read_bytes()
    document.unlink()
    deletion = module("document_deletion")
    prepare_event = deletion.prepare
    def restore_before_fixing(root, task):
        document.write_bytes(original)
        return prepare_event(root, task)
    monkeypatch.setattr(deletion, "prepare", restore_before_fixing)
    with pytest.raises(module("ingest").ContractError, match="SOURCE_CHANGED"):
        module("ingest").scan(root, {"source": "doc-a"})


def test_last_original_document_cannot_be_replaced_to_bypass_required_deletion(tmp_path):
    root = fixture(tmp_path)
    prepare(root)
    write_plan(root, [("facts", "knowledge/facts.md")])
    (root / ".build/cards/facts.md").write_bytes(card("facts", ["doc-b"], "An unrelated replacement theme."))
    result, phase = module("ingest").check(root, {})
    assert phase == "failed" and any(item["code"] == "DOCUMENT_DELETION_REQUIRED" for item in result["findings"])


def test_shared_card_cannot_add_an_unfixed_document_during_withdrawal(tmp_path):
    root = fixture(tmp_path, shared=True)
    path = root / "docs-raw/c.md"
    path.write_text("# C\n\nUnreviewed third source.\n")
    with module("catalog").Catalog(root) as catalog:
        catalog.register("raw", "docs-raw/c.md", source_id="doc-c")
        catalog.mark_processed("doc-c", hashlib.sha256(path.read_bytes()).hexdigest())
    prepare(root)
    write_plan(root, [("facts", "knowledge/facts.md")])
    (root / ".build/cards/facts.md").write_bytes(card("facts", ["doc-b", "doc-c"], "Expanded theme."))
    result, phase = module("ingest").check(root, {})
    assert phase == "failed" and any(item["code"] == "DOCUMENT_DELETION_SCOPE" for item in result["findings"])


@pytest.mark.parametrize("change", ["unrelated-paragraph", "inserted-paragraph"])
@pytest.mark.parametrize("newline", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_incoming_link_repair_cannot_rewrite_unrelated_content(tmp_path, change, newline):
    root = fixture(tmp_path, inbound=True)
    (root / "knowledge/links.md").write_bytes(card("links", ["doc-b"], "A stable unrelated paragraph.\n\nSee [facts](facts.md).").replace(b"\n", newline))
    prepare(root)
    deletion_plan(root, inbound=True)
    text = "A stable unrelated paragraph.\n\nFacts were withdrawn."
    if change == "unrelated-paragraph":
        text = "A changed unrelated paragraph.\n\nFacts were withdrawn."
    elif change == "inserted-paragraph":
        text += "\n\nA new unrelated assertion."
    candidate = card("links", ["doc-b"], text).replace(b"\n", newline)
    (root / ".build/cards/links.md").write_bytes(candidate)
    result, phase = module("ingest").check(root, {})
    assert phase == "failed" and any(item["code"] == "DOCUMENT_DELETION_SCOPE" for item in result["findings"]), result


def test_crlf_incoming_link_repair_preserves_other_paragraphs(tmp_path):
    root = fixture(tmp_path, inbound=True)
    original = card("links", ["doc-b"], "A stable unrelated paragraph.\n\nSee [facts](facts.md).")
    (root / "knowledge/links.md").write_bytes(original.replace(b"\n", b"\r\n"))
    prepare(root)
    deletion_plan(root, inbound=True)
    proposed = card("links", ["doc-b"], "A stable unrelated paragraph.\n\nFacts were withdrawn.")
    (root / ".build/cards/links.md").write_bytes(proposed.replace(b"\n", b"\r\n"))
    result, phase = module("ingest").check(root, {})
    assert phase == "passed", result
    assert module("ingest").commit(root, {})[1] == "completed"


@pytest.mark.parametrize("tamper", ["strip-deletion-and-fake-present", "change-source-id"])
def test_fixed_document_deletion_cannot_be_downgraded_to_ordinary_ingest(tmp_path, tamper):
    root = fixture(tmp_path)
    task = prepare(root)
    write_plan(root, [("facts", "knowledge/facts.md")])
    (root / ".build/cards/facts.md").write_bytes(card("facts", ["doc-b"], "Unrelated replacement theme."))
    task.pop("document_deletion")
    task["source"]["exists"] = True
    task["source"]["hash"] = task["source"]["processed_hash"]
    if tamper == "change-source-id":
        with module("catalog").Catalog(root) as catalog:
            task["source"] = {**catalog.get_file("doc-b"), "hash": catalog.get_file("doc-b")["processed_hash"],
                              "source_id": "doc-b", "doc_id": "doc-b", "exists": True, "change": "modified"}
    (root / ".build/task.json").write_text(json.dumps(task))
    result, phase = module("ingest").check(root, {})
    assert phase == "failed" and any(item["code"] == "DOCUMENT_DELETION_CHANGED" for item in result["findings"]), result
    with pytest.raises(module("ingest").ContractError, match="DOCUMENT_DELETION_CHANGED"):
        module("ingest").commit(root, {})
    assert "Capacity 32" in (root / "knowledge/facts.md").read_text()


@pytest.mark.parametrize("field", [{}, {"event_id": "forged"}])
def test_ordinary_ingest_cannot_forge_a_deletion_event(tmp_path, field):
    root = fixture(tmp_path)
    task, phase = module("ingest").scan(root, {"source": "doc-a", "reprocess": True})
    assert phase == "prepared", task
    task["document_deletion"] = field
    (root / ".build/task.json").write_text(json.dumps(task))
    write_plan(root, [])
    result, phase = module("ingest").check(root, {})
    assert phase == "failed" and any(item["code"] == "DOCUMENT_DELETION_CHANGED" for item in result["findings"]), result
    with pytest.raises(module("ingest").ContractError, match="DOCUMENT_DELETION_CHANGED"):
        module("ingest").commit(root, {"reason": "Forged deletion flag."})
