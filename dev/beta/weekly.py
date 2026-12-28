"""Manual beta acceptance. Pin two repositories and four independent test cells."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import ntpath
from pathlib import Path, PurePosixPath, PureWindowsPath
import posixpath
import re
import subprocess
import sys
import zipfile
from urllib.parse import quote

if __package__:
    from . import operations
else:
    import operations

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
CELLS = ("linux-cold", "linux-upgrade", "windows-ssh-cold", "windows-ssh-upgrade")
TERMINAL = {"PASS", "FAIL", "BLOCKED", "NOT_RUN"}
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"\d+\.\d+\.\d+")
# Source snapshots from the CLI 0.26.22 era, with a bundled MCP. These never
# replace the release list or participate in the ordinary paired upgrade.
LEGACY = {"cli": "0.26.22", "factumcore": "5d52e0eaedf9c0dc050092c6ba15530ebcdb27b8",
          "openflow": "8cd09d14574d33f8967d8a2dfa53ca94af827d80"}
RECOVERY_PATHS = {
    "factumcore": ["himate/himate-skills/skills/hs-knowledge-setup",
                   "himate/himate-tools/knowledge-cli/distribution/npm",
                   "himate/himate-tools/knowledge-mcp/src/installation-policy.cjs"],
    "openflow": ["public/js/knowledge-" + name + ".js" for name in ("environment", "workspace", "recovery", "projects")]
                + ["src/master/knowledge-binding-setup.js", "src/master/routes/knowledge-routes.js",
                   "src/services/knowledge-projects.js", "src/services/knowledge-project-scan.js",
                   "src/services/knowledge-cli-update*.js", "src/services/knowledge-mcp-service.js",
                   "src/services/knowledge-service.js", "src/services/knowledge-ssh.js", "scripts/knowledge-cli-update.cjs",
                   "src/mcp/knowledge-installation-policy.js"],
}
CONTROLS = tuple("beta/" + item for item in (
    "weekly.py", "branches.cjs", "routes.json", "cases.json", "browser.cjs", "projects.cjs", "project-smoke.cjs",
    "project-races.cjs", "project-matrix.cjs", "project-revisit.cjs", "citation-hover.cjs", "fixture.py",
    "skills.cjs", "query-delay.cjs", "registry.py", "operations.py", "samples.py", "mcp_benchmark.py", "storage.py"
)) + ("lab.py", "openflow_host.cjs", "acceptance/openflow.cjs",
      "performance/check.py", "performance/generate.py", "performance/fixtures.json")
LIBRARY = "himate/himate-knowledge-wifi-mp"
SAMPLE_PATHS = ["main"] + [f"{LIBRARY}/{name}" for name in (
    "config.yml", "AGENTS.md", "docs-raw", "knowledge", "governance"
)]


def control_files():
    files = {name: HERE.parent / name for name in CONTROLS}
    # A browser-only controller can run without either host's node_modules.
    # Freeze the single-file build and license from the driver's MCP lock.
    mcp = PROJECT / "himate/himate-tools/knowledge-mcp"
    marked = mcp / "node_modules/marked"
    if (mcp / "package-lock.json").is_file():
        version = read(mcp / "package-lock.json")["packages"]["node_modules/marked"]["version"]
        if not (marked / "package.json").is_file() or read(marked / "package.json")["version"] != version:
            raise ValueError(f"Expected marked {version} from the controller's Knowledge MCP dependencies")
        files.update({"beta/marked.mjs": marked / "lib/marked.esm.js", "beta/marked.LICENSE": marked / "LICENSE"})
    else:
        files.update({"beta/marked.mjs": HERE / "marked.mjs", "beta/marked.LICENSE": HERE / "marked.LICENSE"})
    return files


def controls():
    return {name: hashlib.sha256(file.read_bytes()).hexdigest() for name, file in control_files().items()}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def git(repo, *args):
    # The release source is selected from git objects, never from a dirty worktree.
    result = subprocess.run(["git", "-C", str(repo), *args], stdout=subprocess.PIPE,
                            encoding="utf-8", errors="replace", timeout=600, check=True)
    return result.stdout.strip()


def refs(repo, requested):
    return {ref: sha for sha, ref in (line.split() for line in
            git(repo, "ls-remote", "origin", *requested).splitlines())}


def pin(repo, previous, prs, *, with_samples=False):
    if not isinstance(previous, str) or not SHA.fullmatch(previous):
        raise ValueError("Supply the full previous release commit from the actual release list")
    if len(set(prs)) != len(prs) or any(i <= 0 for i in prs):
        raise ValueError("PR numbers must be distinct positive integers")
    requested = ["refs/heads/main"] + [f"refs/pull/{n}/head" for n in prs]
    # Only the product PRs participate in the merge. The test commit supplies data.
    fetched = requested + (["refs/heads/test"] if with_samples else [])
    frozen = refs(repo, fetched)
    if set(frozen) != set(fetched):
        raise ValueError(f"Missing remote refs in {repo}: {set(fetched) - frozen.keys()}")
    git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "--refmap=", "origin", *fetched)
    if refs(repo, fetched) != frozen:
        raise ValueError("Remote changed while fetching, prepare a new run")
    try:
        git(repo, "cat-file", "-e", previous + "^{commit}")
    except subprocess.CalledProcessError:
        git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "--refmap=", "origin", previous)
        git(repo, "cat-file", "-e", previous + "^{commit}")
    head = frozen[requested[0]]
    for ref in requested[1:]:
        target = frozen[ref]
        if git(repo, "merge-base", head, target) == target:
            continue
        try:
            tree = git(repo, "merge-tree", "--write-tree", head, target)
        except subprocess.CalledProcessError as e:
            raise ValueError(f"{repo.name} {ref} conflict or merge failure\n{e.stdout[-1500:]}") from e
        head = git(repo, "-c", "user.name=Beta acceptance", "-c", "user.email=beta@example.invalid",
                   "-c", "commit.gpgSign=false", "commit-tree", tree, "-p", head, "-p", target,
                   "-m", "Local beta preview " + ref)
    return {"previous": previous, "refs": frozen, "candidate": head,
            "tree": git(repo, "rev-parse", head + "^{tree}")}


def versions(repo, ref):
    result = {}
    for tool in ("cli", "mcp"):
        file = f"himate/himate-tools/knowledge-{tool}/package.json"
        pkg = json.loads(git(repo, "show", f"{ref}:{file}"))
        if pkg["name"] != "@himate/knowledge-" + tool or not VERSION.fullmatch(pkg["version"]):
            raise ValueError("Unknown package or version: " + file)
        result[tool] = pkg["version"]
    return result


def inventory(repo, ref):
    skills = {}
    base = "himate/himate-skills/skills"
    for name in git(repo, "ls-tree", "--name-only", f"{ref}:{base}").splitlines():
        if name.startswith("hs-knowledge-"):
            file = f"{base}/{name}/SKILL.md"
            source = git(repo, "show", f"{ref}:{file}")
            if not re.search(r"^name:\s*" + re.escape(name) + r"\s*$", source, re.M):
                raise ValueError("Unexpected skill name: " + name)
            skills[name] = git(repo, "rev-parse", f"{ref}:{file}")
    if not skills:
        raise ValueError("Empty skill inventory")
    return skills


def legacy_needed(repos, pinned):
    return any(git(repos[k], "diff", "--name-only", pinned[k]["previous"], pinned[k]["candidate"],
                   "--", *paths) for k, paths in RECOVERY_PATHS.items())


def recovery_cli(data, upgrade):
    if not upgrade:
        return data["candidate"]["cli"]
    return (data.get("legacy") or data["previous"])["cli"]


def recovery_stages(upgrade):
    return ("recover-fresh", "recover-saved") if upgrade else ("recover-fresh",)


def project_binding(repo, ref):
    # Inspect the actual host release. The old CLI can run on both kinds of host.
    return "js/knowledge-projects.js" in git(repo, "show", ref + ":public/index.html")


def linked_libraries(repo, ref):
    source = git(repo, "show", ref + ":public/js/knowledge-projects.js")
    return "linkedIds" in source


def citation_snapshots(repo, ref):
    # Freeze this independently of the MCP version and the UI under test.
    return bool(git(repo, "ls-tree", ref, "--", "src/master/routes/knowledge-snapshot-routes.js"))


def query_mode(host, host_ref, repo, ref):
    gateway = "src/services/knowledge-workflow-gateway.js"
    route = "src/services/knowledge-native-query.js"
    cli = "himate/himate-tools/knowledge-mcp/src/cli.js"
    # A shared MCP and the original fan-out gateway expose the same agent schema.
    if not git(host, "ls-tree", host_ref, "--", route) or "knowledge_roots" not in git(repo, "show", ref + ":" + cli):
        return "aggregate"
    source = git(host, "show", host_ref + ":" + gateway)
    if "createProjectQuery(" in source and "createMultiQuery(" in git(host, "show", host_ref + ":" + route):
        return "shared"
    return "native" if "createNativeQuery" in source and "multi_root" in source else "aggregate"


def query_recovery(data, cell):
    return (cell.endswith("-cold") and data.get("linkedLibraries", {}).get("candidate", False)
            and data.get("sharedQuery") is True and data["nativeRequests"] is False)


def proof_names(item, data, cell):
    keys = list(item.get("proofs", []))
    if data["projectBinding"]["candidate"]:
        keys.extend(item.get("projectProofs", []))
    if data.get("linkedLibraries", {}).get("candidate"):
        keys.extend(item.get("linkedProofs", []))
    if query_recovery(data, cell):
        keys.extend(item.get("recoveryProofs", []))
        if cell == "windows-ssh-cold":
            keys.extend(item.get("windowsRecoveryProofs", []))
    return keys


def prepare(args):
    prev = read(args.previous)
    root = args.out.absolute()
    if root.exists():
        raise FileExistsError("Use a new report directory")
    repos = {"factumcore": args.factumcore.resolve(strict=True), "openflow": args.openflow.resolve(strict=True)}
    if repos["factumcore"] == repos["openflow"]:
        raise ValueError("Choose distinct repositories")
    pinned = {k: pin(repo, prev[k], getattr(args, k + "_pr"), with_samples=k == "factumcore")
              for k, repo in repos.items()}
    legacy = LEGACY if args.legacy_022 or legacy_needed(repos, pinned) else None
    if legacy:
        for name, repo in repos.items():
            try:
                git(repo, "cat-file", "-e", legacy[name] + "^{commit}")
            except subprocess.CalledProcessError:
                git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "--refmap=", "origin", legacy[name])
    kb = repos["factumcore"]
    before = versions(kb, prev["factumcore"])
    after = versions(kb, pinned["factumcore"]["candidate"])
    if any(before[k] != prev[k] for k in before):
        raise ValueError(f"Release list and source disagree. Source versions: {before}")
    if any(tuple(map(int, before[k].split("."))) > tuple(map(int, after[k].split("."))) for k in before):
        raise ValueError("Refusing a tool downgrade")
    for k, repo in repos.items():
        if refs(repo, list(pinned[k]["refs"])) != pinned[k]["refs"]:
            raise ValueError(f"{k} changed during preparation")
    skills = inventory(kb, pinned["factumcore"]["candidate"])
    matrix = read(HERE / "cases.json")
    projects = {key: project_binding(repos["openflow"], pinned["openflow"][key])
                for key in ("previous", "candidate")}
    hub = {key: not projects[key] and "data-mcp-bind-knowledge" in git(repos["openflow"], "show",
           pinned["openflow"][key] + ":public/js/mcp-hub.js") for key in ("previous", "candidate")}
    if legacy:
        projects["legacy"] = project_binding(repos["openflow"], legacy["openflow"])
    linked = {k: enabled and linked_libraries(repos["openflow"], legacy["openflow"] if k == "legacy"
                                            else pinned["openflow"][k]) for k, enabled in projects.items()}
    mode = linked["candidate"] and query_mode(repos["openflow"], pinned["openflow"]["candidate"],
                                             kb, pinned["factumcore"]["candidate"])
    root.mkdir(parents=True)
    data = {"prepared": datetime.now(timezone.utc).isoformat(), "sources": pinned, "hubBinding": hub,
            "projectBinding": projects, "linkedLibraries": linked, "nativeRequests": mode == "native",
            "citationSnapshots": citation_snapshots(repos["openflow"], pinned["openflow"]["candidate"]),
            "sharedQuery": mode == "shared",
            "previous": before, "candidate": after, "skills": skills, "cases": matrix, "legacy": legacy,
            "controls": controls()}
    save(root / "sources.json", data)
    for cell in CELLS:
        folder = root / cell
        folder.mkdir()
        cases = {}
        for key, item in matrix.items():
            if applies(cell, item):
                cases[key] = {"title": item["title"], "expect": item["expect"], "status": "NOT_RUN",
                              "evidence": [], "note": ""}
                for prompt in ("queryPrompt", "followUpPrompt"):
                    if prompt in item:
                        cases[key][prompt] = item[prompt]
                if linked["candidate"] and "multiPrompts" in item:
                    cases[key]["multiPrompts"] = item["multiPrompts"]
                if linked["candidate"] and cell.endswith("-cold") and "contrastPrompt" in item:
                    cases[key]["contrastPrompt"] = item["contrastPrompt"]
                if query_recovery(data, cell) and "partialPrompt" in item:
                    cases[key]["partialPrompt"] = item["partialPrompt"]
                proofs = proof_names(item, data, cell)
                if proofs:
                    cases[key]["proofs"] = dict.fromkeys(proofs, "")
        save(folder / "checks.json", cases)
        groups = ["setup", "query", "capture", "maintain", "commit", "ingest", "lint"]
        if linked["candidate"]:
            groups.append("multiQuery")
        if query_recovery(data, cell):
            groups.append("partialQuery")
        save(folder / "sessions.json", {g: [] for g in groups})
        deployment, scenario = cell.rsplit("-", 1)
        template = {"baseUrl": "", "deployment": deployment, "root": "", "otherRoot": "", "playwright": ""}
        if deployment == "windows-ssh":
            template.update(remoteRoot="", otherRemoteRoot="")
        def browser(version):
            return {**template, "cliVersion": data[version]["cli"], "mcpVersion": data[version]["mcp"],
                    "hubBinding": hub[version], "projectBinding": projects[version], "linkedLibraries": linked[version],
                    **({"workspacePath": ""} if projects[version] else {})}

        upgrade = scenario == "upgrade"
        candidate = browser("candidate")
        if projects["candidate"]:
            candidate.update(otherWorkspacePath="", sharedWorkspacePath="")
        if upgrade:
            save(folder / "previous.json", browser("previous"))
            candidate.update(previousCliVersion=before["cli"], previousMcpVersion=before["mcp"],
                             previousProjectBinding=projects["previous"])
        save(folder / "candidate.json", candidate)
        for stage in recovery_stages(upgrade):
            recovery = {**browser("candidate"), "previousCliVersion": recovery_cli(data, upgrade)}
            if stage == "recover-saved":
                recovery["previousProjectBinding"] = projects["legacy" if legacy else "previous"]
            save(folder / (stage + ".json"), recovery)
    print(json.dumps({"root": str(root), "sources": pinned, "previous": before, "candidate": after,
                      "legacy": legacy, "skills": len(skills), "state": "PREPARED_ONLY"}, ensure_ascii=False, indent=2))


def export_samples(repo, ref, path):
    if not SHA.fullmatch(ref):
        raise ValueError("Invalid test revision")
    git(repo, "-c", "core.autocrlf=false", "archive", "--format=zip", "--output=" + str(path.absolute()),
        ref, "--", *SAMPLE_PATHS)


def export(args):
    data = read(args.run / "sources.json")
    if data["controls"] != controls():
        raise ValueError("Controller changed after preparation")
    args.out.mkdir(parents=True)
    artifacts = {}
    export_samples(args.factumcore, data["sources"]["factumcore"]["refs"]["refs/heads/test"], args.out / "test.zip")
    for name in ("factumcore", "openflow"):
        item = data["sources"][name]
        repo = getattr(args, name)
        phases = {k: item[k] for k in ("previous", "candidate")}
        if data.get("legacy"):
            phases["legacy"] = data["legacy"][name]
        for phase, ref in phases.items():
            path = args.out / f"{name}-{phase}.zip"
            if not SHA.fullmatch(ref):
                raise ValueError("Invalid revision")
            # Export only release inputs. No .git, local business documents or caches.
            paths = ["dev/package_knowledge_tools.py", "himate/himate-skills", "himate/himate-tools",
                     ":(exclude)himate/himate-tools/knowledge-cli/distribution/models"] if name == "factumcore" else [
                "src", "public", "config", "extensions", "resources", "scripts", "package.json",
                "package-lock.json", "start.js", "vendor", "message-ui", "workflow-modeler"]
            if name == "factumcore" and phase == "legacy":
                paths = ["himate/himate-skills", "himate/himate-tools",
                         ":(exclude)himate/himate-tools/distribution/models"]
            git(repo, "-c", "core.autocrlf=false", "archive", "--format=zip", "--output=" + str(path.absolute()), ref, "--", *paths)
    # Keep the driver separate: the two release trees need not include this test suite.
    control = args.out / "control.zip"
    git(args.factumcore, "-c", "core.autocrlf=false", "archive", "--format=zip", "--output=" + str(control.absolute()),
        data["sources"]["factumcore"]["candidate"], "--", "dev/acceptance",
        "dev/package_knowledge_tools.py", "himate/himate-tools/knowledge-mcp/src", ":(exclude)dev/acceptance/openflow.cjs")
    with zipfile.ZipFile(control, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, file in control_files().items():
            content = file.read_bytes()
            if hashlib.sha256(content).hexdigest() != data["controls"][name] or "dev/" + name in archive.namelist():
                raise ValueError("Unexpected or changed test driver: " + name)
            archive.writestr("dev/" + name, content)
        for blob in data["skills"].values():
            if not SHA.fullmatch(blob):
                raise ValueError("Invalid Skill object")
            body = subprocess.check_output(["git", "-C", str(args.factumcore), "cat-file", "blob", blob])
            archive.writestr("dev/beta/expected-skills/" + blob, body)
    for path in sorted(args.out.glob("*.zip")):
        with path.open("rb") as f:
            artifacts[path.name] = hashlib.file_digest(f, 'sha256').hexdigest()
        print(artifacts[path.name], path.name)
    save(args.run / "archives.json", artifacts)


def applies(cell, item):
    platform, scenario = cell.rsplit("-", 1)
    if item["scope"] not in ("all", "linux", "windows-ssh", "cold", "upgrade"):
        raise ValueError("Invalid case scope")
    return item["scope"] in ("all", platform, scenario)


def document(folder, filename):
    if Path(filename).anchor or ".." in Path(filename).parts:
        raise ValueError("Use relative evidence inside this cell")
    path = (folder / filename).resolve(strict=True)
    if (not path.is_relative_to(folder.resolve()) or not path.is_file() or path.stat().st_size == 0
            or path.name in {"checks.json", "candidate.json", "previous.json", "sessions.json",
                             "recover-saved.json", "recover-fresh.json"}):
        raise ValueError(f"Missing, empty or external evidence: {filename}")
    return path


def fresh(data, timestamp):
    t = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if t < datetime.fromisoformat(data["prepared"]):
        raise ValueError("Evidence predates this run")
    return t


def audit_datasets(folder, data, deployment, passed, unique):
    def receipt(name):
        row = passed(name + ".json")
        fresh(data, row["startedAt"])
        if (row["deployment"] != deployment or row["cli_version"] != data["candidate"]["cli"]
                or not row["fixture"].startswith("/")):
            raise ValueError(f"Wrong endpoint, fixture or CLI in {name}")
        unique(("dataset", deployment, row["fixture"]))
        return row

    samples = receipt("samples")
    sha = read(document(folder.parent, "archives.json"))["test.zip"]
    if (not re.fullmatch("[a-f0-9]{64}", sha) or samples["archive_sha256"] != sha
            or samples["test_commit"] != data["sources"]["factumcore"]["refs"]["refs/heads/test"]):
        raise ValueError("Real sample export does not match this run")
    for name, minimum in {"cards": 10, "raw": 8, "code": 7, "queries": 9, "code_refs": 14}.items():
        if type(samples[name]) is not int or samples[name] < minimum:
            raise ValueError("Incomplete real sample coverage: " + name)
    if len(set(samples["verified"])) != samples["cards"] or samples["qos_source"] not in {"archive", "offline", "download"}:
        raise ValueError("Missing real card or IEEE source evidence")

    perf = receipt("performance")
    fingerprints = read(HERE.parent / "performance/fixtures.json")
    for variant in ("v1", "v2"):
        if perf["fixtures"][variant]["content_sha256"] != fingerprints[variant]["content_sha256"]:
            raise ValueError("Unexpected performance corpus " + variant)
    results = perf["results"]
    expected = {"full": {"mode": "full", "updated_cards": 10000},
                "unchanged": {"mode": "unchanged", "updated_cards": 0},
                "search": {"card_id": "perf-card-10000"},
                "overview": {"card_count": 10000, "document_count": 1000, "code_count": 10000},
                "graph": {"node_count": 21000, "edge_count": 30000, "components": 1}}
    elapsed = {}
    for name, fields in expected.items():
        row = results[name]
        ms = row["milliseconds"]
        if (not fields.items() <= row.items() or type(ms) not in (int, float)
                or not math.isfinite(ms) or ms < 0):
            raise ValueError("Invalid performance result: " + name)
        elapsed[name] = ms
    return {"sampleCards": samples["cards"], "sampleQueries": samples["queries"], "performanceMs": elapsed}


def audit_project(data, record, version, previous=None):
    stage = record["stage"]
    enabled = data["projectBinding"][version]
    if type(enabled) is not bool or record.get("projectBinding") is not enabled:
        raise ValueError("Wrong host binding mode: " + stage)
    linked = data.get("linkedLibraries", {}).get(version, False)
    if record.get("linkedLibraries", False) is not linked or (linked and not enabled):
        raise ValueError("Wrong project associations mode: " + stage)
    if not enabled:
        return None
    proof = record["projectProof"]
    source = "legacy" if stage == "recover-saved" and data.get("legacy") else "previous"
    migrated = stage in ("update", "recover-saved") and not data["projectBinding"][source]
    if proof["assignedLegacy"] is not migrated:
        raise ValueError("Unexpected legacy library assignment: " + stage)

    def identity(item):
        ids = (item["libraryId"], item["rootId"])
        if not all(isinstance(k, str) and k.strip() for k in ids):
            raise ValueError("Missing project library identity: " + stage)
        return ids

    project = proof["projectId"]
    if not isinstance(project, str) or not project.strip():
        raise ValueError("Missing project identity: " + stage)
    current = identity(proof)
    visits = proof["visits"] if stage == "rebind" else [proof]
    if linked:
        grants = [v.get("libraryRevision") for v in visits]
        if (any(v.get("linkedIds") != [v["libraryId"]] or not v.get("mainRevision")
                or not isinstance(v.get("libraryRevision"), str) or not v["libraryRevision"].strip()
                for v in [proof, *visits]) or not grants or grants[-1] != proof["libraryRevision"]
                or stage == "rebind" and (len(grants) != 4 or len(set(grants[:3])) != 3 or grants[2] != grants[3])
                or previous and previous.get("libraryRevision") and stage != "rebind"
                and previous["libraryRevision"] != grants[-1]):
            raise ValueError("Invalid linked library grant: " + stage)
    # Cross-check the declared visits against actual scoped binding reads.
    # On Windows the host path can be a mapped drive or UNC; compare Linux roots.
    ssh = record["mode"] == "ssh_mcp"
    primary = posixpath.normpath(record["remoteRoot" if ssh else "root"])
    observations = [step for step in record["steps"] if step["event"] == "binding"]
    if stage == "verify" and version == "candidate":
        hub = [step for step in record["steps"] if step["event"] == "hub-availability"]
        if (len(hub) != 1 or hub[0].get("bindingScope") != "project" or hub[0]["count"] is not None
                or "按项目启用" not in hub[0]["state"] or hub[0]["readContextRootId"] != current[1]
                or hub[0]["executionMode"] != record["mode"]):
            raise ValueError("Missing project-scoped Hub status or mismatched live knowledge read")
    expected = [(current[1], primary)] * len(observations)
    if stage == "rebind":
        if not isinstance(visits, list) or len(visits) != 4:
            raise ValueError("Expected project A/B/A/A visit evidence")
        a, b, back, same = map(identity, visits)
        if (not a == back == same == current or a[0] == b[0] or a[1] == b[1]
                or any(v.get("projectId", project) != project for v in visits)):
            raise ValueError("Wrong project or library after A/B/A/A")
        other = posixpath.normpath(record["otherRemoteRoot" if ssh else "otherRoot"])
        if not other.startswith("/") or other == primary:
            raise ValueError("Expected a distinct execution root for library B")
        expected = [(v["rootId"], path) for v, path in zip(visits, (primary, other, primary, primary))]
    if (not observations or any(s["mode"] != record["mode"] for s in observations)
            or [(s["rootId"], posixpath.normpath(s["execution"])) for s in observations] != expected):
        raise ValueError("Missing or mismatched project binding reads: " + stage)
    # Older project hosts do not issue revisions. On newer hosts a genuine
    # switch rotates the revision, but re-selecting the same main must not.
    revision = proof.get("mainRevision")
    if any("mainRevision" in item for item in [proof, *visits]):
        versions = [v["mainRevision"] for v in visits]
        if (not all(isinstance(v, str) and v.strip() for v in versions)
                or revision != versions[-1] or stage == "rebind"
                and (len(set(versions[:3])) != 3 or versions[2] != versions[3])):
            raise ValueError("Invalid project main revision: " + stage)
    if previous:
        # U04 can include manual A/B/A switches before automated rebind.
        prior = previous.get("mainRevision")
        if (project != previous["projectId"] or current != identity(previous)
                or stage != "rebind" and prior and prior != revision):
            raise ValueError("Project binding changed across stages: " + stage)
    return proof


def audit_timing(record, timings):
    # jobMs uses the host's completedAt - startedAt. readyMs uses the browser's
    # own clock from click to ready. Never subtract one host's clock from another.
    if not record["projectBinding"] or record["stage"] not in ("update", "recover-fresh", "recover-saved"):
        return
    if not record["installs"]:
        if "updateTiming" in record:
            raise ValueError("Unexpected update timing without an install")
        return
    timing = record["updateTiming"]
    job, ready = timing["jobMs"], timing["readyMs"]
    if (not all(type(ms) in (int, float) and math.isfinite(ms) for ms in (job, ready))
            or not 0 <= job <= ready):
        raise ValueError("Invalid update timing: " + record["stage"])
    timings[record["stage"]] = {"jobMs": job, "readyMs": ready}


def matches_busy_card(row, library):
    # Both libraries publish the same card ID and title. Document types and
    # inline links distinguish a genuine read from a stale reader cache.
    docs = ["baseline-handbook.md", "profile2-change.md"] if library == "A" else [
        "baseline-handbook.docx", "profile2-change.pdf"]
    links = [] if library == "A" else ["tx-profile1-queue-admission", "tx-profile2-queue-watermark"]
    return row.get("docs") == docs and row.get("links") == links and row.get("opened", []) == links


def audit_project_smoke(data, passed, rebind, verify):
    record = passed("project-smoke/project-smoke.json")
    start = fresh(data, record["startedAt"])
    if (record["deployment"] != verify["deployment"] or start < fresh(data, verify["finishedAt"])
            or fresh(data, record["finishedAt"]) < start or record["cardId"] != "tx-profile1-peer-busy"):
        raise ValueError("B07 smoke needs the verified host and original fixture")
    paths = ntpath if verify["deployment"] == "windows-ssh" else posixpath

    def workspace(row):
        value = paths.normcase(paths.normpath(row["workspacePath"]))
        if not paths.isabs(value) or paths.dirname(value) == value:
            raise ValueError("Expected an absolute project workspace path")
        return value

    projects = record["projects"]
    main = verify["projectProof"]
    other = rebind["projectProof"]["visits"][1]
    if (set(projects) != {"P", "Q", "R"} or projects["P"]["projectId"] != main["projectId"]
            or not workspace(projects["P"]) == workspace(rebind) == workspace(verify)
            or len({workspace(row) for row in projects.values()}) != 3
            or len({row["projectId"] for row in projects.values() if row["projectId"]}) != 3
            or not set(record["added"]) <= {"Q", "R"} or len(set(record["added"])) != len(record["added"])):
        raise ValueError("B07 smoke projects or workspaces do not match")
    expected = [
        ("P-A", main), ("Q-B", other), ("P-preview-B", other), ("R-A", main),
        ("P-restored-A", main), ("P-preview-B-again", other), ("Q-still-B", other),
        ("R-still-A", main), ("P-final-A", main),
    ]
    linked = data.get("linkedLibraries", {}).get("candidate", False)
    if linked:
        expected.extend([("P-linked-A", main), ("P-linked-B", other), ("P-reloaded-A", main)])
    if len(record["visits"]) != len(expected):
        raise ValueError("Incomplete B07 project visits")
    revisions = {"P": main.get("mainRevision")}
    grants = {("P", main["libraryId"]): main.get("libraryRevision")}
    views = {}
    for visit, (phase, target) in zip(record["visits"], expected):
        key = phase[0]
        preview = phase.startswith("P-preview-")
        revision = visit.get("mainRevision")
        view = visit.get("viewRevision")
        if (not isinstance(view, str) or not re.fullmatch(r"[0-9a-f]{32}", view)
                or views.setdefault(target["rootId"], view) != view):
            raise ValueError("Missing or changed B07 published view at " + phase)
        dual = phase.startswith(("P-linked-", "P-reloaded-"))
        if linked:
            target_id = target["libraryId"]
            expected_ids = [main["libraryId"], other["libraryId"]] if dual else [
                other["libraryId"] if key == "Q" else main["libraryId"]]
            grant = visit.get("libraryRevision")
            remote = verify["deployment"] == "windows-ssh"
            execution = rebind[("remoteRoot" if remote else "root") if target is main else
                               ("otherRemoteRoot" if remote else "otherRoot")]
            if (sorted(visit["linkedIds"]) != sorted(expected_ids)
                    or posixpath.normpath(visit["execution"]) != posixpath.normpath(execution)
                    or dual and revision == revisions["P"]
                    or preview and grant is not None
                    or not preview and (not grant or grants.setdefault((key, target_id), grant) != grant)):
                raise ValueError("Wrong B07 linked set, execution path or grant at " + phase)
        if (visit["phase"] != phase or visit["projectId"] != projects[key]["projectId"]
                or visit["libraryId"] != target["libraryId"] or visit["rootId"] != target["rootId"]
                or revisions.setdefault("dual" if dual else key, revision) != revision or bool(revision) != bool(revisions["P"])
                or visit["preview"] is not preview or not matches_busy_card(visit, "A" if target is main else "B")
                or visit.get("blocked") != ("KNOWLEDGE_READ_ONLY" if preview else None)):
            raise ValueError("Wrong B07 binding, preview guard or card content at " + phase)
    result = {"projects": len(projects), "visits": len(expected), "readOnlyPreviews": 2}
    # Rebind may already have published B. A refresh, if any, must match Q's
    # actual grant and the exact version all later readers of B searched.
    receipt = record.get("indexRefresh")
    if receipt is not None or record.get("initializedIndex") is not None:
        grant = grants.get(("Q", other["libraryId"])) if linked else revisions["Q"]
        if (not isinstance(receipt, dict) or record.get("initializedIndex") != "Q-B"
                or receipt.get("mode") not in ("manual", "initializeOnly")
                or receipt["mode"] == "initializeOnly" and not grant
                or receipt.get("projectId") != projects["Q"]["projectId"]
                or receipt.get("libraryId") != other["libraryId"]
                or receipt.get("rootId") != other["rootId"]
                or receipt.get("revision") != grant
                or receipt.get("viewRevision") != views[other["rootId"]]):
            raise ValueError("Wrong B07 index publication or stale grant")
        result["indexRefresh"] = receipt["mode"]
    return result


def audit_project_matrix(data, passed, deployment):
    """Validate the independent cold host, never infer path coverage from the P/Q/R smoke."""
    record = passed("project-matrix/matrix.json")
    if (record["deployment"] != deployment or fresh(data, record["finishedAt"]) < fresh(data, record["startedAt"])
            or record.get("defaultWithoutLinks") is not True
            or record["empty"] != [0, 1, 2] or any(type(n) is not int for n in record["empty"])):
        raise ValueError("Wrong B07 host, timestamps or no-project observations")

    def host_path(value, *, local_workspace=False):
        ssh = deployment == "windows-ssh"
        path = PureWindowsPath(value) if ssh else PurePosixPath(value)
        if (not path.is_absolute() or path.parent == path or ".." in path.parts
                or ssh and not re.fullmatch(r"\\\\[^\\?.][^\\]*\\[^\\]+", path.drive)
                and not (local_workspace and re.fullmatch(r"[a-zA-Z]:", path.drive))):
            raise ValueError("Invalid B07 workspace or library path")
        return path

    projects, libraries = record["projects"], record["libraries"]
    inside = {"P": ["A", "B"], "M": ["A"], "Q": []}
    if set(projects) != set(inside) | {"D"} or set(libraries) != {"A", "B"}:
        raise ValueError("Missing B07 matrix projects or libraries")
    chats = record.get("conversations", {})
    if (set(chats) != set(projects) or any(not isinstance(ids, list) or len(ids) != (2 if key == "P" else 1)
                                       for key, ids in chats.items())
            or any(not isinstance(i, str) or not i.strip() for ids in chats.values() for i in ids)
            or len({i for ids in chats.values() for i in ids}) != 5):
        raise ValueError("Expected two conversations in P and one each in M, Q and the default workspace")
    for rows, key in ((projects, "id"), (libraries, "id"), (libraries, "rootId")):
        ids = [row[key] for row in rows.values()]
        if any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("Missing or duplicate B07 matrix identity")
    roots = {k: host_path(v["knowledgeRoot"]) for k, v in libraries.items()}
    execution = {k: PurePosixPath(v["execution"]) for k, v in libraries.items()}
    if (len(set(roots.values())) != 2 or len(set(execution.values())) != 2
            or any(not p.is_absolute() or p.parent == p or ".." in p.parts for p in execution.values())
            or deployment == "linux" and execution != roots):
        raise ValueError("Invalid B07 library or execution roots")
    spaces = {k: host_path(p["workspacePath"], local_workspace=k == "D") for k, p in projects.items()}
    if len(set(spaces.values())) != 4 or spaces["D"] in roots.values():
        raise ValueError("Default workspace must be separate from the matrix fixtures")
    for key in inside:
        workspace = spaces[key]
        if workspace in roots.values() or sorted(k for k, path in roots.items() if workspace in path.parents) != inside[key]:
            raise ValueError("Wrong B07 internal/external library layout for " + key)

    # M must select its internal A and external B separately as well as together.
    singles = {"P": ("A",), "M": ("A", "B"), "Q": ("B",)}
    required = {(count, key, links) for count in (1, 3) for key in inside
                for links in ((), ("A",), ("B",), ("A", "B"))
                if len(links) != 1 or links[0] in singles[key]}
    required.update((1, "D", links) for links in ((), ("A",), ("A", "B")))
    reads, views = 0, {}
    for row in record["cases"]:
        key, active, links = row["project"], row["active"], row["links"]
        scanned = row["scanned"]
        if (key not in projects or not isinstance(active, list) or sorted(active) not in ([key], sorted(inside))
                or (scanned is not None if key == "D" else not isinstance(scanned, list) or sorted(scanned) != inside[key])
                or not isinstance(links, list)
                or row["main"] != (links[0] if len(links) == 1 else None)
                or row["implicit"] is not (len(links) == 1)):
            raise ValueError("Unexpected B07 active projects, scan, association or implicit target")
        case = (len(active), key, tuple(sorted(links)))
        if (case not in required or not isinstance(row["reads"], list)
                or sorted(r["library"] for r in row["reads"]) != sorted(links)):
            raise ValueError("Unexpected/repeated B07 case or missing/unlinked read")
        required.remove(case)
        for readback in row["reads"]:
            target = libraries[readback["library"]]
            view = readback.get("viewRevision")
            if (readback["rootId"] != target["rootId"] or readback["execution"] != target["execution"]
                    or not isinstance(view, str) or not re.fullmatch(r"[0-9a-f]{32}", view)
                    or views.setdefault(target["rootId"], view) != view
                    or readback["cardId"] != "tx-profile1-peer-busy" or not matches_busy_card(readback, readback["library"])
                    or not isinstance(readback["revision"], str) or not readback["revision"].strip()):
                raise ValueError("Wrong B07 matrix root, execution, card or revision")
            reads += 1
    if required:
        raise ValueError(f"Missing B07 project matrix cases: {sorted(required)}")
    return {"cases": len(record["cases"]), "noProject": len(record["empty"]), "reads": reads}


def matching_receipt(q, target):
    for field, key in (("rootId", "rootId"), ("contextRoot", "rootId"),
                       ("contextPath", "execution"), ("execution", "execution")):
        if field in q and q[field] != target[key]:
            return False
    for field in ("executionId", "receiptExecutionId"):
        if field in q and (not isinstance(q[field], str) or not q[field].strip()):
            return False
    return ("executionId" not in q or
            (q.get("contextRoot") == target["rootId"] and q.get("contextPath") == target["execution"]
             and q.get("receiptExecutionId", q["executionId"]) == q["executionId"]))


def audit_delay(data, smoke, partial, restored, events):
    """Link the isolated host's trace to the actual model invocations, not just to a screenshot."""
    slow = partial["turns"][0]["invocation"]
    healthy = restored["turns"][0]["invocation"]
    calls = [i for i in partial["invocations"] if i["id"] == slow]
    if len(calls) != 1 or slow == healthy:
        raise ValueError("B08 needs two different invocations")
    before = [e for e in events if e.get("invocationId") == slow]
    after = [e for e in events if e.get("invocationId") == healthy]
    held = [e for e in before if e["event"] == "held"]
    released = [e for e in before if e["event"] == "released"]
    if (len(held) != 1 or len(released) != 1 or held[0]["library"] != "B" or released[0]["library"] != "B"
            or any(e["event"] not in {"resolve", "held", "released"} for e in before)
            or {e["library"] for e in before if e["event"] == "resolve"} != {"A", "B"}
            or {e["library"] for e in after} != {"A", "B"} or any(e["event"] != "resolve" for e in after)):
        raise ValueError("B08 requires the B-only delay and both restored lookups in one host log")
    start = fresh(data, calls[0]["startedAt"])
    end = fresh(data, calls[0]["finishedAt"])
    paused = fresh(data, held[0]["at"])
    resumed = fresh(data, released[0]["at"])
    next_chat = fresh(data, restored["createdAt"])
    if (not fresh(data, smoke["finishedAt"]) <= start <= paused <= end <= next_chat
            or not paused < resumed <= next_chat or any(fresh(data, e["at"]) < next_chat for e in after)):
        raise ValueError("B08 requires binding, timeout and recovery in order")


