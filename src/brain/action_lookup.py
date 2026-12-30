"""Bounded published checklists and separately requested meeting suggestions."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import psycopg
from markdown_it import MarkdownIt

from .todo import parse_action_items

MAX_DOCUMENTS = 256
MAX_BODY_BYTES = 32 * 1024
MAX_TRANSCRIPT_BYTES = 256 * 1024
MAX_TITLE = 200
MAX_TEXT = 500
MAX_ITEMS = 50
MAX_CLI_ITEMS = 500
MAX_DAYS = 36500

# Run separate bounded scans. A large transcript collection must never crowd
# checklists out, and a truncated Markdown body could lose its closing fence.
_ACTIONS = """
    SELECT d.id::text, left(d.title, %(title)s), d.ingested_at, s.kind,
           CASE WHEN octet_length(d.content) <= %(bytes)s THEN d.content END
    FROM documents d JOIN sources s ON s.id = d.source_id
    WHERE d.sensitivity = 'normal' AND NOT d.draft
      AND (%(source)s::text IS NULL OR s.kind = %(source)s)
      AND (%(days)s::int IS NULL OR d.ingested_at >= now() - %(days)s::int * interval '1 day')
      AND CASE WHEN %(suggestions)s THEN
          s.kind = 'krisp' AND d.content_type = 'transcript'
          AND d.content ~* '(?n)^ {0,3}#{1,6}[[:blank:]]+action[[:blank:]]+items'
      ELSE
          (s.kind = 'krisp' AND d.content_type = 'krisp_action_items')
          OR (s.kind = 'manual' AND d.content_type IN ('markdown','meeting-prep','note')
              AND (position('[ ]' in d.content) > 0 OR position('[x]' in d.content) > 0
                   OR position('[X]' in d.content) > 0))
      END
    ORDER BY d.ingested_at DESC, d.id
    LIMIT %(docs)s
"""
_EXAMPLE = re.compile(r"\b(?:examples?|templates?|samples?)\b", re.I)
_ACTION_HEADING = re.compile(r"action\s+items\s*:?", re.I)
_State = Literal["open", "done", "unknown"]


@dataclass(frozen=True)
class RecordedAction:
    document_id: str
    document_title: str
    ingested_at: datetime | None
    source_kind: str
    state: _State
    text: str


def validate_options(
    include_closed: bool, since_days: int | None, limit: int, include_suggestions: bool = False,
    *, maximum: int = MAX_ITEMS,
) -> None:
    """Reject malformed inputs before opening an MCP connection or issuing SQL."""
    if not isinstance(include_closed, bool):
        raise ValueError("include_closed must be a boolean")
    if not isinstance(include_suggestions, bool):
        raise ValueError("include_suggestions must be a boolean")
    if type(limit) is not int or not 1 <= limit <= maximum:
        raise ValueError(f"limit must be between 1 and {maximum}")
    if since_days is not None and (type(since_days) is not int or not 1 <= since_days <= MAX_DAYS):
        raise ValueError(f"since_days must be between 1 and {MAX_DAYS}")


def _clip(value: str, size: int) -> str:
    return value if len(value) <= size else value[: size - 1] + "…"


def _bullets(parser: MarkdownIt, body: str, suggestions: bool) -> Iterator[tuple[_State, str]]:
    """Read actual Markdown bullet starts, ignoring quoted, code and example content."""
    tokens = parser.parse(body)
    example_depth = 0
    example_list = False
    actions = False
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.level == 0:
            heading = tokens[index + 1].content.strip()
            depth = int(token.tag[1:])
            if example_depth and depth <= example_depth:
                example_depth = 0
            if not example_depth and _EXAMPLE.search(heading):
                example_depth = depth
            actions = bool(_ACTION_HEADING.fullmatch(heading))
            example_list = False
        if token.type != "inline" or example_depth:
            continue
        if token.level == 1 and tokens[index - 1].type == "paragraph_open":
            example_list = bool(_EXAMPLE.search(token.content))
        if example_list or token.level != 3 or index < 3:
            continue
        # Only top-level bullets. A blank checkbox must not consume its continuation.
        if tokens[index - 3].type not in {"bullet_list_open", "list_item_close"}:
            continue
        if tokens[index - 2].type != "list_item_open" or tokens[index - 2].markup not in "-*+":
            continue
        line = token.content.partition("\n")[0].strip()
        if suggestions:
            if actions and line and not re.match(r"^\[[ xX]\]", line):
                yield "unknown", line
        else:
            for item in parse_action_items("- " + line):
                yield item.state, item.text


def find_actions(
    conn: psycopg.Connection[Any],
    *,
    include_closed: bool = False,
    since_days: int | None = None,
    limit: int = 20,
    checkpoint: Callable[[], None] | None = None,
    include_suggestions: bool = False,
    source_kind: str | None = None,
) -> tuple[list[RecordedAction], bool]:
    """Newest checklist wins. Optional suggestions have their own limit and lower priority."""
    validate_options(include_closed, since_days, limit, include_suggestions, maximum=MAX_CLI_ITEMS)
    rows: list[RecordedAction] = []
    incomplete = False
    seen: set[str] = set()
    parser = MarkdownIt("commonmark").disable("inline")
    for suggestions in ([False, True] if include_suggestions else [False]):
        count = 0
        if checkpoint:
            checkpoint()
        params = {
            "title": MAX_TITLE + 1, "days": since_days, "source": source_kind,
            "suggestions": suggestions, "docs": MAX_DOCUMENTS + 1,
            "bytes": MAX_TRANSCRIPT_BYTES if suggestions else MAX_BODY_BYTES,
        }
        with conn.cursor() as cursor:
            # Leaving a psycopg stream early can cancel the entire surrounding
            # transaction. SQL already caps document count and bytes per body.
            cursor.execute(_ACTIONS, params)
            for index, (doc_id, title, when, kind, body) in enumerate(cursor):
                if checkpoint:
                    checkpoint()
                if index >= MAX_DOCUMENTS:
                    incomplete = True
                    break
                if body is None:
                    incomplete = True
                    continue
                if _EXAMPLE.search(title):
                    continue
                for state, text in _bullets(parser, body, suggestions):
                    key = " ".join(text.casefold().split())
                    if key in seen:
                        continue
                    seen.add(key)
                    if state == "done" and not include_closed:
                        continue
                    if count >= limit:
                        incomplete = True
                        if suggestions or not include_suggestions:
                            return rows, True
                        # Finish reading explicit states so a suggestion cannot
                        # repeat an undisplayed open or closed checklist item.
                        continue
                    if len(title) > MAX_TITLE or len(text) > MAX_TEXT:
                        incomplete = True
                    rows.append(RecordedAction(
                        doc_id, _clip(title, MAX_TITLE), when, kind, state, _clip(text, MAX_TEXT)
                    ))
                    count += 1
    if checkpoint:
        checkpoint()
    return rows, incomplete
