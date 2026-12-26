"""`GET /api/graph` and `GET /api/notes/{id}/graph` — the link graph, whole or rooted.

**PR-S (U2-02 §2.3).** ``GET /api/graph`` serves the whole gated corpus to the
Graph tab; ``?depth=1..3`` on the rooted route serves the new wire shape
(:mod:`brain.ui.graph_payload`). Without ``depth`` the rooted route still serves
the ring's ``x/y/r`` shape below for ``js/graph.js`` until PR-U retires it. Both
shapes exclude drafts, refuse a draft root (403 ``graph_draft``), take
``corpus_linked`` from :func:`brain.ui.queries_graph.corpus_flags`, and run every
read in one :func:`brain.ui.queries_graph.graph_snapshot`.

A **separate, lazy** fetch for the same reason as ``/links``: the note payload
is already the heaviest response in the UI, and most opens never look at the
graph panel. The client fetches this after the note has painted.

Thin by construction, like every other ``routes_*`` module: resolve →
:func:`brain.vault.graph.graph_data` → serialize. **No SQL** — ``brain.ui.queries``
and ``brain.ui.queries_graph`` are the only UI modules allowed to hold any; the
reads these routes need beyond ``graph_data`` (``root_state``, ``corpus_flags``,
``graph_node_attributes``) live in ``queries_graph``.

``?derived=backbone|all`` (GS-00) picks the derived-edge set of the new shape:
``backbone`` (the default) thins R2 to each node's top 3 and keeps a rooted
payload's every root edge; ``all`` ships every edge. Any other value is a typed
400 ``invalid_derived``, on either route and either shape; the ring's legacy
shape validates it and ignores it.

The new shape (``/api/graph``, ``?depth=``) carries no geometry: the Graph tab
lays it out in the browser (U2-02 §2.4). Only the ring's legacy shape still gets
server-side ``x/y/r`` from :func:`brain.ui.graph_layout.layout` (ruling R2),
until PR-U retires it. Titles are plain strings — nothing in either payload is
HTML, and the client must render them as text.

NO GRAPH SURFACE MAY TRIGGER A BUILD (spec §6.5). This module reads the
``links`` / ``derived_links`` tables as they are and imports nothing from
``brain.maintenance`` or ``brain.graph_rag``; an empty corpus is
reported as ``corpus_linked: false`` rather than repaired.

Confidentiality follows ``/links``: gated on ``serve_confidential_titles``.
``graph_data`` withholds a confidential neighbour AND every edge touching it,
and ``truncated`` is counted after that gate, so it cannot disclose how many
neighbours were withheld.
"""
from __future__ import annotations

import re
from typing import Any

import psycopg
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..sensitivity import is_confidential
from ..vault.graph import GraphData, graph_data
from . import graph_layout, graph_payload, notes_service, queries_graph
from ._http import context_of, db_guard, ok
from .context import UiContext
from .errors import UiBadRequest, UiForbidden, UiNotFound, wrap_db_error

#: ``?depth`` on the rooted route: one ASCII digit 1-3. A regex, not ``int()``,
#: which would also accept ``" 2"``, ``"+2"`` and non-ASCII digits.
_DEPTH = re.compile(r"[1-3]")

#: Neighbours drawn on the ring (ruling R4); the rest are reported as ``truncated``.
#: Passed explicitly at the call site, but defined once, in ``graph_layout``.
GRAPH_CAP = graph_layout.DEFAULT_CAP


def _payload(
    document_id: str, result: graph_layout.LayoutResult, *, linked: bool
) -> dict[str, Any]:
    """The wire shape. Every node and edge has the same keys."""
    return {
        "id": document_id,
        "width": result.width,
        "height": result.height,
        "nodes": [
            {
                "id": n.id,
                "title": n.title,
                "kind": n.kind,
                "x": n.x,
                "y": n.y,
                "r": n.r,
                "root": n.root,
            }
            for n in result.nodes
        ],
        "edges": [{"src": e.src, "dst": e.dst, "kind": e.kind} for e in result.edges],
        "truncated": result.truncated,
        "corpus_linked": linked,
    }


def _derived_of(request: Request) -> graph_payload.DerivedMode:
    """``?derived=``: absent is the backbone; else one exact allowlisted value or a typed 400.

    A repeated ``derived`` is a 400 too, rather than Starlette's last-value-wins.
    """
    values = request.query_params.getlist("derived")
    if not values:
        return graph_payload.DEFAULT_DERIVED
    raw = values[0] if len(values) == 1 else None
    for mode in graph_payload.DERIVED_MODES:
        if raw == mode:
            return mode
    raise UiBadRequest("derived must be backbone or all", code="invalid_derived")


def _depth_of(request: Request) -> int | None:
    """``None`` when ``depth`` is absent (the ring's shape); else 1..3 or a typed 400."""
    raw = request.query_params.get("depth")
    if raw is None:
        return None
    if not _DEPTH.fullmatch(raw):
        raise UiBadRequest("depth must be 1, 2 or 3", code="invalid_depth")
    return int(raw)


