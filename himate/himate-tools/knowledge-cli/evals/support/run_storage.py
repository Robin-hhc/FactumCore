"""Own-run temporary storage; reports and pre-existing directories are never removed."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid


MARKER = ".factum-acceptance-owner.json"
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
DIRECTORY = getattr(stat, "FILE_ATTRIBUTE_DIRECTORY", 0x10)


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & REPARSE_POINT)


def _absolute(path):
    return Path(os.path.abspath(path))


def _overlap(first, second):
    return first == second or first in second.parents or second in first.parents


def _check_ancestors(path):
    for parent in (path, *path.parents):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            continue
        if _linked(info):
            raise ValueError(f"Linked output or temporary paths are not accepted: {parent}")


def _check_new(path):
    _check_ancestors(path)
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise ValueError(f"Use a new directory; previous evidence is never removed: {path}")


def _check_knowledge_ancestors(path):
    for parent in path.parents:
        if ((parent / "config.yml").is_file() and (parent / "docs-raw").is_dir()
                and (parent / "knowledge").is_dir()):
            raise ValueError(f"Temporary files must be outside a knowledge root: {parent}")


def _io_path(path):
    """Use the Win32 extended namespace only for I/O below the verified absolute root."""
    if os.name != "nt" or str(path).startswith("\\\\?\\"):
        return path
    name = str(path)
    return Path("\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name)


def _unlink_file(path):
    try:
        path.unlink()
    except PermissionError:
        # Git objects are read-only on Windows. Changing a shared file's mode
        # would also change every hardlink outside this run.
        info = path.lstat()
        if (os.name != "nt" or _linked(info) or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1 or info.st_mode & stat.S_IWRITE):
            raise
        path.chmod(info.st_mode | stat.S_IWRITE)
        path.unlink()


def _check_linux_mounts(directory):
    # ismount() alone misses same-device bind mounts. The standalone runner
    # must protect these even when dev/lab.py is not part of the CLI checkout.
    if sys.platform.startswith("linux"):
        rows = Path("/proc/self/mountinfo").read_bytes().splitlines()
        if not rows:
            raise ValueError("Cannot verify temporary mounts")
        for line in rows:
            fields = line.split()
            if len(fields) < 6:
                raise ValueError("Malformed mountinfo")
            mount = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), fields[4])
            if Path(os.fsdecode(mount)).is_relative_to(directory):
                raise ValueError("Mount inside temporary directory")


def _visit(path, *, remove):
    """Inspect first, then recheck each entry on removal. Do not traverse links."""
    info = path.lstat()
    if path.name.casefold() == ".git":
        if _linked(info):
            raise ValueError("Linked Git metadata in temporary directory")
        if stat.S_ISREG(info.st_mode):
            # A mapping fixture contains a plain .git file, not a worktree.
            with path.open("rb") as stream:
                if stream.read(7).lower() == b"gitdir:":
                    raise ValueError("Remove linked Git worktrees with git worktree first")
    if path.parent.name.casefold() == ".git" and path.name.casefold() == "worktrees":
        raise ValueError("Temporary repository has registered worktrees")
    if _linked(info):
        if remove:
            if not stat.S_ISLNK(info.st_mode) and getattr(info, "st_file_attributes", 0) & DIRECTORY:
                os.rmdir(path)  # Directory junction, never its target.
            else:
                path.unlink()
        return 0
    if stat.S_ISDIR(info.st_mode):
        if os.name != "nt" and os.path.ismount(path):
            raise ValueError("Mount inside temporary directory")
        size = sum(_visit(child, remove=remove) for child in path.iterdir())
        if remove:
            path.rmdir()
        return size
    if os.name == "nt" and not info.st_mode & stat.S_IWRITE and info.st_nlink > 1:
        raise ValueError("Shared read-only file. Inspect before cleanup")
    if remove:
        _unlink_file(path)
    return info.st_size


def cleanup_temporary(temporary, output, identity, marker_digest, *, apply):
    """One cleanup contract for the runner and a later lab.py clean retry."""
    directory = _io_path(temporary)
    marker = directory / MARKER

    def verify_root():
        _check_ancestors(marker)
        current = directory.stat()
        if not current.st_ino or (current.st_dev, current.st_ino) != tuple(identity):
            raise ValueError("Temporary root identity changed")
        info = marker.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Invalid temporary ownership marker")
        raw = marker.read_bytes()
        if sha256(raw).hexdigest() != marker_digest:
            raise ValueError("Temporary ownership marker changed")
        owner = json.loads(raw)
        if owner.get("temp_dir") != str(temporary) or owner.get("report_dir") != str(output):
            raise ValueError("Temporary ownership paths changed")
        return raw

    raw = verify_root()
    _check_linux_mounts(directory)
    children = [child for child in directory.iterdir() if child != marker]
    size = len(raw) + sum(_visit(child, remove=False) for child in children)
    if apply:
        verify_root()
        _check_linux_mounts(directory)
        for child in children:
            _visit(child, remove=True)
        verify_root()
        marker.unlink()
        try:
            directory.rmdir()
        except OSError:
            # An unexpected new sibling or busy directory must survive. Never
            # adopt a replacement root or overwrite another process's marker.
            _check_ancestors(directory)
            current = directory.stat()
            if (current.st_dev, current.st_ino) == tuple(identity):
                with marker.open("xb") as stream:
                    stream.write(raw)
            raise
    return size


class RunStorage:
    def __init__(self, output, temporary, policy, source_roots):
        self.output = _absolute(output)
        self.separate = temporary is not None
        self.temporary = _absolute(temporary) if self.separate else self.output
        self.policy = policy
        if policy != "never" and not self.separate:
            raise ValueError("--cleanup-temp requires a separate --temp-dir; reports are never removed")
        _check_new(self.output)
        if self.separate:
            _check_new(self.temporary)
            if _overlap(self.output, self.temporary):
                raise ValueError("Report and temporary directories must not overlap")
            for source in source_roots:
                if _overlap(self.temporary, _absolute(source)):
                    raise ValueError(f"Temporary files must be outside source directories: {source}")
            _check_knowledge_ancestors(self.temporary)
        self.output.mkdir(parents=True)
        if self.separate:
            self.temporary.mkdir(parents=True)
            self.marker = {
                "schema_version": "1.0", "run_id": uuid.uuid4().hex,
                "report_dir": str(self.output), "temp_dir": str(self.temporary),
                "owner_pid": os.getpid(),
            }
            raw = json.dumps(self.marker).encode("utf-8")
            (self.temporary / MARKER).write_bytes(raw)
            self.marker_digest = sha256(raw).hexdigest()
            info = self.temporary.stat()
            self.identity = [info.st_dev, info.st_ino]
        (self.temporary / "t").mkdir()

    def describe(self):
        return {"report_dir": str(self.output), "temp_dir": str(self.temporary),
                **({"owner_sha256": self.marker_digest, "work_identity": self.identity} if self.separate else {}),
                "cleanup_policy": self.policy, "cleanup_status": "retained"}

    def finish(self, passed):
        report = self.describe()
        if not passed or self.policy == "never":
            return report
        try:
            cleanup_temporary(self.temporary, self.output, self.identity, self.marker_digest, apply=True)
            report["cleanup_status"] = "removed"
        except (OSError, ValueError) as error:
            report.update(cleanup_status="failed", cleanup_error=str(error))
        return report
