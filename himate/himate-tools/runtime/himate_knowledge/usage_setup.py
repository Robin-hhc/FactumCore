"""Client reporting installation and read-only diagnostics for setup/doctor."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from . import usage_reporting as reporting, usage_schedule as schedule
from .protocol import NodeError


REPAIR_CODE = "USAGE_REPORTING_SETUP_REQUIRED"
_NEXT = "在同一执行账户运行 knowledge setup；首次启用时提供团队上报配置。"


def _diagnostic(code, message):
    return {"code": code, "message": message, "next_step": _NEXT}


def _blocked(error):
    code = getattr(error, "code", "USAGE_REPORTING_UNAVAILABLE")
    # Do not serialize configuration or low-level database/network exceptions.
    message = (str(error) if isinstance(error, NodeError) else
               "无法读取统计上报配置，请检查执行账户的工具状态目录。")
    return {"status": "blocked", "required": True, "configured": False,
            "profiles": [], "diagnostics": [_diagnostic(code, message)]}


def _profiles(tool_root, root, request):
    if request is not None and root is None:
        raise NodeError("INVALID_USAGE_REQUEST", "首次配置统计上报需要指定实际知识根。")
    with reporting._db(tool_root) as db:
        rows = list(db.execute("SELECT root_key,root,config FROM profiles ORDER BY root_key")) if db else []
    if not rows and request is None:
        return []
    selected = Path(root).resolve(strict=True) if root is not None else None
    key = reporting.usage.root_key(selected) if selected is not None else None
    entries = []
    for row in rows:
        if key is not None and row["root_key"] != key:
            continue
        config = reporting._configuration({}, json.loads(row["config"]))
        entries.append({"key": row["root_key"], "root": row["root"], "config": config,
                        "saved": config, "configure": False})
    if selected is not None and (entries or request is not None):
        selected = reporting._root(selected)
    if request is not None:
        previous = entries[0]["config"] if entries else None
        desired = reporting._configuration(request, previous)
        entries = [{"key": key, "root": str(selected), "config": desired,
                    "saved": previous, "configure": desired != previous}]
    return entries


def _safe_profile(entry):
    config = entry["config"]
    return {"knowledge_root": entry["root"], "configured": entry["saved"] is not None,
            "configuration": {key: value for key, value in config.items() if key != "token"},
            "token_configured": bool(config["token"]),
            "status": "disabled" if not config["enabled"] else "manual" if not config["schedule"] else "ready"}


def _inspect(tool_root, root, request):
    entries = _profiles(tool_root, root, request)
    if not entries:
        return {"status": "not_configured", "required": False, "configured": False,
                "profiles": [], "diagnostics": []}, entries
    profiles = [_safe_profile(entry) for entry in entries]
    active = [entry for entry in entries if entry["config"]["enabled"]]
    automated = [entry for entry in active if entry["config"]["schedule"]]
    result = {"status": "ready" if automated else "manual" if active else "disabled",
              "required": bool(active), "configured": all(p["configured"] for p in profiles),
              "profiles": profiles, "diagnostics": []}
    if any(entry["configure"] for entry in entries):
        result["status"] = "needs_setup"
        result["required"] = True
        result["diagnostics"].append(_diagnostic(REPAIR_CODE, "统计上报配置尚未安装或需要更新。"))
    # New desired profiles cannot have an owned task receipt yet. Configuration
    # install checks native ownership before creating/replacing any task.
    if automated and all(entry["saved"] is not None for entry in automated):
        state = schedule.run("status", tool_root)
        result["schedule"] = {key: value for key, value in state.items() if key not in {"argv", "content"}}
        healthy = all(state.get(key) is True for key in
                      ("installed", "matches_registration", "enabled", "daily", "matches_time", "current_entry"))
        # One account has one daily clock. Existing roots may retain an older
        # preference after another root updated the shared task.
        if request is not None and "time" in request:
            healthy = healthy and state.get("time") == entries[0]["config"]["time"]
        if not healthy:
            result["status"] = "needs_setup"
            result["diagnostics"].append(_diagnostic(REPAIR_CODE, "统计上报每日任务缺失、未启用或与当前安装不一致。"))
    return result, entries


def inspect_reporting(tool_root, root=None, request=None):
    """Inspect saved/desired client configuration without writes or network I/O."""
    try:
        return _inspect(tool_root, root, request)[0]
    except (NodeError, OSError, sqlite3.Error, ValueError, TypeError, KeyError) as error:
        return _blocked(error)


def _initial_upload(tool_root, entries):
    results = []
    for entry in entries:
        config = entry["config"]
        if not config["enabled"]:
            continue
        root = Path(entry["root"])
        try:
            identity = {key: config[key] for key in ("knowledge_base_id", "knowledge_base_name", "environment")}
            if not reporting.export_snapshots(root, tool_root, identity)["snapshots"]:
                results.append({"knowledge_base_id": config["knowledge_base_id"], "status": "no_data"})
                continue
            uploaded = reporting.upload(root, tool_root)
            results.append({"knowledge_base_id": config["knowledge_base_id"],
                            **uploaded, "status": "deferred" if uploaded["status"] == "failed" else "uploaded"})
        except (NodeError, OSError, sqlite3.Error, ValueError, TypeError, KeyError):
            results.append({"knowledge_base_id": config["knowledge_base_id"], "status": "deferred",
                            "error": "USAGE_UPLOAD_FAILED", "retry": "next_daily_run_or_manual_upload"})
    statuses = {item["status"] for item in results}
    status = "deferred" if "deferred" in statuses else "uploaded" if "uploaded" in statuses else "no_data"
    return {"status": status, "results": results}


def prepare_reporting(tool_root, root=None, request=None):
    """Configure or repair the single account task, then recheck local readiness."""
    try:
        before, entries = _inspect(tool_root, root, request)
        if before["status"] != "needs_setup":
            return {**before, "changed": False}
        configured = any(entry["configure"] for entry in entries)
        if configured:
            # A supplied configuration is always root-specific. Existing
            # configure owns validation, secret persistence and daily task setup.
            reporting.configure(Path(entries[0]["root"]), tool_root, request)
        else:
            automated = [entry for entry in entries if entry["config"]["enabled"] and entry["config"]["schedule"]]
            if automated:
                clock = before.get("schedule", {}).get("time") or automated[0]["config"]["time"]
                if request is not None and "time" in request:
                    clock = entries[0]["config"]["time"]
                with reporting._lease(tool_root):
                    schedule.run("install", tool_root, time=clock)
        after, final_entries = _inspect(tool_root, root, None)
        if after["status"] in {"needs_setup", "blocked"}:
            return {**after, "changed": True}
        return {**after, "changed": True, "initial_upload": _initial_upload(tool_root, final_entries)}
    except (NodeError, OSError, sqlite3.Error, ValueError, TypeError, KeyError) as error:
        return {**_blocked(error), "changed": False}