def audit_multi_query(data, proof, smoke, delay_events=()):
    rows = [s for s in proof["sessions"] if s["group"] == "multiQuery"]
    if len(rows) != 1:
        raise ValueError("Expected one dual-library conversation")
    visits = [v for v in smoke["visits"] if v["phase"] in ("P-linked-A", "P-linked-B")]
    mode = audit_linked_turns(data, rows[0], visits, smoke["cardId"], 3)
    if query_recovery(data, proof.get("cell", "")):
        attempts = [s for s in proof["sessions"] if s["group"] == "partialQuery"]
        if len(attempts) != 1 or attempts[0]["id"] == rows[0]["id"]:
            raise ValueError("B08 needs a separate partial-query conversation")
        partial = attempts[0]
        audit_linked_turns(data, partial, visits, smoke["cardId"], 1, partial=True)
        # Reuse the normal three-turn conversation for the recovered side.
        audit_delay(data, smoke, partial, rows[0], delay_events)
    return mode


def excerpt_digest(p):
    excerpt = p.get("excerpt")
    if isinstance(excerpt, str) and excerpt.strip():
        return hashlib.sha256(" ".join(excerpt.split()).encode()).hexdigest()
    digest = p.get("excerptSha256")
    if isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest):
        return digest


def read_uris(q, root_id):
    """Match JS encodeURIComponent and only the exact paragraph provided by the tool."""
    root_id = root_id or q.get("rootId") or q.get("contextRoot")
    identities = [("rootId", "contextRoot"), ("execution", "contextPath", "requestRoot"),
                  ("executionId", "receiptExecutionId"), ("libraryId", "requestLibrary"),
                  ("card", "requestCard"), ("revision", "requestRevision", "contextRevision")]
    if (q.get("failed") or q.get("unverified") or not re.fullmatch("[a-f0-9]{32}", root_id or "") or q.get("rootId", root_id) != root_id
            or q.get("contextRoot", root_id) != root_id
            or any(len({q[k] for k in keys if k in q}) > 1 for keys in identities)
            or not q.get("card") or not q.get("revision")):
        return []
    safe = "!~*'()"
    base = f"knowledge://{root_id}/card/" + quote(q["card"], safe=safe) + "?revision=" + quote(q["revision"], safe=safe)
    if not q.get("uris") or q["uris"][0] != base:
        return []
    valid, supplied = [base], set(q["uris"])
    for n, p in enumerate(q.get("passages", []), 1):
        uri = f"{base}&paragraph={n}"
        if p.get("truncated") or type(p.get("paragraph")) is not int or p["paragraph"] != n or p.get("uri") != uri:
            return [base]
        if uri in supplied and excerpt_digest(p):
            valid.append(uri)
    return valid


