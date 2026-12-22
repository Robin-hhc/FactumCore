"""Public CLI usage counters with an isolated account and synthetic knowledge."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import importlib
import os
import time
import re
import sqlite3
import stat
from types import SimpleNamespace

import pytest

from integration import test_single_file_cli as support


knowledge = support.knowledge


def usage_store(root):
    return root / "artifacts/usage.sqlite"


@pytest.fixture(autouse=True)
def account(tmp_path, monkeypatch):
    home = tmp_path / "usage-account"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


def summary(root, **request):
    code, result = support.invoke(root, "usage", "summary", request=request)
    assert code == 0, result
    assert result["status"] == "ok" and result["phase"] == "listed"
    return result["data"]


@pytest.fixture
def populated(knowledge):
    (knowledge / "docs-raw/specs/original.md").write_text("# Original\n", encoding="utf-8")
    assert support.invoke(knowledge, "source", "register", request={
        "path": "docs-raw/specs/original.md", "source_id": "doc-original",
    })[0] == 0
    support._panel_card(knowledge, "alpha", [{"doc_id": "doc-original", "line_start": 1, "line_end": 1}],
                        "# Alpha rule\n\nNeedle applies here. Private body stays out of usage.\n")
    assert support.invoke(knowledge, "maintain", "reindex")[0] == 0
    return knowledge


@pytest.fixture
def usage(monkeypatch):
    monkeypatch.syspath_prepend(str(support.SOURCE / "runtime"))
    return importlib.import_module("himate_knowledge.usage")


def test_summary_before_first_use_is_explicit_and_does_not_create_state(knowledge, account):
    result = summary(knowledge)
    assert result["schema_version"] == "1.0"
    assert result["state"] == "not_recorded"
    assert result["timezone"] == "+08:00"
    assert result["totals"] == {"searches": 0, "empty_searches": 0, "reads": 0, "citations": 0}
    assert result["rankings"] == {"reads": [], "citations": []}
    assert result["sources"] == []
    assert result["coverage"] == {"citations": "unobserved", "incomplete": False}
    assert len(result["daily"]) == 7
    assert all(row[field] is None for row in result["daily"] for field in ("searches", "empty_searches", "reads", "citations"))
    assert "card_counts" not in result
    assert not (account / ".himate/knowledge/state").exists()
    assert not usage_store(knowledge).exists()
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()


@pytest.mark.parametrize(("days", "start"), [(1, "2026-12-09"), (7, "2026-12-03"), (30, "2026-11-10")])
def test_daily_unrecorded_windows_are_unknown_and_read_only(knowledge, account, tmp_path, usage, days, start):
    now = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)
    result = usage.summary(knowledge, support.SOURCE, {"days": days}, now=now)
    dates = [(datetime.fromisoformat(start).date() + timedelta(days=i)).isoformat() for i in range(days)]
    expected = [{"date": day, "searches": None, "empty_searches": None, "reads": None, "citations": None} for day in dates]
    assert result["window"] == {"start_date": start, "end_date": "2026-12-09"}
    assert result["daily"] == expected
    assert not (account / ".himate/knowledge/state").exists()
    other = tmp_path / "recorded-other-root"
    other.mkdir()
    usage.record(other, support.SOURCE, "search", {"matches": []}, now=now)
    store = usage_store(other)
    before = (store.stat().st_mtime_ns, store.read_bytes())
    assert usage.summary(knowledge, support.SOURCE, {"days": days}, now=now)["daily"] == expected
    assert (store.stat().st_mtime_ns, store.read_bytes()) == before
    assert not usage_store(knowledge).exists()
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()


def test_successful_calls_count_once_and_survive_new_processes(populated, account):
    assert support.invoke(populated, "search", "needle")[0] == 0
    assert support.invoke(populated, "search", "unmatched-private-query")[0] == 0
    assert support.invoke(populated, "read", "alpha")[0] == 0
    assert support.invoke(populated, "read", "not-found")[0] == 2
    result = summary(populated, include_card_counts=True)
    assert result["state"] == "ready"
    assert result["totals"] == {"searches": 2, "empty_searches": 1, "reads": 1, "citations": 0}
    cards = [{"card_id": "alpha", "title": "Alpha rule", "reads": 1, "citations": 0}]
    assert result["rankings"] == {"reads": cards, "citations": []}
    assert result["card_counts"] == cards
    assert len(result["sources"]) == 1
    source = result["sources"][0]
    assert source["kind"] == "cli" and source["revision"] == 3
    assert re.fullmatch(r"[0-9a-f]{64}", source["root_key"])
    assert source["store_id"] and source["recorded_since"]
    assert summary(populated, include_card_counts=True) == result
    assert not (account / ".himate/knowledge/state/usage.sqlite").exists()
    stored = usage_store(populated).read_bytes()
    assert b"unmatched-private-query" not in stored
    assert b"Private body stays out of usage" not in stored


@pytest.mark.parametrize("existing", [True, False])
def test_readonly_gap_survives_recovery_and_stays_in_its_library(knowledge, account, usage, monkeypatch, existing):
    if existing:
        usage.record(knowledge, support.SOURCE, "search", {"matches": []})
    key = usage.root_key(knowledge)
    local = usage_store(knowledge).with_name("usage-gap-" + key)
    fallback = account / ".himate/knowledge/state" / local.name
    touch = type(local).touch

    def deny_local(path, *args, **kwargs):
        if path == local:
            raise PermissionError("read-only knowledge root")
        return touch(path, *args, **kwargs)

    with monkeypatch.context() as blocked:
        blocked.setattr(type(local), "touch", deny_local)
        usage.mark_incomplete(knowledge, support.SOURCE)
        usage.mark_incomplete(knowledge, support.SOURCE)
    assert fallback.is_file() and not local.exists()
    assert summary(knowledge)["coverage"]["incomplete"] is True
    sibling = knowledge.parent / "sibling"
    sibling.mkdir()
    assert not usage.summary(sibling, support.SOURCE, {})["coverage"]["incomplete"]
    usage.record(knowledge, support.SOURCE, "search", {"matches": []})
    assert summary(knowledge)["totals"]["searches"] == int(existing) + 1
    code, result = support.invoke(knowledge, "usage", "export", request={"knowledge_base_id": "wifi"})
    assert code == 0 and result["data"]["snapshots"][0]["coverage"]["incomplete"] is True


def test_locked_statistics_do_not_fail_knowledge_and_expose_incomplete_coverage(populated, usage):
    assert support.invoke(populated, "read", "alpha")[0] == 0
    with closing(sqlite3.connect(usage_store(populated))) as locked:
        locked.execute("BEGIN EXCLUSIVE")
        code, result = support.invoke(populated, "search", "needle")
        assert code == 0 and result["phase"] == "searched"
        assert result["data"]["matches"][0]["card_id"] == "alpha"
    result = summary(populated)
    assert result["totals"] == {"searches": 0, "empty_searches": 0, "reads": 1, "citations": 0}
    assert result["coverage"]["incomplete"] is True
    assert (populated / "artifacts" / ("usage-gap-" + usage.root_key(populated))).is_file()


def test_invalid_storage_location_is_an_error_for_summary_not_fake_zero(populated, account):
    state = account / ".himate/knowledge/state"
    state.parent.mkdir(parents=True)
    state.write_text("An unrelated local file\n", encoding="utf-8")
    assert support.invoke(populated, "search", "needle")[0] == 0
    code, result = support.invoke(populated, "usage", "summary")
    assert code == 2 and result["diagnostics"][0]["code"] == "USAGE_UNAVAILABLE"
    assert state.read_text(encoding="utf-8") == "An unrelated local file\n"


def test_invalid_store_target_does_not_break_reads_or_fall_back_to_shared_state(populated, account):
    usage_store(populated).mkdir()
    code, read = support.invoke(populated, "library", "read", request={"card_id": "alpha"})
    assert code == 0 and read["data"]["card_id"] == "alpha"
    code, result = support.invoke(populated, "usage", "summary")
    assert code == 2 and result["diagnostics"][0]["code"] == "USAGE_UNAVAILABLE"
    assert usage_store(populated).is_dir()
    assert not (account / ".himate/knowledge/state/usage.sqlite").exists()


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_checkout_cannot_share_usage_store_or_journal_via_hardlink(knowledge, tmp_path, usage, suffix):
    other = tmp_path / "other"
    other.mkdir()
    usage.record(other, support.SOURCE, "search", {"matches": []})
    foreign = usage_store(other)
    before = foreign.read_bytes()
    local = usage_store(knowledge)
    local.parent.mkdir(exist_ok=True)
    shared = local.with_name(local.name + suffix)
    os.link(foreign, shared)
    try:
        with pytest.raises(usage.NodeError) as caught:
            usage.record(knowledge, support.SOURCE, "search", {"matches": []})
        assert caught.value.code == "USAGE_UNAVAILABLE"
        assert foreign.read_bytes() == before
    finally:
        shared.unlink()


@pytest.mark.parametrize("unlinked", [False, True])
def test_commit_removing_another_writers_journal_does_not_drop_usage(knowledge, usage, monkeypatch, unlinked):
    usage.record(knowledge, support.SOURCE, "search", {"matches": []})
    journal = usage_store(knowledge).with_name("usage.sqlite-journal")
    lstat = type(journal).lstat
    observed = []

    def during_commit(path):
        if path != journal:
            return lstat(path)
        observed.append(path)
        if unlinked:
            # Linux lstat can observe the regular file with its last link removed.
            return SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=0)
        raise FileNotFoundError(path)

    with monkeypatch.context() as patch:
        patch.setattr(type(journal), "lstat", during_commit)
        usage.record(knowledge, support.SOURCE, "read", {"card_id": "alpha"})
    assert observed
    result = usage.summary(knowledge, support.SOURCE, {})
    assert result["totals"] == {"searches": 1, "empty_searches": 1, "reads": 1, "citations": 0}
    assert not result["coverage"]["incomplete"]


def test_aliases_and_explicit_tool_calls_are_all_counted_once(populated):
    searches = (
        (("search", "needle"), None),
        (("query", "needle"), None),
        (("query", "search", "needle"), None),
        (("library", "search"), {"query": "needle"}),
        (("panel", "--action", "search"), {"query": "needle"}),
    )
    reads = (
        (("read", "alpha"), None),
        (("query", "read", "alpha"), None),
        (("library", "read"), {"card_id": "alpha"}),
        (("panel", "--action", "read"), {"card_id": "alpha"}),
    )
    for arguments, request in (*searches, *reads):
        assert support.invoke(populated, *arguments, "--usage-origin", "tool", request=request)[0] == 0
    assert summary(populated)["totals"] == {"searches": 5, "empty_searches": 0, "reads": 4, "citations": 0}
    for arguments, request in (*searches, *reads):
        assert support.invoke(populated, *arguments, request=request)[0] == 0
    result = summary(populated)
    assert result["totals"] == {"searches": 10, "empty_searches": 0, "reads": 8, "citations": 0}
    assert result["sources"][0]["revision"] == 18
    assert support.invoke(populated, "library", "overview")[0] == 0
    assert support.invoke(populated, "library", "cards", request={"query": "needle"})[0] == 0
    assert support.invoke(populated, "library", "graph", request={"scope": "global"})[0] == 0
    assert summary(populated) == result


def test_background_reads_and_searches_do_not_enter_tool_usage(populated):
    for arguments, data in (
        (("search", "needle"), None),
        (("read", "alpha"), None),
        (("library", "read"), {"card_id": "alpha"}),
    ):
        assert support.invoke(populated, *arguments, "--usage-origin", "background", request=data)[0] == 0
    assert summary(populated)["state"] == "not_recorded"
    assert support.invoke(populated, "read", "alpha")[0] == 0
    assert summary(populated)["totals"]["reads"] == 1
    code, result = support.invoke(populated, "read", "alpha", "--usage-owner", "host")
    assert code == 2 and result["diagnostics"][0]["code"] == "INVALID_ARGUMENT"


@pytest.mark.parametrize("usage_request", [
    {"days": True}, {"days": 2}, {"days": "7"}, {"limit": 0}, {"limit": 101},
    {"limit": False}, {"include_card_counts": 1}, {"query": "private"},
])
def test_summary_rejects_ambiguous_or_unknown_inputs_without_creating_state(knowledge, account, usage_request):
    code, result = support.invoke(knowledge, "usage", "summary", request=usage_request)
    assert code == 2 and result["diagnostics"][0]["code"] == "INVALID_USAGE_REQUEST"
    assert not (account / ".himate/knowledge/state").exists()
    assert not usage_store(knowledge).exists()


def test_beijing_dates_full_card_counts_and_stable_ties(knowledge, usage):
    for timestamp, card in (
        (datetime(2026, 12, 2, 15, 59, tzinfo=timezone.utc), "outside"),
        (datetime(2026, 12, 2, 16, 0, tzinfo=timezone.utc), "alpha"),
        (datetime(2026, 12, 8, 15, 59, tzinfo=timezone.utc), "beta"),
        (datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc), "gamma"),
    ):
        usage.record(knowledge, support.SOURCE, "read", {"card_id": card, "title": card.title()}, now=timestamp)
    now = datetime(2026, 12, 8, 16, 1, tzinfo=timezone.utc)
    result = usage.summary(knowledge, support.SOURCE, {"days": 7, "limit": 1, "include_card_counts": True}, now=now)
    assert result["window"] == {"start_date": "2026-12-03", "end_date": "2026-12-09"}
    assert result["totals"]["reads"] == 3
    assert [row["card_id"] for row in result["rankings"]["reads"]] == ["alpha"]
    assert [row["card_id"] for row in result["card_counts"]] == ["alpha", "beta", "gamma"]
    assert usage.summary(knowledge, support.SOURCE, {"days": 1}, now=now)["totals"]["reads"] == 1
    assert usage.summary(knowledge, support.SOURCE, {"days": 30}, now=now)["totals"]["reads"] == 4
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()


@pytest.mark.parametrize(("days", "start", "searches", "empty"), [
    (1, "2026-12-09", 1, 0), (7, "2026-12-03", 4, 2), (30, "2026-11-10", 4, 2),
])
def test_daily_collected_days_fill_zero_with_beijing_boundary_and_matching_totals(knowledge, usage, days, start, searches, empty):
    # Deliberately record out of order, including both sides of +08 midnight.
    for timestamp, matches in (
        (datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc), [{"card_id": "a"}]),
        (datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc), []),
        (datetime(2026, 12, 5, 15, 59, 59, 999000, tzinfo=timezone.utc), [{"card_id": "a"}]),
        (datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc), []),
    ):
        usage.record(knowledge, support.SOURCE, "search", {"matches": matches}, now=timestamp)
    usage.mark_incomplete(knowledge, support.SOURCE)
    store = usage_store(knowledge)
    before = (store.stat().st_mtime_ns, store.read_bytes())
    result = usage.summary(knowledge, support.SOURCE, {"days": days}, now=datetime(2026, 12, 8, 16, 1, tzinfo=timezone.utc))
    assert result["sources"][0]["recorded_since"] == "2026-12-05T15:00:00+00:00"
    assert result["coverage"]["incomplete"] is True
    assert result["totals"]["searches"] == searches
    assert result["totals"]["empty_searches"] == empty
    dates = [(datetime.fromisoformat(start).date() + timedelta(days=i)).isoformat() for i in range(days)]
    known = {"2026-12-05": (2, 1), "2026-12-06": (1, 1), "2026-12-09": (1, 0)}
    expected = []
    for day in dates:
        counts = (None, None) if day < "2026-12-05" else known.get(day, (0, 0))
        expected.append({"date": day, "searches": counts[0], "empty_searches": counts[1],
                         "reads": None if counts[0] is None else 0, "citations": None})
    assert result["daily"] == expected
    for field in ("searches", "empty_searches", "reads", "citations"):
        assert sum(row[field] for row in result["daily"] if row[field] is not None) == result["totals"][field]
    assert (store.stat().st_mtime_ns, store.read_bytes()) == before
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()


def test_daily_sync_backdates_collection_by_beijing_day_and_retry_preserves_counts(knowledge, usage):
    now = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
    usage.record(knowledge, support.SOURCE, "search", {"matches": []}, now=now)
    first = usage.summary(knowledge, support.SOURCE, {"days": 7}, now=now)
    assert [row["searches"] for row in first["daily"]] == [None, None, None, None, None, None, 1]
    events = [
        {"event_id": "daily:cache", "type": "cache_read", "card_id": "alpha", "title": "Alpha",
         "occurred_at": int(datetime(2026, 12, 6, 0, 0, tzinfo=timezone.utc).timestamp()) * 1000},
        {"event_id": "daily:citation", "type": "citation", "card_id": "alpha", "title": "Alpha",
         "occurred_at": int(datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc).timestamp()) * 1000},
    ]
    result = usage.sync(knowledge, support.SOURCE, {"events": events, "days": 7}, now=now)
    assert result["acknowledged_event_ids"] == ["daily:cache", "daily:citation"]
    assert result["sources"][0]["recorded_since"] == "2026-12-05T16:00:00+00:00"
    assert result["sources"][0]["revision"] == 3
    assert result["totals"] == {"searches": 1, "empty_searches": 1, "reads": 1, "citations": 1}
    assert result["daily"] == [
        {"date": "2026-12-03", "searches": None, "empty_searches": None, "reads": None, "citations": None},
        {"date": "2026-12-04", "searches": None, "empty_searches": None, "reads": None, "citations": None},
        {"date": "2026-12-05", "searches": None, "empty_searches": None, "reads": None, "citations": None},
        {"date": "2026-12-06", "searches": 0, "empty_searches": 0, "reads": 1, "citations": 1},
        {"date": "2026-12-07", "searches": 0, "empty_searches": 0, "reads": 0, "citations": 0},
        {"date": "2026-12-08", "searches": 0, "empty_searches": 0, "reads": 0, "citations": 0},
        {"date": "2026-12-09", "searches": 1, "empty_searches": 1, "reads": 0, "citations": 0},
    ]
    assert usage.sync(knowledge, support.SOURCE, {"events": events, "days": 7}, now=now) == result
    store = usage_store(knowledge)
    before = (store.stat().st_mtime_ns, store.read_bytes())
    assert usage.summary(knowledge, support.SOURCE, {"days": 7}, now=now) == {
        key: value for key, value in result.items() if key != "acknowledged_event_ids"
    }
    assert (store.stat().st_mtime_ns, store.read_bytes()) == before
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()


@pytest.mark.parametrize(("days", "expected_reads"), [(1, 1), (7, 3), (30, 3)])
def test_daily_reads_are_known_but_unobserved_citations_stay_unknown(knowledge, usage, days, expected_reads):
    for timestamp, identity in (
        (datetime(2026, 12, 5, 15, 59, tzinfo=timezone.utc), "a"),
        (datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc), "b"),
        (datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc), "c"),
    ):
        usage.record(knowledge, support.SOURCE, "read", {"card_id": identity}, now=timestamp)
    store = usage_store(knowledge)
    before = (store.stat().st_mtime_ns, store.read_bytes())
    result = usage.summary(knowledge, support.SOURCE, {"days": days}, now=datetime(2026, 12, 9, tzinfo=timezone.utc))
    assert result["coverage"] == {"citations": "unobserved", "incomplete": False}
    assert result["totals"]["reads"] == expected_reads
    assert result["totals"]["citations"] == 0
    for day in result["daily"]:
        expected = None if day["date"] < "2026-12-05" else int(day["date"] in {"2026-12-05", "2026-12-06", "2026-12-09"})
        assert day["reads"] == expected
        assert day["citations"] is None
    for field in ("searches", "empty_searches", "reads", "citations"):
        assert sum(day[field] for day in result["daily"] if day[field] is not None) == result["totals"][field]
    assert (store.stat().st_mtime_ns, store.read_bytes()) == before
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()


@pytest.mark.parametrize(("days", "reads", "citations"), [(1, 1, 1), (7, 3, 2), (30, 3, 2)])
def test_daily_four_metrics_share_the_window_and_preserve_sync_deduplication(knowledge, usage, days, reads, citations):
    now = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
    usage.record(knowledge, support.SOURCE, "search", {"matches": []}, now=now)
    for timestamp in (datetime(2026, 12, 5, 15, 59, tzinfo=timezone.utc), datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)):
        usage.record(knowledge, support.SOURCE, "read", {"card_id": "alpha"}, now=timestamp)
    events = [
        event("lines:cache", occurred_at=int(datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc).timestamp()) * 1000),
        event("lines:cite-old", kind="citation", occurred_at=int(datetime(2026, 12, 5, 15, 59, tzinfo=timezone.utc).timestamp()) * 1000),
        event("lines:cite-new", kind="citation", occurred_at=int(datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc).timestamp()) * 1000),
    ]
    result = usage.sync(knowledge, support.SOURCE, {"days": days, "events": events}, now=now)
    assert result["coverage"]["citations"] == "observed"
    assert result["totals"] == {"searches": 1, "empty_searches": 1, "reads": reads, "citations": citations}
    assert len(result["daily"]) == days
    for day in result["daily"]:
        if day["date"] < "2026-12-05":
            assert all(day[field] is None for field in ("searches", "empty_searches", "reads", "citations"))
        else:
            assert day["reads"] == int(day["date"] in {"2026-12-05", "2026-12-06", "2026-12-09"})
            assert day["citations"] == int(day["date"] in {"2026-12-05", "2026-12-09"})
    for field in ("searches", "empty_searches", "reads", "citations"):
        assert sum(day[field] for day in result["daily"] if day[field] is not None) == result["totals"][field]
    assert result["acknowledged_event_ids"] == ["lines:cache", "lines:cite-old", "lines:cite-new"]
    assert usage.sync(knowledge, support.SOURCE, {"days": days, "events": events}, now=now) == result
    store = usage_store(knowledge)
    before = (store.stat().st_mtime_ns, store.read_bytes())
    assert usage.summary(knowledge, support.SOURCE, {"days": days}, now=now)["daily"] == result["daily"]
    assert (store.stat().st_mtime_ns, store.read_bytes()) == before


@pytest.mark.parametrize("days", [1, 7, 30])
def test_observed_citation_outside_window_allows_known_daily_zero(knowledge, usage, days):
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    usage.sync(knowledge, support.SOURCE, {"events": [event("old-citation", kind="citation",
        occurred_at=int(datetime(2026, 11, 1, 16, 0, tzinfo=timezone.utc).timestamp()) * 1000)]}, now=now)
    result = usage.summary(knowledge, support.SOURCE, {"days": days}, now=now)
    assert result["coverage"]["citations"] == "observed"
    assert result["totals"]["citations"] == 0
    assert len(result["daily"]) == days
    assert all(day["citations"] == 0 for day in result["daily"])


def test_distinct_roots_do_not_mix_even_with_the_same_workspace_id(knowledge, tmp_path, usage):
    other = tmp_path / "other-checkout"
    other.mkdir()
    usage.record(knowledge, support.SOURCE, "search", {"matches": []})
    usage.record(other, support.SOURCE, "read", {"card_id": "alpha", "title": "Alpha"})
    first = usage.summary(knowledge, support.SOURCE, {})
    second = usage.summary(other, support.SOURCE, {})
    assert first["totals"] == {"searches": 1, "empty_searches": 1, "reads": 0, "citations": 0}
    assert second["totals"] == {"searches": 0, "empty_searches": 0, "reads": 1, "citations": 0}
    assert first["sources"][0]["root_key"] != second["sources"][0]["root_key"]
    assert first["sources"][0]["store_id"] != second["sources"][0]["store_id"]
    assert usage_store(knowledge).is_file() and usage_store(other).is_file()
    assert not usage_store(knowledge).samefile(usage_store(other))


def test_locked_sibling_cannot_block_queries_sync_or_reindex(populated, tmp_path, usage):
    sibling = tmp_path / "sibling"
    sibling.mkdir()
    usage.record(sibling, support.SOURCE, "read", {"card_id": "alpha", "title": "Sibling"})
    with closing(sqlite3.connect(usage_store(sibling))) as locked:
        locked.execute("BEGIN EXCLUSIVE")
        code, result = support.invoke(populated, "library", "search", request={"query": "needle"})
        assert code == 0 and result["data"]["matches"][0]["card_id"] == "alpha"
        code, read = support.invoke(populated, "library", "read", request={"card_id": "alpha"})
        assert code == 0 and read["data"]["card_id"] == "alpha"
        batch = {"events": [event(kind="citation")]}
        code, receipt = support.invoke(populated, "usage", "sync", request=batch)
        assert code == 0 and receipt["data"]["acknowledged_event_ids"] == ["event:1"]
        before = summary(populated)
        assert before["totals"] == {"searches": 1, "empty_searches": 0, "reads": 1, "citations": 1}
        assert not before["coverage"]["incomplete"]
        assert support.invoke(populated, "maintain", "reindex")[0] == 0
        assert support.invoke(populated, "usage", "sync", request=batch)[0] == 0
        assert summary(populated) == before
    assert usage.summary(sibling, support.SOURCE, {})["sources"][0]["revision"] == 1


def test_parallel_cli_processes_keep_all_successful_reads(populated):
    def read(_):
        code, result = support.invoke(populated, "library", "read", request={"card_id": "alpha"})
        assert code == 0 and result["phase"] == "read"
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(read, range(12)))
    result = summary(populated)
    assert result["totals"]["reads"] == 12
    assert result["sources"][0]["revision"] == 12
    assert result["coverage"]["incomplete"] is False


def test_corrupt_statistics_are_preserved_and_cannot_be_misreported_as_zero(populated):
    assert support.invoke(populated, "read", "alpha")[0] == 0
    path = usage_store(populated)
    damaged = b"not a sqlite database: preserve this failure\n"
    path.write_bytes(damaged)
    assert support.invoke(populated, "search", "needle")[0] == 0
    code, result = support.invoke(populated, "usage", "summary")
    assert code == 2 and result["diagnostics"][0]["code"] == "USAGE_UNAVAILABLE"
    assert path.read_bytes() == damaged


def test_sync_persists_cache_and_citation_once_across_process_retries(knowledge):
    timestamp = int(time.time() * 1000)
    events = [
        {"event_id": "cache:1", "type": "cache_read", "card_id": "alpha", "title": "Alpha", "occurred_at": timestamp},
        {"event_id": "cite:1", "type": "citation", "card_id": "alpha", "title": "Alpha", "occurred_at": timestamp},
    ]
    first_code, first = support.invoke(knowledge, "usage", "sync", request={"events": events, "include_card_counts": True})
    assert first_code == 0, first
    result = first["data"]
    assert result["acknowledged_event_ids"] == ["cache:1", "cite:1"]
    assert result["totals"] == {"searches": 0, "empty_searches": 0, "reads": 1, "citations": 1}
    assert result["card_counts"] == [{"card_id": "alpha", "title": "Alpha", "reads": 1, "citations": 1}]
    assert result["coverage"]["citations"] == "observed"
    assert len(result["daily"]) == 7
    assert all(row["searches"] is None and row["empty_searches"] is None for row in result["daily"][:-1])
    assert result["daily"][-1] == {"date": result["window"]["end_date"], "searches": 0, "empty_searches": 0,
                                   "reads": 1, "citations": 1}
    code, retried = support.invoke(knowledge, "usage", "sync", request={"events": events, "include_card_counts": True})
    assert code == 0 and retried == first
    saved = summary(knowledge, include_card_counts=True)
    assert saved == {key: value for key, value in result.items() if key != "acknowledged_event_ids"}
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()


def event(identity="event:1", *, kind="cache_read", card="alpha", **changes):
    return {"event_id": identity, "type": kind, "card_id": card,
            "occurred_at": int(time.time() * 1000), **changes}


@pytest.mark.parametrize("change", [
    {"event_id": ""}, {"event_id": "id with spaces"}, {"event_id": "x" * 161},
    {"type": "search"}, {"type": []}, {"card_id": ""}, {"card_id": "x" * 257}, {"card_id": "tab\tcard"},
    {"title": None}, {"title": "x" * 513}, {"occurred_at": True}, {"occurred_at": 1.5},
    {"occurred_at": 10 ** 30}, {"root": "/other-library"},
])
def test_sync_validates_the_complete_batch_before_writing(knowledge, account, change):
    valid = event("valid-first")
    invalid = event("invalid-last", **change)
    code, result = support.invoke(knowledge, "usage", "sync", request={"events": [valid, invalid]})
    assert code == 2 and result["diagnostics"][0]["code"] == "INVALID_USAGE_REQUEST"
    assert "acknowledged_event_ids" not in result["data"]
    assert summary(knowledge)["state"] == "not_recorded"
    assert not (account / ".himate/knowledge/state").exists()
    assert not usage_store(knowledge).exists()


def test_sync_conflicting_existing_id_rolls_back_all_new_events(knowledge):
    saved = event("same-id")
    assert support.invoke(knowledge, "usage", "sync", request={"events": [saved]})[0] == 0
    before = summary(knowledge)
    added = event("new-id", kind="citation", card="beta")
    conflict = {**saved, "title": "Changed payload"}
    code, result = support.invoke(knowledge, "usage", "sync", request={"events": [added, conflict]})
    assert code == 2 and result["diagnostics"][0]["code"] == "USAGE_EVENT_CONFLICT"
    assert "acknowledged_event_ids" not in result["data"]
    assert summary(knowledge) == before
    code, retried = support.invoke(knowledge, "usage", "sync", request={"events": [added]})
    assert code == 0 and retried["data"]["totals"]["citations"] == 1


def test_sync_duplicate_ids_in_one_batch_are_unique_or_rejected_atomically(knowledge):
    saved = event("same-id", kind="citation")
    code, result = support.invoke(knowledge, "usage", "sync", request={"events": [saved, dict(saved)]})
    assert code == 0 and result["data"]["acknowledged_event_ids"] == ["same-id"]
    assert result["data"]["totals"]["citations"] == 1
    before = summary(knowledge)
    other = event("other-id")
    code, result = support.invoke(knowledge, "usage", "sync", request={"events": [other, {**other, "card_id": "beta"}]})
    assert code == 2 and result["diagnostics"][0]["code"] == "USAGE_EVENT_CONFLICT"
    assert summary(knowledge) == before


def test_sync_limit_and_summary_options_are_validated_before_acceptance(knowledge):
    events = [event(f"cache:{i}") for i in range(501)]
    for data in ({"events": events}, {"events": events[:1], "days": 2}, {"events": None}):
        code, result = support.invoke(knowledge, "usage", "sync", request=data)
        assert code == 2 and result["diagnostics"][0]["code"] == "INVALID_USAGE_REQUEST"
        assert summary(knowledge)["state"] == "not_recorded"
    code, result = support.invoke(knowledge, "usage", "sync", request={"events": events[:500]})
    assert code == 0 and len(result["data"]["acknowledged_event_ids"]) == 500
    assert result["data"]["totals"]["reads"] == 500
    assert summary(knowledge)["totals"]["reads"] == 500


def test_sync_lock_failure_has_no_ack_and_retry_is_safe(knowledge):
    first = event("first")
    assert support.invoke(knowledge, "usage", "sync", request={"events": [first]})[0] == 0
    before = summary(knowledge)
    pending = event("pending", kind="citation")
    with closing(sqlite3.connect(usage_store(knowledge))) as locked:
        locked.execute("BEGIN EXCLUSIVE")
        code, result = support.invoke(knowledge, "usage", "sync", request={"events": [pending]})
        assert code == 2 and result["diagnostics"][0]["code"] == "USAGE_UNAVAILABLE"
        assert "acknowledged_event_ids" not in result["data"]
    assert summary(knowledge) == before
    assert support.invoke(knowledge, "usage", "sync", request={"events": [pending]})[0] == 0
    assert support.invoke(knowledge, "usage", "sync", request={"events": [pending]})[0] == 0
    assert summary(knowledge)["totals"] == {"searches": 0, "empty_searches": 0, "reads": 1, "citations": 1}


def test_parallel_sync_retries_share_one_durable_receipt(knowledge):
    pending = event("parallel-retry", kind="citation")
    def replay(_):
        code, result = support.invoke(knowledge, "usage", "sync", request={"events": [pending]})
        assert code == 0 and result["data"]["acknowledged_event_ids"] == ["parallel-retry"]
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(replay, range(8)))
    result = summary(knowledge)
    assert result["totals"]["citations"] == 1
    assert result["sources"][0]["revision"] == 1


def test_sync_event_identity_is_scoped_to_actual_root_and_occurrence_day(knowledge, tmp_path, usage):
    other = tmp_path / "different-library"
    other.mkdir()
    now = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
    events = [{"event_id": "same-id", "type": "citation", "card_id": "alpha",
               "occurred_at": 1796745540000}]  # 2026-12-08 15:59 UTC, Beijing December 8.
    first = usage.sync(knowledge, support.SOURCE, {"events": events}, now=now)
    second = usage.sync(other, support.SOURCE, {"events": events}, now=now)
    assert first["totals"]["citations"] == second["totals"]["citations"] == 1
    assert first["sources"][0]["root_key"] != second["sources"][0]["root_key"]
    assert usage.summary(knowledge, support.SOURCE, {"days": 1}, now=now)["totals"]["citations"] == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows mapped-drive storage detection")
@pytest.mark.parametrize("existing", [False, True])
def test_mapped_network_storage_is_not_used_for_sqlite(knowledge, usage, monkeypatch, existing):
    import ctypes
    if existing:
        # A migrated root no longer needs to resolve the old account store.
        usage.record(knowledge, support.SOURCE, "search", {"matches": []})
        assert usage_store(knowledge).is_file()
    monkeypatch.setattr(ctypes.windll.kernel32, "GetDriveTypeW", lambda _: 4)
    with pytest.raises(usage.NodeError) as caught:
        usage.summary(knowledge, support.SOURCE, {})
    assert caught.value.code == "USAGE_UNAVAILABLE"
