"""Run a copied receiver using only Python's isolated standard library."""

import csv
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

import pytest


SOURCE = Path(__file__).resolve().parents[1]


@pytest.fixture
def standalone(tmp_path):
    copied = tmp_path / "independent receiver with spaces"
    shutil.copytree(SOURCE, copied, ignore=shutil.ignore_patterns("tests", "__pycache__", ".pytest_cache"))
    assert not (copied.parent / "knowledge-cli").exists()
    assert not (copied.parent / "knowledge-mcp").exists()
    return copied / "collector.py"


def invoke(entry, *args, environment=None):
    return subprocess.run([sys.executable, "-I", "-S", "-B", str(entry), *args],
                          cwd=entry.parent.parent, env=environment, text=True,
                          capture_output=True, timeout=15)


def result(entry, *args, environment=None):
    completed = invoke(entry, *args, environment=environment)
    assert completed.returncode == 0, completed.stderr + completed.stdout
    return json.loads(completed.stdout)


def test_copy_runs_without_repository_cli_mcp_or_site_packages(standalone, tmp_path):
    version = invoke(standalone, "--version")
    assert version.returncode == 0
    assert version.stdout.strip() == "knowledge-collector 0.1.0"
    directory = tmp_path / "private receiver data"
    initialized = result(standalone, "init", "--data-dir", str(directory), "--json")
    assert initialized["data"]["created"] is True
    token = initialized["data"]["token"]
    assert len(token) >= 32
    assert (directory / "collection.sqlite").is_file()
    repeated = result(standalone, "init", "--data-dir", str(directory), "--json")
    assert repeated["data"]["created"] is False
    assert repeated["data"]["token"] is None
    state = result(standalone, "status", "--data-dir", str(directory), "--json")
    assert state["data"]["initialized"] is True
    assert token not in json.dumps(state)


def test_status_does_not_create_receiver_state(standalone, tmp_path):
    directory = tmp_path / "not initialized"
    state = result(standalone, "status", "--data-dir", str(directory), "--json")
    assert state["data"]["initialized"] is False
    assert not directory.exists()


def test_default_data_is_owned_by_receiver_not_cli(standalone, tmp_path):
    environment = dict(os.environ)
    environment.update({"LOCALAPPDATA": str(tmp_path / "local"),
                        "XDG_DATA_HOME": str(tmp_path / "xdg"),
                        "HIMATE_KNOWLEDGE_HOME": str(tmp_path / "must-not-be-used"),
                        "HIMATE_KNOWLEDGE_TOOLKIT": str(tmp_path / "must-not-be-used-either")})
    state = result(standalone, "status", "--json", environment=environment)
    expected = (tmp_path / "local/HiMate/UsageCollector/data" if os.name == "nt"
                else tmp_path / "xdg/himate/usage-collector")
    assert Path(state["data"]["data_dir"]) == expected
    assert not expected.exists()


@pytest.mark.parametrize("args", [
    (), ("wrong-action",), ("status", "--data-dir", "relative"),
    ("serve", "--port", "65536"), ("serve", "--port", "wrong"),
    ("status", "--unknown"),
])
def test_argument_errors_are_nonzero_json_without_traceback(standalone, args):
    completed = invoke(standalone, *args, "--json")
    assert completed.returncode != 0
    payload = json.loads(completed.stdout)
    assert payload["status"] == "error"
    assert payload["code"] == "COLLECTOR_ARGUMENTS_INVALID"
    assert "Traceback" not in completed.stderr


@pytest.mark.parametrize("content", [
    "not json", "[]", '{"action":"status","unknown":"field"}',
    '{"action":"status","action":"serve"}',
    '{"action":"status","data_dir":null}',
])
def test_bad_input_cannot_silently_select_another_action(standalone, tmp_path, content):
    configuration = tmp_path / "invalid.json"
    configuration.write_text(content, encoding="utf-8")
    completed = invoke(standalone, "--input", str(configuration), "--json")
    assert completed.returncode != 0
    assert json.loads(completed.stdout)["status"] == "error"
    assert "Traceback" not in completed.stderr


def test_explicit_action_and_input_action_must_agree(standalone, tmp_path):
    configuration = tmp_path / "serve.json"
    configuration.write_text(json.dumps({"action": "serve", "data_dir": str(tmp_path / "data")}), encoding="utf-8")
    completed = invoke(standalone, "init", "--input", str(configuration), "--json")
    assert completed.returncode != 0
    assert json.loads(completed.stdout)["code"] == "COLLECTOR_ARGUMENTS_INVALID"
    assert not (tmp_path / "data").exists()


def test_actual_process_reuses_original_config_and_preserves_data_on_restart(standalone, tmp_path):
    directory = tmp_path / "persistent data"
    credentials = result(standalone, "init", "--data-dir", str(directory), "--json")["data"]
    token = credentials["token"]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    configuration = tmp_path / "serve.json"
    configuration.write_text(json.dumps({"action": "serve", "data_dir": str(directory),
                                         "host": "127.0.0.1", "port": port}), encoding="utf-8")
    address = "http://127.0.0.1:" + str(port)
    today = time.strftime("%Y-%m-%d", time.gmtime())
    payload = {"schema_version": "1.0", "knowledge_base_id": "wifi", "knowledge_base_name": "WiFi",
               "environment": "production", "source": {"store_id": "a" * 32, "root_key": "b" * 64,
               "revision": 1, "recorded_since": today + "T00:00:00+00:00"},
               "coverage": {"citations": "observed", "incomplete": False}, "day": today,
               "totals": {"searches": 10, "empty_searches": 2, "reads": 4, "citations": 1},
               "cards": [{"card_id": "scan", "title": "Scan rule", "reads": 4, "citations": 1}]}
    for attempt in range(2):
        process = subprocess.Popen([sys.executable, "-I", "-S", "-B", str(standalone),
                                    "--input", str(configuration), "--json"],
                                   cwd=standalone.parent.parent, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 10
            while True:
                if process.poll() is not None:
                    stdout, stderr = process.communicate()
                    pytest.fail("Receiver exited before listening: " + stdout + stderr)
                try:
                    with urlopen(address + "/health", timeout=.2) as response:
                        assert json.load(response) == {"status": "ok"}
                    break
                except (URLError, TimeoutError):
                    if time.monotonic() >= deadline:
                        pytest.fail("Receiver did not listen")
                    time.sleep(.05)
            with urlopen(address + "/", timeout=2) as response:
                page = response.read().decode("utf-8")
                assert "团队使用统计" in page
                assert "nonce-" in response.headers["Content-Security-Policy"]
                assert "__NONCE__" not in page
                assert token not in page
            request = Request(address + "/api/ingest", data=json.dumps(payload).encode("utf-8"),
                              headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
            with urlopen(request, timeout=2) as response:
                assert json.load(response)["applied"] is (attempt == 0)
            with urlopen(address + "/api/summary?days=7", timeout=2) as response:
                assert json.load(response)["totals"]["reads"] == 4
            with urlopen(address + "/api/export.csv", timeout=2) as response:
                rows = list(csv.reader(io.StringIO(response.read().decode("utf-8-sig"))))
                assert rows[0][0] == "知识库ID"
                assert rows[1][:3] == ["wifi", "WiFi", "production"]
                assert rows[1][5:9] == ["10", "2", "4", "1"]
        finally:
            process.terminate()
            process.communicate(timeout=5)
