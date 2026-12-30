"""`/api/ask` — the Agent tab's config and the ask submit (RM-18a; follow-ups RM-18c).

Thin: gate → capped read → validate → submit. A follow-up's ``history`` is
untrusted: this module checks its SHAPE only, and ``brain.ask.ask`` applies the
3-turn, 2,000-token cap itself (``brain.ask_history``), so no caller reaches the
plan prompt with more. Status and cancel reuse
``/api/jobs/{id}`` and ``/api/jobs/{id}/cancel`` (``routes_jobs``); ``GET /api/jobs``
lists an ask only anonymously, without its id (A10, UI-03).
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..ask_history import MAX_HISTORY_ANSWER_CHARS, MAX_HISTORY_TURNS, AskTurn
from ._http import context_of, ok, parse_json_object, read_body_capped
from .ask_service import (
    ASK_MODES,
    MAX_QUESTION_CHARS,
    AskSpec,
    ask_unavailable_reason,
    offered_modes,
    require_ask,
    require_mode,
    submit_ask,
)
from .errors import UiBadRequest
from .job_policy import invalid_history, managed_inputs
from .routes_ingest import queue_errors
from .routes_jobs import job_payload
from .schemas import storable_text

#: The cap ON THE WIRE. JSON escaping can grow a string up to 12 bytes a
#: character (an astral character is two ``\uXXXX`` escapes): the question plus
#: three maximal earlier turns (RM-18c), and 2 KiB for the rest of the object.
#: Over it: 413 before any parse. More turns than three fit only when they are
#: short, and the cap in ``ask`` drops the oldest.
MAX_ASK_WIRE_BYTES = (
    12 * (MAX_QUESTION_CHARS + MAX_HISTORY_TURNS * (MAX_QUESTION_CHARS + MAX_HISTORY_ANSWER_CHARS))
    + 2048
)

#: The fields an ask request may carry. Anything else is a 400 ``unknown_field``,
#: so a client that believes it set an option is told it did not. ``mode`` is
#: optional (``hybrid``) and checked against :data:`ASK_MODES` (UI-05).
_ASK_FIELDS = frozenset({"question", "no_loop", "history", "mode", "history_job_ids"})
_TURN_FIELDS = frozenset({"question", "answer"})


async def ask_config(request: Request) -> JSONResponse:
    """What the tab renders from: whether it may ask, why not, the limits and modes.

    ``modes`` is what this server can run NOW (UI-05), and ``graph_modes_reason``
    says why the graph modes are missing from it, or is null.
    """
    ctx = context_of(request)
    reason = ask_unavailable_reason(ctx)
    modes, graph_reason = await run_in_threadpool(offered_modes, ctx)
    return ok(
        {
            "enabled": reason is None,
            "reason": reason,
            "max_question_chars": MAX_QUESTION_CHARS,
            "max_history_turns": MAX_HISTORY_TURNS,
            "modes": modes,
            "graph_modes_reason": graph_reason,
        }
    )


async def submit(request: Request) -> JSONResponse:
    """Queue an ask: 202 with the job's snapshot."""
    ctx = context_of(request)
    jobs = require_ask(ctx)
    raw = await read_body_capped(request, MAX_ASK_WIRE_BYTES)
    spec = parse_ask(parse_json_object(raw))
    await run_in_threadpool(require_mode, ctx, spec)
    if spec.history_job_ids:
        await run_in_threadpool(managed_inputs, ctx, jobs, spec.history_job_ids, spec.history)
    with queue_errors():
        snap = submit_ask(ctx, jobs, spec)
    return ok(await job_payload(ctx, snap), status=202)


def parse_ask(payload: Mapping[str, Any]) -> AskSpec:
    """Validate an ask request body. Raises 400 at submit, so it is never a failed job."""
    if any(key not in _ASK_FIELDS for key in payload):
        raise UiBadRequest("Unsupported request field.", code="unknown_field")
    question = payload.get("question")
    if not isinstance(question, str) or not question.strip() or not storable_text(question):
        raise UiBadRequest("question must be non-empty UTF-8 text", code="invalid_question")
    question = question.strip()
    if len(question) > MAX_QUESTION_CHARS:
        raise UiBadRequest(
            f"question must be at most {MAX_QUESTION_CHARS} characters",
            code="question_too_long",
        )
    no_loop = payload.get("no_loop", False)
    if not isinstance(no_loop, bool):
        raise UiBadRequest("no_loop must be true or false", code="invalid_no_loop")
    mode = payload.get("mode", ASK_MODES[0])
    if not isinstance(mode, str) or mode not in ASK_MODES:
        raise UiBadRequest(
            f"mode must be one of: {', '.join(ASK_MODES)}", code="invalid_mode"
        )
    history = parse_history(payload.get("history", []))
    if no_loop and history:
        # ask_no_loop has no plan step, the only step that reads history (RM-18c).
        raise UiBadRequest(
            "a follow-up needs the planning loop; send no_loop false",
            code="history_requires_loop",
        )
    ids: tuple[str, ...] = ()
    if "history_job_ids" in payload:
        raw = payload["history_job_ids"]
        if (
            not isinstance(raw, list) or not raw or len(raw) != len(history)
            or len(raw) != len(payload["history"])
            or not all(isinstance(k, str) and re.fullmatch("[0-9a-f]{32}", k) for k in raw)
            or len(set(raw)) != len(raw)
        ):
            raise invalid_history()
        ids = tuple(raw)
    return AskSpec(
        question=question, no_loop=no_loop, history=history, mode=mode, history_job_ids=ids,
    )


def parse_history(raw: Any) -> tuple[AskTurn, ...]:
    """A follow-up's earlier turns, oldest first, shape-checked (RM-18c).

    A list of ``{question, answer}`` objects, each a non-empty UTF-8 string within
    its character cap. Every turn is checked; only the newest
    :data:`~brain.ask_history.MAX_HISTORY_TURNS` are kept (oldest dropped first, as
    ``ask``'s own cap would), so an :class:`AskSpec` never holds more. The token cap
    is ``ask``'s.
    """
    if not isinstance(raw, list):
        raise UiBadRequest("history must be a list of turns", code="invalid_history")
    turns = [_parse_turn(item) for item in raw]
    return tuple(turns[-MAX_HISTORY_TURNS:])


def _parse_turn(item: Any) -> AskTurn:
    if not isinstance(item, dict) or set(item) != _TURN_FIELDS:
        raise UiBadRequest(
            "each history turn must be {question, answer}", code="invalid_history"
        )
    question, answer = item["question"], item["answer"]
    for text in (question, answer):
        if not isinstance(text, str) or not text.strip() or not storable_text(text):
            raise UiBadRequest(
                "each history turn needs a non-empty question and answer",
                code="invalid_history",
            )
    if len(question) > MAX_QUESTION_CHARS or len(answer) > MAX_HISTORY_ANSWER_CHARS:
        raise UiBadRequest(
            f"a history turn's question is at most {MAX_QUESTION_CHARS} characters "
            f"and its answer at most {MAX_HISTORY_ANSWER_CHARS}",
            code="history_turn_too_long",
        )
    return AskTurn(question=question.strip(), answer=answer.strip())
