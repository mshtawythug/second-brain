"""The Agent tab's retrieval modes (UI-05): the four ``brain ask`` modes, end to end.

``parse_ask`` takes an optional ``mode``; a graph mode is refused when this server
withholds confidential bodies (the graph is derived from every document, MCP's
rule); ``GET /api/ask/config`` offers what the database can run now and says why
not; and the runner opens its connection through ``brain.ask_connection``, so a
graph job passes its mode and an ``AgeBackend`` to ``ask``. Run on the 5434 test
database, which is the AGE image. The chat is scripted, the embedder fake, and
every document synthetic.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

import brain.ask as ask_module
from brain.ask_errors import describe_ask_failure
from brain.errors import GraphBackendError, GraphTenantError
from brain.graph_rag.backends import AgeBackend
from brain.ingest import ExtractedDoc, ingest_document
from brain.ui import ask_service
from brain.ui.app import create_app
from brain.ui.ask_service import ASK_MODES, AskRuntime, AskSpec, ask_failure, submit_ask
from brain.ui.context import UiContext
from brain.ui.errors import UiBadRequest
from brain.ui.routes_ask import parse_ask
from tests.conftest import FakeEmbedder
from tests.ui_ingest_support import ORIGIN, WRITE_HEADERS, make_context, make_registry, make_vault

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

GRAPH_MODES = ("auto", "fuse", "local")
ALL_MODES = ["hybrid", "auto", "fuse", "local"]


class _Chat:
    """Plan, reflect and synthesize, from the schema each call asks for."""

    def __call__(self, prompt: str, *, schema: dict[str, Any], **_: Any) -> dict[str, Any]:
        if "sub_queries" in schema:
            return {"sub_queries": ["quillbeam"]}
        if "sufficient" in schema:
            return {"sufficient": True, "follow_up_queries": []}
        return {"answer": "Quillbeam is covered [1]."}


def _ctx(conn: psycopg.Connection[Any], tmp_path: Path, **overrides: Any) -> UiContext:
    ctx = make_context(
        conn, make_vault(tmp_path), embedder=FakeEmbedder(), jobs=make_registry(),
        ask_runtime=AskRuntime(chat=_Chat()),
    )
    return dataclasses.replace(ctx, **overrides)


def _client(ctx: UiContext) -> TestClient:
    return TestClient(create_app(ctx), base_url=ORIGIN)


def _seed(conn: psycopg.Connection[Any]) -> str:
    result = ingest_document(
        conn,
        embedder=FakeEmbedder(),
        doc=ExtractedDoc(
            title="Quillbeam note", content="quillbeam body " * 30, content_type="note",
            source_path=None, metadata={},
        ),
        source_kind="manual",
    )
    assert result.document_id is not None
    return result.document_id


# ------------------------------------------------------------- parse_ask --


def test_the_offered_modes_are_asks_modes() -> None:
    # A local literal (brain.ask loads httpx, which brain.ui.app must not); pinned here.
    assert set(ASK_MODES) == ask_module.ASK_MODES
    assert ASK_MODES[0] == ask_module.HYBRID_MODE


def test_a_request_without_a_mode_is_hybrid() -> None:
    assert parse_ask({"question": "quillbeam?"}).mode == "hybrid"


@pytest.mark.parametrize("mode", ALL_MODES)
def test_parse_ask_accepts_each_mode(mode: str) -> None:
    assert parse_ask({"question": "quillbeam?", "mode": mode}).mode == mode


@pytest.mark.parametrize("mode", ["bogus", "", "Hybrid", None, 3, ["fuse"]])
def test_parse_ask_rejects_an_unknown_mode(mode: Any) -> None:
    with pytest.raises(UiBadRequest) as excinfo:
        parse_ask({"question": "quillbeam?", "mode": mode})

    assert excinfo.value.code == "invalid_mode"


def test_the_route_answers_400_invalid_mode(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    ctx = _ctx(test_db, tmp_path)

    response = _client(ctx).post(
        "/api/ask", json={"question": "quillbeam?", "mode": "bogus"}, headers=WRITE_HEADERS
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_mode"
    assert ctx.jobs is not None and ctx.jobs.run_next() is False


def test_an_invalid_mode_is_never_echoed_back(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """The 400 names the allowed modes, never the submitted value (PR #150 round 3)."""
    sentinel = "zq-echo-sentinel-7731"
    ctx = _ctx(test_db, tmp_path)

    response = _client(ctx).post(
        "/api/ask", json={"question": "quillbeam?", "mode": sentinel}, headers=WRITE_HEADERS
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_mode"
    assert sentinel not in response.text


@pytest.mark.parametrize("mode", GRAPH_MODES)
def test_a_graph_mode_is_refused_when_bodies_are_withheld(
    test_db: psycopg.Connection[Any], tmp_path: Path, mode: str
) -> None:
    ctx = _ctx(test_db, tmp_path, serve_confidential_bodies=False)

    response = _client(ctx).post(
        "/api/ask", json={"question": "quillbeam?", "mode": mode}, headers=WRITE_HEADERS
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "mode_unavailable"
    assert ctx.jobs is not None and ctx.jobs.run_next() is False


@pytest.mark.parametrize("mode", GRAPH_MODES)
def test_a_graph_mode_follow_up_is_refused_when_bodies_are_withheld(
    test_db: psycopg.Connection[Any], tmp_path: Path, mode: str
) -> None:
    """A follow-up (``history`` present) gets the same refusal as a fresh ask."""
    ctx = _ctx(test_db, tmp_path, serve_confidential_bodies=False)
    body = {
        "question": "and quillbeam?", "mode": mode,
        "history": [{"question": "quillbeam?", "answer": "Quillbeam is covered [1]."}],
    }

    response = _client(ctx).post("/api/ask", json=body, headers=WRITE_HEADERS)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "mode_unavailable"
    assert ctx.jobs is not None and ctx.jobs.run_next() is False


def test_hybrid_is_accepted_when_bodies_are_withheld(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    ctx = _ctx(test_db, tmp_path, serve_confidential_bodies=False)

    response = _client(ctx).post(
        "/api/ask", json={"question": "quillbeam?", "mode": "hybrid"}, headers=WRITE_HEADERS
    )

    assert response.status_code == 202


def test_a_graph_mode_is_accepted_and_run_when_bodies_are_served(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the route: the bodies flag, not the mode alone, decides (PR #150 review)."""
    _seed(test_db)
    calls = _spy_ask(monkeypatch)
    ctx = _ctx(test_db, tmp_path)
    assert ctx.serve_confidential_bodies is True
    assert ctx.jobs is not None

    response = _client(ctx).post(
        "/api/ask", json={"question": "quillbeam?", "mode": "fuse"}, headers=WRITE_HEADERS
    )

    assert response.status_code == 202
    assert ctx.jobs.run_next() is True
    done = ctx.jobs.get(response.json()["id"])
    assert done.state == "succeeded", done.error
    assert [call["mode"] for call in calls] == ["fuse"]
    assert isinstance(calls[0]["backend"], AgeBackend)


# ---------------------------------------------------------------- config --


def test_config_offers_every_mode_when_age_is_installable(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    payload = _client(_ctx(test_db, tmp_path)).get("/api/ask/config").json()

    assert payload["modes"] == ALL_MODES
    assert payload["graph_modes_reason"] is None


def test_config_offers_hybrid_only_without_age(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ask_service, "age_extension_available", lambda conn: False)

    payload = _client(_ctx(test_db, tmp_path)).get("/api/ask/config").json()

    assert (payload["modes"], payload["graph_modes_reason"]) == (["hybrid"], "age_unavailable")


def test_a_failed_probe_reports_age_unavailable_rather_than_failing(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _down(conn: Any) -> bool:
        raise psycopg.OperationalError("synthetic probe failure")

    monkeypatch.setattr(ask_service, "age_extension_available", _down)

    response = _client(_ctx(test_db, tmp_path)).get("/api/ask/config")

    assert response.status_code == 200
    payload = response.json()
    assert (payload["modes"], payload["graph_modes_reason"]) == (["hybrid"], "age_unavailable")
    assert payload["enabled"] is True


def test_config_withholds_graph_modes_with_bodies(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probed: list[object] = []

    def probe(conn: Any) -> bool:
        probed.append(conn)
        return True

    monkeypatch.setattr(ask_service, "age_extension_available", probe)

    payload = _client(_ctx(test_db, tmp_path, serve_confidential_bodies=False)).get(
        "/api/ask/config"
    ).json()

    assert (payload["modes"], payload["graph_modes_reason"]) == (
        ["hybrid"], "confidential_withheld",
    )
    assert probed == []  # no connection is opened to answer it


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"read_only": True}, "read_only"),
        ({"ingest_enabled": False}, "requires_loopback"),
        ({"jobs": None}, "jobs_unavailable"),
    ],
)
def test_config_never_probes_when_the_server_cannot_ask(
    test_db: psycopg.Connection[Any], tmp_path: Path, overrides: dict[str, Any], reason: str
) -> None:
    """No connection is opened to describe modes nobody can use (PR #150 review).

    The pinned-CSP security test reads this route with a connection that raises on
    any SQL; a probe there was a 500.
    """
    opened: list[str] = []

    def _refuse() -> Any:
        opened.append("connect")
        raise AssertionError("the config route must not connect when asking is off")

    ctx = _ctx(test_db, tmp_path, conn_factory=_refuse, **overrides)

    response = _client(ctx).get("/api/ask/config")

    assert response.status_code == 200
    payload = response.json()
    assert (payload["enabled"], payload["reason"]) == (False, reason)
    assert (payload["modes"], payload["graph_modes_reason"]) == (["hybrid"], "ask_unavailable")
    assert opened == []


def test_withheld_bodies_outrank_a_server_that_cannot_ask(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    ctx = _ctx(test_db, tmp_path, serve_confidential_bodies=False, jobs=None)

    payload = _client(ctx).get("/api/ask/config").json()

    assert payload["graph_modes_reason"] == "confidential_withheld"


# ---------------------------------------------------------------- runner --


def _spy_ask(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record what the runner passes to ``brain.ask.ask``, then run the real one."""
    real: Callable[..., Any] = ask_module.ask
    calls: list[dict[str, Any]] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(ask_module, "ask", spy)
    return calls


@pytest.mark.parametrize("mode", GRAPH_MODES)
def test_a_graph_job_passes_its_mode_and_a_backend_to_ask(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    _seed(test_db)
    calls = _spy_ask(monkeypatch)
    ctx = _ctx(test_db, tmp_path)
    assert ctx.jobs is not None

    snap = submit_ask(ctx, ctx.jobs, AskSpec(question="quillbeam?", no_loop=True, mode=mode))
    assert ctx.jobs.run_next() is True
    done = ctx.jobs.get(snap.id)

    assert done.state == "succeeded", done.error
    assert [call["mode"] for call in calls] == [mode]
    assert isinstance(calls[0]["backend"], AgeBackend)


def test_a_hybrid_job_passes_no_backend(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(test_db)
    calls = _spy_ask(monkeypatch)
    ctx = _ctx(test_db, tmp_path)
    assert ctx.jobs is not None

    snap = submit_ask(ctx, ctx.jobs, AskSpec(question="quillbeam?", no_loop=True))
    assert ctx.jobs.run_next() is True

    assert ctx.jobs.get(snap.id).state == "succeeded"
    assert [(call["mode"], call["backend"]) for call in calls] == [("hybrid", None)]


def test_a_graph_job_without_age_fails_graph_unavailable(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The image may change after the config was read: a fixed message, no exception text."""
    monkeypatch.setattr("brain.ask_connection.age_extension_available", lambda conn: False)
    ctx = _ctx(test_db, tmp_path)
    assert ctx.jobs is not None

    snap = submit_ask(ctx, ctx.jobs, AskSpec(question="quillbeam?", no_loop=True, mode="fuse"))
    assert ctx.jobs.run_next() is True
    done = ctx.jobs.get(snap.id)

    assert done.state == "failed"
    assert done.error is not None
    assert done.error.code == "graph_unavailable"
    assert done.error.message == ask_failure(_graph_unavailable()).message


def _graph_unavailable() -> Exception:
    from brain.ask_connection import GraphModeUnavailable

    return GraphModeUnavailable("synthetic detail that must not be shown")


def test_graph_unavailable_never_quotes_the_exception() -> None:
    error = ask_failure(_graph_unavailable())

    assert error.code == "graph_unavailable"
    assert "synthetic detail" not in error.message
    assert error.message


@pytest.mark.parametrize("exc_type", [GraphBackendError, GraphTenantError])
def test_a_graph_leg_failure_is_graph_failed_with_the_cli_sentence(
    exc_type: type[Exception],
) -> None:
    """The CLI and MCP say "graph retrieval failed"; the tab says it too (PR #150 review)."""
    exc = exc_type("synthetic detail that must not be shown")

    error = ask_failure(exc)

    assert error.code == "graph_failed"
    assert error.message == describe_ask_failure(exc)
    assert error.message.startswith("graph retrieval failed")
    assert "synthetic detail" not in error.message

