"""The separately installed reporter and receiver agree on the public wire contract."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib
import json
from pathlib import Path
import threading
from urllib.request import urlopen

import pytest


COLLECTOR = Path(__file__).resolve().parents[1]
CLI = COLLECTOR.parent / "knowledge-cli"
GOLDEN = {
    "schema_version": "1.0",
    "knowledge_base_id": "wifi-collection",
    "knowledge_base_name": "WiFi 协议库",
    "environment": "production",
    "source": {"store_id": "a" * 32, "root_key": "b" * 64, "revision": 7,
               "recorded_since": "2026-12-06T00:00:00+08:00"},
    "coverage": {"citations": "observed", "incomplete": True},
    "day": "2026-12-06",
    "totals": {"searches": 3, "empty_searches": 1, "reads": 2, "citations": 1},
    "cards": [{"card_id": "协议-802.11be", "title": "Wi-Fi: DSCP → UP → AC",
               "reads": 2, "citations": 1}],
}
# Frozen canonical-JSON SHA256. This is not calculated by either implementation.
GOLDEN_DIGEST = "1859da84e6d0fc8d4f2a8334c8fe9f5893acfe0602c2b8c50c50d56df07ab687"


@pytest.fixture
def peers(monkeypatch):
    # Test-time imports compare independently deployable peers. Neither product
    # imports its sibling or relies on the repository layout at runtime.
    if not (CLI / "runtime" / "himate_knowledge").is_dir():
        pytest.skip("Cross-package compatibility needs the separately maintained CLI source")
    monkeypatch.syspath_prepend(str(CLI / "runtime"))
    monkeypatch.syspath_prepend(str(COLLECTOR))
    return (importlib.import_module("himate_knowledge.usage_collection_protocol"),
            importlib.import_module("himate_knowledge_collector.protocol"),
            importlib.import_module("himate_knowledge.usage_reporting"))


def test_frozen_v1_snapshot_has_the_same_digest_in_independent_peers(peers):
    reporter, receiver, _ = peers
    assert reporter.validate_snapshot is not receiver.validate_snapshot
    assert reporter.snapshot_digest is not receiver.snapshot_digest
    assert reporter.validate_snapshot.__module__ != receiver.validate_snapshot.__module__
    for implementation in (reporter, receiver):
        assert implementation.validate_snapshot(deepcopy(GOLDEN)) == GOLDEN
        assert implementation.snapshot_digest(GOLDEN) == GOLDEN_DIGEST


@pytest.mark.parametrize("change", [
    lambda value: value.update(schema_version="2.0"),
    lambda value: value.update(question="must not be collected"),
    lambda value: value["source"].update(revision=True),
    lambda value: value["coverage"].update(citations="partial"),
])
def test_independent_validators_reject_incompatible_or_private_payloads(peers, change):
    for implementation in peers[:2]:
        payload = deepcopy(GOLDEN)
        change(payload)
        with pytest.raises(ValueError) as error:
            implementation.validate_snapshot(payload)
        assert error.value.code == "INVALID_USAGE_SNAPSHOT"


def test_cli_http_sender_receives_exact_ack_deduplication_and_partial_coverage(peers, tmp_path):
    reporter, _, client = peers
    receiver = importlib.import_module("himate_knowledge_collector.server")
    directory = tmp_path / "independent-receiver"
    token = receiver.initialize(directory)["token"]
    server = receiver.create_server(directory, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    address = "http://127.0.0.1:" + str(server.server_address[1])
    try:
        payload = deepcopy(GOLDEN)
        payload["day"] = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        expected = {"status": "ok", "knowledge_base_id": payload["knowledge_base_id"],
                    "environment": "production", "source": {key: payload["source"][key]
                    for key in ("store_id", "root_key", "revision")}, "day": payload["day"],
                    "digest": reporter.snapshot_digest(payload), "stored_revision": 7}
        # The unmodified CLI transport sends to an independently implemented
        # HTTP server. A replay must not add a second copy of the cumulative day.
        assert client.send_snapshot(address, token, payload) == {**expected, "applied": True}
        assert client.send_snapshot(address, token, payload) == {**expected, "applied": False}
        unknown = deepcopy(payload)
        unknown["source"]["store_id"] = "c" * 32
        unknown["coverage"] = {"citations": "unobserved", "incomplete": False}
        unknown["totals"]["citations"] = unknown["cards"][0]["citations"] = 0
        assert client.send_snapshot(address, token, unknown)["applied"] is True
        with urlopen(address + "/api/summary?days=7", timeout=5) as response:
            summary = json.load(response)
        assert summary["totals"] == {"searches": 6, "empty_searches": 2, "reads": 4, "citations": 1}
        assert summary["state"] == "partial"
        assert summary["coverage"] == {"citations": "partial", "incomplete": False}
        assert len(summary["sources"]) == 2
        assert token not in json.dumps(summary, ensure_ascii=False)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_folder_snapshot_and_optional_previous_id_have_identical_wire_contract(peers):
    for implementation in peers[:2]:
        body = dict(GOLDEN, schema_version="2.0", knowledge_base_id="WiFi 协议", knowledge_base_name="WiFi 协议")
        assert implementation.validate_snapshot(deepcopy(body)) == body
        migrated = dict(body, previous_knowledge_base_id="wifi-collection")
        assert implementation.validate_snapshot(deepcopy(migrated)) == migrated
        for name in (" WiFi", "wifi ", "wifi\nA", "a/b", "a\\b", ".", "..", "a" * 161):
            with pytest.raises(ValueError):
                implementation.validate_snapshot(dict(body, knowledge_base_id=name, knowledge_base_name=name))
        for invalid in (dict(GOLDEN, previous_knowledge_base_id="old"), dict(body, previous_knowledge_base_id=None),
                        dict(body, previous_knowledge_base_id="bad /"), dict(body, previous_knowledge_base_id=""),
                        dict(body, knowledge_base_name="wrong"),
                        dict(body, knowledge_base_id="same", knowledge_base_name="same", previous_knowledge_base_id="same")):
            with pytest.raises(ValueError):
                implementation.validate_snapshot(deepcopy(invalid))
