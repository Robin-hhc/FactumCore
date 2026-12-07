"""Codespec selection through real CLI calls with synthetic author decisions.

These checks exercise scan/check/commit, source navigation and patrol routing;
they do not execute a model or replace independent content-quality review.
"""

import json

import yaml

from integration import test_document_deletion_cli as deletion_support
from integration import test_ingest_cycle_cli as cycle_support
from integration import test_single_file_cli as cli_support
from support.contracts import write_plan


knowledge = cli_support.knowledge
invoke = cli_support.invoke


def write_document(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def registered_paths(root):
    status, report = invoke(root, "source", "list")
    assert status == 0, report
    return {row["path"] for row in report["data"]["files"]}


def test_public_scan_drains_only_delta_documents_for_multiple_features(knowledge):
    expected = {
        f"docs-raw/codespec/{feature}/sdd/{name}"
        for feature in ("roaming", "wifi-qos-2027")
        for name in ("delta-design.md", "delta-spec.md")
    }
    excluded = {
        "docs-raw/codespec/roaming/sdd/tasks.md",
        "docs-raw/codespec/roaming/sdd/proposal.md",
        "docs-raw/codespec/roaming/sdd/spec.md",
        "docs-raw/codespec/roaming/design/delta-design.md",
        "docs-raw/codespec/README.md",
    }
    originals = [write_document(knowledge, relative, "# Synthetic SDD\n\nA proposed requirement.\n")
                 for relative in expected | excluded]
    before = {path: path.read_bytes() for path in originals}
    selected = []

    for _ in range(len(expected) + 1):
        status, result = invoke(knowledge, "ingest", "scan")
        assert status == 0, result
        if result["phase"] == "unchanged":
            assert result["data"]["pending"] == 0
            break
        assert result["phase"] == "prepared", result
        task = result["data"]
        selected.append(task["source"]["path"])
        receipt = cycle_support.publish_selected(knowledge, task)
        assert receipt["source_complete"] is True, receipt
    else:
        raise AssertionError("The finite codespec fixture did not drain")

    assert len(selected) == len(expected) and set(selected) == expected
    assert registered_paths(knowledge) == expected
    assert {path: path.read_bytes() for path in originals} == before


def test_allowed_delta_deletion_and_restore_keep_the_document_ingest_lane(knowledge):
    relative = "docs-raw/codespec/roaming/sdd/delta-spec.md"
    original = b"# Delta spec\n\nCodespecCapacity32.\n"
    path = write_document(knowledge, relative, original.decode())
    status, registered = invoke(knowledge, "source", "register", request={
        "path": relative, "source_id": "doc-sdd-spec"})
    assert status == 0, registered
    status, task = invoke(knowledge, "ingest", "scan", request={"source": "doc-sdd-spec"})
    assert status == 0 and task["phase"] == "prepared", task
    write_plan(knowledge, [("sdd-capacity", "knowledge/sdd-capacity.md")])
    deletion_support.draft(knowledge, "sdd-capacity", ["doc-sdd-spec"], "CodespecCapacity32.")
    deletion_support.checked_publish(knowledge)

    path.unlink()
    status, planned = invoke(knowledge, "patrol", "plan")
    assert status == 0 and planned["phase"] == "needs_ingest", planned
    assert planned["data"]["next_file"] == {
        "source_id": "doc-sdd-spec", "kind": "raw", "path": relative,
        "change": "deleted", "task_type": "document_ingest"}
    status, task = invoke(knowledge, "ingest", "scan", request={"source": "doc-sdd-spec"})
    assert status == 0 and task["data"]["task_type"] == "document_ingest", task
    assert task["data"]["source"]["exists"] is False
    write_plan(knowledge, [])
    (knowledge / ".build/changes.json").write_text(
        json.dumps({"delete": ["knowledge/sdd-capacity.md"]}), encoding="utf-8")
    receipt = deletion_support.checked_publish(knowledge)
    assert receipt["deleted"] == ["knowledge/sdd-capacity.md"]
    assert receipt["source_complete"] is True
    assert not (knowledge / "knowledge/sdd-capacity.md").exists()
    status, found = invoke(knowledge, "search", "CodespecCapacity32")
    assert status == 0 and found["data"]["matches"] == [], found

    path.write_bytes(original)
    status, planned = invoke(knowledge, "patrol", "plan")
    assert status == 0 and planned["phase"] == "needs_ingest", planned
    assert planned["data"]["next_file"]["source_id"] == "doc-sdd-spec"
    assert planned["data"]["next_file"]["task_type"] == "document_ingest"
    status, task = invoke(knowledge, "ingest", "scan", request={"source": "doc-sdd-spec"})
    assert status == 0 and task["data"]["source"]["exists"] is True, task
    write_plan(knowledge, [("sdd-capacity", "knowledge/sdd-capacity.md")])
    deletion_support.draft(knowledge, "sdd-capacity", ["doc-sdd-spec"], "CodespecCapacity32.")
    deletion_support.checked_publish(knowledge)
    status, found = invoke(knowledge, "search", "CodespecCapacity32")
    assert status == 0 and [row["card_id"] for row in found["data"]["matches"]] == ["sdd-capacity"], found
    assert path.read_bytes() == original


def test_excluded_legacy_source_stays_readable_without_false_card_deletion(knowledge):
    relative = "docs-raw/codespec/roaming/sdd/tasks.md"
    original = write_document(knowledge, relative, "# Legacy tasks\n\nRetainedLegacyTasksFact.\n")
    status, registered = invoke(knowledge, "source", "register", request={
        "path": relative, "source_id": "doc-legacy-tasks"})
    assert status == 0, registered
    card = knowledge / "knowledge/legacy-tasks.md"
    metadata = {"id": "legacy-tasks", "doc_ref": [
        {"doc_id": "doc-legacy-tasks", "line_start": 1, "line_end": 3}], "code_ref": []}
    card.write_text("---\n" + yaml.safe_dump(metadata)
                    + "---\n# Retained legacy card\n\nRetainedLegacyTasksFact.\n", encoding="utf-8")
    status, indexed = invoke(knowledge, "maintain", "reindex")
    assert status == 0, indexed
    card_before = card.read_bytes()
    lock = knowledge / "governance/sources.lock.yaml"
    lock_before = lock.read_bytes()
    original_before = original.read_bytes()
    status, resolved = invoke(knowledge, "source", "resolve", request={"source_id": "doc-legacy-tasks"})
    assert status == 0, resolved
    assert (knowledge / resolved["data"]["original_ref"]).read_bytes() == original_before

    for selected in (relative, "doc-legacy-tasks"):
        status, report = invoke(knowledge, "ingest", "scan", request={"source": selected})
        assert status != 0 and report["diagnostics"][0]["code"] == "SOURCE_EXCLUDED_FROM_SCAN", report
    assert original.read_bytes() == original_before
    original.unlink()
    status, planned = invoke(knowledge, "patrol", "plan")
    assert status == 0 and planned["phase"] in {"unchanged", "needs_reindex"}, planned
    assert planned["data"]["pending"] == 0
    status, scanned = invoke(knowledge, "ingest", "scan")
    assert status == 0 and scanned["phase"] == "unchanged", scanned
    assert scanned["data"]["pending"] == 0
    assert not (knowledge / ".build/task.json").exists()
    assert card.read_bytes() == card_before and lock.read_bytes() == lock_before
    status, found = invoke(knowledge, "search", "RetainedLegacyTasksFact")
    assert status == 0 and [row["card_id"] for row in found["data"]["matches"]] == ["legacy-tasks"], found
