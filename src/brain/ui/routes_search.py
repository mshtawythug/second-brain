"""`GET /api/search` — delegates to the same ``hybrid_search`` the CLI runs.

**Search is never reimplemented here**, and that is the single largest
correctness risk in this feature. Every ranking decision lives inside
``hybrid_search``: RRF at k=60, the per-document chunk cap, the compact-form
tsquery expansion, the empirically-tuned cosine floor, the 180-day recency
half-life, snippet-context expansion, and the FTS-only auto-degrade when the
embedder produces no vectors. All of it is regression-tested and **eval-gated**
— ``brain eval --fail-below`` exits 3 on an nDCG@5 / MRR / Recall@20 regression,
enforced in CI. A parallel SQL path in the UI would be invisible to that gate
and would drift silently.

**An embed failure falls back to text-only matching** (roadmap ticket RM-03),
through :func:`brain.search_fallback.search_with_fts_fallback`, the helper
``brain search`` and MCP ``brain_search`` already use. The route used to answer
``503 embedding_unavailable`` and show nothing; it now returns the text-only
results with ``fallback`` and ``fallback_code`` (``transient`` or ``permanent``,
U2-24: no exception name), and the Notes tab shows a plain sentence for the code
above the ledger (``static/js/ledger_status.js``).

**Since RM-09 the route searches through** :func:`brain.search_pipeline.run_search`,
like every other user-facing surface, so a configured ranking stage applies
here too. The response carries no ``stages`` key and, since U2-24, no
``timing_ms`` either: phase timings are a developer aid, kept by ``brain search
--json --meta`` and MCP ``brain_search``, and the Notes tab's meta line shows
only the count. Nor does it carry ``fallback_reason`` or ``fallback_note``,
which name exception classes: the route ships ``fallback`` and a
``fallback_code`` (``"transient"`` or ``"permanent"``) through
:func:`brain.ui.fallback_payload.ui_fallback` (shared with the Agent tab's ask
result), and the browser maps the code to plain copy.

**Snippets are plain text** (U2-05(a), Q16): each hit's snippet goes through
:func:`brain.snippet_text.plain_snippet` before :func:`_redact` runs, so a
withheld snippet is blanked last and stays empty.

**Paging with a flapping embedder.** Every request tries the query embed afresh
(RM-03.D1), so if the embedder comes and goes between two requests, page 1 can
be text-only-ranked and page 2 hybrid-ranked, and a row can repeat or be skipped
across the two pages. Each request has a fresh session (none for locally scoped
searches). The Notes tab displays each page's ``fallback`` value so readers
can see which ranking was used.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Set
from dataclasses import dataclass
from time import perf_counter
from typing import Any

import psycopg
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..errors import PersonAmbiguous, PersonNotFound
from ..facets import compute_facets
from ..format_search import search_meta_json
from ..search import SearchDiagnostics, build_tsquery
from ..search_pipeline import run_search
from ..search_predicate import build_predicate
from ..sensitivity import CONFIDENTIAL, DEFAULT_SENSITIVITY
from ..snippet_text import plain_snippet
from . import telemetry
from ._http import context_of, db_guard, ok
from .errors import UiBadRequest
from .fallback_payload import ui_fallback
from .queries import stored_sensitivity
from .schemas import parse_search_params, ranking_payload, search_result_payload

logger = logging.getLogger(__name__)

#: The 400 text for an ambiguous person filter. It names no candidate (see ``search``).
PERSON_AMBIGUOUS_MESSAGE = (
    "the person filter matches more than one person; use a more specific name"
)


async def search(request: Request) -> JSONResponse:
    """Run one hybrid search and return results and facets (no phase timing, U2-24)."""
    ctx = context_of(request)
    spec = parse_search_params(request.query_params)
    diagnostics = SearchDiagnostics()

    # THE MATCH-MEMBERSHIP ORACLE.
    #
    # Redacting a confidential document's snippet is not sufficient on its own.
    # If the row still appears, an attacker who can reach this server can
    # reconstruct the withheld body a word at a time simply by issuing queries
    # and watching which ones make it appear — membership in a result set is
    # itself derived from the content. Snippet redaction hides the passage;
    # only excluding the row closes the oracle.
    #
    # Omission preserves the existing server policy. A client can narrow it on
    # any bind, but can widen it only when this server offers private search.
    # Duplicate and malformed parameters never opt in.
    values = request.query_params.getlist("include_confidential")
    scoped = ctx.private_search_available and bool(values)
    private = scoped and values == ["1"]
    # Hiding results replays the same query. Neither scope should persist its
    # text or attach an opened document to the interaction log via a session.
    session_id = None if scoped else uuid.uuid4()
    session_key = str(session_id) if session_id is not None else None
    hide = bool(values) and values != ["1"]
    allowed = private or (
        ctx.serve_confidential_titles and ctx.serve_confidential_bodies and not hide
    )
    sensitivity_filter = None if allowed else DEFAULT_SENSITIVITY

    started = perf_counter()
    try:
        with ctx.connect() as conn:
            # ``query`` and ``limit`` come out of the filter kwargs and are
            # passed by keyword: the helper names ``query`` itself, so leaving
            # it in the splat would pass it twice. ``limit`` is ``fetch_limit``
            # on both attempts, so a fallback neither changes the page size nor
            # over-fetches twice (RM-03 criterion 5); ``run_search`` deepens it
            # only for a stage that asks to see more, and truncates back (RM-09).
            filters = spec.filter_kwargs()
            query = filters.pop("query")
            fetch_limit = filters.pop("limit")
            searched = run_search(
                ctx.search_fn,
                conn,
                embedder=ctx.embedder,
                query=query,
                limit=fetch_limit,
                session_id=session_key,
                diagnostics=diagnostics,
                total_count=True,
                sensitivity=sensitivity_filter,
                # Config-sourced tuning, passed exactly as the CLI and MCP do.
                # Reading them from cfg rather than hardcoding defaults is what
                # keeps the UI's ranking identical to `brain search`.
                vector_sim_floor=ctx.cfg.vector_sim_floor,
                recency_halflife_days=ctx.cfg.recency_halflife_days,
                snippet_context_tokens=ctx.cfg.snippet_context_tokens,
                snippet_max_chars=ctx.cfg.snippet_max_chars,
                **filters,
            )
            # The second layer screens the WHOLE over-fetch, before paging, so
            # ``ranked_documents`` and the paging offsets count only rows that
            # can ship (PR #146 security audit); see ``_second_layer``.
            if private or hide:
                screened = _screen_local(conn, searched.results, private=private)
            else:
                screened = _second_layer(ctx, conn, searched.results)
            # Paging (T6). ``filter_kwargs`` asked for ``offset + limit`` rows;
            # everything from here down works on the PAGE, never on the
            # over-fetch, so ``returned`` matches the response body.
            page = spec.page_of(screened.rows)
            facets = _facets_for(conn, spec, sensitivity=sensitivity_filter)
            if not scoped:
                telemetry.record_ui_search(
                    conn,
                    enabled=ctx.logging_enabled,
                    query=spec.query,
                    result_count=len(page),
                    session_id=session_id,
                    fts_count=diagnostics.fts_count,
                    duration_ms=int((perf_counter() - started) * 1000),
                )
    # No ``except EmbedError``: ``run_search``'s fallback catches it and
    # retries text-only, so the old ``503 embedding_unavailable`` branch here
    # could no longer be reached and was deleted (RM-03).
    except PersonNotFound as exc:
        raise UiBadRequest(str(exc), code="person_unresolved") from exc
    except PersonAmbiguous as exc:
        # Never the exception's text: it lists up to five candidate names read from the
        # whole people directory, with no titles or bodies lens, and this server shows a
        # 400's message to whoever can reach it (PR-P security review). The candidates are
        # the only part that could name someone only confidential notes mention, so the
        # message is fixed. ``filter_kwargs`` carries no person today, so this is
        # defence in depth for a future person filter, like ``_second_layer``.
        # Such a filter must also resolve with ``public_only`` while titles are withheld:
        # success versus this 400 would otherwise still tell a namesake apart.
        raise UiBadRequest(PERSON_AMBIGUOUS_MESSAGE, code="person_unresolved") from exc
    except psycopg.Error as exc:
        raise db_guard(exc) from exc

    # U2-24: the shared meta projection minus its phase timings, which stay a
    # CLI and MCP aid; a configured stage's time is not added either.
    meta = _ui_meta(search_meta_json(diagnostics, returned=len(page), facets=facets))
    # After a detected bypass the search's own totals counted the screened-out
    # rows, so they are reported as unknown (null), never as numbers.
    total_documents = None if screened.bypassed else diagnostics.total_documents
    if screened.bypassed:
        meta = {**meta, "total_documents": None, "fts_count": None}
    return ok(
        {
            "session_id": session_key,
            "query": spec.query,
            # Echoed so the ledger can build the next request without having to
            # remember what it asked for. ``total_documents`` (inside ``meta``)
            # is the lexical match total and is what tells a client whether a
            # next page can exist at all.
            "offset": spec.offset,
            "limit": spec.limit,
            # WHY THIS PAGE ENDED (#27). ``total_documents`` alone cannot say:
            # both ranking legs bound their candidate pools at
            # ``CANDIDATE_LIMIT`` regardless of the caller's ``limit``, so a
            # query matching 544 documents still ranks at most
            # ``2 * CANDIDATE_LIMIT`` of them and every page past that is empty
            # — indistinguishable, until this key, from having read them all.
            #
            # Computed over ``results`` (the whole over-fetch) and NOT over
            # ``page``. ``page`` is a slice, so its length is a fact about the
            # caller's offset; the ranked set's length is the fact about the
            # ranker, and it is the ranker's ceiling being reported.
            "ranking": ranking_payload(
                ranked=len(screened.rows),
                fetch_limit=spec.fetch_limit,
                total_documents=total_documents,
            ),
            **meta,
            # Always present, ``null`` unless the query embed failed and the
            # search ran text-only. Two keys, not the CLI's four (U2-24).
            **ui_fallback(searched.fallback),
            "results": [
                _redact(
                    _plain(search_result_payload(r), ctx.cfg.snippet_max_chars),
                    screened.redacted,
                    screened.confidential,
                )
                for r in page
            ],
        }
    )


def _ui_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """``meta`` without ``timing_ms`` (U2-24): no phase timing reaches the browser."""
    return {key: value for key, value in meta.items() if key != "timing_ms"}


def _plain(payload: dict[str, Any], max_chars: int) -> dict[str, Any]:
    """``payload`` with its snippet as one line of plain text (U2-05(a), Q16).

    Runs BEFORE :func:`_redact`, so redaction is the last word on a snippet: a
    withheld hit's snippet ships empty whatever this pass made of it (spec §3,
    PR-P). Returns a new dict; ``payload`` is not changed.
    """
    snippet = payload.get("snippet")
    if not snippet:
        return payload
    text, _cut = plain_snippet(snippet, max_chars)
    return {**payload, "snippet": text}


@dataclass(frozen=True)
class _Screened:
    """What :func:`_second_layer` lets through."""

    #: The ranked rows that may ship, in rank order; paging slices these.
    rows: list[Any]
    #: Ids among ``rows`` whose snippets :func:`_redact` blanks.
    redacted: frozenset[str]
    #: A confidential row reached this layer: the sensitivity filter was
    #: bypassed, so the search's own totals counted it.
    bypassed: bool
    confidential: frozenset[str] = frozenset()


def _screen_local(
    conn: psycopg.Connection[Any], results: list[Any], *, private: bool,
) -> _Screened:
    """Verify the whole over-fetch and mark private hits before slicing.

    A deleted or unclassified document must not surface as an ordinary hit.
    If the level changed during search, discard any now-ineligible row and
    suppress the stale totals just as the listing policy does.
    """
    levels = stored_sensitivity(conn, [r.document_id for r in results])
    marked = frozenset(
        key for key, level in levels.items() if private and level == CONFIDENTIAL
    )
    rows = [
        r for r in results
        if levels.get(r.document_id) == DEFAULT_SENSITIVITY or r.document_id in marked
    ]
    return _Screened(rows, frozenset(), len(rows) != len(results), marked)


def _second_layer(
    ctx: Any, conn: psycopg.Connection[Any], results: list[Any]
) -> _Screened:
    """Screen the WHOLE ranked over-fetch, before paging.

    DEFENCE IN DEPTH, covering BOTH lenses, not only the body one. With the
    route's sensitivity filter in place it changes nothing. If that filter is
    bypassed (a bug, logged as a class-only warning):

    - titles hidden (``serve_confidential_titles`` false): a confidential row
      is DROPPED. Redacting and keeping it would still name the document,
      which is the property the titles lens protects;
    - titles shown, bodies withheld: the row stays and its snippet is blanked;
    - both shown: nothing to do.

    It runs over the over-fetch, not the page, so ``ranked_documents`` and the
    paging offsets count only rows that can ship. On a detected bypass the
    route reports ``total_documents`` and ``fts_count`` as null: the search
    computed them with the confidential rows in, and null is their documented
    "unknown". No non-null count then differs from what a filtered search
    would report.

    THE RESIDUE, deferred (PR #146 security audit; spec section 3): null is not
    0, so after a bypass a titles-off search still reveals one bit, whether a
    confidential document matched. Closing it needs the counts recomputed
    outside the bypassed ``search_fn``.
    """
    confidential = _confidential_hits(ctx, conn, results)
    if not confidential:
        return _Screened(rows=results, redacted=frozenset(), bypassed=False)
    # Class only: no query text, no titles, no ids (log-privacy rules).
    logger.warning(
        "ui search: confidential rows reached the second layer; "
        "the sensitivity filter was bypassed"
    )
    if ctx.serve_confidential_titles:
        return _Screened(rows=results, redacted=frozenset(confidential), bypassed=True)
    kept = [r for r in results if r.document_id not in confidential]
    return _Screened(rows=kept, redacted=frozenset(), bypassed=True)


def _confidential_hits(
    ctx: Any, conn: psycopg.Connection[Any], results: list[Any]
) -> set[str]:
    """Ids in ``results`` that are confidential, when either lens withholds them.

    DEFENCE IN DEPTH ONLY. Since UI-01 the route's sensitivity filter drops
    every confidential row unless the server may both name it and serve its
    body, so a confidential row it would have to redact reaches this function
    only if that filter was bypassed. Empty when both flags are on, so a server
    that serves both pays nothing.
    """
    if ctx.serve_confidential_bodies and ctx.serve_confidential_titles:
        return set()
    from . import queries as ui_queries

    return ui_queries.confidential_document_ids(
        conn, [r.document_id for r in results]
    )


def _redact(
    payload: dict[str, Any], redacted: Set[str], confidential: Set[str] = frozenset(),
) -> dict[str, Any]:
    """Blank a confidential hit's snippet: the second layer, not the first.

    DEFENCE IN DEPTH ONLY. The route excludes a confidential row unless the
    server may both name it and serve its body (UI-01), so with that filter in
    place no row this function would redact ever reaches it. It exists for the
    case where the filter is bypassed AND titles may be shown (with titles
    hidden, :func:`_second_layer` drops the row instead): a search snippet is
    body text by another
    name — it is lifted straight out of ``chunks`` — so withholding a body while
    returning its matching snippet would defeat the whole control.

    ``summary`` is dropped for the same reason, and the drop is a **no-op
    today**: :func:`brain.ui.schemas.search_result_payload` projects seven keys
    and ``summary`` is not among them. It is here because
    ``SearchResult.summary`` — new in the agentic-token-reduction wave — is
    LLM-generated *from the body* and now rides on every result, confidential
    ones included, and because brief mode makes the summary the *cheap*
    projection, so adding it to the UI payload is the natural next edit. Without
    this line that edit would ship a condensed body under a ``withheld: True``
    flag, with the whole suite green. ``pop`` rather than blanking: the key's
    absence matches how ``brain_show`` withholds a summary
    (:mod:`brain.mcp_server`, the F6 confidential branch), so a client sees one
    vocabulary.
    """
    if payload["id"] in confidential:
        payload["sensitivity"] = CONFIDENTIAL
    if payload["id"] not in redacted:
        return payload
    payload["snippet"] = ""
    payload.pop("summary", None)
    payload["withheld"] = True
    return payload


def _facets_for(
    conn: psycopg.Connection[Any], spec: Any, *, sensitivity: str | None
) -> Any:
    """Match-scoped facet counts, sharing the search's own predicate.

    ``compute_facets`` is handed the **same** predicate shape the ranked legs
    used, so the buckets can never describe a different match set than the
    results they annotate. Facets are best-effort: a failure here degrades the
    dropdowns to uncounted values rather than failing the search that produced
    real results.
    """
    try:
        predicate = build_predicate(
            source_kind=spec.source_kind,
            # T7. Omitting this would let ``?source=none`` annotate its results
            # with counts computed over a DIFFERENT match set — the one thing
            # this function's whole existence is supposed to make impossible.
            source_missing=spec.source_missing,
            tag=spec.tag,
            content_type=spec.content_type,
            after=spec.after,
            before=spec.before,
            # Same sensitivity filter as the ranked legs. A facet count that
            # includes documents the results exclude would report the exact
            # number of confidential matches — the oracle by another route.
            sensitivity=sensitivity,
        )
        return compute_facets(
            conn, predicate=predicate, tsquery=build_tsquery(conn, spec.query)
        )
    except psycopg.Error:
        return None
