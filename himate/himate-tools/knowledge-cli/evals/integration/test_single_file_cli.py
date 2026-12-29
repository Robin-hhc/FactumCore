"""Public single-file entry points using an isolated synthetic knowledge root."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

import pytest
import yaml


SOURCE = Path(__file__).resolve().parents[2]


@pytest.fixture
def knowledge(tmp_path):
    project = tmp_path / "project"
    root = project / "himate/knowledge-test"
    root.mkdir(parents=True)
    (root / "governance").mkdir()
    (root / "governance/sources.lock.yaml").write_text(
        "schema_version: '2.0'\nresources: []\nsnapshots: []\n", encoding="utf-8",
    )
    (root / "config.yml").write_text(
        "schema_version: '2.0'\nworkspace_id: synthetic\n"
        "code_root: ../../main\nmodules: []\n",
        encoding="utf-8",
    )
    (root / "docs-raw/specs").mkdir(parents=True)
    (root / "knowledge").mkdir()
    return root


def invoke(root, *arguments, request=None, launcher=()):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    stdin = None if request is None else json.dumps(request)
    if stdin is not None:
        arguments = (*arguments, "--input", "-")
    result = subprocess.run(
        [sys.executable, "-B", *launcher, str(SOURCE / "knowledge.py"), *arguments, "--knowledge-root", str(root), "--json"],
        input=stdin,
        cwd=root, env=env, capture_output=True, encoding="utf-8", timeout=60,
    )
    assert "Traceback" not in result.stderr, result.stderr
    return result.returncode, json.loads(result.stdout)


def _panel(root, action, request=None):
    status, report = invoke(root, "panel", action, request=request)
    assert status == 0, report
    return report["data"]


def _panel_card(root, identity, references, body, *, tags=None):
    directory = root / "knowledge/rules"
    directory.mkdir(exist_ok=True)
    target = directory / (identity + ".md")
    header = {"id": identity, "doc_ref": references, "code_ref": [], "tags": ["wifi"] if tags is None else tags}
    target.write_text("---\n" + yaml.safe_dump(header) + "---\n" + body, encoding="utf-8")
    return target


def test_library_topics_and_members_share_a_published_revision(knowledge):
    raw = knowledge / "docs-raw/specs/original.md"
    raw.write_text("# Original\n", encoding="utf-8")
    assert invoke(knowledge, "source", "register",
                  request={"path": "docs-raw/specs/original.md", "source_id": "doc-a"})[0] == 0
    refs = [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}]
    for identity, tags in (("a", ["DSCP", "DiffServ"]), ("b", ["dscp", "diffserv"]),
                           ("c", ["ＤＳＣＰ"]), ("d", ["snap"])):
        _panel_card(knowledge, identity, refs, "# A rule\n", tags=tags)
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    revision = _panel(knowledge, "overview")["view_revision"]
    request = {"scope": "topics", "view_revision": revision}
    status, report = invoke(knowledge, "library", "graph", request=request)
    assert status == 0, report
    data = report["data"]
    assert (data["view_revision"], data["scope"], data["total"], data["ungrouped"]) == (revision, "topics", 4, 1)
    topic, = data["topics"]
    assert (topic["name"], topic["count"]) == ("dscp", 3)
    tags = [data["tags"][i]["name"] for i in topic["tags"]]
    assert set(tags) == {"dscp", "diffserv"}
    members = {"topic_filter": {"mode": "any", "tags": tags}, "view_revision": revision, "limit": 2}
    status, report = invoke(knowledge, "library", "cards", request=members)
    assert status == 0 and [row["id"] for row in report["data"]["items"]] == ["a", "b"]
    cursor = report["data"]["next_cursor"]
    assert cursor and _panel(knowledge, "cards", {**members, "cursor": cursor})["items"][0]["id"] == "c"
    other = {"topic_filter": {"mode": "none", "tags": tags}}
    assert [row["id"] for row in _panel(knowledge, "cards", other)["items"]] == ["d"]
    for changed in ({"limit": 1}, other):
        status, report = invoke(knowledge, "library", "cards", request={**members, **changed, "cursor": cursor})
        assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_CURSOR_INVALID"
    _panel_card(knowledge, "d", refs, "# Changed\n", tags=["dscp"])
    assert _panel(knowledge, "graph", request) == data  # Unpublished edits stay invisible.
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    status, report = invoke(knowledge, "library", "graph", request=request)
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_REVISION_MISMATCH"


def test_library_operations_do_not_import_document_parsers(knowledge):
    program = """
import runpy
import sys

class RejectDocumentImports:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.', 1)[0] in {'docling', 'docling_core', 'docx', 'PIL', 'torch', 'transformers', 'networkx'}:
            raise RuntimeError('Unexpected document dependency: ' + fullname)

sys.meta_path.insert(0, RejectDocumentImports())
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    for arguments in (("raw", "list"), ("maintain", "reindex"), ("library", "overview")):
        status, report = invoke(knowledge, *arguments, launcher=("-c", program))
        assert status == 0, report["diagnostics"]


def test_reindex_keeps_the_published_revision_with_unchanged_inputs(knowledge):
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0 and report["data"]["mode"] == "full", report
    first = _panel(knowledge, "overview")

    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0 and report["data"]["mode"] == "unchanged", report
    assert _panel(knowledge, "overview") == first
    status, report = invoke(knowledge, "maintain", "reindex", "--full")
    assert status == 0 and report["data"]["mode"] == "full", report
    assert _panel(knowledge, "overview")["view_revision"] != first["view_revision"]


def test_incremental_reindex_updates_incoming_links_and_removes_old_terms(knowledge):
    raw = knowledge / "docs-raw/specs/original.md"
    raw.write_text("# Original\n", encoding="utf-8")
    assert invoke(knowledge, "source", "register",
                  request={"path": "docs-raw/specs/original.md", "source_id": "doc-a"})[0] == 0
    refs = [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}]
    _panel_card(knowledge, "a", refs, "# A\n\n[Old](b.md#oldanchor), [New](renamed.md#newanchor).\n")
    changed = _panel_card(knowledge, "b", refs, "# Peer\n\n## Oldanchor\n\nFormerkeyword.\n")
    _panel_card(knowledge, "c", refs, "# Unrelated\n\nIndependent.\n")
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    assert _panel(knowledge, "read", {"card_id": "a"})["card_links"] == [
        {"target": "b.md#oldanchor", "card_id": "b", "anchor": "oldanchor"},
    ]

    _panel_card(knowledge, "b", refs, "# Updated peer\n\n## Newanchor\n\nCurrentkeyword.\n")
    renamed = changed.rename(changed.with_name("renamed.md"))
    status, agent = invoke(knowledge, "search", "currentkeyword")
    assert status == 0 and agent["data"]["matches"][0]["card_id"] == "b", agent
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0 and report["data"]["mode"] == "incremental", report
    assert report["data"]["updated_cards"] == 2
    assert _panel(knowledge, "read", {"card_id": "a"})["card_links"] == [
        {"target": "renamed.md#newanchor", "card_id": "b", "anchor": "newanchor"},
    ]
    assert _panel(knowledge, "graph", {"card_id": "a", "kinds": ["card"]})["nodes"][-1]["title"] == "Updated peer"
    assert _panel(knowledge, "search", {"query": "formerkeyword"})["matches"] == []
    assert _panel(knowledge, "search", {"query": "currentkeyword"})["matches"][0]["card_id"] == "b"

    renamed.unlink()
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0 and report["data"]["updated_cards"] == 2, report
    assert _panel(knowledge, "read", {"card_id": "a"})["card_links"] == []
    assert _panel(knowledge, "graph", {"scope": "global"})["node_count"] == 3
    assert _panel(knowledge, "search", {"query": "currentkeyword"})["matches"] == []


