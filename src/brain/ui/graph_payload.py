"""The Graph tab's wire shape (spec U2-02 §2.3), built from plain values; no I/O.

:func:`build_payload` turns a gated :class:`~brain.vault.graph.GraphData` plus the
attribute rows :func:`brain.ui.queries_graph.graph_node_attributes` returned into
the JSON both graph routes serve. It is pure so every rule here is testable
without a database (``tests/test_ui_graph_payload.py``).

What it decides, in order:

1. **Fail closed on attributes.** A node with no attribute row (a draft, a
   confidential document under the strict lens, a row gone since the graph read)
   is dropped with its edges.
2. **Dedupe** edges on ``(src, dst, kind, rule)``. Wiki and embed edges stay
   **directed** (the Workbench needs incoming vs outgoing); derived edges are
   **canonical** (``src < dst``, as stored).
3. **Links (GS-01).** With ``derived="backbone"`` (the default) every R2
   ``shared_participant`` edge survives only as one of a node's top
   :data:`BACKBONE_K`, ranked by ``shared_count`` (highest first), then the other
   end's degree (lowest first, so a rare link beats a hub link), then the edge
   key. Every other edge is kept, and a rooted payload keeps every edge incident
   to its root (the star rule). R2 is pairwise, so a participant shared by most
   documents makes cliques: the backbone keeps every node that had a link
   connected while cutting the clique fog. Strong keeps written links and
   the two fence rules plus the rooted star. All skips thinning before caps.
   Thinning runs after step 1, so a withheld document never wins a top-k place;
   ``hidden_derived`` counts the thinned edges among the shipped node set. Every
   ranking reads the ``shared_count`` the wire would carry (step 6): 0 where the
   G14 rule withholds an edge's evidence, so the choice of edges cannot disclose it.
4. **Rooted reachability.** Recompute distances after the gates and link mode.
   A note reached only through an omitted bridge falls outside the scope.
5. **Caps.** Global 3,000 nodes / 15,000 edges, rooted 400 / 4,000. Nodes are
   kept most-connected first (rooted: nearest first); edges are dropped
   lowest-weight derived first, and among equal weights lowest ``shared_count``
   first (not edge-key, i.e. UUID, order). Degree (distinct neighbours after every
   gate and the link mode) is computed only to order the cap and never shipped.
6. **G14 evidence.** A derived edge's ``evidence`` is an allowlisted summary,
   ``shared_count`` and ``day_delta``, and is omitted entirely from an edge with a
   confidential endpoint unless confidential bodies are served.
7. **GS-02 communities.** Only unrooted drawings gain group IDs. Membership
   uses the gated Backbone among delivered documents. Symmetric group counts
   reflect only links shipped in the requested mode, after both caps.

``sensitivity`` is an input only; no key or value of it reaches the payload.
Every count is taken after the gates, so none can count a withheld document.
"""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from heapq import heappush, heapreplace
from typing import Any, Literal

from ..sensitivity import is_confidential
from ..vault.graph import GraphData, GraphEdge, GraphNode
from .workbench import FullGraph, WorkbenchQuery, stale_graph

GLOBAL_NODE_CAP = 3000
GLOBAL_EDGE_CAP = 15000
ROOTED_NODE_CAP = 400
ROOTED_EDGE_CAP = 4000

#: Link modes apply before node and edge caps.
DerivedMode = Literal["backbone", "strong", "all"]
DERIVED_MODES: tuple[DerivedMode, ...] = ("backbone", "strong", "all")
DEFAULT_DERIVED: DerivedMode = "backbone"

#: R2 edges each node keeps under the backbone (GS-00; research §1.3: k=3 loses
#: no connected node on the measured corpus).
BACKBONE_K = 3

#: The pairwise, clique-forming rule the backbone thins (the Quartz fence drops it
#: for the same reason, ``brain.vault.derived_links.fence.FENCE_RULES``).
BACKBONE_RULE = "shared_participant"

#: Same allowlist as the derived-link fence. The read-only UI never imports
#: the fence writer. A parity test catches future changes on either side.
STRONG_RULES = frozenset({"shared_thread", "same_day_participant"})

#: ``folder`` for a node at the vault root (a path with no ``/``).
ROOT_FOLDER = "/"

#: Written-link kinds keep their direction; every other kind (derived) is canonical.
_DIRECTED_KINDS = frozenset({"wiki", "embed"})