def audit_delivery(turn, seen, available=None):
    """Check original spelling, occurrence order and browser observations independently of JS flags."""
    evidence = turn.get("answer") or {}
    links, dom, blocks = (evidence.get(key, []) for key in ("links", "dom", "blocks"))
    start = evidence.get("finalStart")
    if (not links or not blocks or not isinstance(start, int) or not 0 <= start < len(blocks)
            or [c["uri"] for c in links] != [a["uri"] for a in dom]
            or not all(a.get("decorated") and a.get("title", "").strip() for a in dom)):
        raise ValueError("Missing or inconsistent rendered citations")
    final, position, previous = [], 0, -1
    for index, link in enumerate(links):
        block, raw, uri = link["block"], link["raw"], link["uri"]
        if (link["index"] != index or not previous <= block < len(blocks) or block < 0 or uri not in seen):
            raise ValueError("Unverified visible citation")
        if available is not None and available[uri] >= link["position"]:
            raise ValueError("A later read cannot establish an earlier citation")
        # GFM unescapes table delimiters in a token's raw text. The original
        # source is kept unchanged in blocks, including each occurrence.
        source = blocks[block].replace(r"\|", "|")
        raw = raw.replace(r"\|", "|")
        offset = source.find(raw, position if block == previous else 0)
        if offset < 0:
            raise ValueError("Missing source for rendered citation")
        position, previous = offset + len(raw), block
        if block >= start:
            if not re.fullmatch(r"\[(?=\S).+\]\(" + re.escape(uri) + r"\)", raw, re.S):
                raise ValueError("Nonstandard citation in final answer")
            final.append((index, uri))
    if not final or final != [(c.get("index"), c["uri"]) for c in turn["citations"]]:
        raise ValueError("Incomplete final citation list")


