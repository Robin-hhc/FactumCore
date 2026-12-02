#!/usr/bin/env python3
"""Verify this small evidence bundle and recompute its numeric summaries offline."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import statistics


ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8-sig"))


def distribution(values):
    if not values:
        return {"n": 0}
    return {"n": len(values), "min": min(values), "median": statistics.median(values), "max": max(values)}


def trace_windows():
    metadata = read("latest-trace-windows.json")
    result = {"method": metadata["method"], "byteSemantics": metadata["byteSemantics"], "windows": {}}
    streams = ("http", "ssh", "mcp", "pool", "client", "smb-fs", "transfer", "local-cli")
    for window in metadata["windows"]:
        with gzip.open(ROOT / window["archive"], "rt", encoding="utf-8") as source:
            rows = [json.loads(line) for line in source if line.strip()]
        start, end = window["startEpochMs"], window["startEpochMs"] + window["durationMs"]
        for row in rows:
            begin = row["startedAtEpochMs"]
            finish = begin + row["durationMs"]
            expected = "starts_in_window" if start <= begin < end else "carry_in" if begin < start < finish else None
            if expected is None or row["cohort"] != expected:
                raise ValueError("Trace row lies outside declared window/cohort")
        cohorts = {}
        for cohort in ("starts_in_window", "carry_in"):
            selected = [row for row in rows if row["cohort"] == cohort]
            summary = {}
            for stream in streams:
                group = [row for row in selected if row["stream"] == stream]
                entry = {"count": len(group), "completedAfterWindowEnd": sum(row["startedAtEpochMs"] + row["durationMs"] >= end for row in group),
                         "failedRecords": sum(row.get("ok") is False for row in group)}
                if stream == "http":
                    entry["failedRecords"] = sum(row["statusCode"] >= 400 for row in group)
                    entry.update(bodyBytes=sum(row.get("bytes", 0) or 0 for row in group),
                                 statusCounts=dict(Counter(str(row["statusCode"]) for row in group)),
                                 routeClassCounts=dict(Counter(row["routeClass"] for row in group)))
                    entry["routeClassBodyBytes"] = dict(Counter({kind: sum(row.get("bytes", 0) or 0 for row in group if row["routeClass"] == kind)
                                                               for kind in {row["routeClass"] for row in group}}))
                    knowledge = [row for row in group if row["routeClass"].startswith("knowledge-")]
                    background = [row for row in group if not row["routeClass"].startswith("knowledge-")]
                    entry["knowledgeOnly"] = {"count": len(knowledge), "bodyBytes": sum(row.get("bytes", 0) or 0 for row in knowledge),
                                               "statusCounts": dict(Counter(str(row["statusCode"]) for row in knowledge)),
                                               "methodAndOperationCounts": dict(Counter(row["method"] + " " + row.get("operationLabel", row["routeClass"]) for row in knowledge))}
                    entry["otherHostActivity"] = {"count": len(background), "bodyBytes": sum(row.get("bytes", 0) or 0 for row in background),
                                                  "statusCounts": dict(Counter(str(row["statusCode"]) for row in background)),
                                                  "note": "App/plugin polling and assets; do not attribute this envelope to card-cache work"}
                if stream in ("ssh", "mcp", "pool", "client"):
                    entry["commandKindCounts"] = dict(Counter(row.get("commandKind", "uncorrelated") for row in group))
                if stream == "ssh":
                    entry.update(stdoutBytes=sum(row.get("stdoutBytes", 0) or 0 for row in group),
                                 stderrBytes=sum(row.get("stderrBytes", 0) or 0 for row in group))
                if stream == "mcp":
                    entry["resultTextBytes"] = sum(row.get("resultBytes", 0) or 0 for row in group)
                if stream == "client":
                    entry["ensureCallsWithExistingClient"] = sum(row.get("wasReady") is True for row in group)
                    entry["uniqueObservedMcpProcesses"] = len({row["mcpProcessOrdinal"] for row in group if row.get("mcpProcessOrdinal")})
                if stream == "smb-fs":
                    entry["operationCounts"] = dict(Counter(row["operation"] for row in group))
                    entry["failedOperationAndErrorCodeCounts"] = dict(Counter(row["operation"] + " " + row.get("errorCode", "unknown")
                                                                             for row in group if row.get("ok") is False))
                if stream == "transfer":
                    entry["payloadBytes"] = sum(row.get("bytes", 0) or 0 for row in group)
                summary[stream] = entry
            cohorts[cohort] = summary
        result["windows"][window["side"]] = {"startEpochMs": start, "durationMs": window["durationMs"],
                                              "missingLogStreams": window["missingLogStreams"], "cohorts": cohorts}
    return result


def verify():
    manifest = read("manifest.json")
    for entry in manifest["artifacts"]:
        relative = Path(entry["path"])
        target = (ROOT / relative).resolve()
        if relative.is_absolute() or ROOT not in target.parents:
            raise ValueError("Artifact escapes bundle: " + entry["path"])
        content = target.read_bytes()
        if len(content) != entry["bytes"] or hashlib.sha256(content).hexdigest() != entry["sha256"]:
            raise ValueError("Artifact checksum mismatch: " + entry["path"])
        if entry.get("transform") == "verbatim" and entry["sourceSha256"] != entry["sha256"]:
            raise ValueError("Verbatim source mismatch: " + entry["path"])
    return manifest


def rebuild():
    manifest = verify()
    initial = read("initial-ui-samples.json")
    ui = {"stage": "initial_only_not_latest", "units": initial["units"],
          "population": "15 observations per side, five rounds; descriptive min/median/max only"}
    for side in ("baseline", "candidate"):
        sample = initial[side]
        if len(sample["domReadyMs"]) != sample["rounds"] * len(sample["cardSequence"]):
            raise ValueError("Initial sample count mismatch: " + side)
        ui[side] = {"domReadyMs": distribution(sample["domReadyMs"]),
                    "paintOpportunityMs": distribution(sample["paintOpportunityMs"]),
                    "readRequests": sample["readRequests"],
                    "clickReadRequests": sample["clickReadRequests"],
                    "observerErrors": sample["observerErrors"]}
    tests = []
    for run in read("mechanism-results.json")["runs"]:
        counts = Counter()
        for suite in run["suites"]:
            counts.update(suite["assertions"])
        expected = run["totals"]
        if len(run["suites"]) != expected["suites"] or counts["passed"] != expected["passed"] or counts["pending"] != expected["skipped"] or counts["failed"] != expected["failed"]:
            raise ValueError("Mechanism assertion totals mismatch: " + run["stage"])
        tests.append({"stage": run["stage"], "scope": run["scope"], "suiteCount": len(run["suites"]),
                      "assertions": dict(counts), "success": run["success"]})
    api = read("initial-api-smoke.json")
    fixture = read("safety-fixture-summary.json")
    for library in fixture["libraries"]:
        ids = [item["id"] for item in library["cards"]]
        if len(ids) != len(set(ids)) or len(ids) != library["counts"]["cards"]:
            raise ValueError("Safety card ID count mismatch: " + library["id"])
    result = {"schemaVersion": 1, "bundlePhase": manifest["phase"], "verifiedArtifacts": len(manifest["artifacts"]),
              "initialUi": ui, "mechanismRuns": tests,
              "initialApi": {"stage": api["stage"], "scope": api["scope"], "calls": len(api["rows"]),
                             "httpStatusCounts": dict(Counter(str(row["status"]) for row in api["rows"])),
                             "allNoStore": all(row["noStore"] for row in api["rows"])},
              "latestUi": {"status": "pending_separate_final_host_measurement"}}
    latest = ROOT / "latest-ui-samples.json"
    if latest.exists():
        if "latest-ui-samples.json" not in {row["path"] for row in manifest["artifacts"]}:
            raise ValueError("Latest UI samples exist but are not pinned in manifest")
        samples = read(latest.name)
        if samples["baselineCommit"] != manifest["codeRefs"]["latestBaseline"] or samples["candidateCommit"] != manifest["codeRefs"]["latestCandidate"]:
            raise ValueError("Latest UI code refs do not match manifest")
        summary = {"status": "archived_core_ui_samples", "source": latest.name, "scope": samples["scope"],
                   "baselineCommit": samples["baselineCommit"], "candidateCommit": samples["candidateCommit"],
                   "units": samples["units"], "population": "15 observations per side, five rounds; descriptive min/median/max only"}
        for side in ("baseline", "candidate"):
            sample = samples[side]
            count = sample["rounds"] * len(sample["cardSequence"])
            if len(sample["domReadyMs"]) != count or len(sample["paintOpportunityMs"]) != count:
                raise ValueError("Latest sample count mismatch: " + side)
            reads = sample.get("totalCardReadRequestsAtSampling", sample.get("totalCardReadRequests"))
            summary[side] = {"domReadyMs": distribution(sample["domReadyMs"]),
                             "paintOpportunityMs": distribution(sample["paintOpportunityMs"]),
                             "totalCardReadRequestsAtSampling": reads, "clickReadRequests": sample["clickReadRequests"],
                             "initialPrefetchRequests": sample["initialPrefetchRequests"],
                             "quietWindowCaptured": "quietWindow" in sample}
            if "quietWindow" in sample:
                quiet = sample["quietWindow"]
                summary[side]["quietWindow"] = quiet
                if reads is not None and "cardReadRequests" in quiet:
                    summary[side]["additionalCardReadsAfterSampling"] = quiet["cardReadRequests"] - reads
        if "actualInflightClick" in samples:
            event = samples["actualInflightClick"]
            summary["actualInflightClick"] = {"clickedDuringRead": event["readStartedAtMs"] <= event["clickAtMs"] < event["readEndedAtMs"],
                                               "cardReadRequests": event["cardReadRequests"], "domReadyMs": event["domReadyMs"]}
        if "foregroundDuringBackground" in samples:
            event = samples["foregroundDuringBackground"]
            summary["foregroundDuringBackground"] = {"clickedDuringBackgroundRead": event["backgroundReadStartedAtMs"] <= event["clickAtMs"] < event["backgroundReadEndedAtMs"],
                                                        "foregroundBodyBeforeBackgroundReadEnd": event["clickAtMs"] + event["domReadyMs"] < event["backgroundReadEndedAtMs"],
                                                        "domReadyMs": event["domReadyMs"]}
        result["latestUi"] = summary
    if (ROOT / "latest-trace-windows.json").exists():
        result["latestTraceWindows"] = trace_windows()
    if (ROOT / "latest-api-ssh-reload.json").exists():
        reload = read("latest-api-ssh-reload.json")
        before, after = reload["result"]["before"], reload["result"]["after"]
        result["latestSshReloadApi"] = {"scope": reload["scope"], "calls": len(reload["rows"]),
                                        "allHttp200": all(row["status"] == 200 for row in reload["rows"]),
                                        "sameBinding": before["binding_tag"] == after["binding_tag"],
                                        "sameRevision": before["view_revision"] == after["view_revision"],
                                        "targetIdentityChanged": before["cache_identity"] != after["cache_identity"]}
    if (ROOT / "process-lifetime-counters.json").exists():
        counters = read("process-lifetime-counters.json")
        windows = read("latest-trace-windows.json")["windows"]
        proof = {}
        for window in windows:
            record = next((row for row in counters["records"] if row["tag"] == "reading-cache-final-" + window["side"] + "-v4"), None)
            if not record:
                proof[window["side"]] = {"status": "exit_summary_pending"}
                continue
            covered = record["startedAtEpochMs"] <= window["startEpochMs"] and record["endedAtEpochMs"] >= window["startEpochMs"] + window["durationMs"]
            proof[window["side"]] = {"status": "exit_summary_recorded", "coversPerformanceWindow": covered,
                                     "processLifetimeLocalCliStarts": record["localCliStarts"],
                                     "processLifetimeTransferCompletions": record["counters"]["transfer"]}
        result["processLifetimeZeroCounterEvidence"] = proof
    recovery = []
    for path in sorted(ROOT.glob("recovery-ui-*.json")):
        phase = read(path.name)
        row = {"source": path.name, "commit": phase["finalCommit"], "phase": phase["phase"],
               "scope": phase["scope"], "pending": phase.get("pending", [])}
        if "warmPathSmoke" in phase:
            row["warmPathSmokeMs"] = distribution(phase["warmPathSmoke"]["repeatMs"])
            row["firstBrowserReadMsExcludedFromWarmSamples"] = phase["warmPathSmoke"]["firstBrowserReadMs"]
        recovery.append(row)
    if recovery:
        result["recordedUiRecoveryPhases"] = recovery
    if (ROOT / "final-safety-ui.json").exists():
        safety = read("final-safety-ui.json")
        if safety.get("pending") or safety.get("status") != "completed_scoped_acceptance":
            raise ValueError("Final safety record still has pending scope")
        if safety["finalCommit"] != manifest["codeRefs"]["finalReleaseCandidate"]:
            raise ValueError("Final safety commit does not match release candidate")
        publication = safety["externalPublication"]
        delay = publication["firstMismatchUiEpochMs"] - publication["publishedEpochMs"]
        scroll = safety["narrowScroll"]
        scroll_difference = abs(scroll["restoredTop"] - scroll["savedTop"])
        if abs(delay - publication["discoveryDelayMs"]) > .01 or abs(scroll_difference - scroll["differenceCssPixels"]) > .001:
            raise ValueError("Safety publication/scroll arithmetic mismatch")
        result["finalScopedUiAcceptance"] = {"commit": safety["finalCommit"], "status": safety["status"],
                                             "scope": safety["scope"], "limits": safety["limits"],
                                             "publicationDiscoveryMs": delay, "narrowScrollDifferenceCssPixels": scroll_difference,
                                             "localReturnToAFromBMs": distribution(safety["localRegression"]["returnToAFromBMs"]),
                                             "scenarioCommits": {name: value["sourceCommit"] for name, value in safety.items()
                                                                 if isinstance(value, dict) and "sourceCommit" in value}}
    if (ROOT / "scoped-api-receipts.json").exists():
        receipts = read("scoped-api-receipts.json")["receipts"]
        result["scopedApiReceiptSummary"] = [{"source": item["source"], "action": item["receipt"]["action"],
                                              "rows": len(item["receipt"]["rows"]),
                                              "httpStatusCounts": dict(Counter(str(row["status"]) for row in item["receipt"]["rows"]))}
                                             for item in receipts]
    if (ROOT / "local-phase-split.json").exists():
        phases = read("local-phase-split.json")
        boundaries = phases["boundariesEpochMs"]
        counts = Counter()
        for row in phases["localCliCompletionRecords"]:
            begin = row["startedAtEpochMs"]
            name = "beforeLocalHelper" if begin < boundaries["localHelperStart"] else "duringLocalHelper" if begin < boundaries["localHelperEnd"] else "afterLocalHelperBeforeRestore" if begin < boundaries["restoreStart"] else "duringOrAfterRestore"
            counts[name] += 1
        if dict(counts) != {key: value for key, value in phases["expectedCounts"].items() if value}:
            raise ValueError("Local phase CLI start counts differ from shutdown receipt")
        result["localPhaseCliStartCounts"] = {key: counts[key] for key in phases["expectedCounts"]}
    if (ROOT / "shutdown-summary.json").exists():
        result["shutdown"] = read("shutdown-summary.json")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Write recomputed JSON here; defaults to stdout")
    args = parser.parse_args()
    payload = json.dumps(rebuild(), ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
