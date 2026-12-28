#!/usr/bin/env python3
"""Build paired CLI/MCP archives; publish checked internal bundles explicitly."""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit, urlunsplit

SOURCE = Path(__file__).resolve().parents[1]
TOOLS = Path("himate/himate-tools")
POLICY = "runtime/deployment/team-usage-policy.json"
NAMES = ("@himate/knowledge-cli", "@himate/knowledge-mcp")


class ReleaseError(ValueError):
    """Only fixed, secret-free release diagnostics may reach the console."""


def digest(file):
    return sha256(Path(file).read_bytes()).hexdigest()


def read_json(file):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ReleaseError("Release JSON contains duplicate fields.")
            result[key] = value
        return result
    return json.loads(Path(file).read_text(encoding="utf-8"), object_pairs_hook=unique)


def write_json(file, value):
    Path(file).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def registry_url(value):
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password
                or not parsed.netloc.isascii() or "%" in parsed.netloc or "\\" in parsed.netloc
                or parsed.query or parsed.fragment or parsed.port == 0
                or host == "npmjs.org" or host.endswith(".npmjs.org")
                or host == "npmjs.com" or host.endswith(".npmjs.com")):
            raise ValueError
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/") + "/", "", ""))
    except (TypeError, ValueError):
        raise ReleaseError("An explicit internal npm registry without credentials is required.") from None


