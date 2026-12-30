"""Synthetic transcript evidence through the ingest, Agent and UI job paths."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.ask import AskResult, ask, ask_no_loop
from brain.ask_history import AskTurn
from brain.config import Config
from brain.ingest import ExtractedDoc, ingest_document
from brain.ui.app import create_app
from tests.conftest import FakeEmbedder
from tests.test_ui_ask_wire_contract import _ctx, _SchemaChat
from tests.ui_ingest_support import ORIGIN, WRITE_HEADERS

QUESTION = "When was my last call with Quill Finch?"
NAME = "Quill Finch"
DB = psycopg.Connection[Any]


def _seed(
    conn: DB, date: str | None, *, speaker: str | None = NAME, source: str = "krisp",
    kind: str = "transcript", participants: list[str] | None = None,
    confidential: bool = False, draft: bool = False, topic: str = "Synthetic test",
) -> str:
    key = str(uuid.uuid4())
    meta: dict[str, Any] = {"participants": participants or []}
    if date is not None:
        meta["date"] = date
    label = f"**{speaker} | 00:22**\n" if speaker else ""
    doc = ExtractedDoc(title=topic, content=f"{label}Agenda for {key}",
                       source_path=None, content_type=kind, metadata=meta)
    row = ingest_document(conn, embedder=FakeEmbedder(), doc=doc, source_kind=source,
                          source_external_id=key,
                          sensitivity="confidential" if confidential else "normal")
    assert row.document_id
    if draft:
        conn.execute("UPDATE documents SET draft = TRUE WHERE id = %s", (row.document_id,))
    return row.document_id


def _ask(conn: DB, q: str = QUESTION, *, quick: bool = False) -> AskResult:
    chat = _SchemaChat()
    result = (ask_no_loop if quick else ask)(
        conn, Config(database_url="postgresql://unused/none"), question=q,
        embedder=FakeEmbedder(), chat=chat, limit=1,
    )
    assert chat.steps == []
    return result


@pytest.mark.parametrize("quick", [False, True])
def test_last_call_uses_event_date_not_title_relevance_or_ingest_time(
    test_db: DB, quick: bool,
) -> None:
    if quick:
        _seed(test_db, "2026-03-01", topic=QUESTION * 3)
    newest = _seed(test_db, "2026-04-12")
    if not quick:
        _seed(test_db, "2026-03-01", topic=QUESTION * 3)
    _seed(test_db, "2026-06-02", source="calendar", topic=QUESTION, participants=[NAME])
    _seed(test_db, "2026-06-03", source="gmail", topic="Out of office", participants=[NAME])
    _seed(test_db, "2026-06-04", kind="note", topic=QUESTION)
    _seed(test_db, "2026-06-05", speaker="Quill Other", topic=QUESTION, participants=[NAME])
    _seed(test_db, "2026-06-06", confidential=True)
    _seed(test_db, "2026-06-07", draft=True)
    result = _ask(test_db, quick=quick)
    assert result.to_dict()["call_status"] == "verified"
    assert result.answer == "The latest call I can verify from a transcript was on 2026-04-12 [1]."
    assert [(c.ref, c.document_id) for c in result.citations] == [(1, newest)]
    assert result.citations[0].source_kind == "krisp"
    assert result.sub_queries == [] and result.iterations_used == 1


@pytest.mark.parametrize("date", [None, "bad-date", "2026-06-16", "2026-06-16T14:00:00Z"])
def test_unknown_date_and_indistinguishable_day_cannot_be_ranked(
    test_db: DB, date: str | None,
) -> None:
    _seed(test_db, "2026-06-16")
    _seed(test_db, date)
    result = _ask(test_db)
    assert result.to_dict()["call_status"] == "unverified"
    assert result.citations == [] and "2026" not in result.answer


def test_rank_offsets_in_utc_and_allow_standard_transcript_participants(test_db: DB) -> None:
    winner = _seed(test_db, "2026-04-12T14:10:00-04:00", speaker=None, participants=[NAME])
    _seed(test_db, "2026-04-13T01:10:00+08:00")
    result = _ask(test_db, "When was my most recent meeting with quill finch?")
    assert result.citations[0].document_id == winner
    assert "2026-04-12 at 18:10 UTC [1]" in result.answer


def test_tied_instant_has_no_arbitrary_winner(test_db: DB) -> None:
    _seed(test_db, "2026-04-12T14:10:00-04:00")
    _seed(test_db, "2026-04-12T18:10:00Z")
    assert not _ask(test_db).citations


def test_first_name_ambiguous_no_candidates_leaked(test_db: DB) -> None:
    _seed(test_db, "2026-04-01", speaker="Quill Forest")
    _seed(test_db, "2026-04-02")
    result = _ask(test_db, "When was my last call with Quill?")
    assert result.to_dict()["call_status"] == "ambiguous"
    assert result.citations == [] and "quill" not in json.dumps(result.to_dict()).lower()


def test_no_private_or_placeholder_participant_evidence(test_db: DB) -> None:
    _seed(test_db, "2026-04-01", confidential=True)
    _seed(test_db, "2026-04-02", speaker="Speaker 1", topic=QUESTION)
    result = _ask(test_db)
    assert result.to_dict()["call_status"] == "unverified" and result.citations == []


def test_ui_result_directly_cites_the_matching_transcript(test_db: DB, tmp_path: Path) -> None:
    for _ in range(17):
        _seed(test_db, "2026-02-01")
    winner = _seed(test_db, "2026-04-12", speaker="finch@example.org")
    chat = _SchemaChat()
    ctx = _ctx(test_db, tmp_path, chat)
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    req = client.post("/api/ask", headers=WRITE_HEADERS,
                      json={"question": "When was my last call with finch@example.org?"})
    assert req.status_code == 202
    assert ctx.jobs and ctx.jobs.run_next()
    snapshot = client.get(f"/api/jobs/{req.json()['id']}").json()
    assert snapshot["state"] == "succeeded"
    assert [(e["phase"], e["done"], e["total"]) for e in snapshot["events"][1:]] == [
        ("retrieve", 1, 1), ("synthesize", 1, 1),
    ]
    response = snapshot["result"]
    assert response["call_status"] == "verified" and "2026-04-12 [1]" in response["answer"]
    citation, = response["citations"]
    assert citation["ref"] == 1 and citation["document_id"] == winner
    assert citation["withheld"] is False and chat.steps == []


@pytest.mark.parametrize("question", [
    "When was my last call with them?",
    "When was my last call with Quill and Finch?",
    "When was my last call with Quill before May?",
    "When was my last call with Quill Finch? Summarize it.",
])
def test_unrelated_or_contextual_question_retains_planner(test_db: DB, question: str) -> None:
    chat = _SchemaChat()
    result = ask(test_db, Config(database_url="postgresql://unused/none"), question=question,
                 embedder=FakeEmbedder(), chat=chat)
    assert "plan" in chat.steps and "call_status" not in result.to_dict()


def test_directory_collision_never_chooses_a_namesake_by_recency(test_db: DB) -> None:
    _seed(test_db, "2026-03-01")
    for email in ("finch@example.org", "finch2@example.org"):
        test_db.execute(
            "INSERT INTO directory_entries(display_name,email,source) VALUES(%s,%s,'contacts')",
            (NAME.lower(), email),
        )
    result = _ask(test_db)
    assert result.to_dict()["call_status"] == "ambiguous"
    assert not result.citations and "@" not in result.answer


@pytest.mark.parametrize("change", ["confidential", "missing"])
def test_job_never_returns_date_if_source_disappears_or_turns_private(
    test_db: DB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    from brain.ui import ask_service

    doc = _seed(test_db, "2026-04-12")
    ctx = _ctx(test_db, tmp_path, _SchemaChat())
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    req = client.post("/api/ask", headers=WRITE_HEADERS, json={"question": QUESTION})
    assert req.status_code == 202
    levels = {} if change == "missing" else {doc: "confidential"}
    monkeypatch.setattr(ask_service, "stored_sensitivity", lambda conn, ids: levels)
    assert ctx.jobs and ctx.jobs.run_next()
    response = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
    assert response["call_status"] == "unverified" and not response["citations"]
    assert doc not in json.dumps(response) and "2026" not in response["answer"]


def test_older_tie_does_not_hide_unambiguously_latest_call(test_db: DB) -> None:
    _seed(test_db, "2026-03-01")
    _seed(test_db, "2026-03-01")
    newest = _seed(test_db, "2026-03-04", speaker=None, participants=[NAME])
    result = _ask(test_db, "When was my last call with Quill?")
    assert result.citations[0].document_id == newest
    assert "listed" in result.answer
    assert "00:00" not in result.answer


@pytest.mark.parametrize("replacement", [
    "**Other Speaker | 00:05** Edited", "**Speaker 1 | 00:03** Edited", "New contents", "   ",
])
def test_stale_projected_speaker_does_not_survive_a_body_edit(
    test_db: DB, replacement: str,
) -> None:
    doc = _seed(test_db, "2026-05-01", participants=[NAME])
    test_db.execute("UPDATE documents SET content = %s WHERE id = %s", (replacement, doc))
    assert _ask(test_db).to_dict()["call_status"] == "unverified"


def test_current_speaker_beats_an_outdated_or_malformed_projection(test_db: DB) -> None:
    doc = _seed(test_db, "2026-05-01")
    test_db.execute(
        """UPDATE documents SET metadata = metadata || '{"_participant_keys": 1}'::jsonb
            WHERE id = %s""", (doc,),
    )
    assert _ask(test_db).citations[0].document_id == doc


def test_no_label_fallback_for_unidentified_speakers(test_db: DB) -> None:
    _seed(test_db, "2026-05-01", speaker="Speaker 2", participants=[NAME])
    assert not _ask(test_db).citations


@pytest.mark.parametrize("invalid", [
    "2026-04-12T12:34:56", "2026-W15-2", "2026-04-12 04:00", "2026-04-12T05:00+25:30",
])
def test_no_invented_timezone_or_unsupported_day(test_db: DB, invalid: str) -> None:
    _seed(test_db, invalid)
    result = _ask(test_db)
    assert result.to_dict()["call_status"] == "unverified" and not result.citations


def test_bounded_scan_refuses_to_guess_on_partial_evidence(
    test_db: DB, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain import latest_call

    _seed(test_db, "2026-04-12")
    _seed(test_db, "2026-04-14")
    monkeypatch.setattr(latest_call, "MAX_TRANSCRIPTS", 1)
    assert _ask(test_db).to_dict()["call_status"] == "unverified"


def test_checkpoint_during_retrieval_can_cancel_before_answer(test_db: DB) -> None:
    _seed(test_db, "2026-04-12")
    events: list[str] = []

    def cancel(step: str, iteration: int) -> None:
        events.append(step)
        if events.count("retrieve") == 2:
            raise RuntimeError("cancelled during evidence scan")

    with pytest.raises(RuntimeError, match="cancelled during evidence scan"):
        ask(test_db, Config(database_url="postgresql://unused/none"), question=QUESTION,
            embedder=FakeEmbedder(), chat=_SchemaChat(), on_step=cancel)
    assert "synthesize" not in events


def test_date_of_recorded_call_never_comes_from_future_event(test_db: DB) -> None:
    _seed(test_db, "2999-04-01")
    assert not _ask(test_db).citations


def test_only_an_exact_name_token_matches_and_rfc_offset_is_respected(test_db: DB) -> None:
    doc = _seed(test_db, "Wed, 11 Mar 2026 23:30:00 -0400")
    _seed(test_db, "2026-04-01", speaker="Quill Finchwood")
    result = _ask(test_db)
    assert result.citations[0].document_id == doc
    assert "2026-03-12 at 03:30 UTC [1]" in result.answer


@pytest.mark.parametrize("source", ["gmail", "calendar"])
def test_unscoped_directory_import_cannot_reveal_a_hidden_namesake(
    test_db: DB, source: str,
) -> None:
    doc = _seed(test_db, "2026-03-01")
    _seed(test_db, "2026-04-01", speaker="Quill Grove", confidential=True)
    test_db.execute(
        "INSERT INTO directory_entries(display_name,email,source) VALUES(%s,%s,'contacts')",
        (NAME.lower(), "finch@example.org"),
    )
    q = "When was my last call with Quill?"
    before = _ask(test_db, q)
    assert before.citations[0].document_id == doc
    test_db.execute(
        "INSERT INTO directory_entries(display_name,email,source) VALUES(%s,%s,%s)",
        (NAME.lower(), "namesake@example.org", source),
    )
    after = _ask(test_db, q)
    assert before.answer == after.answer and before.citations == after.citations


@pytest.mark.parametrize("no_loop", [False, True])
def test_graph_mode_still_requires_its_backend_for_explicit_question(
    test_db: DB, no_loop: bool,
) -> None:
    chat = _SchemaChat()
    with pytest.raises(ValueError, match="requires a graph backend"):
        ask(test_db, Config(database_url="postgresql://unused/none"), question=QUESTION,
            mode="auto", backend=None, no_loop=no_loop, embedder=FakeEmbedder(), chat=chat)
    assert chat.steps == []


def test_standalone_follow_up_never_takes_a_date_or_identity_from_history(test_db: DB) -> None:
    winner = _seed(test_db, "2026-04-12")
    _seed(test_db, "2026-04-13", speaker="Other Speaker")
    history = [AskTurn("When was my last call with Other Speaker?", "2026-04-13 [1]")]
    chat = _SchemaChat()
    result = ask(test_db, Config(database_url="postgresql://unused/none"), question=QUESTION,
                 history=history, embedder=FakeEmbedder(), chat=chat)
    assert chat.steps == [] and result.citations[0].document_id == winner
    assert "2026-04-12" in result.answer and "2026-04-13" not in result.answer
    with pytest.raises(ValueError, match="history needs the planning loop"):
        ask(test_db, Config(database_url="postgresql://unused/none"), question=QUESTION,
            no_loop=True, history=history, embedder=FakeEmbedder(), chat=chat)


@pytest.mark.parametrize("mode", ["hybrid", "auto", "fuse", "local"])
@pytest.mark.parametrize("quick", [True, False])
def test_conversation_date_uses_direct_evidence_in_every_mode(
    test_db: DB, mode: str, quick: bool,
) -> None:
    from brain.graph_rag.backends.age import AgeBackend

    class NoEmbedding(FakeEmbedder):
        def embed(self, texts: list[str], input_type: str = "document") -> list[list[float]]:
            raise AssertionError("Direct dates should not embed queries")

    winner = _seed(test_db, "2026-03-10")
    _seed(test_db, "2026-04-20", speaker="Other Speaker")
    chat = _SchemaChat()
    result = ask(
        test_db, Config(database_url="postgresql://unused/none"),
        question="When was the last time I talked to Quill?", mode=mode,
        backend=AgeBackend(), embedder=NoEmbedding(), chat=chat, no_loop=quick,
    )
    assert not chat.steps and result.citations[0].document_id == winner
    assert "2026-03-10" in result.answer


@pytest.mark.parametrize("suffix", ["", "?"])
def test_transcript_follow_up_ignores_fabricated_prior_answer(test_db: DB, suffix: str) -> None:
    doc = _seed(test_db, "2026-03-10")
    _seed(test_db, "2026-04-20", speaker="Other Speaker")
    chat = _SchemaChat()
    result = ask(
        test_db, Config(database_url="postgresql://unused/none"),
        question="When was the last transcript from" + suffix,
        history=[AskTurn("When did I last talk to Quill?", "Other Speaker on 2026-04-20")],
        embedder=FakeEmbedder(), chat=chat,
    )
    assert not chat.steps and result.citations[0].document_id == doc
    assert "2026-03-10" in result.answer


@pytest.mark.parametrize("question", [
    "What was my last call with Quill Finch about?",
    "When was my last call with Quill Finch about funding?",
    "What did I talk about in my last funding meeting?",
])
def test_focus_on_dated_meeting_without_a_planning_loop(test_db: DB, question: str) -> None:
    doc = _seed(test_db, "2026-03-10", topic="Funding review")
    chat = _SchemaChat()
    result = ask(
        test_db, Config(database_url="postgresql://unused/none"),
        question=question, embedder=FakeEmbedder(), chat=chat,
    )
    assert chat.steps in ([], ["synthesize"])
    assert result.citations[0].document_id == doc
    assert "direct_source_ids" not in result.to_dict()


def test_ui_rechecks_every_summary_input(
    test_db: DB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain.ui import ask_service

    doc = _seed(test_db, "2026-03-10", topic="ZRX review")
    ctx = _ctx(test_db, tmp_path, _SchemaChat())
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    req = client.post("/api/ask", headers=WRITE_HEADERS, json={
        "question": "What did I talk about in my last ZRX meeting?",
    })
    checked = []

    def missing(conn: DB, ids: list[str]) -> dict[str, str]:
        checked.extend(ids)
        return {}

    monkeypatch.setattr(ask_service, "stored_sensitivity", missing)
    assert ctx.jobs and ctx.jobs.run_next()
    response = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
    assert checked == [doc]
    assert response["call_status"] == "unverified"
    assert not response["citations"] and doc not in json.dumps(response)


@pytest.mark.parametrize("tasks", [True, False])
def test_agent_examples_return_linked_records_without_model(
    test_db: DB, tmp_path: Path, tasks: bool,
) -> None:
    from tests.test_mcp_todo import _seed as seed_tasks

    if tasks:
        doc = seed_tasks(test_db, "- [ ] Publish [88] draft\n- [x] Already done")
        seed_tasks(test_db, "- [ ] Secret", confidential=True)
        question = "What are my open action items?"
    else:
        doc = _seed(test_db, "2026-04-12")
        _seed(test_db, "2026-04-12", topic="Another same-day call")
        question = "List my last 5 meetings"
    chat = _SchemaChat()
    ctx = _ctx(test_db, tmp_path, chat)
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    req = client.post("/api/ask", headers=WRITE_HEADERS, json={"question": question})
    assert ctx.jobs and ctx.jobs.run_next()
    result = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
    assert not chat.steps and not result["used_chat"]
    assert doc in {c["document_id"] for c in result["citations"]}
    if tasks:
        assert "Publish draft [1]" in result["answer"]
        assert not any(word in result["answer"] for word in ("Secret", "done", "[88]"))
    else:
        assert len(result["citations"]) == 2 and "order" in result["answer"]


def test_quotes_stay_in_the_selected_meeting(test_db: DB) -> None:
    _seed(test_db, "2026-03-12", speaker="Wren")
    original = _seed(test_db, "2026-03-10")
    test_db.execute("UPDATE documents SET content = content || %s WHERE id = %s",
                    ("\n**Wren | 01:04**\nDiscuss hiring.", original))
    result = ask(
        test_db, Config(database_url="postgresql://unused/none"),
        question="What did Wren say?", embedder=FakeEmbedder(), chat=_SchemaChat(),
        history=[AskTurn("When did I last talk to Quill?", "Unknown")],
    )
    assert result.citations[0].document_id == original
    assert "Discuss hiring" in result.answer and "Agenda" not in result.answer


def test_no_match_for_earliest_transcript_is_scoped(test_db: DB) -> None:
    result = _ask(test_db, "When was the earliest transcript?")
    assert "latest" not in result.answer and "transcript" in result.answer


def test_ui_tasks_disclose_scope_and_log_once_per_document(
    test_db: DB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain.ui import ask_service
    from tests.test_mcp_todo import _seed as seed_tasks

    doc = seed_tasks(test_db, "- [ ] First\n- [ ] Second")
    opened: list[str] = []
    monkeypatch.setattr(ask_service, "record_ui_open", lambda conn, **kw: opened.append(
        kw["document_id"]
    ))
    ctx = _ctx(test_db, tmp_path, _SchemaChat())
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    req = client.post("/api/ask", headers=WRITE_HEADERS, json={
        "question": "What are my open tasks from the past 7 days?",
    })
    assert ctx.jobs and ctx.jobs.run_next()
    result = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
    assert "all owners" in result["answer"] and "ingested" in result["answer"]
    assert len(result["citations"]) == 2 and opened == [doc]


def test_ui_incomplete_empty_task_scan(test_db: DB, tmp_path: Path) -> None:
    from tests.test_mcp_todo import _seed as seed_tasks

    seed_tasks(test_db, "x" * 33000)
    ctx = _ctx(test_db, tmp_path, _SchemaChat())
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    req = client.post("/api/ask", headers=WRITE_HEADERS, json={"question": "List my tasks"})
    assert ctx.jobs and ctx.jobs.run_next()
    result = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
    assert result["incomplete"] and not result["citations"]


def test_ui_hides_transcript_returned_to_draft_after_retrieval(
    test_db: DB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain import ask as ask_mod

    doc = _seed(test_db, "2026-02-01")
    original = ask_mod.ask

    def returned_to_draft(conn: DB, *args: Any, **kwargs: Any) -> AskResult:
        result = original(conn, *args, **kwargs)
        assert result.citations
        conn.execute("UPDATE documents SET draft = TRUE WHERE id = %s", (doc,))
        return result

    monkeypatch.setattr(ask_mod, "ask", returned_to_draft)
    ctx = _ctx(test_db, tmp_path, _SchemaChat())
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    req = client.post("/api/ask", headers=WRITE_HEADERS, json={"question": QUESTION})
    assert ctx.jobs and ctx.jobs.run_next()
    result = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
    assert result["call_status"] == "unverified" and not result["citations"]
    assert doc not in json.dumps(result) and "2026" not in result["answer"]


def test_undated_global_transcript_candidates_and_list(test_db: DB) -> None:
    _seed(test_db, None, topic="Undated")
    newest = {_seed(test_db, "2025-02-03", topic=f"ZRX {idx} [99]") for idx in range(4)}
    older = _seed(test_db, "2025-02-01")
    for question, expected in [
        ("When was the last transcript from?", newest),
        ("When was the earliest transcript?", {older}),
        ("List my last 5 meetings", newest | {older}),
    ]:
        result = _ask(test_db, question, quick=True)
        assert result.incomplete and result.call_status == "unverified"
        assert result.to_dict()["incomplete"]
        assert "missing" in result.answer and "order" in result.answer
        assert "Undated" not in result.answer and "[99]" not in result.answer
        assert set(result.direct_source_ids) == expected
        assert {item.document_id for item in result.citations} == expected
    assert not _ask(test_db, QUESTION).citations


def test_ui_undated_matches_show_incomplete_even_without_candidates(
    test_db: DB, tmp_path: Path,
) -> None:
    _seed(test_db, None)
    ctx = _ctx(test_db, tmp_path, _SchemaChat())
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    for count in (0, 1):
        if count:
            _seed(test_db, "2025-03-09")
        req = client.post("/api/ask", headers=WRITE_HEADERS, json={
            "question": "List my last 5 meetings",
        })
        assert ctx.jobs and ctx.jobs.run_next()
        result = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
        assert result["incomplete"] and result["meeting_evidence"]
        assert result["call_status"] == "unverified" and not result["used_chat"]
        assert len(result["citations"]) == count and "missing" in result["answer"]


def test_ui_manual_open_tasks_and_unknown_meeting_suggestions(test_db: DB, tmp_path: Path) -> None:
    from tests.test_mcp_todo import _seed as seed_tasks

    note = seed_tasks(test_db, "- [ ] Schedule review", kind="manual", content_type="markdown")
    call = seed_tasks(test_db, "## Action Items\n- Draft summary", content_type="transcript")
    ctx = _ctx(test_db, tmp_path, _SchemaChat())
    client = TestClient(create_app(ctx), base_url=ORIGIN)
    for question, doc, source, line in [
        ("What are my open action items?", note, "manual", "Open · Schedule review [1]"),
        ("List meeting action items", call, "krisp", "Unknown · Draft summary [1]"),
    ]:
        req = client.post("/api/ask", headers=WRITE_HEADERS, json={"question": question})
        assert ctx.jobs and ctx.jobs.run_next()
        result = client.get(f"/api/jobs/{req.json()['id']}").json()["result"]
        assert line in result["answer"] and result["action_items"] and not result["used_chat"]
        assert result.get("meeting_suggestions", False) == (doc == call)
        (citation,) = result["citations"]
        assert citation["document_id"] == doc and citation["source_kind"] == source
        assert citation["sensitivity"] == "normal"
