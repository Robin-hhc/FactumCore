"""Offline Git scenarios and synthetic report checks. These never certify a beta."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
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
        for change in ("src/services/knowledge-cli-update-service.js", "src/services/knowledge-ssh.js",
                       "public/js/knowledge-projects.js", "src/services/knowledge-projects.js",
                       "himate/himate-skills/skills/hs-knowledge-setup/scripts/setup.cjs"):
            (self.repo / change).parent.mkdir(parents=True, exist_ok=True)
            self.start = self.current
            self.current = self.commit(change, "installation")
            self.assertTrue(needed())

    def test_project_ui_is_detected_on_the_pinned_commit(self):
        (self.repo / "public").mkdir()
        old = self.commit("public/index.html", "<body>global</body>")
        new = self.commit("public/index.html", '<script src="js/knowledge-projects.js"></script>')
        (self.repo / "public/index.html").write_text("local changes")
        self.assertFalse(w.project_binding(self.repo, old))
        self.assertTrue(w.project_binding(self.repo, new))
        self.assertIn("beta/projects.cjs", w.CONTROLS)
        self.assertIn("beta/project-smoke.cjs", w.CONTROLS)
        self.assertIn("beta/project-matrix.cjs", w.CONTROLS)
        self.assertIn("beta/project-revisit.cjs", w.CONTROLS)
        self.assertIn("beta/mcp_benchmark.py", w.CONTROLS)
        self.assertIn("acceptance/openflow.cjs", w.CONTROLS)

    def test_project_links_and_native_requests_are_independent_capabilities(self):
        for directory in ("public/js", "src/services", "himate/himate-tools/knowledge-mcp/src"):
            (self.repo / directory).mkdir(parents=True)
        old = self.commit("public/js/knowledge-projects.js", "mainId")
        linked = self.commit("public/js/knowledge-projects.js", "linkedIds")
        self.assertFalse(w.linked_libraries(self.repo, old))
        self.assertTrue(w.linked_libraries(self.repo, linked))
        (self.repo / "src/master/routes").mkdir(parents=True)
        snapshots = self.commit("src/master/routes/knowledge-snapshot-routes.js", "snapshot endpoint")
        self.assertFalse(w.citation_snapshots(self.repo, linked))
        self.assertTrue(w.citation_snapshots(self.repo, snapshots))
        self.assertEqual(w.query_mode(self.repo, linked, self.repo, linked), "aggregate")
        old_cli = self.commit("himate/himate-tools/knowledge-mcp/src/cli.js", "fixed")
        self.commit("src/services/knowledge-native-query.js", "adapter")
        host = self.commit("src/services/knowledge-workflow-gateway.js", "multi_root createNativeQuery")
        new_cli = self.commit("himate/himate-tools/knowledge-mcp/src/cli.js", "knowledge_roots")
        self.assertEqual(w.query_mode(self.repo, host, self.repo, old_cli), "aggregate")
        self.assertEqual(w.query_mode(self.repo, linked, self.repo, new_cli), "aggregate")
        self.assertEqual(w.query_mode(self.repo, host, self.repo, new_cli), "native")
        gateway = self.commit("src/services/knowledge-workflow-gateway.js",
                              "multi_root createNativeQuery createProjectQuery(")
        self.assertEqual(w.query_mode(self.repo, gateway, self.repo, new_cli), "native")
        project = self.commit("src/services/knowledge-native-query.js", "createMultiQuery(")
        self.assertEqual(w.query_mode(self.repo, project, self.repo, new_cli), "shared")
        self.assertEqual(w.query_mode(self.repo, project, self.repo, old_cli), "aggregate")

    def test_shared_query_proofs_only_in_both_candidate_cold_cells(self):
        previous = self.repo / "previous.json"
        versions = {"cli": "0.26.39", "mcp": "0.4.17"}
        w.save(previous, {**versions, "factumcore": self.start, "openflow": self.start})
        frozen = {"previous": self.start, "candidate": self.current, "refs": {}}
        host = self.repo / "openflow"
        host.mkdir()
        for mode in ("aggregate", "native", "shared"):
            out = self.repo / mode
            args = SimpleNamespace(previous=previous, out=out, factumcore=self.repo, openflow=host,
                                   factumcore_pr=[], openflow_pr=[], legacy_022=False)
            with patch.object(w, "pin", return_value=frozen), patch.object(w, "git", return_value=""), \
                    patch.object(w, "project_binding", return_value=True), patch.object(w, "linked_libraries", return_value=True), \
                    patch.object(w, "query_mode", return_value=mode), patch.object(w, "versions", return_value=versions), \
                    patch.object(w, "inventory", return_value={"skill": "test"}), redirect_stdout(StringIO()):
                w.prepare(args)
            for cell in w.CELLS:
                expected = mode == "shared" and cell.endswith("-cold")
                cases = w.read(out / cell / "checks.json")
                self.assertEqual(len(cases), 17 if cell.endswith("-cold") else 22)
                self.assertEqual("partialQuery" in w.read(out / cell / "sessions.json"), expected)
                self.assertEqual("partialPrompt" in cases["B08"], expected)
                proofs = cases["B08"]["proofs"]
                for name in ("queryDelay", "partialPreview", "cancelIsolation", "clientRecovery"):
                    self.assertEqual(name in proofs, expected)
                self.assertEqual("driveIsolation" in proofs, expected and cell.startswith("windows"))
                self.assertIn("dualPreview", proofs)

    def test_prepare_separates_missing_mcp_from_normal_upgrade(self):
        old = {"cli": "0.26.33", "mcp": "0.4.10"}
        candidate = {"cli": "0.26.34", "mcp": "0.4.11"}
        previous = self.repo / "previous.json"
        w.save(previous, {**old, "factumcore": self.start, "openflow": self.start})
        host = self.repo / "host"
        host.mkdir()
        frozen = {"previous": self.start, "candidate": self.current, "refs": {}}
        for legacy, previous_projects in ((True, True), (False, False), (False, True)):
            out = self.repo / f"{legacy}-{previous_projects}"
            args = SimpleNamespace(previous=previous, out=out, factumcore=self.repo, openflow=host,
                                   factumcore_pr=[], openflow_pr=[], legacy_022=legacy)
            with patch.object(w, "pin", return_value=frozen), patch.object(w, "git", return_value=""), \
                    patch.object(w, "project_binding", side_effect=[previous_projects, True, False]) as detected, \
                    patch.object(w, "versions", side_effect=[old, candidate]), \
                    patch.object(w, "inventory", return_value={"skill": "test"}), redirect_stdout(StringIO()):
                w.prepare(args)
            if legacy:
                detected.assert_called_with(host, w.LEGACY["openflow"])
            sources = w.read(out / "sources.json")
            self.assertEqual(sources["projectBinding"], {"previous": previous_projects, "candidate": True,
                                                         **({"legacy": False} if legacy else {})})
            for cell in w.CELLS:
                folder = out / cell
                cold = cell.endswith("-cold")
                fresh = w.read(folder / "recover-fresh.json")
                self.assertTrue(fresh["projectBinding"])
                self.assertEqual(fresh["workspacePath"], "")
                self.assertNotIn("previousProjectBinding", fresh)
                self.assertNotIn("sharedWorkspacePath", fresh)
                config = w.read(folder / "candidate.json")
                self.assertEqual((config["otherWorkspacePath"], config["sharedWorkspacePath"]), ("", ""))
                required = w.read(folder / "checks.json")
                self.assertTrue({"lateScan", "lateEdit", "directoryErrors"} <= required["B07"]["proofs"].keys())
                self.assertEqual({"sourceCheck", "codeCheck", "revisitCitation"}, required["B08"]["proofs"].keys())
                self.assertEqual(sources["cases"]["B08"]["followUpPrompt"], required["B08"]["followUpPrompt"])
                self.assertNotIn("previousMcpVersion", fresh)
                self.assertEqual(fresh["previousCliVersion"], candidate["cli"] if cold else
                                 ("0.26.22" if legacy else old["cli"]))
                self.assertEqual((folder / "recover-saved.json").exists(), not cold)
                if not cold:
                    self.assertEqual(w.read(folder / "recover-saved.json")["previousProjectBinding"],
                                     previous_projects and not legacy)
                    self.assertEqual(w.read(folder / "candidate.json")["previousProjectBinding"], previous_projects)
                    self.assertEqual(w.read(folder / "previous.json")["projectBinding"], previous_projects)
                    self.assertEqual("workspacePath" in w.read(folder / "previous.json"), previous_projects)
                    self.assertEqual(w.read(folder / "candidate.json")["previousMcpVersion"], old["mcp"])
                    self.assertEqual(w.read(folder / "previous.json")["cliVersion"], old["cli"])

    def test_controller_requires_the_locked_parser_version(self):
        mcp = self.repo / "himate/himate-tools/knowledge-mcp"
        parser = mcp / "node_modules/marked"
        parser.mkdir(parents=True)
        w.save(mcp / "package-lock.json", {"packages": {"node_modules/marked": {"version": "18.4.0"}}})
        w.save(parser / "package.json", {"version": "15.0.12"})
        with patch.object(w, "PROJECT", self.repo), self.assertRaisesRegex(ValueError, "Expected marked 18.4.0"):
            w.controls()

    def test_export_uses_only_the_frozen_driver_when_candidate_has_an_older_one(self):
        paths = [*w.SAMPLE_PATHS, "src", "public", "config", "extensions", "resources", "scripts",
                 "package.json", "package-lock.json", "start.js", "vendor", "message-ui", "workflow-modeler",
                 "dev/acceptance/other.cjs", "dev/acceptance/openflow.cjs", "dev/openflow_host.cjs",
                 "dev/package_knowledge_tools.py", "himate/himate-skills", "himate/himate-tools/knowledge-mcp/src",
                 "himate/himate-tools/knowledge-cli/distribution/models"]
        for name in paths:
            path = self.repo / name
            if not path.suffix:
                path /= "file"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}" if name == "package.json" else "candidate")
        self.git("add", *paths)
        sha = self.git("commit-tree", self.git("write-tree"), "-p", self.start, "-m", "Candidate")
        args = SimpleNamespace(run=self.repo, out=self.repo / "out", factumcore=self.repo, openflow=self.repo)
        item = {"previous": sha, "candidate": sha, "refs": {"refs/heads/test": sha}}
        w.save(self.repo / "sources.json", {"controls": w.controls(), "skills": {},
                                          "sources": {"factumcore": item, "openflow": item}})
        with redirect_stdout(StringIO()):
            w.export(args)
        with zipfile.ZipFile(args.out / "control.zip") as archive:
            self.assertEqual(archive.read("dev/acceptance/other.cjs"), b"candidate")
            for name in ("acceptance/openflow.cjs", "beta/mcp_benchmark.py", "beta/operations.py",
                         "beta/project-matrix.cjs", "beta/project-revisit.cjs", "beta/query-delay.cjs", "openflow_host.cjs"):
                self.assertEqual(archive.namelist().count("dev/" + name), 1)
                self.assertEqual(archive.read("dev/" + name), (w.HERE.parent / name).read_bytes())
            controller = args.out / "control"
            archive.extractall(controller)
        # The browser machine may have neither OpenFlow nor the MCP package installed.
        with patch.object(w, "HERE", controller / "dev/beta"), patch.object(w, "PROJECT", controller):
            self.assertEqual(w.controls(), w.read(args.run / "sources.json")["controls"])
        subprocess.run(["node", "-e", """
            const { inspect } = require('./dev/beta/skills.cjs');
            const uri = 'knowledge://alpha/card/sample?revision=abc';
            const link = '[card](' + uri + ')';
            const msg = { senderType: 'ai', senderId: 'coder', invocationId: 'i',
                content: ['~~~md', link, '~~~', link].join('\\n') };
            inspect([msg], null, null, [{ id: 'i', aiId: 'coder', status: 'succeeded' }])
                .then(row => require('node:assert/strict').deepEqual(row.citations.map(c => c.uri), [uri]));
        """], cwd=controller, check=True, timeout=30)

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


class ProjectMatrixTest(unittest.TestCase):
    data = {"prepared": "2026-01-01T00:00:00Z"}

    @staticmethod
    def matrix(ssh=False):
        base = r"\\test\share\labs" if ssh else "/labs"
        workspaces = {"P": base, "M": base + "/team", "Q": base + "/te",
                      "D": r"C:\default" if ssh else "/default"}
        libraries = {}
        for key, suffix in (("A", "/team/first"), ("B", "/team-two/second")):
            root = base + suffix
            libraries[key] = {"id": "lib-" + key, "rootId": key.lower() * 32,
                              "knowledgeRoot": root.upper() if ssh else root,
                              "execution": "/srv" + suffix if ssh else root}
        cards = {
            "A": {"docs": ["baseline-handbook.md", "profile2-change.md"], "links": []},
            "B": {"docs": ["baseline-handbook.docx", "profile2-change.pdf"],
                  "links": ["tx-profile1-queue-admission", "tx-profile2-queue-watermark"],
                  "opened": ["tx-profile1-queue-admission", "tx-profile2-queue-watermark"]},
        }
        rows = []
        for key, scan in (("P", ["A", "B"]), ("M", ["A"]), ("Q", []), ("D", None)):
            for active in ([[key]] if key == "D" else [[key], ["Q", "M", "P"]]):
                for links in ([], ["A"], ["B"], ["B", "A"]):
                    if (key, links) in (("P", ["B"]), ("Q", ["A"]), ("D", ["B"])):
                        continue
                    rows.append({"project": key, "active": active, "links": links, "scanned": scan,
                                 "main": links[0] if len(links) == 1 else None, "implicit": len(links) == 1,
                                 "reads": [{"library": k, "rootId": libraries[k]["rootId"],
                                            "execution": libraries[k]["execution"], "revision": "r1",
                                            "viewRevision": ("c" if k == "A" else "d") * 32,
                                            "cardId": "tx-profile1-peer-busy", **cards[k]} for k in links]})
        return {"status": "PASS", "deployment": "windows-ssh" if ssh else "linux",
                "startedAt": "2026-01-01T01:00:00Z", "finishedAt": "2026-01-01T02:00:00Z",
                "empty": [0, 1, 2], "cases": rows, "libraries": libraries, "defaultWithoutLinks": True,
                "conversations": {"P": ["p1", "p2"], "M": ["m1"], "Q": ["q1"], "D": ["d1"]},
                "projects": {k: {"id": k, "workspacePath": v} for k, v in workspaces.items()}}

    def audit(self, record):
        def passed(name):
            self.assertEqual(name, "project-matrix/matrix.json")
            return record
        return w.audit_project_matrix(self.data, passed, record["deployment"])

    def test_matrix_uses_path_components_and_checks_every_binding(self):
        for ssh in (False, True):
            record = self.matrix(ssh)
            self.assertEqual(self.audit(record), {"cases": 23, "noProject": 3, "reads": 23})
            rows = record["cases"]
            for i in range(len(rows)):
                with self.subTest(ssh=ssh, missing=i), self.assertRaises(ValueError):
                    self.audit({**record, "cases": rows[:i] + rows[i + 1:]})
            rows.append(rows[-1])
            with self.assertRaises(ValueError):
                self.audit(record)

    def test_matrix_rejects_ambiguous_paths_missing_reads_and_unintended_fallbacks(self):
        r = self.matrix(ssh=True)
        with self.assertRaises(ValueError):
            w.audit_project_matrix(self.data, lambda _: r, "linux")
        empty, single, dual = r["cases"][:3]
        a, b = r["libraries"].values()
        for row, fields in (
            (r, {"empty": [0, 2]}), (r, {"startedAt": "2025-12-01T00:00:00Z"}),
            (r, {"defaultWithoutLinks": False}), (r["conversations"], {"P": ["p1"]}),
            (r["cases"][-1], {"scanned": []}), (r["projects"]["D"], {"workspacePath": "relative"}),
            (r["conversations"], {"P": ["p1", "m1"]}), (dual["reads"][1], {"viewRevision": "e" * 32}),
            (r["projects"]["Q"], {"workspacePath": r"Y:\labs"}),
            (r["projects"]["Q"], {"workspacePath": r"\\?\Y:\labs"}),
            (r["projects"]["Q"], {"workspacePath": b["knowledgeRoot"]}),
            (r["projects"]["M"], {"workspacePath": r"\\test\share\labs\missing\..\team"}),
            (r["projects"]["Q"], {"id": "M"}), (a, {"knowledgeRoot": b["knowledgeRoot"]}),
            (a, {"rootId": b["rootId"]}), (b, {"execution": a["execution"]}),
            (empty, {"implicit": True}), (empty, {"reads": single["reads"]}), (empty, {"reads": {}}),
            (single, {"main": None}), (dual, {"implicit": True}), (dual, {"active": ["Q"]}),
            (dual, {"scanned": ["A"]}), (dual, {"reads": single["reads"] * 2}),
            (dual["reads"][0], {"execution": a["execution"]}), (dual["reads"][1], {"revision": " "}),
            (dual["reads"][1], {"rootId": b["rootId"]}), (dual["reads"][0], {"cardId": "another"}),
            (dual["reads"][0], {"links": []}), (dual["reads"][1], {"docs": dual["reads"][0]["docs"]}),
        ):
            with self.subTest(fields=fields), patch.dict(row, fields), self.assertRaises(ValueError):
                self.audit(r)


class MultiQueryTest(unittest.TestCase):
    def test_truncated_passage_only_keeps_the_whole_card(self):
        root = "a" * 32
        base = f"knowledge://{root}/card/sample?revision=r"
        uris = [base, base + "&paragraph=1", base + "&paragraph=2"]
        for proof in [dict(excerpt="text"), dict(excerptSha256=w.excerpt_digest({"excerpt": "text"}))]:
            passages = [dict(uri=uri, paragraph=n, **proof) for n, uri in enumerate(uris[1:], 1)]
            q = dict(name="knowledge_read", invocation="i", card="sample", revision="r", rootId=root,
                     uris=uris, passages=passages)
            turn = dict(invocation="i", queries=[q], citations=[dict(invocation="i", uri=base)])
            self.assertEqual(w.read_uris(q, root), uris)
            partial = dict(q, passages=[passages[0], dict(passages[1], truncated=True)])
            for queries in [[partial], [partial, q], [q, partial]]:
                turn["queries"] = queries
                w.audit_read_links([turn])
                for uri in uris[1:]:
                    with self.subTest(uri=uri, proof=proof), self.assertRaises(ValueError):
                        w.audit_read_links([dict(turn, citations=[dict(invocation="i", uri=uri)])])

    def test_missing_or_conflicting_receipts_never_authorize_no_project_citations(self):
        root = "c" * 32
        base = f"knowledge://{root}/card/a?revision=v"
        uri = base + "&paragraph=1"
        q = dict(name="knowledge_read", invocation="i", contextRoot=root, revision="v", card="a",
                 uris=[base, uri], passages=[dict(uri=uri, paragraph=1, excerpt="text")])
        turn = dict(invocation="i", queries=[q], citations=[dict(invocation="i", uri=uri)])
        w.audit_read_links([turn])
        digest = w.excerpt_digest({"excerpt": "text"})
        with patch.dict(q, passages=[dict(uri=uri, paragraph=1, excerptSha256=digest)]):
            w.audit_read_links([turn])
        for change in [dict(contextRoot=None), dict(rootId="d"*32), dict(contextRevision="old"),
                       dict(unverified=True), dict(passages=[dict(uri=uri, paragraph=1, excerptSha256="truncated")]),
                       dict(execution="a", contextPath="b"),
                       dict(requestLibrary="A", libraryId="B"), dict(receiptExecutionId="a", executionId="b"),
                       dict(passages=[dict(uri=uri, paragraph=99, excerpt="wrong")])]:
            with self.subTest(change=change), patch.dict(q, change), self.assertRaises(ValueError):
                w.audit_read_links([turn])

    def test_history_only_covers_reads_without_a_matching_failure_or_with_a_good_retry(self):
        root = "a" * 32
        uri = f"knowledge://{root}/card/shared?revision=r"
        read = dict(name="knowledge_read", card="shared", revision="r", contextRevision="r",
                    rootId=root, invocation="first", uris=[uri])
        first = dict(invocation="first", queries=[read], citations=[dict(invocation="first", uri=uri)])
        second = dict(invocation="second", citations=[dict(invocation="second", uri=uri)])
        for scope in [{}, dict(requestRoot="/A"), dict(requestLibrary="A")]:
            with self.subTest(scope=scope), patch.dict(read, scope):
                def check(*attempts):
                    w.audit_read_links([first, dict(second, queries=attempts)], None if scope else root)

                retry = dict(read, invocation="second", requestCard="shared", requestRevision="r")
                failed = dict(name="knowledge_read", invocation="second", requestCard="shared",
                              requestRevision="r", failed=True, uris=[], **scope)
                check()
                for bad in [failed, dict(retry, contextRevision="wrong"), dict(retry, failed=True)]:
                    with self.assertRaises(ValueError):
                        check(bad)
                    check(bad, retry)
                    check(retry, bad)
                check(dict(failed, requestCard="different"))
                check(dict(failed, requestRevision="other"))
                if scope:
                    check(dict(failed, **{next(iter(scope)): "B"}))
                check(dict(name="knowledge_read", invocation="second", failed=True, uris=[]))

    def test_visible_occurrences_and_verbatim_gfm_source(self):
        href = "knowledge://" + "b"*32 + "/card/a?revision=1"
        raw = f"[A | TX]({href})"
        source = raw.replace("|", r"\|")
        link = dict(block=0, raw=raw, uri=href, index=0)
        dom = dict(uri=href, decorated=True, title="A | TX")
        answer = dict(blocks=[source + " " + source], links=[link, dict(link, index=1)], dom=[dom, dom], finalStart=0)
        turn = dict(answer=answer, citations=answer["links"])
        w.audit_delivery(turn, {href})
        for change in [dict(dom=[dom]), dict(blocks=[source]), dict(blocks=["wrong"]),
                       dict(links=[link, dict(link, raw='<a href="' + href + '">', index=1)])]:
            with self.subTest(change=change), patch.dict(answer, change), self.assertRaises(ValueError):
                w.audit_delivery(turn, {href})

    def test_b08_single_root_revisit_needs_original_snapshot_on_each_turn(self):
        root, revision, card = "a" * 32, "b" * 32, "tx-profile1-peer-busy"
        link = f"knowledge://{root}/card/{card}?revision={revision}"
        second = link + "&paragraph=2"
        hover = [{"message": message, "uri": uri, "text": "80 ms 引用时快照 查看最新知识卡",
                  "snapshot": {"rootId": root, "card": card, "revision": revision, "reads": 0}}
                 for message, uri in [("first", link), ("second", second)]]
        row = {"hover": hover, "citations": [{"message": "first", "uri": link, "invocation": "a"}],
               "followUp": {"message": "second", "uris": [second], "invocation": "b"},
               "queries": [{"name": "knowledge_read", "invocation": "a", "uris": [link, second]}]}
        hover[1]["passage"] = "80 ms"
        row["queries"][0]["passages"] = [dict(uri=second, paragraph=2, excerpt="80 ms")]
        latest = dict(message="first", uri=link, rootId=root, revision="c"*32, card=card, highlights=0, text="84 ms")
        row["transition"] = dict(latest=latest, after=dict(hover[0]))
        w.audit_single_revisit(row, root)
        with patch.dict(row["queries"][0], passages=[dict(uri=second, paragraph=2,
                        excerptSha256=w.excerpt_digest({"excerpt": " 80    ms "}))]):
            w.audit_single_revisit(row, root)
            with patch.dict(hover[1], passage="84 ms"), self.assertRaises(ValueError):
                w.audit_single_revisit(row, root)
        for target, changes in (
            (latest, {"revision": revision}), (latest, {"text": "80 ms"}), (latest, {"highlights": 1}),
            (latest, {"message": "second"}), (hover[1], {"passage": "another sentence"}),
            (row, {"hover": hover[:1]}), (hover[0], {"message": "other"}), (hover[1], {"message": "first"}),
            (hover[0], {"text": "80ms 查看最新知识卡"}), (hover[1], {"text": "84 毫秒 引用时快照 查看最新知识卡"}),
            (hover[0]["snapshot"], {"rootId": "c" * 32}), (hover[1]["snapshot"], {"revision": "c" * 32}),
            (hover[1]["snapshot"], {"reads": 1}), (row["queries"][0], {"uris": [link]}),
        ):
            with self.subTest(changes=changes), patch.dict(target, changes), self.assertRaises(ValueError):
                w.audit_single_revisit(row, root)

    def test_contrast_reuses_only_post_patrol_grants_and_cited_previews(self):
        matrix = ProjectMatrixTest.matrix(ssh=True)
        both, = [c for c in matrix["cases"] if c["project"] == "M" and len(c["active"]) == 3 and len(c["links"]) == 2]
        data = {**ProjectMatrixTest.data, "nativeRequests": True, "citationSnapshots": False,
                "cases": w.read(w.HERE / "cases.json")}
        turn = {"invocation": "answer", "queries": [], "citations": [],
                "reads": [{"role": "coder", "skill": "hs-knowledge-query", "invocation": "answer"}]}
        row = {"id": "m1", "deployment": "windows-ssh", "mode": "native", "turns": [turn],
               "question": data["cases"]["B12"]["contrastPrompt"], "origins": [], "hover": [],
               "startedAt": "2026-01-01T02:00:01Z", "finishedAt": "2026-01-01T02:00:10Z",
               "answer": "A 84 ms, B 80 ms"}
        for label in ("A", "B"):
            readback, = [r for r in both["reads"] if r["library"] == label]
            root, card, revision = readback["rootId"], readback["cardId"], readback["viewRevision"]
            uri = f"knowledge://{root}/card/{card}?revision={revision}&paragraph=2"
            origin = {"card": card, "rootId": root, "revision": revision, "uris": [uri.split("&")[0], uri],
                      "passages": [dict(uri=uri.split("&")[0] + "&paragraph=1", paragraph=1, excerpt="first"),
                                   dict(uri=uri, paragraph=2, excerpt="84 毫秒" if label == "A" else "80ms")],
                      "projectId": "M", "libraryId": matrix["libraries"][label]["id"], "executionId": "ssh",
                      "libraryRevision": readback["revision"], "execution": readback["execution"]}
            row["origins"].append(origin)
            match = {**origin, "invocation": "answer", "requestRoot": origin["execution"],
                     "contextPath": origin["execution"], "contextRoot": root}
            turn["queries"].extend([{**match, "name": "knowledge_search"},
                                    {**match, "name": "knowledge_read", "requestCard": card, "requestRevision": revision}])
            turn["citations"].append({"invocation": "answer", "message": "msg", "uri": uri})
            row["answer"] += f" [{label}]({uri})"
            row["hover"].append({"label": label, "uri": uri, "text": "84 毫秒" if label == "A" else "80ms"})
        a, b = row["hover"]
        row["hover"].append(dict(a))
        w.audit_revisit(data, matrix, row)
        with patch.dict(data, {"citationSnapshots": True}):
            links = [dict(uri=c["uri"], index=i, block=0, position=4, raw=f"[{'AB'[i]}]({c['uri']})")
                     for i, c in enumerate(turn["citations"])]
            for i, c in enumerate(turn["citations"]):
                c["index"] = i
            turn["answer"] = dict(blocks=[row["answer"]], links=links, finalStart=0,
                                  dom=[dict(uri=c["uri"], title="AB"[i], decorated=True) for i, c in enumerate(links)])
            visits = [{**link, **origin} for link, origin in zip(row["hover"], row["origins"])]
            for item, origin in zip(row["hover"], [*row["origins"], row["origins"][0]]):
                item["passage"] = item["text"]
                item["text"] += "\n引用时快照\n查看最新知识卡 ↗"
                item["message"] = "msg"
                item["snapshot"] = {k: origin[k] for k in ("card", "rootId", "revision")}
                item["snapshot"]["reads"] = 0
            with self.assertRaisesRegex(ValueError, "latest-card"):
                w.audit_revisit(data, matrix, row)
            row["latest"] = visits
            w.audit_revisit(data, matrix, row)
            for bad in [dict(dom=[]), dict(dom=turn["answer"]["dom"][::-1]), dict(blocks=["wrong"]), dict(finalStart=1)]:
                with patch.dict(turn["answer"], bad), self.assertRaises(ValueError):
                    w.audit_revisit(data, matrix, row)
            with patch.dict(b["snapshot"], {"reads": 1}), self.assertRaisesRegex(ValueError, "live read"):
                w.audit_revisit(data, matrix, row)
            for obj, fields in (
                (row, {"latest": visits[:1]}), (row, {"latest": visits[::-1]}),
                (visits[0], {"text": "80 ms"}), (visits[1], {"text": "80 ms / 84 ms"}),
                (visits[0], {"uri": b["uri"]}), (visits[1], {"rootId": visits[0]["rootId"]}),
                (visits[0], {"libraryId": visits[1]["libraryId"]}), (visits[0], {"projectId": "P"}),
                (visits[0], {"libraryRevision": "stale"}), (visits[1], {"revision": "stale"}),
                (visits[1], {"card": "different"}),
            ):
                with self.subTest(fields=fields), patch.dict(obj, fields), self.assertRaisesRegex(ValueError, "latest-card"):
                    w.audit_revisit(data, matrix, row)
            for text in ("80ms 打开完整知识卡", "80ms 查看最新知识卡", "80ms 引用时快照"):
                with patch.dict(b, {"text": text}), self.assertRaisesRegex(ValueError, "snapshot"):
                    w.audit_revisit(data, matrix, row)
        for obj, fields in (
            (row, {"deployment": "linux"}), (row, {"id": "p1"}), (row, {"startedAt": matrix["startedAt"]}),
            (row, {"question": "other"}), (row, {"hover": [a, b]}), (row, {"hover": [a, b, b]}),
            (row, {"answer": row["answer"].replace("84", "80")}), (row, {"answer": row["answer"].replace("80", "84")}),
            (b, {"text": a["text"]}), (data, {"citationSnapshots": None}),
            (b, {"uri": a["uri"]}), (row["origins"][0], {"libraryRevision": "stale"}),
            (turn, {"queries": turn["queries"][1:]}), (turn, {"citations": turn["citations"][:1]}),
            (both["reads"][0], {"viewRevision": "0" * 32}),
        ):
            with self.subTest(fields=fields), patch.dict(obj, fields), self.assertRaises(ValueError):
                w.audit_revisit(data, matrix, row)

    def test_each_turn_needs_both_exact_origins_even_if_card_and_revision_are_equal(self):
        card = "tx-profile1-peer-busy"
        smoke = {"cardId": card, "visits": []}
        turns = [{"invocation": i, "citations": []} for i in ("first", "follow", "short")]
        row = {"group": "multiQuery", "mode": "native", "turns": turns, "origins": []}
        turns[0]["reads"] = [{"skill": "hs-knowledge-query", "role": "coder", "invocation": "first"}]
        turns[0]["queries"] = []
        for label in ("A", "B"):
            root = label.lower()*32
            target = {"rootId": root, "execution": "/path/" + label, "libraryId": label,
                      "libraryRevision": "grant-" + label, "projectId": "P"}
            smoke["visits"].append({**target, "phase": "P-linked-" + label})
            uri = f"knowledge://{root}/card/{card}?revision=same"
            origin = {**target, "executionId": "remote", "uris": [uri], "card": card, "revision": "same"}
            row["origins"].append(origin)
            match = {**origin, "invocation": "first", "requestRoot": target["execution"],
                     "contextPath": target["execution"], "contextRoot": root}
            turns[0]["queries"].extend([{**match, "name": "knowledge_search"},
                                       {**match, "name": "knowledge_read", "requestCard": card, "requestRevision": "same"}])
            for turn in turns:
                turn["citations"].append({"invocation": turn["invocation"], "uri": uri})

        def audit(native=True):
            return w.audit_multi_query({"nativeRequests": native}, {"sessions": [row]}, smoke)

        self.assertEqual(audit(), "native")
        extra = turns[0]["queries"][1].copy()
        link = extra["uris"][0].replace(card, "other")
        extra.update(invocation="follow", card="other", requestCard="other", uris=[link])
        with patch.dict(turns[1], queries=[extra]):
            for i, turn in enumerate(turns):
                mixed = [*turn["citations"], {"invocation": turn["invocation"], "uri": link}]
                with patch.dict(turn, citations=mixed):
                    if i:
                        self.assertEqual(audit(), "native")
                    else:
                        with self.assertRaisesRegex(ValueError, "Unverified citation"):
                            audit()
                    with patch.dict(extra, contextRoot="b"*32), self.assertRaisesRegex(ValueError, "Unverified citation"):
                        audit()
        for turn in turns:
            with patch.dict(turn, citations=[turn["citations"][0]]), self.assertRaises(ValueError):
                audit()
        for q in turns[0]["queries"]:
            for key in ("requestRoot", "contextPath", "executionId", "rootId", "revision"):
                with patch.dict(q, {key: "other"}), self.assertRaises(ValueError):
                    audit()
        with self.assertRaises(ValueError):
            audit(False)
        row["mode"] = "aggregate"
        first = turns[0]
        batch = {"invocation": "first", "defaultScope": True, "searched": 2, "total": 2, "failures": 0}
        first["searches"] = [batch]
        first["queries"] = first["queries"][::2] + first["queries"][1::2]
        for q in first["queries"]:
            del q["requestRoot"]
            if q["name"] == "knowledge_search":
                q["searchIndex"] = 0
                for key in ("execution", "executionId", "contextPath", "contextRoot"):
                    del q[key]
            else:
                q["requestLibrary"] = q["libraryId"]
        self.assertEqual(audit(False), "aggregate")
        for turn in turns:
            mixed = [*turn["citations"], {"invocation": turn["invocation"], "uri": link}]
            with patch.dict(turn, citations=mixed), self.assertRaisesRegex(ValueError, "Unverified citation"):
                audit(False)
        with self.assertRaises(ValueError):
            audit()
        for obj, fields in (
            (batch, {"defaultScope": False}), (batch, {"searched": 1}), (batch, {"failures": 1}),
            (batch, {"total": 3}), (first, {"searches": []}), (first["queries"][0], {"requestLibrary": "A"}),
            (first["queries"][1], {"rootId": "a" * 32}), (first["queries"][-1], {"requestLibrary": "A"}),
            (first["queries"][-1], {"contextPath": "/path/A"}), (first["queries"][-1], {"executionId": "other"})
        ):
            with self.subTest(fields=fields), patch.dict(obj, fields), self.assertRaises(ValueError):
                audit(False)
        for query in (first["queries"][1], first["queries"][-1]):
            for key in ("execution", "contextPath", "contextRoot", "executionId"):
                query.pop(key, None)
        row["origins"][1].pop("executionId")
        self.assertEqual(audit(False), "aggregate")
        for change in ({"contextRoot": "a"*32}, {"contextPath": "/path/A"}, {"contextRoot": None},
                       {"receiptExecutionId": ""}, {"executionId": None}):
            with patch.dict(first["queries"][-1], change), self.assertRaises(ValueError):
                audit(False)
        with patch.dict(first["queries"][2], receiptExecutionId="other"), self.assertRaises(ValueError):
            audit(False)

        self.check_partial(smoke, row, first, batch)
        first["searches"].append(batch.copy())
        with patch.dict(first["queries"][1], searchIndex=1), self.assertRaises(ValueError):
            audit(False)


    def check_partial(self, smoke, row, first, batch):
        data = {"nativeRequests": False, "linkedLibraries": {"candidate": True}, "sharedQuery": True,
                "prepared": "2026-01-02T01:00:00Z"}
        smoke["finishedAt"] = "2026-01-02T01:00:30Z"
        row.update(id="conv_restored", createdAt="2026-01-02T01:03:00Z")
        search = dict(batch, invocation="fault", searched=1, failures=1, failed=[{"libraryId": "B", "reason": "timeout"}])
        turn = dict(first, invocation="fault", searches=[search], searchAttempts=1)
        for key, values in (("queries", first["queries"][::2]), ("citations", first["citations"][:1]),
                            ("reads", first["reads"])):
            turn[key] = [dict(r, invocation="fault") for r in values]
        attempt = {"id": "fault", "startedAt": "2026-01-02T01:01:00Z", "finishedAt": "2026-01-02T01:02:00Z"}
        partial = dict(row, id="conv_fault", group="partialQuery", turns=[turn], invocations=[attempt],
                       origins=row["origins"][:1])
        proof = {"sessions": [row, partial], "cell": "linux-cold"}
        log = [{"event": event, "library": lib, "invocationId": call, "at": f"2026-01-02T01:{stamp}Z"}
               for call, event, lib, stamp in [
                   ("fault", "resolve", "A", "01:01"), ("fault", "resolve", "B", "01:01"),
                   ("fault", "held", "B", "01:01"), ("fault", "released", "B", "02:01"),
                   ("first", "resolve", "A", "03:01"), ("first", "resolve", "B", "03:01")]]

        def audit():
            return w.audit_multi_query(data, proof, smoke, log)

        self.assertEqual(audit(), "aggregate")
        failed = dict(name="knowledge_read", invocation="fault", requestLibrary="A", failed=True,
                      requestCard=smoke["cardId"], uris=[])
        with patch.dict(turn, queries=[failed, *turn["queries"]]):
            self.assertEqual(audit(), "aggregate")
            with patch.dict(failed, requestLibrary="B"), self.assertRaises(ValueError):
                audit()
        for obj, change in (
            (proof, {"sessions": [row]}), (partial, {"id": row["id"]}),
            (turn, {"searchAttempts": 2}), (turn, {"citations": [*turn["citations"], first["citations"][1]]}),
            (log[2], {"library": "A"}), (log[3], {"event": "expired"}), (log[5], {"event": "held"}),
            (log[4], {"invocationId": "foreign"}), (log[3], {"at": row["createdAt"].replace("03:", "04:")}),
            (turn, {"queries": first["queries"]}), (turn, {"queries": turn["queries"][:1]}),
            (search, {"defaultScope": False}), (search, {"searched": True}), (search, {"total": 1}),
            (search, {"failed": []}), (search["failed"][0], {"libraryId": "A"}),
            (search["failed"][0], {"reason": "unavailable"}), (row, {"createdAt": smoke["finishedAt"]}),
            (attempt, {"finishedAt": data["prepared"]}), (batch, {"searched": 1})
        ):
            with self.subTest(change=change), patch.dict(obj, change), self.assertRaises(ValueError):
                audit()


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
                 "projectBinding": {"previous": False, "candidate": False},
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
                         "hubBinding": not first, "projectBinding": False,
                         "startedAt": self.at, "finishedAt": self.at, "conversationId": cell,
                         "root": "/" + cell, "remoteRoot": "/" + cell, "mode": "local" if deployment == "linux" else "ssh_mcp"})
            for phase in w.recovery_stages(upgrade):
                saved = phase == "recover-saved"
                name = cell + "-" + phase
                common = {"status": "PASS", "hubBinding": True, "projectBinding": False, "deployment": deployment, "versions": pair,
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
                     "mcp_exits": [0] * 5,
                     "root_isolation": {"clean": refusal, "legacy": refusal, "cli": ["seven", "three", "seven"],
                                        "mcp": ["seven", "three", "seven"]},
                     "first_search": {"warm_before": "a", "cold_before": "missing",
                         "revisions": ["a", "b", "b"], "read_revision": "b", "card_id": "shared"},
                     "multi_root_isolation": {"pid": 42, "initializations": 1, "roots": ["a"*32, "b"*32],
                         "sequence": ["seven", "three", "seven"], "parallel": ["three", "seven", "three", "seven"],
                         "rejected": ["missing", "unbound"], "recovered": "seven", "sources": [7, 3]},
                     "collector": {"first_upload": 1, "repeated_upload": 0, "dashboard_reachable": True,
                         "settings_checked": True, "feedback": {"total": 2, "accurate": 1, "issue": 1},
                         "shared": {"task": ["08:00", "needs_setup", "ready", "disabled", "ready"],
                             "local_reads": [17, 6, 3], "wifi_reads": [16, 16, 18], "ble_reads": 3,
                             "after_switch": {"old_reads": 18, "new_reads": 4, "other_reads": 0,
                                              "test_reads": 0, "old_feedback": 1, "new_feedback": 1, "unconfirmed": 0},
                             "daily": [1, 1, 0]}},
                     "status": "PASS", "cli": ["usage settings"], "mcp": ["knowledge_usage_settings"],
                     "advertised_cli": ["usage settings"], "advertised_mcp": ["knowledge_usage_settings"],
                     "cli_version": pair["cli"], "mcp_version": pair["mcp"],
                     "steps": [{"channel": k, "name": name, "outcome": "PASS", "status": "ok"}
                               for k, name in [("cli", "usage settings"), ("mcp", "knowledge_usage_settings")]] +
                     [{"channel": k, "name": name, "outcome": "EXPECTED_BLOCK", "expected_error": error, "codes": [error]}
                      for k, name, error in [("cli", "library overview", "PANEL_VIEW_UNAVAILABLE"),
                                             ("mcp", "knowledge_usage_upload", "USAGE_REPORTING_NOT_CONFIGURED"),
                                             ("cli", "usage upload", "USAGE_UPLOAD_UNREACHABLE"),
                                             ("cli", "usage collector", "USAGE_COLLECTOR_MOVED")]]})
            sessions = [{"id": cell + key, "group": "query", "queryCase": key,
                         "citations": [{"invocation": "first", "uri": f"knowledge://{'d'*32}/card/{key}?revision=r1"}],
                         "queries": [{"invocation": "first", "name": "knowledge_read", "card": key,
                                      "revision": "r1", "uris": [f"knowledge://{'d'*32}/card/{key}?revision=r1"], "rootId": "d"*32}]}
                        for key in ("B08", "B09", "B12")]
            sessions[0]["followUp"] = {"invocation": "second", "uris": [sessions[0]["citations"][0]["uri"]]}
            for i, phase in enumerate(("passed", "failed", "passed")):
                call = f"audit{i}"
                audit = {"invocation": call, "phase": phase, "rootId": w.hashlib.sha256(cell.encode()).hexdigest()[:32]}
                if i == 1:
                    audit.update(sourceId="doc", path="docs-raw/specs/weekly.md", cards=["sirius"])
                sessions.append({"id": cell + call, "group": "maintain", "audit": audit,
                                 "reads": [{"skill": "hs-knowledge-maintain", "role": "coder", "invocation": call}]})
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

    def use_project_candidate(self):
        data = w.read(self.root / "sources.json")
        data["projectBinding"]["candidate"] = True
        data["hubBinding"]["candidate"] = False
        self.put("sources.json", data)
        self.storage_receipts()
        for cell in w.CELLS:
            main_root = w.hashlib.sha256(cell.encode()).hexdigest()[:32]
            prefix = "D:\\weekly\\" if cell.startswith("windows-ssh") else "/weekly/"
            checks_path = self.root / cell / "checks.json"
            checks = w.read(checks_path)
            for key, check in checks.items():
                for name in data["cases"][key].get("projectProofs", []):
                    check["proofs"][name] = name + ".json"
                    self.put(self.root / cell / (name + ".json"), {"observation": name})
            self.put(checks_path, checks)
            skills_path = self.root / cell / "skills.json"
            skills = w.read(skills_path)
            for session in skills["sessions"][:3]:
                uri = f"knowledge://{main_root}/card/{session['queryCase']}?revision=r1"
                session["citations"][0]["uri"] = uri
                session["queries"][0].update(rootId=main_root, uris=[uri, uri + "&paragraph=2"],
                                             passages=[dict(paragraph=1, uri=uri + "&paragraph=1", excerpt="first"),
                                                       dict(paragraph=2, uri=uri + "&paragraph=2", excerpt="text")])
            skills["sessions"][0]["followUp"]["uris"] = [skills["sessions"][0]["citations"][0]["uri"] + "&paragraph=2"]
            self.put(skills_path, {**skills, "queryRootId": main_root})
            for path in (self.root / cell).glob("**/browser.json"):
                row = w.read(path)
                row["workspacePath"] = prefix + "P"
                phase = row["stage"]
                if phase == "cold" and cell.endswith("-upgrade"):
                    continue  # the previous OpenFlow has only a global binding
                proof = {"projectId": cell, "libraryId": "A", "rootId": main_root,
                         "assignedLegacy": phase in ("update", "recover-saved"), "mainRevision": "r1"}
                if phase == "rebind":
                    a = {"libraryId": "A", "rootId": main_root, "mainRevision": "r3"}
                    proof["visits"] = [{**a, "mainRevision": "r1"},
                                       {"libraryId": "B", "rootId": "b"*32, "mainRevision": "r2"}, a, a]
                    row["otherRoot"] = row["otherRemoteRoot"] = "/other"
                if phase == "rebind" or phase == "verify" and path.parent.name != "restart":
                    proof["mainRevision"] = "r3"
                if phase == "recover-fresh":
                    row["jobId"] = row.pop("setupId")
                    row["steps"][0].update(checks=0, candidate=0, saved=1)
                if row["installs"]:
                    row["updateTiming"] = {"jobMs": 121, "readyMs": 164}
                row.setdefault("steps", []).extend(
                    {"event": "binding", "rootId": v["rootId"], "mode": row["mode"],
                     "execution": row["root"] if v["libraryId"] == "A" else "/other"}
                    for v in proof.get("visits", [proof]))
                if phase == "verify":
                    row["steps"].append({"event": "hub-availability", "bindingScope": "project",
                                         "count": None, "state": "按项目启用", "executionMode": row["mode"],
                                         "readContextRootId": proof["rootId"]})
                self.put(path, {**row, "projectBinding": True, "projectProof": proof, "hubBinding": False})
            projects = {key: {"projectId": cell if key == "P" else key, "workspacePath": prefix + key} for key in "PQR"}
            visits = []
            for phase in ("P-A", "Q-B", "P-preview-B", "R-A", "P-restored-A", "P-preview-B-again",
                          "Q-still-B", "R-still-A", "P-final-A"):
                preview = "preview" in phase
                other = preview or phase.startswith("Q")
                visits.append({"phase": phase, "projectId": projects[phase[0]]["projectId"],
                               "libraryId": "B" if other else "A", "rootId": "b"*32 if other else main_root,
                               "viewRevision": ("2" if other else "1") * 32,
                               "preview": preview, "mainRevision": "r3" if phase[0] == "P" else "r1",
                               "blocked": "KNOWLEDGE_READ_ONLY" if preview else None,
                               "docs": ["baseline-handbook.docx", "profile2-change.pdf"] if other else
                                       ["baseline-handbook.md", "profile2-change.md"],
                               "links": ["tx-profile1-queue-admission", "tx-profile2-queue-watermark"] if other else [],
                               "opened": ["tx-profile1-queue-admission", "tx-profile2-queue-watermark"] if other else []})
            self.put(self.root / cell / "project-smoke/project-smoke.json", {
                "status": "PASS", "startedAt": self.at, "finishedAt": self.at, "deployment": cell.rsplit("-", 1)[0],
                "projects": projects, "visits": visits, "cardId": "tx-profile1-peer-busy", "added": ["Q", "R"]})
        self.preflight()

    def test_association_grants_and_three_additional_visits_are_required_on_a_linked_host(self):
        self.use_project_candidate()
        data = w.read(self.root / "sources.json")
        data["linkedLibraries"] = {"candidate": True}
        record = w.read(self.cell / "project-smoke/project-smoke.json")
        rebind = w.read(self.cell / "rebind/browser.json")
        verify = w.read(self.cell / "verify/browser.json")
        for browser in (rebind, verify):
            browser["linkedLibraries"] = True
            p = browser["projectProof"]
            for item in [p, *p.get("visits", [])]:
                item.update(linkedIds=[item["libraryId"]], libraryRevision="grant-" + item["mainRevision"])
            w.audit_project(data, browser, "candidate")
        with patch.dict(rebind["projectProof"]["visits"][2], libraryRevision="revoked"), self.assertRaises(ValueError):
            w.audit_project(data, rebind, "candidate")
        visits = record["visits"]
        for v in visits:
            v["execution"] = rebind["remoteRoot" if v["libraryId"] == "A" else "otherRemoteRoot"]
            v["linkedIds"] = ["B"] if v["phase"].startswith("Q") else ["A"]
            v["libraryRevision"] = None if v["preview"] else "grant-" + v["mainRevision"]

        def audit():
            return w.audit_project_smoke(data, lambda _: record, rebind, verify)

        with self.assertRaises(ValueError):
            audit()
        for i, phase in ((0, "P-linked-A"), (1, "P-linked-B"), (0, "P-reloaded-A")):
            visits.append({**visits[i], "phase": phase, "projectId": visits[0]["projectId"],
                           "mainRevision": "r4", "linkedIds": ["A", "B"]})
        self.assertEqual(audit()["visits"], 12)
        q = visits[1]
        receipt = {key: q[key] for key in ("projectId", "libraryId", "rootId", "viewRevision")}
        record.update(initializedIndex="Q-B", indexRefresh=receipt)
        receipt.update(mode="initializeOnly", revision=q["libraryRevision"])
        self.assertEqual(audit()["indexRefresh"], "initializeOnly")
        for key, wrong in (("mode", "full"), ("projectId", visits[0]["projectId"]), ("libraryId", "A"),
                           ("rootId", visits[0]["rootId"]), ("viewRevision", visits[0]["viewRevision"]),
                           ("revision", q["mainRevision"])):
            with patch.dict(receipt, {key: wrong}), self.assertRaises(ValueError):
                audit()
        for key, wrong in (("linkedIds", ["A"]), ("execution", "/other"), ("libraryRevision", "revoked")):
            with patch.dict(visits[-1], {key: wrong}), self.assertRaises(ValueError):
                audit()

    def test_manual_publication_uses_the_legacy_project_revision(self):
        self.use_project_candidate()
        record = w.read(self.cell / "project-smoke/project-smoke.json")
        q = record["visits"][1]
        receipt = {key: q[key] for key in ("projectId", "libraryId", "rootId", "viewRevision")}
        receipt.update(mode="manual", revision=q["mainRevision"])
        record.update(initializedIndex="Q-B", indexRefresh=receipt)
        args = [w.read(self.root / "sources.json"), lambda _: record,
                w.read(self.cell / "rebind/browser.json"), w.read(self.cell / "verify/browser.json")]
        self.assertEqual(w.audit_project_smoke(*args)["indexRefresh"], "manual")
        with patch.dict(receipt, revision="expired"), self.assertRaises(ValueError):
            w.audit_project_smoke(*args)

    def test_global_upgrade_to_project_preserves_matrix_and_records_install_latency(self):
        self.use_project_candidate()
        self.run_report(0)
        summary = w.read(next(self.root.glob("summary-*.json")))
        verified = summary["verified"]
        self.assertEqual(len(w.read(w.HERE / "cases.json")), 23)
        self.assertEqual(sum(v["cases"] for v in verified.values()), 78)
        for cell, row in verified.items():
            self.assertTrue(row["projectBinding"])
            self.assertEqual(row["projectSmoke"], {"projects": 3, "visits": 9, "readOnlyPreviews": 2})
            self.assertEqual(set(row["updateTiming"]), {"recover-fresh"} if cell.endswith("-cold")
                             else {"recover-fresh", "recover-saved", "update"})
            self.assertEqual(row["updateTiming"]["recover-fresh"], {"jobMs": 121, "readyMs": 164})

    def test_project_release_and_legacy_recovery_have_distinct_predecessors(self):
        data = {"projectBinding": {"previous": True, "candidate": True, "legacy": False}, "legacy": w.LEGACY}
        proof = {"projectId": "workspace", "libraryId": "a", "rootId": "root", "assignedLegacy": False}
        update = {"stage": "update", "projectBinding": True, "projectProof": proof, "mode": "local", "root": "/a",
                  "steps": [{"event": "binding", "rootId": "root", "mode": "local", "execution": "/a"}]}
        self.assertEqual(w.audit_project(data, update, "candidate"), proof)
        saved = {**update, "stage": "recover-saved"}
        with self.assertRaisesRegex(ValueError, "assignment"):
            w.audit_project(data, saved, "candidate")
        saved["projectProof"] = {**proof, "assignedLegacy": True}
        w.audit_project(data, saved, "candidate")
        with self.assertRaisesRegex(ValueError, "assignment"):
            w.audit_project({**data, "legacy": None}, saved, "candidate")
        w.audit_timing({**update, "installs": 0}, {})
        with self.assertRaises(ValueError):
            w.audit_timing({**update, "installs": 0, "updateTiming": {"jobMs": 0, "readyMs": 0}}, {})

    def test_reject_mixed_project_or_unverified_update(self):
        self.use_project_candidate()
        self.check_rejections([
            ("cold/browser.json", lambda d: d.update(projectBinding=True)),
            ("update/browser.json", lambda d: d["projectProof"].update(assignedLegacy=False)),
            ("update/browser.json", lambda d: d.pop("updateTiming")),
            ("update/browser.json", lambda d: d["updateTiming"].update(jobMs=True)),
            ("update/browser.json", lambda d: d["updateTiming"].update(jobMs=-5)),
            ("update/browser.json", lambda d: d["updateTiming"].update(readyMs=70)),
            ("update/browser.json", lambda d: d["updateTiming"].update(readyMs=float("inf"))),
            ("rebind/browser.json", lambda d: d["projectProof"]["visits"].pop()),
            ("rebind/browser.json", lambda d: d["projectProof"]["visits"][1].update(libraryId="A")),
            ("rebind/browser.json", lambda d: d["projectProof"]["visits"][2].update(rootId="other")),
            ("rebind/browser.json", lambda d: d["projectProof"]["visits"][1].update(projectId="wrong")),
            ("rebind/browser.json", lambda d: d["projectProof"]["visits"][0].update(mainRevision="r3")),
            ("rebind/browser.json", lambda d: d["projectProof"]["visits"][3].update(mainRevision="r4")),
            ("rebind/browser.json", lambda d: d["steps"].pop()),
            ("rebind/browser.json", lambda d: d["steps"][1].update(execution=d["remoteRoot"])),
            ("rebind/browser.json", lambda d: d["steps"][1].update(rootId=d["projectProof"]["rootId"])),
            ("verify/browser.json", lambda d: d["steps"][0].update(mode="local")),
            ("verify/browser.json", lambda d: d["steps"].clear()),
            ("verify/browser.json", lambda d: d["steps"].pop()),
            ("verify/browser.json", lambda d: d["steps"][-1].update(count="0 个")),
            ("verify/browser.json", lambda d: d["steps"][-1].update(state="待配置")),
            ("verify/browser.json", lambda d: d["steps"][-1].update(readContextRootId="b"*32)),
            ("verify/browser.json", lambda d: d["projectProof"].update(projectId="wrong")),
            ("verify/browser.json", lambda d: d["projectProof"].update(mainRevision="r4")),
            ("skills.json", lambda d: d.update(queryRootId="b"*32)),
            ("skills.json", lambda d: d["sessions"][1]["citations"][0].update(uri="knowledge://" + "b"*32 + "/card/b")),
            ("recover-saved/browser.json", lambda d: d["projectProof"].update(assignedLegacy=False)),
            ("recover-fresh/browser.json", lambda d: d["steps"][0].update(checks=2, candidate=1, saved=0)),
            ("recover-fresh/browser.json", lambda d: d["steps"].append(dict(d["steps"][0]))),
            ("recover-fresh/browser.json", lambda d: d.pop("jobId")),
            ("recover-fresh/browser.json", lambda d: d["projectProof"].update(assignedLegacy=True)),
            ("recover-fresh/restart/browser.json", lambda d: d["projectProof"].update(libraryId="B")),
        ])

    def test_b08_dual_source_evidence_for_global_and_project_bindings(self):
        for projects in (False, True):
            if projects:
                self.use_project_candidate()
            self.check_rejections([
                ("checks.json", lambda d: d["B08"]["proofs"].pop("sourceCheck")),
                ("checks.json", lambda d: d["B08"]["proofs"].pop("codeCheck")),
                ("checks.json", lambda d: d["B08"]["proofs"].update(codeCheck="sourceCheck.json")),
                ("skills.json", lambda d: d["sessions"][0].pop("followUp")),
                ("skills.json", lambda d: d["sessions"][0]["followUp"].update(invocation="first")),
                ("skills.json", lambda d: d["sessions"][0]["followUp"].update(uris=[])),
                ("skills.json", lambda d: d["sessions"][0]["followUp"].update(uris=["another-card"])),
            ])

    def test_reject_unverified_cross_project_visits(self):
        self.use_project_candidate()
        file = "project-smoke/project-smoke.json"
        self.check_rejections([
            ("skills.json", lambda d: [s["audit"].update(rootId="b"*32) for s in d["sessions"][3:]]),
            ("checks.json", lambda d: d["B07"]["proofs"].pop("lateEdit")),
            ("checks.json", lambda d: d["B07"]["proofs"].pop("directoryErrors")),
            ("checks.json", lambda d: d["B08"]["proofs"].pop("revisitCitation")),
            ("checks.json", lambda d: d["B07"]["proofs"].update(lateEdit="lateScan.json")),
            ("checks.json", lambda d: d["B10"]["proofs"].pop("mainGuard")),
            ("checks.json", lambda d: d["B14"]["proofs"].pop("sharedUsage")),
            ("checks.json", lambda d: d["U05"]["proofs"].pop("independentAccount")),
            (file, lambda d: d.update(initializedIndex="P-A")),
            (file, lambda d: d.update(initializedIndex="Q-B")),
            (file, lambda d: d.update(indexRefresh={})),
            (file, lambda d: d["visits"][2].update(viewRevision="f" * 32)),
            (file, lambda d: d["visits"][3].pop("viewRevision")),
            (file, lambda d: d.update(added=["P"])),
            (file, lambda d: d.update(deployment="linux")),
            (file, lambda d: d.update(startedAt="2026-01-02T00:55:00Z")),
            (file, lambda d: d["projects"]["P"].update(workspacePath="D:\\other")),
            (file, lambda d: d["projects"]["R"].update(workspacePath="d:\\weekly\\q")),
            (file, lambda d: d["visits"].pop()),
            (file, lambda d: d["visits"][2].pop("blocked")),
            (file, lambda d: d["visits"][1].update(rootId=d["visits"][0]["rootId"])),
            (file, lambda d: d["visits"][3].update(links=["foreign"])),
            (file, lambda d: d["visits"][5].update(docs=d["visits"][0]["docs"])),
            (file, lambda d: d["visits"][6].update(mainRevision="switched")),
            (file, lambda d: d["visits"][7].update(projectId=d["projects"]["P"]["projectId"])),
        ])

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
        self.check_rejections([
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
            ("commands.json", lambda d: d["collector"].pop("shared")),
            ("commands.json", lambda d: d["steps"][1].update(outcome="EXPECTED_BLOCK")),
            ("commands.json", lambda d: d["steps"][0].update(exit_code=1)),
            ("commands.json", lambda d: d["steps"][-1].update(codes=["ANOTHER_ERROR"])),
            ("commands.json", lambda d: d["steps"].pop()),
            ("commands.json", lambda d: d["advertised_cli"].append("new")),
            ("commands.json", lambda d: d.pop("root_isolation")),
            ("commands.json", lambda d: d.pop("multi_root_isolation")),
            ("commands.json", lambda d: d.pop("first_search")),
            ("commands.json", lambda d: d.pop("mcp_exits")),
            ("commands.json", lambda d: d["mcp_exits"].append(1)),
            ("commands.json", lambda d: d["root_isolation"]["legacy"].update(mcp="ok")),
            ("commands.json", lambda d: d["root_isolation"]["cli"].__setitem__(1, "seven")),
            ("commands.json", lambda d: d.update(fixture="windows-ssh-cold")),
            ("commands.json", lambda d: d.update(startedAt="2025-01-01T00:00:00Z")),
            ("skills.json", lambda d: d.update(candidateTree="another")),
            ("skills.json", lambda d: d["sessions"][0].update(id="linux-coldB08")),
            ("skills.json", lambda d: d["sessions"].pop()),
            ("skills.json", lambda d: d["sessions"][1].update(queryCase="B08")),
            ("skills.json", lambda d: d["sessions"][2].update(citations=[])),
            ("skills.json", lambda d: d["sessions"][1]["citations"].append({"invocation": "first", "uri": "unread"})),
            ("skills.json", lambda d: d["sessions"][0]["followUp"]["uris"].append("unread")),
            ("skills.json", lambda d: d["sessions"][3].pop("audit")),
            ("skills.json", lambda d: d["sessions"][4]["audit"].update(cards=[])),
            ("skills.json", lambda d: d["sessions"][4]["reads"][0].update(invocation="other")),
            ("skills.json", lambda d: d["sessions"][5]["audit"].update(invocation="audit0")),
            ("samples.json", lambda d: d.update(archive_sha256="0"*64)),
            ("samples.json", lambda d: d.update(test_commit="0"*40)),
            ("samples.json", lambda d: d.update(raw=7)),
            ("samples.json", lambda d: d.update(verified=["card-0"]*10)),
            ("performance.json", lambda d: d["fixtures"]["v1"].update(content_sha256="0"*64)),
            ("performance.json", lambda d: d["results"]["unchanged"].update(mode="full")),
            ("performance.json", lambda d: d["results"]["graph"].update(components=1000)),
            ("performance.json", lambda d: d["results"]["search"].update(milliseconds=-1)),
            ("../branches.json", lambda d: d["edges"].pop()),
        ])

    def check_rejections(self, edits):
        for file, change in edits:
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