def test_incremental_reindex_propagates_source_registry_changes(knowledge):
    ledger = knowledge / "governance/sources.lock.yaml"
    resources = [
        {"source_id": "doc-a", "kind": "raw", "path": "docs-raw/specs/old.md"},
        {"source_id": "doc-b", "kind": "raw", "path": "docs-raw/specs/other.md"},
    ]

    def write_ledger(items):
        ledger.write_text(yaml.safe_dump({"schema_version": "2.0", "resources": items, "snapshots": []}),
                          encoding="utf-8")

    write_ledger(resources)
    for identity in ("a", "b"):
        refs = [{"doc_id": "doc-" + identity, "line_start": 1, "line_end": 1}]
        _panel_card(knowledge, identity, refs, "# A rule\n")
    assert invoke(knowledge, "maintain", "reindex")[0] == 0

    resources[0]["path"] = "docs-raw/specs/new.md"
    write_ledger(resources)
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0 and report["data"]["mode"] == "incremental", report
    assert report["data"]["updated_cards"] == 1
    read = _panel(knowledge, "read", {"card_id": "a"})
    assert read["sources"][0]["path"] == "docs-raw/specs/new.md"
    graph = _panel(knowledge, "graph", {"scope": "neighbors", "node_id": "document/doc-a"})
    assert graph["nodes"][0]["title"] == "new.md"

    write_ledger(resources[1:])
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 2 and report["diagnostics"][0]["code"] == "UNKNOWN_SOURCE_ID", report
    assert _panel(knowledge, "read", {"card_id": "a"}) == read


def test_panel_reports_busy_until_published_view_can_be_read(knowledge):
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    overview = _panel(knowledge, "overview")
    writer = sqlite3.connect(knowledge / "artifacts/knowledge.sqlite")
    try:
        writer.execute("PRAGMA journal_mode=DELETE").fetchone()
        writer.execute("BEGIN EXCLUSIVE")
        status, report = invoke(knowledge, "panel", "overview")
        assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_VIEW_BUSY", report
    finally:
        writer.close()
    assert _panel(knowledge, "overview", {"view_revision": overview["view_revision"]}) == overview