async def all_graph(request: Request) -> JSONResponse:
    """The whole gated corpus: every published document of both tiers, orphans too.

    Never a 403: a confidential or draft document is simply absent (G7, G8), and
    every count is taken after those gates.
    """
    ctx = context_of(request)
    strict = not ctx.serve_confidential_titles
    derived = _derived_of(request)
    try:
        with ctx.connect() as conn, queries_graph.graph_snapshot(conn):
            graph = graph_data(
                conn,
                include_ingested=True,
                include_derived=True,
                exclude_drafts=True,
                exclude_confidential=strict,
            )
            payload = _new_shape(
                conn, ctx, graph, root=None, depth=None, strict=strict, derived=derived
            )
    except psycopg.Error as exc:
        raise db_guard(exc) from exc
    except queries_graph.GraphSnapshotError as exc:
        # Not a psycopg.Error, so db_guard would miss it: the same typed 503.
        raise wrap_db_error(exc) from exc
    return ok(payload)


def _new_shape(
    conn: psycopg.Connection[Any],
    ctx: UiContext,
    graph: GraphData,
    *,
    root: str | None,
    depth: int | None,
    strict: bool,
    derived: graph_payload.DerivedMode,
) -> dict[str, Any]:
    attributes = queries_graph.graph_node_attributes(
        conn, [n.document_id for n in graph.nodes], exclude_confidential=strict
    )
    corpus_linked, derived_built = queries_graph.corpus_flags(
        conn, exclude_confidential=strict
    )
    return graph_payload.build_payload(
        graph,
        attributes,
        root=root,
        depth=depth,
        corpus_linked=corpus_linked,
        derived_built=derived_built,
        serve_confidential_bodies=ctx.serve_confidential_bodies,
        derived=derived,
    )


async def note_graph(request: Request) -> JSONResponse:
    """The graph around one note, by id prefix or full UUID.

    With ``?depth=1..3`` (PR-S) it is the Graph tab's wire shape; without it, the
    ring's ``x/y/r`` shape at depth 1 until PR-U. Both shapes share every gate.

    Fails closed on every axis: an unresolvable prefix is the same typed 400/404
    ``GET /api/notes/{id}`` returns (``notes_service.resolve_id`` owns that
    mapping), a bad ``depth`` is a 400 ``invalid_depth``, a bad ``derived`` a 400
    ``invalid_derived``, and a database failure
    is a 503 that leaks neither SQL nor connection details.

    A CONFIDENTIAL ROOT in a strict session is a typed 403 ``graph_withheld``.
    ``graph_data(exclude_confidential=True)`` withholds the root itself, so
    there is no honest picture to draw. This gate is on the TITLES lens, not
    the bodies lens ``notes_service.read_note`` withholds on, so under the
    default lenses (bodies served, titles not) the note route serves the
    document in full while this route refuses its graph. The client mirrors
    this exact gate (``graphRefusedHere`` in ``static/js/graph.js``, reading
    both lenses off ``/api/health``) and shows a notice instead of asking; the
    two must change together. A direct caller gets neither a root-only payload
    (that would carry the title) nor a 404 (which would contradict
    ``/api/notes`` confirming the id exists).

    A DRAFT ROOT is a typed 403 ``graph_draft`` under either lens (G6): drafts
    are not in the graph until published, and ``graph_data(exclude_drafts=True)``
    would withhold the root itself.

    Both checks read :func:`brain.ui.queries_graph.root_state` (one statement)
    inside the same snapshot as ``graph_data``. A root that is still missing from
    the graph (a race, or a test double) is a typed 404 ``note_not_found``
    naming nothing, not ``layout``'s ``ValueError`` as a bare 500. It reuses
    :func:`brain.sensitivity.is_confidential`, the predicate
    ``notes_service.read_note`` decides ``withheld`` with.
    """
    ctx = context_of(request)
    strict = not ctx.serve_confidential_titles
    depth = _depth_of(request)
    derived = _derived_of(request)
    prefix = request.path_params["id_prefix"]
    payload: dict[str, Any] | None = None
    try:
        with ctx.connect() as conn, queries_graph.graph_snapshot(conn):
            document_id = notes_service.resolve_id(conn, prefix)
            state = queries_graph.root_state(conn, document_id)
            if state is None:
                raise UiNotFound("no such document", code="note_not_found")
            sensitivity, draft = state
            if strict and is_confidential(sensitivity):
                raise UiForbidden(
                    "the graph of a confidential note is not served here",
                    code="graph_withheld",
                )
            if draft:
                raise UiForbidden(
                    "drafts are not in the graph until published", code="graph_draft"
                )
            graph = graph_data(
                conn,
                root=document_id,
                depth=depth or 1,
                include_ingested=True,
                include_derived=True,
                exclude_drafts=True,
                exclude_confidential=strict,
            )
            if depth is not None:
                payload = _new_shape(
                    conn, ctx, graph, root=document_id, depth=depth, strict=strict,
                    derived=derived,
                )
            else:
                corpus_linked, _ = queries_graph.corpus_flags(
                    conn, exclude_confidential=strict
                )
    except psycopg.Error as exc:
        raise db_guard(exc) from exc
    except queries_graph.GraphSnapshotError as exc:
        # Not a psycopg.Error, so db_guard would miss it: the same typed 503.
        raise wrap_db_error(exc) from exc

    if payload is not None:
        if all(node["id"] != document_id for node in payload["nodes"]):
            raise UiNotFound("no such document", code="note_not_found")
        return ok(payload)
    if all(node.document_id != document_id for node in graph.nodes):
        raise UiNotFound("no such document", code="note_not_found")
    result = graph_layout.layout(graph, root=document_id, cap=GRAPH_CAP)
    return ok(_payload(document_id, result, linked=corpus_linked))
