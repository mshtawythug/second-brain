"""`GET /api/health`, `/api/status`, `/api/facets`, `/api/watcher`."""
from __future__ import annotations

import psycopg
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..queries import summary_counts
from . import queries as ui_queries
from ._http import context_of, db_guard, ok
from .demo_marker import is_demo_database
from .ingest_service import unavailable_reason
from .schemas import SOURCE_NONE, VALID_SOURCE_KINDS


async def health(request: Request) -> JSONResponse:
    """Liveness. Touches no database, so it answers even when Postgres is down.

    That is the point: the shell uses it to tell "the server died" apart from
    "the database died", which are different problems with different fixes.
    """
    ctx = context_of(request)
    return ok(
        {
            "status": "ok",
            "read_only": ctx.read_only,
            "vault": str(ctx.cfg.vault_path),
            "logging_enabled": ctx.logging_enabled,
            "serve_confidential_bodies": ctx.serve_confidential_bodies,
            # Both gates, because they now differ. ``bodies`` answers "may
            # this session read a confidential note it opened"; ``titles``
            # answers "may an unprompted rail name one". Reporting only the
            # first would let a client conclude the wrong thing about the tree.
            "serve_confidential_titles": ctx.serve_confidential_titles,
            "private_search_available": ctx.private_search_available,
            # T18. The owner's own address, so the email-thread rail can offer
            # "only my replies". `None` when BRAIN_USER_EMAIL is unset, and the
            # client treats that as "no filter available" rather than as a
            # filter matching nothing.
            #
            # HERE RATHER THAN ON THE NOTE PAYLOAD, and that is the whole point
            # of the feature: this endpoint is answered PER REQUEST, so changing
            # BRAIN_USER_EMAIL takes effect on the next page load. (The retired
            # Quartz wiki baked the same value in at build time and needed a full
            # rebuild to change it.) Putting it on the note payload instead would
            # repeat one constant on every note fetch for no gain.
            #
            # Not a disclosure: this is the operator's own address, returned to
            # the operator, on a surface that already reports the vault path.
            "user_email": ctx.cfg.user_email,
            # The shell greys the Ingest tab from this without a second request;
            # `GET /api/ingest/config` carries the reason.
            "ingest_enabled": unavailable_reason(ctx) is None,
            "notices": list(ctx.notices),
            # PRM-D1: true only when this server's database is the `brain demo`
            # sandbox, so the screenshot script can refuse real data. A boolean,
            # never the URL (demo_marker.py).
            "demo": is_demo_database(ctx.cfg.database_url),
        }
    )


async def watcher(request: Request) -> JSONResponse:
    """Whether the vault-sync watcher is running (A9): ``{"state": <enum>}``.

    ONE ENUM AND NOTHING ELSE, by requirement. The answer comes from a ``ps``
    snapshot holding every command line on the machine, and the watcher's own
    names the vault path; a body that echoed any of it would turn a status line
    into a process listing for whoever holds the token. The state strings are
    ``brain.doctor_watcher.WATCHER_STATES``.

    No database, like :func:`health`: a dead Postgres must not take this line
    down. The probe may fork ``ps``, so it runs off the event loop; its TTL
    cache bounds how often (spec §3.1).
    """
    ctx = context_of(request)
    return ok({"state": await run_in_threadpool(ctx.watcher_probe.state)})


async def status(request: Request) -> JSONResponse:
    """Corpus counts, via the single-CTE ``queries.summary_counts``."""
    ctx = context_of(request)
    try:
        with ctx.connect() as conn:
            counts = summary_counts(conn)
    except psycopg.Error as exc:
        raise db_guard(exc) from exc

    return ok(
        {
            "documents": counts.documents,
            "chunks": counts.chunks,
            "sources": counts.sources,
            "last_ingest": (
                counts.last_ingest.isoformat() if counts.last_ingest else None
            ),
            "by_kind": [list(pair) for pair in counts.by_kind],
        }
    )


def _source_values(
    buckets: list[dict[str, object]], *, sourceless: int
) -> list[dict[str, object]]:
    """The Source dropdown's values: the four real kinds plus ``none`` (T7).

    ``none`` selects documents with no ``sources`` row at all. Without it those
    documents are unreachable from this filter in **every** setting, because
    ``d.source_id IN (SELECT id FROM sources WHERE kind=%s)`` is false for a
    NULL ``source_id`` whatever ``kind`` is.

    ITS COUNT IS NOW A REAL NUMBER. It shipped ``null`` because no statement in
    ``ui/queries.py`` — the only module in this package allowed to contain SQL
    — could produce it, and ``queries.source_kind_buckets`` structurally cannot:
    it starts ``FROM sources``, so a source-less document is unreachable there,
    not merely uncounted. That reasoning was sound about
    ``source_kind_buckets`` and wrong about the package: the fix was to add the
    one statement, which :func:`brain.ui.queries.sourceless_document_count` now
    is. ``null`` was the honest answer only while the number was unobtainable.

    The count is corpus-wide, matching the ``sources.kind`` counts it sits
    beside — one differently-scoped number in a row of comparable ones is the
    same defect in a smaller font.
    """
    return [*buckets, {"value": SOURCE_NONE, "count": sourceless}]


