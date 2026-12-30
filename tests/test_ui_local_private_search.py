"""Confidential search and single-job receipts on a literal loopback bind."""
from __future__ import annotations

import contextlib
import ipaddress
from dataclasses import replace
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.demo_identity import DEFAULT_DEMO_PORT, DEMO_DB_NAME
from brain.ui import server
from brain.ui.app import create_app
from brain.ui.context import UiContext

from .conftest import TEST_DATABASE_URL
from .test_ui_confidential_titles_gate import _make_doc

DOC = "e47335a6-b17e-4c0a-8b40-1274cdd3178d"
FLAG = "BRAIN_UI_SERVE_CONFIDENTIAL_TITLES"


@pytest.fixture
def local(monkeypatch: pytest.MonkeyPatch, fake_embedder: Any) -> Any:
    # Keep the real bind classification, with no listener or demo DB connection.
    monkeypatch.setattr(server, "preflight", lambda cfg: (False, ()))

    def build(
        host: str = "127.0.0.1", *, read_only: bool = False, demo: bool = False,
        resolved: str | None = None, include: bool = False, titles: bool = False,
        cfg: Config | None = None,
    ) -> UiContext:
        demo_url = f"postgresql://localhost:{DEFAULT_DEMO_PORT}/{DEMO_DB_NAME}"
        url = demo_url if demo else TEST_DATABASE_URL
        return server.build_context(
            cfg or Config(database_url=url, embedder="none", ui_serve_confidential_titles=titles),
            host=host, port=8765, read_only=read_only, token="", include_confidential=include,
            embedder=fake_embedder,
            resolved=(ipaddress.ip_address(resolved),) if resolved else None,
        )

    return build


def _client(ctx: UiContext) -> TestClient:
    return TestClient(create_app(ctx), base_url=ctx.allowed_origin)


@pytest.mark.parametrize(("kwargs", "allowed"), [
    ({}, True), ({"host": "::1"}, True),
    ({"host": "localhost", "resolved": "127.0.0.1"}, False),
    ({"host": "alias.invalid", "resolved": "::1", "include": True}, False),
    ({"host": "192.0.2.5", "include": True}, False),
    ({"host": "0.0.0.0", "include": True}, False),
    ({"read_only": True}, False), ({"demo": True}, False),
])
def test_capability_follows_bind(local: Any, kwargs: dict[str, Any], allowed: bool) -> None:
    response = _client(local(**kwargs)).get("/api/health")
    assert response.json()["private_search_available"] is allowed
    assert not response.json()["serve_confidential_titles"]


@pytest.mark.parametrize(("value", "available"), [
    (None, True), (" ", True), ("0", False), ("FaLsE", False), ("yes", True),
])
def test_operator_opt_out(
    local: Any, monkeypatch: pytest.MonkeyPatch, value: str | None, available: bool,
) -> None:
    if value is None:
        monkeypatch.delenv(FLAG, raising=False)
    else:
        monkeypatch.setenv(FLAG, value)
    ctx = local(cfg=Config.load())
    assert _client(ctx).get("/api/health").json()["private_search_available"] is available


@pytest.fixture
def seeded(test_db: psycopg.Connection[Any], fake_embedder: Any) -> Any:
    _make_doc(
        test_db, embedder=fake_embedder, doc_id=DOC, title="Copperleaf",
        vault_path="test/copperleaf.md", tags=["sealedtag"], sensitivity="confidential",
    )

    @contextlib.contextmanager
    def connect() -> Any:
        yield test_db

    return connect


@pytest.mark.parametrize("titles", [False, True])
def test_visible_then_hidden_before_ranking_and_facets(
    local: Any, seeded: Any, titles: bool,
) -> None:
    client = _client(replace(local(titles=titles), conn_factory=seeded))
    path = "/api/search?q=copperleaf"
    response = client.get(path + "&include_confidential=1")
    assert response.headers["cache-control"] == "no-store"
    shown = response.json()
    assert shown["results"][0]["id"] == DOC
    assert shown["results"][0]["sensitivity"] == "confidential"
    assert shown["results"][0]["snippet"]
    assert "sealedtag" in str(shown["facets"])
    assert shown["total_documents"] == shown["fts_count"] == 1
    for suffix in ["0", "false", "1&include_confidential=0", "0&include_confidential=1"]:
        hidden = client.get(path + "&include_confidential=" + suffix).json()
        assert hidden["results"] == []
        assert hidden["ranking"]["ranked_documents"] == 0
        assert hidden["total_documents"] == hidden["fts_count"] == 0
        assert "sealedtag" not in str(hidden)
    assert bool(client.get(path).json()["results"]) is titles
    if not titles:
        for route in ("tree", "facets"):
            listed = client.get(f"/api/{route}?include_confidential=1")
            assert listed.status_code == 200
            assert DOC not in listed.text and "sealedtag" not in listed.text


