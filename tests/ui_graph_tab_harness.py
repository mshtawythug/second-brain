"""Shared harness for the Graph tab browser suite (U2-02 §2.6, PR-S).

Deliberately not a ``test_*`` module and unmarked, like ``tests/ui_graph_harness.py``:
it holds no tests. ``tests/test_ui_browser_graph_tab.py`` and
``scripts/measure_graph_view.py`` import it.

Everything runs against the real ``index.html`` and the real ``css/`` and ``js/``
off disk with every API call stubbed at the network layer — no Postgres, no
Ollama. The graph payloads follow the wire shape of spec §2.3 exactly. Every id,
title, tag and source here is synthetic.
"""
from __future__ import annotations

import json
import random
from typing import Any, Literal

from tests.graph_clique_fixture import (
    DEFAULT_OWNER_SHARE,
    DEFAULT_PARTICIPANTS,
    DEFAULT_SEED,
    clique_corpus,
)

ROOT_ID = "a0000000-0000-4000-8000-000000000001"
VAULT_PATH = "projects/planning-sync.md"


def nid(n: int) -> str:
    return f"b0000000-0000-4000-8000-{n:012d}"


def node(node_id: str, title: str, **extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": node_id, "title": title, "tier": "vault", "source": None,
        "content_type": "note", "folder": "projects", "tags": [],
        "date": "2026-11-02", "distance": None,
    }
    base.update(extra)
    return base


def payload(nodes: list[dict[str, Any]], edges: list[dict[str, Any]],
            **meta: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "scope": "all", "root": None, "depth": None, "nodes": nodes, "edges": edges,
        "total_nodes": len(nodes), "truncated_nodes": 0, "truncated_edges": 0,
        "corpus_linked": True, "derived_built": True,
    }
    body.update(meta)
    return body


#: A small corpus: a hub with five neighbours, one derived edge of each rule,
#: two tiers, three sources, one orphan and tags for Plain's tag nodes.
SMALL_TITLES = ["Planning Sync", "Vendor Evaluation", "Budget Review", "Retro Notes",
                "Hiring Plan", "Roadmap Draft", "Lonely Idea"]


def small_graph() -> dict[str, Any]:
    ids = [ROOT_ID] + [nid(i) for i in range(1, len(SMALL_TITLES))]
    nodes = [
        node(ids[0], SMALL_TITLES[0], tags=["planning"], source="manual"),
        node(ids[1], SMALL_TITLES[1], tier="ingested", source="slack", folder="_ingested"),
        node(ids[2], SMALL_TITLES[2], source="slack"),
        node(ids[3], SMALL_TITLES[3], tier="ingested", source="gmail", tags=["retro", "planning"],
             folder="_ingested"),
        node(ids[4], SMALL_TITLES[4], source="manual"),
        node(ids[5], SMALL_TITLES[5], source="manual", tags=["planning"]),
        node(ids[6], SMALL_TITLES[6], source="manual"),
    ]
    edges = [
        {"src": ids[0], "dst": ids[2], "kind": "wiki"},
        {"src": ids[0], "dst": ids[4], "kind": "wiki"},
        {"src": ids[5], "dst": ids[0], "kind": "embed"},
        _derived(ids[0], ids[1], "shared_thread", 1.0, {}),
        _derived(ids[0], ids[3], "same_day_participant", 0.7, {"day_delta": 0}),
        _derived(ids[0], ids[5], "shared_participant", 0.4, {"shared_count": 3}),
    ]
    return payload(nodes, edges)


def _derived(a: str, b: str, rule: str, weight: float,
             evidence: dict[str, Any] | None) -> dict[str, Any]:
    src, dst = (a, b) if a < b else (b, a)
    edge: dict[str, Any] = {"src": src, "dst": dst, "kind": "derived", "rule": rule,
                            "weight": weight}
    if evidence is not None:
        edge["evidence"] = evidence
    return edge


def wide_hub_graph() -> dict[str, Any]:
    """Phone design probe with a wide hub and more than eight long relations."""
    nodes = [node(ROOT_ID, "W" * 34 + " Atlas")]
    edges = []
    for i in range(1, 13):
        nodes.append(node(nid(i), f"Synthetic meeting note {i:04d} with a deliberately long title"))
        edges.append(_derived(ROOT_ID, nid(i), "shared_participant", 0.4, {"shared_count": 3}))
    return payload(nodes, edges)


def local_graph(depth: int = 1) -> dict[str, Any]:
    """A rooted payload: the root at distance 0, twelve neighbours at 1."""
    nodes = [node(ROOT_ID, "Planning Sync", distance=0)]
    edges = []
    for i in range(1, 13):
        nodes.append(node(nid(100 + i), f"Neighbour {i:02d}", distance=1))
        edges.append({"src": ROOT_ID, "dst": nid(100 + i), "kind": "wiki"})
    if depth > 1:
        nodes.append(node(nid(200), "Far Away Note", distance=2))
        edges.append({"src": nid(101), "dst": nid(200), "kind": "wiki"})
    return payload(nodes, edges, scope="note", root=ROOT_ID, depth=depth)


def big_graph(n_nodes: int, n_edges: int, seed: int = 7) -> dict[str, Any]:
    """A synthetic corpus for the performance floor and the measuring script."""
    rng = random.Random(seed)
    nodes = [node(nid(i), f"Synthetic note {i}", tier="vault" if i % 3 else "ingested",
                  source=["manual", "slack", "gmail", "notion"][i % 4]) for i in range(n_nodes)]
    seen: set[tuple[int, int]] = set()
    edges: list[dict[str, Any]] = []
    while len(edges) < n_edges:
        a = rng.randrange(n_nodes)
        near = min(n_nodes - 1, max(0, a + rng.randint(-40, 40)))
        b = near if rng.random() < 0.8 else rng.randrange(n_nodes)
        if a == b or (a, b) in seen:
            continue
        seen.add((a, b))
        edges.append({"src": nid(a), "dst": nid(b), "kind": "wiki"})
    return payload(nodes, edges)


