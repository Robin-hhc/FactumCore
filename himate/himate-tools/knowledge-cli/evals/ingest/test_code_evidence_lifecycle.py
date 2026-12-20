"""Public contract regression for captured evidence and two maintenance lanes."""

import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "support"))
from contracts import module, write_plan


def fixture(tmp_path):
    project = tmp_path / "project"
    root = project / "himate/library"
    for name in ("docs-raw", "knowledge", "governance"):
        (root / name).mkdir(parents=True)
    code = project / "code/wifi/wait.c"
    code.parent.mkdir(parents=True)
    code.write_bytes(b"int wait_reply(void) {\n    return 5;\n}\n")
    (root / "config.yml").write_text(yaml.safe_dump({
        "schema_version": "2.0", "workspace_id": "evidence-fixture", "code_root": "../../code",
        "modules": [{"path": "wifi", "chips": ["chip12"], "sides": ["host"]}],
    }), encoding="utf-8")
    document = root / "docs-raw/design.md"
    document.write_text("# Waiting\n\nWait for a reply.\n", encoding="utf-8")
    with module("catalog").Catalog(root) as catalog:
        catalog.register("raw", "docs-raw/design.md", source_id="doc-design")
        catalog.register("code", "code/wifi/wait.c", source_id="code-wait")
        catalog.mark_processed("doc-design", hashlib.sha256(document.read_bytes()).hexdigest())
    (root / "knowledge/waiting.md").write_bytes(card())
    return root, code


def card(body="Wait for a reply.", references=None):
    metadata = {"id": "waiting", "doc_ref": [{"doc_id": "doc-design", "line_start": 1, "line_end": 3}],
                "code_ref": references if references is not None else [
                    {"code_id": "code-wait", "line_start": 1, "line_end": 3, "symbol": "wait_reply"}]}
    return ("---\n" + yaml.safe_dump(metadata, sort_keys=False) + "---\n# Waiting\n\n" + body + "\n").encode()


def parsed(root):
    return module("cards_v3").parse_card((root / "knowledge/waiting.md").read_bytes(), "knowledge/waiting.md")


def confirm(root):
    ingest = module("ingest")
    task, phase = ingest.maintenance_prepare(root, {"source": "code-wait"})
    assert phase == "prepared", task
    write_plan(root, [])
    checked, phase = ingest.maintenance_check(root, {})
    assert phase == "passed", checked
    receipt, phase = ingest.maintenance_commit(root, {"reason": "Actual current code and the card were independently checked."})
    assert phase == "completed", receipt
    return parsed(root)["code_ref"][0]["evidence_version"]


@pytest.mark.parametrize("reader", ["direct", "pinned", "published"])
def test_reading_hides_reference_versions_without_changing_stored_evidence(tmp_path, reader):
    root, _ = fixture(tmp_path)
    version = confirm(root)
    original = (root / "knowledge/waiting.md").read_bytes()
    registered = (root / "governance/sources.lock.yaml").read_bytes()
    expected = parsed(root)
    library, panel = module("library"), module("panel")
    library.patrol(root, "reindex", {})
    overview, _ = panel.run(root, "overview", {})
    request = {"card_id": "waiting"}
    if reader != "direct":
        request["view_revision"] = overview["view_revision"]
    if reader == "published":
        result, phase = panel.run(root, "read", request)
    else:
        result, phase = library.query(root, request, read=True)

    assert phase == "read"
    assert result["body"] == expected["body"]
    assert result["doc_ref"] == [
        {**reference, **({"source_version": "current"} if reader != "direct" else {})}
        for reference in expected["doc_ref"]
    ]
    public_reference = {key: value for key, value in expected["code_ref"][0].items()
                        if key != "evidence_version"}
    assert result["code_ref"] == [{**public_reference, **(
        {"source_version": "current"} if reader != "direct" else {})}]
    assert result["metadata"]["code_ref"] == [public_reference]
    assert result["metadata"]["doc_ref"] == expected["metadata"]["doc_ref"]
    if reader != "direct":
        assert result["view_revision"] == overview["view_revision"]
    assert (root / "knowledge/waiting.md").read_bytes() == original
    assert (root / "governance/sources.lock.yaml").read_bytes() == registered
    with module("catalog").Catalog.open(root) as catalog:
        assert catalog.get_card("waiting")["code_ref"][0]["evidence_version"] == version
        references = catalog.reference_rows("code-wait")
        assert [(identity, json.loads(reference)["evidence_version"])
                for identity, reference in references] == [("waiting", version)]


