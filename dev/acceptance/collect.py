"""Read-only evidence snapshot. No ingest/maintain commands or quality verdicts.

Use the registered Python with -B. Reports must be outside every input tree.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

sys.dont_write_bytecode = True
PROJECT = Path(__file__).resolve().parents[2]
GOVERNANCE = PROJECT / "himate/himate-tools/knowledge-cli/runtime/governance"
sys.path.insert(0, str(GOVERNANCE))
import yaml
from contracts.cards_v3 import parse_card
from contracts.code_symbols import resolve as resolve_symbol
from contracts.code_evidence import resolve as resolve_evidence
from contracts.ingest import source_path
from contracts.knowledge import unfenced
from contracts.validation import load_yaml, workspace_configuration, workspace_layout


def digest(data):
    return hashlib.sha256(data).hexdigest()


def jsonable(value):
    if isinstance(value, bytes):
        return {"bytes": len(value), "sha256": digest(value)}
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, (dt.datetime, dt.date, Path)):
        return str(value)
    return value


def read_fixed(path):
    """Read bytes once and report an in-flight replacement rather than hiding it."""
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise OSError("Linked evidence paths are not followed: " + str(part))
    before = path.stat()
    data = path.read_bytes()
    after = path.stat()
    signature = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    if signature(before) != signature(after):
        raise OSError("Input changed during collection: " + str(path))
    return data


def inventory(root):
    if not root.exists():
        return []
    rows = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name != ".git" and not (Path(directory) / name).is_symlink()
                         and not getattr(Path(directory) / name, "is_junction", lambda: False)())
        for name in sorted(files):
            path = Path(directory) / name
            row = {"path": path.relative_to(root).as_posix()}
            try:
                if path.is_symlink():
                    row["observation"] = "linked file not followed"
                else:
                    data = read_fixed(path)
                    row.update(sha256=digest(data), bytes=len(data))
            except OSError as error:
                row["read_error"] = str(error)
            rows.append(row)
    return rows


def artifact(path, root):
    result = {"path": path.relative_to(root).as_posix(), "exists": path.is_file()}
    if not result["exists"]:
        return result
    try:
        data = read_fixed(path)
        result.update(sha256=digest(data), bytes=len(data))
        if path.suffix.lower() in {".md", ".json", ".yaml", ".yml", ".txt"}:
            text = data.decode("utf-8-sig")
            result["text"] = text
            if path.suffix.lower() == ".json":
                result["value"] = json.loads(text)
            elif path.suffix.lower() in {".yaml", ".yml"}:
                result["value"] = load_yaml(text)
            elif path.suffix.lower() == ".md":
                match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
                if match:
                    result["frontmatter"] = load_yaml(match.group(1))
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as error:
        result["read_error"] = str(error)
    return result


def git_snapshot(root):
    def call(args):
        try:
            result = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
            return {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
        except (OSError, subprocess.TimeoutExpired) as error:
            return {"error": str(error)}
    return {"head": call(["rev-parse", "HEAD"]),
            "latest_commit": call(["log", "-1", "--format=%H%n%aI%n%s", "--name-status"]),
            "status": call(["status", "--porcelain=v1", "--untracked-files=all"])}


def read_sqlite(root, output):
    """Copy stable source bytes externally, then query only that disposable copy.

    Never open the KB DB through SQLite: ro WAL readers can create a source -shm.
    Include WAL/SHM bytes in the external copy and reject changing input files.
    """
    original = root / "artifacts/knowledge.sqlite"
    report = {"path": "artifacts/knowledge.sqlite", "exists": original.is_file(), "tables": {}}
    if not original.is_file():
        return report
    target = output / "sqlite-evidence"
    target.mkdir()
    files = [original, Path(str(original) + "-wal"), Path(str(original) + "-shm"), Path(str(original) + "-journal")]
    try:
        start = {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in files if path.is_file()}
        report["copied_files"] = []
        for path in files:
            if not path.is_file():
                continue
            data = read_fixed(path)
            (target / path.name).write_bytes(data)
            report["copied_files"].append({"name": path.name, "bytes": len(data), "sha256": digest(data)})
        end = {str(path): (path.stat().st_size, path.stat().st_mtime_ns) for path in files if path.is_file()}
        if start != end:
            raise OSError("SQLite input changed while copying; collect again when the command is idle")
        uri = (target / original.name).resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            report["quick_check"] = [row[0] for row in db.execute("PRAGMA quick_check")]
            schema = [dict(row) for row in db.execute("SELECT name,type,sql FROM sqlite_master WHERE type='table' ORDER BY name")]
            report["schema"] = schema
            selected = {"files", "cards", "card_files", "checked_code_references", "maintenance_input",
                        "search_state", "search_card_inputs", "panel_state", "panel_cards", "panel_card_inputs",
                        "panel_source_inputs", "panel_registry_input", "panel_graph_nodes", "panel_graph_edges"}
            for table in schema:
                name = table["name"]
                quoted = '"' + name.replace('"', '""') + '"'
                entry = {"row_count": db.execute("SELECT COUNT(*) FROM " + quoted).fetchone()[0],
                         "columns": [dict(row) for row in db.execute("PRAGMA table_info(" + quoted + ")")]}
                if name in selected:
                    entry["rows"] = [dict(row) for row in db.execute("SELECT * FROM " + quoted)]
                report["tables"][name] = entry
    except (OSError, sqlite3.Error) as error:
        report["read_error"] = str(error)
    return report


def excerpt(lines, first, last):
    if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(lines):
        return {"observation": "declared range not within current text", "line_count": len(lines)}
    return {"line_start": first, "line_end": last,
            "lines": [{"line": index + 1, "text": lines[index]} for index in range(first - 1, last)]}


def code_evidence(reference, sources, root, cache):
    identity = reference.get("code_id")
    result = {"reference": reference, "source_id": identity}
    source = sources.get(identity)
    if not source:
        return {**result, "observation": "source id absent from ledger"}
    try:
        path = source_path(root, {**source, "path": source.get("path", source.get("source_path"))})
        data = read_fixed(path)
        result.update(absolute_path=str(path), sha256=digest(data), bytes=len(data))
        text = data.decode(source.get("encoding") or "utf-8-sig")
        lines = text.splitlines()
        result["version_resolution"] = resolve_evidence(text, reference["line_start"], reference["line_end"], reference.get("evidence_version"))
        result["declared_excerpt"] = excerpt(lines, reference.get("line_start"), reference.get("line_end"))
        symbol = reference.get("symbol")
        if isinstance(symbol, str) and symbol:
            pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(symbol) + r"(?![A-Za-z0-9_])")
            result["exact_literal_symbol_occurrences"] = [
                {"line": number, "text": line, "columns": [match.start() + 1 for match in pattern.finditer(line)]}
                for number, line in enumerate(lines, 1) if pattern.search(line)]
        if reference.get("selector"):
            extractor = "code-gb18030:1" if source.get("encoding") == "gb18030" else None
            resolution = resolve_symbol(data, reference["selector"], path=source.get("path", path.name), extractor=extractor, cache=cache)
            result["selector_resolution"] = resolution
            location = resolution.get("range", {})
            if "start_line" in location:
                result["resolved_excerpt"] = excerpt(lines, location["start_line"], location["end_line"])
    except Exception as error:
        result["read_error"] = str(error)
    return result


def snapshot(root, output):
    lock = artifact(root / "governance/sources.lock.yaml", root)
    ledger = lock.get("value") if isinstance(lock.get("value"), dict) else {}
    sources = {row["source_id"]: row for row in ledger.get("resources", []) if isinstance(row, dict) and "source_id" in row}
    configuration = {"file": artifact(root / "config.yml", root)}
    protected = [root]
    try:
        config_path, _, config = workspace_configuration(root)
        layout = workspace_layout(config, config_path.parent)
        configuration.update(resolved_file=str(config_path), declaration=config, layout=layout)
        code_project = Path(layout["workspace_root"])
        protected.append(code_project)
        code_modules = [code_project / module["workspace_path"] for module in layout.get("modules", [])]
    except Exception as error:
        configuration["read_error"] = str(error)
        code_modules = []
    for input_root in protected:
        if output == input_root or output.is_relative_to(input_root):
            raise ValueError("Report output must be outside input trees: " + str(input_root))

    cards = []
    cache = {}
    for item in inventory(root / "knowledge"):
        if not item["path"].lower().endswith(".md") or Path(item["path"]).name in {"README.md", "AGENTS.md", "index.md"}:
            continue
        path = root / "knowledge" / item["path"]
        row = {**item, "path": "knowledge/" + item["path"]}
        try:
            raw = read_fixed(path)
            row["raw_text"] = raw.decode("utf-8-sig")
            card = parse_card(raw, row["path"], source_lookup=sources)
            row.update({key: card[key] for key in ("id", "title", "body", "body_digest", "doc_ref", "code_ref", "metadata", "legacy")})
            row["card_ref"] = card.get("card_ref", [])
            row["h1"] = re.findall(r"^ {0,3}#[ \t]+(.+?)[ \t]*$", unfenced(card["body"]), re.M)
            row["lifecycle"] = card["metadata"].get("lifecycle")
            row["code_evidence"] = [code_evidence(ref, sources, root, cache) for ref in card["code_ref"]]
            row["doc_sources"] = [{"reference": ref, "ledger_resource": sources.get(ref["doc_id"])} for ref in card["doc_ref"]]
        except Exception as error:
            row["parse_error"] = str(error)
        cards.append(row)

    observed_sources = []
    for source in sources.values():
        item = {"source_id": source["source_id"], "ledger_resource": source}
        if source.get("path", source.get("source_path")) is not None:
            try:
                path = source_path(root, {**source, "path": source.get("path", source.get("source_path"))})
                item.update(absolute_path=str(path), exists=path.is_file())
                if path.is_file():
                    raw = read_fixed(path)
                    item.update(current_sha256=digest(raw), current_bytes=len(raw))
            except Exception as error:
                item["read_error"] = str(error)
        observed_sources.append(item)
    build_files = inventory(root / ".build")
    build_artifacts = [artifact(root / ".build" / row["path"], root) for row in build_files
                       if Path(row["path"]).suffix.lower() in {".json", ".md", ".yaml", ".yml"}]
    return {
        "snapshot_format": "factum-quality-evidence:1", "collected_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "knowledge_root": str(root), "collector_sha256": digest(Path(__file__).read_bytes()),
        "contract_sources": {str(path.relative_to(PROJECT)): digest(path.read_bytes()) for path in (
            GOVERNANCE / "contracts/cards_v3.py", GOVERNANCE / "contracts/ingest.py",
            GOVERNANCE / "contracts/code_symbols.py", GOVERNANCE / "schemas/sources.schema.json")},
        "configuration": configuration, "git": git_snapshot(root), "ledger": lock,
        "cards": cards, "raw_files": inventory(root / "docs-raw"), "registered_sources": observed_sources,
        "declared_code_modules": [{"absolute_path": str(path), "files": inventory(path)} for path in code_modules],
        "build": {"exists": (root / ".build").exists(), "files": build_files, "artifacts": build_artifacts},
        "commit_receipts": [artifact(root / ref, root) for ref in (
            "artifacts/ingest/latest.json", "artifacts/maintenance/latest.json")],
        "sqlite": read_sqlite(root, output),
        "verdict": None, "scope_note": "Evidence only. No business commands, source writes or quality verdicts."
    }


def changes(before, after):
    result = {}
    for key in ("cards", "raw_files"):
        old = {row["path"]: row for row in before.get(key, [])}
        new = {row["path"]: row for row in after.get(key, [])}
        result[key] = {
            "added": [new[path] for path in sorted(new.keys() - old.keys())],
            "deleted": [old[path] for path in sorted(old.keys() - new.keys())],
            "modified": [{"path": path, "before_sha256": old[path].get("sha256"), "after_sha256": new[path].get("sha256")}
                         for path in sorted(old.keys() & new.keys()) if old[path].get("sha256") != new[path].get("sha256")],
            "unchanged": [{"path": path, "id": new[path].get("id"), "sha256": new[path].get("sha256")}
                          for path in sorted(old.keys() & new.keys()) if old[path].get("sha256") == new[path].get("sha256")]}
    old_ids = {row["id"]: row["path"] for row in before.get("cards", []) if row.get("id")}
    new_ids = {row["id"]: row["path"] for row in after.get("cards", []) if row.get("id")}
    result["card_ids"] = {"added": sorted(new_ids.keys() - old_ids.keys()), "deleted": sorted(old_ids.keys() - new_ids.keys()),
                          "moved": [{"id": key, "from": old_ids[key], "to": new_ids[key]} for key in sorted(old_ids.keys() & new_ids.keys()) if old_ids[key] != new_ids[key]]}
    old_sources = {row["source_id"]: row for row in before.get("registered_sources", [])}
    new_sources = {row["source_id"]: row for row in after.get("registered_sources", [])}
    result["source_resources"] = {
        "added": sorted(new_sources.keys() - old_sources.keys()), "deleted": sorted(old_sources.keys() - new_sources.keys()),
        "modified": [{"source_id": identity, "before": old_sources[identity], "after": new_sources[identity]}
                     for identity in sorted(old_sources.keys() & new_sources.keys()) if old_sources[identity] != new_sources[identity]],
        "unchanged": [{"source_id": identity, "sha256": new_sources[identity].get("current_sha256")}
                      for identity in sorted(old_sources.keys() & new_sources.keys()) if old_sources[identity] == new_sources[identity]]}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("knowledge_root", type=Path)
    parser.add_argument("output", type=Path, help="A NEW report directory outside KB/code trees; must contain a reports path component")
    parser.add_argument("--before", type=Path, help="Prior snapshot.json or its report directory")
    parser.add_argument("--workspace-root", type=Path, help="Owned small business workspace, for complete pre-execution input inventory")
    args = parser.parse_args()
    root = args.knowledge_root.resolve(strict=True)
    output = args.output.resolve()
    if "reports" not in [part.lower() for part in output.parts] or output == root or output.is_relative_to(root):
        raise SystemExit("Output must be an external reports directory, never inside the KB")
    if output.exists():
        raise SystemExit("Output directory already exists; use a new snapshot name to preserve evidence")
    # Discover all protected inputs before creating output or SQLite copies.
    config_path, _, config = workspace_configuration(root)
    layout = workspace_layout(config, config_path.parent)
    code_project = Path(layout["workspace_root"]).resolve()
    if output == code_project or output.is_relative_to(code_project):
        raise SystemExit("Output must be outside the configured source workspace")
    workspace = args.workspace_root.resolve(strict=True) if args.workspace_root else None
    if workspace and (not root.is_relative_to(workspace) or not code_project.is_relative_to(workspace) or output.is_relative_to(workspace)):
        raise SystemExit("Workspace must contain the owned KB/code inputs and never the report")
    output.mkdir(parents=True)
    result = snapshot(root, output)
    if workspace:
        result["workspace_root"] = str(workspace)
        result["workspace_files"] = inventory(workspace)
    if args.before:
        before = args.before / "snapshot.json" if args.before.is_dir() else args.before
        result["comparison"] = changes(json.loads(before.read_text(encoding="utf-8-sig")), result)
        result["compared_with"] = str(before.resolve())
    (output / "snapshot.json").write_text(json.dumps(jsonable(result), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Knowledge evidence snapshot", "", "- KB: " + str(root), "- Collected: " + result["collected_at"],
             "- Quality verdict: not evaluated", "- Full evidence: snapshot.json", "", "## Formal cards", ""]
    for card in result["cards"]:
        lines += ["### " + str(card.get("id", card["path"])), "", "- Path: " + card["path"],
                  "- SHA256: " + str(card.get("sha256")), "- Lifecycle: " + str(card.get("lifecycle")),
                  "- H1: " + str(card.get("title", "")), "", "```yaml", yaml.safe_dump(jsonable(card.get("metadata", {})), allow_unicode=True).rstrip(),
                  "```", "", card.get("body", card.get("raw_text", "")), ""]
    if "comparison" in result:
        lines += ["## Before / after changes", "", "```json", json.dumps(jsonable(result["comparison"]), ensure_ascii=False, indent=2), "```"]
    (output / "REVIEW.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"report": str(output), "cards": len(result["cards"]), "raw_files": len(result["raw_files"]),
                      "build_files": len(result["build"]["files"]), "verdict": None}, ensure_ascii=False))


if __name__ == "__main__":
    main()