def clique_graph(
    n_docs: int = 1100, *, derived: Literal["backbone", "all"] = "backbone",
    seed: int = DEFAULT_SEED, n_participants: int = DEFAULT_PARTICIPANTS,
    owner_share: float = DEFAULT_OWNER_SHARE,
) -> dict[str, Any]:
    """The GS-00 clique+tag corpus as the server would ship it (``graph_payload``).

    Built by the real, pure :func:`brain.ui.graph_payload.build_payload` from
    :mod:`tests.graph_clique_fixture`, so the browser tests see exactly the
    backbone (or ``derived="all"``) payload ``GET /api/graph`` would send.
    """
    from datetime import UTC, datetime

    from brain.ui.graph_payload import NodeAttributes, build_payload
    from brain.vault.graph import GraphData, GraphEdge, GraphNode

    corpus = clique_corpus(
        n_docs=n_docs, n_participants=n_participants, owner_share=owner_share, seed=seed,
    )
    when = datetime(2026, 11, 2, tzinfo=UTC)
    attrs = {
        doc_id: NodeAttributes(vault_path=f"meetings/{doc_id}.md", source="manual", tags=tags,
                               date=when, content_type="note", sensitivity="normal")
        for doc_id, tags in zip(corpus.ids, corpus.tags, strict=True)
    }
    graph = GraphData(
        nodes=[GraphNode(document_id=i, title=t, kind="vault")
               for i, t in zip(corpus.ids, corpus.titles, strict=True)],
        edges=[GraphEdge(a, b, "wiki", "[[x]]", None) for a, b in corpus.wiki]
        + [GraphEdge(a, b, "derived", "", None, "shared_participant", 0.4, {"shared_count": c})
           for a, b, c in corpus.r2],
    )
    return build_payload(graph, attrs, root=None, depth=None, corpus_linked=True,
                         derived_built=True, serve_confidential_bodies=True,
                         derived=derived)


NOTE_PAYLOAD: dict[str, Any] = {
    "id": ROOT_ID, "title": "Planning Sync", "tier": "vault", "content_type": "note",
    "draft": False, "tags": [], "source_kind": "manual", "vault_path": VAULT_PATH,
    "ingested_at": None, "editable": True, "movable": True,
    "body": "# Planning Sync\n", "body_hash": "sha256:x",
    "html": "<p>Synthetic prose.</p>", "headings": [],
}

TREE: dict[str, Any] = {
    "count": 1, "name": "", "path": "", "empty_hint": "Nothing here yet.", "children": [],
    "notes": [{"id": ROOT_ID, "title": "Planning Sync", "path": VAULT_PATH, "draft": False,
               "tier": "vault", "date": "2026-01-04"}],
}

BASE_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": [],
                    "serve_confidential_bodies": True, "serve_confidential_titles": False},
    "/api/tree": TREE,
    "/api/facets": {"sources": [{"value": "manual", "count": 1}], "content_types": [], "tags": []},
    "/api/search": {"results": [], "total_documents": 0, "session_id": "s-synthetic"},
}


class Api:
    """Per-page stub table. Values are a JSON body or a ``(status, body)`` pair."""

    def __init__(self, graph: Any = None, local: Any = None) -> None:
        self.stubs: dict[str, Any] = dict(BASE_STUBS)
        self.stubs["/api/graph"] = small_graph() if graph is None else graph
        self.local = local if local is not None else local_graph
        self.requests: list[str] = []

    def route(self, route: Any) -> None:
        url = route.request.url
        path_q = "/" + url.split("://", 1)[1].split("/", 1)[1]
        self.requests.append(path_q)
        path, _, query = path_q.partition("?")
        status, body = 404, {"error": {"code": "not_found", "message": "no stub"}}
        if path.endswith("/graph") and path.startswith("/api/notes/"):
            if "depth=" in query:
                depth = int(query.split("depth=")[1].split("&")[0])
                found = self.local(depth) if callable(self.local) else self.local
                status, body = found if isinstance(found, tuple) else (200, found)
        elif path.startswith("/api/notes/") and path.count("/") == 3:
            status, body = 200, NOTE_PAYLOAD
        elif path in self.stubs:
            # GS-00: "/api/graph?derived=all" may have its own stub.
            variant = f"{path}?derived=all" if "derived=all" in query.split("&") else path
            found = self.stubs.get(variant, self.stubs[path])
            status, body = found if isinstance(found, tuple) else (200, found)
        route.fulfill(status=status, body=json.dumps(body) if not isinstance(body, str) else body,
                      content_type="application/json")


READY = "() => { const c = document.querySelector('#tab-graph .graph-canvas');" \
        " return c && c.dataset.state === 'ready'; }"
DEBUG = "async () => (await import('/static/js/graph_tab.js')).currentView().debug()"


def open_tab(page: Any) -> None:
    page.click('.tab[data-tab="graph"]')
    page.wait_for_function(READY, timeout=30_000)


def debug(page: Any) -> dict[str, Any]:
    result: dict[str, Any] = page.evaluate(DEBUG)
    return result


def node_at(page: Any, node_id: str) -> tuple[float, float]:
    """The page coordinates of a node's centre."""
    info = debug(page)
    box = page.eval_on_selector("#tab-graph .graph-canvas",
                                "c => { const r = c.getBoundingClientRect(); return [r.x, r.y]; }")
    (found,) = [n for n in info["nodes"] if n["id"] == node_id]
    return box[0] + found["x"], box[1] + found["y"]
