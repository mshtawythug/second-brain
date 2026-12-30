"""Bounded request errors, graph revalidation and the outer HTTP response envelope."""

from __future__ import annotations

import asyncio
import json
import traceback
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from starlette.testclient import TestClient
from starlette.types import Message, Scope

from brain.ui import ask_service, ingest_schemas
from brain.ui.app import create_app
from brain.ui.errors import UiBadRequest
from brain.ui.routes_ask import parse_ask
from brain.ui.security import CSP

from . import test_ui_ask_modes as modes
from . import test_ui_security as guards
from .ui_ingest_support import ORIGIN, WRITE_HEADERS

CANARY = "SyntheticHiddenKey"
DB = psycopg.Connection[Any]


@pytest.mark.parametrize(
    "parser",
    [parse_ask, ingest_schemas.parse_file, ingest_schemas.parse_inbox, ingest_schemas.parse_paste],
)
def test_unknown_keys_are_never_echoed(parser: Any) -> None:
    extra = (
        {"extensions": frozenset(), "default_sensitivity": "normal"}
        if parser is ingest_schemas.parse_inbox
        else {}
    )
    with pytest.raises(UiBadRequest) as caught:
        parser({CANARY * 2048: {"x": CANARY}, "extra": CANARY}, **extra)
    assert caught.value.code == "unknown_field"
    assert CANARY not in str(caught.value) and len(str(caught.value)) < 100


@pytest.mark.parametrize("case", ["unknown", "nested", "non-utf8", "deep"])
def test_ask_input_rejections_stay_small(test_db: DB, tmp_path: Path, case: str) -> None:
    ctx = modes._ctx(test_db, tmp_path)
    data, code = {
        "unknown": (json.dumps({CANARY * 150: 1}).encode(), "unknown_field"),
        "nested": (
            json.dumps({"question": "一", "history": [{CANARY: 1}]}).encode(),
            "invalid_history",
        ),
        "non-utf8": (b'{"question":"\xff"}', "invalid_json"),
        "deep": (b"[" * 1600 + b"]" * 1599, "invalid_json"),
    }[case]
    response = TestClient(create_app(ctx), base_url=ORIGIN, raise_server_exceptions=False).post(
        "/api/ask",
        content=data,
        headers={**WRITE_HEADERS, "content-type": "application/json"},
    )
    assert response.status_code == 400 and response.json()["error"]["code"] == code
    assert len(response.content) < 220 and CANARY not in response.text
    assert ctx.jobs is not None and not ctx.jobs.run_next()


@pytest.mark.parametrize("mode", modes.GRAPH_MODES)
@pytest.mark.parametrize("failure", [False, True])
def test_config_can_expire_before_submit(
    test_db: DB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, failure: bool
) -> None:
    ctx = modes._ctx(test_db, tmp_path)
    client = modes._client(ctx)
    seen = []

    def probe(conn: Any) -> bool:
        seen.append(conn)
        if len(seen) == 1:
            return True
        if failure:
            raise psycopg.OperationalError(CANARY)
        return False

    monkeypatch.setattr(ask_service, "age_extension_available", probe)
    assert mode in client.get("/api/ask/config").json()["modes"]
    args: dict[str, Any] = {"question": "Δ?", "mode": mode}
    if failure:
        args["history"] = [{"question": "a", "answer": "b"}]
    r = client.post("/api/ask", json=args, headers=WRITE_HEADERS)
    assert r.status_code == 400 and r.json()["error"]["code"] == "mode_unavailable"
    assert CANARY not in r.text and len(r.content) < 220
    assert ctx.jobs is not None and not ctx.jobs.run_next()
    r = client.post("/api/ask", json={"question": "Δ?"}, headers=WRITE_HEADERS)
    assert r.status_code == 202 and len(seen) == 2


@pytest.mark.parametrize("case", ["host", "server", "token", "asset", "health", "media"])
def test_final_header_envelope(tmp_path: Path, caplog: pytest.LogCaptureFixture, case: str) -> None:
    ctx = guards._context(tmp_path, token="needed" if case == "token" else "")
    app = create_app(ctx)
    called = []

    async def fail(request: Request) -> Response:
        called.append(True)
        raise RuntimeError(CANARY)

    path = "/api/" + CANARY
    app.router.routes.insert(0, Route(path, fail))
    client = TestClient(app, base_url=guards.ORIGIN, raise_server_exceptions=False)
    request_path = {"asset": "/static/index.html", "health": "/api/health"}.get(case, path)
    if case == "media":
        r = client.post(path, headers={"origin": guards.ORIGIN, "content-type": "text/plain"})
    else:
        r = client.get(request_path, headers={"host": "invalid.example"} if case == "host" else {})
    assert bool(called) == (case == "server")
    assert (
        r.status_code
        == {"host": 400, "server": 500, "token": 403, "asset": 200, "health": 200, "media": 415}[
            case
        ]
    )
    assert r.headers.get_list("content-security-policy") == [CSP]
    assert r.headers.get_list("x-frame-options") == ["DENY"]
    assert r.headers.get_list("x-content-type-options") == ["nosniff"]
    assert r.headers.get_list("referrer-policy") == ["no-referrer"]
    assert r.headers.get_list("cache-control") == ["no-cache" if case == "asset" else "no-store"]
    if case == "server":
        assert r.json()["error"]["code"] == "internal_error"
        assert CANARY not in r.text and CANARY not in caplog.text


