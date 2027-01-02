"""Public preparation/report guards and nontrivial publication chronology."""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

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

    def test_finish_requires_own_token_stopped_and_explicit_pin_release_and_preserves_not_run(self):
        token = self.call("prepare", "--suite", "quality", "--run", "q", "--cases", "baseline")["cleanup_token"]
        run = self.root / "runs/q"
        original = (run / "run.json").read_bytes()
        saved = Path(self.call("report", "--run", "q")["summary"])
        archived = saved.read_bytes()
        self.assertIn(b"NOT_RUN", archived)
        command = ("finish", "--run", "q")
        with patch.object(os, "environ", {**os.environ, "FACTUM_RUN_TOKEN": token}):
            for flags in [("--stopped",), ("--release-pin",), ("--stopped", "--release-pin", "--token", "other")]:
                with self.assertRaises(ValueError):
                    self.call(*command, *flags, "--apply")
            flags = ("--stopped", "--release-pin")
            self.assertFalse(self.call(*command, *flags)["applied"])
            self.assertEqual((run / "run.json").read_bytes(), original)
            self.assertFalse((saved.parent.parent / "cleanup.json").exists())
            self.assertTrue(self.call(*command, *flags, "--apply")["applied"])
        self.assertFalse(run.exists())
        self.assertEqual(saved.read_bytes(), archived)
        receipt = harness.read(saved.parent.parent / "cleanup.json")
        self.assertEqual(receipt["sha256"], harness.lab.digest(saved))
        for path in saved.parent.parent.rglob("*"):
            if path.is_file():
                self.assertNotIn(token.encode(), path.read_bytes())
        with self.assertRaises((OSError, ValueError)):
            self.call("report", "--run", "q")
        self.assertFalse(run.exists())

    def test_abandon_requires_reason_and_never_fabricates_a_report(self):
        token = self.call("prepare", "--suite", "stability", "--run", "abort")["cleanup_token"]
        command = ("finish", "--run", "abort", "--token", token, "--stopped", "--release-pin", "--apply")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as rejected:
            self.call(*command[:-1], "--reason", "stopped", "--app")
        self.assertEqual(rejected.exception.code, 2)
        with self.assertRaises(ValueError):
            self.call(*command)
        with self.assertRaises(ValueError):
            self.call(*command, "--reason", " ")
        result = self.call(*command, "--reason", "Fixture trial stopped before model execution")
        self.assertEqual(result["outcome"], "abandoned")
        self.assertFalse((self.root / "reports/abort/summaries").exists())
        self.assertFalse((self.root / "runs/abort").exists())

    def test_failed_preparation_returns_lease_but_allows_only_explicit_abandonment(self):
        def interrupt(case, workspace):
            dump(workspace / "partial.json", {"case": case})
            raise ValueError("fixture interrupted")
        with patch("quality_fixture.build_case", side_effect=interrupt):
            failed = self.call("prepare", "--run", "partial", "--cases", "baseline")
        self.assertEqual(failed["status"], "PREPARATION_FAILED")
        self.assertIn("fixture interrupted", failed["error"])
        run = self.root / "runs/partial"
        self.assertTrue(harness.read(run / "run.json")["pinned"])
        command = ("finish", "--run", "partial", "--token", failed["cleanup_token"], "--stopped", "--release-pin")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.call("report", "--run", "partial")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.call(*command, "--apply")
        self.assertTrue(run.exists())
        result = self.call(*command, "--reason", "partial fixture archived", "--apply")
        self.assertEqual(result["outcome"], "abandoned")
        self.assertFalse(run.exists())
        self.assertFalse(harness.read(self.root / "reports/partial/acceptance.json")["preparationComplete"])

    def test_query_without_workflow_requires_confirmed_failure_to_abandon(self):
        token = self.call("prepare", "--run", "failed", "--cases", "query-mld")["cleanup_token"]
        command = ("finish", "--run", "failed", "--token", token, "--stopped", "--release-pin", "--apply")
        observer = self.root / "reports/failed/cases/query-mld/entries/query/observer"
        launch = {"entry": "query", "conversationId": "conv_test",
                  "knowledgeRoot": str(self.root / "runs/failed/work/cases/query-mld/entries/query/workspace/library")}
        dump(observer / "launch.json", launch)
        latest = {**launch, "workflow": {"workflowRuntime": None, "unbound": True},
                  "observation": {"active": 0, "unanswered": 0, "terminalNoActivity": False}}
        for states in [[], ["succeeded"], ["failed", "queued"], ["failed", "unknown"]]:
            latest["invocations"] = [{"convId": "conv_test", "status": status} for status in states]
            dump(observer / "latest.json", latest)
            with self.assertRaisesRegex(ValueError, "terminal"):
                self.call(*command, "--reason", "watch timed out")
        latest["invocations"] = [{"convId": "conv_test", "status": "succeeded"},
                                 {"conversationId": "conv_test", "status": "failed"}]
        dump(observer / "latest.json", latest)
        self.call("report", "--run", "failed")
        with self.assertRaisesRegex(ValueError, "terminal"):
            self.call(*command)
        self.assertEqual(self.call(*command, "--reason", "failed query archived")["outcome"], "abandoned")

    def test_finish_rejects_foreign_or_stale_report_and_manual_pin(self):
        token = self.call("prepare", "--suite", "stability", "--run", "a")["cleanup_token"]
        self.call("prepare", "--suite", "stability", "--run", "b")
        command = ("finish", "--run", "a", "--token", token, "--stopped", "--release-pin", "--apply")
        saved = Path(self.call("report", "--run", "a")["summary"])
        original = saved.read_bytes()
        saved.write_bytes(Path(self.call("report", "--run", "b")["summary"]).read_bytes())
        with self.assertRaisesRegex(ValueError, "report"):
            self.call(*command)
        saved.write_bytes(original)
        review = self.root / "reports/a/stability-review.json"
        changed = harness.read(review)
        changed["cases"]["S00"]["status"] = "FAIL"
        dump(review, changed)
        with self.assertRaisesRegex(ValueError, "report"):
            self.call(*command)
        self.call("report", "--run", "a")
        harness.lab.pin_run(self.root, "a", False, token=token)
        with self.assertRaisesRegex(ValueError, "pinned"):
            self.call(*command)
        self.assertTrue((self.root / "runs/a/work").is_dir())

    def test_abandon_cannot_bypass_session_manifest_or_workspace_ownership(self):
        token = self.call("prepare", "--suite", "stability", "--run", "a")["cleanup_token"]
        other = self.call("prepare", "--suite", "stability", "--run", "b")["cleanup_token"]
        command = ("finish", "--run", "a", "--stopped", "--release-pin", "--apply", "--reason", "stopped")
        with self.assertRaises(ValueError):
            self.call(*command, "--token", other)
        manifest = self.root / "reports/a/acceptance.json"
        original = manifest.read_bytes()
        manifest.write_bytes((self.root / "reports/b/acceptance.json").read_bytes())
        with self.assertRaises(ValueError):
            self.call(*command, "--token", token)
        manifest.write_bytes(original)
        work = self.root / "runs/a/work"
        work.rename(self.root / "moved")
        (self.root / "runs/b/work").rename(work)
        with self.assertRaises(ValueError):
            self.call(*command, "--token", token)
        self.assertTrue(work.exists())

    def test_finish_requires_archiving_quality_and_stability_evidence_outside_disposable_run(self):
        token = self.call("prepare", "--suite", "all", "--run", "trial", "--cases", "baseline")["cleanup_token"]
        report = self.root / "reports/trial"
        source = self.root / "runs/trial/work/observed.json"
        dump(source, {"finding": "retain this evidence"})
        self.call("review", "--run", "trial")
        command = ("finish", "--run", "trial", "--token", token, "--stopped", "--release-pin")
        archived = report / "evidence.json"
        for name in ("quality", "stability"):
            review = report / (name + "-review.json")
            document = harness.read(review)
            item = (document["cases"][0]["dimensions"]["facts_scope"] if name == "quality"
                    else document["cases"]["S00"])
            item["status"] = "FAIL" if name == "quality" else "PASS"
            for reference in (str(source), os.path.relpath(source, report)):
                item["evidence"] = [reference]
                dump(review, document)
                self.call("report", "--run", "trial")
                with self.assertRaisesRegex(ValueError, "archive"):
                    self.call(*command)
                with self.assertRaisesRegex(ValueError, "archive"):
                    self.call(*command, "--apply")
                self.assertTrue(source.is_file())
            archived.write_bytes(source.read_bytes())
            item["evidence"] = [archived.name]
            dump(review, document)
        self.call("report", "--run", "trial")
        self.assertTrue(self.call(*command, "--apply")["applied"])
        self.assertFalse(source.exists())
        self.assertEqual(harness.read(archived), {"finding": "retain this evidence"})

    def test_finish_does_not_race_reports_drivers_or_pending_work(self):
        token = self.call("prepare", "--suite", "stability", "--run", "busy")["cleanup_token"]
        command = ("finish", "--run", "busy", "--token", token, "--stopped", "--release-pin", "--apply")
        report = self.root / "reports/busy"
        self.call("report", "--run", "busy")
        marker = report / ".openflow-123.lock"
        marker.touch()
        with self.assertRaisesRegex(ValueError, "driver"):
            self.call(*command)
        marker.unlink()
        with harness.lab.registry_lock(report):
            with self.assertRaises(ValueError):
                self.call(*command)
            with self.assertRaises(ValueError):
                self.call("report", "--run", "busy")
        observer = report / "cases/test/entries/direct/rounds/retry/observer"
        session = {"knowledgeRoot": str(self.root / "runs/busy/work/cases/test/entries/direct/workspace/library"),
                   "conversationId": "conv_real"}
        dump(observer / "launch.json", session)
        with self.assertRaisesRegex(ValueError, "observation"):
            self.call(*command, "--reason", "timeout")
        for active, unanswered, terminal in [(1, 0, True), (0, 1, True), (0, 0, False)]:
            dump(observer / "latest.json", {**session, "observation": {
                "active": active, "unanswered": unanswered, "terminalNoActivity": terminal}})
            with self.assertRaisesRegex(ValueError, "terminal"):
                self.call(*command, "--reason", "timeout")
        self.assertTrue((self.root / "runs/busy/work").exists())
        dump(observer / "latest.json", {**session, "observation": {
            "active": 0, "unanswered": 0, "terminalNoActivity": True}})
        self.call("report", "--run", "busy")
        self.assertTrue(self.call(*command)["applied"])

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

    def test_runtime_defaults_to_dsh_and_honors_explicit_legacy_adapter(self):
        for run, extra, adapter in (
            ("dsh", [], "dsh-cli"),
            ("legacy", ["--expected-adapter", "codex-cli"], "codex-cli"),
        ):
            self.call("prepare", "--suite", "stability", "--run", run,
                      "--base-url", "http://127.0.0.1:58941", "--runtime-home", str(self.root), *extra)
            runtime = harness.read(self.root / "reports" / run / "runtime.json")
            self.assertEqual(adapter, runtime["expectedAdapter"])
            self.assertEqual("deepseek-flash" if run == "dsh" else None, runtime.get("expectedModel"))
            self.assertNotIn("apiKey", runtime)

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

    def test_report_requires_dsh_proof_for_the_current_terminal_observation(self):
        report = self.fake_quality()
        self.call("freeze", "--run", "quality")
        self.call("review", "--run", "quality")
        review = harness.read(report / "quality-review.json")
        first = review["cases"][0]
        first["reviewer"] = "independent"
        first["dimensions"]["facts_scope"] = {"status": "PASS", "evidence": ["cases/case/oracle.json"]}
        dump(report / "quality-review.json", review)
        entry = report / "cases/case/entries/direct"
        dump(entry / "after/snapshot.json", {"cards": []})
        final, latest = entry / "observer/final.json", entry / "observer/latest.json"
        proof = entry / "native/provenance.json"
        terminal = {"observation": {"terminalNoActivity": True}, "invocations": [{"id": "inv_1"}]}
        dump(final, terminal)
        # Historical Codex evidence predates adapter and observation hashes.
        dump(proof, {"provenanceVerified": True})
        self.call("report", "--run", "quality")
        dsh = {"provenanceVerified": True, "expectedAdapter": "dsh-cli"}
        dump(proof, dsh)
        dump(latest, terminal)
        with self.assertRaisesRegex(ValueError, "DSH provenance"):
            self.call("report", "--run", "quality")
        dump(proof, {**dsh, "observationSha256": harness.lab.digest(final)})
        self.call("report", "--run", "quality")
        # A later watch timed out with a pending Ask and never ran native again.
        dump(latest, {"observation": {"terminalNoActivity": False, "unanswered": 1}})
        with self.assertRaisesRegex(ValueError, "DSH provenance"):
            self.call("report", "--run", "quality")
        # Both snapshots advanced, but the old invocation proof is still on disk.
        resumed = {**terminal, "invocations": [{"id": "inv_1"}, {"id": "inv_2"}]}
        dump(final, resumed)
        dump(latest, resumed)
        with self.assertRaisesRegex(ValueError, "DSH provenance"):
            self.call("report", "--run", "quality")
        dump(proof, {**dsh, "observationSha256": harness.lab.digest(final)})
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
