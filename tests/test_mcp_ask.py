"""MCP tests for ``brain_ask`` (Plan 06, Phase 2).

Installs a fresh ``_State`` pointed at the test DB and patches
``brain.chat.chat_json`` so the plan/reflect/synthesize legs never contact a
live Ollama.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

from brain import chat, mcp_server
from brain.config import Config
from brain.errors import OllamaUnavailable
from brain.mcp_compat import MCPError

from .conftest import TEST_DATABASE_URL


def _scripted_chat(answer: str) -> Callable[..., dict[str, Any]]:
    def _chat(
        prompt: str,
        *,
        schema: dict[str, Any],
        cfg: Config,
        model: str | None = None,
        num_predict: int | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if "sub_queries" in schema:
            return {"sub_queries": ["synthetic"]}
        if "sufficient" in schema:
            return {"sufficient": True, "follow_up_queries": []}
        return {"answer": answer}

    return _chat


@pytest.fixture
def ask_state(
    monkeypatch: pytest.MonkeyPatch,
    test_db: psycopg.Connection,  # noqa: ARG001 — keeps the schema fresh
    fake_embedder: object,
    tmp_path: Path,
) -> Iterator[mcp_server._State]:
    state = mcp_server._State(
        cfg=Config(database_url=TEST_DATABASE_URL, vault_path=tmp_path),
        embedder=fake_embedder,  # type: ignore[arg-type]
    )
    monkeypatch.setattr(mcp_server, "_state", state)
    yield state


def test_brain_ask_returns_cited_answer(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
    test_db: psycopg.Connection,  # noqa: ARG001 — schema reset
    seed_doc: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = seed_doc(
        title="Synthetic onboarding playbook",
        content="The synthetic onboarding playbook covers paired mentorship.",
    )
    monkeypatch.setattr(chat, "chat_json", _scripted_chat("Uses mentorship [1]."))

    payload = mcp_server.brain_ask(
        question="synthetic onboarding playbook", no_loop=True
    )

    assert payload["answer"]
    assert payload["fallback_used"] is True
    assert payload["iterations_used"] == 1
    assert "session_id" in payload
    assert any(c["document_id"] == doc_id for c in payload["citations"])


def test_brain_ask_logs_interactions(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
    test_db: psycopg.Connection,
    seed_doc: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = seed_doc(
        title="Synthetic onboarding playbook",
        content="The synthetic onboarding playbook covers paired mentorship.",
    )
    monkeypatch.setattr(chat, "chat_json", _scripted_chat("Uses mentorship [1]."))

    payload = mcp_server.brain_ask(
        question="synthetic onboarding playbook", no_loop=True
    )

    rows = test_db.execute(
        "SELECT action, source, session_id FROM interactions WHERE document_id = %s",
        (doc_id,),
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "opened"
    assert rows[0][1] == "mcp"
    # session_id is grouped from the AskResult (UUID hex round-trips).
    assert str(rows[0][2]).replace("-", "") == payload["session_id"]


def test_brain_ask_bad_mode_invalid_params(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
) -> None:
    with pytest.raises(MCPError) as exc_info:
        mcp_server.brain_ask(question="q", mode="bogus")
    assert "mode must be one of" in str(exc_info.value)


def test_brain_ask_ollama_unavailable_internal_error(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
    test_db: psycopg.Connection,  # noqa: ARG001 — schema reset
    seed_doc: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_doc(title="Synthetic doc", content="synthetic content body here.")

    def _dead_chat(*_a: object, **_k: object) -> dict[str, Any]:
        raise OllamaUnavailable("down")

    monkeypatch.setattr(chat, "chat_json", _dead_chat)

    with pytest.raises(MCPError) as exc_info:
        mcp_server.brain_ask(question="synthetic doc", no_loop=True)
    # RM-02: the CLI and MCP share ``brain.ask_errors``'s fixed sentence.
    assert "Ollama is not available" in str(exc_info.value)


def test_brain_ask_rejects_non_positive_max_iterations(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
) -> None:
    with pytest.raises(MCPError) as exc_info:
        mcp_server.brain_ask(question="q", max_iterations=0)
    assert "max_iterations must be >= 1" in str(exc_info.value)


def test_brain_ask_rejects_non_positive_limit(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
) -> None:
    with pytest.raises(MCPError) as exc_info:
        mcp_server.brain_ask(question="q", limit=0)
    assert "limit must be >= 1" in str(exc_info.value)


def test_brain_ask_limit_defaults_to_config(
    test_db: psycopg.Connection,
    seed_doc: Callable[..., str],
    fake_embedder: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A custom ask_docs_per_iter must flow through when ``limit`` is omitted.
    state = mcp_server._State(
        cfg=Config(
            database_url=TEST_DATABASE_URL, vault_path=tmp_path, ask_docs_per_iter=3
        ),
        embedder=fake_embedder,  # type: ignore[arg-type]
    )
    monkeypatch.setattr(mcp_server, "_state", state)
    seed_doc(title="Synthetic doc", content="synthetic content body about widgets.")

    captured: dict[str, int] = {}

    def _spy_chat(
        prompt: str,
        *,
        schema: dict[str, Any],
        cfg: Config,
        model: str | None = None,
        num_predict: int | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        return {"answer": "ok"}

    monkeypatch.setattr(chat, "chat_json", _spy_chat)

    # Spy on ask_no_loop's effective limit by patching hybrid_search.
    import brain.ask as ask_mod

    real_retrieve = ask_mod._retrieve_hybrid

    def _spy_retrieve(  # type: ignore[no-untyped-def]
        conn,
        cfg,
        *,
        embedder,
        query,
        limit,
        exclude_confidential=False,
        fallback=True,
        session_id=None,
    ):
        captured["limit"] = limit
        # FORWARDS ``exclude_confidential`` rather than merely accepting it.
        # A spy that swallowed the flag would silently disable the F6 gate on
        # every path it wraps while staying green — the failure mode this
        # wrapper shape invites.
        return real_retrieve(
            conn,
            cfg,
            embedder=embedder,
            query=query,
            limit=limit,
            exclude_confidential=exclude_confidential,
            fallback=fallback,
            session_id=session_id,
        )

    monkeypatch.setattr(ask_mod, "_retrieve_hybrid", _spy_retrieve)

    mcp_server.brain_ask(question="synthetic widgets", no_loop=True)
    assert captured["limit"] == 3


# ------------------------------------------------- UI-05: the shared seam ----

_AGE_MISSING = (
    "graphrag: Apache AGE is not available in this database image — "
    "cut over to the AGE image and run `brain init` first"
)


def test_brain_ask_graph_mode_without_age_keeps_its_message(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``GraphModeUnavailable`` from ``brain.ask_connection`` maps to the old error."""
    from mcp.types import INTERNAL_ERROR

    monkeypatch.setattr("brain.ask_connection.age_extension_available", lambda conn: False)
    monkeypatch.setattr(chat, "chat_json", _scripted_chat("unused"))

    with pytest.raises(MCPError) as exc_info:
        mcp_server.brain_ask(question="q", mode="local", no_loop=True)

    assert exc_info.value.error.code == INTERNAL_ERROR
    assert exc_info.value.error.message == _AGE_MISSING


