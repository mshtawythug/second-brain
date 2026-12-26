"""A weekly review page never counts toward the brief, a watch or the next review.

Once ``reviews/<YYYY>-W<ww>.md`` carries a frontmatter title, the vault sync ingests it like any
note. It gets exactly the treatment BF-01/BF-02 give a daily-brief page: it is not a recent
capture, a watch hit, a "New this week" mention or one end of a possible-duplicate pair. It is
also neither activity, a new capture, nor a graph theme's document or weight in a weekly review,
so a re-run for the same week does not list its own page. The signal is the vault path
(:mod:`brain.brief_page`). All data is synthetic.
"""
from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from brain import near_dup, near_dup_store
from brain.activity import iter_activity_docs, iter_ingested_docs, recent_captures
from brain.brief_entities import new_entities
from brain.brief_page import REVIEW_PAGE_VAULT_PATH_RE
from brain.config import Config
from brain.review.emit import emit_weekly_page
from brain.review.weekly import WeeklyReport, build_weekly_report, weekly_active_communities
from brain.saved_search import (
    MODE_LEXICAL,
    MODE_SEMANTIC,
    WatchFilters,
    hits_since,
    unnotified_view,
)
from brain.saved_search_check import Matcher, add_watch, check_watch, peek_watch
from brain.vault.sync import sync_one_file
from tests.graph_entity_fakes import TENANT, seed_doc, seed_entity, seed_mention
from tests.near_dup_fakes import body, insert_doc, near_copy, pairs
from tests.saved_search_fakes import WordEmbedder, ingest

WEEK = "2026-W23"
REVIEW_PATH = f"reviews/{WEEK}.md"
REVIEW_TITLE = f"Weekly review · {WEEK}"


def _report(*, key_people: list[str] | None = None) -> WeeklyReport:
    return WeeklyReport(
        week=WEEK,
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 7),
        generated_date=date(2026, 6, 9),
        themes=[],
        activity=[],
        open_loops=[],
        ingested=[],
        key_people=list(key_people or []),
        graph_used=False,
        vault_paths={},
    )


def _review_page(conn: psycopg.Connection[Any], path: str = REVIEW_PATH) -> str:
    """A review page as the vault sync stores it: a vault note at the review's path."""
    doc = insert_doc(
        conn, f"# {REVIEW_TITLE}\n\n## Themes this week\n", title=REVIEW_TITLE, vault_path=path
    )
    conn.execute(
        "UPDATE documents SET kind = 'vault', tags = ARRAY['review', 'weekly'] WHERE id = %s",
        (doc,),
    )
    return doc


def _window() -> tuple[datetime, datetime]:
    now = datetime.now(UTC)
    return now - timedelta(days=1), now + timedelta(minutes=1)


# --- the path signal --------------------------------------------------------------------------


def test_the_pattern_matches_the_path_the_review_writer_uses(tmp_path: Path) -> None:
    written = emit_weekly_page(tmp_path, _report())

    assert re.fullmatch(REVIEW_PAGE_VAULT_PATH_RE, written.relative_to(tmp_path).as_posix())


@pytest.mark.parametrize(
    "path",
    [
        f"notes/{WEEK}.md",  # outside reviews/
        f"archive/reviews/{WEEK}.md",
        f"reviews/{WEEK}.md.bak",
        "reviews/retro-notes.md",
        f"reviews/2026/{WEEK}.md",
    ],
)
def test_the_pattern_leaves_other_notes_alone(
    test_db: psycopg.Connection[Any], path: str
) -> None:
    lookalike = _review_page(test_db, path)

    assert re.fullmatch(REVIEW_PAGE_VAULT_PATH_RE, path) is None
    assert lookalike in {
        r.id
        for r in recent_captures(test_db, since_hours=24, limit=20, exclude_generated_pages=True)
    }


# --- the brief's captures ---------------------------------------------------------------------


def test_recent_captures_drops_review_pages_only_when_asked(
    test_db: psycopg.Connection[Any],
) -> None:
    page = _review_page(test_db)
    plain = insert_doc(test_db, "plain body", title="Plain capture")

    default = {r.id for r in recent_captures(test_db, since_hours=24, limit=20)}
    gated = {
        r.id
        for r in recent_captures(test_db, since_hours=24, limit=20, exclude_generated_pages=True)
    }

    assert default == {page, plain}
    assert gated == {plain}


