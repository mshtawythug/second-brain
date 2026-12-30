"""Read published action items without synthesis."""

from __future__ import annotations

import time
from typing import Any

import psycopg
from mcp.types import INTERNAL_ERROR, INVALID_PARAMS

from ..action_lookup import find_actions, validate_options
from ..ask_deadline import AskTimedOut, Deadline
from ..mcp_compat import MCPServerProtocol
from ..mcp_limits import PayloadCeilingExceeded, check_ceiling
from ._context import ContextSlot, ToolContext

_CONTEXT = ContextSlot(__name__)


def brain_todo(
    include_closed: bool = False,
    since_days: int | None = None,
    limit: int = 20,
    include_suggestions: bool = False,
) -> dict[str, Any]:
    """List published manual and Krisp checklist items, newest notes first. Read-only.

    Open tasks by default. Set include_closed for completed tasks too. since_days
    (1–36500) filters by ingestion time. limit is 1–50 subject to the server row cap.
    Only published, normal-sensitivity notes qualify. Each item links to its action
    note by document_id and includes document_title, ingested_at, state and text.
    include_suggestions adds a separate suggestions list of meeting bullets
    with unknown completion from Action Items sections, state "unknown". Each list has
    its own limit. Checklist text takes precedence over repeated suggestions.
    incomplete means more results may exist, a note was skipped or text was clipped.
    """
    ctx = _CONTEXT.get()
    state = ctx.get_state()
    try:
        validate_options(include_closed, since_days, limit, include_suggestions)
        check_ceiling(limit, ceiling=state.cfg.mcp_rows_max_limit, param="limit")
    except (ValueError, PayloadCeilingExceeded) as exc:
        raise ctx.error(INVALID_PARAMS, str(exc)) from None
    checkpoint = None
    if state.call_timeout_s is not None:
        checkpoint = Deadline(time.monotonic, state.call_timeout_s).check
    try:
        with ctx.connection(state) as conn:
            rows, incomplete = find_actions(
                conn,
                include_closed=include_closed,
                since_days=since_days,
                limit=limit,
                checkpoint=checkpoint,
                include_suggestions=include_suggestions,
            )
    except AskTimedOut:
        raise ctx.error(INTERNAL_ERROR, "brain_todo passed this server's call deadline") from None
    except psycopg.Error as exc:
        raise ctx.wrap_db_error(exc) from exc
    items = [
        {
            "document_id": row.document_id,
            "document_title": row.document_title,
            "ingested_at": row.ingested_at.isoformat() if row.ingested_at else None,
            "state": row.state,
            "text": row.text,
        }
        for row in rows
    ]
    result: dict[str, Any] = {
        "items": [item for item in items if item["state"] != "unknown"],
        "incomplete": incomplete,
    }
    if include_suggestions:
        result["suggestions"] = [item for item in items if item["state"] == "unknown"]
    return result


def register(app: MCPServerProtocol, ctx: ToolContext) -> None:
    """Register the read-only tool on the current server."""
    _CONTEXT.bind(ctx)
    app.tool()(brain_todo)
