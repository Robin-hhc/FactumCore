#!/usr/bin/env python3
"""Prepare and record stability/ingest-quality acceptance; never run business nodes."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "acceptance"))
import lab

DIMENSIONS = ("workflow", "facts_scope", "evidence", "organization_migration", "protection_publication", "query_citations")
STATUSES = {"PASS", "FAIL", "DEFERRED", "BLOCKED", "NOT_RUN", "EXEMPT"}
STABILITY_IDS = [f"S{i:02}" for i in range(10)] + [f"G{i:02}" for i in range(12)]
STABILITY_GUIDE = "docs/acceptance/openflow-e2e.md"
GUIDES = ["docs/acceptance/README.md", STABILITY_GUIDE, "docs/acceptance/ingest-quality.md"]


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    lab.no_links(path)
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_new(path, value):
    lab.no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def inventory(workspace):
    rows = []
    for directory, dirs, files in os.walk(workspace, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name != ".git")
        for name in [*dirs, *files]:
            lab.no_links(Path(directory) / name)
        for name in sorted(files):
            path = Path(directory) / name
            rows.append({"path": str(path), "sha256": lab.digest(path)})
    return sorted(rows, key=lambda row: row["path"])


def paths(root, identity):
    return lab.run_paths(root, lab.checked_id(identity))


def load_run(root, identity, *, abandoning=False):
    data = lab.load_lab(root)
    run, report, owner = lab.read_run(root, data, identity)
    manifest = read(report / "acceptance.json")
    if (owner.get("purpose") != "workflow-acceptance" or not isinstance(manifest, dict)
            or manifest.get("runId") != identity or manifest.get("reportRoot") != str(report)
            or manifest.get("runRoot") != str(run / "work")):
        raise ValueError("Not a managed workflow acceptance run")
    if manifest.get("preparationComplete") is False and not abandoning:
        raise ValueError("Preparation incomplete. Retain the run or abandon explicitly with finish --reason")
    return run, report, manifest


def entry_paths(root, args):
    run, report, manifest = load_run(root, args.run)
    case = manifest["cases"].get(args.case)
    if not case or args.entry not in case["entries"]:
        raise ValueError("Case/entry is not in this frozen selection")
    workspace = run / "work/cases" / args.case / "entries" / args.entry / "workspace"
    evidence = report / "cases" / args.case / "entries" / args.entry
    if getattr(args, "round", None):
        lab.checked_id(args.round)
        final = evidence / "observer/final.json"
        if not final.is_file() or not read(final).get("observation", {}).get("terminalNoActivity") or not (evidence / "after/snapshot.json").is_file():
            raise ValueError("A repeat round requires the actual prior terminal workflow and after snapshot")
        evidence = evidence / "rounds" / args.round
    lab.no_links(workspace)
    lab.no_links(evidence)
    return workspace, evidence, report, case


def prepare(root, args):
    from quality_fixture import CASE_IDS
    cases = args.cases if args.cases is not None else list(CASE_IDS)
    if args.suite == "stability":
        if args.cases:
            raise ValueError("Stability selection is recorded in stability-review.json; --cases selects quality fixtures")
        cases = []
    if len(cases) != len(set(cases)) or set(cases) - set(CASE_IDS):
        raise ValueError("Unknown or duplicated quality cases")
    if bool(args.base_url) != bool(args.runtime_home):
        raise ValueError("Set both --base-url and --runtime-home, or neither")
    if args.runtime_home and not Path(args.runtime_home).is_absolute():
        raise ValueError("--runtime-home must be absolute")
    if args.base_url:
        url = urlsplit(args.base_url)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}:
            raise ValueError("--base-url must be an HTTP origin without credentials, query or path")
    with lab.registry_lock(root, wait=5):
        data = lab.load_lab(root)
        run, report = paths(root, args.run)
        if run.exists() or report.exists():
            raise ValueError("Use a new run ID; existing states/reports are preserved")
        report.mkdir()
        run.mkdir()
    with lab.registry_lock(report):
        return prepare_cases(args, data, run, report, cases)


def prepare_cases(args, data, run, report, cases):
    (run / "work").mkdir()
    token, lease_digest = lab.new_lease()
    owner = {"schema_version": lab.SCHEMA, "owner_id": data["owner_id"], "run_id": args.run,
             "run_dir": str(run), "report_dir": str(report), "purpose": "workflow-acceptance",
             "created_at": now(), "status": "prepared", "pinned": True, "pid": None,
             "process_cleanup_confirmed": False, "initial_pin": True, "lease_digest": lease_digest,
             "work_identity": lab.work_identity(run / "work"), "agent": lab.current_agent()}
    lab.json_write(run / "run.json", owner)
    manifest = {"schemaVersion": 1, "suite": args.suite, "runId": args.run,
                "runRoot": str(run / "work"), "reportRoot": str(report), "createdAt": now(),
                "cases": {}, "preparationIsNotAcceptance": True, "preparationComplete": False}
    write_new(report / "acceptance.json", manifest)
    receipt = {"run": args.run, "report": str(report), "cleanup_token": token}
    try:
        manifest["source"] = lab.code_revision()
        populate_cases(args, run, report, cases, manifest)
        manifest["preparationComplete"] = True
        lab.json_write(report / "acceptance.json", manifest)
    except (Exception, KeyboardInterrupt) as error:
        # Keep partial fixtures pinned. Return the lease only to the creator, even on failure.
        return {**receipt, "status": "PREPARATION_FAILED", "error": str(error) or type(error).__name__,
                "next": "Inspect the retained run. Only finish --reason can abandon an incomplete preparation."}
    return {**receipt, "status": "PREPARED_NOT_RUN", "cases": list(manifest["cases"]),
            "next": "snapshot before; freeze; actual UI or explicit host launch"}


def populate_cases(args, run, report, cases, manifest):
    from quality_fixture import build_case
    for identity in cases:
        case_report = report / "cases" / identity
        first_entry = "query" if identity.startswith("query-") else "direct"
        first = run / "work/cases" / identity / "entries" / first_entry / "workspace"
        metadata = build_case(identity, first)
        entries = metadata["entries"]
        for entry in entries:
            workspace = run / "work/cases" / identity / "entries" / entry / "workspace"
            if not workspace.exists():
                other = build_case(identity, workspace)
                if other != metadata:
                    raise ValueError("Paired fixture metadata differs")
            write_new(case_report / "prompts" / (entry + ".json"), metadata["prompts"][entry])
        write_new(case_report / "oracle.json", {"schemaVersion": 2, **metadata,
                  "evaluationRule": "Independent semantic review; file counts and End are not quality verdicts"})
        manifest["cases"][identity] = {"title": metadata["title"], "entries": entries,
                                       "ambiguity": metadata.get("ambiguity", False)}
        lab.json_write(report / "acceptance.json", manifest)
    if args.suite in {"stability", "all"}:
        write_new(report / "stability-review.json", {"suite": "stability", "guide": STABILITY_GUIDE,
                  "cases": {key: {"status": "NOT_RUN", "evidence": [], "notes": ""} for key in STABILITY_IDS}})
    if args.base_url:
        runtime = {"schemaVersion": 1, "runRoot": str(run / "work"), "reportRoot": str(report),
                   "baseUrl": args.base_url, "runtimeHome": str(Path(args.runtime_home).resolve()),
                   "expectedAdapter": args.expected_adapter}
        if args.expected_model:
            runtime["expectedModel"] = args.expected_model
        elif args.expected_adapter == "dsh-cli":
            runtime["expectedModel"] = "deepseek-flash"
        if args.expected_cli_version:
            runtime["expectedCliVersion"] = args.expected_cli_version
        write_new(report / "runtime.json", runtime)


def freeze(root, args):
    run, report, manifest = load_run(root, args.run)
    repeating = bool(getattr(args, "round", None))
    if repeating:
        if not args.case or not args.entry:
            raise ValueError("--round requires --case and --entry")
        _, round_evidence, _, _ = entry_paths(root, args)
        selected = {args.case: {**manifest["cases"][args.case], "entries": [args.entry]}}
        target = round_evidence / "freeze.json"
        launched = (round_evidence / "observer/launch.json").exists()
    else:
        if getattr(args, "case", None) or getattr(args, "entry", None):
            raise ValueError("--case/--entry on freeze require --round; initial freeze covers the selection")
        selected = manifest["cases"]
        target = report / "freeze.json"
        launched = bool(list(report.glob("cases/*/entries/*/observer/launch.json")))
    if launched:
        raise ValueError("Cannot refreeze after any model launch")
    frozen = {"schemaVersion": 1, "status": "FROZEN_BEFORE_MODEL_EXECUTION", "at": now(), "cases": {}}
    for identity, case in selected.items():
        folder = report / "cases" / identity
        oracle = folder / "oracle.json"
        row = {"oracle": {"path": str(oracle), "sha256": lab.digest(oracle)}, "entries": {}}
        normalized = []
        for entry in case["entries"]:
            workspace = run / "work/cases" / identity / "entries" / entry / "workspace"
            entry_evidence = round_evidence if repeating else folder / "entries" / entry
            before_path = entry_evidence / "before/snapshot.json"
            if not before_path.is_file():
                raise ValueError(f"Collect before snapshot first: {identity}/{entry}")
            before = read(before_path)
            prompt = folder / "prompts" / (entry + ".json")
            files = inventory(workspace)
            current = [(Path(item["path"]).relative_to(workspace).as_posix(), item["sha256"]) for item in files]
            if "workspace_files" not in before or sorted(current) != sorted((row["path"], row.get("sha256")) for row in before["workspace_files"]):
                raise ValueError("Before snapshot input set or bytes are stale; collect complete workspace evidence first")
            normalized.append(current)
            if repeating:
                initial = read(report / "freeze.json")["cases"][identity]
                if initial["oracle"]["sha256"] != lab.digest(oracle) or initial["entries"][entry]["prompt"]["sha256"] != lab.digest(prompt):
                    raise ValueError("Ordinary repeat must preserve the original oracle and user request")
            row["entries"][entry] = {"workspaceRoot": str(workspace), "files": files,
                "prompt": {"path": str(prompt), "sha256": lab.digest(prompt)},
                "before": {"path": str(before_path), "sha256": lab.digest(before_path)}}
        if any(value != normalized[0] for value in normalized[1:]):
            raise ValueError("Direct/L2 input bytes differ before model execution: " + identity)
        frozen["cases"][identity] = row
    write_new(target, frozen)
    return {"status": frozen["status"], "report": str(target)}


def snapshot_entry(root, args):
    workspace, evidence, report, _ = entry_paths(root, args)
    freeze_file = evidence / "freeze.json" if getattr(args, "round", None) else report / "freeze.json"
    if args.stage == "before" and freeze_file.exists():
        raise ValueError("Before evidence is immutable after freeze")
    command = [sys.executable, "-B", str(HERE / "acceptance/collect.py"), str(workspace / "library"), str(evidence / args.stage), "--workspace-root", str(workspace)]
    if args.stage == "after":
        command += ["--before", str(evidence / "before")]
    run, _ = paths(root, args.run)
    result = subprocess.run(command, cwd=HERE.parent, env=lab.run_environment(root, run),
                            capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise ValueError("Read-only snapshot failed: " + result.stderr[-1800:])
    return json.loads(result.stdout)


def snapshot(root, args):
    if getattr(args, "round", None) and not args.case:
        raise ValueError("--round requires a specific --case and --entry")
    if bool(args.case) != bool(args.entry):
        raise ValueError("Use both --case and --entry, or neither to collect the whole selection")
    if args.case:
        return snapshot_entry(root, args)
    _, _, manifest = load_run(root, args.run)
    rows = []
    for identity, case in manifest["cases"].items():
        for entry in case["entries"]:
            selected = argparse.Namespace(run=args.run, case=identity, entry=entry, stage=args.stage)
            rows.append(snapshot_entry(root, selected))
    return {"snapshots": rows}


def audit(root, args):
    from mechanical import audit_entry
    _, evidence, report, _ = entry_paths(root, args)
    return audit_entry(evidence, read(report / "cases" / args.case / "oracle.json"))


def review(root, args):
    _, report, manifest = load_run(root, args.run)
    repeating = bool(getattr(args, "round", None))
    if repeating:
        _, evidence, _, case = entry_paths(root, args)
        selected = {args.case: {**case, "entries": [args.entry]}}
        target = evidence / "quality-review.json"
    else:
        if getattr(args, "case", None) or getattr(args, "entry", None):
            raise ValueError("--case/--entry on review require --round")
        selected, target = manifest["cases"], report / "quality-review.json"
    rows = []
    for identity, case in selected.items():
        for entry in case["entries"]:
            rows.append({"case": identity, "entry": entry, "round": getattr(args, "round", None), "reviewer": "", "executionLevel": "NOT_RUN",
                         "firstDraftFindings": [], "p4Findings": [], "naturalRevisions": None,
                         "dimensions": {key: {"status": "NOT_RUN", "evidence": [], "notes": ""} for key in DIMENSIONS},
                         "humanInterventions": [], "unverified": []})
    write_new(target, {"schemaVersion": 1, "suite": "quality", "cases": rows})
    return {"status": "REVIEW_TEMPLATE_NOT_RUN", "path": str(target)}


def summary(report, manifest, at):
    review_file = report / "quality-review.json"
    quality = read(review_file) if review_file.is_file() else {"cases": []}
    for file in report.glob("cases/*/entries/*/rounds/*/quality-review.json"):
        quality["cases"].extend(read(file)["cases"])
    indexed = {(row["case"], row["entry"], row.get("round")): row for row in quality["cases"]}
    expected = {(identity, entry, None) for identity, case in manifest["cases"].items() for entry in case["entries"]}
    for file in report.glob("cases/*/entries/*/rounds/*/freeze.json"):
        parts = file.relative_to(report).parts
        expected.add((parts[1], parts[3], parts[5]))
    if set(indexed) - expected or len(indexed) != len(quality["cases"]):
        raise ValueError("Unexpected or duplicated review case/entry")
    counts = {key: {status: 0 for status in sorted(STATUSES)} for key in DIMENSIONS}
    assessments = []
    for identity, entry, round_id in sorted(expected, key=lambda item: (item[0], item[1], item[2] or "")):
        row = indexed.get((identity, entry, round_id))
        evidence = report / "cases" / identity / "entries" / entry
        if round_id:
            evidence = evidence / "rounds" / round_id
        if row and any(row["dimensions"][key]["status"] == "PASS" for key in DIMENSIONS):
            final_file = evidence / "observer/final.json"
            native_file = evidence / "native/provenance.json"
            frozen_file = evidence / "freeze.json" if round_id else report / "freeze.json"
            native = read(native_file) if native_file.is_file() else {}
            if (not frozen_file.is_file() or not final_file.is_file()
                    or not read(final_file).get("observation", {}).get("terminalNoActivity")
                    or not native.get("provenanceVerified")):
                raise ValueError("PASS requires frozen inputs, actual terminal host observation and native model provenance")
            if native.get("expectedAdapter") == "dsh-cli":
                latest_file = evidence / "observer/latest.json"
                lab.no_links(latest_file)
                observed_digest = native.get("observationSha256")
                if (not latest_file.is_file() or observed_digest != lab.digest(final_file)
                        or observed_digest != lab.digest(latest_file)):
                    raise ValueError("DSH provenance must match the latest and final observations; refresh watch and native")
        for key in DIMENSIONS:
            item = row["dimensions"][key] if row else {"status": "NOT_RUN", "evidence": []}
            if item["status"] not in STATUSES:
                raise ValueError("Invalid review status")
            if item["status"] == "PASS":
                if not row.get("reviewer") or not item.get("evidence") or not (evidence / "after/snapshot.json").is_file():
                    raise ValueError("PASS requires a named independent reviewer, evidence and after snapshot")
                for reference in item["evidence"]:
                    path = Path(reference)
                    path = path if path.is_absolute() else report / path
                    lab.no_links(path)
                    if not path.is_file():
                        raise ValueError("Missing review evidence: " + str(path))
            counts[key][item["status"]] += 1
        assessments.append({"case": identity, "entry": entry, "round": round_id,
                            "reviewer": row.get("reviewer", "") if row else "",
                            "dimensions": row["dimensions"] if row else {key: {"status": "NOT_RUN", "evidence": []} for key in DIMENSIONS},
                            "evidenceRoot": str(evidence), "reviewProvided": row is not None})
    stability_file = report / "stability-review.json"
    stability = read(stability_file) if stability_file.is_file() else None
    if stability:
        for row in stability["cases"].values():
            if row.get("status") not in STATUSES or (row.get("status") == "PASS" and not row.get("evidence")):
                raise ValueError("Stability PASS also requires actual evidence")
    return {"schemaVersion": 1, "at": at, "suite": manifest["suite"], "qualityDimensionCounts": counts,
            "runId": manifest["runId"], "manifestSha256": lab.digest(report / "acceptance.json"),
            "qualityEntries": len(expected), "qualityCases": assessments, "stability": stability,
            "note": "No combined green verdict: independent quality and stability results; NOT_RUN/EXEMPT are not PASS"}


def report_run(root, args):
    _, report, manifest = load_run(root, args.run)
    result = summary(report, manifest, now())
    target = report / "summaries" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    write_new(target, result)
    receipt = report / "last-summary.json"
    lab.no_links(receipt)
    lab.json_write(receipt, {"summary": target.name, "sha256": lab.digest(target)})
    return {"summary": str(target), **result}


def saved_summary(run, report, manifest):
    receipt = report / "last-summary.json"
    if not receipt.is_file():
        raise ValueError("Generate this run's report first or explicitly abandon with --reason")
    expected = read(receipt)
    lab.no_links(report / "summaries")
    latest = max((report / "summaries").glob("*.json"), default=None)
    if latest is None or not isinstance(expected, dict) or expected.get("summary") != latest.name:
        raise ValueError("Missing or mismatched acceptance report")
    saved = read(latest)
    if (not isinstance(saved, dict) or lab.digest(latest) != expected.get("sha256")
            or saved != summary(report, manifest, saved.get("at"))):
        raise ValueError("Acceptance report changed or stale; regenerate before cleanup")
    # A failed review can contain the only evidence of a defect. Check all statuses and rounds.
    scores = [score for case in saved["qualityCases"] for score in case["dimensions"].values()]
    if saved["stability"]:
        scores.extend(saved["stability"]["cases"].values())
    disposable = run.resolve()
    for score in scores:
        references = score.get("evidence", [])
        if isinstance(references, str):
            references = [references]
        if not isinstance(references, list) or not all(isinstance(ref, str) for ref in references):
            raise ValueError("Expected a list of review evidence paths")
        for reference in references:
            if (report / reference).resolve().is_relative_to(disposable):
                raise ValueError("Review evidence would be removed; archive it in the report, update the review and regenerate")
    return latest


def failed_query(latest):
    # Queries have no workflow state. A timeout or a single successful poll does not establish failure.
    workflow = latest.get("workflow")
    invocations = latest.get("invocations")
    if (latest.get("entry") != "query" or not isinstance(workflow, dict)
            or "workflowRuntime" not in workflow or workflow["workflowRuntime"] is not None
            or not isinstance(invocations, list) or not invocations):
        return False
    failed = False
    for item in invocations:
        if not isinstance(item, dict) or (item.get("convId") or item.get("conversationId")) != latest.get("conversationId"):
            return False
        if item.get("status") in {"failed", "interrupted", "cancelled", "canceled"}:
            failed = True
        elif item.get("status") != "succeeded":
            return False
    return failed


def check_observers(run, report, evidence):
    abandoning = evidence is None
    for pattern in ("cases/*/entries/*/observer", "cases/*/entries/*/rounds/*/observer"):
        for directory in report.glob(pattern):
            lab.no_links(directory)
            launch = read(directory / "launch.json")
            entry = directory.relative_to(report).parts[:4]
            library = run / "work" / Path(*entry) / "workspace/library"
            if not isinstance(launch, dict) or launch.get("knowledgeRoot") != str(library):
                raise ValueError("OpenFlow launch uses another workspace")
            current = directory / "latest.json"
            if (abandoning and not current.exists() and launch.get("dispatchAttempted") is False
                    and launch.get("dispatched") is False and not launch.get("normalPromptObserved")):
                continue
            if not current.is_file():
                raise ValueError("Missing OpenFlow observation; verify and refresh before cleanup")
            latest = read(current)
            if evidence and current.stat().st_mtime_ns > evidence.stat().st_mtime_ns:
                raise ValueError("OpenFlow observation is newer than the report; regenerate before cleanup")
            if not isinstance(latest, dict) or not isinstance(latest.get("observation"), dict):
                raise ValueError("Invalid OpenFlow observation")
            state = latest["observation"]
            cancelled = abandoning and state.get("flowState") in {"cancelled", "canceled", "failed", "stopped"}
            if abandoning and entry[3] == "query":
                cancelled = failed_query(latest)
            if (not launch.get("conversationId") or latest.get("conversationId") != launch["conversationId"]
                    or latest.get("knowledgeRoot") != str(library)
                    or state.get("active") != 0 or state.get("unanswered") != 0
                    or (state.get("terminalNoActivity") is not True and not cancelled)):
                raise ValueError("OpenFlow activity or missing terminal observation; refresh before cleanup")


def finish(root, args):
    if args.reason is not None and not args.reason.strip():
        raise ValueError("An explicit reason is required to abandon a run")
    run, report, manifest = load_run(root, args.run, abandoning=bool(args.reason))
    evidence = None if args.reason else saved_summary(run, report, manifest)
    check_observers(run, report, evidence)
    return lab.finish_session(root, args.run, token=args.token, purpose="workflow-acceptance",
                              stopped=args.stopped, apply=args.apply, reason=args.reason, evidence=evidence,
                              release_pin=args.release_pin)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", help="Absolute lab root, or FACTUM_TEST_ROOT; defaults to .lab in the main checkout")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("--suite", choices=["stability", "quality", "all"], default="all")
    preparing = commands.add_parser("prepare")
    preparing.add_argument("--suite", choices=["stability", "quality", "all"], default="quality")
    preparing.add_argument("--run", required=True)
    preparing.add_argument("--cases", nargs="+")
    preparing.add_argument("--base-url")
    preparing.add_argument("--runtime-home")
    preparing.add_argument("--expected-adapter", choices=("dsh-cli", "codex-cli"), default="dsh-cli")
    preparing.add_argument("--expected-model")
    preparing.add_argument("--expected-cli-version")
    finishing = commands.add_parser("finish", allow_abbrev=False,
                                    help="Preview cleanup of this session's stopped acceptance run")
    finishing.add_argument("--run", required=True)
    finishing.add_argument("--token", default=os.environ.get("FACTUM_RUN_TOKEN"), help="Prefer FACTUM_RUN_TOKEN")
    finishing.add_argument("--stopped", action="store_true", help="Confirm hosts, bindings and processes are detached")
    finishing.add_argument("--release-pin", action="store_true", help="Release only the initial pin on apply")
    finishing.add_argument("--reason", help="Explicitly abandon the run without a final report")
    finishing.add_argument("--apply", action="store_true", help="Apply cleanup instead of previewing it")
    for name in ("freeze", "review", "report"):
        command = commands.add_parser(name)
        command.add_argument("--run", required=True)
        if name != "report":
            command.add_argument("--case")
            command.add_argument("--entry", choices=["direct", "l2", "query"])
            command.add_argument("--round")
    collecting = commands.add_parser("snapshot")
    collecting.add_argument("--run", required=True)
    collecting.add_argument("--case")
    collecting.add_argument("--entry", choices=["direct", "l2", "query"])
    collecting.add_argument("--stage", choices=["before", "after"], required=True)
    collecting.add_argument("--round")
    auditing = commands.add_parser("audit")
    auditing.add_argument("--run", required=True)
    auditing.add_argument("--case", required=True)
    auditing.add_argument("--entry", choices=["direct", "l2", "query"], required=True)
    auditing.add_argument("--round")
    args = parser.parse_args(argv)
    if args.command == "list":
        from quality_fixture import CASE_IDS
        return {"stability": STABILITY_IDS if args.suite != "quality" else [],
                "quality": list(CASE_IDS) if args.suite != "stability" else [],
                "guides": GUIDES}
    root = lab.root_path(args.root)
    if args.command == "prepare":
        return prepare(root, args)
    _, report = paths(root, args.run)
    # The report survives finish. Locking here also prevents racing commands from recreating the run.
    with lab.registry_lock(report):
        if args.command in {"finish", "report"} and any(report.glob(".openflow-*.lock")):
            raise ValueError("An OpenFlow driver is active; check its lock before continuing")
        return {"freeze": freeze, "snapshot": snapshot, "audit": audit, "review": review,
                "report": report_run, "finish": finish}[args.command](root, args)


if __name__ == "__main__":
    try:
        result = main()
        print(json.dumps(result, ensure_ascii=False))
        if result.get("status") == "PREPARATION_FAILED":
            raise SystemExit(2)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2)
