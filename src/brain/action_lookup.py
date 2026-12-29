"""Bounded action-item reads for the Agent and MCP, always limited to published notes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import psycopg

from .todo import TodoRow, parse_action_items

MAX_DOCUMENTS = 256
MAX_BODY_BYTES = 32 * 1024
MAX_TITLE = 200
MAX_TEXT = 500
MAX_ITEMS = 50
MAX_DAYS = 36500

# Never return a partial body to the parser. Use one extra row to detect scan exhaustion.
_ACTIONS = """
    SELECT d.id::text, left(d.title, %s), d.ingested_at,
           CASE WHEN octet_length(d.content) <= %s THEN d.content END
    FROM documents d JOIN sources s ON s.id = d.source_id
    WHERE s.kind = 'krisp' AND d.content_type = 'krisp_action_items'
      AND d.sensitivity = 'normal' AND NOT d.draft
      AND (%s::int IS NULL OR d.ingested_at >= now() - %s::int * interval '1 day')
    ORDER BY d.ingested_at DESC, d.id
    LIMIT %s
"""


def validate_options(include_closed: bool, since_days: int | None, limit: int) -> None:
    """Reject malformed inputs before opening an MCP connection or issuing SQL."""
    if not isinstance(include_closed, bool):
        raise ValueError("include_closed must be a boolean")
    if type(limit) is not int or not 1 <= limit <= MAX_ITEMS:
        raise ValueError(f"limit must be between 1 and {MAX_ITEMS}")
    if since_days is not None and (type(since_days) is not int or not 1 <= since_days <= MAX_DAYS):
        raise ValueError(f"since_days must be between 1 and {MAX_DAYS}")


def _clip(value: str, size: int) -> str:
    return value if len(value) <= size else value[: size - 1] + "…"


def find_actions(
    conn: psycopg.Connection[Any],
    *,
    include_closed: bool = False,
    since_days: int | None = None,
    limit: int = 20,
    checkpoint: Callable[[], None] | None = None,
) -> tuple[list[TodoRow], bool]:
    """Return newest ingested tasks first, flagging any skipped or clipped content."""
    validate_options(include_closed, since_days, limit)
    rows: list[TodoRow] = []
    incomplete = False
    if checkpoint:
        checkpoint()
    params = (MAX_TITLE + 1, MAX_BODY_BYTES, since_days, since_days, MAX_DOCUMENTS + 1)
    with conn.cursor() as cursor:
        cursor.execute(_ACTIONS, params)
        for index, (doc_id, title, ingested_at, body) in enumerate(cursor):
            if checkpoint:
                checkpoint()
            if index >= MAX_DOCUMENTS:
                return rows, True
            if body is None:
                incomplete = True
                continue
            # A blank checkbox cannot consume a following line of unrelated text.
            for line in body.splitlines():
                for item in parse_action_items(line.strip()):
                    if item.state == "done" and not include_closed:
                        continue
                    if len(rows) == limit:
                        return rows, True
                    if len(title) > MAX_TITLE or len(item.text) > MAX_TEXT:
                        incomplete = True
                    rows.append(
                        TodoRow(
                            doc_id,
                            _clip(title, MAX_TITLE),
                            ingested_at,
                            item.state,
                            _clip(item.text, MAX_TEXT),
                        )
                    )
    if checkpoint:
        checkpoint()
    return rows, incomplete
