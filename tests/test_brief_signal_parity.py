"""One daily-brief signal: browse and BF-01 give the same answer for every path (PR-M2, M10b).

:mod:`brain.brief_page` decides which rows are daily-brief pages; ``generated_pages`` composes
it for browse (:data:`~brain.generated_pages.DAILY_BRIEF_SQL`,
:data:`~brain.generated_pages.NOT_GENERATED_PAGE_SQL`). Each predicate is evaluated in Postgres
on the test DB against an inline row aliased ``d``, and the regex in Python ``re`` too, so a
change to either side's pattern turns this red. Every path is synthetic.
"""
from __future__ import annotations

import re
from typing import Any

import psycopg
import pytest

from brain.brief_page import BRIEF_PAGE_VAULT_PATH_RE, IS_BRIEF_PAGE_SQL
from brain.generated_pages import DAILY_BRIEF_SQL, NOT_GENERATED_PAGE_SQL

#: ``(vault_path, is a brief page, browseable)``. "Browseable" is whether
#: :data:`NOT_GENERATED_PAGE_SQL` is TRUE; ``NULL`` is never browseable (its documented contract).
CASES: tuple[tuple[str | None, bool, bool], ...] = (
    ("daily/2026/2026-12-09-brief.md", True, False),  # the path the brief writer uses
    ("daily/2026-12-09.md", False, True),  # an authored daily note
    ("daily/2026/2026-12-09.md", False, True),  # `brain daily`'s note in a year folder
    ("daily/index.md", False, False),  # generated, but not a brief
    ("daily/x/2026-12-09-brief.md", False, True),  # nested under a non-year folder
    ("daily/2026/x/2026-12-09-brief.md", False, True),  # nested deeper than the writer
    ("daily/2026-12-09-brief.md", False, True),  # no year folder
    ("notes/daily/2026/2026-12-09-brief.md", False, True),  # not at the vault root
    ("daily/2026/2026-12-09-brief.md.bak", False, True),  # a suffix after .md
    ("daily/2026/2026-12-09-brief.md\n", False, True),  # `$` is the end of the string
    ("daily/2026/standup-brief.md", False, True),  # not a date
    # A weekly review page (#205) is a generated page, but never a daily brief: the newest-brief
    # read ignores it and the shared browse filter excludes it.
    ("reviews/2026-W50.md", False, False),
    ("reviews/2026-W50-notes.md", False, True),
    (None, False, False),  # an un-exported row
)

_IDS = [repr(path) for path, _, _ in CASES]


def _evaluate(conn: psycopg.Connection[Any], predicate: str, path: str | None) -> bool | None:
    """``predicate`` over one row ``d(vault_path)``, with a bound parameter as the reads bind."""
    row = conn.execute(
        f"SELECT {predicate} FROM (VALUES (%s::text)) AS d(vault_path)", (path,)
    ).fetchone()
    assert row is not None
    return row[0]


def _python_is_brief(path: str | None) -> bool:
    return path is not None and re.fullmatch(BRIEF_PAGE_VAULT_PATH_RE, path) is not None


@pytest.mark.parametrize(("path", "is_brief", "browseable"), CASES, ids=_IDS)
def test_browse_and_brief_page_agree_on_every_path(
    test_db: psycopg.Connection[Any], path: str | None, is_brief: bool, browseable: bool
) -> None:
    brief_page_sql = _evaluate(test_db, IS_BRIEF_PAGE_SQL, path)
    browse_brief_sql = _evaluate(test_db, DAILY_BRIEF_SQL, path)
    browse_keeps = _evaluate(test_db, NOT_GENERATED_PAGE_SQL, path)

    # brief_page: Postgres and Python give the same answer, and it is the expected one.
    assert brief_page_sql is is_brief
    assert _python_is_brief(path) is is_brief
    # Browse's brief clause gives that same answer, NULL included (both are NULL-safe).
    assert browse_brief_sql is is_brief
    # A brief page is never browseable; the expected rows are.
    assert (browse_keeps is True) is browseable


def test_a_null_path_drops_the_row_from_browse_but_an_explicit_keep_restores_it(
    test_db: psycopg.Connection[Any],
) -> None:
    """The documented NULL contract of :data:`NOT_GENERATED_PAGE_SQL` survives the alias."""
    assert _evaluate(test_db, NOT_GENERATED_PAGE_SQL, None) is None
    kept = _evaluate(test_db, f"(d.vault_path IS NULL OR {NOT_GENERATED_PAGE_SQL})", None)
    assert kept is True


def test_the_brief_clause_reads_the_same_without_bound_parameters(
    test_db: psycopg.Connection[Any],
) -> None:
    """No ``%`` in the brief clause, so a parameterless statement composing it still matches."""
    assert "%" not in DAILY_BRIEF_SQL
    for path, is_brief, _ in CASES:
        literal = "NULL" if path is None else "'" + path.replace("'", "''") + "'"
        row = test_db.execute(
            f"SELECT {DAILY_BRIEF_SQL} FROM (VALUES ({literal}::text)) AS d(vault_path)"
        ).fetchone()
        assert row is not None
        assert row[0] is is_brief, path


def test_browse_composes_brief_page_rather_than_restating_it() -> None:
    assert DAILY_BRIEF_SQL == IS_BRIEF_PAGE_SQL
    assert f"NOT ({IS_BRIEF_PAGE_SQL})" in NOT_GENERATED_PAGE_SQL
