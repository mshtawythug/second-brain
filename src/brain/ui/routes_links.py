"""`GET /api/notes/{id}/links` — the link neighbourhood of one note.

Deliberately a **separate, lazy** fetch rather than fields on the note payload.
`GET /api/notes/{id}` already ships up to a quarter-megabyte of body and HTML on
the largest documents in this corpus; a People Hub page carries hundreds of
edges, and folding those into the same response would make every note open pay
for a rail most readers never look at. The marginalia fetches this after the
note has painted, and renders nothing when it fails (spec §3.2).

Thin by construction, like every other ``routes_*`` module: resolve →
:mod:`brain.vault.graph` → serialize. **No SQL** — ``brain.ui.queries``'s
docstring makes it the only module allowed to hold any, and the two reads this
route needs already exist as ``backlinks_for`` / ``outgoing_links_for``.

Titles and ids only. Nothing here carries document content, which is what keeps
"lazy" true over time and keeps a confidential body out of a rail that the note
route itself may have withheld.

AND A TITLE IS NOT NOTHING. The paragraph above was the whole confidentiality
argument here, and it reasoned about *bodies* only: because the payload carries
none, the rail read as safe. It named every document linking to the open note,
confidential ones included, on a rail the reader did not ask for. The route now
gates on ``serve_confidential_titles`` like the other listing surfaces — see
``brain.ui.queries``' tree/discovery pairs for the same ruling, and
``brain.vault.graph`` for the two frozen SQL variants this needs.

Lower-severity than the unprompted rails only because reaching it takes opening
a note; it is the same disclosure once you are there.

ONE ROW PER LINKING DOCUMENT (U2-03). ``links`` is unique on ``(src, dst,
link_text, link_kind)``, so a page linking here as ``[[X]]`` and as
``[[folder/X|alias]]`` (or as a link and an embed, or authored and derived) came
back as two rows and the rail listed it twice. :func:`_dedupe_backlinks` collapses
them HERE, in the route payload, not in ``backlinks_for``: that read's
``fetch_limit`` prefix guarantee serves MCP and the CLI and stays as it is. Each
row now also carries the document's ``vault_path`` (so two documents with one
title can be told apart by folder) and ``draft`` (the badge). Both are
title-tier facts behind the same ``serve_confidential_titles`` gate as the title
itself: a strict session never receives a confidential row at all (PRM-D2).
Drafts linking here were always listed; the flag only says so.
"""
from __future__ import annotations

from typing import Any

import psycopg
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..vault.graph import BacklinkRow, OutgoingLinkRow, backlinks_for, outgoing_links_for
from . import notes_service
from ._http import context_of, db_guard, ok

#: The kind ``backlinks_for`` gives a computed edge; every other kind is authored.
DERIVED_KIND = "derived"


def _backlink_payload(rows: list[BacklinkRow]) -> dict[str, Any]:
    """One "links to me" row for one linking document, from all of its rows.

    The row kept is the first AUTHORED one when any is authored (a link the
    reader wrote outranks one the rules computed), else the first. ``link_texts``
    lists every distinct non-empty text the document links here with, in order;
    ``link_text`` stays the kept row's own. ``rule`` and ``weight`` are populated
    only when the kept row is ``derived``; they are emitted as ``None`` otherwise
    rather than omitted, so every element of the list has the same keys.
    """
    authored = [row for row in rows if row.link_kind != DERIVED_KIND]
    kept = authored[0] if authored else rows[0]
    texts = list(dict.fromkeys(row.link_text for row in rows if row.link_text))
    return {
        "id": kept.src_document_id,
        "title": kept.src_title,
        "kind": kept.src_kind,
        "vault_path": kept.vault_path,
        "draft": kept.draft,
        "link_text": kept.link_text,
        "link_texts": texts,
        "link_kind": kept.link_kind,
        "rule": kept.rule,
        "weight": None if kept.weight is None else float(kept.weight),
    }


def _dedupe_backlinks(rows: list[BacklinkRow]) -> list[dict[str, Any]]:
    """``rows`` collapsed to one payload row per linking document.

    Order is each document's first appearance in ``rows``: ``backlinks_for``
    sorts the authored block by title and appends the derived block, so a
    document both authored and derived keeps its authored position.
    """
    by_document: dict[str, list[BacklinkRow]] = {}
    for row in rows:
        by_document.setdefault(row.src_document_id, []).append(row)
    return [_backlink_payload(group) for group in by_document.values()]


def _outgoing_payload(row: OutgoingLinkRow) -> dict[str, Any]:
    """One "I link to" row. ``id``/``title``/``kind`` are null when unresolved."""
    return {
        "id": row.dst_document_id,
        "title": row.dst_title,
        "kind": row.dst_kind,
        "link_text": row.link_text,
        "link_kind": row.link_kind,
        "resolved": row.resolved,
        "rule": row.rule,
        "weight": None if row.weight is None else float(row.weight),
    }


async def note_links(request: Request) -> JSONResponse:
    """Backlinks and outgoing links for one note, by id prefix or full UUID.

    Fails closed on every axis: an unresolvable prefix is the same typed 400/404
    ``GET /api/notes/{id}`` returns (``notes_service.resolve_id`` owns that
    mapping, so the two routes cannot drift), and a database failure is a 503
    that leaks neither SQL nor connection details.

    ``evidence`` is not projected. It is free-form ``jsonb`` written by the
    derived-link rules and can be arbitrarily large; the rail needs the rule
    name and the weight, and nothing that reads this payload has a use for the
    rest.

    ``strict`` is passed to BOTH reads, and through them to the derived-partner
    query behind each — three statements, one flag. ``counts`` is then taken
    from the filtered, deduplicated lists rather than from a second unfiltered
    read, so it cannot report how many neighbours were withheld, and it always
    equals the number of rows the rail draws.
    """
    ctx = context_of(request)
    strict = not ctx.serve_confidential_titles
    prefix = request.path_params["id_prefix"]
    try:
        with ctx.connect() as conn:
            document_id = notes_service.resolve_id(conn, prefix)
            backlinks = _dedupe_backlinks(
                backlinks_for(conn, document_id, exclude_confidential=strict)
            )
            outgoing = [
                _outgoing_payload(row)
                for row in outgoing_links_for(
                    conn, document_id, exclude_confidential=strict
                )
            ]
    except psycopg.Error as exc:
        raise db_guard(exc) from exc

    return ok(
        {
            "id": document_id,
            "backlinks": backlinks,
            "outgoing": outgoing,
            "counts": {"backlinks": len(backlinks), "outgoing": len(outgoing)},
        }
    )
