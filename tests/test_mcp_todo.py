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
        {"include_suggestions": "false"},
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


def test_checklists_across_notes_exclude_examples_and_overridden_items(test_db: DB) -> None:
    _seed(test_db, "- [ ] Already resolved\n- [ ] Ship release", age=10)
    _seed(test_db, "- [ ] Not public", kind="manual", content_type="markdown", confidential=True)
    _seed(test_db, "- [ ] Not published", kind="manual", content_type="markdown", draft=True)
    _seed(test_db, "- [ ] Sample", kind="manual", title="Checklist template",
          content_type="markdown")
    doc = _seed(
        test_db,
        "    - [ ] Code\n\n~~~md\n- [ ] Fenced\n~~~\n\n> - [ ] Quoted\n\n"
        "## Examples\n- [ ] Example task\n### Nested\n- [ ] Nested sample\n"
        "## Deliverables\n- [ ] Ship   release\n- [x] Already resolved\n"
        "- [ ]\nUnrelated\n\nExample:\n- [ ] Shown for illustration",
        kind="manual", content_type="markdown", age=1,
    )
    prep = _seed(test_db, "* [ ] Review proposal", kind="manual", content_type="meeting-prep")
    result = brain_todo()
    assert [(r["text"], r["document_id"]) for r in result["items"]] == [
        ("Review proposal", prep), ("Ship   release", doc),
    ]
    assert not result["incomplete"]
    assert [r["state"] for r in brain_todo(include_closed=True)["items"]] == [
        "open", "open", "done",
    ]


def test_meeting_suggestions_have_a_separate_limit_and_unknown_state(test_db: DB) -> None:
    _seed(test_db, "- [ ] First\n- [ ] Second\n- [x] Prepared")
    body = (
        "## Background\n- Not an action\n~~~md\n## Action Items\n- Fenced\n~~~\n"
        "### Action Items\n- Prepared\n- First\n- Verify rollout\n- verify   rollout\n"
        "## Agenda\n- Other"
    )
    transcript = _seed(test_db, body + "\n" + "A" * 45000, content_type="transcript")
    _seed(test_db, body, confidential=True, content_type="transcript")
    _seed(test_db, body, draft=True, content_type="transcript")
    _seed(test_db, body, kind="manual", content_type="transcript")
    _seed(test_db, "## Action items\n- Old", age=30, content_type="transcript")
    assert "suggestions" not in brain_todo()
    result = brain_todo(include_suggestions=True, limit=1, since_days=5)
    assert [item["text"] for item in result["items"]] == ["First"]
    (suggestion,) = result["suggestions"]
    assert suggestion["state"] == "unknown" and suggestion["text"] == "Verify rollout"
    assert suggestion["document_id"] == transcript
    assert result["incomplete"]


def test_meeting_scan_does_not_crowd_out_manual_checklists(
    test_db: DB, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(action_lookup, "MAX_DOCUMENTS", 1)
    _seed(test_db, "- [ ] Read brief", age=10, kind="manual", content_type="markdown")
    _seed(test_db, "No checklist here", kind="manual", content_type="markdown")
    _seed(test_db, "## Action Items\n- Review", content_type="transcript")
    _seed(test_db, "## Action Items\n- Confirm", content_type="transcript")
    result = brain_todo(include_suggestions=True)
    assert result["items"][0]["text"] == "Read brief"
    assert result["incomplete"] and len(result["suggestions"]) == 1


def test_agent_tasks_link_the_actual_source_without_chat(
    test_db: DB, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain import chat

    monkeypatch.setattr(chat, "chat_json", lambda *args, **kwargs: pytest.fail("unexpected chat"))
    doc = _seed(test_db, "- [ ] Finalize", kind="manual", content_type="markdown")
    call = _seed(test_db, "### Action Items\n- Confirm shipping", content_type="transcript")
    tasks = mcp_server.brain_ask("What are my open action items?")
    assert "Finalize [1]" in tasks["answer"] and "shipping" not in tasks["answer"]
    assert tasks["citations"][0]["source_kind"] == "manual"
    assert tasks["citations"][0]["document_id"] == doc
    suggestions = mcp_server.brain_ask("List meeting action items")
    assert "unknown" in suggestions["answer"].lower()
    assert "Confirm shipping [1]" in suggestions["answer"]
    assert suggestions["citations"][0]["document_id"] == call


def test_limited_query_leaves_connection_ready_for_authorization(test_db: DB) -> None:
    for i in range(32):
        _seed(test_db, f"## Action items\n- Task {i}\n- Next {i}\n" + "a" * 220000,
              content_type="transcript")
    with test_db.transaction():
        rows, incomplete = action_lookup.find_actions(test_db, include_suggestions=True, limit=1)
        assert incomplete and len(rows) == 1
        assert test_db.execute("SELECT 1").fetchone() == (1,)
