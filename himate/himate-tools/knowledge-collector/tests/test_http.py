"""Public HTTP acceptance for the account-independent usage receiver."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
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
