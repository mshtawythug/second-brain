"""The Agent tab's HTTP contract (RM-18a): config, submit, listing, lens, retention.

Route tests on the 5434 database. Jobs run with ``run_next()`` on the test thread
(the client is never entered as a context manager, so the lifespan never starts
the worker), and the chat is a scripted ``ChatJson`` injected through
``UiContext.ask_runtime``: no Ollama. All data is synthetic.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.ask_history import MAX_HISTORY_ANSWER_CHARS, MAX_HISTORY_TURNS
from brain.ingest import ExtractedDoc, ingest_document
from brain.ui.app import create_app
from brain.ui.ask_service import ASK_KIND, ASK_RETAIN_FOR, MAX_QUESTION_CHARS, AskRuntime
from brain.ui.context import UiContext
from brain.ui.jobs import JobHandle, JobRegistry
from brain.ui.routes_jobs import lens_ask_result
from tests.conftest import FakeEmbedder
from tests.ui_ask_harness import LISTED_KEYS
from tests.ui_ingest_support import ORIGIN, WRITE_HEADERS, make_context, make_registry, make_vault

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


class _Chat:
    def __init__(self, bodies: list[dict[str, Any]]) -> None:
        self._bodies = list(bodies)

    def __call__(self, prompt: str, *, schema: dict[str, Any], **_: Any) -> dict[str, Any]:
        return dict(self._bodies.pop(0))


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _ctx(
    conn: psycopg.Connection[Any],
    tmp_path: Path,
    *,
    chat: Any = None,
    registry: JobRegistry | None = None,
    **overrides: Any,
) -> UiContext:
    runtime = AskRuntime(chat=chat or _Chat([]))
    ctx = make_context(
        conn, make_vault(tmp_path), embedder=FakeEmbedder(),
        jobs=registry or make_registry(), ask_runtime=runtime,
    )
    return dataclasses.replace(ctx, **overrides)


def _client(ctx: UiContext) -> TestClient:
    return TestClient(create_app(ctx), base_url=ORIGIN)


def _ask(client: TestClient, payload: Mapping[str, Any]) -> Any:
    return client.post("/api/ask", json=payload, headers=WRITE_HEADERS)


def _seed(conn: psycopg.Connection[Any], title: str, sensitivity: str) -> str:
    result = ingest_document(
        conn,
        embedder=FakeEmbedder(),
        doc=ExtractedDoc(
            title=title, content=f"{title} quillbeam body", content_type="note",
            source_path=None, metadata={},
        ),
        source_kind="manual",
        sensitivity=sensitivity,
    )
    assert result.document_id is not None
    return result.document_id


# ------------------------------------------------------------------ config --


def test_config_on_a_loopback_writable_server(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    payload = _client(_ctx(test_db, tmp_path)).get("/api/ask/config").json()

    assert payload == {
        "enabled": True,
        "reason": None,
        "max_question_chars": MAX_QUESTION_CHARS,
        "max_history_turns": MAX_HISTORY_TURNS,
        # UI-05: the 5434 test database is the AGE image, so every mode is offered.
        "modes": ["hybrid", "auto", "fuse", "local"],
        "graph_modes_reason": None,
    }


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"read_only": True}, "read_only"),
        ({"read_only": True, "ingest_enabled": False}, "read_only"),
        ({"ingest_enabled": False}, "requires_loopback"),
        ({"ask_runtime": None}, "jobs_unavailable"),
        ({"jobs": None}, "jobs_unavailable"),
        ({"ingest_runtime": None}, "jobs_unavailable"),
    ],
)
def test_config_names_why_ask_is_off(
    test_db: psycopg.Connection[Any], tmp_path: Path, overrides: dict[str, Any], reason: str
) -> None:
    payload = _client(_ctx(test_db, tmp_path, **overrides)).get("/api/ask/config").json()

    assert (payload["enabled"], payload["reason"]) == (False, reason)


# ------------------------------------------------------------------ submit --


def test_submit_is_202_and_the_job_succeeds_by_id(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    ctx = _ctx(test_db, tmp_path, chat=_Chat([{"answer": "Nothing on that."}]))
    client = _client(ctx)

    response = _ask(client, {"question": "  What about quillbeam?  ", "no_loop": True})

    assert response.status_code == 202
    snap = response.json()
    assert (snap["kind"], snap["state"], snap["result"]) == (ASK_KIND, "queued", None)
    assert ctx.jobs is not None and ctx.jobs.run_next()
    done = client.get(f"/api/jobs/{snap['id']}").json()
    assert done["state"] == "succeeded"
    assert done["result"]["answer"] == "Nothing on that."
    assert done["result"]["sub_queries"] == ["What about quillbeam?"]  # stripped
    assert done["result"]["title_withheld"] is False


def test_no_loop_defaults_to_false(test_db: psycopg.Connection[Any], tmp_path: Path) -> None:
    chat = _Chat([{"sub_queries": []}, {"answer": "None."}])
    ctx = _ctx(test_db, tmp_path, chat=chat)
    client = _client(ctx)

    snap = _ask(client, {"question": "q"}).json()
    assert ctx.jobs is not None and ctx.jobs.run_next()

    phases = [e["phase"] for e in client.get(f"/api/jobs/{snap['id']}").json()["events"]]
    assert phases[:2] == ["queued", "plan"]


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({}, "invalid_question"),
        ({"question": ""}, "invalid_question"),
        ({"question": "   "}, "invalid_question"),
        ({"question": 7}, "invalid_question"),
        ({"question": "x" * (MAX_QUESTION_CHARS + 1)}, "question_too_long"),
        ({"question": "q", "no_loop": "yes"}, "invalid_no_loop"),
        ({"question": "q", "model": "fuse"}, "unknown_field"),
        ({"question": "q", "mode": "bogus"}, "invalid_mode"),  # UI-05: "fuse" is a mode now
        ({"question": "q", "history": {}}, "invalid_history"),
        ({"question": "q", "history": ["q"]}, "invalid_history"),
        ({"question": "q", "history": [{"question": "a"}]}, "invalid_history"),
        ({"question": "q", "history": [{"question": "a", "answer": 7}]}, "invalid_history"),
        ({"question": "q", "history": [{"question": " ", "answer": "b"}]}, "invalid_history"),
        ({"question": "q", "history": [{"question": "a", "answer": ""}]}, "invalid_history"),
        ({"question": "q", "history": [{"question": "a", "answer": "b", "x": 1}]},
         "invalid_history"),
        ({"question": "q", "history": [{"question": "a" * (MAX_QUESTION_CHARS + 1),
                                        "answer": "b"}]}, "history_turn_too_long"),
        ({"question": "q", "history": [{"question": "a",
                                        "answer": "b" * (MAX_HISTORY_ANSWER_CHARS + 1)}]},
         "history_turn_too_long"),
        ({"question": "q", "no_loop": True, "history": [{"question": "a", "answer": "b"}]},
         "history_requires_loop"),
    ],
)
def test_a_bad_request_is_a_400_and_queues_nothing(
    test_db: psycopg.Connection[Any], tmp_path: Path, payload: dict[str, Any], code: str
) -> None:
    ctx = _ctx(test_db, tmp_path)
    response = _ask(_client(ctx), payload)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == code
    assert ctx.jobs is not None and ctx.jobs.run_next() is False


class _PlanRecorder:
    """Records the plan prompt; answers every step."""

    def __init__(self) -> None:
        self.plans: list[str] = []
        self.others: list[str] = []

    def __call__(self, prompt: str, *, schema: dict[str, Any], **_: Any) -> dict[str, Any]:
        if "sub_queries" in schema:
            self.plans.append(prompt)
            return {"sub_queries": ["quillbeam"]}
        self.others.append(prompt)
        if "sufficient" in schema:
            return {"sufficient": True, "follow_up_queries": []}
        return {"answer": "None."}


def _turns(count: int, answer_chars: int) -> list[dict[str, str]]:
    return [
        {"question": f"quillbeam question {n}", "answer": f"answer{n} " + "z" * answer_chars}
        for n in range(1, count + 1)
    ]


def test_the_server_caps_a_follow_ups_history_oldest_first(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    # The route test the ticket names. Five turns arrive; the server keeps the
    # newest three, then drops the oldest until 2,000 tokens fit (FakeEmbedder
    # counts four characters a token, so two 3,000-character answers fit, three do
    # not). The client is not trusted to have done either.
    chat = _PlanRecorder()
    ctx = _ctx(test_db, tmp_path, chat=chat)
    client = _client(ctx)

    snap = _ask(client, {"question": "And then?", "history": _turns(5, 3_000)})
    assert snap.status_code == 202
    assert ctx.jobs is not None and ctx.jobs.run_next()

    assert client.get(f"/api/jobs/{snap.json()['id']}").json()["state"] == "succeeded"
    (plan,) = chat.plans
    assert "Earlier in this conversation:" in plan
    for kept in (4, 5):
        assert f"Q: quillbeam question {kept}\n" in plan
    for dropped in (1, 2, 3):
        assert f"quillbeam question {dropped}\n" not in plan
    # RM-18c.D1: no later prompt sees any of it.
    assert chat.others
    assert not any("quillbeam question" in prompt for prompt in chat.others)


def test_parse_keeps_only_the_newest_turns() -> None:
    # Review rev-85 item 3: an AskSpec never holds more than the cap's turn count,
    # whatever arrived; the oldest go first, as ask's own cap would drop them.
    from brain.ui.routes_ask import parse_ask

    turns = _turns(5, 10)

    spec = parse_ask({"question": "q", "history": turns})

    assert [t.question for t in spec.history] == [t["question"] for t in turns[-3:]]
    assert len(spec.history) == MAX_HISTORY_TURNS


def test_the_log_counts_the_turns_kept_never_their_text(
    test_db: psycopg.Connection[Any], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    ctx = _ctx(test_db, tmp_path, chat=_PlanRecorder())
    caplog.set_level("INFO", logger="brain.ui.ask_service")

    assert _ask(_client(ctx), {"question": "q", "history": _turns(5, 10)}).status_code == 202
    assert ctx.jobs is not None and ctx.jobs.run_next()

    (line,) = [r.getMessage() for r in caplog.records if r.name == "brain.ui.ask_service"]
    # At most three reach the plan's token cap, which may drop more: "up to".
    assert "up to 3 earlier turns for the plan" in line
    assert "quillbeam" not in line


def test_a_fresh_ask_has_no_history_in_its_plan(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    chat = _PlanRecorder()
    ctx = _ctx(test_db, tmp_path, chat=chat)

    assert _ask(_client(ctx), {"question": "q"}).status_code == 202
    assert ctx.jobs is not None and ctx.jobs.run_next()

    (plan,) = chat.plans
    assert "Earlier in this conversation:" not in plan


def test_an_empty_history_is_no_history_even_with_no_loop(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    ctx = _ctx(test_db, tmp_path, chat=_Chat([{"answer": "None."}]))
    client = _client(ctx)

    snap = _ask(client, {"question": "q", "no_loop": True, "history": []})

    assert snap.status_code == 202
    assert ctx.jobs is not None and ctx.jobs.run_next()
    assert client.get(f"/api/jobs/{snap.json()['id']}").json()["state"] == "succeeded"


def test_three_maximal_turns_fit_under_the_wire_cap(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    # Worst case on the wire: every character an astral one, escaped as two \uXXXX.
    astral = "\U0001f600"
    turn = {"question": astral * MAX_QUESTION_CHARS, "answer": astral * MAX_HISTORY_ANSWER_CHARS}
    body = {"question": astral * MAX_QUESTION_CHARS, "history": [turn] * MAX_HISTORY_TURNS}

    response = _ask(_client(_ctx(test_db, tmp_path)), body)

    assert response.status_code == 202


def test_a_lone_surrogate_is_a_400(test_db: psycopg.Connection[Any], tmp_path: Path) -> None:
    # Valid JSON, invalid UTF-8: refused at submit, never a failed job.
    response = _client(_ctx(test_db, tmp_path)).post(
        "/api/ask", content=b'{"question": "\\ud800"}',
        headers={**WRITE_HEADERS, "Content-Type": "application/json"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_question"


def test_a_question_of_exactly_the_cap_is_accepted(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    response = _ask(_client(_ctx(test_db, tmp_path)), {"question": "x" * MAX_QUESTION_CHARS})

    assert response.status_code == 202


def test_a_body_over_the_wire_cap_is_a_413(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    from brain.ui.routes_ask import MAX_ASK_WIRE_BYTES

    response = _client(_ctx(test_db, tmp_path)).post(
        "/api/ask",
        content=b'{"question": "' + b"x" * MAX_ASK_WIRE_BYTES + b'"}',
        headers={**WRITE_HEADERS, "Content-Type": "application/json"},
    )

    assert response.status_code == 413


def test_read_only_is_refused_by_the_middleware(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    response = _ask(_client(_ctx(test_db, tmp_path, read_only=True)), {"question": "q"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "read_only"


def test_a_non_loopback_bind_is_refused(test_db: psycopg.Connection[Any], tmp_path: Path) -> None:
    ctx = _ctx(test_db, tmp_path, ingest_enabled=False)

    response = _ask(_client(ctx), {"question": "q"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ask_requires_loopback"
    assert ctx.jobs is not None and ctx.jobs.run_next() is False


@pytest.mark.parametrize("missing", ["ask_runtime", "jobs", "ingest_runtime"])
def test_a_missing_runtime_is_a_503(
    test_db: psycopg.Connection[Any], tmp_path: Path, missing: str
) -> None:
    response = _ask(_client(_ctx(test_db, tmp_path, **{missing: None})), {"question": "q"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "jobs_unavailable"


def test_a_queued_ask_can_be_cancelled_through_the_jobs_route(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    client = _client(_ctx(test_db, tmp_path))
    snap = _ask(client, {"question": "q"}).json()

    response = client.post(f"/api/jobs/{snap['id']}/cancel", json={}, headers=WRITE_HEADERS)

    assert response.status_code == 200
    assert response.json()["state"] == "cancelled"


# ------------------------------------------------------ the confidential lens --


@pytest.mark.parametrize("serve_bodies", [True, False])
def test_a_confidential_document_is_cited_only_when_bodies_are_served(
    test_db: psycopg.Connection[Any], tmp_path: Path, serve_bodies: bool
) -> None:
    sealed = _seed(test_db, "Sealed memo", "confidential")
    ctx = _ctx(
        test_db, tmp_path, chat=_Chat([{"answer": "It says so [1]."}]),
        serve_confidential_bodies=serve_bodies,
    )
    client = _client(ctx)

    snap = _ask(client, {"question": "quillbeam", "no_loop": True}).json()
    assert ctx.jobs is not None and ctx.jobs.run_next()
    result = client.get(f"/api/jobs/{snap['id']}").json()["result"]

    cited = [c["document_id"] for c in result["citations"]]
    if serve_bodies:
        assert cited == [sealed]
        assert result["citations"][0]["title"] == "Sealed memo"
        # The STORED level, read back (aud-79 A1): never assumed "normal".
        assert result["citations"][0]["sensitivity"] == "confidential"
        assert result["citations"][0]["withheld"] is False
    else:
        assert cited == []
        assert "Sealed memo" not in str(result)


def _crafted_ask(registry: JobRegistry, sensitivity: str | None) -> str:
    """An ask job whose result cites one document at ``sensitivity`` (None: unknown)."""
    citation = {
        "ref": 1, "document_id": "0" * 31 + "9", "title": "Sealed memo",
        "source_kind": "manual", "snippet": "sealed words", "sensitivity": sensitivity,
    }

    def runner(handle: JobHandle) -> Mapping[str, Any]:
        return {"answer": "Sealed words [1].", "citations": [citation],
                "sub_queries": ["sealed"], "fallback_used": False}

    snap = registry.submit(ASK_KIND, runner)
    registry.run_next()
    return snap.id


@pytest.mark.parametrize("sensitivity", ["confidential", None])
def test_the_lens_withholds_a_non_normal_citation_when_bodies_are_not_served(
    test_db: psycopg.Connection[Any], tmp_path: Path, sensitivity: str | None
) -> None:
    registry = make_registry()
    job_id = _crafted_ask(registry, sensitivity)
    client = _client(_ctx(test_db, tmp_path, registry=registry, serve_confidential_bodies=False))

    result = client.get(f"/api/jobs/{job_id}").json()["result"]

    assert "Sealed" not in str(result) and "sealed" not in str(result)
    # An unproven result cannot retain even a source kind on the wire.
    assert result["citations"] == []
    assert result["title_withheld"] and result["answer"] is None
    result = lens_ask_result(registry.get(job_id).result, serve_confidential_bodies=False)
    assert result
    (citation,) = result["citations"]
    assert citation["withheld"] is True
    assert (citation["document_id"], citation["title"], citation["snippet"]) == (None,) * 3
    assert (result["answer"], result["sub_queries"]) == (None, None)
    assert result["title_withheld"] is True


def test_the_lens_shows_every_citation_when_bodies_are_served(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    registry = make_registry()
    job_id = _crafted_ask(registry, "confidential")
    client = _client(_ctx(test_db, tmp_path, registry=registry, serve_confidential_bodies=True))

    result = client.get(f"/api/jobs/{job_id}").json()["result"]

    assert result["citations"] == [] and result["answer"] is None
    # Unit lens alone still honors explicit permission. The server also
    # requires provenance and live rows (covered by the seeded test above).
    result = lens_ask_result(registry.get(job_id).result, serve_confidential_bodies=True)
    assert result
    assert result["citations"][0]["title"] == "Sealed memo"
    assert result["citations"][0]["withheld"] is False
    assert result["answer"] == "Sealed words [1]."
    assert result["title_withheld"] is False


def test_the_lens_keeps_a_normal_citation_when_bodies_are_not_served() -> None:
    result = {"answer": "a [1]", "sub_queries": ("a",), "citations": (
        {"ref": 1, "document_id": "d", "title": "Open", "snippet": "s",
         "sensitivity": "normal"},)}

    lensed = lens_ask_result(result, serve_confidential_bodies=False)

    assert lensed is not None
    assert lensed["citations"][0]["title"] == "Open"
    assert lensed["answer"] == "a [1]"
    assert lensed["title_withheld"] is False


def test_the_lens_passes_none_through() -> None:
    assert lens_ask_result(None, serve_confidential_bodies=False) is None


# --------------------------------------------------- listing and retention --


def test_an_ask_is_listed_anonymously(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """UI-03, keeping A10: an ask is in the list, but never with the id that reads it."""
    ctx = _ctx(test_db, tmp_path)
    client = _client(ctx)
    ask = _ask(client, {"question": "q"}).json()
    paste = client.post(
        "/api/ingest/paste", json={"title": "T", "body": "b", "enrich": False},
        headers=WRITE_HEADERS,
    ).json()

    listing = client.get("/api/jobs")
    newest, oldest = listing.json()["jobs"]

    assert (newest["id"], newest["kind"]) == (paste["id"], "ingest.paste")
    assert oldest == {
        "id": None, "kind": ASK_KIND, "state": "queued", "cancellable": True,
        "cancel_requested": False, "created_at": ask["created_at"], "started_at": None,
        "finished_at": None, "error": None,
        "title": None, "document_id": None, "title_withheld": False,
    }
    assert ask["id"] not in listing.text  # A10: the list never discloses it
    assert client.get(f"/api/jobs/{ask['id']}").status_code == 200  # readable by id


#: Distinctive synthetic markers, so "absent from the listing" cannot pass by luck.
#: The question must retrieve the seeded note (its body says "quillbeam"), and a
#: second term would make the full-text leg AND it away.
_QUESTION = "quillbeam"
_ANSWER = "The zentrafin-answer is here [1]."
_CITED_TITLE = "Gorblesnatch ledger"


def test_a_finished_ask_is_listed_with_nothing_it_said_or_cited(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """A10 under UI-03: a SUCCEEDED and a FAILED ask are listed as bare anonymous entries.

    Neither the id that reads the result, nor the question, the answer or any part
    of a citation (title, snippet, document id) may reach ``GET /api/jobs``.
    """
    cited = _seed(test_db, _CITED_TITLE, "normal")
    # One scripted answer: the first ask succeeds, the second finds the chat empty and fails.
    ctx = _ctx(test_db, tmp_path, chat=_Chat([{"answer": _ANSWER}]))
    client = _client(ctx)
    assert ctx.jobs is not None
    succeeded_id = _ask(client, {"question": _QUESTION, "no_loop": True}).json()["id"]
    assert ctx.jobs.run_next()
    failed_id = _ask(client, {"question": _QUESTION, "no_loop": True}).json()["id"]
    assert ctx.jobs.run_next()
    by_id = {i: client.get(f"/api/jobs/{i}").json() for i in (succeeded_id, failed_id)}
    citation = by_id[succeeded_id]["result"]["citations"][0]
    # Anti-vacuity: every marker IS in the result readable by id, so it could leak.
    assert (by_id[succeeded_id]["state"], by_id[failed_id]["state"]) == ("succeeded", "failed")
    assert (citation["document_id"], citation["title"]) == (cited, _CITED_TITLE)
    assert citation["snippet"] and by_id[succeeded_id]["result"]["answer"] == _ANSWER

    listing = client.get("/api/jobs")
    entries = listing.json()["jobs"]

    assert [set(entry) for entry in entries] == [LISTED_KEYS, LISTED_KEYS]
    for entry, job_id in zip(entries, (failed_id, succeeded_id), strict=True):
        full = by_id[job_id]
        assert entry == {
            "id": None, "kind": ASK_KIND, "state": full["state"],
            "cancellable": False, "cancel_requested": False,
            "created_at": full["created_at"], "started_at": full["started_at"],
            "finished_at": full["finished_at"], "error": full["error"],
            "title": None, "document_id": None, "title_withheld": False,
        }
    assert entries[0]["error"] is not None  # the failed one carries only its fixed error
    for secret in (succeeded_id, failed_id, _QUESTION, "zentrafin-answer", _CITED_TITLE,
                   citation["snippet"], cited, cited.replace("-", "")):
        assert secret not in listing.text, secret


def test_an_ask_is_gone_by_id_after_its_retention_while_ingest_stays(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    clock = _Clock()
    registry = make_registry(clock=clock, retain_for_by_kind={ASK_KIND: ASK_RETAIN_FOR})
    ctx = _ctx(test_db, tmp_path, chat=_Chat([{"answer": "None."}]), registry=registry)
    client = _client(ctx)
    ask_id = _ask(client, {"question": "q", "no_loop": True}).json()["id"]
    registry.run_next()
    other = registry.submit("ingest.paste", lambda handle: {})
    registry.run_next()

    clock.now += ASK_RETAIN_FOR - timedelta(seconds=1)
    assert client.get(f"/api/jobs/{ask_id}").status_code == 200
    clock.now += timedelta(seconds=2)

    gone = client.get(f"/api/jobs/{ask_id}")
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "job_unknown"
    assert client.get(f"/api/jobs/{other.id}").status_code == 200


def test_an_ask_leaves_the_list_after_its_retention_while_ingest_stays(
    test_db: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """UI-03: the listing's bound is the registry's retention; no new knob."""
    clock = _Clock()
    registry = make_registry(clock=clock, retain_for_by_kind={ASK_KIND: ASK_RETAIN_FOR})
    ctx = _ctx(test_db, tmp_path, chat=_Chat([{"answer": "None."}]), registry=registry)
    client = _client(ctx)
    _ask(client, {"question": "q", "no_loop": True})
    registry.run_next()  # the ask finishes at the clock's start
    clock.now += timedelta(seconds=1)  # so the ingest is the newer of the two
    other = registry.submit("ingest.paste", lambda handle: {})
    registry.run_next()

    def kinds() -> list[str]:
        return [j["kind"] for j in client.get("/api/jobs").json()["jobs"]]

    clock.now += ASK_RETAIN_FOR - timedelta(seconds=2)
    assert kinds() == ["ingest.paste", ASK_KIND]
    clock.now += timedelta(seconds=2)

    assert kinds() == ["ingest.paste"]
    assert client.get("/api/jobs").json()["jobs"][0]["id"] == other.id


@pytest.mark.parametrize(("host", "enabled"), [("127.0.0.1", True), ("192.0.2.10", False)])
def test_build_context_wires_the_ask_runtime_and_its_retention(
    test_db: psycopg.Connection[Any], host: str, enabled: bool
) -> None:
    from brain.chat import chat_json
    from brain.config import Config
    from brain.ui.ask_service import ask_unavailable_reason
    from brain.ui.ingest_limits import RETAIN_FOR
    from brain.ui.server import build_context
    from tests.conftest import TEST_DATABASE_URL

    context = build_context(
        Config(database_url=TEST_DATABASE_URL, embedder="none"),
        host=host, port=8765, read_only=False,
        token="" if enabled else "tok-123", include_confidential=False, embedder=None,
    )

    assert context.ask_runtime is not None
    assert context.ask_runtime.chat is chat_json
    assert context.jobs is not None
    assert context.jobs.retention(ASK_KIND) == timedelta(minutes=10)
    assert context.jobs.retention("ingest.paste") == RETAIN_FOR
    assert (ask_unavailable_reason(context) is None) is enabled


def test_the_offered_modes_are_asks_modes() -> None:
    # ask_service spells them to keep brain.ask (and httpx) out of brain.ui.app's imports.
    from brain.ask import ASK_MODES as CLI_MODES
    from brain.ui.ask_service import ASK_MODES

    assert set(ASK_MODES) == CLI_MODES
