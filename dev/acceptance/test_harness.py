"""Public preparation/report guards and nontrivial publication chronology."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("acceptance_harness", Path(__file__).resolve().parents[1] / "acceptance.py")
harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(harness)
from mechanical import audit_snapshots, publication_lineage


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="acceptance-harness-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "lab"
        harness.lab.initialize(self.root)

    def call(self, *args):
        return harness.main(["--root", str(self.root), *args])

    def test_stability_is_not_automatically_passed_or_dispatched(self):
        self.call("prepare", "--suite", "stability", "--run", "stable")
        guides = self.call("list")["guides"]
        self.assertEqual(len(set(guides)), 3)
        for guide in guides:
            self.assertTrue((harness.HERE.parent / guide).is_file(), guide)
        review = harness.read(self.root / "reports/stable/stability-review.json")
        self.assertIn(review["guide"], guides)
        self.assertEqual(review["guide"], "docs/acceptance/openflow-e2e.md")
        result = self.call("report", "--run", "stable")
        self.assertEqual(22, len(result["stability"]["cases"]))
        self.assertTrue(all(row["status"] == "NOT_RUN" for row in result["stability"]["cases"].values()))
        self.assertTrue(harness.read(self.root / "runs/stable/run.json")["pinned"])
        self.assertFalse((self.root / "reports/stable/runtime.json").exists())
        with self.assertRaises(ValueError):
            self.call("prepare", "--suite", "stability", "--run", "stable")

    def test_unknown_traversal_and_credential_urls_fail_before_state_creation(self):
        with self.assertRaises(ValueError):
            self.call("prepare", "--run", "../escape", "--cases", "baseline")
        with self.assertRaises(ValueError):
            self.call("prepare", "--run", "bad", "--cases", "not-a-case")
        with self.assertRaises(ValueError):
            self.call("prepare", "--suite", "stability", "--run", "bad", "--base-url", "http://user:secret@localhost:80", "--runtime-home", str(self.root))
        self.assertFalse((self.root / "runs/bad").exists())

    def fake_quality(self):
        self.call("prepare", "--suite", "stability", "--run", "quality")
        report = self.root / "reports/quality"
        manifest = harness.read(report / "acceptance.json")
        manifest["cases"] = {"case": {"title": "test", "entries": ["direct", "l2"]}}
        dump(report / "acceptance.json", manifest)
        for entry in ("direct", "l2"):
            workspace = self.root / "runs/quality/work/cases/case/entries" / entry / "workspace"
            workspace.mkdir(parents=True)
            (workspace / "input.md").write_text("same", encoding="utf-8")
            dump(report / f"cases/case/entries/{entry}/before/snapshot.json", {"cards": [], "raw_files": [], "workspace_files": [
                {"path": "input.md", "sha256": hashlib.sha256(b"same").hexdigest()}]})
            dump(report / f"cases/case/prompts/{entry}.json", {"name": "test", "content": "ordinary"})
        dump(report / "cases/case/oracle.json", {"requirements": ["outside model workspace"]})
        return report

    def test_freeze_rejects_nonidentical_inputs_and_preserves_first_freeze(self):
        report = self.fake_quality()
        changed = self.root / "runs/quality/work/cases/case/entries/l2/workspace/input.md"
        changed.write_text("different", encoding="utf-8")
        before_file = report / "cases/case/entries/l2/before/snapshot.json"
        before = harness.read(before_file)
        before["workspace_files"][0]["sha256"] = hashlib.sha256(b"different").hexdigest()
        dump(before_file, before)
        with self.assertRaisesRegex(ValueError, "differ"):
            self.call("freeze", "--run", "quality")
        changed.write_text("same", encoding="utf-8")
        before["workspace_files"][0]["sha256"] = hashlib.sha256(b"same").hexdigest()
        dump(before_file, before)
        self.call("freeze", "--run", "quality")
        original = (report / "freeze.json").read_bytes()
        with self.assertRaises(FileExistsError):
            self.call("freeze", "--run", "quality")
        self.assertEqual(original, (report / "freeze.json").read_bytes())

    def test_report_cannot_turn_after_snapshot_alone_into_real_quality_pass(self):
        report = self.fake_quality()
        self.call("review", "--run", "quality")
        review = harness.read(report / "quality-review.json")
        first = review["cases"][0]
        first["reviewer"] = "independent"
        first["dimensions"]["facts_scope"] = {"status": "PASS", "evidence": ["cases/case/oracle.json"]}
        dump(report / "quality-review.json", review)
        dump(report / "cases/case/entries/direct/after/snapshot.json", {"cards": []})
        with self.assertRaisesRegex(ValueError, "actual terminal"):
            self.call("report", "--run", "quality")

    def test_freeze_rejects_changed_config_and_added_input_even_in_both_entries(self):
        self.fake_quality()
        for entry in ("direct", "l2"):
            workspace = self.root / f"runs/quality/work/cases/case/entries/{entry}/workspace"
            (workspace / "config.yml").write_text("changed after before", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.call("freeze", "--run", "quality")

    def test_repeat_uses_same_actual_workspace_and_preserves_initial_evidence(self):
        report = self.fake_quality()
        self.call("freeze", "--run", "quality")
        original = (report / "freeze.json").read_bytes()
        base = report / "cases/case/entries/direct"
        dump(base / "observer/final.json", {"observation": {"terminalNoActivity": True}})
        dump(base / "after/snapshot.json", {})
        before = harness.read(base / "before/snapshot.json")
        dump(base / "rounds/recheck-1/before/snapshot.json", before)
        result = self.call("freeze", "--run", "quality", "--case", "case", "--entry", "direct", "--round", "recheck-1")
        frozen = harness.read(Path(result["report"]))
        self.assertEqual(str(self.root / "runs/quality/work/cases/case/entries/direct/workspace"), frozen["cases"]["case"]["entries"]["direct"]["workspaceRoot"])
        self.assertEqual(original, (report / "freeze.json").read_bytes())
        self.call("review", "--run", "quality", "--case", "case", "--entry", "direct", "--round", "recheck-1")
        summary = self.call("report", "--run", "quality")
        self.assertEqual(3, summary["qualityEntries"])
        self.assertEqual(3, len(summary["qualityCases"]))
        self.assertEqual(["recheck-1"], [row["round"] for row in summary["qualityCases"] if row["round"]])


class AuditTests(unittest.TestCase):
    def test_structured_refs_distinguish_cross_version_evidence_from_shared_terms(self):
        base = {"id": "lgr", "path": "knowledge/base.md"}
        extra = {"id": "other", "path": "knowledge/other.md", "card_ref": []}
        before = {"cards": [base], "raw_files": []}
        after = {"cards": [base, extra], "raw_files": []}
        def passed(rule):
            return audit_snapshots(before, after, {"seed_ids": ["lgr"], rule: True})["allMechanicalChecksPassed"]
        self.assertFalse(passed("require_link_to_seed"))
        self.assertTrue(passed("exclude_links_to_seed"))
        extra["body"] = "[登记](base.md)"
        self.assertFalse(passed("require_link_to_seed"))
        self.assertFalse(passed("exclude_links_to_seed"))
        del extra["body"]
        extra["metadata"] = {"relations": [{"type": "related_to", "target_card_id": "lgr"}]}
        self.assertFalse(passed("exclude_links_to_seed"))
        del extra["metadata"]
        extra["card_ref"] = [{"card_id": "lgr"}]
        self.assertTrue(passed("require_link_to_seed"))
        self.assertFalse(passed("exclude_links_to_seed"))
        for identity in ["missing", "other", "lgr"]:
            extra["card_ref"] = [{"card_id": "lgr"}, {"card_id": identity}]
            self.assertFalse(passed("require_link_to_seed"))

    def test_changed_protected_card_and_missing_evidence_version_are_not_passed(self):
        before = {"cards": [{"id": "card", "path": "knowledge/card.md", "sha256": "old"}], "raw_files": []}
        after = {"cards": [{"id": "card", "path": "knowledge/card.md", "sha256": "new", "code_evidence": [{"reference": {}}]}], "raw_files": []}
        result = audit_snapshots(before, after, {"protected_ids": ["card"], "entries": ["query"]})
        failures = {row["name"] for row in result["checks"] if not row["pass"]}
        self.assertEqual({"protected_cards", "code_evidence_fresh"}, failures)
        self.assertEqual("NOT_RUN", result["semanticVerdict"])

    def test_defer_source_uncompleted_is_expected_not_fake_failure(self):
        state = {"cards": [], "raw_files": [], "registered_sources": []}
        result = audit_snapshots(state, state, {"inputs": ["docs-raw/missing.md"], "expect_source_complete": False})
        self.assertTrue(result["allMechanicalChecksPassed"])

    def test_multiple_commits_select_by_time_and_only_latest_per_card_matches_formal(self):
        with tempfile.TemporaryDirectory(prefix="acceptance-lineage-") as temp:
            folder = Path(temp)
            origin = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1000
            tools = []
            for index, content in enumerate((b"first", b"revised")):
                offset = index * 20
                tools += [{"name": "workflow_handoff", "endedAt": origin + (offset + 1) * 1000, "arguments": {"exitId": "passed"}},
                          {"name": "knowledge_ingest_commit", "startedAt": origin + (offset + 10) * 1000}]
                draft = folder / f"artifacts/{index}-card.md"
                draft.parent.mkdir(exist_ok=True)
                draft.write_bytes(content)
                checksum = hashlib.sha256(content).hexdigest()
                evidence = folder / f"artifacts/{index}-check.json"
                dump(evidence, {"drafts": {"card": checksum}})
                review = folder / f"artifacts/{index}-review.md"
                review.write_text("independent review", encoding="utf-8")
                artifacts = [{"path": key, "archived": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                             for key, path in [(".build/cards/card.md", draft), (".build/code-evidence-check.json", evidence), (".build/review.md", review)]]
                stamp = datetime.fromtimestamp((origin + (offset + 5) * 1000) / 1000, timezone.utc).isoformat()
                dump(folder / f"observer/{index}.json", {"at": stamp, "tools": tools.copy(), "buildArtifacts": artifacts})
            result = publication_lineage(folder, {"cards": [{"id": "card", "sha256": checksum}]})
            self.assertEqual("PASS", result["status"])
            self.assertEqual(2, len(result["commits"]))
            wrong = publication_lineage(folder, {"cards": [{"id": "card", "sha256": "wrong"}]})
            self.assertEqual("FAIL", wrong["status"])
            review.write_text("corrupted archived review", encoding="utf-8")
            corrupted = publication_lineage(folder, {"cards": [{"id": "card", "sha256": checksum}]})
            self.assertEqual("FAIL", corrupted["status"])


if __name__ == "__main__":
    unittest.main()
