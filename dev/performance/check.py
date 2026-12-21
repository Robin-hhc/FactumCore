"""Rebuild both historical 10k corpora and measure a real installed CLI against v2."""
import argparse
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from beta.operations import checked_result, isolated_environment
from performance.generate import KNOWLEDGE, MANIFEST, frozen, verify, write_files


def verify_archive(commit, repo):
    """Check bytes against immutable Git blobs without checking out the corpus."""
    import hashlib
    tree = subprocess.check_output(["git", "-C", str(repo), "ls-tree", "-r", "-z", commit], timeout=90)
    blobs = {name: header.split()[2] for header, name in
             (line.split(b"\t", 1) for line in tree.split(b"\0") if line)}
    files = frozen("v1")
    for path, data in files.items():
        blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest().encode()
        if blobs.get(path.as_posix().encode()) != blob:
            raise ValueError(f"Historical blob mismatch: {path}")
    return len(files)


def measure_graph(path, data):
    """The CLI caps the wire payload, so verify connectivity using the full published view."""
    nodes = {node["id"] for node in data["nodes"]}
    edges = {(edge["source"], edge["target"], edge["kind"]) for edge in data["edges"]}
    if (not nodes or not edges or len(nodes) != len(data["nodes"]) or len(edges) != len(data["edges"])
            or any(a not in nodes or b not in nodes for a, b, _ in edges)):
        raise ValueError("Empty, duplicate or dangling graph results")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        all_nodes = {row[0] for row in db.execute("SELECT id FROM panel_graph_nodes")}
        all_edges = set(db.execute("SELECT source,target,kind FROM panel_graph_edges"))
    if (data["node_count"] != len(all_nodes) or data["edge_count"] != len(all_edges)
            or not nodes <= all_nodes or not edges <= all_edges
            or data["truncated"] is not (nodes != all_nodes or edges != all_edges)):
        raise ValueError("Returned graph and published graph disagree")
    adjacent = defaultdict(set)
    for a, b, _ in all_edges:
        if a not in all_nodes or b not in all_nodes:
            raise ValueError("Dangling published graph edge")
        adjacent[a].add(b)
        adjacent[b].add(a)
    components = 0
    while all_nodes:
        components += 1
        stack = [all_nodes.pop()]
        while stack:
            for child in adjacent[stack.pop()]:
                if child in all_nodes:
                    all_nodes.remove(child)
                    stack.append(child)
    return {"components": components, "returned_nodes": len(nodes), "returned_edges": len(edges),
            "truncated": data["truncated"]}


def check(data, **expected):
    for key, value in expected.items():
        if data.get(key) != value:
            raise ValueError(f"Expected {key}={value}, got {data.get(key)}")
    return expected


def run(args, report, env):
    root = args.run
    node = args.node
    cli = args.cli.resolve(strict=True)
    prefix = cli.parents[2]
    metadata = json.loads((prefix / "package.json").read_text(encoding="utf8"))
    if (metadata["name"] != "@himate/knowledge-cli" or cli != prefix / "distribution/npm/knowledge.js"
            or (prefix / "runtime/deployment/team-usage-policy.json").exists()):
        raise ValueError("Use an ordinary isolated test installation of the CLI")

    def execute(command, payload=None):
        return subprocess.run(command, cwd=root, env=env, input=payload, capture_output=True,
                              encoding="utf8", timeout=600, check=True).stdout

    execute([node, cli.parent / "install.js"])
    if execute([cli, "--version"]).strip() != "knowledge " + metadata["version"]:
        raise ValueError("Installed CLI version mismatch")
    report["cli_version"] = metadata["version"]
    for version in ("v1", "v2"):
        files = frozen(version)
        folder = root / version
        write_files(folder, files)
        verify(folder, files)
        report["fixtures"][version] = json.loads(files[MANIFEST])
    library = root / "v2" / KNOWLEDGE
    report["fixture"] = str(library)
    results = report["results"]

    def call(label, phase, *words, request=None):
        cmd = [cli, *words, "--json", "--knowledge-root", library]
        if request is not None:
            cmd += ["--input", "-"]
        start = time.monotonic()
        raw = execute(cmd, None if request is None else json.dumps(request))
        results[label] = {"milliseconds": round(1000 * (time.monotonic() - start), 2)}
        envelope = checked_result(json.loads(raw))
        check(envelope, status="ok", phase=phase)
        return envelope["data"]

    full = call("full", "reindexed", "maintain", "reindex", "--full")
    results["full"].update(check(full, mode="full", updated_cards=10000, cards=10000))
    overview = call("overview", "listed", "library", "overview", request={})
    results["overview"].update(check(overview, card_count=10000, document_count=1000, code_count=10000))
    revision = overview["view_revision"]
    if not revision:
        raise ValueError("No published revision")
    repeat = call("unchanged", "reindexed", "maintain", "reindex")
    results["unchanged"].update(check(repeat, mode="unchanged", updated_cards=0, cards=10000))
    search = call("search", "searched", "query", "search", "case10000")
    if [item["card_id"] for item in search["matches"]] != ["perf-card-10000"] or search["truncated"]:
        raise ValueError("Tail search did not return the unique last card")
    results["search"]["card_id"] = search["matches"][0]["card_id"]
    graph = call("graph", "listed", "library", "graph", request={"scope": "global", "view_revision": revision})
    results["graph"].update(check(graph, node_count=21000, edge_count=30000, view_revision=revision))
    results["graph"].update(measure_graph(library / "artifacts/knowledge.sqlite", graph))
    check(results["graph"], components=1)
    verify(root / "v2", files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--deployment", choices=["linux", "windows-ssh"], required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--cli", type=Path, required=True)
    args = parser.parse_args()
    root = args.run
    if not sys.platform.startswith("linux") or not root.is_absolute() or root.resolve() != root:
        parser.error("Use an absolute unlinked Linux execution-host path")
    fs = subprocess.check_output(["findmnt", "-n", "-o", "FSTYPE", "-T", str(root.parent)], text=True)
    if fs.strip() in {"9p", "drvfs", "cifs", "smb3", "fuse.sshfs"}:
        parser.error("Use a local Linux filesystem")
    root.mkdir(mode=0o700)
    report = {"startedAt": datetime.now(timezone.utc).isoformat(), "deployment": args.deployment,
              "scope": "Linux execution host CLI elapsed time", "fixtures": {}, "results": {}, "status": "FAIL"}
    try:
        args.node = args.node.resolve(strict=True)
        with isolated_environment(root, args.node) as env:
            run(args, report, env)
        report["status"] = "PASS"
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {str(exc)[:500]}"
    out = root / "performance.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    print(report["status"], out, report.get("error", ""))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