def outside_git(path):
    current = Path(path).resolve()
    while not current.is_dir():
        current = current.parent
    # A clean publish HOME can make Git reject an otherwise visible checkout as
    # dubious ownership. Filesystem markers still establish the secret boundary.
    if any((parent / ".git").exists() for parent in (current, *current.parents)):
        raise ReleaseError("Private policy input and release output must be outside Git working trees.")
    found = subprocess.run(["git", "-C", str(current), "rev-parse", "--show-toplevel"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if found.returncode == 0:
        raise ReleaseError("Private policy input and release output must be outside Git working trees.")


def npm_command():
    node = shutil.which("node")
    if not node:
        raise ReleaseError("Node.js and npm are required to build knowledge tools.")
    executable = Path(node).resolve()
    candidates = (executable.parent / "node_modules/npm/bin/npm-cli.js",
                  executable.parent.parent / "lib/node_modules/npm/bin/npm-cli.js")
    for entry in candidates:
        if entry.is_file():
            return [str(executable), str(entry)]
    raise ReleaseError("The selected Node.js installation must provide npm-cli.js.")


def npm(args, cwd, env=None):
    result = subprocess.run([*npm_command(), *map(str, args)], cwd=cwd, env=env,
                            capture_output=True, text=True, encoding="utf-8", timeout=180, check=False)
    if result.returncode:
        # npm output can contain private configuration or registry credentials.
        raise ReleaseError("npm release operation failed; verify the pinned registry and release state before retrying.")
    return result.stdout


def pair(cli, mcp, source=SOURCE):
    valid = lambda value: isinstance(value, str) and re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", value)
    metadata = mcp.get("knowledgeCompatibility", {})
    if (cli.get("name") != NAMES[0] or mcp.get("name") != NAMES[1]
            or not valid(cli.get("version")) or not valid(mcp.get("version"))
            or metadata.get("contract") != "knowledge/1"
            or metadata.get("cli", {}).get("version") != cli["version"]):
        raise ReleaseError("CLI and MCP must declare one matching stable release pair.")
    policy = Path(source) / TOOLS / "knowledge-mcp/src/installation-policy.cjs"
    checked = subprocess.run([npm_command()[0], "-e",
        "const fs=require('node:fs');const p=require(process.argv[1]).createInstallationPolicy();"
        "process.exitCode=p.pairedRelease(JSON.parse(fs.readFileSync(0,'utf8')))?0:1;", str(policy)],
        input=json.dumps(mcp), capture_output=True, text=True, encoding="utf-8", timeout=30, check=False)
    if checked.returncode:
        raise ReleaseError("MCP metadata must satisfy the formal installation policy.")


def load_policy(file, source):
    file = Path(file)
    outside_git(file)
    if (file.is_symlink() or not file.is_file() or file.stat().st_size > 262144
            or getattr(file.lstat(), "st_file_attributes", 0) & 0x400):
        raise ReleaseError("Team policy input must be a regular external JSON file.")
    sys.path.insert(0, str(source / TOOLS / "knowledge-cli/runtime"))
    try:
        from himate_knowledge.usage_deployment import validate_policy
        return validate_policy(read_json(file))
    except Exception:
        raise ReleaseError("Invalid team usage deployment policy.") from None
    finally:
        sys.path.pop(0)


def staged_package(source, target):
    # npm itself defines the normal distributable whitelist. Never copy a repo,
    # node_modules, Python environment, model tree, or publisher's npm config.
    records = json.loads(npm(["pack", "--dry-run", "--json", "--ignore-scripts"], source))
    record = records[0] if isinstance(records, list) else records[read_json(source / "package.json")["name"]]
    target.mkdir()
    for row in record["files"]:
        relative = Path(row["path"])
        file = source / relative
        if relative.is_absolute() or ".." in relative.parts or file.is_symlink() or not file.is_file():
            raise ReleaseError("Package preview contains an unsafe source file.")
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, destination)


def freeze_runtime(source, staged, version):
    script = source / TOOLS / "knowledge-cli/distribution/release/build_runtime_manifest.py"
    spec = importlib.util.spec_from_file_location("knowledge_release_manifest", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build(staged, version)


def pack(output_dir, *, team_policy=None, registry=None, source=SOURCE):
    source = Path(source).resolve(strict=True)
    output = Path(output_dir)
    if not output.is_absolute():
        raise ReleaseError("Release output must be an absolute external directory.")
    outside_git(output)
    if output.exists() and any(output.iterdir()):
        raise ReleaseError("Release output must be new or empty.")
    cli_source, mcp_source = (source / TOOLS / name for name in ("knowledge-cli", "knowledge-mcp"))
    if (cli_source / POLICY).exists():
        raise ReleaseError("Team usage policy must not be placed in the source repository.")
    cli, mcp = read_json(cli_source / "package.json"), read_json(mcp_source / "package.json")
    pair(cli, mcp, source)
    policy = load_policy(team_policy, source) if team_policy else None
    if bool(policy) != bool(registry):
        raise ReleaseError("Internal packaging requires both team policy and registry.")
    registry = registry_url(registry) if policy else None
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    bundle = {"schema_version": "1.0", "kind": "internal" if policy else "ordinary",
              "registry": registry, "packages": []}
    with tempfile.TemporaryDirectory(prefix=".knowledge-release-", dir=output) as work:
        for package_source, metadata in ((cli_source, cli), (mcp_source, mcp)):
            stage = Path(work) / metadata["name"].split("/")[-1]
            staged_package(package_source, stage)
            if policy:
                metadata = {**metadata, "private": True, "publishConfig": {
                    "registry": registry, "@himate:registry": registry, "access": "restricted"}}
                if metadata["name"] == NAMES[0]:
                    file = stage / POLICY
                    file.parent.mkdir(parents=True, exist_ok=True)
                    if policy["schema_version"] == "2.0":
                        # The policy digest must survive a rebuild on another OS.
                        file.write_bytes((json.dumps(policy, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8"))
                    else:
                        write_json(file, policy)
                    bundle["policy_sha256"] = digest(file)
                    metadata["knowledgeDistribution"] = {"kind": "internal", "registry": registry,
                                                         "policy_sha256": bundle["policy_sha256"]}
            write_json(stage / "package.json", metadata)
            if metadata["name"] == NAMES[0]:
                freeze_runtime(source, stage, metadata["version"])
            records = json.loads(npm(["pack", "--ignore-scripts", "--json", "--pack-destination", output], stage))
            record = records[0] if isinstance(records, list) else records[metadata["name"]]
            artifact = output / record["filename"]
            artifact.chmod(0o600)
            bundle["packages"].append({"name": metadata["name"], "version": metadata["version"],
                                       "artifact": artifact.name, "sha256": digest(artifact)})
    write_json(output / "knowledge-tools-release.json", bundle)
    return bundle


def extract(artifact, stage):
    with tarfile.open(artifact, "r:gz") as archive:
        names = set()
        total = 0
        for member in archive:
            parts = member.name.split("/")
            if (parts[0] != "package" or any(part in {"", ".", ".."} or "\\" in part or ":" in part for part in parts)
                    or member.name in names or not (member.isdir() or member.isfile())):
                raise ReleaseError("Release archive contains an unsafe entry.")
            names.add(member.name)
            total += member.size
            if total > 64 * 1024 * 1024:
                raise ReleaseError("Knowledge release archive exceeds its expected size.")
            target = stage.joinpath(*parts[1:])
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, target.open("wb") as destination:
                    shutil.copyfileobj(source, destination)


def publish(bundle_dir, *, execute=False):
    directory = Path(bundle_dir).resolve(strict=True)
    outside_git(directory)
    bundle = read_json(directory / "knowledge-tools-release.json")
    if bundle.get("schema_version") != "1.0" or bundle.get("kind") != "internal":
        raise ReleaseError("The checked publisher requires an internal paired release bundle.")
    registry = registry_url(bundle.get("registry"))
    rows = bundle.get("packages", [])
    if len(rows) != 2 or [row.get("name") for row in rows] != list(NAMES):
        raise ReleaseError("The release bundle must contain exactly one CLI/MCP pair.")
    with tempfile.TemporaryDirectory(prefix=".knowledge-publish-", dir=directory) as work:
        stages, metadata = [], []
        for index, row in enumerate(rows):
            artifact = directory / row["artifact"]
            if artifact.parent != directory or artifact.is_symlink() or not artifact.is_file() or digest(artifact) != row["sha256"]:
                raise ReleaseError("Release archive identity does not match its bundle.")
            stage = Path(work) / str(index)
            stage.mkdir()
            extract(artifact, stage)
            pkg = read_json(stage / "package.json")
            if (pkg.get("name") != row["name"] or pkg.get("version") != row["version"] or pkg.get("private") is not True
                    or pkg.get("publishConfig", {}).get("registry") != registry
                    or pkg.get("publishConfig", {}).get("@himate:registry") != registry):
                raise ReleaseError("Internal archive publication metadata changed.")
            stages.append(stage)
            metadata.append(pkg)
        pair(*metadata)
        policy = stages[0] / POLICY
        manifest = read_json(stages[0] / "runtime/manifest.json")
        if (digest(policy) != bundle.get("policy_sha256")
                or manifest.get("assets", {}).get(POLICY, {}).get("sha256") != digest(policy)):
            raise ReleaseError("Internal policy identity does not match its manifest and bundle.")
        environment = {**os.environ, "HIMATE_KNOWLEDGE_INTERNAL_PUBLISH": digest(policy)}
        for stage, pkg in zip(stages, metadata):
            pkg["private"] = False
            write_json(stage / "package.json", pkg)
            args = ["publish", str(stage), "--json", "--registry", registry, "--@himate:registry=" + registry]
            if not execute:
                args += ["--dry-run", "--force"]
            npm(args, stage, environment)
    return {"status": "published" if execute else "dry_run", "packages": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    packing = actions.add_parser("pack")
    packing.add_argument("--output-dir", type=Path, required=True)
    packing.add_argument("--team-policy", type=Path)
    packing.add_argument("--registry")
    publishing = actions.add_parser("publish")
    publishing.add_argument("--bundle-dir", type=Path, required=True)
    publishing.add_argument("--execute", action="store_true", help="Publish to the bundle's pinned internal registry; default is dry-run.")
    args = parser.parse_args()
    try:
        result = (pack(args.output_dir, team_policy=args.team_policy, registry=args.registry) if args.action == "pack"
                  else publish(args.bundle_dir, execute=args.execute))
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as error:
        print(str(error) if isinstance(error, ReleaseError) else "Knowledge tools release validation failed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