def same_read_target(attempt, prior, root_id):
    """A scoped failure blocks reuse only for its requested card and version."""
    revision = attempt.get("requestRevision") or attempt.get("revision")
    if ((attempt.get("requestCard") or attempt.get("card")) != prior["card"]
            or (revision and revision != prior["revision"])):
        return False
    if attempt.get("requestLibrary"):
        return attempt["requestLibrary"] == (prior.get("requestLibrary") or prior.get("libraryId"))
    if attempt.get("requestRoot"):
        return attempt["requestRoot"] == (prior.get("requestRoot") or prior.get("execution") or prior.get("contextPath"))
    if not (prior.get("requestLibrary") or prior.get("requestRoot") or prior.get("libraryId")):
        return True
    root = attempt.get("rootId") or attempt.get("contextRoot")
    return bool(root and root == (prior.get("rootId") or prior.get("contextRoot") or root_id))


def audit_read_links(turns, root_id=None, allowed=None, *, rendered=False):
    """Recheck the saved report turn by turn without trusting the collector's PASS flag."""
    seen, excerpts = {}, {}
    for turn in turns:
        invocation = turn["invocation"]
        reads, failed = [], []
        for q in turn.get("queries", ()):
            if q["name"] != "knowledge_read" or q["invocation"] != invocation:
                continue
            valid = read_uris(q, root_id) if not allowed or allowed(q) else []
            if valid:
                reads.append((q, valid))
            else:
                failed.append(q)
        whole_only = {valid[0] for _, valid in reads if len(valid) == 1}
        seen = {uri: prior for uri, prior in seen.items()
                if (uri == prior["uris"][0] or prior["uris"][0] not in whole_only)
                and not any(same_read_target(q, prior, root_id) for q in failed)}
        available = dict.fromkeys(seen, -1)
        for q, valid in reads:
            passage_text = {p["uri"]: excerpt_digest(p) for p in q.get("passages", [])}
            for uri in valid[:1] if valid[0] in whole_only else valid:
                available.setdefault(uri, q.get("position", -1))
                excerpt = passage_text.get(uri)
                if excerpts.setdefault(uri, excerpt) != excerpt:
                    seen.pop(uri, None)
                    excerpts[uri] = False
                else:
                    seen[uri] = q
        if rendered:
            audit_delivery(turn, seen, available)
        if not invocation or any(c["invocation"] != invocation or c["uri"] not in seen for c in turn["citations"]):
            raise ValueError("Unverified citation in a delivered answer")


