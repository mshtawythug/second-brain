"""One timestamp format for a vault note's ``created`` / ``updated`` (UI-06, QA B36).

Before UI-06 a note carried two formats in the same two fields: creation
stamped a naive local time to the second (``2026-11-16T21:04:44``) and every
later bump stamped UTC with microseconds and an offset
(``2026-11-17T05:04:44.123456+00:00``). So a note created and then moved in
``brain ui`` held one of each. Every writer now goes through
:func:`brain.vault.timestamps.frontmatter_timestamp`: UTC, seconds, explicit
offset.

The formatter's own tests import it inside each test, so the per-writer tests
below fail on the FORMAT they find (the regression), not on a missing module.
"""
from __future__ import annotations

import os
import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

from brain import vault as vault_module
from brain.vault.frontmatter import (
    dump_frontmatter,
    parse_frontmatter,
    rewrite_sensitivity,
    rewrite_tags,
)

#: The one format: UTC, seconds precision, explicit ``+00:00`` offset.
FRONTMATTER_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://brain:brain@localhost:5434/second_brain_test",
)


def _assert_format(value: object) -> None:
    assert isinstance(value, str), f"{value!r} is not a string"
    assert FRONTMATTER_FORMAT.match(value), f"{value!r} is not UTC/seconds/+00:00"


@pytest.fixture
def utc_minus_eight() -> Iterator[None]:
    """Run with the process's local zone at UTC-8, no DST (``Etc/GMT+8``).

    Set and restored by hand rather than with ``monkeypatch``: ``time.tzset()``
    must run AFTER the variable is restored, and monkeypatch restores only once
    this fixture's own teardown has finished.
    """
    saved = os.environ.get("TZ")
    os.environ["TZ"] = "Etc/GMT+8"
    time.tzset()
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = saved
        time.tzset()


# ---------------------------------------------------------------------------
# The formatter
# ---------------------------------------------------------------------------


def test_a_naive_time_is_read_as_local_and_written_as_utc(utc_minus_eight: None) -> None:
    from brain.vault.timestamps import frontmatter_timestamp

    stamp = frontmatter_timestamp(datetime(2026, 11, 16, 21, 4, 44))

    assert stamp == "2026-11-17T05:04:44+00:00"


def test_an_aware_non_utc_time_is_converted_to_utc() -> None:
    from brain.vault.timestamps import frontmatter_timestamp

    pacific = timezone(timedelta(hours=-8))

    stamp = frontmatter_timestamp(datetime(2026, 11, 16, 21, 4, 44, tzinfo=pacific))

    assert stamp == "2026-11-17T05:04:44+00:00"


def test_an_aware_utc_time_drops_its_microseconds() -> None:
    from brain.vault.timestamps import frontmatter_timestamp

    stamp = frontmatter_timestamp(datetime(2026, 11, 17, 5, 4, 44, 123456, tzinfo=UTC))

    assert stamp == "2026-11-17T05:04:44+00:00"


def test_no_argument_means_now_in_utc() -> None:
    from brain.vault.timestamps import frontmatter_timestamp

    before = datetime.now(UTC).replace(microsecond=0)
    stamp = frontmatter_timestamp()
    after = datetime.now(UTC)

    _assert_format(stamp)
    assert before <= datetime.fromisoformat(stamp) <= after


# ---------------------------------------------------------------------------
# Every writer of `created` / `updated`
# ---------------------------------------------------------------------------


def test_note_builder_stamps_created_and_updated(utc_minus_eight: None) -> None:
    from brain.vault.note_builder import _build_note_text

    now = datetime(2026, 11, 16, 21, 4, 44)
    text, _doc_id = _build_note_text(
        "---\ntitle: x\n---\n\nmade {{datetime}}\n",
        title="Synthetic note",
        tags=[],
        today=now.date(),
        now=now,
    )
    fields, body = parse_frontmatter(text)

    assert fields["created"] == fields["updated"] == "2026-11-17T05:04:44+00:00"
    # `{{datetime}}` is body text, not a managed field: unchanged (local).
    assert "made 2026-11-16T21:04:44" in body


def test_write_vault_note_stamps_created_and_updated(tmp_path: Path) -> None:
    from brain.vault.note_builder import write_vault_note

    vault = tmp_path / "vault"
    vault_module.init_vault(vault)

    path, _doc_id = write_vault_note(vault_path=vault, title="Synthetic note", body="b\n")
    fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))

    _assert_format(fields["created"])
    _assert_format(fields["updated"])


def _seed(tmp_path: Path) -> Path:
    path = tmp_path / "note.md"
    path.write_text(
        dump_frontmatter(
            {"id": "abc", "title": "S", "tags": ["one"], "updated": "2020-01-01T00:00:00"},
            "b\n",
        ),
        encoding="utf-8",
    )
    return path


def test_rewrite_tags_bumps_updated_in_the_format(tmp_path: Path) -> None:
    path = _seed(tmp_path)

    assert rewrite_tags(path, ["two"]) is True

    fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
    _assert_format(fields["updated"])