@dataclass(frozen=True)
class NodeAttributes:
    """One document's listing attributes, as ``graph_node_attributes`` reads them.

    ``sensitivity`` is read server-side only: it drives the G14 confidential
    endpoint rule and is never serialised.
    """

    vault_path: str | None
    source: str | None
    tags: tuple[str, ...]
    date: datetime | None
    content_type: str
    sensitivity: str


def summarise_evidence(raw: Mapping[str, Any] | None) -> dict[str, int]:
    """The G14 allowlist: ``shared_count`` (int ≥ 0) and ``day_delta`` (int 0..1).

    An allowlist, not a denylist: every other key of the stored payload
    (``participant``, ``thread_id``, ``krisp_date``, ``gmail_date``, anything a
    future rule adds) stays server-side. Booleans are not ints here, and a value
    of the wrong type or out of range is dropped rather than coerced.
    """
    if not raw:
        return {}
    out: dict[str, int] = {}
    shared = _shared_count(raw)
    if shared is not None:
        out["shared_count"] = shared
    delta = _as_int(raw.get("day_delta"))
    if delta is not None and 0 <= delta <= 1:
        out["day_delta"] = delta
    return out


def _as_int(value: Any) -> int | None:
    """``value`` if it is a real int (a bool is not), else ``None``."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _shared_count(raw: Mapping[str, Any] | None) -> int | None:
    value = _as_int(raw.get("shared_count")) if raw else None
    return value if value is not None and value >= 0 else None


def _folder(vault_path: str | None) -> str | None:
    """First path segment, ``/`` at the vault root, ``None`` with no vault path."""
    if not vault_path:
        return None
    head, sep, _ = vault_path.partition("/")
    return head if sep else ROOT_FOLDER


def _edge_key(edge: GraphEdge) -> tuple[str, str, str, str]:
    return (edge.src_document_id, edge.dst_document_id, edge.link_kind, edge.rule or "")


def _dedupe(edges: Iterable[GraphEdge], kept: set[str]) -> list[GraphEdge]:
    """Edges between kept nodes, one per ``(src, dst, kind, rule)``, sorted."""
    seen: dict[tuple[str, str, str, str], GraphEdge] = {}
    for edge in edges:
        if edge.src_document_id not in kept or edge.dst_document_id not in kept:
            continue
        if edge.link_kind not in _DIRECTED_KINDS and edge.src_document_id > edge.dst_document_id:
            edge = GraphEdge(
                edge.dst_document_id, edge.src_document_id, edge.link_kind,
                edge.link_text, edge.display_text, edge.rule, edge.weight, edge.evidence,
            )
        seen.setdefault(_edge_key(edge), edge)
    return [seen[k] for k in sorted(seen)]


def _adjacency(edges: Iterable[GraphEdge]) -> dict[str, set[str]]:
    adjacency: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        adjacency[e.src_document_id].add(e.dst_document_id)
        adjacency[e.dst_document_id].add(e.src_document_id)
    return adjacency


def _distances(root: str, adjacency: Mapping[str, set[str]], depth: int | None) -> dict[str, int]:
    """Undirected BFS hop counts from ``root``, within ``depth`` (None = unlimited)."""
    dist = {root: 0}
    queue = deque([root])
    while queue:
        node = queue.popleft()
        if depth is not None and dist[node] >= depth:
            continue
        for neighbour in sorted(adjacency.get(node, ())):
            if neighbour not in dist:
                dist[neighbour] = dist[node] + 1
                queue.append(neighbour)
    return dist


SharedCount = Callable[[GraphEdge], int]


def _confidential_end(edge: GraphEdge, attributes: Mapping[str, NodeAttributes]) -> bool:
    return any(
        is_confidential(attributes[end].sensitivity)
        for end in (edge.src_document_id, edge.dst_document_id)
    )


def _evidence_shipped(
    edge: GraphEdge, attributes: Mapping[str, NodeAttributes], *, serve_confidential_bodies: bool
) -> bool:
    """G14: a confidential endpoint's evidence follows the bodies lens (the Related rule)."""
    return serve_confidential_bodies or not _confidential_end(edge, attributes)


def _wire_shared_count(
    attributes: Mapping[str, NodeAttributes], *, serve_confidential_bodies: bool
) -> SharedCount:
    """``shared_count`` as the wire would carry it: 0 when absent, malformed or withheld."""
    def count(edge: GraphEdge) -> int:
        if not _evidence_shipped(
            edge, attributes, serve_confidential_bodies=serve_confidential_bodies
        ):
            return 0
        # Ranking needs only the first field of the G14 summary. Avoid
        # allocating a dictionary for every candidate in a dense clique.
        return _shared_count(edge.evidence) or 0
    return count


