"""A daily brief never reports a prior brief, and a duplicates count alone is not news (BF-01).

A brief page written to ``<vault>/daily/<YYYY>/<date>-brief.md`` is synced back in as a document,
so without the fix the next brief's only "capture" was yesterday's brief and a self-referential
page was published every day. ``recent_captures(exclude_briefs=True)``, which only the brief
passes, leaves such documents out by vault path; ``is_empty`` no longer counts the standing
possible-duplicates number. The model is a counting double, delivery a recording fake channel,
and all data is synthetic.
"""
from __future__ import annotations

import os
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from brain import chat, mcp_server, near_dup_store
from brain.activity import iter_ingested_docs, recent_captures
from brain.brief import BriefData, is_empty, write_brief_to_vault
from brain.brief_page import BRIEF_PAGE_VAULT_PATH_RE
from brain.brief_publish import build_brief
from brain.config import Config
from brain.errors import OllamaUnavailable
from brain.saved_search import (
    MODE_LEXICAL,
    MODE_SEMANTIC,
    WatchFilters,
    hits_since,
    unnotified_view,
)
from brain.saved_search_check import Matcher, add_watch, check_watch, peek_watch
from tests.near_dup_fakes import body, insert_doc, near_copy
from tests.saved_search_fakes import WordEmbedder, ingest

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://brain:brain@localhost:5434/second_brain_test",
)
ON_DATE = date(2026, 6, 9)
ISO = ON_DATE.isoformat()
PRIOR = (ON_DATE - timedelta(days=1)).isoformat()
PRIOR_PATH = f"daily/2026/{PRIOR}-brief.md"
PRIOR_TITLE = f"Brain Brief · {PRIOR}"
OWNER = "owner@example.invalid"
EMAIL_ENV = {"BRAIN_BRIEF_DELIVERY": "email", "BRAIN_USER_EMAIL": OWNER}


def _cfg(vault: Path) -> Config:
    return Config(
        database_url=TEST_DATABASE_URL,
        vault_path=vault,
        brief_since_hours=24,
        brief_todo_since_days=7,
        brief_capture_limit=20,
        brief_pin_limit=10,
        user_email=OWNER,
        graph_enabled=False,
    )


@pytest.fixture(autouse=True)
def _no_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_a: object, **_k: object) -> dict[str, object]:
        raise OllamaUnavailable("down")

    monkeypatch.setattr(chat, "chat_json", _boom)


class _FakeChannel:
    name = "fake"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, *, subject: str, body: str) -> None:
        self.sent.append((subject, body))


def _fake_model(monkeypatch: pytest.MonkeyPatch, answer: list[str]) -> list[BriefData]:
    """Replace the suggestion leg; return the list of payloads it was called with."""
    calls: list[BriefData] = []

    def _suggest(brief: BriefData, _cfg: Config) -> list[str]:
        calls.append(brief)
        return list(answer)

    monkeypatch.setattr("brain.brief.suggest_next_steps", _suggest)
    return calls


def _prior_brief(conn: psycopg.Connection[Any], vault_path: str = PRIOR_PATH) -> str:
    """A prior brief page as the vault sync stores it: a vault note at the brief's path."""
    doc = insert_doc(
        conn,
        f"# {PRIOR_TITLE}\n\n## Recent captures\n\n_No recent captures._\n",
        title=PRIOR_TITLE,
        vault_path=vault_path,
    )
    conn.execute(
        "UPDATE documents SET kind = 'vault', tags = ARRAY['brief', 'daily'] WHERE id = %s",
        (doc,),
    )
    return doc


def _build(vault: Path, **kwargs: Any) -> tuple[BriefData, Path | None]:
    return build_brief(
        _cfg(vault), on_date=ON_DATE, since_hours=24, todo_since_days=7, wiki=True, **kwargs
    )


def _page_path(vault: Path) -> Path:
    return vault / "daily" / "2026" / f"{ISO}-brief.md"


# ---------------------------------------------------------------------------
# The path signal: one pattern, pinned to the writer
# ---------------------------------------------------------------------------


def test_the_pattern_matches_the_path_the_brief_writer_uses(tmp_path: Path) -> None:
    empty = BriefData(date=ON_DATE, captures=[], open_todos=[], pinned=[], suggestions=[])

    written = write_brief_to_vault(tmp_path, ON_DATE, empty)

    assert re.fullmatch(BRIEF_PAGE_VAULT_PATH_RE, written.relative_to(tmp_path).as_posix())


@pytest.mark.parametrize(
    "path",
    [
        f"daily/2026/{PRIOR}.md",  # ``brain daily``'s own note
        f"notes/{PRIOR}-brief.md",  # outside daily/
        f"daily/2026/{PRIOR}-brief.md.bak",
        f"archive/daily/2026/{PRIOR}-brief.md",
        "daily/2026/standup-brief.md",
    ],
)
def test_the_pattern_leaves_other_notes_alone(path: str) -> None:
    assert re.fullmatch(BRIEF_PAGE_VAULT_PATH_RE, path) is None


