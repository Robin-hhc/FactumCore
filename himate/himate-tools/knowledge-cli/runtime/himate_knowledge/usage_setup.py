"""Client reporting installation and read-only diagnostics for setup/doctor."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from . import usage_reporting as reporting, usage_schedule as schedule, usage_deployment as deployment
from .protocol import NodeError


REPAIR_CODE = "USAGE_REPORTING_SETUP_REQUIRED"
_NEXT = "在同一执行账户运行 knowledge setup；首次启用时提供团队上报配置。"


def _diagnostic(code, message):
    next_step = "请更新维护者提供的内部工具发行；策略内容或版本冲突需由发布者修复。" if code.startswith("USAGE_DEPLOYMENT_") else _NEXT
    return {"code": code, "message": message, "next_step": next_step}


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
        owned = reporting._deployment_state(tool_root)[0].get(key)
        entries = [{"key": key, "root": str(selected), "config": desired,
                    "saved": previous, "configure": desired != previous or bool(owned)}]
    return entries


def _safe_profile(entry):
    config = entry["config"]
    return {"knowledge_root": entry["root"], "configured": entry["saved"] is not None,
            "configuration": {key: value for key, value in config.items() if key != "token"},
            "token_configured": bool(config["token"]),
            "status": "disabled" if not config["enabled"] else "manual" if not config["schedule"] else "ready"}


def _inspect_legacy(tool_root, root, request):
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


def _healthy_task(state, clock=None):
    return all(state.get(key) is True for key in
               ("installed", "matches_registration", "enabled", "daily", "matches_time", "current_entry")) and (
                   clock is None or state.get("time") == clock)


def _inspect_policy(tool_root, root, policy):
    rows = _profiles(tool_root, None, None)
    owners, policies = reporting._deployment_state(tool_root)
    selected = reporting._root(root) if root is not None else None
    key = reporting.usage.root_key(selected) if selected is not None else None
    entries = [entry for entry in rows if key is None or entry["key"] == key]
    if selected is not None and not entries:
        entries = [{"key": key, "root": str(selected), "saved": None, "config": None, "configure": False}]
    for entry in entries:
        owner = owners.get(entry["key"])
        status = "manual_preserved" if entry["saved"] and not owner else (
            "foreign_preserved" if owner and owner["policy_id"] != policy["policy_id"] else None)
        # A deleted checkout must not block upgrades for other projects. Keep
        # the original profile and migration evidence if it later returns.
        if status is None and selected is None and reporting.registered_root_missing(entry["root"], entry["key"]):
            status = "root_missing"
        if status is None:
            desired, workspace = deployment.target_configuration(policy, Path(entry["root"]))
            status = "not_applicable" if desired is None else "applied"
            if desired is not None:
                deployment.check_revision(policy, policies.get(policy["policy_id"]))
                deployment.check_revision(policy, owner)
                metadata = {"root_key": entry["key"], "policy_id": policy["policy_id"],
                            "revision": policy["revision"], "digest": policy["digest"], "workspace_id": workspace}
                entry.update(config=desired, configure=desired != entry["saved"] or owner != metadata,
                             metadata=metadata, policy=policy)
                if entry["configure"]:
                    status = "needs_setup"
        entry["deployment_status"] = status
    managed = [entry for entry in entries if "metadata" in entry]
    protected = [entry for entry in rows if entry["config"]["enabled"] and entry["config"]["schedule"] and (
        entry["key"] not in owners or owners[entry["key"]]["policy_id"] != policy["policy_id"])]
    profiles = [{**_safe_profile(entry), "deployment": {"status": entry["deployment_status"]}}
                for entry in entries if entry["config"] is not None]
    active = [entry for entry in entries if entry["config"] and entry["config"]["enabled"]]
    automated = [entry for entry in active if entry["config"]["schedule"]]
    state = schedule.run("status", tool_root) if any(entry["config"]["enabled"] and entry["config"]["schedule"] for entry in rows) else {}
    clock = policy["usage_reporting"]["time"]
    time_source = "policy"
    if protected:
        if state.get("time"):
            clock, time_source = state["time"], "existing_shared_task"
        else:
            clock, time_source = protected[0]["config"]["time"], "preserved_profile"
    nested_status = "needs_setup" if any(entry["configure"] for entry in managed) else "applied" if managed else (
        entries[0]["deployment_status"] if entries else "awaiting_knowledge_root")
    result = {"status": "ready" if automated else "manual" if active else "disabled" if profiles else "not_configured",
              "required": bool(active), "configured": bool(profiles) and all(p["configured"] for p in profiles),
              "profiles": profiles, "diagnostics": [],
              "deployment": {"policy_id": policy["policy_id"], "revision": policy["revision"],
                             "status": nested_status, "applied": bool(managed) and not any(e["configure"] for e in managed),
                             "effective_time": clock, "time_source": time_source,
                             "profiles": [{"knowledge_root": entry["root"], "status": entry["deployment_status"],
                                           "applied": "metadata" in entry and not entry["configure"]} for entry in entries]}}
    if state:
        result["schedule"] = {key: value for key, value in state.items() if key not in {"argv", "content"}}
    if any(entry["configure"] for entry in managed) or (automated and not _healthy_task(state, clock if managed else None)):
        result["status"] = "needs_setup"
        result["required"] = True
        result["deployment"]["applied"] = False
        if managed:
            result["deployment"]["status"] = "needs_setup"
            for profile in result["deployment"]["profiles"]:
                if any(entry["root"] == profile["knowledge_root"] for entry in managed):
                    profile.update(status="needs_setup", applied=False)
        result["diagnostics"].append({**_diagnostic(REPAIR_CODE, "统计上报部署配置或每日任务需要通过 setup 收敛。"),
                                      "next_step": "在同一执行账户运行 knowledge setup；自动检查内置策略和现有任务，无需提供私有配置或 --input。"})
    return result, entries


def _shared(tool_root, request, prepare=False):
    if request is not None:
        return None
    from . import usage_settings
    policy = deployment.load_policy(tool_root)
    with reporting._db(tool_root) as db:
        state = usage_settings.read(db)
    if policy and policy["schema_version"] == "2.0" or state and policy is None:
        return usage_settings.deployment(tool_root, policy, prepare)
    return None


def _inspect(tool_root, root, request):
    policy = deployment.load_policy(tool_root) if request is None else None
    return _inspect_policy(tool_root, root, policy) if policy is not None else _inspect_legacy(tool_root, root, request)


def inspect_reporting(tool_root, root=None, request=None):
    """Inspect saved/desired client configuration without writes or network I/O."""
    try:
        return _shared(tool_root, request) or _inspect(tool_root, root, request)[0]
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
            identity = reporting._snapshot_request(config)
            if (not reporting.export_snapshots(root, tool_root, identity)["snapshots"]
                    and not reporting.upload_status(root, tool_root).get("pending_feedback")):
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


def prepare_reporting(tool_root, root=None, request=None, *, shared_only=False):
    """Configure or repair the single account task, then recheck local readiness."""
    try:
        shared = _shared(tool_root, request, prepare=True)
        if shared:
            return shared
        if shared_only:
            return dict(status="not_configured", required=False, configured=False,
                        changed=False, profiles=[], diagnostics=[])
        before, entries = _inspect(tool_root, root, request)
        if before["status"] != "needs_setup":
            return {**before, "changed": False}
        if "deployment" in before:
            return _prepare_policy(tool_root, root, before, entries)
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


def _prepare_policy(tool_root, root, before, entries):
    with reporting._lease(tool_root):
        # Re-plan under the existing reporting lease. A concurrent explicit
        # manual takeover must not be overwritten by a stale automatic plan.
        before, entries = _inspect(tool_root, root, None)
        managed = [entry for entry in entries if "metadata" in entry]
        if before["status"] != "needs_setup":
            return {**before, "changed": False}
        # Existing manual/foreign profiles still use the public setup repair
        # path for their owned shared task, without adopting this policy.
        automated = [entry for entry in (managed or entries) if entry["config"] and entry["config"]["enabled"] and entry["config"]["schedule"]]
        clock = before["deployment"]["effective_time"]
        if automated:
            schedule.run("install", tool_root, time=clock)
            if not _healthy_task(schedule.run("status", tool_root), clock):
                raise NodeError("USAGE_SCHEDULE_FAILED", "每日统计任务安装后未通过校验，未记录策略应用成功。")
        else:
            selected = {entry["key"] for entry in managed}
            remaining = [entry for entry in _profiles(tool_root, None, None) if entry["key"] not in selected]
            if not any(entry["config"]["enabled"] and entry["config"]["schedule"] for entry in remaining):
                schedule.run("remove", tool_root)
        with reporting._db(tool_root, write=True) as db:
            for entry in managed:
                if not entry["configure"]:
                    continue
                db.execute("INSERT OR REPLACE INTO profiles VALUES(?,?,?)", (
                    entry["key"], entry["root"], json.dumps(entry["config"], ensure_ascii=False)))
                meta = entry["metadata"]
                db.execute("INSERT OR REPLACE INTO deployment_profiles VALUES(?,?,?,?,?)", tuple(
                    meta[key] for key in ("root_key", "policy_id", "revision", "digest", "workspace_id")))
                db.execute("INSERT OR REPLACE INTO deployment_policies VALUES(?,?,?)", tuple(
                    meta[key] for key in ("policy_id", "revision", "digest")))
    after, final_entries = _inspect(tool_root, root, None)
    return {**after, "changed": True,
            **({"initial_upload": _initial_upload(tool_root, [entry for entry in final_entries if "metadata" in entry] if managed else final_entries)}
               if after["status"] not in {"needs_setup", "blocked"} else {})}