def _is_backbone_rule(edge: GraphEdge) -> bool:
    return edge.link_kind == "derived" and edge.rule == BACKBONE_RULE


def _backbone(
    edges: list[GraphEdge], *, root: str | None, shared_count: SharedCount,
    adjacency: dict[str, set[str]] | None = None,
) -> list[GraphEdge]:
    """``edges`` with R2 thinned to each node's top :data:`BACKBONE_K` (module step 3).

    An R2 edge is kept when it is in the top-k of EITHER endpoint, so a node
    never loses its last link. Ranking: ``shared_count`` desc, the other end's
    degree asc (degree over every gated edge), edge key. Every edge incident to
    ``root`` is kept. Order of the input (sorted by key) is preserved.
    """
    if not any(_is_backbone_rule(e) for e in edges):
        return edges
    if adjacency is None:
        adjacency = _adjacency(edges)
    degree = {node: len(ns) for node, ns in adjacency.items()}
    # Input is already sorted by edge key. The index breaks ties identically
    # without sorting every incident list, or reading an edge's evidence twice.
    heaps: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
    keep: set[int] = set()
    for i, edge in enumerate(edges):
        if not _is_backbone_rule(edge):
            keep.add(i)
            continue
        count = shared_count(edge)
        a, b = edge.src_document_id, edge.dst_document_id
        if root is not None and (a == root or b == root):
            keep.add(i)
        for node, other in ((a, b), (b, a)):
            heap = heaps[node]
            rank = (count, -degree[other], -i)
            if len(heap) < BACKBONE_K:
                heappush(heap, rank)
            elif rank > heap[0]:
                heapreplace(heap, rank)
    keep.update(-index for heap in heaps.values() for _, _, index in heap)
    return [edges[i] for i in sorted(keep)]


def _edge_priority(shared_count: SharedCount) -> Callable[[GraphEdge], tuple[int, float, int]]:
    """Written links first, then derived by weight, then ``shared_count``, highest first."""
    def priority(edge: GraphEdge) -> tuple[int, float, int]:
        if edge.link_kind != "derived":
            return (0, 0.0, 0)
        return (1, -(edge.weight or 0.0), -shared_count(edge))
    return priority


def _serialise_node(
    node: GraphNode, attrs: NodeAttributes, distance: int | None
) -> dict[str, Any]:
    return {
        "id": node.document_id,
        "title": node.title,
        "tier": node.kind,
        "source": attrs.source,
        "content_type": attrs.content_type,
        "folder": _folder(attrs.vault_path),
        "tags": list(attrs.tags),
        "date": attrs.date.date().isoformat() if attrs.date is not None else None,
        "distance": distance,
    }


def _serialise_edge(
    edge: GraphEdge,
    attributes: Mapping[str, NodeAttributes],
    *,
    serve_confidential_bodies: bool,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "src": edge.src_document_id,
        "dst": edge.dst_document_id,
        "kind": edge.link_kind,
    }
    if edge.link_kind != "derived":
        return out
    out["rule"] = edge.rule
    out["weight"] = edge.weight
    # G14: a count taken from a confidential endpoint's participants is
    # body-level metadata, so it follows the bodies lens (the Related rule).
    if _evidence_shipped(edge, attributes, serve_confidential_bodies=serve_confidential_bodies):
        out["evidence"] = summarise_evidence(edge.evidence)
    return out


