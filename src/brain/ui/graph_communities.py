"""GS-02 document groups for the unrooted graph. No database or model access.

The caller supplies canonical, gated Backbone links and a separate, capped
sequence for the requested link mode. Only the latter contributes crossing
counts. The client recomputes counts when it filters the drawing further.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from typing import Any

import networkx as nx

from ..vault.graph import GraphEdge


def _weight(edge: GraphEdge, shared_count: Callable[[GraphEdge], int]) -> float:
    if edge.link_kind in ("wiki", "embed"):
        return 1.0
    weight = edge.weight
    if edge.link_kind != "derived" or not weight or weight <= 0 or not math.isfinite(weight):
        return 0.0
    if edge.rule == "shared_participant":
        return weight * (min(shared_count(edge), 5) / 5)
    return weight


def _partition(
    ids: list[str],
    backbone: Iterable[GraphEdge],
    shared_count: Callable[[GraphEdge], int],
) -> tuple[list[set[int]], dict[int, set[int]]]:
    # Integer vertices and sorted insertions eliminate hash and input-order
    # effects on the seeded partition. Reciprocal links contribute separately.
    index = {key: i for i, key in enumerate(ids)}
    weights: dict[tuple[int, int], float] = defaultdict(float)
    neighbors: dict[int, set[int]] = defaultdict(set)
    for edge in backbone:
        a = index.get(edge.src_document_id)
        b = index.get(edge.dst_document_id)
        if a is None or b is None or a == b:
            continue
        neighbors[a].add(b)
        neighbors[b].add(a)
        weights[min(a, b), max(a, b)] += _weight(edge, shared_count)

    positive = [(a, b, w) for (a, b), w in sorted(weights.items()) if w > 0]
    network = nx.Graph()
    network.add_nodes_from(sorted({i for a, b, _ in positive for i in (a, b)}))
    network.add_weighted_edges_from(positive)
    groups: list[set[int]] = []
    if positive:
        groups = nx.community.louvain_communities(network, seed=1, resolution=1)
    # A zero-only incident link establishes connectivity, never affinity.
    # True isolates have no neighbors and receive null membership.
    groups.extend({i} for i in neighbors if i not in network)
    groups.sort(key=lambda group: (-len(group), min(group)))
    return groups, neighbors


def communities(
    delivered: Iterable[str],
    backbone: Iterable[GraphEdge],
    shipped: Iterable[GraphEdge],
    shared_count: Callable[[GraphEdge], int],
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Return document membership and summaries without duplicating node metadata."""
    ids = sorted(delivered)
    groups, neighbors = _partition(ids, backbone, shared_count)
    membership = {ids[node]: i for i, group in enumerate(groups) for node in group}
    crossings: list[Counter[int]] = [Counter() for _ in groups]
    for edge in shipped:
        src = membership.get(edge.src_document_id)
        dst = membership.get(edge.dst_document_id)
        if src is not None and dst is not None and src != dst:
            crossings[src][dst] += 1
            crossings[dst][src] += 1

    summaries = []
    for i, group in enumerate(groups):
        hubs = sorted(group, key=lambda node: (-len(neighbors[node]), node))[:2]
        summaries.append({
            "id": i,
            "size": len(group),
            "hub_ids": [ids[node] for node in hubs],
            "edge_counts": [{"to": j, "n": n} for j, n in sorted(crossings[i].items())],
        })
    return membership, summaries
