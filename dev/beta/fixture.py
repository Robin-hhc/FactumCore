"""Only run on the Linux execution host. Build a disposable pair of Git fixtures."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
from quality_fixture import build_case, FIXTURE_ROOT


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", *args],
                                   text=True, timeout=30).strip()


def write_state(root, phase, data):
    with (root / (phase + ".json")).open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def markdown_seed(repo):
    """Use the existing code evidence and the short Markdown equivalents for L4/L5."""
    library = repo / "library"
    raw = library / "docs-raw/specs"
    cards = library / "knowledge"
    keep = "tx-profile1-peer-busy.md"
    selected = next(cards.rglob(keep))
    # Only called on a just-created fixture; preserve business files in the source checkout.
    for card in cards.rglob("*.md"):
        if card.name not in (keep, "README.md", "index.md", "AGENTS.md"):
            card.unlink()
    text = selected.read_text(encoding="utf8")
    if text.count("  page_start: 1\n  page_end: 1") != 1 or "evidence_version:" not in text:
        raise ValueError("Update the Markdown conversion oracle for the new seed")
    text = text.replace("  page_start: 1\n  page_end: 1", "  section: 统一队列水位控制替代独立准入与 busy 确认")
    selected.write_text(re.sub(r"\[([^\]\n]+)\]\(\.\.[^)\n]+\)", r"\1", text), encoding="utf8")
    ledger = library / "governance/sources.lock.yaml"
    info = json.loads(ledger.read_text(encoding="utf8"))
    info["resources"] = [r for r in info["resources"] if r["source_id"] != "doc-49ff4873a0f41562da99"]
    (raw / "profile2-parameters.xlsx").unlink()
    changed = []
    for row in info["resources"]:
        if row["kind"] != "raw":
            continue
        old = library / row["path"]
        if old.name not in ("baseline-handbook.docx", "profile2-change.pdf") or old.parent != raw:
            raise ValueError("Unexpected source in seed")
        new = old.with_suffix(".md")
        new.write_bytes((FIXTURE_ROOT / "canonical" / (old.stem + ".canonical.md")).read_bytes())
        old.unlink()
        row.update(path=new.relative_to(library).as_posix(), processed_hash=digest(new))
        changed.append(row)
    if len(changed) != 2:
        raise ValueError("Expected two historical sources")
    ledger.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def baseline(repo):
    git(repo, "init", "--quiet", "--initial-branch=master")
    git(repo, "config", "--local", "user.name", "OpenFlow Beta Acceptance")
    git(repo, "config", "--local", "user.email", "beta@example.invalid")
    git(repo, "config", "--local", "core.hooksPath", "/dev/null")
    if repo.name == "library":
        (repo / ".gitignore").write_text(
            "/artifacts/**\n!/artifacts/README.md\n/.build/**\n!/.build/README.md\n/.scratch/\n", encoding="utf8")
        git(repo, "add", "docs-raw")
        git(repo, "commit", "-m", "Freeze weekly source documents")
        ledger = repo / "governance/sources.lock.yaml"
        data = json.loads(ledger.read_text(encoding="utf8"))
        for row in data["resources"]:
            if row["kind"] == "raw" and row.get("processed_exists"):
                if digest(repo / row["path"]) != row["processed_hash"]:
                    raise ValueError("Unexpected source hash")
                row["source_commit"] = git(repo, "rev-parse", "HEAD")
        ledger.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    git(repo, "add", "--all")
    git(repo, "commit", "-m", "Freeze weekly " + repo.name)
    # repo status expects the base ref even for a local-only fixture. No remote URL.
    git(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    return git(repo, "rev-parse", "HEAD")


def prepare(root):
    if not root.is_absolute() or root.resolve() != root:
        raise ValueError("Use a new absolute Linux path without links")
    root.mkdir(parents=True, mode=0o700)
    owner = {"root": str(root), "repositories": {}}
    for name in ("a", "b"):
        repo = root / name
        # The quality suite uses a monorepo. The commit Skill needs an independent Git root.
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            seed = Path(tmp) / "seed"
            build_case("query-profile1", seed)
            for kind in ("code", "library"):
                shutil.copytree(seed / kind, repo / kind)
        if name == "a":
            markdown_seed(repo)
        owner["repositories"][name] = {
            "commit": baseline(repo / "library"), "codeCommit": baseline(repo / "code"),
            "code": digest(repo / "code/tx_runtime.c"),
            "ledger": digest(repo / "library/governance/sources.lock.yaml")}
    # The operator uploads this through the browser. It is not pre-ingested.
    (root / "weekly.md").write_text(
        "# Sirius 交接台\n\n值班人员应在交接单的第一行填写 SIRIUS-BETA，交接人须在 19 分钟内确认。"
        "缺少识别码时退回补填，不能直接确认。\n", encoding="utf8")
    write_state(root, "fixture", owner)


def change(root, phase):
    repo = root / "a"
    code = repo / "code/tx_runtime.c"
    owner = json.loads((root / "fixture.json").read_text())
    if (root.resolve() != root or owner.get("root") != str(root) or code.resolve() != code
            or not (code.parent / ".git").is_dir() or (code.parent / ".git").is_symlink()
            or git(code.parent, "remote") or git(code.parent, "rev-parse", "--show-toplevel") != str(code.parent)):
        raise ValueError("Not an isolated beta fixture")
    if (root / (phase + ".json")).exists():
        raise ValueError("Preserve existing evidence; do not replay a mutation")
    if phase == "relocate":
        before = owner["repositories"]["a"]["code"]
        replacement = b"// Weekly acceptance: line shift only.\n\n" + code.read_bytes()
    elif phase == "semantic":
        before = json.loads((root / "relocate.json").read_text())["after"]
        macro = b"#define PEER_BUSY_ACK_MS_V1 80u"
        if code.read_bytes().count(macro) != 1:
            raise ValueError("Expected one original timeout macro")
        replacement = code.read_bytes().replace(macro, macro.replace(b"80u", b"84u"))
    else:
        raise ValueError("Unknown phase")
    if digest(code) != before:
        raise ValueError("Unplanned code changes in the fixture")
    code.write_bytes(replacement)
    write_state(root, phase, {"before": before, "after": digest(code)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "relocate", "semantic"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        sys.exit("Run on the Linux execution host, never on a Windows drive")
    existing = next(p for p in (args.root, *args.root.parents) if p.exists())
    fs_type = subprocess.check_output(["findmnt", "-n", "-o", "FSTYPE", "-T", str(existing)], text=True).strip()
    if fs_type in {"9p", "drvfs", "cifs", "smb3", "fuse.sshfs"}:
        sys.exit("Put the test repositories on the Linux execution host's filesystem")
    for key in list(os.environ):
        if key.startswith("GIT_"):
            os.environ.pop(key)
    os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    if args.phase == "prepare":
        prepare(args.root)
    else:
        change(args.root, args.phase)
    print(args.phase, args.root)
