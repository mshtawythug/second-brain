"""PR-M server pieces on the discovery reads: generated pages, the newest brief,
``content_type`` and the date-only ``date`` (U2-04, U2-05(b), U2-14).

A separate module from ``test_ui_queries_discovery.py`` (already over 800 lines);
its helpers are reused rather than restated. All fixtures are synthetic
(CLAUDE.md r15).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import psycopg
import pytest

from brain.generated_pages import DAILY_BRIEF_SQL, NOT_GENERATED_PAGE_SQL
from brain.ui import queries as ui_queries
from brain.ui.queries import (
    browseable_tag_counts,
    documents_for_tag,
    newest_brief,
    recent_documents,
)
from tests.test_ui_queries_discovery import _at, _export, _ids, _mark_confidential

#: Each generated-page shape U2-05(b) names, with a synthetic path.
GENERATED_PATHS = (
    "people/synthetic-person.md",
    "people/index.md",
    "index.md",
    "daily/2026/2026-12-09-brief.md",
    "daily/index.md",
    "reviews/2026-W50.md",
)

#: Near misses that ARE authored notes and must stay browseable.
AUTHORED_LOOKALIKES = (
    "archive/reviews/2026-W50.md",
    "reviews/2026-W50-notes.md",
    "daily/2026/2026-12-09.md",  # `brain daily`'s note
    "notes/daily/2026-12-09-brief.md",  # not at the vault root
    "daily/2026-12-09-brief.md",  # no year folder: not the writer's path (brief_page)
    "daily/2026/x/2026-12-09-brief.md",  # nested deeper than the writer writes
    "notes/index.md",
    "notes/people/synthetic-roster.md",
)

_TAG = "generated-shape"


def _seed_paths(
    conn: psycopg.Connection[Any], seed_doc: Callable[..., str], paths: tuple[str, ...]
) -> dict[str, str]:
    """One exported document per path, all carrying :data:`_TAG`.

    The content is keyed on the path: ingest dedups on the content hash, so two
    calls with equal bodies would return one document.
    """
    out: dict[str, str] = {}
    for n, path in enumerate(paths):
        doc_id = seed_doc(title=f"Synthetic Page {path}", content=f"body {path}", tags=[_TAG])
        out[path] = _export(conn, doc_id, path, sent_at=_at(2026, 12, 1 + n))
    return out


@pytest.mark.parametrize("exclude_confidential", [True, False])
def test_generated_pages_are_off_every_discovery_read(
    test_db: psycopg.Connection[Any],
    seed_doc: Callable[..., str],
    exclude_confidential: bool,
) -> None:
    """Strict and permissive both inherit the fragment from the shared base."""
    generated = _seed_paths(test_db, seed_doc, GENERATED_PATHS)
    authored = _seed_paths(test_db, seed_doc, AUTHORED_LOOKALIKES)

    recent = set(_ids(recent_documents(
        test_db, limit=50, exclude_confidential=exclude_confidential)))
    tagged = set(_ids(documents_for_tag(
        test_db, _TAG, exclude_confidential=exclude_confidential)))

    assert set(authored.values()) <= recent
    assert set(authored.values()) <= tagged
    for path, doc_id in generated.items():
        assert doc_id not in recent, path
        assert doc_id not in tagged, path


@pytest.mark.parametrize("exclude_confidential", [True, False])
def test_a_tag_only_generated_pages_carry_leaves_the_browseable_counts(
    test_db: psycopg.Connection[Any],
    seed_doc: Callable[..., str],
    exclude_confidential: bool,
) -> None:
    """The intended side effect U2-05(b) records: ``brief``-only tags vanish."""
    brief = seed_doc(title="Synthetic Brief", content="b", tags=["brief"])
    _export(test_db, brief, "daily/2026/2026-12-09-brief.md")
    review = seed_doc(title="Synthetic Review", content="r", tags=["weekly", "planning"])
    _export(test_db, review, "reviews/2026-W50.md")
    note = seed_doc(title="Synthetic Note", content="n", tags=["planning"])
    _export(test_db, note, "notes/synthetic-note.md")

    counts = {
        bucket["value"]: bucket["count"]
        for bucket in browseable_tag_counts(
            test_db, exclude_confidential=exclude_confidential)
    }

    assert counts.get("planning") == 1
    assert "brief" not in counts
    assert "weekly" not in counts


def test_the_shared_base_composes_the_fragment() -> None:
    """Every discovery variant is built from the one base, so one check covers all."""
    assert NOT_GENERATED_PAGE_SQL in ui_queries._DISCOVERABLE_ANY_SENSITIVITY
    assert ui_queries._DISCOVERABLE.startswith(ui_queries._DISCOVERABLE_ANY_SENSITIVITY)


def test_the_fragments_are_parenthesised_and_doubled() -> None:
    assert NOT_GENERATED_PAGE_SQL.startswith("(")
    assert NOT_GENERATED_PAGE_SQL.endswith(")")
    # Every literal % is doubled: no single % survives in either fragment.
    for fragment in (NOT_GENERATED_PAGE_SQL, DAILY_BRIEF_SQL):
        assert re.search(r"(?<!%)%(?!%)", fragment) is None, fragment
    assert DAILY_BRIEF_SQL in NOT_GENERATED_PAGE_SQL


# ---------------------------------------------------------------------------
# Discovery row shape: content_type and the date-only date
# ---------------------------------------------------------------------------


def test_discovery_rows_carry_content_type_and_a_date_only_date(
    test_db: psycopg.Connection[Any], seed_doc: Callable[..., str]
) -> None:
    doc_id = _export(
        test_db,
        seed_doc(title="Synthetic Meeting", content="m", content_type="transcript"),
        "notes/synthetic-meeting.md",
        sent_at=_at(2026, 7, 4),
    )

    row = recent_documents(test_db, limit=10)[0]

    assert row["id"] == doc_id
    assert row["content_type"] == "transcript"
    assert row["date"] == "2026-07-04"


# ---------------------------------------------------------------------------
# newest_brief
# ---------------------------------------------------------------------------


def _brief(
    conn: psycopg.Connection[Any],
    seed_doc: Callable[..., str],
    day: int,
    *,
    draft: bool = False,
) -> str:
    doc_id = seed_doc(title=f"Brain Brief · 2026-12-{day:02d}", content=f"brief {day}")
    return _export(
        conn, doc_id, f"daily/2026/2026-12-{day:02d}-brief.md",
        draft=draft, sent_at=_at(2026, 12, day),
    )


def test_newest_brief_is_none_without_a_brief(
    test_db: psycopg.Connection[Any], seed_doc: Callable[..., str]
) -> None:
    _export(test_db, seed_doc(title="Synthetic Note", content="n"), "notes/n.md")

    assert newest_brief(test_db) is None
    assert newest_brief(test_db, exclude_confidential=False) is None


def test_newest_brief_is_the_newest_and_only_a_brief(
    test_db: psycopg.Connection[Any], seed_doc: Callable[..., str]
) -> None:
    _brief(test_db, seed_doc, 7)
    newest = _brief(test_db, seed_doc, 9)
    # A newer authored daily note is not a brief.
    _export(
        test_db, seed_doc(title="Synthetic Daily", content="d"),
        "daily/2026/2026-12-10.md", sent_at=_at(2026, 12, 10),
    )

    row = newest_brief(test_db)

    assert row is not None
    assert row["id"] == newest
    assert row["vault_path"] == "daily/2026/2026-12-09-brief.md"
    assert row["date"] == "2026-12-09"
    assert set(row) == {"id", "title", "vault_path", "source_kind", "content_type", "date"}


@pytest.mark.parametrize("exclude_confidential", [True, False])
def test_newest_brief_skips_a_newer_draft(
    test_db: psycopg.Connection[Any],
    seed_doc: Callable[..., str],
    exclude_confidential: bool,
) -> None:
    browseable = _brief(test_db, seed_doc, 8)
    _brief(test_db, seed_doc, 9, draft=True)

    row = newest_brief(test_db, exclude_confidential=exclude_confidential)

    assert row is not None
    assert row["id"] == browseable


def test_newest_brief_skips_a_newer_confidential_brief_when_strict(
    test_db: psycopg.Connection[Any], seed_doc: Callable[..., str]
) -> None:
    browseable = _brief(test_db, seed_doc, 8)
    secret = _mark_confidential(test_db, _brief(test_db, seed_doc, 9))

    strict = newest_brief(test_db)
    permissive = newest_brief(test_db, exclude_confidential=False)

    assert strict is not None and strict["id"] == browseable
    # The premise: the permissive variant does see the newer one.
    assert permissive is not None and permissive["id"] == secret


def test_newest_brief_keeps_the_base_predicates_of_the_shared_base() -> None:
    """Written out, not composed (the base excludes briefs), so pinned instead."""
    for clause in (
        "d.draft = FALSE",
        "d.vault_path IS NOT NULL",
        "d.ingested_at IS NOT NULL",
    ):
        assert clause in ui_queries._DISCOVERABLE_ANY_SENSITIVITY
        assert clause in ui_queries._NEWEST_BRIEF_SQL
        assert clause in ui_queries._NEWEST_BRIEF_SQL_ANY
    assert DAILY_BRIEF_SQL in ui_queries._NEWEST_BRIEF_SQL_ANY
