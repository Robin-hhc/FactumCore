"""Offline wall-time analysis of the isolated Windows -> SSH MCP -> Linux trace.

No requests, SSH execution, source mutation or model calls are performed.
Nested MCP/pool/client spans are reported independently, never added to their
enclosing ssh_exec/SFTP spans. Top-level budgets are a clipped interval union.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import median


PREFIX = "perf-ssh-20261201"
KINDS = ("http", "ssh", "mcp", "transfer", "pool", "client", "smb-fs", "local-cli")


def number(value, default=0.0):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (ValueError, TypeError):
        return default


def rounded(value):
    return round(number(value), 3)


def read_jsonl(filename):
    if not filename.is_file():
        return [], {"exists": False, "records": 0, "invalidLinesIgnored": 0, "lastLineTerminated": None}
    raw = filename.read_bytes()
    rows, invalid = [], 0
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if isinstance(row, dict):
                rows.append(row)
            else:
                invalid += 1
        except (ValueError, UnicodeDecodeError):
            invalid += 1
    return rows, {"exists": True, "records": len(rows), "invalidLinesIgnored": invalid,
                  "lastLineTerminated": not raw or raw.endswith(b"\n"), "snapshotBytes": len(raw)}


def interval(row, begin, end):
    start = number(row.get("startedAtMs"), -1)
    finish = start + max(0, number(row.get("durationMs")))
    start, finish = max(start, begin), min(finish, end)
    return (start, finish) if finish > start else None


def merge(intervals):
    merged = []
    for begin, end in sorted(intervals):
        if not merged or begin > merged[-1][1]:
            merged.append([begin, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)
    return merged


def union_ms(intervals):
    return sum(end - begin for begin, end in merge(intervals))


def concurrency(intervals):
    events = defaultdict(int)
    for begin, end in intervals:
        events[begin] += 1
        events[end] -= 1
    active, last, maximum, serial, parallel = 0, None, 0, 0.0, 0.0
    for at in sorted(events):
        if last is not None:
            if active == 1:
                serial += at - last
            elif active > 1:
                parallel += at - last
        active += events[at]
        maximum = max(maximum, active)
        last = at
    return maximum, serial, parallel


def summarize_spans(rows, begin, end):
    clipped = [(value, row) for row in rows if (value := interval(row, begin, end))]
    intervals = [value for value, _ in clipped]
    maximum, serial, parallel = concurrency(intervals)
    return {"count": len(rows), "clippedCount": len(clipped),
            "sumMs": rounded(sum(stop - start for start, stop in intervals)),
            "unionMs": rounded(union_ms(intervals)), "serialWallMs": rounded(serial),
            "parallelWallMs": rounded(parallel), "maxConcurrency": maximum,
            "overlapDuplicationMs": rounded(sum(stop - start for start, stop in intervals) - union_ms(intervals))}, clipped


def smb_groups(clipped, http_begin):
    groups = []
    for begin, end in merge([value for value, _ in clipped]):
        members = [(value, row) for value, row in clipped if value[0] < end and value[1] > begin]
        group_intervals = [value for value, _ in members]
        maximum, serial, parallel = concurrency(group_intervals)
        groups.append({"startOffsetMs": rounded(begin - http_begin), "endOffsetMs": rounded(end - http_begin),
                       "wallMs": rounded(end - begin), "sumCallMs": rounded(sum(y - x for x, y in group_intervals)),
                       "maxConcurrency": maximum, "serialWallMs": rounded(serial), "parallelWallMs": rounded(parallel),
                       "operations": dict(Counter(row.get("operation", "unknown") for _, row in members)),
                       "pathKinds": dict(Counter(row.get("pathKind", "unknown") for _, row in members))})
    return groups


def top_level_partition(categories, begin, end):
    categories = {name: merge(values) for name, values in categories.items()}
    points = sorted({begin, end, *(at for values in categories.values() for span in values for at in span)})
    exclusive = {name: 0.0 for name in categories}
    shared, uncovered = 0.0, 0.0
    for start, stop in zip(points, points[1:]):
        active = [name for name, values in categories.items() if any(x < stop and y > start for x, y in values)]
        if not active:
            uncovered += stop - start
        elif len(active) == 1:
            exclusive[active[0]] += stop - start
        else:
            shared += stop - start
    return {"exclusiveMs": {name: rounded(value) for name, value in exclusive.items()},
            "overlappingCategoriesMs": rounded(shared), "uncoveredMs": rounded(uncovered),
            "observedUnionMs": rounded((end - begin) - uncovered),
            "reconciliationMs": rounded(sum(exclusive.values()) + shared + uncovered),
            "note": "Exclusive categories + overlapping categories + uncovered reconcile to HTTP wall time. Nested MCP/pool/client times are NOT added."}


def probe_path(name):
    if name == "binding-configuration":
        return "/api/knowledge/binding/configuration"
    if name.startswith("source-preview-"):
        return "/api/knowledge/source"
    if name == "raw-preview":
        return "/api/knowledge/raw"
    if name.startswith("refresh-"):
        return "/api/knowledge/refresh"
    return "/api/knowledge/operation"


def correlate_probe(probe_rows, http_rows):
    """Ordered localhost probe association, not a claimed cross-process ID."""
    start = -math.inf
    environment = next((row for row in probe_rows if row.get("kind") == "environment"), {})
    if environment.get("at"):
        try:
            start = datetime.fromisoformat(environment["at"].replace("Z", "+00:00")).timestamp() * 1000 - 100
        except ValueError:
            pass
    matched, unmatched = {}, []
    cursor = -1
    for probe in (row for row in probe_rows if row.get("kind") == "measurement"):
        candidates = []
        for index, request in enumerate(http_rows):
            if index <= cursor or number(request.get("startedAtEpochMs")) < start:
                continue
            if request.get("path") != probe_path(probe.get("name", "")) or request.get("method") != probe.get("method"):
                continue
            if request.get("statusCode") != probe.get("httpStatus") or request.get("bytes") != probe.get("bytes"):
                continue
            if abs(number(request.get("durationMs")) - number(probe.get("durationMs"))) > max(100, number(probe.get("durationMs")) * 0.05):
                continue
            candidates.append((index, request))
        if candidates:
            index, request = candidates[0]
            cursor = index
            matched[request["id"]] = {key: probe.get(key) for key in ("group", "name", "durationMs", "ok", "businessStatus", "phase")}
            matched[request["id"]]["association"] = "ordered method/path/status/bytes/duration-compatible; no shared probe request ID"
        else:
            unmatched.append({"group": probe.get("group"), "name": probe.get("name")})
    return matched, unmatched


def analyze_request(request, associated, probe):
    begin = number(request.get("startedAtMs"))
    end = begin + number(request.get("durationMs"))
    smb, smb_clipped = summarize_spans(associated["smb-fs"], begin, end)
    ssh, ssh_clipped = summarize_spans(associated["ssh"], begin, end)
    transfer, transfer_clipped = summarize_spans(associated["transfer"], begin, end)
    mcp, _ = summarize_spans(associated["mcp"], begin, end)
    pools = associated["pool"]
    pid_rows = associated["ssh"] + associated["mcp"] + associated["transfer"] + associated["client"]
    result = {key: request.get(key) for key in ("id", "method", "path", "statusCode", "bytes", "startedAtMs", "startedAtEpochMs", "completion")}
    result["totalMs"] = rounded(request.get("durationMs"))
    result["probe"] = probe
    smb["operations"] = dict(Counter(row.get("operation", "unknown") for row in associated["smb-fs"]))
    smb["groups"] = smb_groups(smb_clipped, begin)
    ssh["commandKinds"] = dict(Counter(row.get("commandKind", "unknown") for row in associated["ssh"]))
    ssh["calls"] = [{"sshOperationId": row.get("sshOperationId"), "commandKind": row.get("commandKind"),
                     "startOffsetMs": rounded(number(row.get("startedAtMs")) - begin), "durationMs": rounded(row.get("durationMs")),
                     "exitCode": row.get("exitCode"), "ok": row.get("ok"), "mcpPid": row.get("mcpPid")}
                    for row in associated["ssh"]]
    mcp["tools"] = dict(Counter(row.get("tool", "unknown") for row in associated["mcp"]))
    mcp["connections"] = dict(Counter(row.get("connectionName", "unknown") for row in associated["mcp"]))
    mcp["errors"] = sum(row.get("ok") is False or row.get("isError") is True for row in associated["mcp"])
    transfer["payloadBytes"] = sum(number(row.get("bytes")) for row in associated["transfer"])
    transfer["calls"] = [{"sshOperationId": row.get("sshOperationId"), "tool": row.get("tool"), "bytes": row.get("bytes"),
                          "durationMs": rounded(row.get("durationMs")), "startOffsetMs": rounded(number(row.get("startedAtMs")) - begin),
                          "payloadKiBPerSecond": rounded(number(row.get("bytes")) / max(number(row.get("durationMs")) / 1000, 0.000001) / 1024),
                          "ok": row.get("ok"), "mcpPid": row.get("mcpPid")}
                         for row in associated["transfer"]]
    result.update(smb=smb, ssh=ssh, mcp=mcp, sftp=transfer,
                  pool={"count": len(pools), "waitIncludingEnsureSumMs": rounded(sum(number(row.get("waitIncludingEnsureMs")) for row in pools)),
                        "waitIncludingEnsureMaxMs": rounded(max((number(row.get("waitIncludingEnsureMs")) for row in pools), default=0)),
                        "maxActiveAtStart": max((row.get("activeAtStart", 0) for row in pools), default=0),
                        "maxQueuedAtStart": max((row.get("queuedAtStart", 0) for row in pools), default=0)},
                  clients={"ensureCalls": len(associated["client"]), "notAlreadyReadyCount": sum(not row.get("wasReady") for row in associated["client"])},
                  mcpPids=sorted({row["mcpPid"] for row in pid_rows if isinstance(row.get("mcpPid"), int)}),
                  generations=sorted({row["generation"] for row in pid_rows if isinstance(row.get("generation"), int)}),
                  localCliCount=len(associated["local-cli"]),
                  wallBudget=top_level_partition({"smb": [value for value, _ in smb_clipped],
                                                  "sshExec": [value for value, _ in ssh_clipped],
                                                  "sftp": [value for value, _ in transfer_clipped]}, begin, end))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, default=Path("E:/FactumCore-Test/reports/openflow-perf-ssh-20261201"))
    parser.add_argument("--trace-dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--api-only", action="store_true")
    args = parser.parse_args()
    trace_dir = args.trace_dir or args.report_dir / "trace"
    output = args.output or args.report_dir / "trace-analysis.json"
    observer = json.loads((trace_dir / f"{PREFIX}-observer.json").read_text(encoding="utf-8-sig"))
    streams, source_state = {}, {}
    for kind in KINDS:
        streams[kind], source_state[kind] = read_jsonl(trace_dir / f"{PREFIX}-{kind}.jsonl")
    http_rows = sorted(streams["http"], key=lambda row: number(row.get("startedAtMs")))
    probe_rows, probe_state = read_jsonl(args.report_dir / "http-baseline.jsonl")
    labels, unmatched = correlate_probe(probe_rows, http_rows)
    indexed = {kind: defaultdict(list) for kind in KINDS if kind != "http"}
    for kind, buckets in indexed.items():
        for row in streams[kind]:
            if row.get("httpId") is not None:
                buckets[row["httpId"]].append(row)
    requests = []
    for request in http_rows:
        if args.api_only and not str(request.get("path", "")).startswith("/api/"):
            continue
        associated = {kind: buckets[request["id"]] for kind, buckets in indexed.items()}
        requests.append(analyze_request(request, associated, labels.get(request["id"])))
    operations = defaultdict(list)
    for request in requests:
        if request["path"].startswith("/api/knowledge/"):
            name = request["probe"]["name"] if request["probe"] else request["path"] + ":" + ",".join(sorted(request["ssh"]["commandKinds"]))
            operations[name].append(request)
    aggregates = []
    for name, rows in sorted(operations.items()):
        middle = median(row["totalMs"] for row in rows)
        representative = min(rows, key=lambda row: abs(row["totalMs"] - middle))
        cache_modes = Counter("revision-probe" if row["ssh"]["commandKinds"] == {"published-revision-probe": 1}
                              else "cli-read" if "knowledge read" in row["ssh"]["commandKinds"] else "other"
                              for row in rows)
        aggregates.append({"name": name, "n": len(rows), "httpIds": [row["id"] for row in rows],
                           "medianTotalMs": rounded(middle),
                           "maxTotalMs": rounded(max(row["totalMs"] for row in rows)),
                           "medianSmbUnionMs": rounded(median(row["smb"]["unionMs"] for row in rows)),
                           "medianSshUnionMs": rounded(median(row["ssh"]["unionMs"] for row in rows)),
                           "medianSftpUnionMs": rounded(median(row["sftp"]["unionMs"] for row in rows)),
                           "sshCount": sum(row["ssh"]["count"] for row in rows), "mcpCount": sum(row["mcp"]["count"] for row in rows),
                           "sftpPayloadBytes": sum(row["sftp"]["payloadBytes"] for row in rows),
                           "maxWaitIncludingEnsureMs": rounded(max(row["pool"]["waitIncludingEnsureMaxMs"] for row in rows)),
                           "mcpPids": sorted({pid for row in rows for pid in row["mcpPids"]}),
                           "localCliCount": sum(row["localCliCount"] for row in rows),
                           "cacheModes": dict(cache_modes),
                           "mixedCacheCondition": cache_modes["revision-probe"] > 0 and cache_modes["cli-read"] > 0,
                           "representativeMedianRequest": {"id": representative["id"], "totalMs": representative["totalMs"],
                                                           "wallBudget": representative["wallBudget"],
                                                           "sshCommandKinds": representative["ssh"]["commandKinds"],
                                                           "smbCallCount": representative["smb"]["count"],
                                                           "mcpCalls": representative["mcp"]["tools"],
                                                           "sftpCalls": representative["sftp"]["calls"]},
                           "note": "Per-column medians are independent descriptive statistics; do not sum them to reconstruct the median request."})
    summary_path = trace_dir / f"{PREFIX}-summary.json"
    final_summary = json.loads(summary_path.read_text(encoding="utf-8-sig")) if summary_path.exists() else None
    report = {"generatedAt": datetime.now().astimezone().isoformat(), "units": "milliseconds and response/payload bytes",
              "traceDirectory": str(trace_dir.resolve()), "observer": observer, "sourceSnapshot": source_state,
              "httpProbeSnapshot": probe_state, "probeComplete": any(row.get("kind") == "complete" for row in probe_rows),
              "unmatchedProbeSamples": unmatched, "matchedProbeSamples": len(labels), "finalProcessSummary": final_summary,
              "localCliObservedStarts": len(streams["local-cli"]),
              "observedMcpPids": sorted({row["mcpPid"] for row in streams["mcp"] if isinstance(row.get("mcpPid"), int)}),
              "captureLimitPossiblyReached": any(len(rows) >= observer.get("maxRecordsPerStream", 20000) for rows in streams.values()),
              "requestCount": len(requests), "operations": aggregates, "requests": requests,
              "limits": ["Read-only snapshot while host may still be running; incomplete last lines ignored and counted.",
                         "HTTP-to-SSH/MCP/SMB uses recorded httpId. Probe names are separately associated by order and compatible response metadata, not a shared request ID.",
                         "Nested SSH, MCP, pool and client spans overlap; they must not be added.",
                         "ssh_exec includes helper/remote command/transport, not isolated remote CLI CPU time.",
                         "SMB coverage is selected fs.promises methods, not a complete SMB packet trace.",
                         "SFTP payload throughput excludes network protocol bytes and is a per-transfer observation, not network link capacity.",
                         "Observed local CLI count is for this snapshot; check final process summary after normal shutdown for final localCliZero."]}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output.resolve()), "requests": len(requests), "matchedProbeSamples": len(labels),
                      "unmatchedProbeSamples": len(unmatched), "probeComplete": report["probeComplete"],
                      "localCliObservedStarts": report["localCliObservedStarts"], "mcpPids": report["observedMcpPids"]}))


if __name__ == "__main__":
    main()