# --- the weekly review's own readers ----------------------------------------------------------


def test_the_weekly_ingested_reader_skips_review_pages(test_db: psycopg.Connection[Any]) -> None:
    _review_page(test_db)
    plain = insert_doc(test_db, "plain body", title="Plain capture")
    after, before = _window()

    rows = iter_ingested_docs(test_db, after=after, before=before)

    assert [r.document_id for r in rows] == [plain]


def test_the_weekly_activity_reader_skips_review_pages_but_not_brief_pages(
    test_db: psycopg.Connection[Any],
) -> None:
    page = _review_page(test_db)
    brief = insert_doc(
        test_db, "brief body", title="Brain Brief", vault_path="daily/2026/2026-06-08-brief.md"
    )
    plain = insert_doc(test_db, "plain body", title="Plain note")
    for doc in (page, page, page, brief, brief, plain):
        test_db.execute(
            "INSERT INTO interactions (document_id, action, source) VALUES (%s, 'opened', 'cli')",
            (doc,),
        )
    after, before = _window()

    rows = iter_activity_docs(test_db, after=after, before=before)

    assert [r.document_id for r in rows] == [brief, plain]


# --- the weekly review's graph themes ---------------------------------------------------------

GRAPH_WEEK_AT = datetime(2026, 6, 3, 12, 0, tzinfo=UTC)  # inside 2026-W23


def _graph_cfg() -> Config:
    return Config(
        database_url="postgresql://u:p@localhost:5/db",
        graph_enabled=True,
        graph_tenant_id="default",
        review_activity_limit=20,
        review_theme_limit=5,
        review_open_loop_limit=20,
    )


def _community(conn: psycopg.Connection[Any], weights: dict[str, int]) -> str:
    """One two-entity community; each document in ``weights`` mentions both and adds an edge."""
    e1, e2 = str(uuid.uuid4()), str(uuid.uuid4())
    src_id, dst_id = sorted([e1, e2])
    key = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO graph_entities (id, tenant_id, entity_type, name, canonical_key) VALUES"
        " (%s, 'default', 'topic', 'topic-alpha', 'topic-alpha'),"
        " (%s, 'default', 'project', 'project-delta', 'project-delta')",
        (e1, e2),
    )
    conn.execute(
        "INSERT INTO graph_communities"
        " (tenant_id, community_key, source_graph_hash, members_hash, member_count, summary)"
        " VALUES ('default', %s, 'h', 'mh', 2, 'A stored synthetic summary.')",
        (key,),
    )
    conn.execute(
        "INSERT INTO graph_community_members"
        " (tenant_id, community_key, entity_id, member_rank, member_weight)"
        " VALUES ('default', %s, %s, 0, 1.0), ('default', %s, %s, 1, 0.5)",
        (key, e1, key, e2),
    )
    for doc, weight in weights.items():
        conn.execute(
            "UPDATE documents SET ingested_at = %s WHERE id = %s", (GRAPH_WEEK_AT, doc)
        )
        conn.execute(
            "INSERT INTO graph_entity_mentions (tenant_id, entity_id, document_id, source)"
            " VALUES ('default', %s, %s, 'people'), ('default', %s, %s, 'people')",
            (e1, doc, e2, doc),
        )
        conn.execute(
            "INSERT INTO graph_edge_contributions"
            " (tenant_id, document_id, src_id, dst_id, cooccur_count)"
            " VALUES ('default', %s, %s, %s, %s)",
            (doc, src_id, dst_id, weight),
        )
    return key


def test_a_review_page_is_neither_a_theme_document_nor_theme_weight(
    test_db: psycopg.Connection[Any],
) -> None:
    page = _review_page(test_db)
    real = insert_doc(test_db, "graph body", title="Graph doc")
    key = _community(test_db, {page: 5, real: 3})

    weights = weekly_active_communities(
        test_db,
        tenant_id="default",
        after=datetime(2026, 6, 1, tzinfo=UTC),
        before=datetime(2026, 6, 7, 23, 59, 59, tzinfo=UTC),
        theme_limit=5,
    )
    report = build_weekly_report(
        test_db, _graph_cfg(), week=WEEK, generated_on=date(2026, 6, 9), no_graph=False
    )

    assert weights == [(key, 3)]
    assert [theme.docs for theme in report.themes] == [[(real, "Graph doc")]]


