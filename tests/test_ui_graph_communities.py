"""GS-02 document communities use only the caller's view of the graph."""
from __future__ import annotations

import itertools
import random
from typing import Any

import pytest

from brain.sensitivity import CONFIDENTIAL
from brain.ui import graph_payload as graph
from brain.vault.graph import GraphData
from tests.test_ui_graph_payload import A, B, C, D, E, _attrs, _derived, _node, _wiki
from tests.test_ui_graph_payload_backbone import _build, _n, _r2

pytestmark = pytest.mark.nodb


def _ids(payload: dict[str, Any]) -> dict[str, int | None]:
    return {n["id"]: n["community"] for n in payload["nodes"]}


@pytest.mark.parametrize("mode", ["backbone", "strong", "all"])
def test_isolated_and_unweighted_documents(mode: str) -> None:
    edges = [_wiki(A, A), _derived(B, C), _r2(C, D, 0), _derived(D, B, weight=-1)]
    data = GraphData([_node(i) for i in (A, B, C, D)], edges)
    payload = _build(data, _attrs(A, B, C, D), derived=mode)
    assert _ids(payload) == {A: None, B: 0, C: 1, D: 2}
    for i, doc in enumerate((B, C, D)):
        counts = [] if mode == "strong" else [
            {"to": j, "n": 1} for j in range(3) if i != j
        ]
        assert payload["communities"][i] == {
            "id": i, "size": 1, "hub_ids": [doc], "edge_counts": counts,
        }


def test_empty_or_rooted() -> None:
    assert _build(GraphData([], []), {})["communities"] == []
    data = GraphData([_node(A), _node(B)], [_wiki(A, B)])
    rooted = _build(data, _attrs(A, B), root=A, depth=2)
    assert "communities" not in rooted
    assert all("community" not in n for n in rooted["nodes"])


@pytest.mark.parametrize(("mode", "crossings"), [("all", 5), ("backbone", 5), ("strong", 4)])
def test_groups_and_crossings_are_stable_and_only_count_shipped_links(
    mode: str, crossings: int,
) -> None:
    left, right = [[_n(i + offset) for i in range(12)] for offset in (0, 12)]
    docs = left + right
    edges = [
        _wiki(a, b) for group in (left, right) for a, b in itertools.combinations(group, 2)
    ]
    a, b = left[3], right[4]
    edges += [_wiki(a, b), _wiki(b, a), _wiki(b, a), _wiki(a, b, kind="embed"),
              _r2(a, b, 3), _derived(a, b, rule="shared_thread", weight=0.8)]
    rng = random.Random(16)
    for _ in range(3):
        rng.shuffle(docs)
        rng.shuffle(edges)
        data = GraphData([_node(i) for i in docs], edges)
        result = _build(data, _attrs(*docs), derived=mode)
        assert _ids(result) == {doc: int(doc in right) for doc in docs}
        assert result["communities"] == [
            {"id": i, "size": 12, "hub_ids": [hub, group[0]],
             "edge_counts": [{"to": 1 - i, "n": crossings}]}
            for i, (hub, group) in enumerate(((a, left), (b, right)))
        ]
        capped = _build(data, _attrs(*docs), derived=mode, edge_cap=0)
        assert _ids(capped) == _ids(result)
        assert all(not g["edge_counts"] for g in capped["communities"])


def test_caps_never_publish_a_dropped_hub_or_member() -> None:
    data = GraphData([_node(i) for i in (A, B, C, D, E)], [_wiki(A, B), _wiki(B, C), _wiki(D, E)])
    result = _build(data, _attrs(A, B, C, D, E), node_cap=4)
    assert _ids(result) == {A: 0, B: 0, C: 0, D: None}
    assert result["communities"] == [{"id": 0, "size": 3, "hub_ids": [B, A], "edge_counts": []}]


@pytest.mark.parametrize("bad", [False, True, -1, "4", None])
def test_malformed_counts_cannot_increase_affinity(bad: Any) -> None:
    data = GraphData([_node(A), _node(B)], [_derived(A, B, evidence={"shared_count": bad})])
    assert _ids(_build(data, _attrs(A, B))) == {A: 0, B: 1}