def test_panel_recovers_the_published_revision_after_an_interrupted_writer(knowledge):
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    overview = _panel(knowledge, "overview")
    database = knowledge / "artifacts/knowledge.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE spill(payload BLOB)")
        connection.executemany("INSERT INTO spill VALUES (zeroblob(4096))", [()] * 64)
    program = """
import os
import sqlite3
import sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA cache_size=2")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE panel_state SET overview='uncommitted'")
db.execute("UPDATE spill SET payload=randomblob(4096)")
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", program, str(database)], check=True, timeout=10)
    assert _panel(knowledge, "overview", {"view_revision": overview["view_revision"]}) == overview


@pytest.mark.parametrize("query_first", [False, True])
def test_first_publication_from_cards_keeps_existing_revision(knowledge, query_first):
    database = knowledge / "artifacts/knowledge.sqlite"
    for name in ("AGENTS.md", "index.md", "README.md"):
        (knowledge / "knowledge" / name).write_text("# Navigation", encoding="utf-8")
    status, report = invoke(knowledge, "library", "overview")
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_VIEW_UNAVAILABLE", report
    assert report["data"]["index_state"] == "empty" and not database.exists()
    status, report = invoke(knowledge, "library", "search", request={"query": "Alpha"})
    assert status == 2 and report["data"]["index_state"] == "empty" and not database.exists(), report
    init = {"initialize_only": True}
    status, report = invoke(knowledge, "maintain", "reindex", request=init)
    assert status == 2 and report["data"]["index_state"] == "empty" and not database.exists(), report

    (knowledge / "docs-raw/specs/raw.md").write_text("# Original\n", encoding="utf-8")
    assert invoke(knowledge, "source", "register",
                  request={"path": "docs-raw/specs/raw.md", "source_id": "doc-a"})[0] == 0
    card = _panel_card(knowledge, "a", [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}], "# Alpha\n")
    database.unlink()
    if query_first:
        assert invoke(knowledge, "search", "Alpha")[0] == 0
        assert database.is_file()
    before = database.read_bytes() if query_first else None
    status, report = invoke(knowledge, "panel", "overview")
    assert status == 2 and report["data"]["index_state"] == "missing", report
    for request, expected in [({"query": "Alpha"}, "missing"),
                              ({"query": "Alpha", "view_revision": "older"}, "unavailable")]:
        status, report = invoke(knowledge, "library", "search", request=request)
        assert status == 2 and report["data"]["index_state"] == expected, report
    status, report = invoke(knowledge, "library", "search", request={"query": "!!!"})
    assert status == 2 and report["diagnostics"][0]["code"] == "QUERY_REQUIRED", report
    assert (database.read_bytes() if database.exists() else None) == before
    status, report = invoke(knowledge, "maintain", "reindex", request=init)
    assert status == 0 and report["data"]["mode"] == "full", report
    first = _panel(knowledge, "overview")
    assert first["card_count"] == 1
    card.write_text(card.read_text(encoding="utf-8").replace("Alpha", "Changed"), encoding="utf-8")
    published = database.read_bytes()
    status, report = invoke(knowledge, "maintain", "reindex", request=init)
    assert status == 0 and report["data"]["mode"] == "unchanged", report
    assert database.read_bytes() == published and _panel(knowledge, "overview") == first
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    assert _panel(knowledge, "overview")["view_revision"] != first["view_revision"]


def test_panel_reads_published_cards_and_rejects_stale_revisions(knowledge):
    status, report = invoke(knowledge, "panel", "overview")
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_VIEW_UNAVAILABLE"
    assert not (knowledge / "artifacts/knowledge.sqlite").exists()
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0 and _panel(knowledge, "overview")["card_count"] == 0, report

    raw = knowledge / "docs-raw/specs/original.md"
    raw.write_text("# Original\n", encoding="utf-8")
    status, report = invoke(knowledge, "source", "register",
                            request={"path": "docs-raw/specs/original.md", "source_id": "doc-a"})
    assert status == 0, report
    references = [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}]
    card = _panel_card(knowledge, "a", references, "# First\n\nThe Alpha proof.\n")
    _panel_card(knowledge, "b", references, "# Second\n\nThe Alpha variant.\n")
    assert invoke(knowledge, "maintain", "reindex")[0] == 0

    overview = _panel(knowledge, "overview")
    revision = overview["view_revision"]
    assert overview["card_count"] == 2 and overview["document_count"] == 1 and overview["code_count"] == 0
    assert overview["types"] == [{"type": "rule", "count": 2}]
    args = {"view_revision": revision, "limit": 1, "query": "alpha", "type": "rule", "tag": "wifi"}
    first = _panel(knowledge, "cards", args)
    assert [item["id"] for item in first["items"]] == ["a"] and first["next_cursor"]
    second = _panel(knowledge, "cards", {**args, "cursor": first["next_cursor"]})
    assert [item["id"] for item in second["items"]] == ["b"] and second["next_cursor"] is None
    search = {"query": "alpha", "tags": ["wifi"], "top_k": 1}
    legacy = invoke(knowledge, "search", request=search)[1]["data"]
    published = _panel(knowledge, "search", {**search, "view_revision": revision})
    assert published["matches"] == legacy["matches"] and published["truncated"] is True

    _panel_card(knowledge, "a", references, "# Changed\n\nA different fact.\n")
    assert invoke(knowledge, "read", "a")[1]["data"]["title"] == "Changed"
    status, report = invoke(knowledge, "read", request={"card_id": "a", "view_revision": revision})
    assert status == 0 and report["data"]["title"] == "First", report
    assert _panel(knowledge, "read", {"card_id": "a"})["view_revision"] == revision
    assert _panel(knowledge, "search", search) == published
    assert _panel(knowledge, "overview") == overview

    card.write_text("Unparseable card", encoding="utf-8")
    assert invoke(knowledge, "maintain", "reindex")[0] == 2
    assert _panel(knowledge, "overview") == overview
    _panel_card(knowledge, "a", references, "# Changed\n\nA different fact.\n")
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    status, report = invoke(knowledge, "panel", "cards", request=args)
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_REVISION_MISMATCH"
    status, report = invoke(knowledge, "panel", "read", request={"card_id": "a", "view_revision": revision})
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_REVISION_MISMATCH"


def test_read_commands_hide_internal_versions_and_preserve_graph_locators(knowledge):
    (knowledge / "docs-raw/specs/original.md").write_text("# Design\n", encoding="utf-8")
    config_path = knowledge / "config.yml"
    config = yaml.safe_load(config_path.read_bytes())
    config["modules"] = [{"path": "wifi"}]
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    code = knowledge.parents[1] / "main/wifi/wait.c"
    code.parent.mkdir(parents=True)
    code.write_text("int wait_reply(void) {\n    return 5;\n}\n", encoding="utf-8")
    for kind, path, identity in (("raw", "docs-raw/specs/original.md", "doc-a"),
                                 ("code", "main/wifi/wait.c", "code-a")):
        status, report = invoke(knowledge, "source", "register", request={
            "kind": kind, "path": path, "source_id": identity})
        assert status == 0, report
    reference = {"code_id": "code-a", "line_start": 1, "line_end": 3, "symbol": "wait_reply"}
    header = {"id": "a", "doc_ref": [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}],
              "code_ref": [{**reference, "evidence_version": "legacy-opaque-baseline"}]}
    target = knowledge / "knowledge/a.md"
    target.write_bytes(("---\n" + yaml.safe_dump(header) + "---\n# Waiting\n\nWait for a reply.\n").encode())
    original = target.read_bytes()
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    revision = _panel(knowledge, "overview")["view_revision"]

    for command, pinned in ((("read",), False), (("read",), True),
                            (("library", "read"), True), (("panel", "read"), True)):
        request = {"card_id": "a", **({"view_revision": revision} if pinned else {})}
        status, report = invoke(knowledge, *command, request=request)
        assert status == 0 and report["phase"] == "read", report
        detail = report["data"]
        assert detail["metadata"]["code_ref"] == [reference]
        assert detail["code_ref"] == [{**reference, **({"source_version": "current"} if pinned else {})}]
        assert detail["body"] == "# Waiting\n\nWait for a reply.\n"
        assert target.read_bytes() == original

    graph = _panel(knowledge, "graph", {"scope": "global", "view_revision": revision})
    assert {node["id"] for node in graph["nodes"]} == {"card/a", "document/doc-a", "code/code-a"}
    assert {(edge["source"], edge["target"], edge["kind"]) for edge in graph["edges"]} == {
        ("card/a", "document/doc-a", "doc_ref"), ("card/a", "code/code-a", "code_ref")}


def test_cli_and_published_search_share_normalized_ranking_and_complete_tag_filters(knowledge):
    (knowledge / "docs-raw/specs/original.md").write_text("# Original\n", encoding="utf-8")
    status, report = invoke(knowledge, "source", "register",
                            request={"path": "docs-raw/specs/original.md", "source_id": "doc-a"})
    assert status == 0, report
    refs = [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}]
    stored_tags = [" ８０２１１ＢＥ ", "80211be", "Ｄｅｖｉｃｅ", "rx  path"]
    paths = [_panel_card(knowledge, identity, refs, f"# {title}\n\nShared rule.\n", tags=stored_tags)
             for identity, title in (("a-upper", "80211BE"), ("z-lower", "80211be"))]
    original = [path.read_bytes() for path in paths]
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0, report
    revision = _panel(knowledge, "overview")["view_revision"]
    variants = [
        {"query": "80211be shared", "tags": ["80211be", "device"]},
        {"query": "80211BE    SHARED", "tags": [" 80211BE ", "\tDEVICE\n"]},
        {"query": "\t８０２１１Ｂｅ\nShared ", "tags": ["８０２１１ｂｅ", "ＤＥＶＩＣＥ", "80211be"]},
    ]
    for top_k in (1, 100):
        expected = [{"card_id": identity, "path": f"knowledge/rules/{identity}.md", "title": title,
                     "tags": stored_tags, "lifecycle": "stable", "score": 15}
                    for identity, title in (("a-upper", "80211BE"), ("z-lower", "80211be"))][:top_k]
        for variant in variants:
            request = {**variant, "top_k": top_k}
            for action in ("query", "search"):
                status, report = invoke(knowledge, action, request=request)
                assert status == 0, report
                assert report["data"]["matches"] == expected
                assert report["data"]["truncated"] is (top_k == 1)
            published = _panel(knowledge, "search", {**request, "view_revision": revision})
            assert published["matches"] == expected
            assert published["truncated"] is (top_k == 1)

    for tag in ("80211be", " ８０２１１ＢＥ ", " DEVICE ", "RX  PATH"):
        listed = _panel(knowledge, "cards", {"tag": tag, "view_revision": revision})
        assert [card["id"] for card in listed["items"]] == ["a-upper", "z-lower"]
        assert all(card["tags"] == stored_tags for card in listed["items"])
    for tags in (["80211b"], ["80211be", "missing"], ["rx path"]):
        request = {"query": "80211be", "tags": tags}
        assert invoke(knowledge, "search", request=request)[1]["data"]["matches"] == []
        assert _panel(knowledge, "search", request)["matches"] == []
    assert _panel(knowledge, "cards", {"tag": "rx path"})["items"] == []
    status, report = invoke(knowledge, "read", "a-upper")
    assert status == 0 and report["data"]["tags"] == stored_tags
    assert [path.read_bytes() for path in paths] == original


def test_older_published_search_requires_reindex_then_restores_normalized_results(knowledge):
    (knowledge / "docs-raw/specs/original.md").write_text("# Original\n", encoding="utf-8")
    status, report = invoke(knowledge, "source", "register",
                            request={"path": "docs-raw/specs/original.md", "source_id": "doc-a"})
    assert status == 0, report
    refs = [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}]
    card = _panel_card(knowledge, "a", refs, "# 80211BE\n", tags=["  RX ", "rx"])
    before = card.read_bytes()
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0, report
    old_revision = _panel(knowledge, "overview")["view_revision"]
    database = knowledge / "artifacts/knowledge.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE panel_state SET version=3")
    status, report = invoke(knowledge, "panel", "search", request={"query": "80211be", "tags": ["rx"]})
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_VIEW_UNAVAILABLE", report
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0 and report["data"]["mode"] == "full", report
    revision = _panel(knowledge, "overview")["view_revision"]
    assert revision != old_revision
    result = _panel(knowledge, "search", {"query": "80211be", "tags": ["rx"], "view_revision": revision})
    assert [(hit["card_id"], hit["score"], hit["tags"]) for hit in result["matches"]] == [("a", 9, ["  RX ", "rx"])]
    assert card.read_bytes() == before


def test_panel_graph_pages_high_degree_neighbors_and_filters_kinds(knowledge):
    resources = [{"source_id": f"doc-{index:03}", "kind": "raw",
                  "path": f"docs-raw/specs/item-{index:03}.md"} for index in range(80)]
    (knowledge / "governance/sources.lock.yaml").write_text(
        yaml.safe_dump({"schema_version": "2.0", "resources": resources, "snapshots": []}), encoding="utf-8")
    references = [{"doc_id": source["source_id"], "line_start": 1, "line_end": 1} for source in resources]
    references.append({"doc_id": "doc-000", "line_start": 2, "line_end": 2})
    _panel_card(knowledge, "hub", references, "# Hub\n\nMany references.\n")
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    request = {"card_id": "hub", "limit": 50, "kinds": ["document"]}
    first = _panel(knowledge, "graph", request)
    second = _panel(knowledge, "graph", {**request, "cursor": first["next_cursor"],
                                        "view_revision": first["view_revision"]})
    assert (len(first["nodes"]), len(first["edges"]), len(second["nodes"]), len(second["edges"])) == (51, 50, 31, 30)
    assert not second["next_cursor"]
    assert [edge["target"] for edge in first["edges"] + second["edges"]] == [source["source_id"] for source in resources]
    for page in (first, second):
        ids = {node["id"] for node in page["nodes"]}
        assert all(edge["kind"] == "doc_ref" and edge["source"] in ids and edge["target"] in ids for edge in page["edges"])
    assert not _panel(knowledge, "graph", {**request, "kinds": ["code"]})["edges"]
    status, report = invoke(knowledge, "panel", "graph",
                            request={**request, "kinds": ["code"], "cursor": first["next_cursor"]})
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_CURSOR_INVALID"


def test_panel_publishes_only_actual_markdown_card_links(knowledge):
    (knowledge / "docs-raw/specs/a.md").write_text("# Source\n", encoding="utf-8")
    assert invoke(knowledge, "source", "register",
                  request={"path": "docs-raw/specs/a.md", "source_id": "doc-a"})[0] == 0
    references = [{"doc_id": "doc-a", "line_start": 1, "line_end": 1}]
    _panel_card(knowledge, "a", references,
                "# A\n\n[Target](./b.md#detail), [Duplicate](b.md#启用-1) and [Via definition][target].\n\n"
                "![Image](b.md) [Missing anchor](b.md#missing) [Raw](../../docs-raw/specs/a.md)\n"
                "[External](https://example.test/b.md) [Navigation](README.md)\n\n"
                "\x60[Code](b.md)\x60\n\n[target]: b.md#%E4%B8%AD\n")
    _panel_card(knowledge, "b", references,
                "# B\n\n## Detail\n\n<a id=\"中\"></a>\n\n## 启用 \x60foo\x60\n\n## 启用 \x60bar\x60\n")
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    read = _panel(knowledge, "read", {"card_id": "a"})
    assert read["card_links"] == [{"target": "./b.md#detail", "card_id": "b", "anchor": "detail"},
                                  {"target": "b.md#启用-1", "card_id": "b", "anchor": "启用-1"},
                                  {"target": "b.md#%E4%B8%AD", "card_id": "b", "anchor": "中"}]
    other = _panel(knowledge, "read", {"card_id": "b"})
    assert other["heading_anchors"] == [
        {"anchor": "b", "line": 1}, {"anchor": "detail", "line": 3},
        {"anchor": "启用", "line": 7}, {"anchor": "启用-1", "line": 9},
    ]
    expected = [{"source": "a", "target": "b", "kind": "card_link"}]
    for identity in ("a", "b"):
        graph = _panel(knowledge, "graph", {"card_id": identity, "kinds": ["card"], "limit": 1,
                                            "view_revision": read["view_revision"]})
        assert graph["edges"] == expected and graph["next_cursor"] is None


def test_panel_global_graph_and_bidirectional_expansion_use_published_edges(knowledge):
    (knowledge / "docs-raw/specs/shared.md").write_text("# Shared material\n", encoding="utf-8")
    assert invoke(knowledge, "source", "register",
                  request={"path": "docs-raw/specs/shared.md", "source_id": "doc-shared"})[0] == 0
    references = [{"doc_id": "doc-shared", "line_start": 1, "line_end": 1}]
    _panel_card(knowledge, "a", references, "# A\n\n[Link](b.md).\n")
    _panel_card(knowledge, "b", references, "# B\n\n[Return link](a.md).\n")
    (knowledge / "docs-raw/specs/separate.md").write_text("# Separate evidence\n", encoding="utf-8")
    assert invoke(knowledge, "source", "register",
                  request={"path": "docs-raw/specs/separate.md", "source_id": "doc-separate"})[0] == 0
    separate = [{"doc_id": "doc-separate", "line_start": 1, "line_end": 1}]
    _panel_card(knowledge, "doc-shared", separate, "# Separate card with a colliding ID\n\nIsolation.\n")
    status, report = invoke(knowledge, "maintain", "reindex")
    assert status == 0, report

    options = {"scope": "global"}
    graph = _panel(knowledge, "graph", options)
    assert graph["node_count"] == 5 and graph["edge_count"] == 5
    assert graph["truncated"] is False
    assert [item["id"] for item in graph["nodes"]] == [
        "card/a", "card/b", "card/doc-shared", "document/doc-separate", "document/doc-shared",
    ]
    assert graph["nodes"][-1] == {"id": "document/doc-shared", "kind": "document", "ref_id": "doc-shared",
                                   "title": "shared.md", "path": "docs-raw/specs/shared.md"}
    assert graph["edges"] == [
        {"source": "card/a", "target": "card/b", "kind": "card_link"},
        {"source": "card/a", "target": "document/doc-shared", "kind": "doc_ref"},
        {"source": "card/b", "target": "card/a", "kind": "card_link"},
        {"source": "card/b", "target": "document/doc-shared", "kind": "doc_ref"},
        {"source": "card/doc-shared", "target": "document/doc-separate", "kind": "doc_ref"},
    ]

    request = {"scope": "neighbors", "node_id": "document/doc-shared", "kinds": ["card"],
               "view_revision": graph["view_revision"], "limit": 1}
    first = _panel(knowledge, "graph", request)
    second = _panel(knowledge, "graph", {**request, "cursor": first["next_cursor"]})
    assert first["edges"] == [graph["edges"][1]] and second["edges"] == [graph["edges"][3]]
    assert [node["id"] for node in second["nodes"]] == ["document/doc-shared", "card/b"]
    assert second["next_cursor"] is None
    status, report = invoke(knowledge, "panel", "graph",
                            request={**request, "kinds": ["code"], "cursor": first["next_cursor"]})
    assert status == 2 and report["diagnostics"][0]["code"] == "PANEL_CURSOR_INVALID"

    card_request = {**request, "node_id": "card/a"}
    forward = _panel(knowledge, "graph", card_request)
    reverse = _panel(knowledge, "graph", {**card_request, "cursor": forward["next_cursor"]})
    assert [*forward["edges"], *reverse["edges"]] == [graph["edges"][2], graph["edges"][0]]
    assert _panel(knowledge, "graph", {"card_id": "a", "kinds": ["document"]})["edges"] == [
        {"source": "a", "target": "document/doc-shared", "kind": "doc_ref"}
    ]

    with sqlite3.connect(knowledge / "artifacts/knowledge.sqlite") as database:
        database.execute("DROP TABLE panel_graph_nodes")
        database.execute("DROP TABLE panel_graph_edges")
    status, report = invoke(knowledge, "panel", "graph", request=options)
    assert status != 0 and report["diagnostics"][0]["code"] == "PANEL_VIEW_UNAVAILABLE"
    assert "maintain reindex" in report["diagnostics"][0]["message"]
    assert _panel(knowledge, "graph", {"card_id": "a"})["view_revision"] == graph["view_revision"]
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    assert _panel(knowledge, "graph", options)["edges"] == graph["edges"]
    status, report = invoke(knowledge, "panel", "graph", request=request)
    assert status != 0 and report["diagnostics"][0]["code"] == "PANEL_REVISION_MISMATCH"


@pytest.mark.parametrize("category", ["specs", "stories", "agent-notes", "custom-category"])
def test_current_source_reference_survives_reindex_clone_and_cache_cleanup(knowledge, tmp_path, category):
    if not shutil.which("git"):
        pytest.skip("Git is required to exercise clean-checkout recovery")
    project = knowledge.parents[1]
    relative_root = knowledge.relative_to(project)
    source_path = f"docs-raw/{category}/a.md"
    raw = knowledge / source_path
    raw.parent.mkdir(parents=True, exist_ok=True)
    older = b"# Original\nEvidence used during the first review.\n"
    newer = b"# Updated\nThe source changed after P1.\n"
    raw.write_bytes(older)

    def git(*args):
        return subprocess.run(["git", "-C", str(project), "-c", "user.name=Synthetic Test",
                               "-c", "user.email=test@example.invalid", *args],
                              capture_output=True, text=True, check=True, timeout=30)

    git("init", "-q")
    git("add", (knowledge / "config.yml").relative_to(project).as_posix(), raw.relative_to(project).as_posix())
    git("commit", "-qm", "Track original")
    status, scanned = invoke(knowledge, "ingest", "scan", "--source", source_path)
    assert status == 0, scanned
    source_id = scanned["data"]["source"]["doc_id"]
    header = {"id": "current", "doc_ref": [{"doc_id": source_id, "line_start": 1, "line_end": 2}], "code_ref": []}
    markdown = ("---\n" + yaml.safe_dump(header) + "---\n# Current\n\nA source reference.\n").encode()

    def check_and_publish():
        (knowledge / ".build/cards/current.md").write_bytes(markdown)
        (knowledge / ".build/plan.md").write_text(
            "---\ncards:\n- id: current\n  path: knowledge/current.md\n---\nReview the source reference.\n",
            encoding="utf-8")
        status, checked = invoke(knowledge, "ingest", "check")
        assert status == 0, checked
        status, published = invoke(knowledge, "ingest", "commit")
        assert status == 0, published

    raw.write_bytes(newer)
    check_and_publish()
    formal = knowledge / "knowledge/current.md"
    assert formal.read_bytes() == markdown
    current_ref = _panel(knowledge, "read", {"card_id": "current"})["doc_ref"][0]
    assert current_ref == {**header["doc_ref"][0], "source_version": "current"}
    registry = knowledge / "governance/sources.lock.yaml"
    assert yaml.safe_load(registry.read_bytes())["snapshots"] == []
    assert not (knowledge / ".build").exists()
    assert not (knowledge / "artifacts/evidence").exists()
    status, resolved = invoke(knowledge, "source", "resolve", request={"source_id": source_id})
    assert status == 0, resolved
    assert (knowledge / resolved["data"]["original_ref"]).read_bytes() == newer
    git("add", raw.relative_to(project).as_posix(), formal.relative_to(project).as_posix(),
        registry.relative_to(project).as_posix())
    git("commit", "-qm", "Publish card and current original")

    clone = tmp_path / "fresh"
    git("clone", "--no-local", str(project), str(clone))
    fresh = clone / relative_root
    assert not (fresh / ".build").exists() and not (fresh / "artifacts").exists()
    assert invoke(fresh, "maintain", "reindex")[0] == 0
    assert _panel(fresh, "read", {"card_id": "current"})["doc_ref"][0] == current_ref
    status, resolved = invoke(fresh, "source", "resolve", request={"source_id": source_id})
    assert status == 0, resolved
    current_clone = (fresh / source_path).read_bytes()
    assert current_clone.replace(b"\r\n", b"\n") == newer
    assert (fresh / resolved["data"]["original_ref"]).read_bytes() == current_clone
    artifacts = fresh / "artifacts"
    assert artifacts.resolve().parent == fresh.resolve()
    shutil.rmtree(artifacts)
    assert invoke(fresh, "maintain", "reindex")[0] == 0
    assert _panel(fresh, "read", {"card_id": "current"})["doc_ref"][0] == current_ref
    assert not (fresh / "artifacts/evidence").exists()

    assert invoke(knowledge, "ingest", "scan", "--source", source_path)[0] == 0
    check_and_publish()
    assert yaml.safe_load(registry.read_bytes())["snapshots"] == []
    assert _panel(knowledge, "read", {"card_id": "current"})["doc_ref"][0] == current_ref


def test_panel_raw_saves_once_and_lists_without_registering(knowledge, tmp_path):
    original = b"# Uploaded\n\nComplete document.\n"
    staged = tmp_path / "staged"
    staged.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()
    request = {"path": "specs/uploaded.md", "staged_path": str(staged),
               "expected_size": len(original), "expected_sha256": digest}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda path: invoke(knowledge, "panel", "raw-save", request={**request, "path": path}),
                                [request["path"], "specs/Uploaded.md"]))
    successful = [report for code, report in results if code == 0]
    failed = [report for code, report in results if code != 0]
    assert len(successful) == len(failed) == 1
    assert successful[0]["data"]["sha256"] == digest
    assert failed[0]["diagnostics"][0]["code"] == "RAW_TARGET_EXISTS"
    item = _panel(knowledge, "raw-list", {"path": "specs"})["items"][0]
    assert item == {key: successful[0]["data"][key] for key in ("name", "path", "kind", "size")}
    resolved = _panel(knowledge, "raw-path", {"path": item["path"]})
    assert Path(resolved["absolute_path"]).read_bytes() == staged.read_bytes() == original
    assert not (knowledge / ".build").exists()
    assert not list((knowledge / "docs-raw/specs").glob(".upload-*"))
    assert not invoke(knowledge, "source", "list")[1]["data"]["files"]

    for path, expected_code in (("../formal.md", "RAW_UNSAFE_PATH"),
                                ("specs/README.md", "RAW_UNSUPPORTED_TARGET"),
                                ("specs/mismatch.md", "RAW_STAGE_MISMATCH")):
        status, report = invoke(knowledge, "panel", "raw-save",
                                request={**request, "path": path, "expected_sha256": "0" * 64})
        assert status == 2 and report["diagnostics"][0]["code"] == expected_code
    assert not (knowledge / "docs-raw/specs/mismatch.md").exists()


@pytest.mark.parametrize("encoding,codec", [(None, "utf-8-sig"), ("gb18030", "gb18030")])
def test_source_resolve_reports_actual_code_encoding_without_changing_bytes(knowledge, encoding, codec):
    config = knowledge / "config.yml"
    config.write_text(yaml.safe_dump({**yaml.safe_load(config.read_bytes()), "modules": [{"path": "wifi"}]}),
                      encoding="utf-8")
    path = "main/wifi/radio.c"
    code = knowledge.parents[1] / path
    code.parent.mkdir(parents=True)
    text = "// 发送重试𠀀\n"
    original = text.encode(codec)
    code.write_bytes(original)
    args = {"source_id": "code-radio"}
    registration = {**args, "kind": "code", "path": path}
    if encoding:
        registration["encoding"] = encoding
    status, report = invoke(knowledge, "source", "register", request=registration)
    assert status == 0, report

    def check(request, raw, expected):
        status, report = invoke(knowledge, "source", "resolve", request=request)
        assert status == 0, report
        result = report["data"]
        assert result["hash"] == hashlib.sha256(raw).hexdigest()
        assert (knowledge / result["original_ref"]).read_bytes() == raw
        if expected:
            assert (knowledge / result["text_ref"]).read_text(encoding="utf-8") == text
            assert result.get("encoding") == expected
        else:
            assert result["gap"] and "text_ref" not in result and "encoding" not in result

    check(args, original, encoding or "utf-8")
    # A retained revision can use a different adapter from today's checkout.
    previous = "utf-8" if encoding else "gb18030"
    frozen = knowledge / "logs/evidence/objects/retained.bin"
    frozen.parent.mkdir(parents=True)
    raw = text.encode(previous)
    frozen.write_bytes(raw)
    registry = knowledge / "governance/sources.lock.yaml"
    lock = yaml.safe_load(registry.read_bytes())
    snapshot = {**args, "snapshot_id": "prev", "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                "extraction": {"extractor": "code-utf8:1" if encoding else "code-gb18030:1"},
                "recovery": {"method": "evidence_object", "path": frozen.relative_to(knowledge).as_posix()}}
    lock["snapshots"].append(snapshot)
    registry.write_text(yaml.safe_dump(lock), encoding="utf-8")
    check({**args, "snapshot_id": "prev"}, raw, previous)
    code.write_bytes(b"\xff")
    check(args, b"\xff", None)


def test_source_resolve_binds_snapshot_to_source_and_hash(knowledge):
    original = b"# Original\n\nHistorical evidence.\n"
    frozen = knowledge / "logs/evidence/objects/retained.bin"
    frozen.parent.mkdir(parents=True)
    frozen.write_bytes(original)
    digest = hashlib.sha256(original).hexdigest()
    resource = {"source_id": "doc-a", "kind": "raw", "path": "docs-raw/specs/a.md"}
    snapshot = {"snapshot_id": "snap-a", "source_id": "doc-a", "sha256": digest, "bytes": len(original),
                "recovery": {"method": "evidence_object", "path": frozen.relative_to(knowledge).as_posix()}}
    (knowledge / "governance/sources.lock.yaml").write_text(
        yaml.safe_dump({"schema_version": "2.0", "resources": [resource], "snapshots": [snapshot]}),
        encoding="utf-8")
    (knowledge / resource["path"]).write_text("# Changed\n", encoding="utf-8")
    _panel_card(knowledge, "a", [{"doc_id": "doc-a", "snapshot_id": "snap-a", "line_start": 1, "line_end": 2}],
                "# A\n\nA fixed citation.\n")
    assert invoke(knowledge, "maintain", "reindex")[0] == 0
    revision = _panel(knowledge, "overview")["view_revision"]
    status, report = invoke(knowledge, "read", request={"card_id": "a", "view_revision": revision})
    assert status == 0 and report["data"]["doc_ref"][0]["source_sha256"] == digest
    args = {"source_id": "doc-a", "snapshot_id": "snap-a", "hash": digest}
    status, report = invoke(knowledge, "source", "resolve", request=args)
    assert status == 0 and report["data"]["hash"] == digest, report
    assert "encoding" not in report["data"]
    assert (knowledge / report["data"]["original_ref"]).read_bytes() == original
    status, report = invoke(knowledge, "source", "resolve", request={**args, "hash": "0" * 64})
    assert status == 2 and report["diagnostics"][0]["code"] == "SOURCE_HASH_MISMATCH"


def test_ingest_scan_returns_one_document_without_legacy_operation_request(knowledge):
    (knowledge / "docs-raw/specs/a.md").write_text("# A\nA new bounded conclusion.\n", encoding="utf-8")
    (knowledge / "docs-raw/specs/b.md").write_text("# B\nAnother conclusion.\n", encoding="utf-8")
    status, report = invoke(knowledge, "ingest", "scan", "--source", "docs-raw/specs/a.md")
    assert status == 0, report
    assert report["phase"] == "prepared"
    assert report["data"]["source"]["path"] == "docs-raw/specs/a.md"
    assert report["data"]["source"]["doc_id"]
    assert report["data"]["affected_cards"] == []
    assert (knowledge / report["data"]["task_ref"]).is_file()
    assert not list((knowledge / "knowledge").rglob("*.md"))


def test_ingest_requires_each_planned_code_ref_before_publishing(knowledge):
    fixture = SOURCE / "evals/ingest/fixtures/code_ref_flow"
    workspace = knowledge.parents[1]
    originals = knowledge / "docs-raw/specs/design.md"
    shutil.copyfile(fixture / "design.md", originals)
    for relative in ("jobs/submit.c", "storage/journal.c", "archive/submit.c"):
        destination = workspace / "main" / relative
        destination.parent.mkdir(parents=True)
        original = "jobs/submit.c" if relative == "archive/submit.c" else relative
        shutil.copyfile(fixture / original, destination)
    config_path = knowledge / "config.yml"
    config = yaml.safe_load(config_path.read_bytes())
    config["modules"] = [{"path": name} for name in ("jobs", "storage", "archive")]
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

    status, scanned = invoke(knowledge, "ingest", "scan")
    assert status == 0 and scanned["phase"] == "prepared", scanned
    assert scanned["data"]["source"]["kind"] == "raw"
    status, listed = invoke(knowledge, "source", "list", request={"kind": "code"})
    assert status == 0 and listed["data"]["files"] == [], listed

    requirements = [
        {"path": "jobs/submit.c", "symbol": "submit_job"},
        {"path": "jobs/submit.c", "symbol": "validate_job"},
        {"path": "storage/journal.c"},
    ]
    plan = {"cards": [{"id": "job-flow", "path": "knowledge/job-flow.md", "required_code_refs": requirements}]}
    (knowledge / ".build/plan.md").write_text(
        "---\n" + yaml.safe_dump(plan, sort_keys=False) + "---\nVerify the entry, rejection and journal update.\n",
        encoding="utf-8",
    )
    candidate = knowledge / ".build/cards/job-flow.md"

    def write_candidate(refs):
        header = {"id": "job-flow", "doc_ref": [{
            "doc_id": scanned["data"]["source"]["doc_id"], "line_start": 1,
            "line_end": len(originals.read_text(encoding="utf-8").splitlines()),
        }], "code_ref": refs}
        candidate.write_text("---\n" + yaml.safe_dump(header) + "---\n" + originals.read_text(encoding="utf-8"),
                             encoding="utf-8")

    def expect_missing(expected):
        status, checked = invoke(knowledge, "ingest", "check")
        assert status != 0 and checked["phase"] == "failed", checked
        assert [finding["required_code_ref"] for finding in checked["data"]["findings"]
                if finding["code"] == "PLANNED_CODE_REF_MISSING"] == expected, checked

    write_candidate([])
    expect_missing(requirements)

    registered = {}
    for module in ("jobs", "storage", "archive"):
        if module == "storage":
            request = {"kind": "code", "path": "main/storage/journal.c"}
        else:
            repo_id = "repo-" + hashlib.sha256(f"main/{module}".encode()).hexdigest()[:16]
            request = {"kind": "code", "repo_id": repo_id, "path": "submit.c"}
        status, result = invoke(knowledge, "source", "register", request=request)
        assert status == 0 and result["phase"] == "registered", result
        registered[module] = result["data"]["source"]["id"]
    submit = {"code_id": registered["jobs"], "line_start": 8, "line_end": 13, "symbol": "submit_job"}
    validate = {"code_id": submit["code_id"], "line_start": 3, "line_end": 6, "symbol": "validate_job"}
    journal = {"code_id": registered["storage"], "line_start": 3, "line_end": 7}

    write_candidate([submit, {**validate, "code_id": registered["archive"]}])
    expect_missing(requirements[1:])

    write_candidate([submit, validate, journal])
    status, checked = invoke(knowledge, "ingest", "check")
    assert status == 0 and checked["phase"] == "passed", checked
    status, committed = invoke(knowledge, "ingest", "commit")
    assert status == 0 and committed["data"]["card_ids"] == ["job-flow"], committed
    status, listed = invoke(knowledge, "source", "list", request={"kind": "code", "referenced": True})
    assert status == 0, listed
    assert {row["id"] for row in listed["data"]["files"]} == {registered["jobs"], registered["storage"]}


def test_local_configuration_is_used_outside_git_without_reading_ancestor_config(knowledge):
    workspace = knowledge.parents[1]
    config = knowledge / "config.yml"
    original = config.read_bytes()
    (workspace / "config.yml").write_text("this: [is invalid", encoding="utf-8")
    assert not (workspace / ".git").exists()
    code = workspace / "main/driver/sample.c"
    code.parent.mkdir(parents=True)
    code.write_text("int receive(void) { return 1; }\n", encoding="utf-8")
    config.write_bytes(original.replace(b"modules: []", b"modules:\n- path: driver"))

    status, report = invoke(knowledge, "source", "register", request={
        "kind": "code", "path": "main/driver/sample.c", "source_id": "code-sample",
    })
    assert status == 0 and report["phase"] == "registered", report

    digest = hashlib.sha256(code.read_bytes()).hexdigest()
    status, report = invoke(knowledge, "source", "resolve", request={"source_id": "code-sample", "hash": digest})
    assert status == 0 and report["phase"] == "resolved", report
    assert report["data"]["hash"] == digest
    (knowledge / "docs-raw/specs/a.md").write_text("# RX\nDocument in a manifest workspace.\n", encoding="utf-8")

    status, report = invoke(knowledge, "ingest", "scan", "--source", "docs-raw/specs/a.md")

    assert status == 0 and report["phase"] == "prepared", report
    assert report["data"]["source"]["path"] == "docs-raw/specs/a.md"
    assert config.read_bytes() == original.replace(b"modules: []", b"modules:\n- path: driver")


def test_no_card_commit_keeps_receipt_under_artifacts_without_creating_logs(knowledge):
    original = knowledge / "docs-raw/specs/a.md"
    original.write_text("# A\n\nAn already covered conclusion.\n", encoding="utf-8")
    status, scanned = invoke(knowledge, "ingest", "scan")
    assert status == 0, scanned
    (knowledge / ".build/plan.md").write_text(
        "---\ncards: []\n---\nThe source adds no new knowledge after full review.\n", encoding="utf-8")
    status, checked = invoke(knowledge, "ingest", "check")
    assert status == 0, checked
    request = knowledge / "artifacts/commit-request.json"
    request.write_text(json.dumps({"reason": "Fully reviewed; existing knowledge covers this source."}), encoding="utf-8")

    status, committed = invoke(knowledge, "ingest", "commit", "--input", str(request))

    assert status == 0 and committed["phase"] == "completed", committed
    assert _panel(knowledge, "overview")["card_count"] == 0
    receipt = knowledge / "artifacts/ingest/latest.json"
    assert receipt.is_file()
    assert json.loads(receipt.read_bytes()) == committed["data"]
    assert not (knowledge / "logs").exists()
    assert not (knowledge / ".build").exists()
    registry = yaml.safe_load((knowledge / "governance/sources.lock.yaml").read_bytes())
    resource = next(row for row in registry["resources"] if row["source_id"] == scanned["data"]["source"]["doc_id"])
    assert resource["processed_hash"] == hashlib.sha256(original.read_bytes()).hexdigest()
    status, report = invoke(knowledge, "status")
    assert status == 0 and report["phase"] == "completed", report
    assert report["data"] == committed["data"]


@pytest.mark.parametrize("keep_readme", [False, True], ids=["without-readme", "with-readme"])
def test_public_ingest_cleans_staging_but_preserves_only_its_root_readme(knowledge, keep_readme):
    (knowledge / "docs-raw/specs/a.md").write_text(
        "# A\n\nAn already covered conclusion.\n", encoding="utf-8")
    staging = knowledge / ".build"
    staging.mkdir()
    readme = staging / "README.md"
    readme_bytes = b"\xef\xbb\xbfTemporary ingest staging lives here.\r\n"
    if keep_readme:
        readme.write_bytes(readme_bytes)
    stale_files = ["stale.txt", ".hidden", "nested/README.md", ".cache/deep/stale.txt"]

    def add_stale_files():
        for relative in stale_files:
            path = staging / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Previous operation data.\n", encoding="utf-8")

    add_stale_files()
    (staging / "task.json").write_text("Old task must be discarded.", encoding="utf-8")

    status, scanned = invoke(knowledge, "ingest", "scan", "--source", "docs-raw/specs/a.md")

    assert status == 0 and scanned["phase"] == "prepared", scanned
    assert all(not (staging / relative).exists() for relative in stale_files)
    assert not (staging / "nested").exists()
    assert not (staging / ".cache").exists()
    assert list((staging / "cards").iterdir()) == []
    assert json.loads((staging / "task.json").read_bytes())["source"] == scanned["data"]["source"]
    if keep_readme:
        assert readme.read_bytes() == readme_bytes
    else:
        assert not readme.exists()
    (staging / "plan.md").write_text(
        "---\ncards: []\n---\nThe source adds no new knowledge after full review.\n", encoding="utf-8")
    status, checked = invoke(knowledge, "ingest", "check")
    assert status == 0 and checked["phase"] == "passed", checked
    add_stale_files()
    request = knowledge / "artifacts/commit-request.json"
    request.write_text(json.dumps({"reason": "Fully reviewed; no new card is needed."}), encoding="utf-8")

    status, committed = invoke(knowledge, "ingest", "commit", "--input", str(request))

    assert status == 0 and committed["phase"] == "completed", committed
    if keep_readme:
        assert list(staging.iterdir()) == [readme]
        assert readme.read_bytes() == readme_bytes
    else:
        assert not staging.exists()

    add_stale_files()
    (staging / "task.json").write_text("An obsolete completed task.", encoding="utf-8")

    status, unchanged = invoke(knowledge, "ingest", "scan", "--source", "docs-raw/specs/a.md")

    assert status == 0 and unchanged["phase"] == "unchanged", unchanged
    assert list(staging.iterdir()) == ([readme] if keep_readme else [])
    if keep_readme:
        assert readme.read_bytes() == readme_bytes


def test_status_reads_legacy_receipt_without_migration_and_prefers_current_work(knowledge):
    status, report = invoke(knowledge, "status")
    assert status == 0 and report["phase"] == "idle", report
    assert not (knowledge / "logs").exists()
    assert not (knowledge / "artifacts/ingest").exists()

    old = knowledge / "logs/ingest/latest.json"
    old.parent.mkdir(parents=True)
    legacy_bytes = b'{"source_id":"legacy-source","card_ids":[]}\n'
    old.write_bytes(legacy_bytes)
    status, report = invoke(knowledge, "status")
    assert status == 0 and report["phase"] == "completed", report
    assert report["data"]["source_id"] == "legacy-source"
    assert old.read_bytes() == legacy_bytes
    assert not (knowledge / "artifacts/ingest").exists()

    latest = knowledge / "artifacts/ingest/latest.json"
    latest.parent.mkdir(parents=True)
    latest.write_text('{"source_id":"new-source","card_ids":[]}', encoding="utf-8")
    status, report = invoke(knowledge, "status")
    assert status == 0 and report["data"]["source_id"] == "new-source", report
    task = knowledge / ".build/task.json"
    task.parent.mkdir()
    task.write_text('{"source":{"source_id":"pending-source"}}', encoding="utf-8")
    status, report = invoke(knowledge, "status")
    assert status == 0 and report["phase"] == "prepared", report
    assert report["data"]["source"]["source_id"] == "pending-source"
    assert old.read_bytes() == legacy_bytes


def test_formal_check_needs_no_private_ingest_or_review_ticket(knowledge):
    status, report = invoke(knowledge, "lint")
    assert status == 0, report
    assert report["phase"] == "passed"
    assert report["data"]["findings"] == []
    assert report["data"]["review_required"] is True
    assert not (knowledge / ".build").exists()


def test_formal_check_reports_invalid_frontmatter_as_a_finding(knowledge):
    (knowledge / "knowledge/bad.md").write_text("---\nid: missing-references\n---\n# Broken\n", encoding="utf-8")
    status, report = invoke(knowledge, "lint")
    assert status == 1, report
    assert report["phase"] == "failed"
    assert report["data"]["findings"]
    assert not (knowledge / ".build").exists()


def test_public_p4_blocks_a_misplaced_card_and_p5_copies_the_corrected_path(knowledge):
    (knowledge / "docs-raw/specs/a.md").write_text("# Reply\n\nWait for a reply.\n", encoding="utf-8")
    status, scanned = invoke(knowledge, "ingest", "scan", "--source", "docs-raw/specs/a.md")
    assert status == 0, scanned
    identity = scanned["data"]["source"]["doc_id"]
    (knowledge / ".build/plan.md").write_text(
        "---\ncards:\n- id: waiting\n  path: knowledge/rules/waiting.md\n---\n"
        "Keep this documented rule under rules.\n", encoding="utf-8")
    misplaced = knowledge / ".build/cards/waiting.md"
    misplaced.write_text(
        "---\nid: waiting\ndoc_ref:\n- doc_id: " + identity
        + "\n  line_start: 1\n  line_end: 3\ncode_ref: []\n---\n# Waiting\n\nWait for a reply.\n",
        encoding="utf-8")
    expected = misplaced.read_bytes()

    status, report = invoke(knowledge, "ingest", "check")

    assert status == 1, report
    assert report["phase"] == "failed"
    finding = next(item for item in report["data"]["findings"] if item["code"] == "PLAN_CARD_MISMATCH")
    assert finding["card_id"] == "waiting"
    assert finding["expected_path"] == "knowledge/rules/waiting.md"
    assert finding["actual_path"] == "knowledge/waiting.md"
    assert not (knowledge / "knowledge/waiting.md").exists()
    assert not (knowledge / "knowledge/rules/waiting.md").exists()
    corrected = misplaced.parent / "rules/waiting.md"
    corrected.parent.mkdir()
    misplaced.rename(corrected)
    status, report = invoke(knowledge, "ingest", "check")
    assert status == 0, report
    assert report["phase"] == "passed"
    status, report = invoke(knowledge, "ingest", "commit")
    assert status == 0, report
    assert report["phase"] == "completed"
    assert (knowledge / "knowledge/rules/waiting.md").read_bytes() == expected
    assert not (knowledge / "knowledge/waiting.md").exists()
    assert not (knowledge / ".build").exists()


@pytest.mark.parametrize("arguments,output", [
    (("search", "fresh"), ".build/task.json"),
    (("query", "fresh"), ".build/task.json"),
    (("query", "search", "fresh"), ".build/task.json"),
    (("read", "formal"), ".build/task.json"),
    (("query", "read", "formal"), ".build/task.json"),
    (("search", "fresh"), "artifacts/query/../../.build/task.json"),
    (("query", "fresh"), "artifacts/knowledge.sqlite"),
    (("read", "formal"), "artifacts/query/../knowledge.sqlite"),
])
def test_query_output_cannot_overwrite_ingest_or_database(knowledge, arguments, output):
    (knowledge / "docs-raw/specs/a.md").write_text("# A\n\nA fresh conclusion.\n", encoding="utf-8")
    status, scanned = invoke(knowledge, "ingest", "scan")
    assert status == 0, scanned
    identity = scanned["data"]["source"]["doc_id"]
    (knowledge / "knowledge/formal.md").write_text(
        "---\nid: formal\ndoc_ref:\n- doc_id: " + identity
        + "\n  line_start: 1\n  line_end: 3\ncode_ref: []\n---\n# Formal\nA fresh conclusion.\n",
        encoding="utf-8",
    )
    before = {p.relative_to(knowledge).as_posix(): p.read_bytes()
              for p in knowledge.rglob("*") if p.is_file()}
    status, report = invoke(knowledge, *arguments, "--output", output)
    assert status == 2, report
    assert report["status"] == "error"
    assert report["diagnostics"][0]["code"] == "OUTPUT_OUTSIDE_WORKSPACE"
    assert {p.relative_to(knowledge).as_posix(): p.read_bytes()
            for p in knowledge.rglob("*") if p.is_file()} == before


def test_query_can_save_its_actual_response_in_query_artifacts(knowledge):
    status, report = invoke(knowledge, "search", "fresh", "--output", "artifacts/query/answer.json")
    assert status == 0, report
    assert json.loads((knowledge / "artifacts/query/answer.json").read_bytes()) == report
    assert not (knowledge / ".build").exists()


def test_public_three_field_card_is_private_until_commit_then_searchable_without_purpose(knowledge):
    (knowledge / "docs-raw/specs/a.md").write_text(
        "# RX design\n\nThe RX design budget is 8 ms; no timing measurement is supplied.\n", encoding="utf-8")
    status, scanned = invoke(knowledge, "ingest", "scan", "--source", "docs-raw/specs/a.md")
    assert status == 0, scanned
    source_id = scanned["data"]["source"]["doc_id"]
    metadata = {"id": "rx-flow", "doc_ref": [{"doc_id": source_id, "line_start": 1, "line_end": 3}], "code_ref": []}
    draft = knowledge / ".build/cards/rx-flow.md"
    draft.write_text("---\n" + yaml.safe_dump(metadata, sort_keys=False)
                     + "---\n# RX design budget\n\nrx_budget is 8 ms by design.\n\n"
                     "Timing has not been measured; implementation applicability is unknown.\n", encoding="utf-8")
    (knowledge / ".build/plan.md").write_text(
        "---\ncards:\n- id: rx-flow\n  path: knowledge/rx-flow.md\n---\nCreate the documented design budget.\n", encoding="utf-8")
    expected = draft.read_bytes()
    status, before = invoke(knowledge, "search", "rx_budget")
    assert status == 0 and before["data"]["matches"] == []
    status, checked = invoke(knowledge, "ingest", "check")
    assert status == 0, checked
    status, committed = invoke(knowledge, "ingest", "commit")
    assert status == 0, committed
    assert (knowledge / "knowledge/rx-flow.md").read_bytes() == expected
    status, result = invoke(knowledge, "query", "rx_budget")
    assert status == 0, result
    hit = result["data"]["matches"][0]
    assert hit["card_id"] == "rx-flow"
    assert set(hit) == {"card_id", "path", "title", "tags", "lifecycle", "score"}
    assert "purpose" not in result["data"]
    status, read = invoke(knowledge, "read", "rx-flow")
    assert status == 0, read
    assert read["data"]["metadata"] == metadata
    assert read["data"]["code_ref"] == []
    assert "not been measured" in read["data"]["body"]
    assert "eligible_claim_ids" not in read["data"]
    assert read["data"]["sources"][0]["processed_hash"] == scanned["data"]["source"]["hash"]


@pytest.mark.parametrize("arguments", [
    ("search", "RX", "--purpose", "current"), ("query", "RX", "--purpose", ""),
    ("read", "absent", "--purpose", "guidance"), ("query", "read", "absent", "--purpose", ""),
])
def test_public_old_purpose_option_reports_migration_before_search(knowledge, arguments):
    status, result = invoke(knowledge, *arguments)
    assert status == 2, result
    assert result["status"] == "error"
    assert result["diagnostics"][0]["code"] == "QUERY_PARAMETERS_REMOVED"
    assert not (knowledge / "artifacts/query").exists()
    assert not (knowledge / ".build").exists()


@pytest.mark.parametrize("extra", [{"purpose": None}, {"purpose": ""}, {"purpose": "current"}, {"context": {}}, {"context": None}])
@pytest.mark.parametrize("command", ["search", "read"])
def test_public_old_json_fields_report_migration_even_when_empty(knowledge, extra, command):
    request = {"query": "RX"} if command == "search" else {"card_id": "absent"}
    request_path = knowledge.parent / "request.json"
    request_path.write_text(json.dumps({**request, **extra}), encoding="utf-8")
    status, result = invoke(knowledge, command, "--input", str(request_path))
    assert status == 2, result
    assert result["diagnostics"][0]["code"] == "QUERY_PARAMETERS_REMOVED"
    assert not (knowledge / "artifacts/query").exists()


def test_public_include_deprecated_flag_adds_retired_cards_without_changing_read_state(knowledge):
    (knowledge / "docs-raw/specs/a.md").write_text("# RX\n\nRX history.\n", encoding="utf-8")
    status, scanned = invoke(knowledge, "ingest", "scan")
    assert status == 0, scanned
    source_id = scanned["data"]["source"]["doc_id"]
    for identity, lifecycle in (("normal", "stable"), ("old", "deprecated")):
        header = {"id": identity, "doc_ref": [{"doc_id": source_id, "line_start": 1, "line_end": 3}],
                  "code_ref": [], "tags": ["RX"], "lifecycle": lifecycle}
        (knowledge / "knowledge" / (identity + ".md")).write_text(
            "---\n" + yaml.safe_dump(header) + "---\n# RX history\n\nrx_timeout history.\n", encoding="utf-8")
    status, result = invoke(knowledge, "search", "rx_timeout")
    assert status == 0 and [hit["card_id"] for hit in result["data"]["matches"]] == ["normal"]
    status, result = invoke(knowledge, "search", "rx_timeout", "--include-deprecated")
    assert status == 0, result
    assert {hit["card_id"] for hit in result["data"]["matches"]} == {"normal", "old"}
    status, result = invoke(knowledge, "read", "old")
    assert status == 0 and result["data"]["lifecycle"] == "deprecated"
