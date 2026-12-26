"""A published daily-brief page is never one end of a possible-duplicate pair (BF-02).

Consecutive brief pages (``daily/<YYYY>/<date>-brief.md``) share most of their text, so once the
vault sync ingests them, ``brain dedup scan`` paired them and inflated the brief's "Possible
duplicates (N)" line. A scan now finds a brief page no partner and never offers it as a
candidate; every read hides a pair with a brief page at either end, so rows recorded earlier are
skipped, not purged. All bodies are synthetic.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest

from brain import chat, near_dup, near_dup_store
from brain.brief_publish import build_brief
from brain.config import Config
from brain.errors import OllamaUnavailable
from tests.near_dup_fakes import body, insert_doc, near_copy, pairs

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://brain:brain@localhost:5434/second_brain_test",
)
ON_DATE = date(2026, 6, 9)
PAGE_A = "daily/2026/2026-06-07-brief.md"
PAGE_B = "daily/2026/2026-06-08-brief.md"


def _page(conn: psycopg.Connection[Any], text: str, vault_path: str) -> str:
    return insert_doc(conn, text, title=f"Brain Brief · {vault_path[11:21]}", vault_path=vault_path)


def _two_pages(conn: psycopg.Connection[Any]) -> tuple[str, str]:
    text = body(400, 5)
    return _page(conn, text, PAGE_A), _page(conn, near_copy(text), PAGE_B)


def _record(conn: psycopg.Connection[Any], x: str, y: str, status: str = "open") -> None:
    """A pair as a scan before BF-02 would have left it."""
    doc_a, doc_b = near_dup.ordered_pair(x, y)
    conn.execute(
        "INSERT INTO near_duplicates (doc_a, doc_b, similarity, status) VALUES (%s, %s, 0.9, %s)",
        (doc_a, doc_b, status),
    )


# --- scan -------------------------------------------------------------------------------------


def test_two_brief_pages_are_never_paired(test_db: psycopg.Connection[Any]) -> None:
    _two_pages(test_db)

    first = near_dup_store.scan(test_db)
    second = near_dup_store.scan(test_db)

    assert pairs(test_db) == []
    assert first.examined == 2 and first.pairs_new == 0
    assert second.examined == 0  # signed, so not revisited


@pytest.mark.parametrize("page_first", [True, False])
def test_a_brief_page_and_a_copy_of_it_elsewhere_are_never_paired(
    test_db: psycopg.Connection[Any], page_first: bool
) -> None:
    """Either scan order: the page is neither the document refreshed nor the candidate."""
    text = body(400, 6)
    if page_first:
        _page(test_db, text, PAGE_A)
        insert_doc(test_db, near_copy(text), title="Ordinary note")
    else:
        insert_doc(test_db, near_copy(text), title="Ordinary note")
        _page(test_db, text, PAGE_A)

    near_dup_store.scan(test_db)

    assert pairs(test_db) == []


def test_notes_that_only_look_like_briefs_still_pair(test_db: psycopg.Connection[Any]) -> None:
    """``brain daily``'s own note and a brief-named note outside daily/ are ordinary notes."""
    text = body(400, 8)
    daily = insert_doc(test_db, text, vault_path="daily/2026/2026-06-08.md")
    other = insert_doc(test_db, near_copy(text), vault_path="notes/2026-06-08-brief.md")

    near_dup_store.scan(test_db)

    assert pairs(test_db) == [(*near_dup.ordered_pair(daily, other), "open")]


def test_refreshing_a_brief_page_drops_its_open_pair_and_keeps_labelled_ones(
    test_db: psycopg.Connection[Any],
) -> None:
    """The note is signed and verifies against the page, so only the refresh guard drops it."""
    text = body(400, 9)
    note = insert_doc(test_db, near_copy(text), title="Ordinary note")
    near_dup_store.scan(test_db)
    page_a = _page(test_db, text, PAGE_A)
    other = insert_doc(test_db, body(400, 13), title="Other note")
    _record(test_db, page_a, note, "open")
    _record(test_db, page_a, other, "confirmed")

    with test_db.transaction():
        result = near_dup_store.refresh_document(test_db, page_a)

    assert result is not None and result.pairs_new == 0 and result.pairs_dropped == 1
    assert pairs(test_db) == [(*near_dup.ordered_pair(page_a, other), "confirmed")]


