"""The read-only meeting lookup exposes only dated, visible evidence."""
from __future__ import annotations

import json
from contextlib import nullcontext
from typing import Any

import psycopg
import pytest
from mcp.types import INTERNAL_ERROR, INVALID_PARAMS

from brain import mcp_server
from brain.config import Config
from brain.mcp_compat import MCPError
from brain.mcp_tools import meetings
from tests.conftest import FakeEmbedder
from tests.test_ask_latest_call import DB, _seed


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> mcp_server._State:
    state = mcp_server._State(
        cfg=Config(database_url="postgresql://unused/none"), embedder=FakeEmbedder()
    )
    monkeypatch.setattr(mcp_server, "_state", state)
    return state


@pytest.mark.nodb
@pytest.mark.parametrize("params", [
    {"since": "2025-02-29"}, {"until": "20250101"}, {"since": "2025-W01-1"},
    {"since": "2025-03-02", "until": "2025-03-01"},
    {"limit": 0}, {"limit": 11}, {"limit": True}, {"order": "desc"},
    {"topic": "   "}, {"person": "Speaker 1"}, {"person": "a" * 121},
    {"topic": "x" * 241}, {"topic": "a\x00b"},
])
def test_invalid_inputs_rejected_before_connecting(
    server: mcp_server._State, monkeypatch: pytest.MonkeyPatch, params: dict[str, Any],
) -> None:
    monkeypatch.setattr(mcp_server, "connect", lambda _: pytest.fail("unexpected DB access"))
    with pytest.raises(MCPError) as exc:
        meetings.brain_meetings(**params)
    assert exc.value.error.code == INVALID_PARAMS


@pytest.mark.nodb
def test_operator_limit_applies_before_db(
    server: mcp_server._State, monkeypatch: pytest.MonkeyPatch,
) -> None:
    server.cfg = Config(database_url="postgresql://unused/none", mcp_rows_max_limit=2)
    monkeypatch.setattr(mcp_server, "connect", lambda _: pytest.fail("unexpected DB access"))
    with pytest.raises(MCPError) as exc:
        meetings.brain_meetings(limit=3)
    assert exc.value.error.code == INVALID_PARAMS


@pytest.mark.nodb
def test_db_failure_is_redacted(
    server: mcp_server._State, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(url: str) -> None:
        raise psycopg.OperationalError("private connection details")

    monkeypatch.setattr(mcp_server, "connect", fail)
    with pytest.raises(MCPError) as exc:
        meetings.brain_meetings()
    assert exc.value.error.code == INTERNAL_ERROR
    assert "private connection details" not in str(exc.value)


@pytest.mark.nodb
def test_deadline_checked_during_scan(
    server: mcp_server._State, monkeypatch: pytest.MonkeyPatch,
) -> None:
    server.call_timeout_s = 5
    monkeypatch.setattr(mcp_server, "connect", lambda _: nullcontext(None))
    monkeypatch.setattr(meetings, "monotonic", iter([0, 0, 6]).__next__)

    def scan(conn: Any, query: Any, checkpoint: Any) -> None:
        checkpoint()
        pytest.fail("deadline did not stop the scan")

    monkeypatch.setattr(meetings, "find_meetings", scan)
    with pytest.raises(MCPError) as exc:
        meetings.brain_meetings()
    assert exc.value.error.code == INTERNAL_ERROR
    assert "deadline" in str(exc.value)


@pytest.mark.parametrize("hidden", [True, False])
def test_bounded_visible_evidence_only(
    test_db: DB, server: mcp_server._State, monkeypatch: pytest.MonkeyPatch, hidden: bool,
) -> None:
    server.hide_confidential = hidden
    monkeypatch.setattr(mcp_server, "connect", lambda _: nullcontext(test_db))
    first = _seed(test_db, "2025-01-02", topic="ZRX release")
    second = _seed(test_db, "2025-01-03", topic="ZRX " + "x" * 400,
                   speaker=None, participants=["Quill Finch"])
    _seed(test_db, "2025-01-01", topic="ZRX kickoff")
    _seed(test_db, "2025-01-04", topic="ZRX private", confidential=True)
    _seed(test_db, "2025-01-04", topic="ZRX draft", draft=True)
    _seed(test_db, "2025-01-04", topic="Other")
    _seed(test_db, "2025-01-05", topic="ZRX review")
    payload = meetings.brain_meetings(
        person="Quill", topic="ZRX", since="2025-01-02", until="2025-01-04",
        order="earliest", limit=3,
    )
    assert payload["status"] == "verified"
    a, b = payload["meetings"]
    assert a == {"document_id": first, "title": "ZRX release", "date": "2025-01-02",
                 "participant": "quill finch", "speaker": True, "truncated": False}
    assert b["document_id"] == second and not b["speaker"] and b["truncated"]
    assert len(b["title"]) == 300
    assert "Agenda" not in json.dumps(payload)


def test_no_arbitrary_winner_or_candidate_disclosure(
    test_db: DB, server: mcp_server._State, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_server, "connect", lambda _: nullcontext(test_db))
    _seed(test_db, "2025-01-02")
    _seed(test_db, "2025-01-02", speaker="Quill Forest")
    assert meetings.brain_meetings() == {"status": "unverified", "meetings": []}
    assert meetings.brain_meetings(person="Quill") == {"status": "ambiguous", "meetings": []}


def test_undated_matches_allow_dated_examples_without_asserting_order(
    test_db: DB, server: mcp_server._State, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mcp_server, "connect", lambda _: nullcontext(test_db))
    a = _seed(test_db, "2025-01-02", topic="Alpha")
    b = _seed(test_db, "2025-01-02", topic="Beta")
    c = _seed(test_db, "2025-01-01")
    _seed(test_db, None, topic="Undated")
    _seed(test_db, "invalid", topic="Invalid")
    for limit in (1, 2, 5):
        data = meetings.brain_meetings(limit=limit)
        assert data["status"] == "unverified" and data["incomplete"]
        assert "missing" in data["warning"] and "order" in data["warning"]
        assert "Undated" not in json.dumps(data) and "Invalid" not in json.dumps(data)
        ids = [row["document_id"] for row in data["meetings"]]
        assert len(ids) == min(limit, 3)
        assert set(ids[:2]) <= {a, b}
        if limit == 5:
            assert ids[-1] == c
    assert meetings.brain_meetings(topic="Alpha")["status"] == "verified"
    assert meetings.brain_meetings(person="Quill") == {"status": "unverified", "meetings": []}
    _seed(test_db, None, speaker="Quill Forest")
    assert meetings.brain_meetings(person="Quill", limit=3) == {
        "status": "ambiguous", "meetings": [],
    }