def audit_linked_turns(data, row, visits, card_id, count, *, partial=False):
    native = data["nativeRequests"]
    if type(native) is not bool or row["mode"] != ("native" if native else "aggregate"):
        raise ValueError("Wrong dual-library capability")
    turns = row["turns"]
    expected = 1 if partial else 2
    if (len(row["origins"]) != expected or len(turns) != count or len({t["invocation"] for t in turns}) != count
            or any(not t["invocation"] for t in turns)):
        raise ValueError("Missing multi-library origin or answer")
    first = turns[0]
    if not any(r["skill"] == "hs-knowledge-query" and r["role"] == "coder"
               and r["invocation"] == first["invocation"] for r in first["reads"]):
        raise ValueError("Missing dual-library Query Skill")
    if len(visits) != 2 or len({v["rootId"] for v in visits}) != 2:
        raise ValueError("Missing linked library visits")
    if not native:
        batches = [(i, s) for i, s in enumerate(first.get("searches", ())) if s["invocation"] == first["invocation"]]
        if not batches or batches[0][1].get("defaultScope") is not True:
            raise ValueError("Missing unscoped first search")
        if partial:
            failed = [{"libraryId": visits[1]["libraryId"], "reason": "timeout"}]
            def from_available_library(q):
                if q.get("failed"):
                    return not q.get("requestRoot") and q.get("requestLibrary", visits[0]["libraryId"]) == visits[0]["libraryId"]
                return q.get("libraryId") == visits[0]["libraryId"] and matching_receipt(q, visits[0])

            if (len(first["searches"]) != 1 or first["searchAttempts"] != 1 or batches[0][1].get("failed") != failed
                    or not all(from_available_library(q) for q in first["queries"])):
                raise ValueError("B08 requires a single search with A available and B timed out")
        complete = {i for i, s in batches if s.get("defaultScope") is True and s.get("total") == len(visits)
                    and type(s.get("searched")) is int and s["searched"] == expected
                    and type(s.get("failures")) is int and s["failures"] == len(visits) - expected}

    def scoped(q, target):
        if q.get("rootId") != target["rootId"] or not matching_receipt(q, target):
            return False
        if native:
            return (q.get("requestRoot") == q.get("execution") == target["execution"]
                    and q.get("executionId") and not q.get("requestLibrary"))
        return "requestRoot" not in q and q.get("libraryId") == target["libraryId"]

    for origin, target in zip(row["origins"], visits):
        if (any(origin[k] != target[k] for k in ("projectId", "libraryId", "libraryRevision", "rootId", "execution"))
                or not origin["revision"] or origin["card"] != card_id
                or target.get("viewRevision", origin["revision"]) != origin["revision"]):
            raise ValueError("Wrong dual-library project, grant or card")

        def matches(q):
            return (q["invocation"] == first["invocation"] and q.get("card") == card_id
                    and q.get("revision") == origin["revision"] and scoped(q, target)
                    and (not native or q["executionId"] == origin.get("executionId")))

        hits = first["queries"]
        def read_matches(q):
            if (q["name"] != "knowledge_read" or not matches(q) or q["uris"] != origin["uris"]
                    or q.get("requestRevision") != origin["revision"] or q.get("requestCard") != origin["card"]):
                return False
            return native or (q.get("requestLibrary") == origin["libraryId"]
                              and q.get("executionId") == origin.get("executionId"))

        searched = {h.get("searchIndex") for i, q in enumerate(hits) if read_matches(q)
                    for h in hits[:i] if h["name"] == "knowledge_search" and matches(h)
                    and (native or "requestLibrary" not in h)}
        if not native:
            complete.intersection_update(searched)
        if not searched or (not native and not complete):
            raise ValueError("Missing scoped search and matching read")
        valid = read_uris(origin, target["rootId"])
        for turn in turns:
            if not any(c["uri"] in valid for c in turn["citations"]):
                raise ValueError("Missing exact citation to a read library in a delivered answer")

    def allowed(q):
        return any(scoped(q, t) and (native or q.get("requestLibrary") == t["libraryId"])
                   and t.get("viewRevision", q.get("revision")) == q.get("revision") for t in visits[:expected])

    audit_read_links(turns, allowed=allowed, rendered=data.get('citationSnapshots'))
    return row["mode"]