# ---------------------------------------------------------------------------
# recent_captures(exclude_briefs=...)
# ---------------------------------------------------------------------------


def test_recent_captures_drops_brief_pages_only_when_asked(
    test_db: psycopg.Connection[Any],
) -> None:
    prior = _prior_brief(test_db)
    daily_note = insert_doc(test_db, "daily note body", title="Daily note",
                            vault_path=f"daily/2026/{PRIOR}.md")
    tagged = insert_doc(test_db, "tagged body", title="Tagged brief note",
                        vault_path=f"notes/{PRIOR}-brief.md")
    test_db.execute("UPDATE documents SET tags = ARRAY['brief'] WHERE id = %s", (tagged,))
    plain = insert_doc(test_db, "plain body", title="Plain capture")

    default = {r.id for r in recent_captures(test_db, since_hours=24, limit=20)}
    gated = {
        r.id for r in recent_captures(test_db, since_hours=24, limit=20, exclude_briefs=True)
    }

    assert default == {prior, daily_note, tagged, plain}
    assert gated == {daily_note, tagged, plain}


def test_exclude_briefs_composes_with_the_confidential_gate(
    test_db: psycopg.Connection[Any],
) -> None:
    _prior_brief(test_db)
    sealed = insert_doc(test_db, "sealed body", title="Sealed", sensitivity="confidential")
    plain = insert_doc(test_db, "plain body", title="Plain capture")

    both = recent_captures(
        test_db, since_hours=24, limit=20, exclude_confidential=True, exclude_briefs=True
    )
    briefs_only = recent_captures(test_db, since_hours=24, limit=20, exclude_briefs=True)

    assert [r.id for r in both] == [plain]
    assert {r.id for r in briefs_only} == {sealed, plain}


def test_the_weekly_review_reader_still_sees_brief_pages(
    test_db: psycopg.Connection[Any],
) -> None:
    """``brain review weekly`` reads ``iter_ingested_docs``, which BF-01 leaves unchanged."""
    prior = _prior_brief(test_db)
    now = datetime.now(UTC)

    rows = iter_ingested_docs(test_db, after=now - timedelta(days=1), before=now)

    assert [r.document_id for r in rows] == [prior]


# ---------------------------------------------------------------------------
# build_brief: a prior brief alone is empty
# ---------------------------------------------------------------------------


