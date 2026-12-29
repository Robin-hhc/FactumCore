"""Cross-process ownership, interrupted publication and isolation of user roots."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from integration import test_single_file_cli as public


knowledge = public.knowledge
RUN = "run-A"
BUSY = "KNOWLEDGE_INGEST_BUSY"
STALE = "KNOWLEDGE_WORKFLOW_STALE"
RECOVERY = "KNOWLEDGE_WORKFLOW_RECOVERY_REQUIRED"


@pytest.fixture(autouse=True)
def environment(tmp_path, monkeypatch):
    monkeypatch.delenv("HIMATE_KNOWLEDGE_RUN_ID", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


def cli(root, *words, owner=RUN, error=None, request=None):
    flags = ("--run-id", owner) if owner else ()
    code, report = public.invoke(root, *words, *flags, request=request)
    if error:
        assert code == 2 and report["diagnostics"][0]["code"] == error, report
    else:
        assert code == 0, report
    return report["data"]


def prepare(root, *, owner=RUN):
    path = "docs-raw/specs/aa.md"
    (root / path).write_bytes(b"# Test\nA complete release.\n")
    task = cli(root, "ingest", "scan", "--source", path, owner=owner)
    header = {"id": "first", "doc_ref": [{"doc_id": task["source"]["doc_id"],
                                         "line_start": 1, "line_end": 2}], "code_ref": []}
    card = ("---\n" + yaml.safe_dump(header) + "---\n# First\n\nA complete release.\n").encode()
    (root / ".build/cards/first.md").write_bytes(card)
    (root / ".build/plan.md").write_bytes(
        b"---\ncards:\n- id: first\n  path: knowledge/first.md\n---\nKeep the complete release.\n")
    cli(root, "ingest", "check", owner=owner)
    return card


def test_ownership_resists_interleaved_scans_and_stale_responses(knowledge):
    root = knowledge
    receipt = cli(root, "workflow", "claim", request={})
    assert receipt["state"] == "active" and receipt["owned"]
    assert cli(root, "workflow", "claim") == receipt
    cli(root, "maintain", "reindex", owner=None, request={"initialize_only": True}, error=BUSY)
    assert not (root / "artifacts/knowledge.sqlite").exists()
    card = prepare(root)
    current = cli(root, "workflow", "status")
    assert current["state"] == "pending" and current["can_discard"]
    assert cli(root, "workflow", "status", owner="run-B")["owned"] is False
    for group, action in [("ingest", "scan"), ("maintain", "prepare"), ("patrol", "sync"), ("repo", "commit"),
                          ("workflow", "release"), ("workflow", "discard"), ("workflow", "claim"), ("apply", "")]:
        cli(root, group, *([action] if action else []), owner="run-B", error=BUSY)
    cli(root, "workflow", "release", error=RECOVERY)
    cli(root, "ingest", "scan", error=BUSY)
    cli(root, "patrol", "complete")
    cli(root, "ingest", "commit")
    assert (root / "knowledge/first.md").read_bytes() == card
    assert cli(root, "ingest", "scan")["pending"] == 0
    assert cli(root, "workflow", "release")["state"] == "idle"
    cli(root, "workflow", "claim", owner="run-B")
    cli(root, "ingest", "scan", error=STALE)
    cli(root, "workflow", "discard", error=STALE)
    assert cli(root, "workflow", "status", owner="run-B")["owned"]


def test_anonymous_and_host_runs_cannot_replace_staging(knowledge, monkeypatch):
    card = prepare(knowledge, owner=None)
    cli(knowledge, "maintain", "reindex", owner=None, request={"initialize_only": True}, error=BUSY)
    cli(knowledge, "ingest", "scan", owner=None, error=BUSY)
    cli(knowledge, "workflow", "claim", error=BUSY)
    assert (knowledge / ".build/cards/first.md").read_bytes() == card
    assert cli(knowledge, "workflow", "discard", owner=None)["state"] == "idle"
    assert not (knowledge / "knowledge/first.md").exists()
    assert (knowledge / "docs-raw/specs/aa.md").is_file()
    monkeypatch.setenv("HIMATE_KNOWLEDGE_RUN_ID", "run-host")
    assert cli(knowledge, "workflow", "claim", owner=None)["owned"]
    cli(knowledge, "workflow", "discard", error="ARGUMENT_CONFLICT")


def test_deferred_legacy_patrol_can_reindex_but_cannot_sync_external_changes(knowledge):
    root = knowledge
    draft = prepare(root, owner=None)
    cli(root, "ingest", "commit", owner=None, request={"defer": True, "reason": "Need additional evidence."})
    task = (root / ".build/task.json").read_bytes()
    assert cli(root, "patrol", "sync", owner=None)["synchronized"] is False
    cli(root, "patrol", "plan", owner=None)
    cli(root, "patrol", "reindex", owner=None)
    cli(root, "patrol", "sync", owner=None, request={"sync": {"argv": ["invalid"], "cwd": str(root)}}, error=BUSY)
    cli(root, "patrol", "reindex", owner="run-B", error=BUSY)
    assert (root / ".build/task.json").read_bytes() == task
    assert (root / ".build/cards/first.md").read_bytes() == draft
    assert not (root / "knowledge/first.md").exists()
    assert cli(root, "library", "overview", owner=None)["card_count"] == 0
    cli(root, "ingest", "commit", owner=None)
    assert (root / "knowledge/first.md").read_bytes() == draft


def test_parallel_claims_have_exactly_one_winner_and_distinct_roots_do_not_block(knowledge):
    def claim(owner):
        return public.invoke(knowledge, "workflow", "claim", "--run-id", owner)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(claim, ["run-A", "run-B"]))
    assert sorted(code for code, _ in results) == [0, 2]
    assert next(result for code, result in results if code)["diagnostics"][0]["code"] == BUSY
    other = knowledge.parent / "other"
    (other / "knowledge").mkdir(parents=True)
    (other / "docs-raw").mkdir()
    (other / "config.yml").write_bytes((knowledge / "config.yml").read_bytes())
    assert cli(other, "workflow", "claim")["owned"]


# Fault injection in a separate process. Kill only the synthetic writer, once
# files have been replaced but before or after SQLite actually commits.
CRASH = """
from pathlib import Path
import os, sys
from support.contracts import module
root, fault, owner = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
guard, ingest, catalog = (module(name) for name in ('workflow', 'ingest', 'catalog'))
original = catalog.atomic_write
def interrupt(path, data):
    original(path, data)
    if path.name == "sources.lock.yaml":
        os._exit(81)