def audit_snapshot(item, message, root_id, queries):
    snapshot = item.get("snapshot", {})
    target = re.fullmatch(r"knowledge://([a-f0-9]{32})/card/(tx-profile1-peer-busy)\?revision=([a-f0-9]{32})"
                          r"(?:&paragraph=[1-9]\d*)?", item["uri"])
    if (not message or item.get("message") != message or not target or target[1] != root_id
            or snapshot != {"rootId": root_id, "card": target[2], "revision": target[3], "reads": 0}
            or not all(s in item["text"] for s in ("引用时快照", "查看最新知识卡"))):
        raise ValueError("Missing message-specific snapshot or unexpected live read")
    if "&paragraph=" in item["uri"]:
        texts = {excerpt_digest(p) for q in queries if q["name"] == "knowledge_read"
                 for p in q.get("passages", []) if p["uri"] == item["uri"]}
        expected = excerpt_digest({"excerpt": item.get("passage")})
        if not expected or texts != {expected}:
            raise ValueError("Wrong highlighted passage")


def audit_single_revisit(row, root_id, target=None):
    hover = row.get("hover", [])
    if len(hover) != 2:
        raise ValueError("B08 needs both single-library hovers")
    first, second = hover
    follow = row["followUp"]
    link = next((c for c in row["citations"] if c["uri"] == first["uri"] and c.get("message") == first.get("message")), None)
    if (not link or not link.get("message") or link["message"] == follow.get("message")
            or link["invocation"] == follow["invocation"] or second["uri"] not in follow["uris"]
            or not any(r["name"] == "knowledge_read" and r["invocation"] == link["invocation"]
                       and all(item["uri"] in r["uris"] for item in hover) for r in row["queries"])):
        raise ValueError("B08 hover must use both delivered links from the same original read")
    for item, message in zip(hover, [link["message"], follow.get("message")]):
        audit_snapshot(item, message, root_id, row['queries'])
        if not re.search(r"(?<!\d)80\s*(ms|毫秒)", item["text"], re.I) or re.search(r"(?<!\d)84\s*(ms|毫秒)", item["text"], re.I):
            raise ValueError("B08 lost the original 80 ms threshold after patrol")
    transition = row.get("transition", {})
    latest = transition.get("latest", {})
    if (transition.get("after") != first or latest.get("message") != first["message"]
            or latest.get("uri") != first["uri"] or latest.get("highlights") != 0
            or latest.get("rootId") != root_id or latest.get("card") != first["snapshot"]["card"]
            or not re.fullmatch("[a-f0-9]{32}", latest.get("revision", ""))
            or latest["revision"] == first["snapshot"]["revision"]
            or not re.search(r"(?<!\d)84\s*(ms|毫秒)", latest.get("text", ""), re.I)
            or latest.get("libraryRevision") != transition.get("grant")
            or any(latest.get(k) != target[k] for k in ("projectId", "libraryId") if target and target.get(k))):
        raise ValueError("B08 requires 80 → 84 → 80 in the same library and message")


def audit_revisit(data, matrix, row):
    """A post-patrol answer must use M's own grants and the two post-patrol views."""
    if (row["deployment"] != matrix["deployment"] or [row["id"]] != matrix["conversations"]["M"]
            or row["question"] != data["cases"]["B12"]["contrastPrompt"]
            or not fresh(data, matrix["finishedAt"]) <= fresh(data, row["startedAt"]) <= fresh(data, row["finishedAt"])):
        raise ValueError("Wrong B12 host, conversation, question or time")
    both, = [c for c in matrix["cases"] if c["project"] == "M" and len(c["active"]) == 3 and len(c["links"]) == 2]
    visits = []
    for label in ("A", "B"):
        readback, = [r for r in both["reads"] if r["library"] == label]
        visits.append({**readback, "projectId": matrix["projects"]["M"]["id"],
                       "libraryId": matrix["libraries"][label]["id"], "libraryRevision": readback["revision"]})
    audit_linked_turns(data, row, visits, "tx-profile1-peer-busy", 1)
    snapshots = data.get("citationSnapshots")
    if type(snapshots) is not bool:
        raise ValueError("Missing B12 snapshot capability")
    hover = row["hover"]
    if len(hover) != 3 or hover[0] != hover[2]:
        raise ValueError("Missing B12 return to A or unstable preview")
    answer = row["answer"]
    has = lambda text, n: re.search(rf"(?<!\d){n}\s*(?:ms|毫秒)", text, re.I)
    def correct_card(label, text):
        return isinstance(text, str) and (has(text, 84) if label == "A" else has(text, 80) and not has(text, 84))

    if not has(answer, 80) or not has(answer, 84):
        raise ValueError("B12 answer missing the two different thresholds")
    turn = row["turns"][0]
    citations = {c["uri"] for c in turn["citations"] if c["invocation"] == turn["invocation"]}
    for item, label, origin in zip(hover[:2], ("A", "B"), row["origins"]):
        uri = item["uri"]
        if snapshots:
            audit_snapshot(item, turn["citations"][0].get("message"), origin["rootId"], turn["queries"])
        base = f"knowledge://{origin['rootId']}/card/{origin['card']}?revision={origin['revision']}"
        if (item["label"] != label or uri not in citations or uri not in origin["uris"] or uri not in answer
                or not re.fullmatch(re.escape(base) + r"(&paragraph=[1-9]\d*)?", uri)
                or not correct_card(label, item["text"])):
            raise ValueError("Wrong B12 preview source or threshold for " + label)
    if snapshots:
        latest = row.get("latest")
        if not isinstance(latest, list) or len(latest) != 2:
            raise ValueError("Missing B12 latest-card visits")
        for item, link, origin in zip(latest, hover, row["origins"]):
            if (not isinstance(item, dict) or any(item.get(k) != link[k] for k in ("label", "uri"))
                    or any(item.get(k) != origin[k] for k in
                           ("projectId", "libraryId", "libraryRevision", "rootId", "revision", "card"))
                    or not correct_card(link["label"], item.get("text"))):
                raise ValueError("Wrong B12 latest-card navigation for " + link["label"])


