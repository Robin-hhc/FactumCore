"""Record test-volume space and reclaim only this beta's registered scratch run."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys

if __package__ in (None, "", "beta"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import lab
else:
    from dev import lab


def now():
    return datetime.now(timezone.utc).isoformat()


def check_mounts(run):
    # ismount() misses bind mounts of another directory on the same Linux disk.
    if sys.platform.startswith("linux"):
        mounts = Path("/proc/self/mountinfo").read_bytes().splitlines()
        if not mounts:
            raise ValueError("Cannot verify mounted directories")
        for line in mounts:
            fields = line.split()
            if len(fields) < 6:
                raise ValueError("Malformed mountinfo")
            mount = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), fields[4])
            if Path(os.fsdecode(mount)).is_relative_to(run):
                raise ValueError("Mount inside run. Inspect before cleanup")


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
        run.mkdir()
        report.mkdir()
        record = {"runId": identity, "side": side, "sourcesDigest": lab.digest(sources),
                  "startedAt": now(), "volume": str(run.anchor), "freeBefore": shutil.disk_usage(run).free}
        lab.json_write(run / "run.json", {
            "schema_version": lab.SCHEMA, "owner_id": data["owner_id"], "run_id": identity,
            "run_dir": str(run), "report_dir": str(report), "purpose": "weekly-beta",
            "pinned": False, "status": "prepared", "process_cleanup_confirmed": False, "storage": record})
        lab.json_write(report / "before.json", record)
        (run / "work").mkdir()
        return {**record, "work": str(run / "work"), "report": str(report)}


def finish(root, identity, preflight, stopped, apply=False):
    with lab.registry_lock(root):
        data = lab.load_lab(root)
        run, report, row = lab.read_run(root, data, identity)
        if (row.get("purpose") != "weekly-beta" or row.get("status") != "prepared" or not stopped
                or row.get("pinned") is not False or lab.pid_alive(row.get("pid"))):
            raise ValueError("Requires a dedicated weekly run and confirmation that all jobs have stopped")
        record = row["storage"]
        check = json.loads(preflight.read_text(encoding="utf-8"))
        if (check["status"] != "READY_FOR_CLEANUP" or check["issues"] or check["storage"].get(identity) != record or
                check["sourcesDigest"] != record["sourcesDigest"] or preflight.resolve().is_relative_to(run)):
            raise ValueError("Keep this run until the matching preflight passes outside the work directory")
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
        receipt = {**record, "status": "RECLAIMED", "finishedAt": now(), "freeAtCleanup": before,
                   "freeAfter": shutil.disk_usage(run.parent).free, "logicalBytes": result["bytes"]}
        lab.json_write(report / "storage.json", receipt)
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Absolute lab root, or FACTUM_TEST_ROOT; defaults to .lab in the main checkout")
    parser.add_argument("--id", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("begin")
    start.add_argument("--side", choices=("windows", "linux", "ssh"), required=True)
    start.add_argument("--sources", type=Path, required=True)
    end = actions.add_parser("finish")
    end.add_argument("--preflight", type=Path, required=True)
    end.add_argument("--stopped", action="store_true", required=True)
    end.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = lab.root_path(args.root)
    if args.action == "begin":
        result = begin(root, args.id, args.side, args.sources)
    else:
        result = finish(root, args.id, args.preflight, args.stopped, args.apply)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
