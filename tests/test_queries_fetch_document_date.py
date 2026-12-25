"""PR-M (U2-11): ``fetch_document``'s row carries ``doc_date``.

``doc_date`` is the generated ``coalesce(sent_at, ingested_at)`` column
(migration 021), the date the discovery rows rank and show. A separate module
because ``tests/test_queries.py`` is over 800 lines. Synthetic data only.
"""
from __future__ import annotations

import datetime
from collections.abc import Callable
from typing import Any

import psycopg

from brain.queries import DocumentRow, fetch_document

EVENT = datetime.datetime(2026, 7, 4, 9, 30, tzinfo=datetime.UTC)


def _fetch(conn: psycopg.Connection[Any], doc_id: str) -> DocumentRow:
    row = fetch_document(conn, doc_id)
    assert row is not None
    return row


def test_doc_date_is_the_event_time_when_there_is_one(
    test_db: psycopg.Connection[Any], seed_doc: Callable[..., str]
) -> None:
    doc_id = seed_doc(title="Synthetic Meeting", content="event body")
    test_db.execute("UPDATE documents SET sent_at = %s WHERE id = %s", (EVENT, doc_id))

    row = _fetch(test_db, doc_id)

    assert row.doc_date == EVENT
    assert row.ingested_at != EVENT


def test_doc_date_falls_back_to_ingested_at(
    test_db: psycopg.Connection[Any], seed_doc: Callable[..., str]
) -> None:
    doc_id = seed_doc(title="Synthetic Note", content="plain body")

    row = _fetch(test_db, doc_id)

    assert row.doc_date is not None
    assert row.doc_date == row.ingested_at


def test_doc_date_defaults_to_unset_on_other_projections() -> None:
    row = DocumentRow("d1", "Synthetic", "note", [], None, None)

    assert row.doc_date is None
