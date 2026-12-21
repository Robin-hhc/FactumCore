"""Record test-volume space and reclaim only this beta's registered scratch run."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys

if __package__ in (None, "", "beta"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import lab
else:
    from dev import lab


def now():
    return datetime.now(timezone.utc).isoformat()


check_mounts = lab.check_mounts


def begin(root, identity, side, sources):
    if (side == "windows") != (os.name == "nt"):
        raise ValueError("Run locally on the specified Windows or Linux test volume")
    with lab.registry_lock(root):
        data = lab.load_lab(root)
        run, report = lab.run_paths(root, identity)
        if run.exists() or report.exists():
            raise ValueError("Use an unused run ID. Existing directories cannot be adopted")
        if not json.loads(sources.read_text(encoding="utf-8"))["prepared"]:
            raise ValueError("Prepare the weekly sources first")
        token, lease_digest = lab.new_lease()
        run.mkdir()
        report.mkdir()
        (run / "work").mkdir()
        record = {"runId": identity, "side": side, "sourcesDigest": lab.digest(sources),
                  "startedAt": now(), "volume": str(run.anchor), "freeBefore": shutil.disk_usage(run).free}
        lab.json_write(run / "run.json", {
            "schema_version": lab.SCHEMA, "owner_id": data["owner_id"], "run_id": identity,
            "run_dir": str(run), "report_dir": str(report), "purpose": "weekly-beta",
            "pinned": False, "status": "prepared", "process_cleanup_confirmed": False, "agent": lab.current_agent(),
            "lease_digest": lease_digest, "work_identity": lab.work_identity(run / "work"), "storage": record})
        lab.json_write(report / "before.json", record)
        return {**record, "work": str(run / "work"), "report": str(report), "cleanup_token": token}


def _weekly_run(root, identity, stopped):
    run, report, row = lab.read_run(root, lab.load_lab(root), identity)
    if (row.get("purpose") != "weekly-beta" or row.get("status") != "prepared" or not stopped
            or row.get("pinned") is not False or lab.pid_alive(row.get("pid"))):
        raise ValueError("Requires a dedicated weekly run and confirmation that all jobs have stopped")
    if any(os.path.lexists(report / name) for name in ("storage.json", "abort.json")):
        raise ValueError("Already has a weekly cleanup record. Inspect manually")
    if (not isinstance(row.get("storage"), dict) or row["storage"].get("runId") != identity
            or ("lease_digest" in row and not row.get("work_identity"))):
        raise ValueError("Invalid weekly storage registration")
    return run, report, row


def _reclaim(root, identity, run, report, record, apply, reason=None):
    # Both callers hold the registry lock through validation, cleanup and receipt.
    if (os.path.ismount(run) or not (run / "work").is_dir()
            or set(p.name for p in run.iterdir()) != {"work", "run.json"}):
        raise ValueError("Unexpected run contents. Inspect manually")
    check_mounts(run)
    # Keep generic clean disabled, including after a failed preview or removal.
    before = shutil.disk_usage(run).free
    result = lab.clean_owned_run(root, identity, apply, stopped_weekly=record)
    if not apply:
        return result
    if os.path.lexists(run):
        raise ValueError("Run still present after cleanup")
    receipt = {**record, "finishedAt": now(), "freeAtCleanup": before,
               "freeAfter": shutil.disk_usage(run.parent).free, "logicalBytes": result["bytes"]}
    if reason is None:
        receipt["status"] = "RECLAIMED"
        lab.json_write(report / "storage.json", receipt)
    else:
        receipt.update(status="ABORTED", reason=reason)
        lab.json_write(report / "abort.json", receipt)
    return receipt


def finish(root, identity, preflight, stopped, apply=False):
    with lab.registry_lock(root):
        run, report, row = _weekly_run(root, identity, stopped)
        record = row["storage"]
        check = json.loads(preflight.read_text(encoding="utf-8"))
        if (check["status"] != "READY_FOR_CLEANUP" or check["issues"] or check["storage"].get(identity) != record or
                check["sourcesDigest"] != record["sourcesDigest"] or preflight.resolve().is_relative_to(run)):
            raise ValueError("Keep this run until the matching preflight passes outside the work directory")
        return _reclaim(root, identity, run, report, record, apply)


def abort(root, identity, token, stopped, reason, apply=False):
    """Retire an abandoned attempt without issuing the B16 success receipt."""
    with lab.registry_lock(root):
        run, report, row = _weekly_run(root, identity, stopped)
        lab.verify_lease(row, token)
        if not reason or not reason.strip() or token in reason:
            raise ValueError("Give a nonempty, sanitized reason for abandoning this weekly run")
        record = row["storage"]
        original = report / "before.json"
        lab.no_links(original)
        if not original.is_file() or json.loads(original.read_text(encoding="utf-8")) != record:
            raise ValueError("Missing or mismatched weekly storage registration")
        return _reclaim(root, identity, run, report, record, apply, reason.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Absolute lab root, or FACTUM_TEST_ROOT; defaults to .lab in the main checkout")
    parser.add_argument("--id", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("begin")
    start.add_argument("--side", choices=("windows", "linux", "ssh"), required=True)
    start.add_argument("--sources", type=Path, required=True)
    end = actions.add_parser("finish", allow_abbrev=False)
    end.add_argument("--preflight", type=Path, required=True)
    cancel = actions.add_parser("abort", allow_abbrev=False, help="Abandon an incomplete run without passing B16")
    cancel.add_argument("--token", default=os.environ.get("FACTUM_RUN_TOKEN"),
                        help="Token returned by begin (defaults to FACTUM_RUN_TOKEN)")
    cancel.add_argument("--reason", required=True, help="Sanitized reason for stopping this attempt")
    for action in (end, cancel):
        action.add_argument("--stopped", action="store_true", required=True,
                            help="Confirm that all users and jobs are finished and unique evidence is archived")
        action.add_argument("--apply", action="store_true", help="Perform cleanup instead of previewing")
    args = parser.parse_args()
    root = lab.root_path(args.root)
    if args.action == "begin":
        result = begin(root, args.id, args.side, args.sources)
    elif args.action == "abort":
        result = abort(root, args.id, args.token, args.stopped, args.reason, args.apply)
    else:
        result = finish(root, args.id, args.preflight, args.stopped, args.apply)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