def test_a_community_only_a_review_page_touches_is_no_theme(
    test_db: psycopg.Connection[Any],
) -> None:
    page = _review_page(test_db)
    _community(test_db, {page: 5})

    report = build_weekly_report(
        test_db, _graph_cfg(), week=WEEK, generated_on=date(2026, 6, 9), no_graph=False
    )

    assert report.graph_used is False
    assert all(page not in {doc for doc, _title in t.docs} for t in report.themes)


# --- watches ----------------------------------------------------------------------------------


def _word_matcher() -> Matcher:
    words = WordEmbedder()
    return Matcher(embedder=lambda: words, vector_sim_floor=0.25, min_cosine=0.45)


def _add_watch(conn: psycopg.Connection[Any], mode: str) -> str:
    add_watch(
        conn, name="zephyr", query="zephyr", filters=WatchFilters(), mode=mode,
        matcher=_word_matcher(),
    )
    row = conn.execute("SELECT id::text FROM saved_searches WHERE name = 'zephyr'").fetchone()
    assert row is not None
    return str(row[0])


def _synced_review_page(conn: psycopg.Connection[Any]) -> str:
    """A review page listing a watched word, ingested as the vault sync does."""
    doc = ingest(
        conn,
        WordEmbedder(),
        title=REVIEW_TITLE,
        content=f"# {REVIEW_TITLE}\n\n- zephyr zephyr zephyr zephyr\n",
    )
    conn.execute(
        "UPDATE documents SET kind = 'vault', vault_path = %s WHERE id = %s", (REVIEW_PATH, doc)
    )
    return doc


def _hit_count(conn: psycopg.Connection[Any], doc: str) -> int:
    row = conn.execute(
        "SELECT count(*) FROM saved_search_hits WHERE document_id = %s", (doc,)
    ).fetchone()
    assert row is not None
    return int(row[0])


@pytest.mark.parametrize("mode", [MODE_LEXICAL, MODE_SEMANTIC])
def test_a_watch_check_and_peek_never_report_a_review_page(
    test_db: psycopg.Connection[Any], mode: str
) -> None:
    _add_watch(test_db, mode)
    page = _synced_review_page(test_db)
    real = ingest(test_db, WordEmbedder(), title="Zephyr memo", content="zephyr launch plan")

    peeked = peek_watch(test_db, "zephyr", _word_matcher())
    checked = check_watch(test_db, "zephyr", _word_matcher())

    assert [m.document_id for m in peeked.matches] == [real]
    assert [m.document_id for m in checked.matches] == [real]
    assert _hit_count(test_db, page) == 0 and _hit_count(test_db, real) == 1


def test_a_review_page_hit_recorded_earlier_is_never_listed_but_is_marked(
    test_db: psycopg.Connection[Any],
) -> None:
    watch = _add_watch(test_db, MODE_LEXICAL)
    page = _synced_review_page(test_db)
    test_db.execute(
        "INSERT INTO saved_search_hits (saved_search_id, document_id) VALUES (%s, %s)",
        (watch, page),
    )

    listed = hits_since(test_db, hours=24)
    view = unnotified_view(test_db)

    assert listed == []
    assert view.hits == [] and view.notes == []
    assert view.pending == frozenset({(watch, page)})


# --- "New this week" --------------------------------------------------------------------------


@pytest.mark.parametrize("gated", [False, True])
def test_a_name_only_a_review_page_mentions_is_not_a_new_entity(
    test_db: psycopg.Connection[Any], gated: bool
) -> None:
    now = datetime.now(UTC)
    page = seed_doc(test_db, ingested_at=now, title=REVIEW_TITLE)
    test_db.execute("UPDATE documents SET vault_path = %s WHERE id = %s", (REVIEW_PATH, page))
    seed_mention(test_db, seed_entity(test_db, "Review Example", created_at=now), page)
    seed_mention(
        test_db,
        seed_entity(test_db, "Real Example", created_at=now),
        seed_doc(test_db, ingested_at=now, title="Real note"),
    )

    names = [
        e.name
        for e in new_entities(
            test_db, tenant_id=TENANT, since=now - timedelta(days=7), exclude_confidential=gated
        )
    ]

    assert names == ["Real Example"]


