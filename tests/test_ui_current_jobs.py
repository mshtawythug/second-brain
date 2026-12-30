"""Retained UI jobs must still be permitted at disclosure time."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest

from brain.ui.jobs import Runner

from .test_ui_ask_routes import _ask, _Chat, _client, _ctx, _seed
from .ui_ingest_support import WRITE_HEADERS


def _runner(data: dict[str, Any]) -> Runner:
    return lambda _: data


def _change(db: psycopg.Connection[Any], doc: str, level: str) -> None:
    db.execute("UPDATE documents SET sensitivity=%s WHERE id=%s", (level, doc))


def test_current_parent_and_duplicate(test_db: psycopg.Connection[Any], tmp_path: Path) -> None:
    parent = _seed(test_db, "Parent token", "normal")
    child = _seed(test_db, "Child token", "normal")
    ctx = _ctx(test_db, tmp_path, local_private_access=True)
    client = _client(ctx)
    jobs = ctx.jobs
    assert jobs
    stored = dict(
        document_id=parent, title="Parent token", original_filename="Parent token.md",
        vault_path="Parent token.md", sensitivity="normal", outcome="ingested",
        possible_duplicates=[dict(document_id=child, title="Child token", sensitivity="normal")],
    )
    job = jobs.submit("ingest.file", _runner(stored))
    assert jobs.run_next()
    url = f"/api/jobs/{job.id}"
    assert child in client.get(url).text
    _change(test_db, child, "confidential")
    response = client.get(url)
    assert parent in response.text and child not in response.text
    assert response.json()["result"]["possible_duplicates"][0]["withheld"]
    _change(test_db, child, "normal")
    assert child not in client.get(url).text
    _change(test_db, parent, "confidential")
    for response in (client.get(url), client.get("/api/jobs"),
                     client.post(url + "/cancel", headers=WRITE_HEADERS, json={})):
        assert response.status_code == 200
        assert "token" not in response.text and parent not in response.text
    receipt = client.get(url + "?include_confidential=1")
    assert parent in receipt.text and "token" not in receipt.text
    assert parent not in client.get(url + "?include_confidential=1&include_confidential=1").text
    _change(test_db, parent, "normal")
    assert parent not in client.get(url + "?include_confidential=1").text
    unchanged = jobs.get(job.id).result
    assert unchanged and unchanged["title"] == "Parent token"


@pytest.mark.parametrize("cited", [True, False])
def test_current_ask(test_db: psycopg.Connection[Any], tmp_path: Path, cited: bool) -> None:
    doc = _seed(test_db, "Private token", "normal")
    answer = "Derived words" + (" [1]" if cited else "")
    ctx = _ctx(test_db, tmp_path, chat=_Chat([{"answer": answer}]), serve_confidential_bodies=False)
    client = _client(ctx)
    job = _ask(client, {"question": "quillbeam", "no_loop": True}).json()
    assert ctx.jobs and ctx.jobs.run_next()
    url = f"/api/jobs/{job['id']}"
    assert answer in client.get(url).text
    _change(test_db, doc, "confidential")
    r = client.get(url)
    assert doc not in r.text and answer not in r.text
    result = r.json()["result"]
    assert result["title_withheld"] and result["answer"] is None
    assert result["sub_queries"] is None and result["citations"] == []
    _change(test_db, doc, "normal")
    assert answer not in client.get(url).text


def test_managed_history_queued(test_db: psycopg.Connection[Any], tmp_path: Path) -> None:
    doc = _seed(test_db, "Previously permitted", "normal")
    chat = _Chat([{"answer": "First answer."}, {"queries": ["unused"]}])
    ctx = _ctx(test_db, tmp_path, chat=chat, serve_confidential_bodies=False)
    client = _client(ctx)
    job = _ask(client, {"question": "quillbeam", "no_loop": True}).json()
    assert ctx.jobs and ctx.jobs.run_next()
    follow = {"question": "And then?", "history_job_ids": [job["id"]],
              "history": [{"question": "quillbeam", "answer": "First answer."}]}
    response = _ask(client, follow)
    assert response.status_code == 202
    _change(test_db, doc, "confidential")
    assert ctx.jobs.run_next()
    assert len(chat._bodies) == 1
    assert _ask(client, follow).status_code == 400


def test_receipt_scope_does_not_create_permission(
    test_db: psycopg.Connection[Any], tmp_path: Path,
) -> None:
    from dataclasses import replace

    doc = _seed(test_db, "Original secret", "confidential")
    ctx = _ctx(test_db, tmp_path, local_private_access=True)
    client = _client(ctx)
    assert ctx.jobs
    data = dict(document_id=doc, sensitivity="confidential", title="Original secret",
                outcome="ingested")
    job = ctx.jobs.submit("ingest.paste", _runner(data))
    assert ctx.jobs.run_next()
    url = f"/api/jobs/{job.id}"
    assert doc not in client.get(url).text
    scoped = url + "?include_confidential=1"
    assert doc in client.get(scoped).text
    _change(test_db, doc, "normal")
    assert doc not in client.get(scoped).text
    assert doc not in client.get("/api/jobs").text
    # With explicit title permission, both classifications remain permitted.
    elevated = _client(replace(ctx, serve_confidential_titles=True))
    assert "Original secret" in elevated.get(url).text
    test_db.execute("UPDATE documents SET draft=true WHERE id=%s", (doc,))
    assert doc not in elevated.get(scoped).text
    test_db.execute("UPDATE documents SET draft=false WHERE id=%s", (doc,))
    assert doc not in elevated.get(url).text


def test_vault_reclassification(test_db: psycopg.Connection[Any], tmp_path: Path) -> None:
    from brain.vault.frontmatter import dump_frontmatter, parse_frontmatter
    from brain.vault.sync import sync_one_file

    from .conftest import FakeEmbedder

    ctx = _ctx(test_db, tmp_path)
    client = _client(ctx)
    assert ctx.jobs
    vault = tmp_path / "vault"
    path = vault / "notes" / "receipt.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(dump_frontmatter({"title": "Old heading"}, "Synthetic example\n"))

    def sync() -> None:
        report = sync_one_file(test_db, embedder=FakeEmbedder(), vault_path=vault, file_path=path)
        assert not report.errors

    sync()
    doc = str(parse_frontmatter(path.read_text())[0]["id"])
    job = ctx.jobs.submit("ingest.file", lambda _: dict(
        title="Old heading", document_id=doc, sensitivity="normal", outcome="skipped",
    ))
    assert ctx.jobs.run_next()
    url = f"/api/jobs/{job.id}"
    assert doc in client.get(url).text
    path.write_text(dump_frontmatter(
        {"id": doc, "title": "Changed", "sensitivity": "confidential"}, "Changed example\n"
    ))
    sync()
    assert doc not in client.get("/api/jobs").text
    assert "Old heading" not in client.get(url).text


def test_listing_batches_and_temporary_failure_is_recoverable(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from brain.ui import job_policy

    ctx = _ctx(test_db, tmp_path)
    assert ctx.jobs
    client = _client(ctx)
    doc = _seed(test_db, "Eligible title", "normal")
    peer = _seed(test_db, "Peer", "normal")
    data = dict(
        document_id=doc, title="Eligible title", sensitivity="normal", outcome="ingested",
        possible_duplicates=[{"document_id": peer, "sensitivity": "normal", "title": "Peer"}],
    )
    for _ in range(48):
        job = ctx.jobs.submit("ingest.file", _runner(data))
        assert ctx.jobs.run_next()
    for field, value in (("document_id", "invalid"), ("sensitivity", None)):
        bad = {**data, field: value, "title": "forbidden"}
        ctx.jobs.submit("ingest.inbox", _runner(bad))
        assert ctx.jobs.run_next()
    calls = []
    lookup = job_policy.lookup

    def spy(conn: Any, ids: set[str]) -> dict[str, str]:
        calls.append(ids)
        if len(calls) == 2:
            raise psycopg.OperationalError("synthetic restricted value")
        return lookup(conn, ids)

    monkeypatch.setattr(job_policy, "lookup", spy)
    listing = client.get("/api/jobs")
    assert "forbidden" not in listing.text and listing.text.count(doc) == 48
    assert calls == [{doc}]
    url = f"/api/jobs/{job.id}"
    failed = client.get(url)
    assert doc not in failed.text and peer not in failed.text
    assert "synthetic restricted value" not in failed.text + caplog.text
    assert peer in client.get(url).text
    assert calls[1:] == [{doc, peer}] * 2


@pytest.mark.parametrize("no_loop", [True, False])
def test_no_unproven_graph_text_or_evidence_on_wire(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    no_loop: bool,
) -> None:
    from brain import ask
    from brain.search import SearchResult

    doc = _seed(test_db, "Ranked note", "normal")
    stored = SearchResult(doc, "Ranked note", "manual", "Ranked snippet", 0.8, "note", [])
    prompts = []

    def chat(prompt: str, *, schema: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        prompts.append(prompt)
        if "sub_queries" in schema:
            return {"sub_queries": ["quillbeam"]}
        if "sufficient" in schema:
            return {"sufficient": True, "follow_up_queries": []}
        return {"answer": "Ranked answer [1]."}

    monkeypatch.setattr(ask, "_retrieve", lambda *a, **k: ([stored], "Unproven title", None))
    ctx = _ctx(test_db, tmp_path, chat=chat)
    client = _client(ctx)
    req = _ask(client, {"question": "quillbeam", "mode": "local", "no_loop": no_loop})
    assert ctx.jobs and ctx.jobs.run_next()
    url = f"/api/jobs/{req.json()['id']}"
    result = client.get(url)
    assert result.json()["state"] == "succeeded" and "Ranked answer" in result.text
    assert "Ranked note" in prompts[-1] and doc in result.text
    assert "Unproven title" not in str(prompts) + result.text
    assert "direct_source_ids" not in result.text and "evidence" not in result.text
    other = _seed(test_db, "Excluded", "confidential")
    test_db.execute("DELETE FROM documents WHERE id=%s", (other,))
    assert client.get(url).json() == result.json()


def test_follow_up_inherits_uncited_dependencies(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain import ask
    from brain.search import SearchResult

    doc = _seed(test_db, "Evidence", "normal")
    chat = _Chat([{"answer": "First."}, {"sub_queries": ["empty"]}, {"answer": "Second."},
                  {"answer": "Safe."}])
    ctx = _ctx(test_db, tmp_path, chat=chat, serve_confidential_bodies=False)
    assert ctx.jobs
    client = _client(ctx)
    source = SearchResult(doc, "Evidence", "manual", "Snippet", 0.8, "note", [])
    hits = iter([[source], [], []])
    monkeypatch.setattr(ask, "_retrieve", lambda *a, **k: (next(hits), "", None))
    first = _ask(client, {"question": "Original?", "no_loop": True}).json()["id"]
    assert ctx.jobs.run_next()
    history = [{"question": "Original?", "answer": "First."}]
    follow = dict(question="Follow?", history_job_ids=[first], history=history)
    invalid: list[dict[str, Any]] = [
        {"history_job_ids": ["a" * 32]}, {"history_job_ids": [first, first]},
        {"history_job_ids": []}, {"history_job_ids": None}, {"history_job_ids": ["not-an-id"]},
        {"history": [{"question": "Other?", "answer": "First."}]},
        {"history": [{"question": "Original?", "answer": "Other."}]},
    ]
    for bad in invalid:
        rejected = _ask(client, {**follow, **bad})
        assert rejected.status_code == 400 and "First." not in rejected.text
    child = _ask(client, follow).json()["id"]
    assert ctx.jobs.run_next()
    safe = _ask(client, {"question": "Other?", "no_loop": True}).json()["id"]
    assert ctx.jobs.run_next()
    assert "Second." in client.get(f"/api/jobs/{child}").text
    _change(test_db, doc, "confidential")
    assert "First." not in client.get(f"/api/jobs/{first}").text
    _change(test_db, doc, "normal")
    assert "Second." not in client.get(f"/api/jobs/{child}").text
    assert "Safe." in client.get(f"/api/jobs/{safe}").text


def test_direct_source_stricter_than_body_access(
    test_db: psycopg.Connection[Any], tmp_path: Path,
) -> None:
    from .test_ask_latest_call import QUESTION
    from .test_ask_latest_call import _seed as transcript

    doc = transcript(test_db, "2026-02-01")
    ctx = _ctx(test_db, tmp_path, serve_confidential_bodies=True)
    client = _client(ctx)
    req = _ask(client, {"question": QUESTION})
    assert ctx.jobs and ctx.jobs.run_next()
    url = f"/api/jobs/{req.json()['id']}"
    assert doc in client.get(url).text
    _change(test_db, doc, "confidential")
    result = client.get(url).json()["result"]
    assert result == dict(title_withheld=True, answer=None, citations=[], sub_queries=None)


def test_delayed_approval_cannot_restore_observed_denial(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain.ui import job_policy

    doc = _seed(test_db, "Late reply", "normal")
    ctx = _ctx(test_db, tmp_path)
    assert ctx.jobs
    client = _client(ctx)
    stored = dict(document_id=doc, title="Late reply", outcome="skipped", sensitivity="normal")
    job = ctx.jobs.submit("ingest.file", _runner(stored))
    assert ctx.jobs.run_next()
    url = f"/api/jobs/{job.id}"
    original = job_policy.lookup
    calls = 0

    def lagging(conn: Any, ids: set[str]) -> dict[str, str]:
        nonlocal calls
        calls += 1
        snapshot = original(conn, ids)
        if calls == 1:
            _change(test_db, doc, "confidential")
            assert doc not in client.get("/api/jobs").text
            _change(test_db, doc, "normal")
        return snapshot

    monkeypatch.setattr(job_policy, "lookup", lagging)
    assert doc not in client.get(url).text
    assert calls == 2


@pytest.mark.parametrize("kind", ["ingest.file", "ingest.paste", "ingest.inbox"])
def test_missing_receipt_never_opens(
    test_db: psycopg.Connection[Any], tmp_path: Path, kind: str,
) -> None:
    doc = _seed(test_db, "Original", "confidential")
    ctx = _ctx(test_db, tmp_path, local_private_access=True, serve_confidential_titles=True)
    client = _client(ctx)
    assert ctx.jobs
    data = dict(document_id=doc, title="Original", sensitivity="confidential",
                original_filename="Original.md", outcome="ingested")
    job = ctx.jobs.submit(kind, _runner(data))
    assert ctx.jobs.run_next()
    url = f"/api/jobs/{job.id}"
    assert doc in client.get(url).text
    test_db.execute("DELETE FROM documents WHERE id=%s", (doc,))
    for endpoint in (url, "/api/jobs"):
        for suffix in ("", "?include_confidential=1", "?include_confidential=0",
                       "?include_confidential=yes",
                       "?include_confidential=0&include_confidential=1"):
            reply = client.get(endpoint + suffix)
            assert reply.status_code == 200
            assert "Original" not in reply.text and doc not in reply.text


def test_opaque_id_requires_success_and_known_original(
    test_db: psycopg.Connection[Any], tmp_path: Path,
) -> None:
    ctx = _ctx(test_db, tmp_path, local_private_access=True)
    client = _client(ctx)
    assert ctx.jobs
    doc = _seed(test_db, "Sealed", "confidential")
    for kind, outcome, level in (
        ("other", "ingested", "confidential"), ("ingest.file", "unknown", "confidential"),
        ("ingest.file", "ingested", None), ("ingest.paste", "ingested", "bad"),
    ):
        data = dict(document_id=doc, title="Sealed", sensitivity=level, outcome=outcome)
        job = ctx.jobs.submit(kind, _runner(data))
        assert ctx.jobs.run_next()
        reply = client.get(f"/api/jobs/{job.id}?include_confidential=1")
        assert doc not in reply.text and "Sealed" not in reply.text
    queued = ctx.jobs.submit("ingest.file", lambda _: {})
    ctx.jobs.cancel(queued.id)
    assert client.get(f"/api/jobs/{queued.id}?include_confidential=1").json()["result"] is None


def test_ask_observes_all_direct_inputs_even_when_uncited(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import uuid

    from brain import ask

    first = _seed(test_db, "Source", "normal")
    second = _seed(test_db, "Supporting", "normal")
    answer = ask.AskResult(
        "Partial claim [1]", [ask.Citation(1, first, "Source", "krisp", "Evidence")],
        1, [], True, uuid.uuid4().hex, direct_source_ids=(first, second), used_chat=False,
        incomplete=True, action_items=True, meeting_suggestions=True,
    )
    monkeypatch.setattr(ask, "ask", lambda *a, **k: answer)
    ctx = _ctx(test_db, tmp_path, serve_confidential_bodies=True)
    client = _client(ctx)
    job = _ask(client, {"question": "Synthetic?"}).json()
    assert ctx.jobs and ctx.jobs.run_next()
    url = f"/api/jobs/{job['id']}"
    before = client.get(url)
    assert first in before.text and second not in before.text
    assert before.json()["result"]["meeting_suggestions"]
    _change(test_db, second, "confidential")
    result = client.get(url).json()["result"]
    assert result == dict(title_withheld=True, answer=None, citations=[], sub_queries=None)


def test_unknown_and_expired_history_share_safe_error(
    test_db: psycopg.Connection[Any], tmp_path: Path,
) -> None:
    from datetime import timedelta

    from .test_ui_ask_routes import _Clock
    from .ui_ingest_support import make_registry

    clock = _Clock()
    registry = make_registry(clock=clock, retain_for=timedelta(seconds=2))
    ctx = _ctx(test_db, tmp_path, chat=_Chat([{"answer": "Retained."}]), registry=registry)
    client = _client(ctx)
    job = _ask(client, {"question": "Question?", "no_loop": True}).json()
    assert registry.run_next()
    clock.now += timedelta(seconds=3)
    history = [{"question": "Question?", "answer": "Retained."}]
    responses = [
        _ask(client, dict(question="Next?", history=history, history_job_ids=[key]))
        for key in (job["id"], "1" * 32)
    ]
    assert all(r.status_code == 400 and "Retained." not in r.text for r in responses)
    assert responses[0].json() == responses[1].json()
    assert client.get(f"/api/jobs/{job['id']}?include_confidential=1").status_code == 404


def test_missing_readback_never_uses_requested_normal_level(
    test_db: psycopg.Connection[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from brain.ui import ingest_service

    ctx = _ctx(test_db, tmp_path, serve_confidential_titles=True, local_private_access=True)
    client = _client(ctx)
    assert ctx.jobs
    monkeypatch.setattr(ingest_service, "_read_back", lambda conn, doc: None)
    body = {"title": "Not authorized", "body": "Synthetic written content", "enrich": False}
    reply = client.post("/api/ingest/paste", headers=WRITE_HEADERS, json=body)
    job_id = reply.json()["id"]
    with caplog.at_level(logging.INFO, logger="brain.ui.ingest_service"):
        assert ctx.jobs.run_next()
    snap = ctx.jobs.get(job_id)
    assert snap.result and snap.result["document_id"] and snap.result["sensitivity"] is None
    secret = snap.result["document_id"]
    for path in ("/api/jobs", f"/api/jobs/{job_id}?include_confidential=1"):
        text = client.get(path).text
        assert secret not in text and "Not authorized" not in text
    assert secret not in caplog.text and "Not authorized" not in caplog.text


def test_private_parent_hides_public_candidate_even_after_opt_in(
    test_db: psycopg.Connection[Any], tmp_path: Path,
) -> None:
    parent = _seed(test_db, "Owner", "normal")
    peer = _seed(test_db, "Related", "normal")
    ctx = _ctx(test_db, tmp_path, local_private_access=True)
    client = _client(ctx)
    assert ctx.jobs
    job = ctx.jobs.submit("ingest.file", _runner(dict(
        document_id=parent, title="Owner", sensitivity="normal", outcome="ingested",
        possible_duplicates=[dict(document_id=peer, title="Related", sensitivity="normal")],
    )))
    assert ctx.jobs.run_next()
    _change(test_db, parent, "confidential")
    scoped = client.get(f"/api/jobs/{job.id}?include_confidential=1")
    assert parent in scoped.text and peer not in scoped.text and "Related" not in scoped.text
    assert scoped.json()["result"]["possible_duplicates"][0]["withheld"]