def test_existing_published_details_are_filtered_without_reindex_or_snapshot_changes(tmp_path):
    root, code = fixture(tmp_path)
    version = confirm(root)
    evidence = root / "logs/evidence/retained-code.bin"
    evidence.parent.mkdir(parents=True)
    evidence.write_bytes(code.read_bytes())
    registry_path = root / "governance/sources.lock.yaml"
    registry = yaml.safe_load(registry_path.read_bytes())
    registry["snapshots"].append({
        "source_id": "code-wait", "snapshot_id": "retained-code",
        "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(), "bytes": evidence.stat().st_size,
        "recovery": {"method": "evidence_object", "path": "logs/evidence/retained-code.bin"},
        "extraction": {"extractor": "code-utf8:1"},
    })
    registry_path.write_text(yaml.safe_dump(registry, sort_keys=False), encoding="utf-8")
    current = parsed(root)["code_ref"][0]
    (root / "knowledge/waiting.md").write_bytes(card(references=[
        current, {**current, "snapshot_id": "retained-code"},
    ]))
    module("library").patrol(root, "reindex", {})
    panel = module("panel")
    overview, _ = panel.run(root, "overview", {})
    with sqlite3.connect(root / "artifacts/knowledge.sqlite") as database:
        stored = database.execute("SELECT detail FROM panel_cards WHERE id='waiting'").fetchone()[0]
        detail = json.loads(stored)
        state = database.execute("SELECT version,overview FROM panel_state").fetchone()
    assert detail["code_ref"][0]["evidence_version"] == version
    assert detail["code_ref"][1]["snapshot_id"] == "retained-code"
    assert detail["code_ref"][1]["source_version"] == "bound"
    assert detail["code_ref"][1]["source_sha256"] == hashlib.sha256(evidence.read_bytes()).hexdigest()

    result = panel.read_card(root, "waiting", overview["view_revision"])

    assert result["code_ref"] == [
        {key: value for key, value in reference.items() if key != "evidence_version"}
        for reference in detail["code_ref"]
    ]
    assert result["metadata"]["code_ref"] == [
        {key: value for key, value in reference.items() if key != "evidence_version"}
        for reference in detail["metadata"]["code_ref"]
    ]
    assert result["body"] == detail["body"]
    assert result["view_revision"] == overview["view_revision"]
    with sqlite3.connect(root / "artifacts/knowledge.sqlite") as database:
        assert database.execute("SELECT detail FROM panel_cards WHERE id='waiting'").fetchone()[0] == stored
        assert database.execute("SELECT version,overview FROM panel_state").fetchone() == state
    assert parsed(root)["code_ref"][0]["evidence_version"] == version


@pytest.mark.parametrize("change", ["relocated", "changed"])
def test_reading_does_not_remove_baseline_needed_by_later_maintenance(tmp_path, change):
    root, code = fixture(tmp_path)
    version = confirm(root)
    result, _ = module("library").query(root, {"card_id": "waiting"}, read=True)
    assert "evidence_version" not in result["code_ref"][0]
    if change == "changed":
        code.write_bytes(code.read_bytes().replace(b"return 5", b"return 8"))
        assert confirm(root) != version
    else:
        code.write_bytes(b"// header\n" + code.read_bytes())
        ingest = module("ingest")
        task, phase = ingest.maintenance_prepare(root, {"source": "code-wait"})
        assert phase == "mechanical_prepared", task
        assert ingest.maintenance_commit(root, {})[1] == "completed"
        reference = parsed(root)["code_ref"][0]
        assert reference["evidence_version"] == version
        assert (reference["line_start"], reference["line_end"]) == (2, 4)
    assert module("library").patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}


def test_semantic_zero_body_change_establishes_reference_version(tmp_path):
    root, _ = fixture(tmp_path)
    body = parsed(root)["body"]
    version = confirm(root)
    assert version and parsed(root)["body"] == body
    assert module("library").patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}


def test_ingest_captures_checked_code_version_without_extra_governance(tmp_path):
    root, _ = fixture(tmp_path)
    ingest = module("ingest")
    task, phase = ingest.scan(root, {"source": "doc-design", "reprocess": True})
    assert phase == "prepared", task
    write_plan(root, [("waiting", "knowledge/waiting.md")])
    (root / ".build/cards/waiting.md").write_bytes(card())
    checked, phase = ingest.check(root, {})
    assert phase == "passed", checked
    assert ingest.commit(root, {})[1] == "completed"
    assert parsed(root)["code_ref"][0]["evidence_version"]
    assert module("library").patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}


