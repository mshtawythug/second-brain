"""`GET /api/graph` and `GET /api/notes/{id}/graph` — the link graph, whole or rooted.

**U2-02 §2.3.** ``GET /api/graph`` serves the whole gated corpus to the Graph
tab; the rooted route serves the same wire shape (:mod:`brain.ui.graph_payload`)
around one note at ``?depth=1..3``, depth 1 when ``depth`` is absent, to the
Graph tab's Local mode and the rail's "Graph view" card (``js/graph_rail.js``).
Both exclude drafts, refuse a draft root (403 ``graph_draft``), take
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

``?derived=backbone|strong|all`` selects links before drawing caps. Backbone
retains each note's top three R2 links. Strong keeps written, shared-thread
and same-day participant links. Both preserve the direct rooted star.
All requests every gated link. Only capped unrooted All responses carry a
revision for ``GET /api/graph/workbench`` to recheck before scoring.

The payload carries no geometry: the browser lays it out (U2-02 §2.4). Titles
are plain strings — nothing in it is HTML, and the client must render them as
text.

NO GRAPH SURFACE MAY TRIGGER A BUILD (spec §6.5). This module reads the
``links`` / ``derived_links`` tables as they are and imports nothing from
``brain.maintenance`` or ``brain.graph_rag``; an empty corpus is
reported as ``corpus_linked: false`` rather than repaired.

Confidentiality follows ``/links``: gated on ``serve_confidential_titles``.
``graph_data`` withholds a confidential neighbour AND every edge touching it,
and ``truncated_nodes`` / ``truncated_edges`` are counted after that gate, so they
cannot disclose how many neighbours were withheld.
"""
from __future__ import annotations

import asyncio
import re
from contextlib import suppress
from threading import Event
from typing import Any

import psycopg
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..sensitivity import is_confidential
from ..vault.graph import GraphData, graph_data
from . import graph_payload, notes_service, queries_graph
from ._http import context_of, db_guard, ok
from .context import UiContext
from .errors import UiBadRequest, UiForbidden, UiNotFound, UiUnavailable, wrap_db_error
from .workbench import WorkbenchQuery, parse_query

#: ``?depth`` on the rooted route: one ASCII digit 1-3. A regex, not ``int()``,
#: which would also accept ``" 2"``, ``"+2"`` and non-ASCII digits.
_DEPTH = re.compile(r"[1-3]")

#: ``depth`` when the request names none: the rail card's and Local mode's default.
DEFAULT_DEPTH = 1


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
    raise UiBadRequest("derived must be backbone, strong or all", code="invalid_derived")


def _depth_of(request: Request) -> int:
    """:data:`DEFAULT_DEPTH` when ``depth`` is absent; else 1..3 or a typed 400."""
    raw = request.query_params.get("depth")
    if raw is None:
        return DEFAULT_DEPTH
    if not _DEPTH.fullmatch(raw):
        raise UiBadRequest("depth must be 1, 2 or 3", code="invalid_depth")
    return int(raw)


async def all_graph(request: Request) -> JSONResponse:
    """The whole gated corpus: every published document of both tiers, orphans too.

    Never a 403: a confidential or draft document is simply absent (G7, G8), and
    every count is taken after those gates.
    """
    return await run_in_threadpool(_read_global, context_of(request), _derived_of(request))


async def workbench_graph(request: Request) -> JSONResponse:
    """Recompute a ranking from the current authorized snapshot."""
    query = parse_query(request.query_params)
    stop = Event()

    async def monitor() -> None:
        while not await request.is_disconnected():
            await asyncio.sleep(0.05)
        stop.set()

    watcher = asyncio.create_task(monitor())
    try:
        return await run_in_threadpool(_read_global, context_of(request), "all", query, stop)
    finally:
        stop.set()
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher


def _check_cancelled(stop: Event | None) -> None:
    if stop is not None and stop.is_set():
        raise UiUnavailable("Analysis cancelled", code="workbench_cancelled")


def _read_global(
    ctx: UiContext,
    derived: graph_payload.DerivedMode,
    query: WorkbenchQuery | None = None,
    stop: Event | None = None,
) -> JSONResponse:
    strict = not ctx.serve_confidential_titles
    _check_cancelled(stop)
    try:
        with ctx.connect() as conn, queries_graph.graph_snapshot(conn):
            if query is not None:
                queries_graph.limit_workbench_read(conn)
            _check_cancelled(stop)
            graph = graph_data(
                conn,
                include_ingested=True,
                include_derived=True,
                exclude_drafts=True,
                exclude_confidential=strict,
            )
            payload = _new_shape(
                conn, ctx, graph, root=None, depth=None, strict=strict, derived=derived,
                query=query, stop=stop,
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
    query: WorkbenchQuery | None = None,
    stop: Event | None = None,
) -> dict[str, Any]:
    def checkpoint() -> None:
        _check_cancelled(stop)

    checkpoint()
    attributes = queries_graph.graph_node_attributes(
        conn, [n.document_id for n in graph.nodes], exclude_confidential=strict
    )
    checkpoint()
    corpus_linked, derived_built = queries_graph.corpus_flags(
        conn, exclude_confidential=strict
    )
    checkpoint()
    return graph_payload.build_payload(
        graph,
        attributes,
        root=root,
        depth=depth,
        corpus_linked=corpus_linked,
        derived_built=derived_built,
        serve_confidential_bodies=ctx.serve_confidential_bodies,
        serve_confidential_titles=ctx.serve_confidential_titles,
        derived=derived, workbench_query=query, checkpoint=checkpoint,
    )


async def note_graph(request: Request) -> JSONResponse:
    """The graph around one note, by id prefix or full UUID.

    ``?depth=1..3`` (absent is 1) bounds the traversal; the shape is the Graph
    tab's (:func:`brain.ui.graph_payload.build_payload`).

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
    this exact gate (``graphRefusedHere`` in ``static/js/graph_rail.js``, reading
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
    naming nothing, never a root-less payload. It reuses
    :func:`brain.sensitivity.is_confidential`, the predicate
    ``notes_service.read_note`` decides ``withheld`` with.
    """
    ctx = context_of(request)
    strict = not ctx.serve_confidential_titles
    depth = _depth_of(request)
    derived = _derived_of(request)
    prefix = request.path_params["id_prefix"]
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
                depth=depth,
                include_ingested=True,
                include_derived=True,
                exclude_drafts=True,
                exclude_confidential=strict,
            )
            payload = _new_shape(
                conn, ctx, graph, root=document_id, depth=depth, strict=strict,
                derived=derived,
            )
    except psycopg.Error as exc:
        raise db_guard(exc) from exc
    except queries_graph.GraphSnapshotError as exc:
        # Not a psycopg.Error, so db_guard would miss it: the same typed 503.
        raise wrap_db_error(exc) from exc

    if all(node["id"] != document_id for node in payload["nodes"]):
        raise UiNotFound("no such document", code="note_not_found")
    return ok(payload)
