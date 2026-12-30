"""`brain.ui.graph_payload` — the Graph tab's wire shape, built from plain values.

Pure: no database. Every input is a hand-built :class:`GraphData` plus an
attribute map, so each case states exactly which node is gated, withheld or
capped. All ids, titles, paths and evidence values are synthetic.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from brain.sensitivity import CONFIDENTIAL
from brain.ui import graph_payload
from brain.ui.graph_payload import NodeAttributes, build_payload, summarise_evidence
from brain.vault.graph import GraphData, GraphEdge, GraphNode

pytestmark = pytest.mark.nodb

A = "a0000000-0000-4000-8000-000000000001"
B = "b0000000-0000-4000-8000-000000000002"
C = "c0000000-0000-4000-8000-000000000003"
D = "d0000000-0000-4000-8000-000000000004"
E = "e0000000-0000-4000-8000-000000000005"


def _node(doc_id: str, title: str | None = None, kind: str = "vault") -> GraphNode:
    return GraphNode(document_id=doc_id, title=title or f"Title {doc_id[0]}", kind=kind)


def _wiki(src: str, dst: str, text: str = "[[x]]", kind: str = "wiki") -> GraphEdge:
    return GraphEdge(src, dst, kind, text, None)


def _derived(
    a: str, b: str, *, rule: str = "shared_participant", weight: float = 0.4,
    evidence: dict[str, Any] | None = None,
) -> GraphEdge:
    lo, hi = sorted((a, b))
    return GraphEdge(lo, hi, "derived", "", None, rule, weight, evidence)


def _attrs(
    *ids: str,
    sensitivity: str = "normal",
    vault_path: str | None = "projects/x.md",
) -> dict[str, NodeAttributes]:
    return {
        i: NodeAttributes(
            vault_path=vault_path,
            source=None,
            tags=("planning",),
            date=datetime(2026, 11, 2, 9, tzinfo=UTC),
            content_type="note",
            sensitivity=sensitivity,
        )
        for i in ids
    }


def _build(
    graph: GraphData,
    attrs: dict[str, NodeAttributes],
    *,
    root: str | None = None,
    depth: int | None = None,
    bodies: bool = True,
    node_cap: int | None = None,
    edge_cap: int | None = None,
) -> dict[str, Any]:
    return build_payload(
        graph,
        attrs,
        root=root,
        depth=depth,
        corpus_linked=True,
        derived_built=True,
        serve_confidential_bodies=bodies,
        node_cap=node_cap,
        edge_cap=edge_cap,
    )


# --------------------------------------------------------------------- shape --


def test_global_payload_has_the_spec_wire_shape() -> None:
    graph = GraphData(
        nodes=[_node(A, "Synthetic note"), _node(B)],
        edges=[_wiki(A, B), _derived(A, B, evidence={"shared_count": 3})],
    )

    payload = _build(graph, _attrs(A, B))

    assert set(payload) == {
        "scope", "root", "depth", "nodes", "edges", "total_nodes",
        "truncated_nodes", "truncated_edges", "corpus_linked", "derived_built",
        "derived_mode", "hidden_derived", "communities",
    }
    assert (payload["scope"], payload["root"], payload["depth"]) == ("all", None, None)
    assert payload["nodes"][0] == {
        "id": A, "title": "Synthetic note", "tier": "vault", "source": None,
        "content_type": "note", "folder": "projects", "tags": ["planning"],
        "date": "2026-11-02", "distance": None, "community": 0,
    }
    lo, hi = sorted((A, B))
    assert payload["edges"] == [
        {"src": lo, "dst": hi, "kind": "derived", "rule": "shared_participant",
         "weight": 0.4, "evidence": {"shared_count": 3}},
        {"src": A, "dst": B, "kind": "wiki"},
    ]
    assert payload["total_nodes"] == 2
    assert payload["truncated_nodes"] == payload["truncated_edges"] == 0


@pytest.mark.parametrize(
    ("vault_path", "folder"),
    [("projects/x.md", "projects"), ("a/b/c.md", "a"), ("top.md", "/"), (None, None)],
)
def test_folder_is_the_first_path_segment(vault_path: str | None, folder: str | None) -> None:
    graph = GraphData(nodes=[_node(A)], edges=[])

    payload = _build(graph, _attrs(A, vault_path=vault_path))

    assert payload["nodes"][0]["folder"] == folder


def test_repeated_wiki_links_are_one_directed_edge_each_way() -> None:
    graph = GraphData(
        nodes=[_node(A), _node(B)],
        edges=[_wiki(A, B, "[[b]]"), _wiki(A, B, "[[b|alias]]"), _wiki(B, A)],
    )

    payload = _build(graph, _attrs(A, B))

    assert payload["edges"] == [
        {"src": A, "dst": B, "kind": "wiki"},
        {"src": B, "dst": A, "kind": "wiki"},
    ]


def test_a_derived_edge_is_canonical_and_deduped_per_rule() -> None:
    raw_reversed = GraphEdge(B, A, "derived", "", None, "shared_thread", 1.0, {})
    graph = GraphData(
        nodes=[_node(A), _node(B)],
        edges=[raw_reversed, _derived(A, B, rule="shared_thread", weight=1.0),
               _derived(A, B, rule="shared_participant")],
    )

    edges = _build(graph, _attrs(A, B))["edges"]

    assert [(e["src"], e["dst"], e["rule"]) for e in edges] == [
        (A, B, "shared_participant"), (A, B, "shared_thread"),
    ]


def test_a_node_without_an_attribute_row_is_dropped_with_its_edges() -> None:
    graph = GraphData(nodes=[_node(A), _node(B)], edges=[_wiki(A, B)])

    payload = _build(graph, _attrs(A))

    assert [n["id"] for n in payload["nodes"]] == [A]
    assert payload["edges"] == []
    assert payload["total_nodes"] == 1, "the withheld node is not counted"


def test_no_sensitivity_key_or_value_ships() -> None:
    graph = GraphData(nodes=[_node(A), _node(B)], edges=[_derived(A, B)])
    attrs = {**_attrs(A), **_attrs(B, sensitivity=CONFIDENTIAL)}

    text = json.dumps(_build(graph, attrs))

    assert "sensitivity" not in text and CONFIDENTIAL not in text


# ------------------------------------------------------------- rooted, depth --


def test_rooted_distance_is_the_bfs_hop_count() -> None:
    graph = GraphData(
        nodes=[_node(A), _node(B), _node(C)], edges=[_wiki(A, B), _wiki(C, B)]
    )

    payload = _build(graph, _attrs(A, B, C), root=A, depth=2)

    assert (payload["scope"], payload["root"], payload["depth"]) == ("note", A, 2)
    assert {n["id"]: n["distance"] for n in payload["nodes"]} == {A: 0, B: 1, C: 2}
    assert payload["nodes"][0]["id"] == A, "nearest first"


def test_a_node_reached_only_through_a_withheld_bridge_never_ships() -> None:
    # graph_data reached C through B; the attribute read then omitted B.
    graph = GraphData(
        nodes=[_node(A), _node(B), _node(C)], edges=[_wiki(A, B), _wiki(B, C)]
    )

    payload = _build(graph, _attrs(A, C), root=A, depth=3)

    assert [n["id"] for n in payload["nodes"]] == [A]
    assert payload["edges"] == []
    assert payload["total_nodes"] == 1


def test_reachability_is_recomputed_within_depth() -> None:
    # A-B-C-D chain plus a shortcut A-D through withheld E: without E, D is 3 hops.
    graph = GraphData(
        nodes=[_node(i) for i in (A, B, C, D, E)],
        edges=[_wiki(A, B), _wiki(B, C), _wiki(C, D), _wiki(A, E), _wiki(E, D)],
    )

    payload = _build(graph, _attrs(A, B, C, D), root=A, depth=2)

    assert {n["id"]: n["distance"] for n in payload["nodes"]} == {A: 0, B: 1, C: 2}


# ---------------------------------------------------------------------- caps --


def test_global_cap_keeps_the_most_connected_and_counts_the_rest() -> None:
    graph = GraphData(
        nodes=[_node(A, "Zed hub"), _node(B, "Alpha"), _node(C, "Bravo"), _node(D, "Lone")],
        edges=[_wiki(A, B), _wiki(A, C), _wiki(A, D)],
    )

    payload = _build(graph, _attrs(A, B, C, D), node_cap=2)

    # A has 3 neighbours; B, C and D one each, so the tie goes by title (Alpha).

    assert [n["id"] for n in payload["nodes"]] == [A, B]
    assert payload["total_nodes"] == 4
    assert payload["truncated_nodes"] == 2
    assert payload["edges"] == [{"src": A, "dst": B, "kind": "wiki"}]
    assert payload["truncated_edges"] == 2


def test_rooted_cap_keeps_the_nearest_and_the_root() -> None:
    graph = GraphData(
        nodes=[_node(A), _node(B), _node(C)], edges=[_wiki(A, B), _wiki(B, C)]
    )

    payload = _build(graph, _attrs(A, B, C), root=A, depth=3, node_cap=2)

    assert [n["id"] for n in payload["nodes"]] == [A, B]
    assert payload["truncated_nodes"] == 1


def test_edge_cap_drops_lowest_weight_derived_first() -> None:
    graph = GraphData(
        nodes=[_node(A), _node(B), _node(C)],
        edges=[
            _wiki(A, B),
            _derived(A, C, rule="shared_participant", weight=0.4),
            _derived(B, C, rule="shared_thread", weight=1.0),
        ],
    )

    payload = _build(graph, _attrs(A, B, C), edge_cap=2)

    kinds = sorted((e["kind"], e.get("rule")) for e in payload["edges"])
    assert kinds == [("derived", "shared_thread"), ("wiki", None)]
    assert payload["truncated_edges"] == 1


def test_default_caps_are_the_spec_values() -> None:
    assert graph_payload.GLOBAL_NODE_CAP == 3000
    assert graph_payload.GLOBAL_EDGE_CAP == 15000
    assert graph_payload.ROOTED_NODE_CAP == 400
    assert graph_payload.ROOTED_EDGE_CAP == 4000


# -------------------------------------------------------------- G14 evidence --

_HOSTILE = {
    "participant": "synthetic.person@example.invalid",
    "thread_id": "thread-SYNTH-0001",
    "krisp_date": "2026-11-01",
    "gmail_date": "2026-11-02",
    "subject": "SYNTH-SECRET",
    "shared_count": 3,
    "day_delta": 1,
}


def test_evidence_ships_only_the_allowlisted_summary() -> None:
    graph = GraphData(
        nodes=[_node(A), _node(B)],
        edges=[_derived(A, B, rule="same_day_participant", weight=0.7, evidence=_HOSTILE)],
    )

    payload = _build(graph, _attrs(A, B))
    text = json.dumps(payload)

    assert payload["edges"][0]["evidence"] == {"shared_count": 3, "day_delta": 1}
    # As JSON keys: the rule name ``same_day_participant`` legitimately ships.
    for key in ("participant", "thread_id", "krisp_date", "gmail_date", "subject"):
        assert f'"{key}":' not in text
    for value in ("synthetic.person@example.invalid", "thread-SYNTH-0001",
                  "2026-11-01", "SYNTH-SECRET"):
        assert value not in text


@pytest.mark.parametrize(
    ("raw", "summary"),
    [
        ({"shared_count": 2, "day_delta": 0}, {"shared_count": 2, "day_delta": 0}),
        ({"shared_count": -1}, {}),
        ({"shared_count": True}, {}),
        ({"shared_count": "3"}, {}),
        ({"shared_count": 2.5}, {}),
        ({"day_delta": 2}, {}),
        ({"day_delta": -1}, {}),
        ({"day_delta": False}, {}),
        ({"day_delta": "1"}, {}),
        ({"thread_id": "t"}, {}),
        (None, {}),
    ],
)
def test_evidence_values_are_type_checked(
    raw: dict[str, Any] | None, summary: dict[str, int]
) -> None:
    assert summarise_evidence(raw) == summary


def test_a_confidential_endpoint_ships_no_evidence_unless_bodies_are_served() -> None:
    graph = GraphData(
        nodes=[_node(A), _node(B)],
        edges=[_derived(A, B, evidence={"shared_count": 3})],
    )
    attrs = {**_attrs(A), **_attrs(B, sensitivity=CONFIDENTIAL)}

    withheld = _build(graph, attrs, bodies=False)["edges"][0]
    served = _build(graph, attrs, bodies=True)["edges"][0]

    assert "evidence" not in withheld
    assert (withheld["rule"], withheld["weight"]) == ("shared_participant", 0.4)
    assert served["evidence"] == {"shared_count": 3}


def test_an_ordinary_edge_keeps_evidence_when_bodies_are_withheld() -> None:
    graph = GraphData(
        nodes=[_node(A), _node(B)],
        edges=[_derived(A, B, evidence={"shared_count": 3})],
    )

    edge = _build(graph, _attrs(A, B), bodies=False)["edges"][0]

    assert edge["evidence"] == {"shared_count": 3}
