"""`/api/jobs` — list, poll and cancel jobs (Ingest spec §4.3, §4.4, §6).

Pending jobs stay in memory. Completed disclosures require a current read.
Cancel is the one mutation, and like
every ingest mutation it is refused off loopback (D8).
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..ingest.outcome import IngestOutcome
from ._http import context_of, json_body, ok
from .ask_service import ASK_KIND
from .errors import UiBadRequest, UiConflict, UiNotFound
from .ingest_service import FILE_KIND, INBOX_KIND, PASTE_KIND, require_ingest, require_jobs
from .job_policy import Receipt, current, duplicates, observations, receipt_ids, replay
from .jobs import JobRegistry, JobSnapshot, JobUnknown, NotCancellable

if TYPE_CHECKING:  # pragma: no cover — typing only
    from .context import UiContext


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


#: The result keys that name a document, withheld by the lens below. The id is
#: one of them: ``GET /api/notes/<id>`` opens the note, title and body included.
#: So is an upload's ``original_filename`` (RM-13): a filename is often more
#: revealing than a title (Ingest spec §7.5).
_NAMING_KEYS = ("title", "vault_path", "document_id", "original_filename")


def _thaw(value: Any) -> Any:
    """A JSON-ready copy of a frozen result (``jobs.freeze`` reversed)."""
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def lensed_result(
    result: Mapping[str, Any] | None, *, serve_confidential_titles: bool
) -> dict[str, Any] | None:
    """The result as this server may show it: the confidential-titles lens.

    A job id is NOT a capability: ``GET /api/jobs`` lists every retained id, and
    a dedup skip can land on an existing confidential document the paste did not
    name. So unless ``serve_confidential_titles`` is on (the gate the tree and the
    recent rail use), a result that names a document has every key in
    :data:`_NAMING_KEYS` withheld (``None``, with
    ``title_withheld: true``) unless it says the document is ``normal``. That is
    fail-closed: a result naming a document with no ``sensitivity`` at all is
    withheld too. Applied on every path that returns a snapshot. The cost: a
    confidential paste gets no "open in Notes" link while the flag is off, the
    same as the tree.
    """
    if result is None:
        return None
    payload: dict[str, Any] = _thaw(result)
    names_a_document = any(payload.get(key) is not None for key in _NAMING_KEYS)
    withhold = (
        not serve_confidential_titles
        and names_a_document
        and payload.get("sensitivity") != "normal"
    )
    if withhold:
        for key in _NAMING_KEYS:
            if key in payload:
                payload[key] = None
    payload["title_withheld"] = withhold
    if "possible_duplicates" in payload:
        payload["possible_duplicates"] = _lensed_duplicates(
            payload["possible_duplicates"],
            serve_confidential_titles=serve_confidential_titles,
            parent_withheld=withhold,
        )
    return payload


#: What a withheld near-duplicate loses (RM-19): everything that names it.
_DUPLICATE_NAMING_KEYS = ("document_id", "title", "vault_path")


def _lensed_duplicates(
    value: Any, *, serve_confidential_titles: bool, parent_withheld: bool
) -> list[dict[str, Any]]:
    """The ``possible_duplicates`` list, each entry lensed (RM-19 plan, R5).

    :func:`lensed_result` reads top-level keys only, and this list names its documents one level
    down. An entry is withheld unless titles are served or it says it is ``normal``; a missing
    level and a non-mapping entry are withheld (fail-closed), and a value that is not a list
    becomes ``[]``. When the job's own document is withheld, every entry is: a named near-copy
    of a withheld document discloses what that document says.
    """
    if not isinstance(value, list):
        return []
    entries = []
    for raw in value:
        entry: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
        withhold = parent_withheld or (
            not serve_confidential_titles and entry.get("sensitivity") != "normal"
        )
        if withhold:
            entry.update(dict.fromkeys(_DUPLICATE_NAMING_KEYS))
        entry["withheld"] = withhold
        entries.append(entry)
    return entries


#: What a withheld citation loses: everything that names or quotes its document.
_CITATION_NAMING_KEYS = ("document_id", "title", "snippet")


def lens_ask_result(
    result: Mapping[str, Any] | None, *, serve_confidential_bodies: bool
) -> dict[str, Any] | None:
    """An ask result as this server may show it: each CITATION lensed (RM-18a).

    :func:`lensed_result` reads top-level keys only, and an ask names its documents
    one level down, in ``citations``. Unless the server serves confidential bodies,
    a citation whose ``sensitivity`` is not ``normal`` (a missing one included:
    fail-closed) has :data:`_CITATION_NAMING_KEYS` withheld and ``withheld: true``;
    if any is, ``answer`` and ``sub_queries`` are withheld too, since both can
    paraphrase it. Keyed on the BODIES flag, not the titles one: an ask is a
    requested surface, listed only anonymously and read only by its id (A7, A10,
    UI-03; plan doc D1).
    With bodies withheld, retrieval already excluded confidential documents, so
    this is the second, fail-closed layer. It cannot be the only one: the answer
    can paraphrase a retrieved document it does not cite, which no citation lens
    sees. The guarantee rests on ``exclude_confidential`` at retrieval (layer 1).
    """
    if result is None:
        return None
    payload: dict[str, Any] = _thaw(result)
    citations: list[dict[str, Any]] = payload.get("citations") or []
    for citation in citations:
        withhold = (
            not serve_confidential_bodies and citation.get("sensitivity") != "normal"
        )
        if withhold:
            for key in _CITATION_NAMING_KEYS:
                citation[key] = None
        citation["withheld"] = withhold
    any_withheld = any(c["withheld"] for c in citations)
    if any_withheld:
        payload["answer"] = None
        payload["sub_queries"] = None
    payload["title_withheld"] = any_withheld
    return payload


#: The one wire state that is not a :data:`~brain.ui.jobs.JobState` (UI-04).
CANCELLING = "cancelling"


def wire_state(snap: JobSnapshot) -> str:
    """The ``state`` a client sees: ``cancelling`` while an accepted cancel winds down.

    Derived HERE ONLY: the registry's state machine is unchanged, and its job is
    still ``running`` until the runner reaches its next checkpoint. Not terminal:
    the job ends ``cancelled``, or ``succeeded`` with a ``cancel_too_late`` event.
    """
    if snap.state == "running" and snap.cancel_requested:
        return CANCELLING
    return snap.state


def snapshot_payload(
    snap: JobSnapshot,
    *,
    serve_confidential_titles: bool,
    serve_confidential_bodies: bool = False,
    listing: bool = False,
) -> dict[str, Any]:
    """The wire shape of a :class:`JobSnapshot`, with the result lensed.

    ``listing`` drops the event log and the result: the list reports which jobs
    exist, their state, and what an ingest named, in one shape for every kind
    (:func:`_listed`). A client reads a result by id, and that result passes the
    confidential-titles lens (:func:`lensed_result`) like every other. Pinned by
    ``tests/test_ui_confidential_titles_gate.py``, which discovers both GET routes.
    ``state`` is :func:`wire_state`.
    """
    payload: dict[str, Any] = {
        "id": snap.id,
        "kind": snap.kind,
        "state": wire_state(snap),
        "cancellable": snap.cancellable,
        "cancel_requested": snap.cancel_requested,
        "created_at": _iso(snap.created_at),
        "started_at": _iso(snap.started_at),
        "finished_at": _iso(snap.finished_at),
        "error": (
            {"code": snap.error.code, "message": snap.error.message}
            if snap.error is not None
            else None
        ),
    }
    if listing:
        return _listed(payload, snap, serve_confidential_titles=serve_confidential_titles)
    if snap.kind == ASK_KIND:
        # Fail-closed default: a caller that does not say bodies are served gets
        # every non-normal citation withheld.
        payload["result"] = lens_ask_result(
            snap.result, serve_confidential_bodies=serve_confidential_bodies
        )
    else:
        payload["result"] = lensed_result(
            snap.result, serve_confidential_titles=serve_confidential_titles
        )
    payload["events"] = [
        {
            "seq": e.seq,
            "at": e.at.isoformat(),
            "phase": e.phase,
            "done": e.done,
            "total": e.total,
            "code": e.code,
        }
        for e in snap.events
    ]
    return payload


#: What a listed entry adds to the snapshot's own keys (UI-03): what an ingest named.
_LISTED_NAMING_KEYS = ("title", "document_id")


def _listed(
    payload: dict[str, Any], snap: JobSnapshot, *, serve_confidential_titles: bool
) -> dict[str, Any]:
    """One ``GET /api/jobs`` entry: the same keys for every kind (UI-03).

    An ingest entry takes ``title``, ``document_id`` and ``title_withheld`` from its
    result through :func:`lensed_result`, so the list withholds exactly what
    ``GET /api/jobs/{id}`` withholds. An ASK entry is anonymous (A10): ``id`` is
    null and it names nothing, so an ask's result stays readable only by the id
    its submitter holds; its state, times and fixed error are what the list shows.
    """
    named = dict.fromkeys(_LISTED_NAMING_KEYS)
    if snap.kind == ASK_KIND:
        return {**payload, "id": None, **named, "title_withheld": False}
    lensed = lensed_result(snap.result, serve_confidential_titles=serve_confidential_titles)
    if lensed is None:  # no result yet: nothing named, nothing withheld
        return {**payload, **named, "title_withheld": False}
    named = {key: lensed.get(key) for key in _LISTED_NAMING_KEYS}
    return {**payload, **named, "title_withheld": lensed["title_withheld"]}


def _unknown() -> UiNotFound:
    return UiNotFound(
        "no such job; its outcome is unknown. Re-submitting is safe "
        "(identical content is a no-op)",
        code="job_unknown",
    )


#: ``after`` is a seq number; 18 digits is far past any real one, and the bound
#: keeps ``int()`` away from CPython's 4300-digit conversion limit (a 500).
_MAX_AFTER_DIGITS = 18


def _after(request: Request) -> int:
    raw = request.query_params.get("after", "0")
    # isascii(): str.isdigit() is true for "²", which int() rejects.
    if not (raw.isascii() and raw.isdigit() and len(raw) <= _MAX_AFTER_DIGITS):
        raise UiBadRequest("after must be a non-negative integer", code="invalid_after")
    return int(raw)


async def list_jobs(request: Request) -> JSONResponse:
    """Every retained job, newest first, without its event log or result (UI-03).

    Bounded by the registry's own retention (50 finished jobs, an hour; an ask ten
    minutes). Asks are listed as ANONYMOUS entries (A10): ``id`` null, nothing
    named, so a client still reads an ask only by the id it submitted.
    """
    ctx = context_of(request)
    jobs = require_jobs(ctx)
    entries = await run_in_threadpool(_list, ctx, jobs)
    return ok({"jobs": entries})


def _list(ctx: UiContext, jobs: JobRegistry) -> list[dict[str, Any]]:
    recent = jobs.list_recent()
    requested = {
        snap.id: receipt_ids(snap, listing=True) for snap in recent if snap.kind != ASK_KIND
    }
    documents = {key for ids in requested.values() for key in ids}
    levels = current(ctx, documents)
    observed = jobs.observe_many(observations(documents, levels))
    entries = []
    for snap in recent:
        if snap.id not in observed:
            continue
        row = snapshot_payload(
            snap, serve_confidential_titles=ctx.serve_confidential_titles, listing=True,
        )
        if snap.kind != ASK_KIND and snap.result:
            policy = Receipt(levels or {}, observed[snap.id], ctx.serve_confidential_titles)
            if not policy.allowed(snap.result):
                row.update(title=None, document_id=None, title_withheld=True)
        entries.append(row)
    return entries


async def get_job(request: Request) -> JSONResponse:
    """One job, with only the events whose ``seq > after``."""
    ctx = context_of(request)
    jobs = require_jobs(ctx)
    after = _after(request)
    try:
        snap = jobs.get(request.path_params["job_id"], after=after)
    except JobUnknown as exc:
        raise _unknown() from exc
    scoped = request.query_params.getlist("include_confidential") == ["1"]
    return ok(await job_payload(ctx, snap, scoped=scoped))


async def cancel_job(request: Request) -> JSONResponse:
    """200 when cancelled or already terminal; 202 while a running job winds down.

    The status follows the INTERNAL state (``running``); the body's ``state`` is
    the wire one, so a 202 reads ``cancelling`` (UI-04).
    """
    ctx = context_of(request)
    jobs, _runtime = require_ingest(ctx)
    await json_body(request)  # the middleware requires a JSON body; `{}` is expected
    try:
        snap = jobs.cancel(request.path_params["job_id"])
    except JobUnknown as exc:
        raise _unknown() from exc
    except NotCancellable as exc:
        raise UiConflict(
            "writing has started; the job will finish", code="not_cancellable"
        ) from exc
    return ok(await job_payload(ctx, snap), status=202 if snap.state == "running" else 200)


async def job_payload(
    ctx: UiContext, snap: JobSnapshot, *, scoped: bool = False,
) -> dict[str, Any]:
    """All submit, cancellation and detail responses pass this boundary."""
    payload = snapshot_payload(
        snap, serve_confidential_titles=ctx.serve_confidential_titles,
        serve_confidential_bodies=ctx.serve_confidential_bodies,
    )
    if snap.result is not None:
        try:
            await run_in_threadpool(_authorize, ctx, snap, payload, scoped)
        except JobUnknown as exc:
            raise _unknown() from exc
    return payload


def _authorize(ctx: UiContext, snap: JobSnapshot, payload: dict[str, Any], scoped: bool) -> None:
    jobs = require_jobs(ctx)
    if snap.kind == ASK_KIND:
        if not replay(ctx, jobs, snap):
            payload["result"] = dict(
                answer=None, sub_queries=None, citations=[], title_withheld=True,
            )
        return

    assert snap.result is not None
    requested = receipt_ids(snap, listing=False)
    levels = current(ctx, requested)
    seen = jobs.observe(snap.id, observations(requested, levels))
    policy = Receipt(levels or {}, seen, ctx.serve_confidential_titles)
    result = payload["result"]
    hidden = not policy.allowed(snap.result)
    if hidden:
        result.update({k: None for k in _NAMING_KEYS if k in result})
        result["title_withheld"] = True
        if "secret_findings" in result:
            result["secret_findings"] = []
    if "possible_duplicates" in result:
        entries = result["possible_duplicates"][:len(duplicates(snap.result))]
        for entry in entries:
            if hidden or not policy.allowed(entry):
                entry.update(dict.fromkeys(_DUPLICATE_NAMING_KEYS))
                entry["withheld"] = True
        result["possible_duplicates"] = entries
    if (
        hidden and scoped and ctx.private_search_available
        and snap.kind in (FILE_KIND, INBOX_KIND, PASTE_KIND)
        and snap.state == "succeeded" and policy.opaque(snap.result)
        and snap.result.get("outcome") in (
            IngestOutcome.INGESTED, IngestOutcome.UPDATED,
            IngestOutcome.SKIPPED, IngestOutcome.MIRROR_REPAIRED,
        )
    ):
        result["document_id"] = snap.result.get("document_id")
        result["sensitivity"] = "confidential"