def test_rewrite_sensitivity_bumps_updated_in_the_format(tmp_path: Path) -> None:
    path = _seed(tmp_path)

    assert rewrite_sensitivity(path, "confidential") is True

    fields, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
    _assert_format(fields["updated"])


def test_rename_frontmatter_rewrite_bumps_updated_in_the_format() -> None:
    from brain.vault.rename import _rewrite_source_frontmatter

    text = dump_frontmatter({"id": "abc", "title": "Old"}, "b\n")

    fields, _ = parse_frontmatter(_rewrite_source_frontmatter(text, new_title="New"))

    _assert_format(fields["updated"])


def test_daily_index_stamps_created_and_updated(tmp_path: Path) -> None:
    from brain.vault.daily_index import regenerate_daily_index

    daily = tmp_path / "daily" / "2026" / "2026-11-16.md"
    daily.parent.mkdir(parents=True)
    daily.write_text(dump_frontmatter({"title": "2026-11-16"}, "d\n"), encoding="utf-8")

    assert regenerate_daily_index(tmp_path) is True

    fields, _ = parse_frontmatter((tmp_path / "daily" / "index.md").read_text())
    _assert_format(fields["created"])
    _assert_format(fields["updated"])


def test_mcp_note_text_stamps_created_and_updated(utc_minus_eight: None) -> None:
    from brain.mcp_server import _build_note_file_text

    text = _build_note_file_text(
        body="b",
        template_text="---\ntitle: x\n---\n\nmade {{datetime}}\n",
        title="Synthetic note",
        document_id="00000000-0000-4000-8000-000000000001",
        tags=["source-mcp"],
        now=datetime(2026, 11, 16, 21, 4, 44),
        date_iso="2026-11-16",
        slug="synthetic-note",
    )
    fields, body = parse_frontmatter(text)

    assert fields["created"] == fields["updated"] == "2026-11-17T05:04:44+00:00"
    assert "made 2026-11-16T21:04:44" in body


@pytest.fixture
def mcp_vault(
    monkeypatch: pytest.MonkeyPatch,
    test_db: psycopg.Connection,  # noqa: ARG001 — fixture keeps schema fresh
    fake_embedder: object,
    tmp_path: Path,
) -> Path:
    """An MCP ``_State`` over the test DB, the fake embedder and a tmp vault,
    installed as ``tests/test_mcp_vault_tools.py``'s ``mcp_state`` does."""
    from brain import mcp_server
    from brain.config import Config

    vault = tmp_path / "vault"
    vault_module.init_vault(vault)
    state = mcp_server._State(
        cfg=Config(database_url=TEST_DATABASE_URL, vault_path=vault),
        embedder=fake_embedder,  # type: ignore[arg-type]
    )
    monkeypatch.setattr(mcp_server, "_state", state)
    return vault


def test_mcp_brain_note_new_stamps_created_and_updated(mcp_vault: Path) -> None:
    from brain import mcp_server

    payload = mcp_server.brain_note_new(title="Synthetic note", body="b")

    fields, _ = parse_frontmatter(Path(payload["source_path"]).read_text())
    _assert_format(fields["created"])
    _assert_format(fields["updated"])


def test_mcp_brain_daily_stamps_created_and_updated(mcp_vault: Path) -> None:
    from brain import mcp_server

    payload = mcp_server.brain_daily(date="2026-11-16")

    fields, _ = parse_frontmatter(Path(payload["source_path"]).read_text())
    _assert_format(fields["created"])
    _assert_format(fields["updated"])


# ---------------------------------------------------------------------------
# The QA sequence: create a note, then move it, as `brain ui` does
# ---------------------------------------------------------------------------


def test_a_note_created_then_moved_carries_one_format(
    test_db: psycopg.Connection, fake_embedder: object, tmp_path: Path
) -> None:
    """QA B36: created by the note builder, moved by ``apply_rename`` (the UI's
    move path, ``notes_service``), the note held two formats. Now one."""
    from brain.vault.note_builder import write_vault_note
    from brain.vault.rename import apply_rename, plan_rename
    from brain.vault.sync import sync_vault

    vault = tmp_path / "vault"
    vault_module.init_vault(vault)
    path, doc_id = write_vault_note(vault_path=vault, title="Synthetic note", body="b\n")
    sync_vault(test_db, embedder=fake_embedder, vault_path=vault)  # type: ignore[arg-type]

    op = plan_rename(
        test_db, vault_path=vault, document_id=doc_id,
        new_title="Synthetic note", new_folder="moved",
    )
    apply_rename(test_db, embedder=fake_embedder, vault_path=vault, op=op)  # type: ignore[arg-type]

    moved = vault / "moved" / path.name
    fields, _ = parse_frontmatter(moved.read_text(encoding="utf-8"))
    _assert_format(fields["created"])
    _assert_format(fields["updated"])