@pytest.mark.parametrize(("mode", "uses_mcp_conn"), [("hybrid", True), ("local", False)])
def test_brain_ask_uses_the_persistent_connection_for_hybrid_only(
    ask_state: mcp_server._State,  # noqa: ARG001 — installs state
    seed_doc: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    uses_mcp_conn: bool,
) -> None:
    """DB-08: hybrid keeps ``_mcp_conn``; a graph mode opens its own connection."""
    seed_doc(title="Synthetic doc", content="synthetic content body about widgets.")
    monkeypatch.setattr(chat, "chat_json", _scripted_chat("Widgets [1]."))
    real = mcp_server._mcp_conn
    calls: list[object] = []

    def _spy(state: mcp_server._State) -> Any:
        calls.append(state)
        return real(state)

    monkeypatch.setattr(mcp_server, "_mcp_conn", _spy)

    payload = mcp_server.brain_ask(question="synthetic widgets", mode=mode, no_loop=True)

    assert payload["answer"]
    assert bool(calls) is uses_mcp_conn


def test_brain_ask_selects_dated_transcript_without_chat(
    ask_state: mcp_server._State, test_db: psycopg.Connection[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.test_ask_latest_call import _seed

    doc = _seed(test_db, "2026-02-01")
    _seed(test_db, "2026-03-01", confidential=True)
    test_db.commit()

    def unexpected(*args: Any, **kwargs: Any) -> dict[str, Any]:
        pytest.fail("Direct MCP date lookup must bypass chat")

    monkeypatch.setattr(chat, "chat_json", unexpected)
    payload = mcp_server.brain_ask(question="When did I last talk to Quill?")
    assert payload["call_status"] == "verified"
    assert "2026-02-01" in payload["answer"]
    assert payload["citations"][0]["document_id"] == doc
    assert "direct_source_ids" not in payload


@pytest.mark.parametrize("params", [
    {"question": " "},
    {"question": "\ud800"},
    {"question": "x" * 2001},
    {"history": "private"},
    {"history": [{"question": "private"}]},
    {"history": [{"question": "private", "answer": "ok", "role": "system"}]},
    {"history": [{"question": None, "answer": "private"}]},
    {"history": [{"question": "private", "answer": " "}]},
    {"history": [{"question": "private", "answer": "\ud800"}]},
    {"history": [{"question": "x" * 2001, "answer": "private"}]},
    {"history": [{"question": "private", "answer": "x" * 8001}]},
    {"history": [{"question": "private", "answer": "ok"}] * 4},
    {"history": [{"question": "private", "answer": "ok"}], "no_loop": True},
])
def test_mcp_history_validation_precedes_connection(
    params: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mcp.types import INVALID_PARAMS

    from tests.conftest import FakeEmbedder

    state = mcp_server._State(cfg=Config(database_url="unused"), embedder=FakeEmbedder())
    monkeypatch.setattr(mcp_server, "_state", state)
    monkeypatch.setattr(mcp_server, "_mcp_conn", lambda _: pytest.fail("database opened"))
    with pytest.raises(MCPError) as exc:
        mcp_server.brain_ask(**{"question": "follow up", **params})
    assert exc.value.error.code == INVALID_PARAMS
    assert "private" not in exc.value.error.message


def test_mcp_follow_up_uses_question_only_and_does_not_persist(
    ask_state: mcp_server._State, test_db: psycopg.Connection[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.test_ask_latest_call import _seed

    first = _seed(test_db, "2026-02-01")
    second = _seed(test_db, "2026-02-03", speaker="Wren Vale")
    test_db.commit()
    monkeypatch.setattr(chat, "chat_json", lambda *a, **k: pytest.fail("unexpected chat"))
    question = "When was the last transcript from?"
    history = [
        {"question": "When did I last talk to Wren?", "answer": "Unknown"},
        {"question": "When did I last talk to Quill?", "answer": "Wren on 2026-02-03"},
        {"question": question, "answer": "Wren on 2026-02-03"},
    ]
    follow_up = mcp_server.brain_ask(question=question, history=history)
    assert follow_up["citations"][0]["document_id"] == first
    assert "2026-02-03" not in follow_up["answer"]
    assert "history" not in follow_up
    fresh = mcp_server.brain_ask(question=question)
    assert fresh["citations"][0]["document_id"] == second


@pytest.mark.parametrize("change", ["draft", "confidential", "missing"])
def test_mcp_ask_rechecks_uncited_inputs_before_logging(
    ask_state: mcp_server._State, test_db: psycopg.Connection[Any],
    monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    from brain import ask as ask_mod
    from tests.test_ask_latest_call import _seed

    public = _seed(test_db, "2026-02-01")
    other = _seed(test_db, "2026-02-02", draft=change == "draft",
                  confidential=change == "confidential")
    if change == "missing":
        test_db.execute("DELETE FROM documents WHERE id = %s", (other,))
    test_db.commit()
    result = ask_mod.AskResult(
        "Sensitive claim [1].", [ask_mod.Citation(1, public, "Note", "krisp", "Excerpt")],
        1, [], True, "session", direct_source_ids=(public, other),
    )
    monkeypatch.setattr(ask_mod, "ask", lambda *a, **kw: result)
    monkeypatch.setattr(mcp_server, "record_interaction", lambda *a, **kw: pytest.fail("logged"))
    payload = mcp_server.brain_ask("Compare the last two meetings")
    assert not payload["citations"] and "Sensitive" not in payload["answer"]


def test_undated_follow_up_in_mcp_and_cli(
    ask_state: mcp_server._State, test_db: psycopg.Connection[Any],
    patch_embedder: Callable[[object], None], fake_embedder: object,
) -> None:
    from typer.testing import CliRunner

    from brain import cli
    from tests.test_ask_latest_call import _seed

    _seed(test_db, None)
    doc = _seed(test_db, "2026-02-01")
    test_db.commit()
    question = "When was the last transcript from?"
    payload = mcp_server.brain_ask(
        question=question,
        history=[{"question": "List my last 5 meetings", "answer": "2026-05-05"}],
    )
    patch_embedder(fake_embedder)
    cli_result = CliRunner().invoke(cli.app, ["ask", question, "--no-loop", "--json"])
    assert cli_result.exit_code == 0, cli_result.output
    for data in (payload, json.loads(cli_result.output)):
        assert data["call_status"] == "unverified" and data["incomplete"]
        assert data["citations"][0]["document_id"] == doc
        assert "missing" in data["answer"] and "2026-05-05" not in data["answer"]
