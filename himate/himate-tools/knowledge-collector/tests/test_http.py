"""Public HTTP acceptance for the account-independent usage receiver."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import csv
import io
import sqlite3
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
    assert summary["coverage"]["incomplete"] is False
    assert summary["state"] == "ready"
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


def feedback_event(*, verdict="issue", **fields):
    return {"schema_version": "2.0", "knowledge_base_id": "wifi", "knowledge_base_name": "wifi",
            "environment": "production", "source": {"store_id": "a" * 32, "root_key": "b" * 64},
            "feedback": {"event_id": "feedback:one", "card_id": "amsdu", "title": "发送条件",
                         "verdict": verdict, "reason": "missing_condition" if verdict == "issue" else "", "note": "",
                         "occurred_at": int(time.time() * 1000), **fields}}


def submit(receiver, payload):
    status, ack, _ = request(receiver, "/api/feedback", payload)
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    assert status == 200
    assert ack == {"status": "ok", "event_id": payload["feedback"]["event_id"], "digest": digest}


def test_feedback_replays_are_idempotent_and_new_events_do_not_replace_prior_entries(receiver):
    first = feedback_event(note="缺少对端能力判断")
    second = feedback_event(verdict="accurate", event_id="feedback:two",
                            occurred_at=first["feedback"]["occurred_at"])
    submit(receiver, first)
    submit(receiver, first)
    submit(receiver, second)
    for conflict in [feedback_event(note="another"), feedback_event(card_id="other")]:
        assert request(receiver, "/api/feedback", conflict)[0] == 409
    data = request(receiver, "/api/feedback")[1]
    assert data["totals"] == {"total": 2, "accurate": 1, "issue": 1}
    assert len(data["cards"]) == 1
    assert sorted(item["note"] for item in data["cards"][0]["entries"]) == ["", "缺少对端能力判断"]
    assert request(receiver, "/api/summary")[1]["sources"] == []
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    assert request(receiver, "/api/summary")[1]["totals"] == snapshot()["totals"]


def test_feedback_dashboard_scope_and_event_window(receiver):
    day = datetime.now(timezone(timedelta(hours=8))).replace(hour=0, minute=0, second=0, microsecond=0)
    old = day - timedelta(days=10)
    submit(receiver, feedback_event(occurred_at=int(old.timestamp() * 1000), event_id="early"))
    submit(receiver, feedback_event(occurred_at=int((old + timedelta(days=1)).timestamp() * 1000) - 1,
                                    event_id="late", verdict="accurate"))
    submit(receiver, feedback_event(occurred_at=int((old + timedelta(days=1)).timestamp() * 1000), event_id="later"))
    first = feedback_event()
    submit(receiver, first)
    submit(receiver, dict(first, environment="test"))
    submit(receiver, dict(first, knowledge_base_id="core", knowledge_base_name="core"))
    submit(receiver, dict(first, source={"store_id": "a" * 32, "root_key": "e" * 64}))
    data = request(receiver, "/api/feedback?knowledge_base_id=wifi")[1]
    assert data["totals"] == {"total": 2, "issue": 2, "accurate": 0}
    assert len(data["cards"]) == 1
    assert data["cards"][0]["issue"] == 2
    assert request(receiver, "/api/feedback?days=30&environment=all")[1]["totals"]["total"] == 7
    assert request(receiver, "/api/feedback?environment=test")[1]["totals"]["issue"] == 1
    assert len(request(receiver, "/api/feedback.csv?environment=test")[1].splitlines()) == 2
    selected = f"?start={old.date()}&end={old.date()}"
    assert request(receiver, "/api/feedback" + selected)[1]["totals"] == {"total": 2, "issue": 1, "accurate": 1}
    assert len(request(receiver, "/api/feedback.csv" + selected)[1].splitlines()) == 3
    assert request(receiver, "/api/summary" + selected)[1]["daily"][0]["date"] == str(old.date())
    for bad in ["?days=42", selected + "&days=7", "?start=2026-01-01", "?start=2026-04-01&end=2026-02-03",
                "?start=2020-01-01&end=2026-12-31", "?start=2026-02-30&end=2026-03-01"]:
        assert request(receiver, "/api/feedback" + bad)[0] == 400


def test_feedback_auth_and_exact_wire_shape(receiver):
    event = feedback_event
    assert request(receiver, "/api/feedback", event(), token=False)[0] == 401
    assert request(receiver, "/api/feedback", event(), headers={"Origin": "https://attacker.invalid"})[0] == 403
    for path in ("/api/feedback", "/api/feedback.csv"):
        assert request(receiver, path, headers={"Host": "attacker.invalid"})[0] == 403
    for invalid in [dict(event(), query="user text"), event(note="x"*121), event(revision=True),
                    event(reason=[]), event(reason=""), event(verdict="accurate", note="comment"),
                    event(verdict="withdrawn"), event(occurred_at=0), event(occurred_at=2**53-1),
                    event(content_revision="../x"), event(event_id="!"), event(card_id="a\nb"),
                    event(note="a\x00b"), event(card_body="private"), event(event_id="a"*161)]:
        code, error, _ = request(receiver, "/api/feedback", invalid)
        assert code == 400 and error["code"] == "INVALID_FEEDBACK"
    assert request(receiver, "/api/feedback")[1]["totals"]["total"] == 0
    submit(receiver, event(note="字"*120))


def test_feedback_concurrent_duplicated_events(receiver):
    events = [feedback_event(event_id=f"feedback:{i}") for i in range(6)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda value: submit(receiver, value), events * 3))
    data = request(receiver, "/api/feedback")[1]
    assert data["totals"]["total"] == 6
    assert len(data["cards"][0]["entries"]) == 6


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
    submit(receiver, feedback_event(note=note, title="<img onerror=x>"))
    assert blocked.wait(timeout=3)
    assert path.read_bytes() == b"previous"
    assert request(receiver, "/api/feedback")[1]["csv_pending"]
    csv_body = request(receiver, "/api/feedback.csv")[1]
    rows = list(csv.reader(io.StringIO(csv_body)))
    assert rows[1][6:9] == ["有问题", "缺少条件", "'" + note]
    monkeypatch.setattr(collector.feedback.CsvMirror, "_replace", original)
    wait_until(lambda: not receiver["server"].mirror.pending)
    assert path.read_bytes() == csv_body.encode("utf-8")
    submit(receiver, feedback_event(event_id="feedback:new", verdict="accurate"))
    wait_until(lambda: not receiver["server"].mirror.pending)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        assert len(list(csv.reader(stream))) == 3


def test_feedback_csv_rebuilt_on_restart_and_dashboard_controls(receiver, collector):
    submit(receiver, feedback_event())
    wait_until(lambda: not receiver["server"].mirror.pending)
    path = receiver["directory"] / "knowledge-feedback.csv"
    path.unlink()
    with collector.create_server(receiver["directory"], port=0) as restarted:
        wait_until(lambda: not restarted.mirror.pending)
        assert "发送条件" in path.read_text(encoding="utf-8-sig")
    page = request(receiver, "/", token=False)[1]
    assert "知识卡反馈" in page and "使用统计" in page and "/api/feedback.csv" in page


def folder_snapshot(name="WiFi 协议", *, previous=None, **kwargs):
    payload = dict(snapshot(**kwargs), schema_version="2.0", knowledge_base_id=name, knowledge_base_name=name)
    if previous is not None:
        payload["previous_knowledge_base_id"] = previous
    return payload


def test_daily_snapshots_combine_copies_but_not_folders_or_environments(receiver):
    first = folder_snapshot(reads=10)
    other = folder_snapshot(reads=6)
    other["source"]["root_key"] = "c" * 64
    for item in [first, deepcopy(first), other, folder_snapshot(reads=12, revision=2),
                 folder_snapshot("WiFi 协议二", reads=3, store="e" * 32),
                 dict(first, environment="test")]:
        assert request(receiver, "/api/ingest", item)[0] == 200
    usage = request(receiver, "/api/summary")[1]
    assert usage["totals"]["reads"] == 21
    assert len(usage["sources"]) == 3
    assert [(v["knowledge_base_id"], v["reads"]) for v in usage["rankings"]["reads"]] == [
        ("WiFi 协议", 18), ("WiFi 协议二", 3)]


def test_legacy_placeholders_never_create_activity_or_csv_rows(receiver):
    yesterday = (datetime.now(timezone(timedelta(hours=8))).date() - timedelta(days=1)).isoformat()
    old = snapshot(revision=0, day=yesterday, searches=0, reads=0, citations=0)
    old["totals"]["empty_searches"] = 0
    old["cards"] = []
    old["coverage"] = {"citations": "unobserved", "incomplete": True}
    assert request(receiver, "/api/ingest", old)[0] == 200
    assert not request(receiver, "/api/ingest", old)[1]["applied"]
    empty = request(receiver, "/api/summary")[1]
    assert empty["state"] == "not_recorded" and empty["sources"] == empty["knowledge_bases"] == []
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    old["source"]["revision"] = 1
    assert request(receiver, "/api/ingest", old)[0] == 200
    assert not request(receiver, f"/api/summary?start={yesterday}&end={yesterday}")[1]["sources"]
    usage = request(receiver, "/api/summary")[1]
    assert usage["state"] == "ready" and len(usage["sources"]) == 1
    assert usage["totals"] == snapshot()["totals"]
    rows = list(csv.reader(io.StringIO(request(receiver, "/api/export.csv")[1])))
    assert "已知缺口" not in rows[0] and len(rows) == 2 and len(rows[0]) == len(rows[1])
    assert "采集缺口" not in request(receiver, "/")[1]


def test_only_active_sources_contribute_status_to_selected_days(receiver):
    old = (datetime.now(timezone(timedelta(hours=8))).date() - timedelta(days=45)).isoformat()
    archived = snapshot(store="e" * 32, day=old, citations=0)
    archived["coverage"] = {"incomplete": True, "citations": "unobserved"}
    assert request(receiver, "/api/ingest", archived)[0] == 200
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    current = request(receiver, "/api/summary?days=7")[1]
    assert len(current["sources"]) == 1 and current["state"] == "ready"
    assert len(request(receiver, "/api/summary?days=90")[1]["sources"]) == 2


def test_explicit_migration_moves_all_days_atomically_and_late_v1_updates_same_copy(receiver):
    yesterday = (datetime.now(timezone(timedelta(hours=8))).date() - timedelta(days=1)).isoformat()
    for payload in (snapshot(day=yesterday), snapshot(), snapshot(store="c" * 32), dict(snapshot(), environment="test")):
        assert request(receiver, "/api/ingest", payload)[0] == 200
    # Conflicting counts must roll back the identity move too.
    assert request(receiver, "/api/ingest", folder_snapshot(previous="wifi", reads=5))[0] == 409
    assert request(receiver, "/api/summary?knowledge_base_id=wifi")[1]["totals"]["reads"] == 12
    new = folder_snapshot(previous="wifi")
    assert request(receiver, "/api/ingest", new)[0] == 200
    assert request(receiver, "/api/ingest", new)[1]["applied"] is False
    assert request(receiver, "/api/summary?knowledge_base_id=wifi")[1]["totals"]["reads"] == 4
    assert request(receiver, "/api/summary?knowledge_base_id=wifi&environment=test")[1]["totals"]["reads"] == 4
    assert request(receiver, "/api/summary")[1]["totals"]["reads"] == 12
    ack = request(receiver, "/api/ingest", snapshot(day=yesterday, reads=8, revision=2))[1]
    assert ack["knowledge_base_id"] == "wifi" and ack["applied"]
    current = request(receiver, "/api/summary")[1]
    assert sorted((s["knowledge_base_id"], s["reads"]) for s in current["rankings"]["reads"]) == [
        ("WiFi 协议", 12), ("wifi", 4)]
    csv_rows = list(csv.reader(io.StringIO(request(receiver, "/api/export.csv")[1])))
    assert sum(row[:2] == ["WiFi 协议"] * 2 for row in csv_rows) == 2
    assert request(receiver, "/api/ingest", folder_snapshot())[0] == 200


def test_ambiguous_or_undeclared_migration_fails_closed(receiver):
    assert request(receiver, "/api/ingest", snapshot())[0] == 200
    for invalid in (folder_snapshot(), folder_snapshot(previous="other")):
        assert request(receiver, "/api/ingest", invalid)[0] == 409
    assert request(receiver, "/api/ingest", dict(snapshot(), knowledge_base_id="manual"))[0] == 200
    assert request(receiver, "/api/ingest", folder_snapshot(previous="wifi"))[0] == 409
    assert {x["knowledge_base_id"] for x in request(receiver, "/api/summary")[1]["sources"]} == {"wifi", "manual"}


def test_fully_parallel_upgrade_records_one_snapshot_and_gates_old_id(receiver):
    data = [folder_snapshot(previous="wifi"), snapshot()] * 4
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda payload: request(receiver, "/api/ingest", payload), data))
    assert all(result[0] == 200 for result in responses)
    usage = request(receiver, "/api/summary")[1]
    assert usage["totals"]["reads"] == 4 and usage["sources"][0]["knowledge_base_id"] == "WiFi 协议"
    assert request(receiver, "/api/ingest", folder_snapshot("other", previous="wifi"))[0] == 409


def test_authorized_connection_check_does_not_write_data(receiver):
    assert request(receiver, "/api/check", {}, token=False)[0] == 401
    assert request(receiver, "/api/check", {}, token=False, headers={"Authorization": "Bearer wrong"})[0] == 401
    assert request(receiver, "/api/check", {"body": "unexpected"})[0] == 400
    assert request(receiver, "/api/check", {}, headers={"Origin": "https://attacker.invalid"})[0] == 403
    assert request(receiver, "/api/check", {})[:2] == (200, {"status": "ok"})
    assert request(receiver, "/api/summary")[1]["knowledge_bases"] == []


def test_explicit_dashboard_origin_allows_read_only_access_with_strict_host(receiver, collector):
    site = "https://knowledge.example:8443"
    headers = {"Host": "knowledge.example:8443", "Origin": site}
    assert request(receiver, "/", token=False, headers=headers)[0] == 403
    with collector.create_server(receiver["directory"], port=0, dashboard_origin=site) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        session = {**receiver, "url": "http://127.0.0.1:" + str(server.server_address[1])}
        try:
            for path in ("/", "/api/summary", "/api/export.csv", "/api/feedback", "/api/feedback.csv"):
                code, body, _ = request(session, path, token=False, headers=headers)
                assert code == 200 and receiver["token"] not in str(body)
                for override in ({"Host": "localhost"}, {"Origin": "http://knowledge.example:8443"},
                                 {"Host": "bad.invalid@knowledge.example:8443"}, {"Host": "knowledge.example"}):
                    assert request(session, path, token=False, headers={**headers, **override})[0] == 403
            for path in ("/api/check", "/api/ingest", "/api/feedback"):
                assert request(session, path, {}, token=False, headers=headers)[0] == 401
            assert request(session, "/api/check", {}, headers=headers)[0] == 200
            assert request(session, "/", token=False, headers={"Host": headers["Host"]})[0] == 200
            assert request(session, "/config.json", token=False, headers=headers)[0] == 404
        finally:
            server.shutdown()
            worker.join(timeout=5)


@pytest.mark.parametrize("bad", ["*", "knowledge.example", "ftp://server", "http://", "http://*:123",
                                 "http://u:p@server", "http://a.com:99999", "https://a.com/path",
                                 "http://server?x=7", "http://host#abc", "http://bad\nname"])
def test_invalid_dashboard_origin_fails_closed(collector, tmp_path, bad):
    with pytest.raises(collector.CollectorError):
        collector.create_server(tmp_path / "invalid", port=0, dashboard_origin=bad)
    assert not (tmp_path / "invalid").exists()


def test_upgrading_existing_collection_reuses_database_token_and_migrates_on_startup(collector, tmp_path):
    location = tmp_path / "prior"
    token = collector.initialize(location)["token"]
    collector._ingest(location, snapshot())
    with sqlite3.connect(location / "collection.sqlite") as db:
        db.execute("DROP TABLE IF EXISTS folder_sources")
        db.execute("DROP TABLE IF EXISTS feedback_events")
    for _ in range(2):
        with collector.create_server(location, port=0):
            assert collector._ingest(location, folder_snapshot(previous="wifi"))["status"] == "ok"
            assert collector._summary(location, "")["totals"]["reads"] == 4
    assert json.loads((location / "config.json").read_bytes())["ingest_token"] == token
