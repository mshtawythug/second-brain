"""Read-only chronological meeting lookup over the Agent's transcript evidence."""
from __future__ import annotations

import re
from datetime import date
from time import monotonic
from typing import Any

import psycopg
from mcp.types import INTERNAL_ERROR, INVALID_PARAMS

from ..ask_deadline import AskTimedOut, Deadline
from ..mcp_compat import MCPServerProtocol
from ..mcp_limits import PayloadCeilingExceeded, check_ceiling
from ..meeting_evidence import INCOMPLETE_DATES, find_meetings
from ..meeting_intent import MeetingQuery
from ..vault.derived_links.participants import normalize_participant
from ._context import ContextSlot, ToolContext

_CONTEXT = ContextSlot(__name__)
_TITLE_CHARS = 300
_PERSON_CHARS = 120
_TOPIC_CHARS = 240


def _date(ctx: ToolContext, value: str | None, name: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ctx.error(INVALID_PARAMS, f"{name} must be a calendar day in YYYY-MM-DD form")


def brain_meetings(
    person: str | None = None,
    topic: str | None = None,
    since: str | None = None,
    until: str | None = None,
    order: str = "latest",
    limit: int = 1,
) -> dict[str, Any]:
    """Find dated, published, non-confidential Krisp transcripts. No chat or embedding.

    Filter by person (speaker label or listed participant, up to 120 characters)
    and/or topic (a phrase in the title or repeated in timed turns, up to 240
    characters). since and until are inclusive YYYY-MM-DD days. Zoned events use UTC.
    Order is latest or earliest, limit 1 to 10 subject to the server row ceiling.
    A verified single result requires a unique winner. Lists do not rank ties.
    Missing dates may yield unverified examples with incomplete=true and a
    warning. Even one example must not be treated as the latest or earliest.

    Returns status (verified, ambiguous participant, or unverified) and meetings
    with document_id, title, date, participant, speaker and truncated. Participant
    is null without a person filter. With a match, speaker distinguishes a spoken
    label from a listed attendee. Truncated flags clipped titles or labels.
    """
    ctx = _CONTEXT.get()
    state = ctx.get_state()
    if type(limit) is not int or limit < 1:
        raise ctx.error(INVALID_PARAMS, "limit must be a positive integer")
    try:
        check_ceiling(limit, ceiling=min(10, state.cfg.mcp_rows_max_limit), param="limit")
    except PayloadCeilingExceeded as exc:
        raise ctx.error(INVALID_PARAMS, str(exc)) from exc
    if order not in ("latest", "earliest"):
        raise ctx.error(INVALID_PARAMS, "order must be latest or earliest")
    for name, text, cap in (("person", person, _PERSON_CHARS), ("topic", topic, _TOPIC_CHARS)):
        if text is not None and (
            not isinstance(text, str) or not text.strip() or len(text) > cap or "\x00" in text
        ):
            raise ctx.error(INVALID_PARAMS, f"{name} must be nonblank and at most {cap} characters")
    if person is not None and not normalize_participant(person):
        raise ctx.error(INVALID_PARAMS, "person must be an identifiable name or email")
    start = _date(ctx, since, "since")
    end = _date(ctx, until, "until")
    if start and end and start > end:
        raise ctx.error(INVALID_PARAMS, "since must be on or before until")
    query = MeetingQuery("list" if limit > 1 else "date", person, topic, order, limit, start, end)

    # The shared selector has a fixed normal-only SQL predicate, even when the
    # transport allows confidential reads elsewhere. No per-call opt-in.
    timeout = state.call_timeout_s
    deadline = Deadline(monotonic, timeout) if timeout is not None else None

    def checkpoint() -> None:
        if deadline:
            deadline.check()

    try:
        checkpoint()
        with ctx.connection(state) as conn:
            status, records = find_meetings(conn, query, checkpoint)
        checkpoint()
    except AskTimedOut:
        raise ctx.error(INTERNAL_ERROR, "brain_meetings exceeded its call deadline") from None
    except psycopg.Error as exc:
        raise ctx.wrap_db_error(exc) from None

    return {
        "status": "unverified" if status == "incomplete" else status,
        **({"incomplete": True, "warning": INCOMPLETE_DATES} if status == "incomplete" else {}),
        "meetings": [
            {
                "document_id": row.document_id,
                "title": row.title[:_TITLE_CHARS],
                "date": row.date_text,
                "participant": row.participant[:_PERSON_CHARS] or None,
                "speaker": row.speaker,
                "truncated": len(row.title) > _TITLE_CHARS or len(row.participant) > _PERSON_CHARS,
            }
            for row in records
        ],
    }


def register(app: MCPServerProtocol, ctx: ToolContext) -> None:
    _CONTEXT.bind(ctx)
    app.tool()(brain_meetings)
