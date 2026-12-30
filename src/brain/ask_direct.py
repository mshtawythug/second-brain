"""Direct meeting and task answers selected before general search planning."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import psycopg

from .action_lookup import find_actions
from .ask import HYBRID_MODE, AskResult, ChatJson, Citation, OnStep, _step
from .ask_history import AskTurn
from .citations import strip_dangling_citations
from .latest_call import AMBIGUOUS, UNVERIFIED
from .meeting_answer import answer_meetings, meeting_list
from .meeting_evidence import find_meetings
from .meeting_intent import resolve_intent

if TYPE_CHECKING:
    from .config import Config
    from .graph_rag.backends.base import GraphBackend

_TASKS = re.compile(
    r"(?:what are|list|show(?: me)?|find|give me) (?:my |our |the )?"
    r"(?:(?P<state>open |pending |outstanding |all )?(?:tasks|action items|todos|to-dos)"
    r"|(?P<suggestions>meeting (?:action items|suggestions|tasks)))"
    r"(?: (?:from |in )?the (?:past|last) (?P<days>[1-9]\d{0,3}) days)?[?.]?",
    re.I,
)


def _task_result(
    conn: psycopg.Connection[Any],
    match: re.Match[str],
    on_step: OnStep | None,
) -> AskResult:
    _step(on_step, "retrieve", 1)
    suggestions = bool(match["suggestions"])
    rows, partial = find_actions(
        conn,
        include_closed=(match["state"] or "").lower() == "all ",
        since_days=int(match["days"]) if match["days"] else None,
        limit=10,
        include_suggestions=suggestions,
        checkpoint=lambda: _step(on_step, "retrieve", 1),
    )
    _step(on_step, "synthesize", 1)
    scope = "Recorded tasks for all owners, including unassigned items."
    if suggestions:
        rows = [row for row in rows if row.state == "unknown"]
        scope = "Meeting suggestions for all owners. Completion status is unknown."
    if match["days"]:
        scope += f" Limited to notes ingested in the past {match['days']} days."
    else:
        scope += " Most recently ingested notes first."
    lines = [scope]
    if not rows:
        lines.append("I found no matching items in the notes I checked.")
    citations = []
    for ref, row in enumerate(rows, 1):
        text = strip_dangling_citations(row.text, 0)
        lines.append(f"{row.state.capitalize()} · {text} [{ref}]")
        citations.append(Citation(ref, row.document_id, row.document_title, row.source_kind, text))
    if partial:
        lines.append("Partial results. Some notes or items exceeded the display limits.")
    return AskResult(
        answer="\n".join(lines),
        citations=citations,
        iterations_used=1,
        sub_queries=[],
        fallback_used=True,
        session_id=uuid.uuid4().hex,
        used_chat=False,
        action_items=True,
        meeting_suggestions=suggestions,
        direct_source_ids=tuple(dict.fromkeys(row.document_id for row in rows)),
        incomplete=partial,
    )


def direct_result(
    conn: psycopg.Connection[Any],
    cfg: Config,
    question: str,
    chat: ChatJson,
    mode: str,
    backend: GraphBackend | None,
    on_step: OnStep | None,
    turns: Sequence[AskTurn] = (),
) -> AskResult | None:
    """Return None when the ordinary search planner should handle the question."""

    query = resolve_intent(question, turns)
    tasks = _TASKS.fullmatch(" ".join(question.split()))
    if query is None and not tasks:
        return None
    if mode != HYBRID_MODE and backend is None:
        raise ValueError(f"mode={mode!r} requires a graph backend; pass backend=AgeBackend()")
    if query is None:
        assert tasks is not None
        return _task_result(conn, tasks, on_step)
    _step(on_step, "retrieve", 1)
    status, meetings = find_meetings(
        conn, query, lambda: _step(on_step, "retrieve", 1), expand_examples=True,
    )
    _step(on_step, "synthesize", 1)
    if status == "incomplete":
        return replace(
            meeting_list(meetings, incomplete=True),
            direct_source_ids=tuple(m.document_id for m in meetings),
            used_chat=False, incomplete=True, call_status="unverified",
        )
    if status != "verified" or not meetings:
        answer = AMBIGUOUS if status == "ambiguous" else UNVERIFIED
        if status != "ambiguous" and (
            query.topic or query.intent != "date" or query.order != "latest" or not query.person
        ):
            answer = (
                "I couldn’t identify a unique dated transcript for that request. "
                "Try a more specific meeting title, participant or date range."
            )
        return AskResult(
            answer=answer,
            citations=[],
            iterations_used=1,
            sub_queries=[],
            fallback_used=True,
            session_id=uuid.uuid4().hex,
            used_chat=False,
            call_status="ambiguous" if status == "ambiguous" else "unverified",
        )
    used_chat = False

    def track_chat(prompt: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal used_chat
        used_chat = True
        return chat(prompt, **kwargs)

    result = answer_meetings(question, query, meetings, track_chat, cfg)
    return replace(
        result,
        direct_source_ids=tuple(m.document_id for m in meetings),
        used_chat=used_chat,
    )
