"""Public search receipts guide long empty questions without changing retrieval."""

from __future__ import annotations

import json

import pytest

from integration import test_single_file_cli as support


knowledge = support.knowledge
ENTRIES = [("search",), ("query",), ("query", "search"), ("library", "search"), ("panel", "search")]
CHINESE_QUESTION = "HI1105 里 TID 3 转成 AC 再转回 TID，为什么会变成 0？帮我核对设计说明和实际代码。"
ENGLISH_QUESTION = "Why does TID 3 become 0 after AC conversion?"
MATCHED_QUESTION = "Why does alpha beta gamma delta epsilon retain the original priority?"
HINT = {"severity": "warning", "code": "SEARCH_QUERY_HINT",
        "message": "整句搜索限制过多，请改用少量关键词重试；空结果不代表库内无相关知识。"}


@pytest.fixture(autouse=True)
def account(tmp_path, monkeypatch):
    home = tmp_path / "query-hint-account"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


@pytest.fixture
def populated(knowledge):
    (knowledge / "docs-raw/specs/original.md").write_text("# Original\n", encoding="utf-8")
    assert support.invoke(knowledge, "source", "register", request={
        "path": "docs-raw/specs/original.md", "source_id": "doc-original",
    })[0] == 0
    support._panel_card(knowledge, "mapping", [{"doc_id": "doc-original", "line_start": 1, "line_end": 1}],
                        "# TID AC mapping\n\nNeedle applies.\n\n" + MATCHED_QUESTION + "\n")
    assert support.invoke(knowledge, "maintain", "reindex")[0] == 0
    return knowledge


def search(root, entry, query, **options):
    if entry[0] in {"search", "query"}:
        return support.invoke(root, *entry, query, request=options or None)
    return support.invoke(root, *entry, request={"query": query, **options})


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize(("term_count", "warned"), [(4, False), (5, True), (6, True)])
def test_query_hint_starts_at_five_terms_for_every_entry(populated, entry, term_count, warned):
    query = "Why " + " ".join(f"boundary_marker_{index}" for index in range(term_count - 1))
    code, result = search(populated, entry, query)
    assert code == 0 and result["status"] == "ok" and result["phase"] == "searched"
    assert result["data"]["matches"] == []
    assert result["diagnostics"] == ([HINT] if warned else [])


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("query", [
    pytest.param(CHINESE_QUESTION, id="zh"),
    pytest.param(ENGLISH_QUESTION, id="en"),
    pytest.param("请问TID/AC转换后为什么会丢失原始优先级", id="zh-slash-tid"),
    pytest.param("请问TX/RX流程之间为什么会出现不同队列优先级", id="zh-slash-tx-rx"),
])
def test_empty_long_questions_warn_through_every_public_search_entry(populated, entry, query):
    code, result = search(populated, entry, query)
    assert code == 0 and result["status"] == "ok" and result["phase"] == "searched"
    assert result["data"]["matches"] == [] and result["data"]["truncated"] is False
    assert result["diagnostics"] == [HINT]
    assert set(result["data"]) == ({"matches", "truncated", "report_ref"}
                                   if entry[0] in {"search", "query"} else {"matches", "truncated", "view_revision"})
    if "report_ref" in result["data"]:
        saved = json.loads((populated / result["data"]["report_ref"]).read_text(encoding="utf-8"))
        assert saved == result["data"]


@pytest.mark.parametrize("query", [
    "WLAN_WME_" + "PRIORITY_MAPPING_" * 6 + "TID",
    "main/how/to/configure/host/wifi/queue/priority/mapping/wlan_types.h",
    r"C:\Program Files\how\to\configure\host\wifi\queue\priority\mapping\wlan_types.h",
    "wifi tid ac mapping priority queue scheduler transmit receive retry timeout latency",
    "传输请求队列优先级映射机制配置说明定位步骤边界",
    "TID unknown",
    "请解释 TID AC",
])
def test_identifiers_paths_keyword_lists_and_short_questions_do_not_warn(populated, query):
    code, result = search(populated, ("search",), query)
    assert code == 0 and result["data"]["matches"] == []
    assert result["diagnostics"] == []


@pytest.mark.parametrize("entry", ENTRIES)
def test_a_matching_long_question_is_not_diagnosed_as_a_failed_query(populated, entry):
    code, result = search(populated, entry, MATCHED_QUESTION)
    assert code == 0 and [item["card_id"] for item in result["data"]["matches"]] == ["mapping"]
    assert result["diagnostics"] == []


@pytest.mark.parametrize("entry", ENTRIES)
def test_warning_keeps_explicit_tags_and_counts_one_actual_empty_search(populated, entry):
    code, result = search(populated, entry, MATCHED_QUESTION, tags=["missing"])
    assert code == 0 and result["data"]["matches"] == []
    assert result["diagnostics"] == [HINT]
    code, usage = support.invoke(populated, "usage", "summary")
    assert code == 0
    assert usage["data"]["totals"] == {"searches": 1, "empty_searches": 1, "reads": 0, "citations": 0}


@pytest.mark.parametrize(("entry", "payload", "error"), [
    (("search",), {"query": "?!"}, "QUERY_REQUIRED"),
    (("query",), {"query": CHINESE_QUESTION, "purpose": "current"}, "QUERY_PARAMETERS_REMOVED"),
    (("library", "search"), {"query": ENGLISH_QUESTION, "top_k": 0}, "INVALID_TOP_K"),
    (("panel", "search"), {"query": ENGLISH_QUESTION, "tags": "wifi"}, "INVALID_QUERY_TAGS"),
    (("library", "search"), {"query": "Why " + "word " * 40}, "PANEL_INVALID_REQUEST"),
])
def test_existing_validation_errors_are_not_replaced_with_retry_warnings(populated, entry, payload, error):
    code, result = support.invoke(populated, *entry, request=payload)
    assert code == 2 and result["status"] == "error"
    assert [item["code"] for item in result["diagnostics"]] == [error]
    code, usage = support.invoke(populated, "usage", "summary")
    assert code == 0 and usage["data"]["state"] == "not_recorded"
