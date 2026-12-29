"""Knowledge map covers published cards without changing the evidence graph."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import sys

import pytest


_spec = importlib.util.spec_from_file_location("topic_support", Path(__file__).parents[1] / "support/contracts.py")
_helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helper)
panel = _helper.module("panel")
topics = _helper.module("topics")


@pytest.fixture
def published(tmp_path):
    (tmp_path / "artifacts").mkdir()
    with closing(sqlite3.connect(tmp_path / "artifacts/knowledge.sqlite")) as db:
        panel._create_index(db)
        db.execute("INSERT INTO panel_state VALUES(?,?)", (panel.VERSION, '{"view_revision":"r1","recent_cards":[]}'))
        for identity, lifecycle, labels in (
            ("a", "stable", ["a", "b"]), ("b", "stable", ["a", "b"]),
            ("c", "stable", ["b", "c", "d"]), ("d", "stable", ["c", "d"]),
            ("e", "stable", []), ("f", "stable", ["solo"]),
            ("g", "deprecated", ["c"]), ("h", "draft", ["solo"]),
        ):
            db.execute("INSERT INTO panel_cards VALUES(?,?,?,?,?,?,?,?)",
                       (identity, identity, "other", "", "[]", "", lifecycle, "{}"))
            db.executemany("INSERT INTO panel_tags VALUES(?,?)", ((identity, label) for label in labels))
        db.commit()
    return tmp_path


def members(root, mode, tags):
    cards, _ = panel.run(root, "cards", {"topic_filter": {"mode": mode, "tags": tags}})
    return [item["id"] for item in cards["items"]]


def test_same_card_can_appear_in_two_topics_and_counts_match_filters(published):
    path = published / "artifacts/knowledge.sqlite"
    before = path.read_bytes()
    data, _ = panel.run(published, "graph", {"scope": "topics"})
    assert (data["total"], data["ungrouped"], data["untagged"]) == (6, 2, 1)
    assert [group["name"] for group in data["topics"]] == ["b", "d"]
    by_name = {group["name"]: group["id"] for group in data["topics"]}
    edge, = data["edges"]
    assert edge["count"] == 1 and {edge["source"], edge["target"]} == set(by_name.values())
    grouped = []
    for group, expected in zip(data["topics"], (["a", "b", "c"], ["c", "d"])):
        labels = [data["tags"][i]["name"] for i in group["tags"]]
        grouped.extend(labels)
        assert members(published, "any", labels) == expected
        assert group["count"] == len(expected) and not group["children"]
    assert members(published, "none", grouped) == ["e", "f"]
    assert len(members(published, "none", [])) == 6
    assert members(published, "any", [" Ａ ", "a", "b"]) == ["a", "b", "c"]
    assert members(published, "any", ["a", *[str(x) for x in range(3000)]]) == ["a", "b"]
    assert path.read_bytes() == before


def test_reject_stale_result_when_republished_during_clustering(published, monkeypatch):
    build = topics.build

    def publish_again(*args):
        with closing(sqlite3.connect(published / "artifacts/knowledge.sqlite", timeout=0)) as db:
            db.execute("UPDATE panel_state SET overview=?", (json.dumps({"view_revision": "r2", "recent_cards": []}),))
            db.commit()
        return build(*args)

    monkeypatch.setattr(topics, "build", publish_again)
    with pytest.raises(panel.ContractError, match="PANEL_REVISION_MISMATCH"):
        panel.run(published, "graph", {"scope": "topics"})


def test_simultaneous_readers_use_their_own_root_even_with_a_copied_revision(published):
    roots = [published / project / "knowledge" for project in ("release", "development")]
    for root in roots:
        shutil.copytree(published / "artifacts", root / "artifacts")
    with closing(sqlite3.connect(roots[1] / "artifacts/knowledge.sqlite")) as db:
        db.execute("UPDATE panel_tags SET tag='future' WHERE tag='b'")
        db.commit()

    def read(root):
        graph, _ = panel.run(root, "graph", {"scope": "topics", "view_revision": "r1"})
        return graph["topics"][0]["name"], members(root, "any", ["future"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(read, roots * 2)) == [("b", []), ("future", ["a", "b", "c"])] * 2


@pytest.mark.parametrize("value", [None, [], {}, {"mode": "and", "tags": ["a"]}, {"mode": "any", "tags": []},
                                   {"mode": "any", "tags": [" "]}, {"mode": "any", "tags": ["a" * 161]},
                                   {"mode": "none", "tags": [], "unknown": 0}, {"mode": "any", "tags": [42]}])
def test_filter_validation(published, value):
    with pytest.raises(panel.ContractError, match="PANEL_INVALID_REQUEST"):
        panel.run(published, "cards", {"topic_filter": value})


def test_no_ambiguous_or_oversized_queries(published):
    with pytest.raises(panel.ContractError, match="PANEL_INVALID_REQUEST"):
        panel.run(published, "cards", {"tag": "a", "topic_filter": {"mode": "none", "tags": []}})
    with pytest.raises(panel.ContractError, match="PANEL_INVALID_REQUEST"):
        panel.run(published, "graph", {"scope": "topics", "limit": 1})
    for labels in (["a"] * 10001, ["中" * 160] * 600):
        with pytest.raises(panel.ContractError, match="PANEL_INVALID_REQUEST"):
            members(published, "any", labels)


@pytest.mark.parametrize("cards", [{}, {"a": []}, {"a": ["solo"], "b": ["solo"]}, {"k": ["x", "y"]}])
def test_small_or_sparse_library_is_browsable(cards):
    data = topics.build(cards)
    assert data["total"] == data["ungrouped"] == len(cards)
    assert data["topics"] == data["edges"] == []


def test_full_library_beyond_global_graph_limit_is_stable():
    cards = {i: ["ubiquitous", f"t{i % 1000}", f"u{i % 1000}", f"v{i % 1000}"] for i in range(10000)}
    data = topics.build(cards)
    assert data["total"] == 10000 and data["ungrouped"] == 0
    assert len(data["topics"]) == 1000 and len(data["tags"]) == 3001
    assert all(topic["count"] == 10 for topic in data["topics"])
    assert data == topics.build(dict(reversed(cards.items())))


def test_group_label_uses_weight_share_instead_of_frequency():
    # "bridge" occurs more often than "alpha" but half its weight leaves the group.
    import networkx as nx
    graph = nx.Graph()
    graph.add_weighted_edges_from([("alpha", "bridge", 2), ("bridge", "beta", 2), ("beta", "gamma", 9)])
    coverage = {"alpha": {1, 2, 3}, "bridge": {1, 2, 4, 5}, "beta": set(range(4, 15)), "gamma": set(range(6, 15))}
    groups, _ = topics._hierarchy(nx, graph, coverage, {key: i for i, key in enumerate(coverage)})
    assert {group["name"] for group in groups} == {"alpha", "beta"}


def test_subgroups_keep_full_graph_weight_and_do_not_repeat_parent_names():
    # Neighboring pairs merge into a larger group at global resolution.
    cards = {}
    for i in range(10):
        for j in range(5):
            cards[(i, j)] = [f"a{i}", f"b{i}"]
        for j in range(2):
            cards[(i, j + 5)] = [f"b{i}", f"a{(i+1)%10}"]
    data = topics.build(cards)
    branches = [group for group in data["topics"] if group["children"]]
    assert branches
    for topic in branches:
        children = topic["children"]
        assert sorted(topic["tags"]) == sorted(index for item in children for index in item["tags"])
        assert all(child["name"] != topic["name"] and not child["children"] for child in children)
        assert len({child["id"] for child in children}) == len(children)


def test_topic_budgets_fail_explicitly_without_returning_a_partial_group(monkeypatch):
    for cards in ({"a": ["x" * 161]}, {"a": [str(i) for i in range(10001)]}):
        with pytest.raises(panel.ContractError, match="PANEL_TOPICS_LIMIT_EXCEEDED"):
            topics.build(cards)
    monkeypatch.setattr(topics, "MAX_PAIR_VISITS", 2)
    with pytest.raises(panel.ContractError, match="PANEL_TOPICS_LIMIT_EXCEEDED"):
        topics.build({0: ["a", "b", "c"], 1: ["a", "b", "c"], 2: [], 3: []})


def test_missing_map_dependency_does_not_break_evidence_graph(published, monkeypatch):
    monkeypatch.setitem(sys.modules, "networkx", None)
    with pytest.raises(panel.ContractError, match="PANEL_TOPICS_DEPENDENCIES_REQUIRED"):
        panel.run(published, "graph", {"scope": "topics"})
    assert panel.run(published, "graph", {"scope": "global"})[0]["nodes"] == []
