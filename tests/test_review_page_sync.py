"""Regression: an emitted weekly review page must sync into the brain.

``render_weekly_md`` used to omit ``title`` from the page frontmatter, so the
vault sync (and the watcher, which calls the same ``_sync_one``) rejected every
``reviews/<week>.md`` with "missing or empty 'title' in frontmatter". These
tests emit a page through the real writer and sync it through the real
``sync_one_file`` against the throwaway test DB. Synthetic data only.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import psycopg

from brain.review.emit import emit_weekly_page
from brain.review.weekly import WeeklyReport
from brain.vault.frontmatter import parse_frontmatter
from brain.vault.sync import sync_one_file
from tests.conftest import FakeEmbedder

_WEEK = "2026-W23"


def _empty_report() -> WeeklyReport:
    return WeeklyReport(
        week=_WEEK,
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 7),
        generated_date=date(2026, 6, 9),
        themes=[],
        activity=[],
        open_loops=[],
        ingested=[],
        key_people=[],
        graph_used=False,
        vault_paths={},
    )


def test_weekly_page_frontmatter_title_matches_h1(tmp_path: Path) -> None:
    # Setup
    vault = tmp_path / "vault"
    # Exercise
    page = emit_weekly_page(vault, _empty_report())
    # Verify
    fields, body = parse_frontmatter(page.read_text(encoding="utf-8"))
    assert fields["title"] == f"Weekly review · {_WEEK}"
    assert body.splitlines()[0] == f"# {fields['title']}"
    assert list(fields)[:2] == ["kind", "title"]


def test_emitted_weekly_page_syncs_without_error(
    test_db: psycopg.Connection[Any], fake_embedder: FakeEmbedder, tmp_path: Path
) -> None:
    # Setup
    vault = tmp_path / "vault"
    page = emit_weekly_page(vault, _empty_report())
    # Exercise
    report = sync_one_file(
        test_db, embedder=fake_embedder, vault_path=vault, file_path=page
    )
    # Verify
    assert report.errors == []
    row = test_db.execute(
        "SELECT title FROM documents WHERE vault_path = %s",
        (f"reviews/{_WEEK}.md",),
    ).fetchone()
    assert row is not None
    assert row[0] == f"Weekly review · {_WEEK}"
