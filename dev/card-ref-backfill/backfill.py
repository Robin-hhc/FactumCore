"""One-off card_ref review in a private Git copy. Python 3.10+, PyYAML, knowledge on PATH.

Run from the same private Git copy throughout. Never run against a live library.
init ROOT [--size 5] → next → propose FILE → approve DIGEST → ... → audit → sign DIGEST → preview → apply DIGEST
A proposal is a JSON object keyed by every ID in the current batch, including
empty lists. Actions and safeguards are described in workflow.yaml. Use reopen N
to revise an approved batch before signing. Only IDs go into card_ref.
Keep .card-ref-review/ outside the knowledge root. Resume review with next.
After an interrupted apply, discard the copy and its index. Only reuse approvals
with exactly the same frozen inputs and plan. Never publish the scratch state.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import yaml


STATE = Path(".card-ref-review")
PLAN = STATE / "plan.json"
DRAFT = STATE / "proposal.json"
HEADER = re.compile(r"\A(\ufeff?---\r?\n)(.*?)(\r?\n---(?:\r?\n|\Z))", re.S)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def encode(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def load(path):
    return json.loads(path.read_bytes())


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    tmp = Path(f.name)
    try:
        if path.exists():
            tmp.chmod(path.stat().st_mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def parse(data):
    text = data.decode()
    match = HEADER.match(text)
    require(match, "Expected YAML frontmatter")
    return text, match, yaml.safe_load(match[2])


def scan(root, drafts=None):
    directory = root / "knowledge"
    require(directory.is_dir() and not directory.is_symlink(), "Expected knowledge/ in a private copy")
    cards = {}
    for here, dirs, files in os.walk(directory, onerror=fail):
        for name in dirs + files:
            path = Path(here) / name
            require(not path.is_symlink() and path.resolve().is_relative_to(directory), f"Linked path: {path}")
        for name in files:
            if not name.endswith(".md") or name in {"index.md", "AGENTS.md", "README.md"}:
                continue
            path = Path(here) / name
            raw = path.read_bytes()
            text, match, meta = parse(raw)
            require(isinstance(meta, dict), f"Invalid card: {path}")
            if meta.get("lifecycle") == "draft":
                if drafts is not None:
                    drafts.add(meta["id"])
                continue
            key = meta["id"]
            require(key not in cards, f"Duplicate card: {key}")
            heading = re.search(r"^#\s+(.+)", text[match.end():], re.M)
            cards[key] = dict(path=path.relative_to(root).as_posix(), hash=digest(raw),
                              title=heading[1] if heading else meta.get("title", key),
                              lifecycle=meta.get("lifecycle", "stable"),
                              refs=[x["card_id"] for x in meta.get("card_ref", [])])
    require(cards, "No published cards")
    return cards


def fail(error):
    raise error


def knowledge(root, action):
    result = subprocess.run(["knowledge", "maintain", action, "--knowledge-root", str(root), "--json"],
                            capture_output=True, timeout=1800)
    if result.returncode:
        raise ValueError((result.stdout or result.stderr).decode(errors="replace")[:2000])
    reply = json.loads(result.stdout)
    require(reply["status"] == "ok", str(reply)[:500])
    return reply


def patch(raw, additions):
    # Edit only the top-level sequence, preserving existing items, comments and line endings.
    text, match, meta = parse(raw)
    entries = [{"card_id": x["card_id"]} for x in additions]
    expected = {**meta, "card_ref": meta.get("card_ref", []) + entries}
    nl = "\r\n" if "\r" in match[1] else "\n"
    fields = [v for k, v in yaml.compose(match[2], Loader=yaml.SafeLoader).value if k.value == "card_ref"]
    items = [json.dumps(item, ensure_ascii=False) for item in entries]
    if not fields:
        pos = match.end(1)
        insert = "card_ref:" + nl + "".join("  - " + item + nl for item in items)
    else:
        seq, = fields
        require(isinstance(seq, yaml.SequenceNode), "Invalid card_ref")
        if seq.flow_style:
            pos = match.start(2) + seq.end_mark.index - 1
            prefix = text[match.start(2) + seq.start_mark.index:pos].rstrip()
            insert = (", " if seq.value and not prefix.endswith(",") else "") + ", ".join(items)
        else:
            pos = match.start(2) + seq.value[-1].end_mark.index
            pos = len(text[:pos].rstrip())
            insert = "".join(nl + " " * seq.start_mark.column + "- " + item for item in items)
    updated = (text[:pos] + insert + text[pos:]).encode()
    after, header, actual = parse(updated)
    require(actual == expected and text[match.end():] == after[header.end():], "Unsafe frontmatter edit")
    return updated


def prose(raw, edits):
    """Only append a short, sourced clarification to one unique prose line."""
    text, match, meta = parse(raw)
    sources = {v[field] for key, field in (("doc_ref", "doc_id"), ("code_ref", "code_id"))
               for v in meta.get(key, [])}
    body = text[match.end():]
    lines = body.splitlines(keepends=True)
    fenced = False
    eligible = {}
    for i, line in enumerate(lines):
        value = line.rstrip("\r\n")
        if value.lstrip().startswith(("\x60\x60\x60", "~~~")):
            fenced = not fenced
        next_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
        structural = (re.match(r"^(?:[\s#>*+|<\x60~-]|\d+[.)]\s)", value)
                      or "|" in value or re.fullmatch(r"[=-]+", next_line))
        if not fenced and not structural:
            eligible[value] = i
    for edit in edits:
        before, after = edit["before"], edit["after"]
        require(edit["source_id"] in sources, "Evidence must already be cited by this card")
        require(before in eligible and body.count(before) == 1, "Use an exact unique plain text line")
        require(after.startswith(before) and 0 < len(after) - len(before) <= 240,
                "Preserve the original paragraph and append one short clarification")
        extra = after[len(before):]
        require(extra.strip() and len(after.splitlines()) == 1 and "\n" not in extra and "\r" not in extra
                and not re.search(r"[\[\]<>]|\w+://", extra), "Plain prose only, no links")
        i = eligible.pop(before)
        lines[i] = after + lines[i][len(before):]
    return (text[:match.end()] + "".join(lines)).encode()


def validate(rows, batch, cards):
    require(isinstance(rows, dict) and set(rows) == set(batch), "Cover exactly this batch, including []")
    for key, actions in rows.items():
        require(isinstance(actions, list), f"Expected list for {key}")
        used = {key, *cards[key]["refs"]}
        skipped = set()
        edits = 0
        for item in actions:
            require(isinstance(item, dict) and all(isinstance(x, str) and x.strip() for x in item.values()),
                    f"Use non-empty strings for {key}")
            fields = set(item)
            if fields == {"defer"}:
                continue
            if fields == {"skip", "why"}:
                target = item["skip"]
                require(target in cards and target != key and target not in skipped, "Invalid skipped target")
                skipped.add(target)
                continue
            require(cards[key]["lifecycle"] == "stable", "Defer deprecated sources")
            if fields == {"before", "after", "source_id", "why"}:
                edits += 1
                require(edits == 1, "Only one local clarification per card")
                continue
            if item.get("kind") == "upstream":
                require(fields == {"card_id", "kind", "why", "handoff"},
                        f"Identify the direct upstream handoff and explain both ends for {key}")
            else:
                require(fields == {"card_id", "kind", "why"} and item["kind"] in {"extension", "depends", "contrast"},
                        f"Expected card_id, kind (extension/depends/contrast/upstream) and why for {key}")
            target = item["card_id"]
            require(target in cards and target not in used, f"Invalid or duplicate edge {key} -> {target}")
            require(cards[target]["lifecycle"] == "stable", "Defer deprecated targets")
            used.add(target)
        require(not skipped.intersection(used - set(cards[key]["refs"])), f"Cannot add and skip a link on {key}")


def revised(root, key, card, actions):
    refs = [x for x in actions if "card_id" in x]
    edits = [x for x in actions if "before" in x]
    if not (refs or edits):
        return None
    path = root / card["path"]
    raw = path.read_bytes()
    require(digest(raw) == card["hash"], f"Concurrent change: {path}")
    updated = patch(raw, refs) if refs else raw
    if edits:
        require(refs or card["refs"], f"Only clarify an outgoing relation on {key}")
        updated = prose(updated, edits)
    return path, (raw, updated)


def overview(plan, rows):
    cards = plan["cards"]
    batches = {key: n for n, group in enumerate(plan["batches"], 1) for key in group}
    old = {(k, v) for k, c in cards.items() for v in c["refs"]}
    added = {(k, x["card_id"]): x["kind"] for k, items in rows.items() for x in items if "card_id" in x}
    edges = old | set(added)
    both = [[a, b] for a, b in sorted(edges) if a < b and (b, a) in edges]
    conflicts = [pair for pair in both if tuple(pair) in added or tuple(reversed(pair)) in added]
    return dict(batches=batches, existing=sorted(old), decisions=rows, reciprocal=both,
                new_conflicts=conflicts, cross_batch=[[a, b] for a, b in sorted(edges) if batches[a] != batches[b]])


def sign(report, token, args):
    receipt = STATE / "signed.json"
    if args.action == "audit":
        write(STATE / "global.json", encode(report))
        return dict(digest=token, file=str(STATE / "global.json"), conflicts=report["new_conflicts"][:20],
                    conflict_count=len(report["new_conflicts"]), cross_batch=len(report["cross_batch"]))
    if args.action == "sign":
        require(args.digest == token and (STATE / "global.json").read_bytes() == encode(report), "Audit changed")
        exceptions = load(args.exceptions) if args.exceptions else []
    else:
        require(receipt.is_file(), "Global review required")
        signed = load(receipt)
        exceptions = signed["exceptions"]
        require(signed["digest"] == digest(encode([token, exceptions])), "Global sign-off changed")
    require(isinstance(exceptions, list), "Expected a list of independent-pair exceptions")
    if exceptions or report["new_conflicts"]:
        existing = set(map(tuple, report["existing"]))
        allowed = set()
        for item in exceptions:
            require(isinstance(item, dict) and set(item) == {"a", "b", "a_to_b", "b_to_a"}
                    and all(isinstance(v, str) and v.strip() for v in item.values())
                    and item["a_to_b"].strip() != item["b_to_a"].strip(), "Explain both independent needs")
            a, b = item["a"], item["b"]
            require((a, b) not in existing and (b, a) not in existing,
                    "Never add a reciprocal link against an existing reference; defer the conflict")
            require(not any(x.get("kind") in {"extension", "upstream"} and x.get("card_id") == target
                            for k, target in [(a, b), (b, a)] for x in report["decisions"][k]),
                    "Do not write reverse links for version extensions or upstream handoffs")
            allowed.add(tuple(sorted((a, b))))
        require(allowed == set(map(tuple, report["new_conflicts"])), "Resolve all reciprocal pairs first")
    if args.action == "sign":
        write(receipt, encode(dict(digest=digest(encode([token, exceptions])), exceptions=exceptions)))
        return dict(status="signed", digest=token)
    return None


def finish(root, cards, rows, approval, review):
    require(scan(root) == cards, "Library changed. Recheck from a fresh snapshot.")
    changes = {}
    for key, actions in rows.items():
        result = revised(root, key, cards[key], actions)
        if result:
            path, delta = result
            changes[path] = delta
    token = digest(encode([review, [digest(after) for _, after in changes.values()]]))
    items = [x for actions in rows.values() for x in actions]
    summary = dict(cards=len(cards), changed=len(changes), added=sum("card_id" in x for x in items),
                   edits=sum("before" in x for x in items), deferred=sum("defer" in x for x in items),
                   digest=token)
    preview = STATE / "preview.json"
    data = encode(dict(summary=summary, decisions=rows))
    if approval is None:
        write(preview, data)
        return {**summary, "file": str(preview)}
    require(approval == token and preview.read_bytes() == data, "Preview changed")
    written = []
    try:
        for path, (before, after) in changes.items():
            require(path.read_bytes() == before, f"Concurrent change: {path}")
            write(path, after)
            written.append(path)
        summary["lint"] = knowledge(root, "lint")["phase"]
        summary["index"] = knowledge(root, "reindex")["phase"]
    except BaseException:
        for path in reversed(written):
            before, after = changes[path]
            if path.read_bytes() == after:
                write(path, before)
        raise
    write(STATE / "result.json", encode(summary))
    return summary


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init")
    init.add_argument("root", type=Path)
    init.add_argument("--size", type=int, default=5)
    actions.add_parser("next")
    actions.add_parser("propose").add_argument("file", type=Path)
    actions.add_parser("approve").add_argument("digest")
    actions.add_parser("audit")
    actions.add_parser("reopen").add_argument("batch", type=int)
    signing = actions.add_parser("sign")
    signing.add_argument("digest")
    signing.add_argument("--exceptions", type=Path)
    actions.add_parser("preview")
    actions.add_parser("apply").add_argument("digest")
    args = parser.parse_args()
    require(not STATE.is_symlink(), "Linked state")
    if args.action == "init" and not PLAN.exists():
        root = args.root.resolve(strict=True)
        require(args.size > 0 and not STATE.resolve().is_relative_to(root), "Use a separate work directory and positive batch size")
        drafts = set()
        cards = scan(root, drafts)
        lint = knowledge(root, "lint")
        require(set(lint["data"]["card_ids"]) - drafts == set(cards), "Card inventory differs from lint")
        knowledge(root, "reindex")
        STATE.mkdir(exist_ok=True)
        ids = sorted(cards, key=lambda k: cards[k]["path"])
        batches = [ids[i:i + args.size] for i in range(0, len(ids), args.size)]
        write(PLAN, encode(dict(root=str(root), cards=cards, batches=batches)))
    frozen = PLAN.read_bytes()
    plan = json.loads(frozen)
    snapshot = digest(frozen)
    root, cards = Path(plan["root"]), plan["cards"]
    if args.action == "init":
        require(root == args.root.resolve(), "Wrong review workspace")
    if (STATE / "result.json").exists():
        return {"status": "applied", **load(STATE / "result.json")}
    completed = {}
    if args.action == "reopen":
        require(1 <= args.batch <= len(plan["batches"]), "Unknown batch")
        record = STATE / f"approved-{args.batch}.json"
        os.replace(record, STATE / f"prior-{args.batch}.json")
        (STATE / "signed.json").unlink(missing_ok=True)
        return dict(reopened=args.batch)
    finalizing = args.action in {"audit", "sign", "preview", "apply"}
    for number, batch in enumerate(plan["batches"], 1):
        record = STATE / f"approved-{number}.json"
        if record.exists():
            if finalizing:
                approved = load(record)
                rows = approved["rows"]
                require(approved["digest"] == digest(encode([snapshot, number, rows])),
                        f"Approved batch {number} changed")
                validate(rows, batch, cards)
                completed.update(rows)
            continue
        if args.action in {"init", "next"}:
            return dict(batch=number, total=len(plan["batches"]), root=str(root),
                        cards={key: cards[key] for key in batch})
        require(args.action in {"propose", "approve"}, f"Batch {number} is still pending")
        rows = load(args.file if args.action == "propose" else DRAFT)
        validate(rows, batch, cards)
        for key, items in rows.items():
            revised(root, key, cards[key], items)
        token = digest(encode([snapshot, number, rows]))
        if args.action == "propose":
            write(DRAFT, encode(rows))
            return dict(batch=number, digest=token)
        require(args.digest == token, "Proposal changed during review")
        write(record, encode(dict(digest=token, rows=rows)))
        return dict(approved=number, remaining=sum(not (STATE / f"approved-{n}.json").exists()
                                                    for n in range(number + 1, len(plan["batches"]) + 1)))
    if args.action in {"init", "next"}:
        return {"status": "ready", "reviewed": len(cards)}
    require(finalizing, "Review complete")
    report = overview(plan, completed)
    token = digest(encode([snapshot, report]))
    checked = sign(report, token, args)
    if checked is not None:
        return checked
    return finish(root, cards, completed, getattr(args, "digest", None),
                  digest((STATE / "signed.json").read_bytes()))


if __name__ == "__main__":
    try:
        print(encode(run()).decode(), end="")
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"Stopped: {exc}")
