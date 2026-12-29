"""`brain.ui.graph_payload` — the GS-00 R2 backbone, cap order and star rule.

Pure: no database. ``shared_participant`` (R2) is pairwise, so one participant
shared by most documents makes cliques. These cases pin which R2 edges the
backbone keeps, that it never disconnects a node, that a rooted payload keeps
every root edge, that the cap drops the lowest ``shared_count`` first (not the
lowest UUID), and that every count and ranking respects the gates and the G14
bodies lens. All ids and values are synthetic.
"""
from __future__ import annotations

import random
from typing import Any

import pytest

from brain.sensitivity import CONFIDENTIAL
from brain.ui import graph_payload
from brain.ui.graph_payload import NodeAttributes, build_payload
from brain.vault.graph import GraphData, GraphEdge
from tests.test_ui_graph_payload import A, B, C, _attrs, _derived, _node, _wiki

pytestmark = pytest.mark.nodb

S = "5ea1ed00-0000-4000-8000-00000000000e"


def _n(i: int) -> str:
    return f"00000000-0000-4000-8000-{i:012d}"


def _r2(a: str, b: str, count: int) -> GraphEdge:
    return _derived(a, b, evidence={"shared_count": count})


def _build(
    graph: GraphData,
    attrs: dict[str, NodeAttributes],
    *,
    root: str | None = None,
    depth: int | None = None,
    bodies: bool = True,
    derived: Any = "backbone",
    **caps: int,
) -> dict[str, Any]:
    return build_payload(
        graph, attrs, root=root, depth=depth, corpus_linked=True, derived_built=True,
        serve_confidential_bodies=bodies, derived=derived, **caps,
    )


def _pairs(payload: dict[str, Any]) -> set[frozenset[str]]:
    return {frozenset((e["src"], e["dst"])) for e in payload["edges"]}


def _k6_by_sum() -> GraphData:
    """K6 on nodes 1..6, R2 ``shared_count(i, j) = i + j``.

    Each node keeps its 3 highest-count partners, i.e. drops its two lowest-numbered
    partners. 1-2, 1-3 and 2-3 are dropped by BOTH ends; every other edge is in the
    top 3 of at least one end.
    """
    ids = range(1, 7)
    return GraphData(
        nodes=[_node(_n(i)) for i in ids],
        edges=[_r2(_n(i), _n(j), i + j) for i in ids for j in ids if i < j],
    )


def test_backbone_keeps_each_nodes_top_three_by_shared_count() -> None:
    graph = _k6_by_sum()

    payload = _build(graph, _attrs(*(_n(i) for i in range(1, 7))))

    dropped = {frozenset((_n(a), _n(b))) for a, b in ((1, 2), (1, 3), (2, 3))}
    every = {frozenset((e.src_document_id, e.dst_document_id)) for e in graph.edges}
    assert _pairs(payload) == every - dropped
    assert (payload["derived_mode"], payload["hidden_derived"]) == ("backbone", 3)
    assert payload["truncated_edges"] == 0, "thinned edges are not cap truncation"


def test_all_ships_every_edge_and_hides_none() -> None:
    graph = _k6_by_sum()

    payload = _build(graph, _attrs(*(_n(i) for i in range(1, 7))), derived="all")

    assert len(payload["edges"]) == 15
    assert (payload["derived_mode"], payload["hidden_derived"]) == ("all", 0)


def test_equal_counts_prefer_the_lower_degree_end_deterministically() -> None:
    """K5 at ``shared_count`` 1; n3, n4, n5 get 1, 2, 3 wiki leaves (degree 5, 6, 7).

    Every node then drops its highest-degree partner: n1-n3 keep n5 out, and
    n5 drops n4. Only n4-n5 is dropped by both ends.
    """
    k5 = [_n(i) for i in range(1, 6)]
    leaves = {3: [_n(31)], 4: [_n(41), _n(42)], 5: [_n(51), _n(52), _n(53)]}
    edges = [_r2(a, b, 1) for i, a in enumerate(k5) for b in k5[i + 1:]]
    edges += [_wiki(_n(owner), leaf) for owner, ls in leaves.items() for leaf in ls]
    nodes = [*k5, *(leaf for ls in leaves.values() for leaf in ls)]
    attrs = _attrs(*nodes)

    shuffled = list(edges)
    random.Random(7).shuffle(shuffled)
    first = _build(GraphData(nodes=[_node(i) for i in nodes], edges=edges), attrs)
    second = _build(GraphData(nodes=[_node(i) for i in reversed(nodes)], edges=shuffled), attrs)

    derived = {p for p in _pairs(first) if len(p & set(k5)) == 2}
    assert frozenset((_n(4), _n(5))) not in derived
    assert len(derived) == 9
    assert first["edges"] == second["edges"], "input order never changes the choice"


