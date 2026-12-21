"""Linux stdio A/B probe for one installed MCP. Never registers or rebuilds a library."""
import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from threading import Event, Thread
from time import monotonic
from urllib.parse import quote

if __package__:
    from .operations import Stdio, checked_result, digest, isolated_environment
else:
    from operations import Stdio, checked_result, digest, isolated_environment


def statistics(values):
    return {"p50": round(median(values), 2), "p95": sorted(values)[math.ceil(.95 * len(values)) - 1]}


class Memory(Thread):
    """Sample only the MCP children started by this round and their descendants."""
    def __init__(self, pids):
        super().__init__(daemon=True)
        self.stop = Event()
        self.pids = set(pids)
        self.seen = set()
        self.peaks = {"mcp_rss_kib": 0, "tree_rss_kib": 0, "tree_processes": 0}

    def sample(self):
        queue, current = list(self.pids), {}
        while queue:
            pid = queue.pop()
            if pid in current:
                continue
            proc = Path("/proc") / str(pid)
            try:
                current[pid] = int((proc / "statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024
                for children in proc.glob("task/*/children"):
                    queue.extend(map(int, children.read_text().split()))
            except (FileNotFoundError, ProcessLookupError):
                continue
        self.seen.update(current)
        for key, value in (("tree_rss_kib", sum(current.values())), ("tree_processes", len(current)),
                           ("mcp_rss_kib", sum(current.get(pid, 0) for pid in self.pids))):
            self.peaks[key] = max(self.peaks[key], value)

    def run(self):
        while not self.stop.is_set():
            self.sample()
            self.stop.wait(.05)

    def finish(self):
        self.stop.set()
        self.join()


def batch(clients, method, params):
    """Send all requests before collecting in request order, including shared stdio."""
    pending, order = {}, []
    for client, args in zip(clients, params, strict=True):
        ids = pending.setdefault(client, [])
        order.append((client, len(ids)))
        ids.append(client.submit(method, args))
    replies = {client: client.collect(ids) for client, ids in pending.items()}
    return [replies[client][index] for client, index in order]


def call(clients, name, params):
    replies = batch(clients, "tools/call", [{"name": "knowledge_" + name, "arguments": p} for p in params])
    results = []
    for reply in replies:
        if reply.get("isError") or "structuredContent" not in reply:
            raise ValueError(f"{name} failed: {str(reply)[:350]}")
        result = checked_result(reply["structuredContent"])
        if result["status"] != "ok":
            raise ValueError(f"{name} failed: {result['status']}")
        results.append(result["data"])
    return results


def trial(args, env, targets, multi):
    n = len(targets)
    configs = []
    for index in range(1 if multi else n):
        config = {"profile": "model", "allowed_operations": ["system-info", "published-search", "published-read"]}
        if multi:
            config["knowledge_roots"] = [{"name": f"source-{i}", "knowledge_root": root}
                                         for i, (root, _, _) in enumerate(targets)]
        file = args.run / f"config-{index}.json"
        file.write_text(json.dumps(config))
        fixed = [] if multi else ["--knowledge-root", targets[index][0]]
        configs.append([args.node, args.mcp, *fixed, "--config", file])
    with ExitStack() as stack:
        stderr = stack.enter_context((args.run / "mcp.stderr").open("a"))
        clients = []
        start = monotonic()
        for config in configs:
            child = Stdio(config, args.run, stderr, env)
            stack.callback(child.close)
            clients.append(child)
        memory = Memory(c.stream.pid for c in clients)
        memory.start()
        stack.callback(memory.finish)
        hello = {"protocolVersion": "2025-11-25", "capabilities": {},
                 "clientInfo": {"name": "beta-benchmark", "version": "1"}}
        batch(clients, "initialize", [hello] * len(clients))
        for client in clients:
            client.send("notifications/initialized", notify=True)
        for row in batch(clients, "tools/list", [{}] * len(clients)):
            assert {t["name"] for t in row["tools"]} == {"knowledge_system_info", "knowledge_search", "knowledge_read"}
        info = call(clients, "system_info", [{}] * len(clients))
        ready = monotonic()
        assert all(i["package_version"] == args.version for i in info)
        grants = info[0]["knowledge_roots"] if multi else [i["context"] for i in info]
        assert len(grants) == n and len({g["root_id"] for g in grants}) == n
        ordered = [next(g for g in grants if g["knowledge_root"] == root) for root, _, _ in targets]
        routed = clients * n if multi else clients
        scope = [{"knowledge_root": root} if multi else {} for root, _, _ in targets]
        queries = [{**s, "query": q} for s, (_, q, _) in zip(scope, targets)]
        metrics, cards = {"start_ms": 1000 * (ready - start)}, []
        for stage in ("cold", "warm"):
            before = monotonic()
            found = call(routed, "search", queries)
            searched = monotonic()
            requests = []
            for s, (_, _, card), result in zip(scope, targets, found, strict=True):
                assert card in {m["card_id"] for m in result["matches"]}
                requests.append({**s, "card_id": card, "view_revision": result["view_revision"]})
            reads = call(routed, "read", requests)
            finished = monotonic()
            metrics.update({stage + "_search_ms": 1000 * (searched - before),
                            stage + "_read_ms": 1000 * (finished - searched),
                            stage + "_total_ms": 1000 * (finished - (start if stage == "cold" else before))})
            for grant, hit, request, read in zip(ordered, found, requests, reads, strict=True):
                if multi:
                    for payload in (hit, read):
                        assert payload["root_id"] == grant["root_id"] and payload["knowledge_root"] == grant["knowledge_root"]
                        assert all(payload["context"][k] == grant[k] for k in ("execution_id", "knowledge_root", "root_id"))
                assert read["card_id"] == request["card_id"] and read["view_revision"] == request["view_revision"]
                uri = "knowledge://" + grant["root_id"] + "/card/" + quote(request["card_id"], safe="")
                assert read["body"] and read["citation_uri"] == uri + "?revision=" + quote(request["view_revision"], safe="")
                cards.append(read["citation_uri"])
        assert cards[:n] == cards[n:]
        after = call(clients, "system_info", [{}] * len(clients))
        hits = sum(i["cache"]["hits"] for i in after) - sum(i["cache"]["hits"] for i in info)
        assert hits >= n and all(c.initializations == 1 and c.stream.poll() is None for c in clients)
        memory.finish()
        assert memory.peaks["mcp_rss_kib"] > 0
    exits = [client.stream.returncode for client in clients]
    if any(code != 0 for code in exits):
        raise RuntimeError(f"MCP shutdown failed: {exits}. Check mcp.stderr.")
    return {"mcp_pids": sorted(memory.pids), "exits": exits, "cards": cards[:n], "cache_hits": hits,
            "metrics": {**{key: round(v, 2) for key, v in metrics.items()}, **memory.peaks,
                        "mcp_processes": len(clients), "observed_processes": len(memory.seen)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("run", "node", "cli", "mcp"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--target", action="append", nargs=3, metavar=("ROOT", "QUERY", "CARD"), required=True)
    parser.add_argument("--repetitions", type=int, default=5)
    args = parser.parse_args()
    if (not __debug__ or sys.platform != "linux" or args.repetitions < 1 or args.run.resolve() != args.run
            or not 1 <= len(args.target) <= 3):
        parser.error("Choose 1–3 targets and a new absolute Linux work directory")
    roots = [Path(t[0]) for t in args.target]
    for root in roots:
        if (root.resolve() != root or args.run.is_relative_to(root) or not (root / "artifacts/knowledge.sqlite").is_file()
                or roots.count(root) > 1):
            parser.error("Use distinct, indexed test libraries outside the probe directory")
    args.cli, args.node, args.mcp = [p.resolve(strict=True) for p in (args.cli, args.node, args.mcp)]
    cli = args.cli.parents[2]
    meta = json.loads((cli / "package.json").read_text())
    server = json.loads((args.mcp.parents[1] / "package.json").read_text())
    assert meta["name"] == "@himate/knowledge-cli" and server["name"] == "@himate/knowledge-mcp"
    assert not (cli / "runtime/deployment/team-usage-policy.json").exists()
    args.version = server["version"]
    args.run.mkdir(mode=0o700)
    out = args.run / "benchmark.json"
    report = {"scope": "Linux stdio, fresh processes, no OS cache flush, 50ms sampled sum of RSS, nearest-rank p95",
              "status": "RUNNING", "cli": meta["version"], "mcp": args.version, "targets": args.target,
              "script_sha256": digest(Path(__file__)), "repetitions": args.repetitions, "trials": [], "summary": {}}
    try:
        with isolated_environment(args.run, args.node) as env:
            subprocess.run([args.node, cli / "distribution/npm/install.js"], cwd=args.run, env=env,
                           check=True, capture_output=True, timeout=60)
            for n in range(1, len(roots) + 1):
                for rep in range(args.repetitions):
                    for multi in (bool(rep % 2), not bool(rep % 2)):
                        mode = "native" if multi else "fixed"
                        result = trial(args, env, args.target[:n], multi)
                        report["trials"].append({"n": n, "repetition": rep + 1, "mode": mode, **result})
                        print(n, rep + 1, mode, result["metrics"]["cold_total_ms"], result["metrics"]["warm_total_ms"], flush=True)
                        out.write_text(json.dumps(report, indent=2))
                for mode in ("fixed", "native"):
                    rows = [r["metrics"] for r in report["trials"] if r["n"] == n and r["mode"] == mode]
                    report["summary"][f"{n}-{mode}"] = {k: statistics([row[k] for row in rows]) for k in rows[0]}
        report["status"] = "PASS"
    except Exception as exc:
        report.update(status="FAIL", error=f"{type(exc).__name__}: {str(exc)[:500]}")
        raise
    finally:
        out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