# --- reads: rows recorded before the rule are skipped, never deleted ---------------------------


@pytest.fixture
def recorded(test_db: psycopg.Connection[Any]) -> dict[str, str]:
    """An open page/page pair, an open page/note pair, a confirmed page/note pair, a real pair."""
    page_a, page_b = _two_pages(test_db)
    note = insert_doc(test_db, body(400, 10), title="Note with a page partner")
    kept = insert_doc(test_db, body(400, 11), title="Other note")
    text = body(400, 12)
    real_a = insert_doc(test_db, text, title="Real first")
    real_b = insert_doc(test_db, near_copy(text), title="Real second")
    # Everything signed and the real pair found, so no read below refreshes anything; then the
    # brief-page rows an older scan would have left.
    near_dup_store.scan(test_db)
    assert pairs(test_db) == [(*near_dup.ordered_pair(real_a, real_b), "open")]
    _record(test_db, page_a, page_b)
    _record(test_db, page_b, note)
    _record(test_db, page_a, kept, "confirmed")
    return {"page_a": page_a, "note": note, "kept": kept, "real_a": real_a, "real_b": real_b}


@pytest.mark.parametrize("gated", [False, True])
def test_count_open_skips_pairs_with_a_brief_page_end(
    test_db: psycopg.Connection[Any], recorded: dict[str, str], gated: bool
) -> None:
    count = near_dup_store.count_open(test_db, exclude_confidential=gated)

    assert count == 1
    assert len(pairs(test_db)) == 4  # nothing deleted


@pytest.mark.parametrize("gated", [False, True])
@pytest.mark.parametrize("status", ["open", "confirmed"])
def test_list_pairs_skips_pairs_with_a_brief_page_end(
    test_db: psycopg.Connection[Any], recorded: dict[str, str], gated: bool, status: str
) -> None:
    rows = near_dup_store.list_pairs(test_db, status=status, exclude_confidential=gated)

    expected = (
        [{recorded["real_a"], recorded["real_b"]}] if status == "open" else []
    )
    assert [{r.doc_a.document_id, r.doc_b.document_id} for r in rows] == expected


def test_check_document_names_no_brief_page_partner(
    test_db: psycopg.Connection[Any], recorded: dict[str, str]
) -> None:
    from_note = near_dup_store.check_document(test_db, recorded["note"])
    from_kept = near_dup_store.check_document(test_db, recorded["kept"])
    from_page = near_dup_store.check_document(test_db, recorded["page_a"])
    from_real = near_dup_store.check_document(test_db, recorded["real_a"])

    assert from_note == [] and from_kept == [] and from_page == []
    assert [ref.document_id for ref in from_real] == [recorded["real_b"]]


# --- the brief --------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: object, **_k: object) -> dict[str, object]:
        raise OllamaUnavailable("down")

    monkeypatch.setattr(chat, "chat_json", _boom)


def test_the_brief_counts_no_pair_of_brief_pages(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    page_a, page_b = _two_pages(test_db)
    _record(test_db, page_a, page_b)  # recorded before the rule, never rescanned since
    insert_doc(test_db, "open memo body", title="Open memo")
    cfg = Config(
        database_url=TEST_DATABASE_URL, vault_path=tmp_path, brief_since_hours=24,
        brief_todo_since_days=7, brief_capture_limit=20, brief_pin_limit=10,
        graph_enabled=False,
    )

    data, written = build_brief(
        cfg, on_date=ON_DATE, since_hours=24, todo_since_days=7, enrich=False, wiki=True
    )

    assert data.possible_duplicates == 0
    assert written is not None
    assert "Possible duplicates" not in written.read_text(encoding="utf-8")