def _random_clique_graph(seed: int) -> GraphData:
    """Synthetic R2-heavy graph: an 'owner' participant in most docs, a few others."""
    rng = random.Random(seed)
    docs = [_n(i) for i in range(60)]
    people = {d: {"owner"} if rng.random() < 0.8 else set() for d in docs}
    for d in docs:
        people[d] |= {f"p{rng.randrange(8)}" for _ in range(rng.randrange(3))}
    edges = [
        _r2(a, b, len(people[a] & people[b]))
        for i, a in enumerate(docs) for b in docs[i + 1:] if people[a] & people[b]
    ]
    edges += [_wiki(docs[i], docs[i + 1]) for i in range(0, 50, 7)]
    return GraphData(nodes=[_node(d) for d in docs], edges=edges)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_backbone_never_disconnects_a_node(seed: int) -> None:
    graph = _random_clique_graph(seed)
    attrs = _attrs(*(n.document_id for n in graph.nodes))

    backbone = _build(graph, attrs)
    every = _build(graph, attrs, derived="all")

    def connected(p: dict[str, Any]) -> set[str]:
        return {end for e in p["edges"] for end in (e["src"], e["dst"])}

    assert connected(backbone) == connected(every)
    assert len(backbone["edges"]) < len(every["edges"]) / 3, "anti-vacuity: R2 was thinned"
    assert backbone["hidden_derived"] == len(every["edges"]) - len(backbone["edges"])


def _star_over_clique() -> GraphData:
    """Root A with low-count R2 edges to L1..L6, which share high counts among themselves."""
    leaves = [_n(i) for i in range(1, 7)]
    edges = [_r2(A, leaf, 1) for leaf in leaves]
    edges += [_r2(a, b, 5) for i, a in enumerate(leaves) for b in leaves[i + 1:]]
    return GraphData(nodes=[_node(A), *(_node(leaf) for leaf in leaves)], edges=edges)


@pytest.mark.parametrize("depth", [1, 2, 3])
def test_a_rooted_payload_keeps_every_root_edge(depth: int) -> None:
    graph = _star_over_clique()
    attrs = _attrs(A, *(_n(i) for i in range(1, 7)))

    rooted = _build(graph, attrs, root=A, depth=depth)
    unrooted = _build(graph, attrs)

    def root_edges(p: dict[str, Any]) -> int:
        return sum(1 for e in p["edges"] if A in (e["src"], e["dst"]))

    assert root_edges(rooted) == 6
    assert root_edges(unrooted) == 3, "anti-vacuity: without the star rule A keeps 3"


def test_the_cap_drops_the_lowest_shared_count_not_the_lowest_uuid() -> None:
    """A-B sorts first by UUID; the old cap kept it and dropped a stronger edge."""
    graph = GraphData(
        nodes=[_node(A), _node(B), _node(C)],
        edges=[_r2(A, B, 1), _r2(A, C, 5), _r2(B, C, 3)],
    )

    payload = _build(graph, _attrs(A, B, C), derived="all", edge_cap=2)

    assert _pairs(payload) == {frozenset((A, C)), frozenset((B, C))}
    assert payload["truncated_edges"] == 1


def test_a_withheld_document_neither_ranks_nor_counts() -> None:
    """S (no attribute row: the strict lens) holds the top count with every K6 node.

    Gated first, S wins no top-3 place, so the K6 result is exactly the ungated one,
    and none of S's edges is in ``hidden_derived``.
    """
    base = _k6_by_sum()
    graph = GraphData(
        nodes=[*base.nodes, _node(S)],
        edges=[*base.edges, *(_r2(S, _n(i), 99) for i in range(1, 7))],
    )

    payload = _build(graph, _attrs(*(_n(i) for i in range(1, 7))))

    assert S not in {n["id"] for n in payload["nodes"]}
    assert payload["hidden_derived"] == 3
    assert len(payload["edges"]) == 12


@pytest.mark.parametrize(("bodies", "kept"), [(True, {(A, S), (A, B)}), (False, {(A, B), (B, C)})])
def test_a_withheld_shared_count_ranks_as_zero(bodies: bool, kept: set[tuple[str, str]]) -> None:
    """Titles served, bodies withheld: S's count is not on the wire, so it cannot rank.

    Otherwise which edge survives the cap would disclose the hidden count.
    """
    graph = GraphData(
        nodes=[_node(A), _node(B), _node(C), _node(S)],
        edges=[_r2(A, S, 9), _r2(A, B, 2), _r2(B, C, 1)],
    )
    attrs = {**_attrs(A, B, C), **_attrs(S, sensitivity=CONFIDENTIAL)}

    payload = _build(graph, attrs, bodies=bodies, derived="all", edge_cap=2)

    assert _pairs(payload) == {frozenset(p) for p in kept}


