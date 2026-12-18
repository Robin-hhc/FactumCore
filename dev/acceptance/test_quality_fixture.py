"""Input preparation/contracts only; these are not real-model quality results."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quality_fixture as fixture


def git(workspace, *arguments):
    return subprocess.run(["git", "-C", str(workspace), *arguments], check=True,
                          capture_output=True).stdout


def input_bytes(workspace):
    result = {}
    for directory in (workspace / "library" / "docs-raw", workspace / "library" / "knowledge", workspace / "code"):
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                result[path.relative_to(workspace).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


class QualityFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="quality-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_all_cases_repeat_identical_inputs_and_metadata_on_fresh_paths(self):
        expected_counts = {"baseline": 0, "revision": 7, "no-increment": 11,
                           "missing-evidence": 11, "duplicate-merge": 13,
                           "joint-constraints": 10, "cross-domain-split": 11,
                           "query-profile2": 11, "query-profile1": 11,
                           "query-recovery": 11, "query-unspecified": 11,
                           "mld-registration": 0, "mld-switch": 1, "mld-log": 2,
                           "query-mld": 2, "query-mld-reverse": 2}
        for case in fixture.CASE_IDS:
            with self.subTest(case=case):
                left, right = self.root / (case + "-a"), self.root / (case + "-b")
                first, second = fixture.build_case(case, left), fixture.build_case(case, right)
                self.assertEqual(first, second)
                self.assertEqual(input_bytes(left), input_bytes(right))
                self.assertEqual(first["seed_card_count"], expected_counts[case])
                self.assertEqual(first["provenance"]["current_model_run"], "NOT_RUN")
                self.assertEqual(first["ambiguity"], case == "joint-constraints")
                self.assertEqual(git(left, "status", "--porcelain"), b"")
                self.assertEqual(git(right, "status", "--porcelain"), b"")
                self.assertTrue((left / "library/knowledge").is_dir())
                self.assertFalse((left / "library/artifacts/knowledge.sqlite").exists())
                self.assertEqual(sorted(p.name for p in (left / "library/artifacts").iterdir()), ["README.md"])
                self.assertEqual(sorted(p.name for p in (left / "library/.build").iterdir()), ["README.md"])
                for path in left.rglob("*"):
                    if not path.is_file() or ".git" in path.parts:
                        continue
                    self.assertFalse(any(word in path.name.lower() for word in ("oracle", "manifest", "historical", "case-results")))
                    if path.suffix in {".md", ".json", ".yml", ".yaml", ".c"}:
                        text = path.read_text(encoding="utf-8-sig")
                        self.assertNotIn("E:/FactumCore", text)
                        self.assertNotIn("E:\\FactumCore", text)
                        self.assertNotIn("/runs/ingest-quality-20261201", text)

    def test_all_seed_cards_references_and_real_source_history_match_current_contracts(self):
        governance = Path(__file__).resolve().parents[2] / "himate/himate-tools/knowledge-cli/runtime/governance"
        sys.path.insert(0, str(governance))
        from contracts.cards_v3 import parse_card
        from contracts.code_evidence import resolve as resolve_evidence
        from contracts.code_symbols import resolve as resolve_symbol
        from contracts.ingest import source_path
        for case in fixture.CASE_IDS:
            with self.subTest(case=case):
                workspace = self.root / case
                metadata = fixture.build_case(case, workspace)
                library = workspace / "library"
                ledger = json.loads((library / "governance/sources.lock.yaml").read_text(encoding="utf-8"))
                resources = {row["source_id"]: row for row in ledger["resources"]}
                for resource in resources.values():
                    source = source_path(library, resource)
                    self.assertTrue(source.is_file())
                    if resource.get("source_commit"):
                        self.assertEqual(resource["source_commit"], metadata["material_commit"])
                        relative = source.relative_to(workspace).as_posix()
                        self.assertEqual(git(workspace, "show", resource["source_commit"] + ":" + relative), source.read_bytes())
                        self.assertEqual(resource["processed_hash"], hashlib.sha256(source.read_bytes()).hexdigest())
                seen = []
                code_cache = {}
                for path in sorted((library / "knowledge").rglob("*.md")):
                    if path.name in {"index.md", "README.md", "AGENTS.md"}:
                        continue
                    card = parse_card(path.read_bytes(), path.relative_to(library).as_posix(), source_lookup=resources, concise_only=True)
                    seen.append(card["id"])
                    for ref in card["doc_ref"]:
                        self.assertTrue(source_path(library, resources[ref["doc_id"]]).is_file())
                    for ref in card["code_ref"]:
                        resource = resources[ref["code_id"]]
                        original = source_path(library, resource)
                        selector = ref.get("selector") or {"kind": "function", "name": ref["symbol"]}
                        resolved = resolve_symbol(original.read_bytes(), selector, path=resource["path"], cache=code_cache)
                        self.assertEqual(resolved["status"], "resolved")
                        self.assertEqual(resolved["range"], {"start_line": ref["line_start"], "end_line": ref["line_end"]})
                        evidence = resolve_evidence(original.read_text(encoding="utf-8"), ref["line_start"], ref["line_end"], ref.get("evidence_version"))
                        self.assertEqual(evidence["status"], "fresh")
                self.assertEqual(sorted(seen), metadata["seed_ids"])
                self.assertEqual(len(seen), len(set(seen)))
                pending = {item["path"] for item in resources.values() if item["kind"] == "raw" and not item.get("processed_exists")}
                for relative in metadata["inputs"]:
                    self.assertTrue((library / relative).is_file())
                    row = next((item for item in resources.values() if item.get("path") == relative), None)
                    self.assertTrue(row is None or relative in pending)

    def test_existing_destination_is_preserved(self):
        existing = self.root / "keep"
        existing.mkdir()
        marker = existing / "original.txt"
        marker.write_bytes(b"do not change")
        with self.assertRaises(FileExistsError):
            fixture.build_case("baseline", existing)
        self.assertEqual(marker.read_bytes(), b"do not change")
        self.assertEqual(list(existing.iterdir()), [marker])

    def test_unknown_case_and_source_overlap_create_nothing(self):
        new = self.root / "new"
        with self.assertRaises(ValueError):
            fixture.build_case("unknown", new)
        self.assertFalse(new.exists())
        overlap = fixture.FIXTURE_ROOT / "runtime-output-must-not-be-created"
        with self.assertRaises(ValueError):
            fixture.build_case("baseline", overlap)
        self.assertFalse(overlap.exists())

    def test_manifest_path_escape_is_rejected_before_destination_creation(self):
        source = self.root / "malformed-package"
        source.mkdir()
        outside = self.root / "outside.txt"
        outside.write_bytes(b"private source")
        (source / "manifest.json").write_text(json.dumps({"assets": [{"path": "../outside.txt", "sha256": hashlib.sha256(outside.read_bytes()).hexdigest(), "bytes": len(outside.read_bytes())}]}), encoding="utf-8")
        destination = self.root / "must-not-exist"
        with patch.object(fixture, "FIXTURE_ROOT", source):
            with self.assertRaises(ValueError):
                fixture.build_case("baseline", destination)
        self.assertFalse(destination.exists())
        self.assertEqual(outside.read_bytes(), b"private source")

    def test_tampered_bytes_are_rejected_before_destination_creation(self):
        source = self.root / "tampered-package"
        source.mkdir()
        (source / "input.txt").write_bytes(b"changed")
        (source / "manifest.json").write_text(json.dumps({"assets": [{"path": "input.txt", "sha256": hashlib.sha256(b"original").hexdigest(), "bytes": 8}]}), encoding="utf-8")
        destination = self.root / "must-not-exist"
        with patch.object(fixture, "FIXTURE_ROOT", source):
            with self.assertRaises(ValueError):
                fixture.build_case("baseline", destination)
        self.assertFalse(destination.exists())

    def test_workspace_below_directory_link_is_rejected(self):
        target = self.root / "target"
        target.mkdir()
        link = self.root / "linked"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as error:
            self.skipTest("Host cannot create directory symlink: " + str(error))
        with self.assertRaises(ValueError):
            fixture.build_case("baseline", link / "new")
        self.assertFalse((target / "new").exists())

    def test_asset_manifest_is_small_complete_and_portable(self):
        manifest = fixture.verify_assets()
        paths = {item["path"] for item in manifest["assets"]}
        actual = {path.relative_to(fixture.FIXTURE_ROOT).as_posix() for path in fixture.FIXTURE_ROOT.rglob("*") if path.is_file()}
        self.assertEqual(paths | {"manifest.json"}, actual)
        self.assertLess(sum(path.stat().st_size for path in fixture.FIXTURE_ROOT.rglob("*") if path.is_file()), 1024 * 1024)
        self.assertNotIn("E:/", json.dumps(manifest))
        self.assertNotIn("E:\\", json.dumps(manifest))


if __name__ == "__main__":
    unittest.main()