# --- possible duplicates ----------------------------------------------------------------------


def test_two_review_pages_are_never_paired(test_db: psycopg.Connection[Any]) -> None:
    text = body(400, 21)
    insert_doc(test_db, text, title="Weekly review · 2026-W22", vault_path="reviews/2026-W22.md")
    insert_doc(test_db, near_copy(text), title=REVIEW_TITLE, vault_path=REVIEW_PATH)

    result = near_dup_store.scan(test_db)

    assert pairs(test_db) == []
    assert result.examined == 2 and result.pairs_new == 0


def test_refreshing_a_review_page_drops_its_open_pair_and_keeps_labelled_ones(
    test_db: psycopg.Connection[Any],
) -> None:
    text = body(400, 24)
    note = insert_doc(test_db, near_copy(text), title="Ordinary note")
    near_dup_store.scan(test_db)
    page = insert_doc(test_db, text, title=REVIEW_TITLE, vault_path=REVIEW_PATH)
    other = insert_doc(test_db, body(400, 25), title="Other note")
    for partner, status in ((note, "open"), (other, "confirmed")):
        doc_a, doc_b = near_dup.ordered_pair(page, partner)
        test_db.execute(
            "INSERT INTO near_duplicates (doc_a, doc_b, similarity, status)"
            " VALUES (%s, %s, 0.9, %s)",
            (doc_a, doc_b, status),
        )

    with test_db.transaction():
        result = near_dup_store.refresh_document(test_db, page)

    assert result is not None and result.pairs_new == 0 and result.pairs_dropped == 1
    assert pairs(test_db) == [(*near_dup.ordered_pair(page, other), "confirmed")]


@pytest.mark.parametrize("gated", [False, True])
def test_a_recorded_pair_with_a_review_page_end_is_not_counted_or_listed(
    test_db: psycopg.Connection[Any], gated: bool
) -> None:
    page = insert_doc(test_db, body(400, 22), title=REVIEW_TITLE, vault_path=REVIEW_PATH)
    note = insert_doc(test_db, body(400, 23), title="Ordinary note")
    near_dup_store.scan(test_db)
    doc_a, doc_b = near_dup.ordered_pair(page, note)
    test_db.execute(
        "INSERT INTO near_duplicates (doc_a, doc_b, similarity) VALUES (%s, %s, 0.9)",
        (doc_a, doc_b),
    )

    count = near_dup_store.count_open(test_db, exclude_confidential=gated)
    listed = near_dup_store.list_pairs(test_db, status="open", exclude_confidential=gated)

    assert count == 0 and listed == []
    assert near_dup_store.check_document(test_db, note) == []
    assert len(pairs(test_db)) == 1  # skipped, not deleted


# --- end to end through the real writer and the real vault sync -------------------------------


def test_an_emitted_review_page_synced_by_the_vault_never_reports_itself(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    _add_watch(test_db, MODE_LEXICAL)
    # The page names the watched word, so only the path keeps it from being a hit.
    page = emit_weekly_page(tmp_path, _report(key_people=["zephyr"]))
    report = sync_one_file(test_db, embedder=WordEmbedder(), vault_path=tmp_path, file_path=page)
    row = test_db.execute(
        "SELECT id::text, vault_path FROM documents WHERE vault_path IS NOT NULL"
    ).fetchone()
    after, before = _window()
    # Guard the setup: the page really synced, at the path the pattern expects, naming the word.
    assert "zephyr" in page.read_text(encoding="utf-8") and report.errors == []
    assert row is not None and row[1] == REVIEW_PATH

    captures = recent_captures(test_db, since_hours=24, limit=20, exclude_generated_pages=True)
    ingested = iter_ingested_docs(test_db, after=after, before=before)
    checked = check_watch(test_db, "zephyr", _word_matcher())

    assert captures == [] and ingested == []
    assert checked.matches == [] and _hit_count(test_db, row[0]) == 0
