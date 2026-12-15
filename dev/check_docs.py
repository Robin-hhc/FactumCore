"""Check Markdown targets against Git paths and standalone delivery boundaries."""

from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
import unicodedata
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt


ROOT = Path(__file__).resolve().parents[1]
CLI = "himate/himate-tools/knowledge-cli/"
MODEL = CLI + "distribution/models/"
TEMPLATE = CLI + "runtime/governance/templates/index.md"
PARSER = MarkdownIt("commonmark").enable("table")


def boundary(path):
    """The subtree a reader actually gets, not the whole development checkout."""
    parts = path.split("/")
    if path.startswith(MODEL):
        return MODEL
    if path.startswith(("himate/himate-skills/skills/", "himate/himate-skills/workflows/")):
        return "/".join(parts[:4]) + "/"
    if path.startswith("himate/himate-tools/") and len(parts) > 3:
        return "/".join(parts[:3]) + "/"
    if path.startswith("himate/"):
        return "/".join(parts[:2]) + "/"
    return ""


def parse(text):
    anchors, links = set(), []
    tokens = PARSER.parse(text)
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            title = "".join(child.content for child in tokens[index + 1].children
                            if child.type in ("text", "code_inline"))
            base = "".join(c for c in title.strip().lower().replace(" ", "-")
                           if c in "-_" or unicodedata.category(c)[0] in "LMN")
            anchor, i = base, 0
            while anchor in anchors:
                i += 1
                anchor = f"{base}-{i}"
            anchors.add(anchor)
        if token.type == "inline":
            for item in token.children:
                if item.type in ("link_open", "image"):
                    links.append((token.map[0] + 1, item.attrGet("src" if item.type == "image" else "href")))
    return anchors, links


def check(files, read):
    docs = {p: parse(read(p)) for p in sorted(files) if p.lower().endswith(".md")}
    directories = {str(parent) for p in files for parent in PurePosixPath(p).parents}
    errors, count = [], 0
    for source, (_, links) in docs.items():
        for line, raw in links:
            link = urlsplit(raw)
            if link.scheme in {"http", "https", "mailto"} or link.netloc:
                continue
            path, anchor = unquote(link.path), unquote(link.fragment)
            if source == TEMPLATE and path == "{{relative_path}}":
                continue
            count += 1
            target = posixpath.normpath(posixpath.join(posixpath.dirname(source), path)) if path else source
            if target in directories and target + "/README.md" in files:
                target += "/README.md"
            error = None
            if target not in files and target not in directories:
                error = "missing target"
            elif not (target + "/").startswith(boundary(source)):
                error = "outside standalone package"
            elif anchor:
                lines = re.fullmatch(r"L(\d+)(?:-L?(\d+))?", anchor)
                if lines and target in files:
                    first, last = lines.groups()
                    if not 1 <= int(first) <= int(last or first) <= len(read(target).splitlines()):
                        error = "invalid line range"
                elif target in docs and anchor not in docs[target][0]:
                    error = "missing heading"
            if error:
                errors.append(f"{source}:{line}: {error}: {unquote(raw)}")
    return len(docs), count, errors


def main():
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
    ).decode("utf-8").split("\0")
    files = {p for p in paths if p and (ROOT / p).is_file()}
    docs, count, errors = check(files, lambda p: (ROOT / p).read_text(encoding="utf-8-sig"))
    for error in errors:
        print(error, file=sys.stderr)
    print(f"{docs} Markdown files, {count} local references, {len(errors)} errors")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