@pytest.mark.parametrize("mode", ["all", "strong", "backbone"])
def test_community_weights_obey_the_bodies_gate(mode: str) -> None:
    attrs = {**_attrs(A, B), **_attrs(C, sensitivity=CONFIDENTIAL)}
    data = GraphData([_node(A), _node(B), _node(C)], [_wiki(A, B), _r2(B, C, 9)])
    hidden = _build(data, attrs, derived=mode, bodies=False)
    assert _ids(hidden) == {A: 0, B: 0, C: 1}
    assert _ids(_build(data, attrs, derived=mode)) == {A: 0, B: 0, C: 0}
    altered = GraphData(data.nodes, [_wiki(A, B), _r2(B, C, 1), _r2(A, D, 8)])
    assert _build(altered, attrs, derived=mode, bodies=False) == hidden


def test_top_three_matches_sorted_reference() -> None:
    rng = random.Random(77)
    ids = [_n(i) for i in range(30)]
    for root in [None, ids[1]]:
        for _ in range(8):
            edges = [_r2(a, b, rng.randrange(5)) for a, b in itertools.combinations(ids, 2)
                     if rng.randrange(2)]
            edges.extend([_wiki(ids[0], ids[1]), _wiki(ids[2], ids[0])])
            gated = graph._dedupe(edges, set(ids))
            degree = {i: len(ns) for i, ns in graph._adjacency(gated).items()}
            count = graph._wire_shared_count(_attrs(*ids), serve_confidential_bodies=True)
            expected = {graph._edge_key(e) for e in gated if e.link_kind == "wiki"}
            for doc in ids:
                ranked = []
                for edge in gated:
                    if edge.link_kind != "derived":
                        continue
                    a, b = edge.src_document_id, edge.dst_document_id
                    if doc in (a, b):
                        ranked.append((-count(edge), degree[b if doc == a else a],
                                       graph._edge_key(edge)))
                expected.update(key for _, _, key in sorted(ranked)[:None if doc == root else 3])
            actual = graph._backbone(gated, root=root, shared_count=count)
            assert [graph._edge_key(e) for e in actual] == sorted(expected)


def test_visible_weights_use_directions_and_saturate_r2(monkeypatch: pytest.MonkeyPatch) -> None:
    import networkx as nx

    def partition(network: Any, *, seed: int, resolution: int) -> list[set[int]]:
        assert (seed, resolution) == (1, 1)
        assert network[0][1]["weight"] == pytest.approx(3.08)
        assert network[1][2]["weight"] == pytest.approx(0.4)
        assert network[0][2]["weight"] == pytest.approx(0.75)
        assert len(network) == 3
        return [{0}, {2, 1}]

    monkeypatch.setattr(nx.community, "louvain_communities", partition)
    data = GraphData([_node(i) for i in (A, B, C)], [
        _wiki(A, B), _wiki(B, A), _wiki(B, A), _wiki(B, A, kind="embed"),
        _r2(A, B, 1), _r2(B, C, 600), _derived(A, C, rule="shared_thread", weight=0.75),
    ])
    assert _ids(_build(data, _attrs(A, B, C))) == {A: 1, B: 0, C: 0}


def test_clique_group_distribution_and_cpu_budget() -> None:
    """Warm module only. Endpoint timings include gating, selection, SQL and JSON separately."""
    from statistics import median
    from time import process_time

    from brain.ui.graph_communities import communities
    from tests.graph_clique_fixture import clique_corpus

    fixture = clique_corpus(n_docs=2200, seed=7)
    candidates = [_wiki(a, b) for a, b in fixture.wiki]
    candidates.extend(_r2(a, b, c) for a, b, c in fixture.r2)
    gated = graph._dedupe(candidates, set(fixture.ids))
    count = graph._wire_shared_count(_attrs(*fixture.ids), serve_confidential_bodies=True)
    backbone = graph._backbone(gated, root=None, shared_count=count)
    assert len(gated) == 36312 and len(backbone) == 3024

    members, groups = communities(fixture.ids, backbone, backbone, count)
    assert 15 <= len(groups) <= 40
    assert sum(g["size"] for g in groups) == len(members) == 1069
    assert max(g["size"] for g in groups) < len(members) / 4
    assert sorted(set(members.values())) == list(range(len(groups)))
    samples = []
    for _ in range(3):
        start = process_time()
        result = communities(fixture.ids, backbone, backbone, count)
        samples.append(process_time() - start)
        assert result == (members, groups)
    assert median(samples) < 0.25, samples