if fault == "before":
    catalog.atomic_write = interrupt
else:
    ingest._clear_build = lambda *args, **kwargs: os._exit(82)
with guard.guard(root, "ingest", "commit", owner):
    ingest.commit(root, {})
"""


@pytest.mark.parametrize("fault", ["before", "after", "conflict", "missing-catalog", "changed-draft"])
def test_killed_publisher_recovers_only_the_matching_batch(knowledge, fault):
    root = knowledge
    cli(root, "maintain", "reindex", owner=None)
    card = prepare(root)
    registry = root / "governance/sources.lock.yaml"
    original = registry.read_bytes()
    committed = fault in {"after", "missing-catalog", "changed-draft"}
    result = subprocess.run([sys.executable, "-B", "-c", CRASH, str(root),
                             "after" if committed else "before", RUN],
                            cwd=Path(__file__).resolve().parents[1], timeout=60)
    assert result.returncode == (82 if committed else 81)
    assert cli(root, "library", "overview", owner="run-B")["card_count"] == int(committed)
    cli(root, "search", "first", owner="run-B", error=RECOVERY)
    assert cli(root, "workflow", "status")["state"] == "recovery_required"
    cli(root, "workflow", "discard", error=RECOVERY)
    cli(root, "workflow", "recover", owner="run-B", error=BUSY)
    formal = root / "knowledge/first.md"
    assert formal.read_bytes() == card
    if fault == "missing-catalog":
        # An empty or replaced catalog cannot prove that the files should roll back.
        (root / "artifacts/knowledge.sqlite").write_bytes(b"")
        cli(root, "workflow", "recover", error=RECOVERY)
        assert formal.read_bytes() == card
        return
    if fault == "changed-draft":
        draft = root / ".build/plan.md"
        draft.write_bytes(b"External change")
        cli(root, "workflow", "recover", error=RECOVERY)
        assert draft.read_bytes() == b"External change"
        return
    if fault == "conflict":
        formal.write_bytes(b"External change")
        cli(root, "workflow", "recover", error=RECOVERY)
        assert formal.read_bytes() == b"External change"
        return
    recovered = cli(root, "workflow", "recover")
    if fault == "before":
        assert recovered["recovery"] == "restored" and recovered["state"] == "pending"
        assert registry.read_bytes() == original and not formal.exists()
        assert (root / ".build/cards/first.md").read_bytes() == card
        cli(root, "ingest", "commit")
    else:
        assert recovered["recovery"] == "published" and recovered["state"] == "active"
        assert registry.read_bytes() != original and not (root / ".build/task.json").exists()
    assert formal.read_bytes() == card
    assert cli(root, "workflow", "release")["state"] == "idle"


def test_root_command_lock_not_released_by_timeout(knowledge):
    # Keep an OS lock in this process while invoking the actual CLI in others.
    from support.contracts import module

    workflow = module("workflow")
    cli(knowledge, "workflow", "claim")
    with workflow._locked(knowledge):
        cli(knowledge, "workflow", "claim", owner="run-B", error=BUSY)
        cli(knowledge, "workflow", "discard", error=BUSY)
        assert cli(knowledge, "workflow", "status")["executing"] is True
    assert cli(knowledge, "workflow", "release")["state"] == "idle"


def test_direct_reads_and_published_views_available_during_other_run(knowledge):
    cli(knowledge, "maintain", "reindex", owner=None)
    prepare(knowledge)
    for words in (("search",), ("library", "search")):
        assert not cli(knowledge, *words, owner="run-B", request={"query": "first"})["matches"]
    assert cli(knowledge, "workflow", "discard")["state"] == "idle"


def test_repeated_named_code_preparation_stays_on_original_source(knowledge):
    from support.contracts import module

    workflow = module("workflow")
    cli(knowledge, "workflow", "claim")
    (knowledge / ".build").mkdir()
    (knowledge / ".build/task.json").write_bytes(
        b'{"task_type":"card_maintenance","source":{"source_id":"driver"}}')
    # Recovery route L5 -> L3 may prepare the same code file again.
    with workflow.guard(knowledge, "maintain", "prepare", RUN, {"source": "driver"}):
        pass
    cli(knowledge, "maintain", "prepare", "--source", "other", error=BUSY)
    cli(knowledge, "maintain", "prepare", "--source", "driver", owner="run-B", error=BUSY)


def test_status_does_not_create_state_and_output_cannot_replace_internal_data(knowledge):
    assert cli(knowledge, "workflow", "status")["state"] == "idle"
    assert not (knowledge / ".scratch").exists()
    for name in (".build/task.json", ".build/cards/draft.md", ".build/code-evidence-check.json",
                 "artifacts/knowledge.sqlite", "artifacts/knowledge.sqlite-wal", "artifacts/ingest/latest.json",
                 "artifacts/usage.sqlite", "artifacts/usage.sqlite-wal", "artifacts/usage.sqlite-journal",
                 "artifacts/usage.sqlite-shm", "artifacts/usage-gap-abc"):
        cli(knowledge, "workflow", "status", "--output", name, error="OUTPUT_RESERVED_PATH")
        assert not (knowledge / name).exists()
    cli(knowledge, "workflow", "status", "--output", ".build/response.json")
    assert (knowledge / ".build/response.json").is_file()