def test_a_brief_whose_only_capture_is_a_prior_brief_is_not_published(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prior_brief(test_db)
    calls = _fake_model(monkeypatch, ["Review the prior brief"])
    channel = _FakeChannel()

    data, written = _build(
        tmp_path, enrich=True, delivery_env=EMAIL_ENV, delivery_channel=channel
    )

    assert data.captures == []
    assert is_empty(data)
    assert written is None and not _page_path(tmp_path).exists()
    assert calls == []
    assert channel.sent == []


def test_a_real_capture_beside_a_prior_brief_publishes_only_the_real_one(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prior_brief(test_db)
    real = insert_doc(test_db, "open memo body", title="Open memo")
    calls = _fake_model(monkeypatch, ["Review the open memo"])
    channel = _FakeChannel()

    data, written = _build(
        tmp_path, enrich=True, delivery_env=EMAIL_ENV, delivery_channel=channel
    )

    assert [d.id for d in data.captures] == [real]
    assert written == _page_path(tmp_path)
    page = written.read_text(encoding="utf-8")
    assert "- [manual] Open memo" in page and PRIOR_TITLE not in page
    assert len(calls) == 1 and [d.title for d in calls[0].captures] == ["Open memo"]
    [(_, sent)] = channel.sent
    assert "Open memo" in sent and PRIOR_TITLE not in sent


def test_mcp_brain_brief_leaves_a_prior_brief_out_and_asks_no_model(
    test_db: psycopg.Connection[Any],
    fake_embedder: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prior_brief(test_db)
    state = mcp_server._State(
        cfg=Config(database_url=TEST_DATABASE_URL, vault_path=tmp_path),
        embedder=fake_embedder,  # type: ignore[arg-type]
    )
    monkeypatch.setattr(mcp_server, "_state", state)
    calls = _fake_model(monkeypatch, ["Review the prior brief"])

    payload = mcp_server.brain_brief()

    assert payload["captures"] == []
    assert calls == []


# ---------------------------------------------------------------------------
# The possible-duplicates count alone is not news
# ---------------------------------------------------------------------------


def test_a_duplicates_count_alone_is_empty() -> None:
    brief = BriefData(
        date=ON_DATE, captures=[], open_todos=[], pinned=[], suggestions=[],
        possible_duplicates=4,
    )

    assert is_empty(brief) is True


@pytest.fixture
def old_duplicate_pair(test_db: psycopg.Connection[Any]) -> Iterator[None]:
    """One open near-duplicate pair whose documents are outside the capture window."""
    text = body(400, 7)
    first = insert_doc(test_db, text)
    second = insert_doc(test_db, near_copy(text))
    near_dup_store.scan(test_db)
    test_db.execute(
        "UPDATE documents SET ingested_at = NOW() - INTERVAL '3 days' WHERE id = ANY(%s::uuid[])",
        ([first, second],),
    )
    yield


def test_a_duplicates_only_brief_is_not_published(
    test_db: psycopg.Connection[Any],  # noqa: ARG001 — schema reset
    old_duplicate_pair: None,  # noqa: ARG001 — seeds the pair
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _fake_model(monkeypatch, ["Review the duplicates"])
    channel = _FakeChannel()

    data, written = _build(
        tmp_path, enrich=True, delivery_env=EMAIL_ENV, delivery_channel=channel
    )

    assert data.possible_duplicates == 1 and data.captures == []
    assert written is None and not _page_path(tmp_path).exists()
    assert calls == []
    assert channel.sent == []


def test_the_duplicates_line_still_shows_beside_real_content(
    test_db: psycopg.Connection[Any],
    old_duplicate_pair: None,  # noqa: ARG001 — seeds the pair
    tmp_path: Path,
) -> None:
    insert_doc(test_db, "open memo body", title="Open memo")

    _, written = _build(tmp_path, enrich=False)

    assert written is not None
    assert "Possible duplicates (1)" in written.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Watches: a prior brief page is never a hit
# ---------------------------------------------------------------------------


def _word_matcher() -> Matcher:
    words = WordEmbedder()
    return Matcher(embedder=lambda: words, vector_sim_floor=0.25, min_cosine=0.45)


def _add_watch(conn: psycopg.Connection[Any], name: str, mode: str) -> None:
    add_watch(
        conn, name=name, query="zephyr", filters=WatchFilters(), mode=mode,
        matcher=_word_matcher(),
    )


def _synced_brief_page(conn: psycopg.Connection[Any]) -> str:
    """A prior brief page listing a watch hit, ingested as the vault sync does."""
    doc = ingest(
        conn,
        WordEmbedder(),
        title=PRIOR_TITLE,
        # Dense in the query word, so the bag-of-words cosine clears the semantic floor.
        content=f"# {PRIOR_TITLE}\n\n- [zephyr] zephyr zephyr zephyr\n",
    )
    conn.execute(
        "UPDATE documents SET kind = 'vault', vault_path = %s WHERE id = %s", (PRIOR_PATH, doc)
    )
    return doc


def _hit_count(conn: psycopg.Connection[Any], doc: str) -> int:
    row = conn.execute(
        "SELECT count(*) FROM saved_search_hits WHERE document_id = %s", (doc,)
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_a_prior_brief_matching_a_watch_does_not_publish_a_brief(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _add_watch(test_db, "zephyr", MODE_LEXICAL)
    prior = _synced_brief_page(test_db)
    calls = _fake_model(monkeypatch, ["Review the watch hit"])
    channel = _FakeChannel()

    data, written = _build(
        tmp_path, enrich=True, delivery_env=EMAIL_ENV, delivery_channel=channel
    )

    assert data.watch_hits == [] and data.captures == []
    assert written is None and not _page_path(tmp_path).exists()
    assert calls == []
    assert channel.sent == []
    assert _hit_count(test_db, prior) == 0


@pytest.mark.parametrize("mode", [MODE_LEXICAL, MODE_SEMANTIC])
def test_a_watch_check_and_peek_never_report_a_brief_page(
    test_db: psycopg.Connection[Any], mode: str
) -> None:
    _add_watch(test_db, "zephyr", mode)
    prior = _synced_brief_page(test_db)
    real = ingest(test_db, WordEmbedder(), title="Zephyr memo", content="zephyr launch plan")

    peeked = peek_watch(test_db, "zephyr", _word_matcher())
    checked = check_watch(test_db, "zephyr", _word_matcher())

    assert [m.document_id for m in peeked.matches] == [real]
    assert [m.document_id for m in checked.matches] == [real]
    assert _hit_count(test_db, prior) == 0 and _hit_count(test_db, real) == 1


def test_a_brief_page_hit_recorded_earlier_is_never_listed_but_is_marked(
    test_db: psycopg.Connection[Any],
) -> None:
    _add_watch(test_db, "zephyr", MODE_LEXICAL)
    prior = _synced_brief_page(test_db)
    row = test_db.execute("SELECT id::text FROM saved_searches WHERE name = 'zephyr'").fetchone()
    assert row is not None
    test_db.execute(
        "INSERT INTO saved_search_hits (saved_search_id, document_id) VALUES (%s, %s)",
        (row[0], prior),
    )

    listed = hits_since(test_db, hours=24)
    view = unnotified_view(test_db)

    assert listed == []
    assert view.hits == [] and view.notes == []
    assert view.pending == frozenset({(row[0], prior)})
