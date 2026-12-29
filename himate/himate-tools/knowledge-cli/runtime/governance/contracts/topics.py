"""Build a deterministic two-level topic map from normalized published card tags."""

from collections import Counter, defaultdict
from itertools import combinations

from .validation import ContractError, canonical_bytes, sha256_bytes


MAX_TAGS = 10_000
MAX_TAG_LENGTH = 160
MAX_FILTER_BYTES = 256 * 1024
# Bound quadratic co-occurrence work before constructing a dense NetworkX graph.
MAX_PAIR_VISITS = 3_000_000
MAX_DISTINCT_PAIRS = 500_000
MAX_EDGES = 300


def too_large():
    return ContractError("PANEL_TOPICS_LIMIT_EXCEEDED", "The tag map exceeds the supported size. Browse cards instead.")


def _cooccurrence(cards, counts):
    candidates = {tag for tag, count in counts.items() if 2 <= count <= max(3, len(cards) * 3 // 10)}
    pairs = Counter()
    visits = 0
    for labels in cards.values():
        tags = sorted(candidates.intersection(labels))
        visits += len(tags) * (len(tags) - 1) // 2
        if visits > MAX_PAIR_VISITS:
            raise too_large()
        for pair in combinations(tags, 2):
            pairs[pair] += 1
            if len(pairs) > MAX_DISTINCT_PAIRS:
                raise too_large()
    return [(a, b, n) for (a, b), n in sorted(pairs.items()) if n >= 2]


def _graph(nx, edges, counts, total):
    graph = nx.Graph()
    graph.add_nodes_from(sorted({tag for a, b, _ in edges for tag in (a, b)}))
    graph.add_weighted_edges_from(edges)
    # Exclude a broad label only if every neighbor has very weak Jaccard overlap.
    weak = [tag for tag in graph if counts[tag] > total * .05 and all(
        edge["weight"] / (counts[tag] + counts[other] - edge["weight"]) < .07
        for other, edge in graph[tag].items()
    )]
    graph.remove_nodes_from(weak)
    graph.remove_nodes_from(list(nx.isolates(graph)))
    return graph


def _partition(nx, graph):
    if graph.number_of_edges() == 0:
        return []
    return nx.community.louvain_communities(graph, weight="weight", seed=49)


def _hierarchy(nx, graph, coverage, indices):
    shared = []

    def siblings(groups, parent=None):
        result = []
        by_card = defaultdict(list)
        for group in groups:
            # Both levels use the *full* graph in the denominator.
            def rank(tag):
                internal = sum(edge["weight"] for other, edge in graph[tag].items() if other in group)
                count = len(coverage[tag])
                return count * internal / graph.degree(tag, weight="weight"), count, tag

            ordered = sorted(group, key=rank, reverse=True)
            name = next((tag for tag in ordered if tag != parent), ordered[0])
            key = sha256_bytes(canonical_bytes(sorted(group)))[:24]
            members = set().union(*(coverage[tag] for tag in group))
            for card in members:
                by_card[card].append(key)
            children = []
            if parent is None and len(group) >= 4:
                # A sorted copy makes Louvain independent of hash and input order.
                subgraph = nx.Graph()
                subgraph.add_nodes_from(sorted(group))
                subgraph.add_weighted_edges_from(
                    (tag, other, edge["weight"]) for tag in sorted(group)
                    for other, edge in graph[tag].items() if other in group and tag < other
                )
                parts = _partition(nx, subgraph)
                if len(parts) > 1 and not any(part == {name} for part in parts):
                    children = siblings(parts, name)
            result.append({"id": key, "name": name, "count": len(members),
                           "tags": [indices[tag] for tag in ordered], "children": children})
        links = Counter(pair for groups_for_card in by_card.values()
                        for pair in combinations(sorted(groups_for_card), 2))
        shared.extend({"source": a, "target": b, "count": n} for (a, b), n in links.items())
        return sorted(result, key=lambda item: (-item["count"], item["name"]))

    topics = siblings(_partition(nx, graph))
    shared.sort(key=lambda edge: (-edge["count"], edge["source"], edge["target"]))
    return topics, shared[:MAX_EDGES]


def build(cards):
    """Accept only IDs and normalized labels, never source files or card text."""
    coverage = defaultdict(set)
    for card, labels in cards.items():
        for tag in labels:
            coverage[tag].add(card)
            if len(coverage) > MAX_TAGS or len(tag) > MAX_TAG_LENGTH:
                raise too_large()
    labels = sorted(coverage)
    if len(canonical_bytes(labels)) > MAX_FILTER_BYTES:
        raise too_large()
    counts = {tag: len(coverage[tag]) for tag in labels}
    result = {"scope": "topics", "total": len(cards), "ungrouped": len(cards),
              "untagged": sum(not tags for tags in cards.values()),
              "tags": [{"name": tag, "count": count} for tag, count in counts.items()],
              "topics": [], "edges": []}
    if len(cards) < 4:
        return result
    edges = _cooccurrence(cards, counts)
    if not edges:
        return result
    try:
        import networkx as nx
    except ImportError as error:
        raise ContractError("PANEL_TOPICS_DEPENDENCIES_REQUIRED", "Run knowledge setup to install NetworkX.") from error
    graph = _graph(nx, edges, counts, len(cards))
    indices = {tag: i for i, tag in enumerate(labels)}
    result["topics"], result["edges"] = _hierarchy(nx, graph, coverage, indices)
    result["ungrouped"] = len(cards) - len(set().union(*(coverage[tag] for tag in graph)))
    return result
