"""Real temporary trees for the CLI acceptance runner's cleanup boundaries."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest
from support.run_storage import MARKER, RunStorage


def start(root, name="a"):
    return RunStorage(root / ("report-" + name), root / name, "on-success", [])


def assert_removed(run):
    result = run.finish(True)
    assert result["cleanup_status"] == "removed", result
    assert not run.temporary.exists()
    assert run.output.is_dir()


@pytest.mark.skipif(os.name != "nt", reason="Windows MAX_PATH")
def test_long_cached_image(tmp_path):
    run = start(tmp_path)
    # Only the fixture uses an explicit prefix. The runner gets an ordinary drive path.
    long_root = Path("\\\\?\\" + str(run.temporary / "t"))
    image = long_root / ("n" * 110) / "parsed" / ("b" * 110) / "images" / ("d" * 64 + ".png")
    assert len(str(image)) > 304
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    try:
        assert_removed(run)
    finally:
        if long_root.exists():
            shutil.rmtree(long_root)


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only objects")
def test_private_readonly_git_object(tmp_path):
    run = start(tmp_path)
    obj = run.temporary / "t/repo/.git/objects/fa" / ("0" * 38)
    obj.parent.mkdir(parents=True)
    obj.write_bytes(b"object")
    obj.chmod(stat.S_IREAD)
    try:
        assert_removed(run)
    finally:
        if obj.exists():
            obj.chmod(stat.S_IWRITE)


@pytest.mark.skipif(os.name != "nt", reason="Windows shared object protection")
def test_readonly_hardlink_keeps_other_run_readonly(tmp_path):
    run = start(tmp_path)
    original = start(tmp_path, "b").temporary / "t/original"
    original.write_bytes(b"keep")
    os.link(original, run.temporary / "t/object")
    original.chmod(stat.S_IREAD)
    try:
        assert run.finish(True)["cleanup_status"] == "failed"
        assert not original.stat().st_mode & stat.S_IWRITE
        assert original.read_bytes() == b"keep"
    finally:
        original.chmod(stat.S_IWRITE)


def test_directory_link_does_not_follow_another_run(tmp_path):
    run = start(tmp_path)
    other = start(tmp_path, "b").temporary
    original = other / "t/original"
    original.write_bytes(b"keep")
    link = run.temporary / "t/alias"
    if os.name == "nt":
        node = shutil.which("node")
        if not node:
            pytest.skip("Need Node to create a Windows junction")
        subprocess.run([node, "-e", "require('fs').symlinkSync(process.argv[1],process.argv[2],'junction')",
                        str(other), str(link)], check=True, timeout=10)
    else:
        link.symlink_to(other, target_is_directory=True)
    assert_removed(run)
    assert original.read_bytes() == b"keep"
    assert (other / MARKER).is_file()


@pytest.mark.parametrize("operation", ["unlink", "rmdir"])
def test_interrupted_cleanup_retains_owner_for_retry(tmp_path, monkeypatch, operation):
    run = start(tmp_path)
    marker = run.temporary / MARKER
    original = marker.read_bytes()
    busy = run.temporary / "t/busy"
    busy.write_bytes(b"still open")
    target = busy if operation == "unlink" else run.temporary
    remove, iterdir = getattr(Path, operation), Path.iterdir

    def fail_busy(path, *args, **kwargs):
        if path.name == target.name:
            raise PermissionError("file in use")
        return remove(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        # A filesystem may enumerate the owner marker first.
        patch.setattr(Path, "iterdir", lambda p: iter(sorted(iterdir(p))))
        patch.setattr(Path, operation, fail_busy)
        assert run.finish(True)["cleanup_status"] == "failed"
    assert marker.is_file() and marker.read_bytes() == original
    assert_removed(run)


@pytest.mark.parametrize("registered", [False, True])
def test_preflight_keeps_real_worktree_metadata_and_other_fixtures(tmp_path, registered):
    run = start(tmp_path)
    sentinel = run.temporary / "t/sentinel"
    sentinel.touch()
    git = run.temporary / "t/.git"
    if registered:
        (git / "worktrees/linked").mkdir(parents=True)
    else:
        git.write_bytes(b"gitdir: /another/worktree")
    try:
        result = run.finish(True)
        assert result["cleanup_status"] == "failed" and "worktrees" in result["cleanup_error"]
        assert git.exists() and sentinel.exists()
    finally:
        if git.is_file():
            git.unlink()
        elif git.exists():
            shutil.rmtree(git)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux bind mounts")
def test_same_device_mount_prevents_cleanup(tmp_path, monkeypatch):
    run = start(tmp_path)
    path = run.temporary / "t/a mount"
    path.mkdir()
    read = Path.read_bytes

    def mountinfo(p):
        if p == Path("/proc/self/mountinfo"):
            return b"1 2 8:1 /other " + os.fsencode(path).replace(b" ", rb"\040") + b" rw - ext4 /dev/test rw"
        return read(p)

    monkeypatch.setattr(Path, "read_bytes", mountinfo)
    assert run.finish(True)["cleanup_status"] == "failed"
    assert path.is_dir() and (run.temporary / MARKER).is_file()
