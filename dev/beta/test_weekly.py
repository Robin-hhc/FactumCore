"""Offline Git scenarios and synthetic report checks. These never certify a beta."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

if __package__:
    from . import weekly as w
else:
    import weekly as w


class SourceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", str(self.repo))
        self.start = self.commit("base", "stable")
        self.commit("one", "PR 1", 1)
        self.commit("two", "PR 2", 2)
        self.commit("contents", "conflict", 3)
        self.current = self.commit("contents", "newest main")
        (self.repo / "base").write_text("user change")

    def git(self, *args):
        return w.git(self.repo, "-c", "user.name=Tests", "-c", "user.email=test@example.invalid",
                     "-c", "commit.gpgSign=false", "-c", "core.hooksPath=none", *args)

    def commit(self, file, text, pr=None):
        (self.repo / file).write_text(text)
        self.git("add", file)
        if pr:
            sha = self.git("commit-tree", self.git("write-tree"), "-p", self.start, "-m", text)
            self.git("update-ref", f"refs/pull/{pr}/head", sha)
            self.git("restore", "--staged", file)
            return sha
        self.git("commit", "-qm", text)
        return self.git("rev-parse", "HEAD")

    def test_only_selected_pr_and_latest_main_not_working_files(self):
        before = self.git("status", "--porcelain")
        self.assertEqual(w.pin(self.repo, self.start, [])["candidate"], self.current)
        pinned = w.pin(self.repo, self.start, [2])
        self.assertEqual(self.git("ls-tree", "--name-only", pinned["candidate"]).splitlines(),
                         ["base", "contents", "two"])
        self.assertEqual(self.git("show", pinned["candidate"] + ":base"), "stable")
        both = w.pin(self.repo, self.start, [2, 1])
        self.assertEqual(self.git("rev-parse", both["candidate"] + "^2"), self.git("rev-parse", "refs/pull/1/head"))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.current)
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_conflict_missing_duplicate_and_moving_refs(self):
        for prs in ([3], [999], [2, 2]):
            with self.subTest(prs=prs), self.assertRaises(ValueError):
                w.pin(self.repo, self.start, prs)
        with patch.object(w, "refs", side_effect=[{"refs/heads/main": self.current}, {}]):
            with self.assertRaisesRegex(ValueError, "changed"):
                w.pin(self.repo, self.start, [])

    def test_legacy_only_for_installation_and_binding_changes(self):
        def needed():
            return w.legacy_needed(dict.fromkeys(w.RECOVERY_PATHS, self.repo),
                                   dict.fromkeys(w.RECOVERY_PATHS, {"previous": self.start, "candidate": self.current}))
        self.assertFalse(needed())
        for change in ("src/services/knowledge-cli-update-service.js",
                       "himate/himate-skills/skills/hs-knowledge-setup/scripts/setup.cjs"):
            (self.repo / change).parent.mkdir(parents=True)
            self.start = self.current
            self.current = self.commit(change, "installation")
            self.assertTrue(needed())

    def test_prepare_separates_missing_mcp_from_normal_upgrade(self):
        old = {"cli": "0.26.33", "mcp": "0.4.10"}
        candidate = {"cli": "0.26.34", "mcp": "0.4.11"}
        previous = self.repo / "previous.json"
        w.save(previous, {**old, "factumcore": self.start, "openflow": self.start})
        host = self.repo / "host"
        host.mkdir()
        frozen = {"previous": self.start, "candidate": self.current, "refs": {}}
        for legacy in (True, False):
            out = self.repo / str(legacy)
            args = SimpleNamespace(previous=previous, out=out, factumcore=self.repo, openflow=host,
                                   factumcore_pr=[], openflow_pr=[], legacy_022=legacy)
            with patch.object(w, "pin", return_value=frozen), patch.object(w, "git", return_value=""), \
                    patch.object(w, "versions", side_effect=[old, candidate]), \
                    patch.object(w, "inventory", return_value={"skill": "test"}), redirect_stdout(StringIO()):
                w.prepare(args)
            for cell in w.CELLS:
                folder = out / cell
                cold = cell.endswith("-cold")
                fresh = w.read(folder / "recover-fresh.json")
                self.assertNotIn("previousMcpVersion", fresh)
                self.assertEqual(fresh["previousCliVersion"], candidate["cli"] if cold else
                                 ("0.26.22" if legacy else old["cli"]))
                self.assertEqual((folder / "recover-saved.json").exists(), not cold)
                if not cold:
                    self.assertEqual(w.read(folder / "candidate.json")["previousMcpVersion"], old["mcp"])
                    self.assertEqual(w.read(folder / "previous.json")["cliVersion"], old["cli"])

    def test_test_branch_is_data_only(self):
        for name in w.SAMPLE_PATHS:
            path = self.repo / name
            if name not in (w.LIBRARY + "/config.yml", w.LIBRARY + "/AGENTS.md"):
                path /= "sample.txt"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("data")
        self.git("add", "main", "himate")
        sample = self.git("commit-tree", self.git("write-tree"), "-p", self.start, "-m", "Test library")
        self.git("update-ref", "refs/heads/test", sample)
        pinned = w.pin(self.repo, self.start, [], with_samples=True)
        self.assertEqual(pinned["candidate"], self.current)
        self.assertEqual(pinned["refs"]["refs/heads/test"], sample)
        target = self.repo / "sample.zip"
        w.export_samples(self.repo, sample, target)
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(archive.comment.decode(), sample)
            self.assertIn("main/sample.txt", archive.namelist())
            self.assertIn(w.LIBRARY + "/governance/sample.txt", archive.namelist())
            self.assertNotIn("base", archive.namelist())
            self.assertNotIn("two", archive.namelist())


class ReportTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cell = self.root / "windows-ssh-upgrade"
        self.at = "2026-01-02T01:00:00Z"
        pair = {"cli": "1.2.3", "mcp": "1.0.0"}
        old = {"cli": "1.2.2", "mcp": "0.9.0"}
        cases = w.read(w.HERE / "cases.json")
        self.put("sources.json", {"cases": cases, "prepared": "2026-01-02T00:00:00+00:00",
                 "controls": w.controls(), "previous": old, "candidate": pair, "skills": {"skill": "123"},
                 "hubBinding": {"previous": False, "candidate": True},
                 "sources": {"factumcore": {"tree": "test", "refs": {"refs/heads/test": "f"*40}}}})
        self.put("archives.json", {"test.zip": "e"*64})
        self.storage_receipts()
        routes = w.read(w.HERE / "routes.json")
        edges = [{"flow": f, "node": n, "exit": e, "target": to} for f, rows in routes.items()
                 for n, (_, _, exits) in rows.items() for e, to in exits.items()]
        self.put("branches.json", {"status": "PASS", "capturedAt": self.at, "edges": edges})
        for cell in w.CELLS:
            base = self.root / cell
            deployment, scenario = cell.rsplit("-", 1)
            upgrade = scenario == "upgrade"
            checks = {}
            for k, v in cases.items():
                if not w.applies(cell, v):
                    continue
                proofs = {key: key + ".json" for key in v.get("proofs", [])}
                for key, file in proofs.items():
                    self.put(base / file, {"observation": key})
                checks[k] = {"status": "PASS", "note": "observed", "evidence": ["cold/browser.json"], "proofs": proofs}
            self.put(base / "checks.json", checks)
            releases = [old, pair] if upgrade else [pair]
            self.put(base / "registry.json", {"status": "stopped", "startedAt": self.at, "rounds": [
                [{"name": "@himate/knowledge-" + k, "version": v, "sha256": "a"*64} for k, v in p.items()]
                for p in releases]})
            for phase in ["cold", "rebind", "verify"] + (["update"] if upgrade else []):
                first = upgrade and phase == "cold"
                self.put(base / phase / "browser.json", {"stage": phase, "status": "PASS", "deployment": deployment,
                         "versions": old if first else pair, "previous": old, "installs": int(phase == "update"),
                         "hubBinding": not first, "startedAt": self.at, "finishedAt": self.at, "conversationId": cell,
                         "root": "/" + cell, "remoteRoot": "/" + cell, "mode": "local" if deployment == "linux" else "ssh_mcp"})
            for phase in w.recovery_stages(upgrade):
                saved = phase == "recover-saved"
                name = cell + "-" + phase
                common = {"status": "PASS", "hubBinding": True, "deployment": deployment, "versions": pair,
                          "startedAt": self.at, "finishedAt": self.at, "root": "/" + name, "remoteRoot": "/" + name,
                          "mode": "local" if deployment == "linux" else "ssh_mcp"}
                self.put(base / phase / "browser.json", {
                    **common, "stage": phase, "previous": {"cli": (old if upgrade else pair)["cli"], "mcp": None},
                    "automaticRecovery": True, "installs": 1, "jobId" if saved else "setupId": name,
                    "steps": [{"event": "recovery-requests", "reloads": 0, "setup": 0, "checks": 0 if saved else 2,
                               "candidate": int(not saved), "saved": int(saved)}]})
                if upgrade:
                    self.put(base / phase / "restart/browser.json", {**common, "stage": "verify", "installs": 0})
            refusal = {"cli": "KNOWLEDGE_ROOT_UNAVAILABLE", "mcp": "KNOWLEDGE_UNCONFIGURED"}
            self.put(base / "commands.json", {"deployment": deployment, "fixture": cell, "startedAt": self.at,
                     "root_isolation": {"clean": refusal, "legacy": refusal, "cli": ["seven", "three", "seven"],
                                        "mcp": ["seven", "three", "seven"]},
                     "collector": {"first_upload": 1, "repeated_upload": 0, "dashboard_reachable": True},
                     "status": "PASS", "cli": ["c"], "mcp": ["m"], "advertised_cli": ["c"], "advertised_mcp": ["m"],
                     "cli_version": pair["cli"], "mcp_version": pair["mcp"],
                     "steps": [{"channel": k, "name": k[0], "outcome": "PASS", "status": "ok"} for k in pair] +
                     [{"channel": k, "name": name, "outcome": "EXPECTED_BLOCK", "expected_error": error, "codes": [error]}
                      for k, name, error in [("mcp", "knowledge_usage_upload", "USAGE_REPORTING_NOT_CONFIGURED"),
                                             ("cli", "usage upload", "USAGE_UPLOAD_UNREACHABLE"),
                                             ("cli", "usage collector", "USAGE_COLLECTOR_MOVED")]]})
            sessions = [{"id": cell + key, "group": "query", "queryCase": key, "citations": [{"uri": key}]}
                        for key in ("B08", "B09", "B12")]
            sessions[0]["citations"][0]["invocation"] = "first"
            sessions[0]["followUp"] = {"invocation": "second", "uris": ["B08"]}
            self.put(base / "skills.json", {"status": "PASS", "skills": ["skill"], "capturedAt": self.at,
                     "candidateTree": "test", "cell": cell, "missing": [], "sessions": sessions})
            common = {"status": "PASS", "startedAt": self.at, "deployment": deployment, "cli_version": pair["cli"]}
            self.put(base / "samples.json", {**common, "fixture": "/samples/" + cell, "archive_sha256": "e"*64,
                     "test_commit": "f"*40, "cards": 10, "raw": 8, "code": 7, "code_refs": 14, "queries": 9,
                     "verified": [f"card-{i}" for i in range(10)], "qos_source": "offline"})
            self.put(base / "performance.json", {**common, "fixture": "/perf/" + cell,
                     "fixtures": w.read(w.HERE.parent / "performance/fixtures.json"), "results": {
                         "full": {"mode": "full", "updated_cards": 10000, "milliseconds": 5400},
                         "unchanged": {"mode": "unchanged", "updated_cards": 0, "milliseconds": 140},
                         "search": {"card_id": "perf-card-10000", "milliseconds": 100},
                         "overview": {"card_count": 10000, "document_count": 1000,
                                      "code_count": 10000, "milliseconds": 230},
                         "graph": {"node_count": 21000, "edge_count": 30000, "components": 1, "milliseconds": 530}}})

        self.preflight()

    def preflight(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(w.report(self.root, preflight=True), 0)

    def storage_receipts(self):
        digest = w.hashlib.sha256((self.root / "sources.json").read_bytes()).hexdigest()
        for side in ("windows", "linux", "ssh"):
            start = {"side": side, "runId": side, "sourcesDigest": digest, "startedAt": self.at, "freeBefore": 800}
            self.put(f"storage/{side}/before.json", start)
            self.put(f"storage/{side}/storage.json", {**start, "status": "RECLAIMED", "freeAtCleanup": 100,
                                                     "freeAfter": 90, "logicalBytes": 700, "finishedAt": self.at})

    def put(self, path, obj):
        file = self.root / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(json.dumps(obj), encoding="utf8")

    def run_report(self, expected):
        with redirect_stdout(StringIO()):
            self.assertEqual(w.report(self.root), expected)

    def test_all_cells_required(self):
        self.run_report(0)
        (self.cell / "checks.json").unlink()
        self.run_report(1)

    def test_ready_for_cleanup_is_not_a_pass(self):
        (self.root / "storage/windows/storage.json").unlink()
        self.preflight()
        pre = w.read(next(self.root.glob("preflight-*.json")))
        self.assertEqual(pre["status"], "READY_FOR_CLEANUP")
        self.run_report(1)
        (self.root / "storage/ssh/before.json").unlink()
        with redirect_stdout(StringIO()):
            self.assertEqual(w.report(self.root, preflight=True), 1)

    def test_legacy_coexists_with_previous_pair(self):
        self.put("sources.json", {**w.read(self.root / "sources.json"), "legacy": w.LEGACY})
        self.storage_receipts()
        self.run_report(1)
        for name in ("windows-ssh-upgrade", "linux-upgrade"):
            reg = self.root / name / "registry.json"
            self.put(reg, {**w.read(reg), "legacyCli": {"name": "@himate/knowledge-cli", "version": "0.26.22",
                                                        "sha256": "d"*64}})
            for stage in w.recovery_stages(True):
                path = self.root / name / stage / "browser.json"
                self.put(path, {**w.read(path), "previous": {"cli": "0.26.22", "mcp": None}})
        self.preflight()
        self.run_report(0)

    def test_missing_extra_volume_after_preflight(self):
        base = self.root / "storage"
        self.put(base / "extra/before.json", {**w.read(base / "ssh/before.json"), "runId": "extra"})
        self.preflight()
        (base / "extra").rename(self.root / "omitted")
        self.run_report(1)

    def test_reject_unproven_results(self):
        for file, change in [
            ("checks.json", lambda d: d["B08"]["proofs"].pop("sourceCheck")),
            ("checks.json", lambda d: d["B08"]["proofs"].pop("codeCheck")),
            ("checks.json", lambda d: d["B08"]["proofs"].update(codeCheck="sourceCheck.json")),
            ("skills.json", lambda d: d["sessions"][0].pop("followUp")),
            ("skills.json", lambda d: d["sessions"][0]["followUp"].update(invocation="first")),
            ("skills.json", lambda d: d["sessions"][0]["followUp"].update(uris=[])),
            ("skills.json", lambda d: d["sessions"][0]["followUp"].update(uris=["another-card"])),
            ("checks.json", lambda d: d["B01"].update(status="NOT_RUN")),
            ("checks.json", lambda d: d["U01"].update(evidence=["../branches.json"])),
            ("checks.json", lambda d: d["U01"].update(evidence=["checks.json"])),
            ("registry.json", lambda d: d["rounds"][1][0].update(sha256="b"*64)),
            ("update/browser.json", lambda d: d.update(installs=0)),
            ("checks.json", lambda d: d["U05"]["proofs"].pop("setupFallback")),
            ("checks.json", lambda d: d["B06"]["proofs"].update(cliMissing="cliRestored.json")),
            ("recover-saved/browser.json", lambda d: d.update(automaticRecovery=False)),
            ("recover-saved/browser.json", lambda d: d["steps"][0].update(reloads=1)),
            ("recover-fresh/browser.json", lambda d: d["previous"].update(mcp="0.4.11")),
            ("recover-fresh/browser.json", lambda d: d.update(conversationId="unexpected")),
            ("recover-fresh/restart/browser.json", lambda d: d.update(remoteRoot="/other")),
            ("recover-fresh/restart/browser.json", lambda d: d.update(finishedAt="2026-01-02T01:01:00Z")),
            ("../storage/ssh/storage.json", lambda d: d.update(status="PREVIEW")),
            ("../storage/windows/storage.json", lambda d: d.update(sourcesDigest="f"*64)),
            ("rebind/browser.json", lambda d: d.update(mode="local")),
            ("verify/browser.json", lambda d: d.update(remoteRoot="/wrong")),
            ("commands.json", lambda d: d["steps"][1].update(outcome="EXPECTED_BLOCK")),
            ("commands.json", lambda d: d["steps"][0].update(exit_code=1)),
            ("commands.json", lambda d: d["steps"][-1].update(codes=["ANOTHER_ERROR"])),
            ("commands.json", lambda d: d["steps"].pop()),
            ("commands.json", lambda d: d["advertised_cli"].append("new")),
            ("commands.json", lambda d: d.pop("root_isolation")),
            ("commands.json", lambda d: d["root_isolation"]["legacy"].update(mcp="ok")),
            ("commands.json", lambda d: d["root_isolation"]["cli"].__setitem__(1, "seven")),
            ("commands.json", lambda d: d.update(fixture="windows-ssh-cold")),
            ("commands.json", lambda d: d.update(startedAt="2025-01-01T00:00:00Z")),
            ("skills.json", lambda d: d.update(candidateTree="another")),
            ("skills.json", lambda d: d["sessions"][0].update(id="linux-coldB08")),
            ("skills.json", lambda d: d["sessions"].pop()),
            ("skills.json", lambda d: d["sessions"][1].update(queryCase="B08")),
            ("skills.json", lambda d: d["sessions"][2].update(citations=[])),
            ("samples.json", lambda d: d.update(archive_sha256="0"*64)),
            ("samples.json", lambda d: d.update(test_commit="0"*40)),
            ("samples.json", lambda d: d.update(raw=7)),
            ("samples.json", lambda d: d.update(verified=["card-0"]*10)),
            ("performance.json", lambda d: d["fixtures"]["v1"].update(content_sha256="0"*64)),
            ("performance.json", lambda d: d["results"]["unchanged"].update(mode="full")),
            ("performance.json", lambda d: d["results"]["graph"].update(components=1000)),
            ("performance.json", lambda d: d["results"]["search"].update(milliseconds=-1)),
            ("../branches.json", lambda d: d["edges"].pop()),
        ]:
            with self.subTest(file=file):
                path = self.cell / file
                original = path.read_bytes()
                record = w.read(path)
                change(record)
                self.put(path, record)
                self.run_report(1)
                path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
