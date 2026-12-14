"""Old installation state must never redirect a CLI request to a different library."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


TOOL = Path(__file__).resolve().parents[2]


@pytest.fixture
def account(tmp_path):
    home = tmp_path / "account"
    cwd = tmp_path / "unrelated"
    home.mkdir()
    cwd.mkdir()
    environment = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
                       PYTHONUTF8="1", PYTHONIOENCODING="utf-8")

    def run(*arguments, directory=cwd, env=environment):
        result = subprocess.run(
            [sys.executable, "-B", str(TOOL / "knowledge.py"), *arguments, "--json"],
            cwd=directory, env=env, capture_output=True, encoding="utf-8", timeout=30,
        )
        assert "Traceback" not in result.stderr, result.stderr
        return result.returncode, json.loads(result.stdout)

    def library(name):
        root = tmp_path / name
        (root / "docs-raw").mkdir(parents=True)
        (root / "knowledge").mkdir()
        (root / "config.yml").write_text(
            "schema_version: '2.0'\nworkspace_id: synthetic\ncode_root: ../main\nmodules: []\n", encoding="utf-8",
        )
        (root / "docs-raw" / f"{name}.md").write_text("# Test\n", encoding="utf-8")
        return root.resolve()

    return run, library, home, environment


@pytest.mark.parametrize("legacy", ["other", "missing", "broken"])
def test_explicit_requests_and_working_directory_ignore_old_binding(account, legacy):
    run, library, home, _ = account
    first = library("旧知识库")
    second = library("second")
    state = home / ".himate/knowledge/state/binding.json"
    state.parent.mkdir(parents=True)
    target = first if legacy == "other" else home / "missing"
    contents = "{" if legacy == "broken" else json.dumps({"knowledge_root": str(target)})
    state.write_bytes(contents.encode())

    for cwd, explicit, expected, excluded in (
        (first, second, second, first),
        (second, first, first, second),
        (second / "docs-raw", None, second, first),
    ):
        args = ["--knowledge-root", str(explicit)] if explicit else []
        code, result = run("raw", "list", *args, directory=cwd)
        assert code == 0, result
        data = json.dumps(result["data"], ensure_ascii=False)
        assert f"{expected.name}.md" in data and f"{excluded.name}.md" not in data

    for args in [("raw", "list"), ("maintain", "reindex")]:
        code, result = run(*args)
        assert code != 0 and result["diagnostics"][0]["code"] == "KNOWLEDGE_ROOT_UNAVAILABLE"
    assert state.read_bytes() == contents.encode()


def test_no_global_binding_command(account):
    run, library, home, _ = account
    root = library("library")
    for args in [("bind", str(root)), ("bind", "--show"), ("bind", "--clear")]:
        code, _ = run(*args)
        assert code != 0
    assert not (home / ".himate/knowledge/state/binding.json").exists()