@pytest.mark.parametrize("cancelled", [True, False])
def test_partial_response_never_restarts(tmp_path: Path, cancelled: bool) -> None:
    app = create_app(guards._context(tmp_path))
    emitted: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b""}

    async def send(event: Message) -> None:
        emitted.append(event)

    class Stream:
        async def __call__(self, scope: Scope, receive: Any, send: Any) -> None:
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"part", "more_body": True})
            if cancelled:
                raise asyncio.CancelledError
            raise RuntimeError(CANARY)

    app.router.routes.insert(0, Route("/api/stream", Stream(), methods=["GET"]))
    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/stream",
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1")],
    }
    with pytest.raises(asyncio.CancelledError if cancelled else RuntimeError) as error:
        asyncio.run(app(scope, receive, send))
    assert len(emitted) == 2 and emitted[1]["body"] == b"part"
    assert dict(emitted[0]["headers"])[b"content-security-policy"] == CSP.encode()
    assert CANARY not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("bad", ["\ud800", "\0"])
@pytest.mark.parametrize("field", ["title", "body", "tags", "content_type"])
def test_note_edit_rejects_malformed_strings(field: str, bad: str) -> None:
    from brain.ui.schemas import parse_note_patch

    invalid = CANARY + bad
    with pytest.raises(UiBadRequest) as error:
        parse_note_patch({"body_hash": "a" * 64, field: [invalid] if field == "tags" else invalid})
    assert error.value.code == "invalid_" + field
    assert CANARY not in str(error.value)


@pytest.mark.parametrize("bad", ["\ud800", "\0"])
def test_invalid_body_never_replaces_note(
    test_db: DB, tmp_path: Path, bad: str, caplog: pytest.LogCaptureFixture
) -> None:
    ctx = modes._ctx(test_db, tmp_path)
    key = modes._seed(test_db)
    client = modes._client(ctx)
    url = "/api/notes/" + key
    note = client.get(url).json()
    headers = {**WRITE_HEADERS, "content-type": "application/json"}
    data = {"body_hash": note["body_hash"], "body": CANARY + bad}
    response = client.put(url, content=json.dumps(data).encode(), headers=headers)
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_body"
    assert CANARY not in response.text and CANARY not in caplog.text
    assert client.get(url).json()["body"] == note["body"]
    data["body"] = "Valid supplementary characters 🪐 𐀀"
    response = client.put(url, content=json.dumps(data).encode(), headers=headers)
    assert response.status_code == 200
    assert client.get(url).json()["body"] == data["body"]


def test_mirror_retry_rejects_unknown_fields(test_db: DB, tmp_path: Path) -> None:
    ctx = modes._ctx(test_db, tmp_path)
    client = modes._client(ctx)
    request = {"mirror_token": "1" * 32, CANARY * 1000: CANARY}
    r = client.post("/api/notes/abcdef/mirror/retry", json=request, headers=WRITE_HEADERS)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_mirror_token"
    assert len(r.content) < 220 and CANARY not in r.text


@pytest.mark.parametrize(
    ("field", "code"),
    [
        ("question", "invalid_question"),
        ("history", "invalid_history"),
        ("title", "invalid_title"),
        ("body", "invalid_body"),
        ("tags", "invalid_tags"),
        ("q", "invalid_query"),
        ("tag", "invalid_tag"),
        ("type", "invalid_type"),
        ("source", "invalid_source"),
    ],
)
def test_invalid_input_is_bounded(field: str, code: str) -> None:
    from brain.ui.schemas import SOURCE_FILTER_VALUES, parse_search_params

    invalid = CANARY * 100 if field == "source" else CANARY + "\0"
    with pytest.raises(UiBadRequest) as caught:
        if field == "history":
            parse_ask({"question": "Δ", "history": [{"question": "Δ", "answer": invalid}]})
        elif field == "question":
            parse_ask({"question": invalid})
        elif field in ("title", "body", "tags"):
            ingest_schemas.parse_paste(
                {"title": "Δ", "body": "📘", field: [invalid] if field == "tags" else invalid}
            )
        else:
            parse_search_params({"q": "Δ", field: invalid})
    assert caught.value.code == code
    assert CANARY not in str(caught.value) and len(str(caught.value)) < 220
    if field == "source":
        assert all(name in str(caught.value) for name in SOURCE_FILTER_VALUES)


def test_insert_and_search_accept_supplementary_text() -> None:
    from brain.ui.schemas import parse_search_params

    text = "🪐 𐀀"
    assert parse_search_params({"q": text}).query == text
    assert parse_ask({"question": text}).question == text
    assert ingest_schemas.parse_paste({"body": text, "title": text}).body == text


def test_note_lookup_error_omits_input(test_db: DB, tmp_path: Path) -> None:
    client = modes._client(modes._ctx(test_db, tmp_path))
    prefix = "ff" * 256
    missing = client.get("/api/notes/" + prefix)
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "note_not_found"
    assert prefix not in missing.text and len(missing.content) < 220


def test_missing_template_omits_input(test_db: DB, tmp_path: Path) -> None:
    client = modes._client(modes._ctx(test_db, tmp_path))
    create = client.post(
        "/api/notes", json={"title": "New", "template": CANARY}, headers=WRITE_HEADERS
    )
    assert create.status_code == 409 and create.json()["error"]["code"] == "sync_failed"
    assert CANARY not in create.text and str(tmp_path) not in create.text