def build_payload(
    graph: GraphData,
    attributes: Mapping[str, NodeAttributes],
    *,
    root: str | None,
    depth: int | None,
    corpus_linked: bool,
    derived_built: bool,
    serve_confidential_bodies: bool,
    node_cap: int | None = None,
    edge_cap: int | None = None,
    derived: DerivedMode = DEFAULT_DERIVED,
    serve_confidential_titles: bool = False,
    workbench_query: WorkbenchQuery | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """The wire payload of ``GET /api/graph`` (``root=None``) or the rooted route."""
    if derived not in DERIVED_MODES:
        raise ValueError(f"derived must be one of {DERIVED_MODES}, not {derived!r}")
    rooted = root is not None
    node_cap = node_cap if node_cap is not None else (
        ROOTED_NODE_CAP if rooted else GLOBAL_NODE_CAP
    )
    edge_cap = edge_cap if edge_cap is not None else (
        ROOTED_EDGE_CAP if rooted else GLOBAL_EDGE_CAP
    )
    nodes = {n.document_id: n for n in graph.nodes if n.document_id in attributes}
    gated = _dedupe(graph.edges, set(nodes))
    shared_count = _wire_shared_count(
        attributes, serve_confidential_bodies=serve_confidential_bodies
    )
    edges = gated
    if derived == "backbone":
        edges = _backbone(
            gated, root=root if root in nodes else None, shared_count=shared_count
        )
    elif derived == "strong":
        # Preserve the direct neighborhood in rooted views, even for R2.
        # Unknown derived rules require an explicit decision before admission.
        edges = [
            e for e in gated
            if e.link_kind in _DIRECTED_KINDS
            or (e.link_kind == "derived" and e.rule in STRONG_RULES)
            or root in (e.src_document_id, e.dst_document_id)
        ]

    distance: dict[str, int] = {}
    if root is not None:
        distance = _distances(root, _adjacency(edges), depth) if root in nodes else {}
        nodes = {k: v for k, v in nodes.items() if k in distance}
        edges = [e for e in edges if e.src_document_id in nodes and e.dst_document_id in nodes]

    adjacency = _adjacency(edges)

    def order(doc_id: str) -> tuple[Any, ...]:
        degree = len(adjacency.get(doc_id, ()))
        title = (nodes[doc_id].title.lower(), doc_id)
        return (distance[doc_id], -degree, *title) if rooted else (-degree, *title)

    ordered = sorted(nodes, key=order)
    kept = ordered[:node_cap]
    kept_set = set(kept)
    among = [e for e in edges if e.src_document_id in kept_set and e.dst_document_id in kept_set]
    # Mode exclusions count only between shipped nodes. A node the cap dropped
    # takes its hidden edges with it (code review and audit, GS-00 L1 / gap 2).
    hidden_derived = 0
    if derived != "all":
        # Both sequences are deduplicated. Among is a subset of gated,
        # so a count difference avoids constructing a second edge-key set.
        eligible = sum(
            1 for e in gated
            if e.link_kind == "derived"
            and e.src_document_id in kept_set and e.dst_document_id in kept_set
        )
        hidden_derived = eligible - sum(e.link_kind == "derived" for e in among)

    def check() -> None:
        if checkpoint is not None:
            checkpoint()

    def wire(edge: GraphEdge) -> dict[str, Any]:
        return _serialise_edge(
            edge, attributes, serve_confidential_bodies=serve_confidential_bodies,
        )

    check()
    analyze = not rooted and derived == "all" and (
        len(ordered) > node_cap or len(among) > edge_cap
    )
    if workbench_query is not None and not analyze:
        raise stale_graph()
    rows = [
        _serialise_node(nodes[i], attributes[i], distance.get(i) if rooted else None)
        for i in (ordered if analyze else kept)
    ]
    extra: dict[str, Any] = {}
    if analyze:
        scope = FullGraph(rows, edges, wire, len(kept), corpus_linked, derived_built, check)
        revision = scope.revision(
            policy=(serve_confidential_titles, serve_confidential_bodies),
            caps=(node_cap, edge_cap),
        )
        if workbench_query is not None:
            return scope.analyze(workbench_query, revision)
        extra["revision"] = revision
    shipped = sorted(sorted(among, key=_edge_priority(shared_count))[:edge_cap], key=_edge_key)
    if not rooted:
        # Import only for global drawings. The score route returns above and
        # keeps its original revision, independent of the presentation fields.
        from .graph_communities import communities

        check()
        backbone = edges if derived == "backbone" else _backbone(
            gated, root=None, shared_count=shared_count,
            adjacency=adjacency if derived == "all" else None,
        )
        membership, extra["communities"] = communities(kept, backbone, shipped, shared_count)
        for row in rows[:len(kept)]:
            row["community"] = membership.get(row["id"])
        check()
    return {
        **extra,
        "scope": "note" if rooted else "all",
        "root": root,
        "depth": depth if rooted else None,
        "nodes": rows[:len(kept)],
        "edges": [wire(e) for e in shipped],
        "total_nodes": len(ordered),
        "truncated_nodes": len(ordered) - len(kept),
        "truncated_edges": len(edges) - len(shipped),
        "corpus_linked": corpus_linked,
        "derived_built": derived_built,
        "derived_mode": derived,
        "hidden_derived": hidden_derived,
    }