def audit_recovery(data, deployment, upgrade, passed, unique, earliest, timings):
    expected = {"cli": recovery_cli(data, upgrade), "mcp": None}
    after = earliest
    for stage in recovery_stages(upgrade):
        record = passed(stage + "/browser.json")
        # A project host saves the main first. Both recovery scenarios then use
        # the environment update endpoint. Older hosts update an unbound candidate.
        saved = stage == "recover-saved" or data["projectBinding"]["candidate"]
        job = record.get("jobId" if saved else "setupId")
        if (record["stage"] != stage or record["previous"] != expected or record["installs"] != 1
                or not job or record.get("conversationId") or record["automaticRecovery"] is not True):
            raise ValueError("Expected a single automatic recovery from missing MCP: " + stage)
        counts = {"reloads": 0, "setup": 0, "checks": 0 if saved else 2, "candidate": int(not saved), "saved": int(saved)}
        receipts = [s for s in record["steps"] if s["event"] == "recovery-requests"]
        if (len(receipts) != 1 or any(type(receipts[0][k]) is not int or receipts[0][k] != v
                                     for k, v in counts.items())):
            raise ValueError("Missing evidence of automatic recovery without manual refresh")
        unique(("recovery", job))
        root = None
        proof = None
        for step in ([record, passed(stage + "/restart/browser.json")] if upgrade else [record]):
            actual = step["remoteRoot"] if deployment == "windows-ssh" else step["root"]
            started = fresh(data, step["startedAt"])
            finished = fresh(data, step["finishedAt"])
            if (step["deployment"] != deployment or step["versions"] != data["candidate"]
                    or step["mode"] != ("ssh_mcp" if deployment == "windows-ssh" else "local")
                    or not actual.startswith("/") or started < after or finished < started
                    or step["hubBinding"] != data["hubBinding"]["candidate"]):
                raise ValueError("Wrong recovery endpoint, version or sequence: " + stage)
            if root is None:
                root = actual
                unique(("library", deployment, root))
            elif step["stage"] != "verify" or step["installs"] or root != actual or step["root"] != record["root"]:
                raise ValueError("Binding or installation changed on restart: " + stage)
            proof = audit_project(data, step, "candidate", proof)
            after = finished
        audit_timing(record, timings)


