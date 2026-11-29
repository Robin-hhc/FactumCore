"""Real public CLI deletion cycle; content decisions are synthetic fixture inputs."""

import json

import yaml

from integration import test_single_file_cli as cli_support
from support.contracts import write_plan


knowledge = cli_support.knowledge
invoke = cli_support.invoke


def draft(root, identity, docs, body):
    path = root / (".build/cards/" + identity + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + yaml.safe_dump({"id": identity, "doc_ref": [
        {"doc_id": doc, "line_start": 1, "line_end": 3} for doc in docs], "code_ref": []})
        + "---\n# " + identity + "\n\n" + body + "\n", encoding="utf-8")


def checked_publish(root, *, reason=None):
    status, checked = invoke(root, "ingest", "check")
    assert status == 0 and checked["phase"] == "passed", checked
    status, receipt = invoke(root, "ingest", "commit", request={"reason": reason} if reason else None)
    assert status == 0 and receipt["phase"] == "completed", receipt
    return receipt["data"]


def test_deleted_document_uses_p_lane_and_updates_retrieval(knowledge):
    root = knowledge
    original = b"# A\n\nCapacity32.\n"
    for identity, content in (("a", original), ("b", b"# B\n\nPower saving.\n")):
        (root / ("docs-raw/specs/" + identity + ".md")).write_bytes(content)
        status, registered = invoke(root, "source", "register", request={
            "path": "docs-raw/specs/" + identity + ".md", "source_id": "doc-" + identity})
        assert status == 0, registered
    status, task = invoke(root, "ingest", "scan", request={"source": "doc-a"})
    assert status == 0 and task["phase"] == "prepared", task
    write_plan(root, [(identity, "knowledge/" + identity + ".md") for identity in ("sole", "shared", "links")])
    draft(root, "sole", ["doc-a"], "Capacity32.")
    draft(root, "shared", ["doc-a", "doc-b"], "Capacity32. Power saving.")
    draft(root, "links", ["doc-b"], "See [capacity](sole.md).")
    checked_publish(root)
    assert invoke(root, "ingest", "scan", request={"source": "doc-b"})[0] == 0
    write_plan(root, [])
    checked_publish(root, reason="Synthetic fixture assessed B; all documented facts already present.")

    (root / "docs-raw/specs/a.md").unlink()
    status, selection = invoke(root, "patrol", "plan")
    assert status == 0 and selection["phase"] == "needs_ingest", selection
    assert selection["data"]["next_file"]["change"] == "deleted"
    status, task = invoke(root, "ingest", "scan", request={"source": "doc-a"})
    assert status == 0 and task["data"]["task_type"] == "document_ingest", task
    assert task["data"]["source"]["exists"] is False
    write_plan(root, [(identity, "knowledge/" + identity + ".md") for identity in ("shared", "links")])
    draft(root, "shared", ["doc-b"], "Power saving.")
    draft(root, "links", ["doc-b"], "Capacity information was withdrawn.")
    (root / ".build/changes.json").write_text(json.dumps({"delete": ["knowledge/sole.md"]}))
    receipt = checked_publish(root)
    assert receipt["deleted"] == ["knowledge/sole.md"] and receipt["source_complete"] is True
    assert not (root / "knowledge/sole.md").exists()
    status, found = invoke(root, "search", "Capacity32")
    assert status == 0 and found["data"]["matches"] == [], found
    status, found = invoke(root, "search", "Power saving")
    assert status == 0 and any(item["card_id"] == "shared" for item in found["data"]["matches"]), found
    assert invoke(root, "patrol", "plan")[1]["phase"] in {"unchanged", "needs_reindex"}
    (root / "docs-raw/specs/a.md").write_bytes(original)
    status, selection = invoke(root, "patrol", "plan")
    assert status == 0 and selection["phase"] == "needs_ingest", selection
    assert selection["data"]["next_file"]["source_id"] == "doc-a"
