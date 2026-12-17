"""Public HTTP acceptance for the account-independent usage receiver."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import csv
import io
import time
import http.client
import hashlib
import importlib
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest


PACKAGE = Path(__file__).resolve().parents[1]


@pytest.fixture
def collector(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(PACKAGE))
    return importlib.import_module("himate_knowledge_collector.server")


@pytest.fixture
def receiver(collector, tmp_path):
    directory = tmp_path / "receiver with spaces"
    initialized = collector.initialize(directory)
    server = collector.create_server(directory, "127.0.0.1", 0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    value = {"server": server, "directory": directory, "token": initialized["token"],
             "url": "http://127.0.0.1:" + str(server.server_address[1])}
    yield value
    server.shutdown()
    server.server_close()
    worker.join(timeout=5)


def snapshot(*, revision=1, searches=10, reads=4, citations=1, store="a" * 32, day=None):
    day = day or datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    return {"schema_version": "1.0", "knowledge_base_id": "wifi", "knowledge_base_name": "WiFi",
            "environment": "production", "source": {"store_id": store, "root_key": "b" * 64,
            "revision": revision, "recorded_since": day + "T00:00:00+08:00"},
            "coverage": {"citations": "observed", "incomplete": False}, "day": day,
            "totals": {"searches": searches, "empty_searches": 2, "reads": reads, "citations": citations},
            "cards": [{"card_id": "scan", "title": "Scan rule", "reads": reads, "citations": citations}]}


def request(receiver, path, value=None, *, token=True, headers=None):
    headers = dict(headers or {})
    if token:
        headers["Authorization"] = "Bearer " + receiver["token"]
    data = None if value is None else json.dumps(value, ensure_ascii=False).encode("utf-8")
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(receiver["url"] + path, data=data, headers=headers)
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        body = response.read()
        parsed = json.loads(body) if "application/json" in response.headers.get("Content-Type", "") else body.decode("utf-8")
        return response.status, parsed, response.headers


def test_initialization_discloses_token_only_once_and_http_never_exposes_it(collector, receiver):
    second = collector.initialize(receiver["directory"])
    assert second["created"] is False and second["token"] is None
    assert len(receiver["token"]) >= 32
    for path in ("/", "/api/summary", "/api/export.csv", "/config.json"):
        status, value, headers = request(receiver, path, token=False)
        assert receiver["token"] not in json.dumps(value)
        assert status in (200, 404)
        assert headers["Cache-Control"] == "no-store"


def test_upload_commit_ack_and_replay_deduplication(receiver):
    payload = snapshot()
    # The public ACK confirms the canonical wire bytes, independent of the
    # receiver's private protocol module.
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    for index in range(3):
        status, ack, _ = request(receiver, "/api/ingest", payload)
        assert status == 200
        assert ack == {"status": "ok", "knowledge_base_id": "wifi", "environment": "production",
                       "source": {"store_id": "a" * 32, "root_key": "b" * 64, "revision": 1},
                       "day": payload["day"], "digest": digest, "applied": index == 0,
                       "stored_revision": 1}
    summary = request(receiver, "/api/summary", token=False)[1]
    assert summary["totals"] == payload["totals"]
    assert summary["rankings"]["reads"][0]["reads"] == 4
    assert len(summary["sources"]) == 1


def test_newer_replaces_cumulative_values_older_cannot_roll_them_back(receiver):
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    newer = snapshot(revision=2, searches=15, reads=8, citations=3)
    assert request(receiver, "/api/ingest", newer)[0] == 200
    old_ack = request(receiver, "/api/ingest", snapshot())[1]
    assert old_ack["applied"] is False and old_ack["source"]["revision"] == 1
    assert old_ack["stored_revision"] == 2
    summary = request(receiver, "/api/summary", token=False)[1]
    assert summary["totals"] == newer["totals"]
    assert summary["rankings"]["citations"][0]["citations"] == 3


def test_same_revision_conflicting_counts_are_atomic_and_metadata_can_change(receiver):
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    status, error, _ = request(receiver, "/api/ingest", snapshot(searches=99))
    assert status == 409 and error["code"] == "USAGE_SNAPSHOT_CONFLICT"
    metadata = snapshot()
    metadata["knowledge_base_name"] = "WiFi renamed"
    metadata["cards"][0]["title"] = "New title"
    metadata["coverage"]["incomplete"] = True
    assert request(receiver, "/api/ingest", metadata)[0] == 200
    summary = request(receiver, "/api/summary", token=False)[1]
    assert summary["totals"]["searches"] == 10
    assert summary["coverage"]["incomplete"] is True
    assert summary["rankings"]["reads"][0]["title"] == "New title"


def test_independent_sources_sum_and_test_environment_is_excluded_by_default(receiver):
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    assert request(receiver, "/api/ingest", snapshot(store="c" * 32, searches=8))[0] == 200
    test = snapshot(store="d" * 32, searches=100)
    test["environment"] = "test"
    assert request(receiver, "/api/ingest", test)[0] == 200
    summary = request(receiver, "/api/summary", token=False)[1]
    assert summary["totals"]["searches"] == 18 and len(summary["sources"]) == 2
    assert request(receiver, "/api/summary?environment=test", token=False)[1]["totals"]["searches"] == 100
    assert request(receiver, "/api/summary?environment=all", token=False)[1]["totals"]["searches"] == 118


def test_historical_days_and_late_old_day_changes_are_preserved(receiver):
    old_day = (datetime.now(timezone(timedelta(hours=8))).date() - timedelta(days=45)).isoformat()
    historical = snapshot(day=old_day)
    assert request(receiver, "/api/ingest", historical)[0] == 200
    assert request(receiver, "/api/summary?days=30", token=False)[1]["totals"]["searches"] == 0
    assert request(receiver, "/api/summary?days=90", token=False)[1]["totals"]["searches"] == 10
    historical["source"]["revision"] = 2
    historical["totals"]["citations"] = historical["cards"][0]["citations"] = 2
    assert request(receiver, "/api/ingest", historical)[0] == 200
    assert request(receiver, "/api/summary?days=90", token=False)[1]["totals"]["citations"] == 2


@pytest.mark.parametrize("mutate", [
    lambda x: x["totals"].update(searches=True),
    lambda x: x["totals"].update(empty_searches=11),
    lambda x: x["cards"][0].update(reads=3),
    lambda x: x.update(query="private text"),
    lambda x: x.update(day="2026-02-30"),
    lambda x: x["source"].update(revision=-1),
    lambda x: x["source"].update(root_key="/private/absolute/path"),
    lambda x: x["cards"].append(deepcopy(x["cards"][0])),
])
def test_invalid_batches_never_change_counts(receiver, mutate):
    invalid = snapshot()
    mutate(invalid)
    status, _, _ = request(receiver, "/api/ingest", invalid)
    assert status == 400
    assert request(receiver, "/api/summary", token=False)[1]["state"] == "not_recorded"


def test_authentication_host_and_origin_guards(receiver):
    assert request(receiver, "/api/ingest", snapshot(), token=False)[0] == 401
    assert request(receiver, "/api/ingest", snapshot(), headers={"Authorization": "Bearer wrong"}, token=False)[0] == 401
    assert request(receiver, "/api/summary", token=False, headers={"Host": "attacker.invalid"})[0] == 403
    assert request(receiver, "/api/summary", token=False, headers={"Origin": "https://attacker.invalid"})[0] == 403
    assert request(receiver, "/api/ingest", snapshot(), headers={"Origin": "https://attacker.invalid"})[0] == 403
    assert request(receiver, "/api/summary?days=999", token=False)[0] == 400


def test_dashboard_uses_safe_dom_rendering_and_csv_quotes_formula_names(receiver):
    payload = snapshot()
    payload["knowledge_base_name"] = '=HYPERLINK("http://bad.invalid")'
    payload["cards"][0]["title"] = '<img src=x onerror="alert(1)">'
    assert request(receiver, "/api/ingest", payload)[0] == 200
    _, page, headers = request(receiver, "/", token=False)
    assert "Content-Security-Policy" in headers
    assert "textContent" in page and "innerHTML" not in page
    assert payload["cards"][0]["title"] not in page
    _, csv, _ = request(receiver, "/api/export.csv", token=False)
    assert "'=HYPERLINK" in csv


def test_data_survives_server_restart(collector, receiver):
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    second = collector.create_server(receiver["directory"], "127.0.0.1", 0)
    thread = threading.Thread(target=second.serve_forever, daemon=True)
    thread.start()
    try:
        alternate = {**receiver, "url": "http://127.0.0.1:" + str(second.server_address[1])}
        assert request(alternate, "/api/summary", token=False)[1]["totals"]["searches"] == 10
        assert request(alternate, "/api/ingest", snapshot())[1]["applied"] is False
    finally:
        second.shutdown()
        second.server_close()
        thread.join(timeout=5)


def test_concurrent_forwarders_of_one_source_still_count_once(receiver):
    payload = snapshot()
    with ThreadPoolExecutor(max_workers=6) as workers:
        results = list(workers.map(lambda _: request(receiver, "/api/ingest", payload), range(12)))
    assert all(status == 200 for status, _, _ in results)
    assert sum(ack["applied"] for _, ack, _ in results) == 1
    assert request(receiver, "/api/summary", token=False)[1]["totals"] == payload["totals"]


def test_oversized_requests_are_rejected_before_reading_a_body(receiver):
    connection = http.client.HTTPConnection("127.0.0.1", receiver["server"].server_address[1], timeout=5)
    try:
        connection.request("POST", "/api/ingest", body=b"", headers={
            "Authorization": "Bearer " + receiver["token"], "Content-Type": "application/json",
            "Content-Length": str(16 * 1024 * 1024 + 1)})
        response = connection.getresponse()
        assert response.status == 413
        assert json.loads(response.read())["code"] == "USAGE_SNAPSHOT_TOO_LARGE"
    finally:
        connection.close()


def test_unobserved_citations_remain_unknown_in_trend(receiver):
    payload = snapshot(citations=0)
    payload["coverage"]["citations"] = "unobserved"
    assert request(receiver, "/api/ingest", payload)[0] == 200
    summary = request(receiver, "/api/summary", token=False)[1]
    assert summary["coverage"]["citations"] == "unobserved"
    assert all(day["citations"] is None for day in summary["daily"])


def test_non_ascii_authorization_is_an_explicit_rejection(receiver):
    status, error, _ = request(receiver, "/api/ingest", snapshot(), token=False,
                               headers={"Authorization": "Bearer \xff"})
    assert status == 401 and error["code"] == "COLLECTOR_UNAUTHORIZED"


def test_mixed_citation_coverage_is_partial_until_every_source_is_observed(receiver):
    assert request(receiver, "/api/ingest", snapshot(citations=3))[0] == 200
    unknown = snapshot(store="c" * 32, citations=0)
    unknown["coverage"]["citations"] = "unobserved"
    assert request(receiver, "/api/ingest", unknown)[0] == 200
    mixed = request(receiver, "/api/summary", token=False)[1]
    assert mixed["state"] == "partial"
    assert mixed["coverage"] == {"citations": "partial", "incomplete": False}
    assert mixed["totals"]["citations"] == 3
    assert mixed["daily"][-1]["citations"] == 3
    assert {source["coverage"]["citations"] for source in mixed["sources"]} == {"observed", "unobserved"}
    unknown["source"]["revision"] = 2
    unknown["coverage"]["citations"] = "observed"
    assert request(receiver, "/api/ingest", unknown)[0] == 200
    complete = request(receiver, "/api/summary", token=False)[1]
    assert complete["state"] == "ready" and complete["coverage"]["citations"] == "observed"
    assert complete["totals"]["citations"] == 3


def vote(*, revision=1, verdict="issue", **fields):
    return {"schema_version": "1.0", "knowledge_base_id": "wifi", "knowledge_base_name": "WiFi",
            "environment": "production", "source": {"store_id": "a" * 32, "root_key": "b" * 64},
            "feedback": {"feedback_id": "c" * 32, "revision": revision, "card_id": "amsdu", "title": "发送条件",
                         "content_revision": "d" * 64, "verdict": verdict,
                         "reason": "missing_condition" if verdict == "issue" else "", "note": "",
                         "occurred_at": int(time.time() * 1000), **fields}}


def post_vote(receiver, payload, expected="accepted"):
    status, ack, _ = request(receiver, "/api/feedback", payload)
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    assert status == 200
    assert ack == {"status": expected, "feedback_id": payload["feedback"]["feedback_id"],
                   "revision": payload["feedback"]["revision"], "digest": digest}


def test_feedback_replays_withdrawal_and_stale_delivery_do_not_affect_usage(receiver):
    original = vote(verdict="accurate")
    correction = vote(revision=2, note="缺少对端能力判断")
    withdrawn = vote(revision=3, verdict="withdrawn")
    post_vote(receiver, correction)
    post_vote(receiver, correction, "duplicate")
    post_vote(receiver, original, "stale")
    assert request(receiver, "/api/feedback", vote(revision=2, note="another"))[0] == 409
    assert request(receiver, "/api/feedback", vote(revision=3, card_id="different"))[0] == 409
    data = request(receiver, "/api/feedback")[1]
    assert data["totals"] == {"total": 1, "accurate": 0, "issue": 1}
    assert data["cards"][0]["entries"][0]["note"] == "缺少对端能力判断"
    assert request(receiver, "/api/summary")[1]["sources"] == []
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    post_vote(receiver, withdrawn)
    post_vote(receiver, correction, "stale")
    assert request(receiver, "/api/feedback")[1]["cards"] == []
    assert len(request(receiver, "/api/feedback.csv")[1].splitlines()) == 1
    assert request(receiver, "/api/summary")[1]["totals"] == snapshot()["totals"]
    post_vote(receiver, vote(verdict="accurate", revision=4))
    assert request(receiver, "/api/feedback")[1]["totals"]["accurate"] == 1


def test_feedback_dashboard_versions_scope_and_window(receiver):
    old = int((datetime.now(timezone.utc) - timedelta(days=10)).timestamp() * 1000)
    post_vote(receiver, vote(occurred_at=old, feedback_id="0"*32))
    post_vote(receiver, vote())
    post_vote(receiver, vote(verdict="accurate", feedback_id="1"*32, content_revision="1"*64))
    post_vote(receiver, vote(verdict="accurate", feedback_id="2"*32))
    post_vote(receiver, dict(vote(), environment="test"))
    post_vote(receiver, dict(vote(), knowledge_base_id="core"))
    post_vote(receiver, dict(vote(), source={"store_id": "a"*32, "root_key": "e"*64}))
    data = request(receiver, "/api/feedback?knowledge_base_id=wifi")[1]
    assert data["totals"] == {"total": 4, "issue": 2, "accurate": 2}
    assert len(data["cards"]) == 2
    assert data["cards"][0]["issue"] == 2 and data["cards"][0]["accurate"] == 1
    assert request(receiver, "/api/feedback?days=30&environment=all")[1]["totals"]["total"] == 7
    assert request(receiver, "/api/feedback?environment=test")[1]["totals"]["issue"] == 1
    assert len(request(receiver, "/api/feedback.csv?environment=test")[1].splitlines()) == 2
    assert request(receiver, "/api/feedback?days=42")[0] == 400


def test_feedback_auth_and_exact_wire_shape(receiver):
    assert request(receiver, "/api/feedback", vote(), token=False)[0] == 401
    assert request(receiver, "/api/feedback", vote(), headers={"Origin": "https://attacker.invalid"})[0] == 403
    for path in ("/api/feedback", "/api/feedback.csv"):
        assert request(receiver, path, headers={"Host": "attacker.invalid"})[0] == 403
    for invalid in [dict(vote(), query="user text"), vote(note="x"*121), vote(revision=True),
                    vote(reason=[]), vote(reason=""), vote(verdict="accurate", note="comment"),
                    vote(verdict="withdrawn", reason="wrong"), vote(occurred_at=0), vote(occurred_at=2**53-1),
                    vote(content_revision="../x"), vote(feedback_id="!"), vote(card_id="a\nb"),
                    vote(note="a\x00b"), vote(card_body="private")]:
        code, error, _ = request(receiver, "/api/feedback", invalid)
        assert code == 400 and error["code"] == "INVALID_FEEDBACK"
    assert request(receiver, "/api/feedback")[1]["totals"]["total"] == 0
    post_vote(receiver, vote(note="字"*120))


def test_feedback_concurrent_revisions_and_tombstones(receiver):
    payloads = [vote(revision=n, verdict="withdrawn" if n == 8 else "issue") for n in (8, 1, 2, 7, 3, 6, 4, 5)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda value: request(receiver, "/api/feedback", value), payloads))
    assert all(status == 200 for status, _, _ in results)
    assert request(receiver, "/api/feedback")[1]["cards"] == []


def wait_until(check, seconds=8):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "Timed out waiting for feedback CSV"
        time.sleep(.05)


def test_feedback_csv_preserves_old_file_when_locked_and_retries(receiver, collector, monkeypatch):
    path = receiver["directory"] / "knowledge-feedback.csv"
    path.write_bytes(b"previous")
    blocked = threading.Event()
    original = collector.feedback.CsvMirror._replace
    def locked(self):
        blocked.set()
        raise PermissionError("Excel")
    monkeypatch.setattr(collector.feedback.CsvMirror, "_replace", locked)
    note = '=公式,"说明"\n下一行'
    post_vote(receiver, vote(note=note, title="<img onerror=x>"))
    assert blocked.wait(timeout=3)
    assert path.read_bytes() == b"previous"
    assert request(receiver, "/api/feedback")[1]["csv_pending"]
    csv_body = request(receiver, "/api/feedback.csv")[1]
    rows = list(csv.reader(io.StringIO(csv_body)))
    assert rows[1][6:9] == ["有问题", "缺少条件", "'" + note]
    monkeypatch.setattr(collector.feedback.CsvMirror, "_replace", original)
    wait_until(lambda: not receiver["server"].mirror.pending)
    assert path.read_bytes() == csv_body.encode("utf-8")
    post_vote(receiver, vote(revision=2, verdict="withdrawn"))
    wait_until(lambda: not receiver["server"].mirror.pending)
    assert len(path.read_text(encoding="utf-8-sig").splitlines()) == 1


def test_feedback_csv_rebuilt_on_restart_and_dashboard_controls(receiver, collector):
    post_vote(receiver, vote())
    wait_until(lambda: not receiver["server"].mirror.pending)
    path = receiver["directory"] / "knowledge-feedback.csv"
    path.unlink()
    with collector.create_server(receiver["directory"], port=0) as restarted:
        wait_until(lambda: not restarted.mirror.pending)
        assert "发送条件" in path.read_text(encoding="utf-8-sig")
    page = request(receiver, "/", token=False)[1]
    assert "知识卡反馈" in page and "使用统计" in page and "/api/feedback.csv" in page
