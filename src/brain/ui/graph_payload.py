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
3. **Rooted reachability.** After step 1 a rooted payload recomputes BFS
   reachability and ``distance`` from the root over the surviving edges, within
   ``depth``, so a node reached only through a withheld bridge never ships.
4. **Caps.** Global 3,000 nodes / 15,000 edges, rooted 400 / 4,000. Nodes are
   kept most-connected first (rooted: nearest first); edges are dropped
   lowest-weight derived first. Degree (distinct neighbours after every gate) is
   computed only to order the cap and never shipped.
5. **G14 evidence.** A derived edge's ``evidence`` is an allowlisted summary,
   ``shared_count`` and ``day_delta``, and is omitted entirely from an edge with a
   confidential endpoint unless confidential bodies are served.

``sensitivity`` is an input only; no key or value of it reaches the payload.
Every count is taken after the gates, so none can count a withheld document.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..sensitivity import is_confidential
from ..vault.graph import GraphData, GraphEdge, GraphNode

GLOBAL_NODE_CAP = 3000
GLOBAL_EDGE_CAP = 15000
ROOTED_NODE_CAP = 400
ROOTED_EDGE_CAP = 4000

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
    shared = _as_int(raw.get("shared_count"))
    if shared is not None and shared >= 0:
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
    adjacency: dict[str, set[str]] = {}
    for e in edges:
        adjacency.setdefault(e.src_document_id, set()).add(e.dst_document_id)
        adjacency.setdefault(e.dst_document_id, set()).add(e.src_document_id)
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


def _edge_priority(edge: GraphEdge) -> tuple[int, float]:
    """Written links first, then derived by weight, highest first."""
    if edge.link_kind != "derived":
        return (0, 0.0)
    return (1, -(edge.weight or 0.0))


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
    confidential_end = any(
        is_confidential(attributes[end].sensitivity)
        for end in (edge.src_document_id, edge.dst_document_id)
    )
    if serve_confidential_bodies or not confidential_end:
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
) -> dict[str, Any]:
    """The wire payload of ``GET /api/graph`` (``root=None``) or the rooted route."""
    rooted = root is not None
    node_cap = node_cap if node_cap is not None else (
        ROOTED_NODE_CAP if rooted else GLOBAL_NODE_CAP
    )
    edge_cap = edge_cap if edge_cap is not None else (
        ROOTED_EDGE_CAP if rooted else GLOBAL_EDGE_CAP
    )
    nodes = {n.document_id: n for n in graph.nodes if n.document_id in attributes}
    edges = _dedupe(graph.edges, set(nodes))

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
    shipped = sorted(sorted(among, key=_edge_priority)[:edge_cap], key=_edge_key)

    return {
        "scope": "note" if rooted else "all",
        "root": root,
        "depth": depth if rooted else None,
        "nodes": [
            _serialise_node(nodes[i], attributes[i], distance.get(i) if rooted else None)
            for i in kept
        ],
        "edges": [
            _serialise_edge(e, attributes, serve_confidential_bodies=serve_confidential_bodies)
            for e in shipped
        ],
        "total_nodes": len(ordered),
        "truncated_nodes": len(ordered) - len(kept),
        "truncated_edges": len(edges) - len(shipped),
        "corpus_linked": corpus_linked,
        "derived_built": derived_built,
    }