@pytest.mark.parametrize("bodies", [True, False])
def test_the_backbone_ranks_on_the_wire_visible_count(bodies: bool) -> None:
    """Code review M1: the BACKBONE (not only the cap) must rank on the count that ships.

    X links B1-B3 (count 2 each) and the confidential S (count 9); S also links P1-P3
    (count 1), so X is S's highest-degree partner. Bodies served: 9 ranks first at both
    ends and X-S ships. Bodies withheld: every S edge counts 0 on the wire, so X keeps
    B1-B3 and S keeps its lower-degree partners P1-P3; X-S shipping there would
    disclose the hidden 9.
    """
    x, s_, bs, ps = _n(10), S, [_n(11), _n(12), _n(13)], [_n(21), _n(22), _n(23)]
    graph = GraphData(
        nodes=[_node(i) for i in (x, s_, *bs, *ps)],
        edges=[*(_r2(x, b, 2) for b in bs), _r2(x, s_, 9), *(_r2(s_, p, 1) for p in ps)],
    )
    attrs = {**_attrs(x, *bs, *ps), **_attrs(s_, sensitivity=CONFIDENTIAL)}

    payload = _build(graph, attrs, bodies=bodies)

    assert (frozenset((x, s_)) in _pairs(payload)) is bodies
    assert payload["hidden_derived"] == (0 if bodies else 1)


def test_hidden_derived_counts_only_edges_between_shipped_nodes() -> None:
    """Audit gap 2 / code review L1: a node the cap drops takes its hidden edges with it.

    After the K6 backbone, nodes 4-6 have degree 5 and 1-3 degree 3, so a node cap of 3
    ships 4, 5, 6. The three thinned edges (1-2, 1-3, 2-3) all join nodes that did not
    ship, so none of them is counted.
    """
    graph = _k6_by_sum()

    payload = _build(graph, _attrs(*(_n(i) for i in range(1, 7))), node_cap=3)

    assert {n["id"] for n in payload["nodes"]} == {_n(4), _n(5), _n(6)}
    assert payload["hidden_derived"] == 0


def test_an_unknown_derived_mode_is_a_value_error() -> None:
    graph = GraphData(nodes=[_node(A)], edges=[])

    with pytest.raises(ValueError, match="derived must be one of"):
        _build(graph, _attrs(A), derived="Strong")


def test_backbone_constants() -> None:
    assert graph_payload.BACKBONE_K == 3
    assert graph_payload.BACKBONE_RULE == "shared_participant"
    assert graph_payload.DERIVED_MODES == ("backbone", "strong", "all")
    assert graph_payload.DEFAULT_DERIVED == "backbone"


def test_strong_allowed_rules_match_the_fence_policy() -> None:
    from brain.vault.derived_links.fence import FENCE_RULES

    assert frozenset(FENCE_RULES) == graph_payload.STRONG_RULES


def test_strong_is_a_rule_allowlist_not_a_weight_threshold() -> None:
    edges = [
        _wiki(A, B), _wiki(B, A, kind="embed"),
        _derived(A, C, rule="shared_thread", weight=1),
        _derived(B, C, rule="same_day_participant", weight=0.7),
        _r2(B, C, 200), _derived(A, B, rule="future_rule", weight=1),
    ]
    graph = GraphData(nodes=[_node(x) for x in (A, B, C)], edges=edges)
    full = _build(graph, _attrs(A, B, C), derived="strong")
    assert full["derived_mode"] == "strong"
    assert (full["hidden_derived"], full["truncated_edges"]) == (2, 0)
    assert sorted(e.get("rule", e["kind"]) for e in full["edges"]) == [
        "embed", "same_day_participant", "shared_thread", "wiki",
    ]
    capped = _build(graph, _attrs(A, B, C), derived="strong", edge_cap=3)
    assert (capped["hidden_derived"], capped["truncated_edges"]) == (2, 1)
    assert {e.get("rule") for e in capped["edges"]} == {None, "shared_thread"}
    reversed_graph = GraphData(nodes=graph.nodes[::-1], edges=edges[::-1])
    assert _build(reversed_graph, _attrs(A, B, C), derived="strong", edge_cap=3) == capped


def test_strong_recomputes_bfs_and_counts_only_omitted_pairs_between_kept_nodes() -> None:
    graph = GraphData(
        nodes=[_node(x) for x in (A, B, C, S)],
        edges=[_r2(A, B, 1), _r2(B, C, 2), _wiki(B, S), _r2(B, S, 3)],
    )
    attrs = _attrs(A, B, C, S)
    rooted = _build(graph, attrs, root=A, depth=3, derived="strong")
    assert {n["id"] for n in rooted["nodes"]} == {A, B, S}
    assert _pairs(rooted) == {frozenset((A, B)), frozenset((B, S))}
    assert rooted["hidden_derived"] == 1
    capped = _build(graph, attrs, root=A, depth=3, derived="strong", node_cap=2)
    assert (capped["hidden_derived"], capped["truncated_nodes"], capped["truncated_edges"]) == (
        0, 1, 1,
    )
