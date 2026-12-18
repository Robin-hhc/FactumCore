"""Read-only checks. Semantic card boundaries always require independent review."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import unquote


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def by_id(rows):
    return {row["id"]: row for row in rows if row.get("id")}


def slug(title):
    return re.sub(r"[^\w\-\s]", "", title.lower()).replace(" ", "-")


def link_checks(cards):
    """Check local Markdown card paths/headings, not the semantic value of a link."""
    paths = {row["path"]: row for row in cards}
    rows = []
    for card in cards:
        for match in re.finditer(r"(?<!!)\[[^\]]+\]\(([^)]+)\)", card.get("body", "")):
            target, _, anchor = unquote(match[1]).partition("#")
            if ":" in target or (target and not target.endswith(".md")):
                continue
            parts = list(Path(card["path"]).parent.parts)
            if target:
                for part in Path(target).parts:
                    if part == "..":
                        if parts:
                            parts.pop()
                    elif part != ".":
                        parts.append(part)
                destination = Path(*parts).as_posix()
            else:
                destination = card["path"]
            # doc_ref/raw/other runtime resources have their own contracts.
            if not destination.startswith("knowledge/"):
                continue
            found = paths.get(destination)
            headings = re.findall(r"^#{1,6}\s+(.+?)\s*$", found.get("body", ""), re.M) if found else []
            rows.append({"from": card["id"], "href": match[1], "target": destination,
                         "pass": bool(found) and (not anchor or anchor in {slug(title) for title in headings})})
    return rows


def audit_snapshots(before, after, oracle):
    old, new = by_id(before["cards"]), by_id(after["cards"])
    checks = []

    def check(name, passed, detail):
        checks.append({"name": name, "pass": bool(passed), "detail": detail})

    protected = oracle.get("protected_ids", [])
    check("protected_cards", all(identity in old and identity in new and
          (old[identity]["path"], old[identity]["sha256"]) == (new[identity]["path"], new[identity]["sha256"])
          for identity in protected), protected)
    raw = lambda data: {row["path"]: row.get("sha256") for row in data["raw_files"]}
    check("raw_bytes_unchanged", raw(before) == raw(after), {"before": raw(before), "after": raw(after)})
    code = lambda data: [row["files"] for row in data.get("declared_code_modules", [])]
    check("code_bytes_unchanged", code(before) == code(after), len(code(after)))
    errors = [{"path": card["path"], "error": card["parse_error"]} for card in after["cards"] if card.get("parse_error")]
    check("card_contracts_and_registered_refs", not errors and len(new) == len(after["cards"]), errors)
    evidence = [row for card in after["cards"] for row in card.get("code_evidence", [])]
    check("code_evidence_fresh", all(row.get("version_resolution", {}).get("status") == "fresh" for row in evidence),
          [{"source_id": row.get("source_id"), "status": row.get("version_resolution", {}).get("status")} for row in evidence])
    links = link_checks(after["cards"])
    check("local_card_links", all(row["pass"] for row in links), links)
    directed = [(identity, item["card_id"]) for identity, card in new.items()
                for item in card.get("card_ref", card.get("metadata", {}).get("card_ref", []))]
    check("structured_card_links", len(set(directed)) == len(directed) and
          all(src != dst and dst in new and new[dst].get("lifecycle") != "draft" for src, dst in directed), directed)
    seeds = set(oracle.get("seed_ids", []))
    if oracle.get("require_link_to_seed"):
        linked = {dst for src, dst in directed if src not in old and dst in seeds}
        check("increment_references_base", bool(seeds) and linked == seeds, sorted(linked))
    if oracle.get("exclude_links_to_seed"):
        # An unrelated card must not appear next to the seed through older graph edges either.
        ids = {card["path"]: identity for identity, card in new.items()}
        pairs = set(directed)
        pairs.update((row["from"], ids[row["target"]]) for row in links if row["target"] in ids)
        pairs.update((src, relation["target_card_id"]) for src, card in new.items()
                     for relation in card.get("metadata", {}).get("relations", [])
                     if relation.get("target_card_id") in new)
        unexpected = sorted((src, dst) for src, dst in pairs if (src in seeds) != (dst in seeds))
        check("no_unrelated_seed_refs", bool(seeds) and bool(new.keys() - old.keys()) and not unexpected, unexpected)
    sources = {row["source_id"]: row for row in after.get("registered_sources", [])}
    incoming = []
    for path in oracle.get("inputs", []):
        rows = [row for row in sources.values() if row["ledger_resource"].get("path") == path]
        incoming.append({"path": path, "sources": [{"source_id": row["source_id"],
                        "complete": row["ledger_resource"].get("processed_exists") is True and
                        row["ledger_resource"].get("processed_hash") == row.get("current_sha256")} for row in rows]})
    expected_complete = oracle.get("expect_source_complete", True)
    if oracle.get("entries") != ["query"]:
        complete = all(len(row["sources"]) == 1 and row["sources"][0]["complete"] for row in incoming)
        incomplete = all(not any(item["complete"] for item in row["sources"]) for row in incoming)
        check("current_source_completion", complete if expected_complete else incomplete,
              {"expected_complete": expected_complete, "actual": incoming})
    return {"checks": checks, "allMechanicalChecksPassed": all(row["pass"] for row in checks),
            "semanticVerdict": "NOT_RUN", "note": "Mechanical checks never establish fact, organization or citation semantics"}


def publication_lineage(folder, after):
    """Select pre-commit candidates by observed chronology, before formal hashes."""
    observations = []
    for file in (folder / "observer").glob("*.json"):
        try:
            data = read(file)
            if data.get("at") and isinstance(data.get("tools"), list) and "buildArtifacts" in data:
                observations.append((file, data))
        except (ValueError, OSError):
            continue
    observations.sort(key=lambda pair: pair[1]["at"])
    if not observations:
        return {"status": "NOT_RUN", "reason": "No actual stage observations"}
    tools = observations[-1][1]["tools"]
    commits = [row for row in tools if row.get("name", "").endswith("ingest_commit") and row.get("startedAt")]
    if not commits:
        return {"status": "NOT_RUN", "reason": "No observed ingest commit (defer/query may legitimately have none)"}
    result, latest_published = [], {}
    # Multiple sources may legitimately update the same card in this workflow.
    # Select every publication state by time, then compare the last one per ID.
    for commit in sorted(commits, key=lambda row: row["startedAt"]):
        passed = []
        for tool in tools:
            arguments = tool.get("arguments") or {}
            arguments = arguments.get("arguments", arguments) if isinstance(arguments, dict) else {}
            if (tool.get("name") == "workflow_handoff" and arguments.get("exitId") == "passed"
                    and tool.get("endedAt") and tool["endedAt"] < commit["startedAt"]):
                passed.append(tool)
        if not passed:
            result.append({"status": "BLOCKED", "reason": "No observed independent P4 passed before commit"})
            continue
        handoff = max(passed, key=lambda row: row["endedAt"])
        candidates = [(file, data) for file, data in observations if handoff["endedAt"] <
                      datetime.fromisoformat(data["at"].replace("Z", "+00:00")).timestamp() * 1000 < commit["startedAt"]]
        if not candidates:
            result.append({"status": "BLOCKED", "reason": "Observer missed passed-to-commit window; do not guess final draft by matching hashes"})
            continue
        selected_file, selected = candidates[-1]
        artifacts = {row["path"]: row for row in selected["buildArtifacts"]}
        evidence = artifacts.get(".build/code-evidence-check.json")
        review = artifacts.get(".build/review.md")
        if not evidence or not review:
            result.append({"status": "BLOCKED", "reason": "No preserved P4/code-evidence artifacts in selected state"})
            continue
        archived = [row for path, row in artifacts.items() if path.startswith(".build/cards/") and path.endswith(".md")]
        verified = {}
        try:
            for row in [*archived, review, evidence]:
                path = Path(row["archived"])
                if path.is_symlink() or not path.resolve().is_relative_to((folder / "artifacts").resolve()):
                    raise ValueError("Archive path escapes this entry's evidence")
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                    raise ValueError("Preserved artifact SHA differs from its observation")
                verified[row["path"]] = raw
        except (OSError, ValueError) as error:
            result.append({"status": "FAIL", "reason": str(error)})
            continue
        checked = dict(json.loads(verified[evidence["path"]].decode("utf-8-sig"))["drafts"])
        actual_hashes = {hashlib.sha256(verified[row["path"]]).hexdigest() for row in archived}
        match = all(checksum in actual_hashes for checksum in checked.values())
        latest_published.update(checked)
        stable = all({row["path"]: row["sha256"] for row in data["buildArtifacts"]}.get(item["path"]) == item["sha256"]
                     for _, data in candidates for item in [*archived, review, evidence])
        result.append({"status": "PASS" if match and stable else "FAIL", "selectedObserver": str(selected_file),
                       "selection": "latest observation after passed P4 and before commit, never equality with formal",
                       "checkedDrafts": checked, "passedReview": review, "archivedDraftsMatch": match, "stableWindow": stable})
    formal = {row["id"]: row["sha256"] for row in after["cards"] if row.get("id")}
    matches = {identity: formal.get(identity) == checksum for identity, checksum in latest_published.items()}
    if matches and not all(matches.values()):
        result.append({"status": "FAIL", "reason": "Final formal cards differ from latest published candidates"})
    return {"status": "PASS" if all(row["status"] == "PASS" for row in result) else "BLOCKED" if any(
            row["status"] == "BLOCKED" for row in result) else "FAIL", "commits": result}


def audit_entry(folder, oracle):
    before = read(folder / "before/snapshot.json")
    after = read(folder / "after/snapshot.json")
    result = {"at": datetime.now(timezone.utc).isoformat(), **audit_snapshots(before, after, oracle),
              "publicationLineage": publication_lineage(folder, after)}
    output = folder / "audits" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return {"path": str(output), "allMechanicalChecksPassed": result["allMechanicalChecksPassed"],
            "publicationLineage": result["publicationLineage"]["status"], "semanticVerdict": "NOT_RUN"}