def audit_cell(folder, data, used, digests, totals):
    cases = {k: v for k, v in data["cases"].items() if applies(folder.name, v)}
    checks = read(folder / "checks.json")
    if set(cases) != set(checks):
        raise ValueError("Missing or unexpected case IDs")
    errors = []
    for key, row in checks.items():
        status = row["status"]
        if status not in TERMINAL:
            raise ValueError(f"{key} invalid status")
        if status != "PASS":
            errors.append(f"{key} {status}")
            continue
        try:
            if not isinstance(row["evidence"], list) or not row["evidence"] or not row["note"].strip():
                raise ValueError("PASS requires the observed result and evidence")
            for name in row["evidence"]:
                document(folder, name)
            proofs = [document(folder, row["proofs"][name]) for name in proof_names(cases[key], data, folder.name)]
            if len(set(proofs)) != len(proofs):
                raise ValueError("Provide separate observations for each proof")
        except (OSError, ValueError, TypeError, KeyError) as e:
            errors.append(f"{key} {e}")
    if errors:
        return errors

    def unique(key):
        if key in used:
            raise ValueError("Reused environment or evidence " + str(key))
        used.add(key)

    def passed(name):
        row = read(document(folder, name))
        if row.get("status") != "PASS":
            raise ValueError(name + " did not pass")
        return row

    deployment, scenario = folder.name.rsplit("-", 1)
    phases = ["cold", "rebind", "verify"]
    upgrade = scenario == "upgrade"
    if upgrade:
        phases.insert(1, "update")
    registry = read(document(folder, "registry.json"))
    previous_time = fresh(data, registry["startedAt"])
    required = [data["previous"], data["candidate"]] if upgrade else [data["candidate"]]
    if registry["status"] != "stopped" or len(registry["rounds"]) != len(required):
        raise ValueError("Missing or incomplete Verdaccio rounds")
    if upgrade and data.get("legacy"):
        old = registry["legacyCli"]
        if (data["legacy"] != LEGACY or old["name"] != "@himate/knowledge-cli" or old["version"] != LEGACY["cli"]
                or not re.fullmatch(r"[a-f0-9]{64}", old["sha256"])
                or digests.setdefault((old["name"], old["version"]), old["sha256"]) != old["sha256"]):
            raise ValueError("Wrong legacy CLI package")
    for packages, pair in zip(registry["rounds"], required):
        if len(packages) != 2 or {p["name"]: p["version"] for p in packages} != {
                "@himate/knowledge-" + k: v for k, v in pair.items()} or not all(
                re.fullmatch(r"[a-f0-9]{64}", p["sha256"]) for p in packages):
            raise ValueError("Unverified Verdaccio versions/digests")
        for p in packages:
            key = (p["name"], p["version"])
            if digests.setdefault(key, p["sha256"]) != p["sha256"]:
                raise ValueError("Different package bytes for " + str(key))
    original = project_proof = rebind = None
    timings = {}
    for stage in phases:
        browser = passed(stage + "/browser.json")
        which = "previous" if upgrade and stage == "cold" else "candidate"
        if (browser["stage"] != stage or browser["versions"] != data[which]
                or browser["deployment"] != deployment or browser["hubBinding"] != data["hubBinding"][which]):
            raise ValueError("Unexpected browser phase " + stage)
        if stage == "update" and (browser["previous"] != data["previous"]
                                  or browser["installs"] != int(data["previous"] != data["candidate"])):
            raise ValueError("Wrong starting pair or update count")
        project_proof = audit_project(data, browser, which, project_proof)
        if stage == "rebind":
            rebind = browser
        audit_timing(browser, timings)
        started = fresh(data, browser["startedAt"])
        if started < previous_time or fresh(data, browser["finishedAt"]) < started:
            raise ValueError("Old or out-of-order browser evidence")
        previous_time = fresh(data, browser["finishedAt"])
        actual = browser["remoteRoot"] if deployment == "windows-ssh" else browser["root"]
        if not actual.startswith("/") or browser["mode"] != ("ssh_mcp" if deployment == "windows-ssh" else "local"):
            raise ValueError("Unexpected execution host")
        if stage == "cold":
            original = actual
            unique(("library", deployment, original))
            unique(("install", browser["conversationId"]))
        if actual != original:
            raise ValueError("Changed execution root across stages")
    smoke = audit_project_smoke(data, passed, rebind, browser) if project_proof else None
    dual = data.get("linkedLibraries", {}).get("candidate", False)
    matrix = audit_project_matrix(data, passed, deployment) if dual and not upgrade else None
    if matrix:
        revisit = passed("project-revisit/revisit.json")
        audit_revisit(data, passed("project-matrix/matrix.json"), revisit)
        unique(("session", revisit["id"]))
        for i in range(3):
            document(folder, f"project-revisit/preview-{i}.png")
        if data["citationSnapshots"]:
            for label in ("A", "B"):
                document(folder, f"project-revisit/latest-{label}.png")
        matrix["postPatrol"] = "A-B-A"
    audit_recovery(data, deployment, upgrade, passed, unique, previous_time, timings)
    commands = passed("commands.json")
    fresh(data, commands["startedAt"])
    unique(("commands", deployment, commands["fixture"]))
    if commands["deployment"] != deployment or not commands["steps"] or any(
            item["outcome"] not in ("PASS", "EXPECTED_BLOCK") for item in commands["steps"]):
        raise ValueError("Unverified command execution")
    refusal = {"cli": "KNOWLEDGE_ROOT_UNAVAILABLE", "mcp": "KNOWLEDGE_UNCONFIGURED"}
    expected = ["seven", "three", "seven"]
    if commands.get("root_isolation") != {"clean": refusal, "legacy": refusal, "cli": expected, "mcp": expected}:
        raise ValueError("Missing isolation evidence for explicit roots and ignored legacy state")
    operations.validate_multi_root(commands.get("multi_root_isolation"))
    operations.validate_first_search(commands)
    exits = commands.get("mcp_exits")
    # Three fixed-root reads, one multi-root session and one business session.
    if (not isinstance(exits, list) or len(exits) < 5
            or any(type(code) is not int or code != 0 for code in exits)):
        raise ValueError("Missing or unsuccessful MCP shutdown")
    negatives = set()
    for item in commands["steps"]:
        if item["channel"] not in ("cli", "mcp"):
            raise ValueError("Unknown command channel")
        if item["outcome"] == "EXPECTED_BLOCK":
            if item["codes"] != [item["expected_error"]]:
                raise ValueError("Unexpected refusal code")
            negatives.add((item["channel"], item["name"], item["expected_error"]))
        elif item["status"] != "ok" or item.get("exit_code", 0) or item.get("is_error", False):
            raise ValueError("Command returned an error")
    expected_negatives = {("mcp", "knowledge_usage_upload", "USAGE_REPORTING_NOT_CONFIGURED"),
                          ("cli", "usage upload", "USAGE_UPLOAD_UNREACHABLE"),
                          ("cli", "usage collector", "USAGE_COLLECTOR_MOVED")}
    if operations.first_search_supported(commands):
        expected_negatives.add(("cli", "library overview", "PANEL_VIEW_UNAVAILABLE"))
    if negatives != expected_negatives:
        raise ValueError("Missing expected refusal or offline recovery scenario")
    collector = commands["collector"]
    if collector["first_upload"] < 1 or collector["repeated_upload"] != 0 or not collector["dashboard_reachable"]:
        raise ValueError("Missing usage recovery and deduplication evidence")
    operations.validate_feedback(commands)
    for key in ("cli", "mcp"):
        items = commands[key]
        successful = {s["name"] for s in commands["steps"] if s["channel"] == key and s["outcome"] == "PASS"}
        if (not isinstance(items, list) or not items or len(items) != len(set(items))
                or set(items) != set(commands["advertised_" + key]) or successful != set(items)
                or commands[key + "_version"] != data["candidate"][key]):
            raise ValueError("Incomplete command inventory " + key)
    proof = passed("skills.json")
    fresh(data, proof["capturedAt"])
    if (proof["candidateTree"] != data["sources"]["factumcore"]["tree"] or proof["cell"] != folder.name
            or not proof["sessions"] or proof["missing"] or set(proof["skills"]) != set(data["skills"])):
        raise ValueError("Skill evidence does not cover the frozen inventory")
    expected_queries = sorted(k for k, item in cases.items() if "queryPrompt" in item)
    actual_queries = sorted(row.get("queryCase", "") for row in proof["sessions"]
                            if row.get("group") == "query" and row.get("citations"))
    if actual_queries != expected_queries:
        raise ValueError(f"Expected final citations for {expected_queries}, got {actual_queries}")
    # A Skill load or the independently authorized B15 audit cannot prove
    # that the ordinary model profile could inspect this missing source.
    maintenance = [s for s in proof["sessions"] if s["group"] == "maintain"]
    audits = [s["audit"] for s in maintenance]
    if ([a["phase"] for a in audits] != ["passed", "failed", "passed"]
            or len({a["invocation"] for a in audits}) != 3
            or len({a["rootId"] for a in audits}) != 1 or not audits[0]["rootId"]
            or not audits[1]["sourceId"] or not audits[1]["path"].endswith("/weekly.md") or not audits[1]["cards"]
            or any(not any(r["skill"] == "hs-knowledge-maintain" and r["role"] == "coder"
                           and r["invocation"] == s["audit"]["invocation"] for r in s["reads"]) for s in maintenance)):
        raise ValueError("B13 requires clean, missing with linked cards, and restored audits in ordinary conversations")
    if project_proof:
        root_id = project_proof["rootId"]
        if audits[0]["rootId"] != root_id:
            raise ValueError("B13 audits do not match the verified project main")
        if (proof.get("queryRootId") != root_id or not re.fullmatch("[a-f0-9]{32}", root_id)
                or any(not any(c["uri"].startswith(f"knowledge://{root_id}/card/") for c in row["citations"])
                       for row in proof["sessions"] if row["group"] == "query")):
            raise ValueError("Query citations do not match the verified project main")
        if data.get("citationSnapshots"):
            single, = [s for s in proof["sessions"] if s["group"] == "query" and s.get("queryCase") == "B08"]
            target = next(v for v in passed("project-smoke/project-smoke.json")["visits"]
                          if v["phase"] == "R-still-A") if dual else project_proof
            audit_single_revisit(single, root_id, target)
            for i in range(4):
                document(folder, f"query-hover-{i}.png")
    if dual:
        trace = []
        if query_recovery(data, folder.name):
            log = document(folder, checks["B08"]["proofs"]["queryDelay"])
            trace = [json.loads(line) for line in log.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        audit_multi_query(data, proof, passed("project-smoke/project-smoke.json"), trace)
    for row in proof["sessions"]:
        unique(("session", row["id"]))
        if row.get("group") != "query":
            continue
        turns = [{**row, "invocation": row["citations"][0]["invocation"]}]
        if cases[row["queryCase"]].get("followUpPrompt"):
            follow = row["followUp"]
            if not follow["invocation"] or not any(
                    c["invocation"] and c["invocation"] != follow["invocation"] and c["uri"]
                    and c["uri"].partition("&paragraph=")[0] == uri.partition("&paragraph=")[0]
                    for c in row["citations"] for uri in follow["uris"]):
                raise ValueError("Missing independent source comparison with the original card citation")
            if data.get("citationSnapshots"):
                if [c["uri"] for c in follow["citations"]] != follow["uris"]:
                    raise ValueError("Inconsistent follow-up citations")
                turns.append(follow)
            else:
                turns.append({**follow, "citations": [{"invocation": follow["invocation"], "uri": uri} for uri in follow["uris"]]})
        audit_read_links(turns, project_proof["rootId"] if project_proof else None, rendered=data.get("citationSnapshots"))
    datasets = audit_datasets(folder, data, deployment, passed, unique)
    totals[folder.name] = {**datasets, "recovery": list(recovery_stages(upgrade)), "cases": len(checks),
                           "projectBinding": data["projectBinding"]["candidate"], "updateTiming": timings,
                           **({"projectSmoke": smoke} if smoke else {}),
                           **({"projectMatrix": matrix} if matrix else {}),
                           **({"queryMode": "native" if data["nativeRequests"] else "aggregate"} if dual else {}),
                           **({"queryRecovery": "1/2 → 2/2"} if query_recovery(data, folder.name) else {}),
                           "skills": len(proof["skills"]), "sessions": len(proof["sessions"]),
                           "cli": len(commands["cli"]), "mcp": len(commands["mcp"]),
                           "calls": len(commands["steps"]), "expectedBlocks": len(negatives)}
    return []


def audit_storage(root, data, digest, preflight):
    sides = {"windows": "windows-ssh", "ssh": "windows-ssh", "linux": "linux"}
    receipts, initial = {}, {}
    for path in (root / "storage").iterdir():
        start = read(document(root, f"storage/{path.name}/before.json"))
        side = start["side"]
        if (start["runId"] != path.name or start["sourcesDigest"] != digest or side not in sides
                or type(start["freeBefore"]) is not int or start["freeBefore"] < 0):
            raise ValueError("Wrong storage run " + path.name)
        begun = fresh(data, start["startedAt"])
        if any(begun > fresh(data, read(root / cell / "registry.json")["startedAt"])
               for cell in CELLS if cell.startswith(sides[side] + "-")):
            raise ValueError("Record storage before starting test servers")
        receipts[path.name] = initial[path.name] = start
        if preflight:
            continue
        result = read(document(root, f"storage/{path.name}/storage.json"))
        if (not start.items() <= result.items() or result["status"] != "RECLAIMED"
                or fresh(data, result["finishedAt"]) < begun
                or any(type(result[k]) is not int or result[k] < 0
                       for k in ("freeAfter", "freeAtCleanup", "logicalBytes"))):
            raise ValueError("Invalid cleanup receipt " + path.name)
        receipts[path.name] = result
    if {item["side"] for item in receipts.values()} != set(sides):
        raise ValueError("Windows, Linux and SSH storage evidence required")
    if not preflight:
        latest = max(root.glob("preflight-*.json"), default=None)
        if not latest:
            raise ValueError("Missing preflight before cleanup")
        gate = read(document(root, latest.name))
        if (gate["status"] != "READY_FOR_CLEANUP" or gate["sourcesDigest"] != digest
                or gate["storage"] != initial or gate["issues"]):
            raise ValueError("Storage run list changed or preflight failed")
    return receipts


def report(root, preflight=False):
    data = read(root / "sources.json")
    digest = hashlib.sha256((root / "sources.json").read_bytes()).hexdigest()
    problems = {}
    if data["cases"] != read(HERE / "cases.json") or data["controls"] != controls():
        problems["cases"] = ["Controller or case definitions changed. Prepare a new run."]
    used, digests, totals = set(), {}, {}
    for cell in CELLS:
        try:
            errors = audit_cell(root / cell, data, used, digests, totals)
        except (ValueError, TypeError, KeyError, OSError, AttributeError) as e:
            errors = [str(e)]
        if errors:
            problems[cell] = errors
    expected = {(flow, node, exit_id, to) for flow, nodes in read(HERE / "routes.json").items()
                for node, (_, _, exits) in nodes.items() for exit_id, to in exits.items()}
    try:
        runtime = read(document(root, "branches.json"))
        fresh(data, runtime["capturedAt"])
        actual = {(r["flow"], r["node"], r["exit"], r["target"]) for r in runtime["edges"]}
        if runtime.get("status") != "PASS" or not expected or actual != expected or len(runtime["edges"]) != len(expected):
            raise ValueError("Missing or changed workflow branch")
    except (ValueError, TypeError, OSError, KeyError, AttributeError) as e:
        problems["routing"] = [str(e)]
    storage = {}
    try:
        storage = audit_storage(root, data, digest, preflight)
    except (ValueError, TypeError, OSError, KeyError, AttributeError) as e:
        problems["storage"] = [str(e)]
    success = "READY_FOR_CLEANUP" if preflight else "PASS"
    result = {"status": "INCOMPLETE" if problems else success, "cells": list(CELLS),
              "sourcesDigest": digest, "storage": storage, "legacy": data.get("legacy"),
              "sources": data["sources"], "previous": data["previous"], "candidate": data["candidate"],
              "verified": totals, "workflowExits": len(expected) if "routing" not in problems else 0,
              "issues": problems}
    prefix = "preflight-" if preflight else "summary-"
    filename = root / (prefix + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    save(filename, result)
    print(result["status"], filename)
    for cell, issues in problems.items():
        print(cell, *issues, sep="\n  ")
    return 1 if problems else 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="action", required=True)
    prepare_cmd = subs.add_parser("prepare")
    prepare_cmd.add_argument("--previous", type=Path, required=True)
    prepare_cmd.add_argument("--legacy-022", action="store_true", help="Force bundled-MCP migration coverage")
    extract = subs.add_parser("export")
    for cmd in (prepare_cmd, extract):
        cmd.add_argument("--out", type=Path, required=True)
        cmd.add_argument("--openflow", type=Path, required=True)
        cmd.add_argument("--factumcore", type=Path, default=PROJECT)
    for name in ("openflow", "factumcore"):
        prepare_cmd.add_argument("--" + name + "-pr", action="append", type=int, default=[])
    summary = subs.add_parser("report")
    summary.add_argument("--preflight", action="store_true", help="Check evidence before reclaiming test volumes")
    for cmd in (extract, summary):
        cmd.add_argument("--run", type=Path, required=True)
    args = cli.parse_args()
    if args.action == "prepare":
        prepare(args)
    elif args.action == "export":
        export(args)
    else:
        return report(args.run, args.preflight)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