def test_network_cannot_opt_in_even_with_loopback_host(local: Any, seeded: Any) -> None:
    ctx = local(host="0.0.0.0", include=True)
    assert ctx.serve_confidential_bodies
    client = _client(replace(ctx, conn_factory=seeded, token="test"))
    path = "/api/search?q=copperleaf&include_confidential=1"
    assert client.get(path).status_code == 403
    response = client.get(path, headers={"Host": "127.0.0.1:8765", "X-Brain-UI-Token": "test"})
    assert response.status_code == 200
    assert response.json()["results"] == []
    assert "sealedtag" not in response.text


@pytest.mark.parametrize("kind", ["ingest.file", "ingest.paste", "ingest.inbox"])
def test_private_job_only_restores_the_opaque_id(local: Any, kind: str, seeded: Any) -> None:
    ctx = replace(local(), conn_factory=seeded)
    registry = ctx.jobs
    assert registry is not None
    result = dict(
        sensitivity="confidential", document_id=DOC, title="PrivateLabel", outcome="ingested",
        original_filename="PrivateLabel.md", vault_path="PrivateLabel.md",
        possible_duplicates=[{"document_id": "PrivateLabel", "sensitivity": "normal"}],
    )
    job = registry.submit(kind, lambda handle: result)
    assert registry.run_next()
    client = _client(ctx)
    detail = f"/api/jobs/{job.id}"
    opt = "?include_confidential=1"
    reply = client.get(detail + opt)
    assert reply.headers["cache-control"] == "no-store"
    assert reply.json()["result"]["document_id"] == DOC
    assert reply.json()["result"]["title_withheld"] is True
    assert "PrivateLabel" not in reply.text
    for path in [detail, detail + "?include_confidential=0", "/api/jobs" + opt]:
        assert DOC not in client.get(path).text
    for other in [local(host="192.0.2.8", include=True), local(read_only=True)]:
        response = _client(replace(other, jobs=registry, conn_factory=seeded)).get(detail + opt)
        assert response.status_code == 200
        assert DOC not in response.text
    unknown = registry.submit(kind, lambda handle: {**result, "sensitivity": None})
    assert registry.run_next()
    assert DOC not in client.get(f"/api/jobs/{unknown.id}" + opt).text


@pytest.mark.parametrize("include", ["0", "1"])
def test_missing_level_cannot_leak_a_hit(
    local: Any, seeded: Any, monkeypatch: pytest.MonkeyPatch, include: str,
) -> None:
    from brain.search import hybrid_search
    from brain.ui import routes_search

    def stale_search(conn: Any, **kwargs: Any) -> Any:
        # Simulate a row returned before its removal or reclassification.
        assert kwargs["sensitivity"] == ("normal" if include == "0" else None)
        kwargs["sensitivity"] = None
        return hybrid_search(conn, **kwargs)

    def now_missing(conn: Any, ids: list[str]) -> dict[str, str]:
        assert ids == [DOC]
        return {}

    monkeypatch.setattr(routes_search, "stored_sensitivity", now_missing)
    monkeypatch.setattr(routes_search, "hybrid_search", stale_search)
    client = _client(replace(local(), conn_factory=seeded))
    response = client.get(f"/api/search?q=copperleaf&include_confidential={include}")
    assert response.status_code == 503
    assert DOC not in response.text
    assert response.json()["error"]["code"] == "search_unavailable"
    assert "fts_count" not in response.json() and "total_documents" not in response.json()


def test_private_search_omits_query_telemetry(
    local: Any, seeded: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain import gaps

    calls = []
    monkeypatch.setattr(gaps, "record_search_query", lambda conn, **kw: calls.append(kw))
    client = _client(replace(local(), conn_factory=seeded, logging_enabled=True))
    for include in ("1", "0"):
        response = client.get(f"/api/search?q=copperleaf&include_confidential={include}")
        assert response.status_code == 200
        assert response.json()["session_id"] is None
        assert not calls
    # Legacy clients and ineligible binds still use their ordinary session.
    assert client.get("/api/search?q=public").json()["session_id"]
    network = _client(replace(local(host="192.0.2.8"), conn_factory=seeded, logging_enabled=True))
    for include in ("1", "0"):
        response = network.get(f"/api/search?q=normal&include_confidential={include}")
        assert response.json()["session_id"]
    assert [call["query"] for call in calls] == ["public", "normal", "normal"]
