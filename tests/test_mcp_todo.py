"""Recorded action items through the shared reader and its MCP wrapper."""

from __future__ import annotations

import uuid
from typing import Any

import psycopg
import pytest
from mcp.types import INTERNAL_ERROR, INVALID_PARAMS

from brain import action_lookup, mcp_server
from brain.ask_deadline import AskTimedOut
from brain.config import Config
from brain.mcp_compat import MCPError
from brain.mcp_tools.todo import brain_todo
from tests.conftest import TEST_DATABASE_URL, FakeEmbedder

DB = psycopg.Connection[Any]


@pytest.fixture(autouse=True)
def state(monkeypatch: pytest.MonkeyPatch) -> mcp_server._State:
    state = mcp_server._State(cfg=Config(database_url=TEST_DATABASE_URL), embedder=FakeEmbedder())
    monkeypatch.setattr(mcp_server, "_state", state)
    return state


def _seed(
    conn: DB,
    body: str,
    *,
    title: str = "Launch tasks",
    age: int = 0,
    confidential: bool = False,
    draft: bool = False,
    kind: str = "krisp",
    content_type: str = "krisp_action_items",
) -> str:
    source = conn.execute(
        "INSERT INTO sources (kind, external_id) VALUES (%s, %s) RETURNING id",
        (kind, str(uuid.uuid4())),
    ).fetchone()
    assert source
    row = conn.execute(
        "INSERT INTO documents (source_id, title, content, content_type, content_hash, "
        "draft, sensitivity, ingested_at) VALUES (%s, %s, %s, %s, %s, %s, %s, "
        "now() - %s * interval '1 day') RETURNING id::text",
        (
            source[0],
            title,
            body,
            content_type,
            str(uuid.uuid4()),
            draft,
            "confidential" if confidential else "normal",
            age,
        ),
    ).fetchone()
    assert row
    return str(row[0])


def test_only_visible_action_items_count_toward_limits(
    test_db: DB, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(action_lookup, "MAX_DOCUMENTS", 1)
    doc_id = _seed(test_db, "- [x] Prepared\n- [ ] Publish", age=2)
    _seed(test_db, "- [ ] Hidden", confidential=True)
    _seed(test_db, "- [ ] Unpublished", draft=True)
    _seed(test_db, "- [ ] Wrong source", kind="manual")
    _seed(test_db, "- [ ] Wrong type", content_type="transcript")
    result = brain_todo(limit=1)
    assert result["incomplete"] is False
    (item,) = result["items"]
    assert item["document_id"] == doc_id
    assert item["document_title"] == "Launch tasks"
    assert item["ingested_at"]
    assert item["text"] == "Publish"
    assert item["state"] == "open"


def test_closed_rows_recency_and_overflow(test_db: DB) -> None:
    _seed(test_db, "- [ ] Old", age=10)
    _seed(test_db, "- [X] Prepared\n* [ ] Publish")
    result = brain_todo(include_closed=True, since_days=2)
    assert [item["state"] for item in result["items"]] == ["done", "open"]
    assert result["incomplete"] is False
    limited = brain_todo(limit=1)
    assert [item["text"] for item in limited["items"]] == ["Publish"]
    assert limited["incomplete"] is True


def test_document_limit_is_explicit(test_db: DB, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(action_lookup, "MAX_DOCUMENTS", 1)
    _seed(test_db, "- [ ] Old", age=10)
    _seed(test_db, "- [x] Closed")
    assert brain_todo() == {"items": [], "incomplete": True}


def test_long_text_is_marked_and_bounded(test_db: DB) -> None:
    _seed(test_db, "- [ ] " + "a" * 600, title="b" * 300)
    result = brain_todo()
    assert result["incomplete"] is True
    (item,) = result["items"]
    assert len(item["text"]) <= 500
    assert len(item["document_title"]) <= 200


def test_oversized_note_is_skipped(test_db: DB) -> None:
    _seed(test_db, "- [ ] " + "x" * action_lookup.MAX_BODY_BYTES)
    assert brain_todo() == {"items": [], "incomplete": True}


@pytest.mark.nodb
@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0},
        {"limit": 51},
        {"since_days": -1},
        {"since_days": 36501},
        {"since_days": 0},
        {"include_closed": "false"},
        {"limit": True},
    ],
)
def test_invalid_arguments(kwargs: dict[str, Any]) -> None:
    with pytest.raises(MCPError) as exc:
        brain_todo(**kwargs)
    assert exc.value.error.code == INVALID_PARAMS


@pytest.mark.nodb
def test_retrieval_can_be_cancelled_before_sql() -> None:
    def stop() -> None:
        raise AskTimedOut("stop")

    with pytest.raises(AskTimedOut):
        action_lookup.find_actions(None, checkpoint=stop)  # type: ignore[arg-type]


def test_server_deadline_is_checked(test_db: DB, state: mcp_server._State) -> None:
    state.call_timeout_s = -1.0
    with pytest.raises(MCPError) as exc:
        brain_todo()
    assert exc.value.error.code == INTERNAL_ERROR
    assert "deadline" in str(exc.value)


@pytest.mark.nodb
def test_configured_row_ceiling(state: mcp_server._State) -> None:
    state.cfg = Config(database_url=TEST_DATABASE_URL, mcp_rows_max_limit=1)
    with pytest.raises(MCPError) as exc:
        brain_todo(limit=2)
    assert exc.value.error.code == INVALID_PARAMS
    assert "ceiling" in str(exc.value)
