"""Optional, manifest-bound team reporting policy; no work on query paths."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

POLICY_ASSET = "runtime/deployment/team-usage-policy.json"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def _error(code="USAGE_DEPLOYMENT_INVALID"):
    from .protocol import NodeError
    return NodeError(code, "Team reporting deployment policy is invalid or cannot be verified; ask its publisher to repair it.")


def validate_policy(value):
    """Pure, stdlib-only schema validation, also used by the private packager."""
    from .usage_reporting import _configuration
    try:
        if not isinstance(value, dict):
            raise ValueError()
        version = value.get("schema_version")
        keys = {"schema_version", "policy_id", "revision", "usage_reporting"}
        if version == "1.0":
            keys.add("knowledge_bases")
        if version not in ("1.0", "2.0") or set(value) != keys:
            raise ValueError()
        if not isinstance(value["policy_id"], str) or not _ID.fullmatch(value["policy_id"]):
            raise ValueError()
        if type(value["revision"]) is not int or not 1 <= value["revision"] <= 9007199254740991:
            raise ValueError()
        common = value["usage_reporting"]
        allowed = ("collector_url", "token", "enabled", "schedule", "time", "environment")
        if not isinstance(common, dict) or set(common).difference(allowed):
            raise ValueError()
        if any(re.search(r"<[^>]+>|\$\{[^}]+\}", common[key]) for key in ("collector_url", "token")):
            raise ValueError()
        if version == "2.0":
            config = _configuration({**common, "knowledge_base_id": "validation"}, None)
            return {**value, "usage_reporting": {key: config[key] for key in allowed}}
        bases = value["knowledge_bases"]
        if not isinstance(bases, dict) or not 1 <= len(bases) <= 256:
            raise ValueError()
        normalized = {}
        for workspace, identity in bases.items():
            if not isinstance(workspace, str) or not _ID.fullmatch(workspace) or not isinstance(identity, dict) or set(identity) != {"knowledge_base_id", "knowledge_base_name"}:
                raise ValueError()
            config = _configuration({**common, **identity}, None)
            normalized[workspace] = {key: config[key] for key in ("knowledge_base_id", "knowledge_base_name")}
        return {**value, "usage_reporting": {key: config[key] for key in allowed}, "knowledge_bases": normalized}
    except Exception as error:
        raise _error() from None


def _ordinary(path):
    info = path.lstat()
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise _error()
    return info


def load_policy(tool_root):
    """Return a verified policy plus its raw-byte digest, or None for ordinary releases."""
    root = Path(tool_root)
    target, manifest = root / POLICY_ASSET, root / "runtime/manifest.json"
    exists = target.exists() or target.is_symlink()
    try:
        if manifest.exists() and (_ordinary(manifest).st_size > 4 * 1024 * 1024 or not manifest.is_file()):
            raise _error()
        data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    except (OSError, ValueError):
        if exists:
            raise _error() from None
        return None
    assets = data.get("assets", {}) if isinstance(data, dict) else None
    if not isinstance(assets, dict):
        if exists:
            raise _error()
        return None
    asset = assets.get(POLICY_ASSET)
    if not exists and asset is None:
        return None
    try:
        for folder in (root, root / "runtime", target.parent):
            _ordinary(folder)
        if not isinstance(asset, dict) or not re.fullmatch(r"[a-f0-9]{64}", asset.get("sha256", "")):
            raise _error()
        info = _ordinary(target)
        if not target.is_file() or info.st_size > 262144:
            raise _error()
        content = target.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != asset["sha256"]:
            raise _error()
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError()
                result[key] = value
            return result
        policy = validate_policy(json.loads(content.decode("utf-8"), object_pairs_hook=unique))
        return {**policy, "digest": digest}
    except Exception:
        raise _error() from None


def target_configuration(policy, root):
    """Use a root's exact leaf name for v2. Keep v1 workspace mappings for old releases."""
    from .protocol import load_yaml
    from .usage_reporting import _configuration, _root
    try:
        root = _root(root)
        config_file = root / "config.yml"
        if _ordinary(config_file).st_size > 1024 * 1024:
            raise ValueError()
        config = load_yaml(config_file.read_bytes())
        workspace = config.get("workspace_id") if isinstance(config, dict) else None
        if policy["schema_version"] == "2.0":
            if not isinstance(workspace, str) or not workspace.strip():
                raise ValueError()
            scope = {"knowledge_base_id": root.name, "knowledge_base_name": root.name, "identity_mode": "folder"}
            return _configuration(policy["usage_reporting"], scope), workspace
        identity = policy["knowledge_bases"].get(workspace) if isinstance(workspace, str) else None
        return (_configuration({**policy["usage_reporting"], **identity}, None), workspace) if identity else (None, workspace)
    except Exception as error:
        from .protocol import NodeError
        if isinstance(error, NodeError) and error.code in {"USAGE_REPORTING_REMOTE_REQUIRED", "KNOWLEDGE_ROOT_INVALID"}:
            raise
        raise _error("USAGE_DEPLOYMENT_ROOT_UNAVAILABLE") from None


def check_revision(policy, saved):
    if saved and policy["revision"] < saved["revision"]:
        raise _error("USAGE_DEPLOYMENT_ROLLBACK")
    if saved and policy["revision"] == saved["revision"] and policy["digest"] != saved["digest"]:
        raise _error("USAGE_DEPLOYMENT_REVISION_CONFLICT")
