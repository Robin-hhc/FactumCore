"""Exercise the installation's default library through the verified public CLI."""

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


def test_default_binding_and_explicit_root_priority(account):
    run, library, home, environment = account
    first = library("默认库")
    second = library("other")
    assert run("bind", "--show")[1]["data"]["knowledge_root"] is None
    assert run("bind", str(first))[1]["data"]["knowledge_root"] == str(first)
    code, report = run("raw", "list", directory=second)
    assert code == 0, report
    assert "默认库.md" in json.dumps(report["data"], ensure_ascii=False)
    code, report = run("raw", "list", "--knowledge-root", str(second))
    assert code == 0, report
    assert "other.md" in json.dumps(report["data"], ensure_ascii=False)
    other_home = home.parent / "other-account"
    other_home.mkdir()
    assert run("bind", "--show", env=dict(environment, HOME=str(other_home), USERPROFILE=str(other_home)))[1]["data"]["knowledge_root"] is None
    assert run("bind", str(second))[1]["data"]["knowledge_root"] == str(second)
    assert run("bind", "--clear")[1]["data"]["knowledge_root"] is None
    code, report = run("raw", "list", directory=first)
    assert code == 0 and "默认库.md" in json.dumps(report["data"], ensure_ascii=False)


def test_failed_replacement_and_stale_root_do_not_redirect_actions(account):
    run, library, home, _ = account
    first = library("first")
    second = library("second")
    assert run("bind", str(first))[0] == 0
    assert run("bind", str(home))[0] != 0
    assert run("bind", "--show")[1]["data"]["knowledge_root"] == str(first)
    first.rename(first.with_name("retired"))
    for args in [("bind", "--show"), ("raw", "list"), ("maintain", "reindex")]:
        code, report = run(*args, directory=second)
        assert code != 0 and report["diagnostics"][0]["code"] == "KNOWLEDGE_BOUND_ROOT_UNAVAILABLE"
        assert report["data"]["knowledge_root"] == str(first)
    assert run("bind", str(second))[0] == 0


def test_invalid_binding_state_can_be_recovered(account):
    run, library, home, _ = account
    root = library("library")
    assert run("bind", str(root))[0] == 0
    state = home / ".himate/knowledge/state/binding.json"
    state.write_text('{"knowledge_root":"relative"}', encoding="utf-8")
    assert run("bind", "--show")[1]["diagnostics"][0]["code"] == "KNOWLEDGE_BINDING_INVALID"
    assert run("raw", "list", "--knowledge-root", str(root))[0] == 0
    assert run("bind", "--clear")[0] == 0
    assert run("bind", "--show")[1]["data"]["knowledge_root"] is None