def test_ingest_rejects_code_changed_after_p4_before_any_card_write(tmp_path):
    root, code = fixture(tmp_path)
    ingest = module("ingest")
    ingest.scan(root, {"source": "doc-design", "reprocess": True})
    write_plan(root, [("waiting", "knowledge/waiting.md")])
    (root / ".build/cards/waiting.md").write_bytes(card("A reviewed replacement."))
    assert ingest.check(root, {})[1] == "passed"
    original = (root / "knowledge/waiting.md").read_bytes()
    code.write_bytes(code.read_bytes().replace(b"return 5", b"return 8"))
    with pytest.raises(ingest.ContractError, match="CODE_EVIDENCE_CHANGED|SOURCE_CHANGED"):
        ingest.commit(root, {})
    assert (root / "knowledge/waiting.md").read_bytes() == original


def test_unrelated_file_content_does_not_create_semantic_work(tmp_path):
    root, code = fixture(tmp_path)
    confirm(root)
    code.write_bytes(code.read_bytes() + b"\nint unrelated = 3;\n")
    assert module("library").patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}


def test_relocated_reference_uses_mechanical_lane_without_semantic_marker(tmp_path):
    root, code = fixture(tmp_path)
    version = confirm(root)
    original_body = parsed(root)["body"]
    code.write_bytes(b"// header\n\n" + code.read_bytes())
    ingest = module("ingest")
    task, phase = ingest.maintenance_prepare(root, {"source": "code-wait"})
    assert phase == "mechanical_prepared", task
    assert task["mode"] == "mechanical"
    assert not (root / ".build/maintenance-review-check.json").exists()
    assert (root / task["mechanical_check_ref"]).is_file()
    receipt, phase = ingest.maintenance_commit(root, {})
    assert phase == "completed" and receipt["mode"] == "mechanical"
    result = parsed(root)
    assert result["body"] == original_body
    assert result["code_ref"][0]["line_start"] == 3
    assert result["code_ref"][0]["line_end"] == 5
    assert result["code_ref"][0]["evidence_version"] == version


def test_mechanical_lane_cannot_modify_body_even_with_rebuilt_marker(tmp_path):
    root, code = fixture(tmp_path)
    confirm(root)
    code.write_bytes(b"// header\n" + code.read_bytes())
    ingest = module("ingest")
    task, phase = ingest.maintenance_prepare(root, {"source": "code-wait"})
    assert phase == "mechanical_prepared", task
    draft = root / ".build/cards/waiting.md"
    draft.write_bytes(draft.read_bytes().replace(b"Wait for a reply.", b"Unreviewed semantic replacement."))
    original = (root / "knowledge/waiting.md").read_bytes()
    with pytest.raises(ingest.ContractError, match="MECHANICAL|MAINTENANCE"):
        ingest.maintenance_commit(root, {})
    assert (root / "knowledge/waiting.md").read_bytes() == original


def test_shared_library_uses_registered_code_even_from_a_different_project(tmp_path, monkeypatch):
    root, code = fixture(tmp_path)
    version = confirm(root)
    other = tmp_path / "project-c"
    local = other / "code/wifi/wait.c"
    local.parent.mkdir(parents=True)
    local.write_bytes(code.read_bytes().replace(b"return 5", b"return 9"))
    monkeypatch.chdir(other)
    card_file = root / "knowledge/waiting.md"
    lock = root / "governance/sources.lock.yaml"
    original = (card_file.read_bytes(), lock.read_bytes())
    patrol = module("library").patrol
    assert patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}
    assert (card_file.read_bytes(), lock.read_bytes()) == original

    # Changing the registered source must be detected even when the caller's
    # workspace has the old, apparently clean version of the same relative file.
    local.write_bytes(code.read_bytes())
    code.write_bytes(code.read_bytes().replace(b"return 5", b"return 8"))
    assert patrol(root, "plan", {})[1] == "needs_maintenance"
    assert confirm(root) != version
    assert b"return 5" in local.read_bytes()
    assert patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}


def test_changed_fragment_requires_semantic_lane_and_new_confirmation(tmp_path):
    root, code = fixture(tmp_path)
    before = confirm(root)
    code.write_bytes(code.read_bytes().replace(b"return 5", b"return 8"))
    after = confirm(root)
    assert after != before
    assert module("library").patrol(root, "plan", {})[1] in {"unchanged", "needs_reindex"}


def test_defer_does_not_confirm_changed_evidence(tmp_path):
    root, code = fixture(tmp_path)
    before = confirm(root)
    code.write_bytes(code.read_bytes().replace(b"return 5", b"return 8"))
    ingest = module("ingest")
    ingest.maintenance_prepare(root, {"source": "code-wait"})
    assert ingest.maintenance_commit(root, {"defer": True, "reason": "Missing applicability evidence."})[1] == "deferred"
    assert parsed(root)["code_ref"][0]["evidence_version"] == before
    assert module("library").patrol(root, "plan", {})[1] == "needs_maintenance"