async def facets(request: Request) -> JSONResponse:
    """Corpus-wide values for the three dropdowns.

    These are the *unfiltered* vocabularies used to populate the controls before
    a query runs. Once a search has run, F5's ``compute_facets`` supplies
    match-scoped counts on the search response itself, and the Tag picker
    refills from those (``static/js/filters.js``, U2-08), so its counts describe
    the results. The Source and Type pickers keep these corpus vocabularies. (This
    said "the UI prefers those" before any UI code read them; PR-P made the Tag
    half of it true and narrowed the sentence to what is.)

    GATED ON ``serve_confidential_titles``, because this IS a listing surface.
    The spec's Appendix B-18 concluded it was not — "``ui/routes_meta.py:32``
    reports the flag to the client but gates no listing, so it is not a fifth"
    — which is true of :func:`health`, at that line, and was read as clearing
    the module. This route, three functions down, served tag NAMES with COUNTS
    from an ungated query. ``main.js``'s ``boot()`` fetches it with no user
    action and the dropdown renders ``name (count)``, so a tag carried only by
    confidential documents was published, with its volume, on first paint —
    beside ``/api/tags``, which hid exactly those tags on the same screen. B-18
    has been corrected.

    ONLY THE TAG VOCABULARY IS GATED, and the other two are a judgement, not an
    oversight. ``sources`` and ``content_types`` draw from fixed vocabularies
    (``VALID_SOURCE_KINDS``; the ``content_type`` values the ingest pipeline
    assigns), so no value in either is text a user wrote — nothing there is a
    NAME the way a tag is. Their counts still move with the confidential corpus,
    which is a volume signal over a small closed alphabet. Recorded as the known
    narrower residue rather than fixed here, because widening the change to
    counts-over-fixed-vocabularies is a different ruling from the one the
    finding makes, and it belongs to whoever makes it deliberately.
    """
    ctx = context_of(request)
    strict = not ctx.serve_confidential_titles
    try:
        with ctx.connect() as conn:
            sources = _source_values(
                ui_queries.source_kind_buckets(conn, known=VALID_SOURCE_KINDS),
                sourceless=ui_queries.sourceless_document_count(conn),
            )
            content_types = ui_queries.content_type_buckets(conn)
            tags = ui_queries.tag_counts(
                conn, min_doc_count=1, exclude_confidential=strict
            )
    except psycopg.Error as exc:
        raise db_guard(exc) from exc

    return ok(
        {
            "sources": sources,
            "content_types": content_types,
            # Real counts since T4: ``queries.list_existing_tags`` already
            # computed them and threw them away, so this route shipped
            # ``count: null`` for tags while every other facet carried a number.
            #
            # DELIBERATE INCONSISTENCY, recorded so nobody "fixes" it blind:
            # ``tag_counts`` still counts drafts and ``people/`` pages, which
            # T4's ``documents_for_tag`` excludes. A facet count can therefore
            # legitimately exceed the rows a tag click surfaces. That is correct
            # HERE: ``/api/facets`` annotates *search*, which returns drafts and
            # hub pages, so a browse-filtered count would understate its own
            # result set. The tag INDEX surface needs browse-consistent counts;
            # that is T17's, not this route's.
            #
            # CONFIDENTIAL DOCUMENTS ARE THE EXCEPTION, and they are excluded
            # by ``exclude_confidential=strict`` above. The paragraph over this
            # one is entirely about drafts, and it used to justify a scope that
            # was quietly doing two things — a tag name is content, and this
            # route paints unprompted. Keeping the drafts and dropping the
            # confidential rows is why ``tag_counts`` grew a flag rather than
            # being repointed at ``browseable_tag_counts``: that would have
            # silently decided the drafts question too, the other way.
            #
            # Note the direction of travel: T4 removed a ``count: null`` here,
            # T7 added one back for the ``none`` source value, and the
            # 2026-08-14 ruling removed that one too — see ``_source_values``.
            # No facet on this route ships a null count any more.
            "tags": tags,
        }
    )
