"""Bounded current authorization for retained jobs. Private metadata never goes on the wire."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeGuard

import psycopg

from ..ask_history import AskTurn
from ..near_dup_store import CHECK_LIMIT
from .errors import UiBadRequest
from .job_evidence import MAX_INPUTS, Evidence, Observations, binding
from .jobs import JobRegistry, JobSnapshot, JobUnknown

if TYPE_CHECKING:
    from .context import UiContext

_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_LEVELS = ("normal", "confidential")


def valid_id(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and _UUID.fullmatch(value) is not None


def lookup(conn: psycopg.Connection[Any], ids: set[str]) -> dict[str, str]:
    """One lookup. An absent row, draft or invalid level has no permission."""
    if not ids:
        return {}
    with conn.transaction():
        conn.execute("SET LOCAL statement_timeout = '3s'")
        rows = conn.execute(
            "SELECT id::text, sensitivity FROM documents WHERE NOT draft AND id = ANY(%s::uuid[])",
            (sorted(ids),),
        ).fetchall()
    return {key: level for key, level in rows if level in _LEVELS}


def current(ctx: UiContext, ids: set[str]) -> dict[str, str] | None:
    if not ids:
        return {}
    try:
        with ctx.connect() as conn:
            return lookup(conn, ids)
    except (psycopg.Error, OSError):
        # A failed lookup is not evidence of deletion. Never log driver details.
        return None


def observations(ids: set[str], levels: Mapping[str, str] | None) -> Observations:
    if levels is None:
        return Observations()
    return Observations(
        frozenset(key for key in ids if levels.get(key) == "confidential"),
        frozenset(ids.difference(levels)),
    )


def duplicates(result: Mapping[str, Any]) -> Sequence[Any]:
    entries = result.get("possible_duplicates")
    return entries[:CHECK_LIMIT] if isinstance(entries, (list, tuple)) else ()


def receipt_ids(snap: JobSnapshot, listing: bool) -> set[str]:
    if snap.state != "succeeded" or not snap.result:
        return set()
    candidates = [snap.result.get("document_id")]
    if not listing:
        candidates.extend(
            d.get("document_id") for d in duplicates(snap.result) if isinstance(d, Mapping)
        )
    return {key for key in candidates if valid_id(key)}


@dataclass(frozen=True)
class Receipt:
    levels: Mapping[str, str]
    seen: Observations
    titles: bool

    def allowed(self, item: Mapping[str, Any]) -> bool:
        key = item.get("document_id")
        return (
            valid_id(key) and item.get("sensitivity") in _LEVELS and key in self.levels
            and key not in self.seen.unavailable
            and (self.titles or (
                item.get("sensitivity") == "normal" and key not in self.seen.private
            ))
        )

    def opaque(self, item: Mapping[str, Any]) -> bool:
        key = item.get("document_id")
        return (
            valid_id(key) and item.get("sensitivity") in _LEVELS
            and self.levels.get(key) == "confidential" and key not in self.seen.unavailable
        )


def approved(
    jobs: JobRegistry, job_id: str, evidence: Evidence,
    levels: Mapping[str, str] | None, bodies: bool,
) -> Evidence | None:
    seen = jobs.observe(job_id, observations(set(evidence.documents), levels))
    private = evidence.private | seen.private
    if (
        not evidence.complete or levels is None or seen.unavailable
        or private.intersection(evidence.direct) or (private and not bodies)
    ):
        return None
    return Evidence(evidence.question, evidence.documents, evidence.direct, private, True)


def replay(ctx: UiContext, jobs: JobRegistry, snap: JobSnapshot) -> bool:
    evidence = jobs.evidence(snap.id)
    if not evidence or not evidence.complete or snap.state != "succeeded":
        return False
    return approved(
        jobs, snap.id, evidence, current(ctx, set(evidence.documents)),
        ctx.serve_confidential_bodies,
    ) is not None


def invalid_history() -> UiBadRequest:
    return UiBadRequest("The earlier answer is unavailable. Ask again.", code="invalid_history")


def managed_inputs(
    ctx: UiContext, jobs: JobRegistry, ids: Sequence[str], history: Sequence[AskTurn],
) -> tuple[Evidence, ...]:
    """Check exact binding and all prior inputs both on submit and after queueing."""
    if not ids:
        return ()
    proofs: list[Evidence] = []
    documents: set[str] = set()
    try:
        for job_id, turn in zip(ids, history, strict=True):
            snap = jobs.get(job_id)
            evidence = jobs.evidence(job_id)
            if (
                snap.kind != "ask" or snap.state != "succeeded" or not snap.result
                or not evidence or not evidence.complete
                or evidence.question != binding(turn.question)
                or str(snap.result.get("answer") or "").strip() != turn.answer
            ):
                raise invalid_history()
            proofs.append(evidence)
            documents.update(evidence.documents)
        if len(documents) > MAX_INPUTS:
            raise invalid_history()
        levels = current(ctx, documents)
        result = []
        for job_id, proof in zip(ids, proofs, strict=True):
            checked = approved(jobs, job_id, proof, levels, ctx.serve_confidential_bodies)
            if checked is not None:
                result.append(checked)
        if len(result) != len(ids):
            raise invalid_history()
        return tuple(result)
    except JobUnknown as exc:
        raise invalid_history() from exc


class Inputs:
    """Bounded, server-only union of plan history, reflection, synthesis and direct evidence."""

    def __init__(self, conn: psycopg.Connection[Any], bodies: bool, prior: tuple[Evidence, ...]):
        self.conn = conn
        self.bodies = bodies
        self.documents = {key for proof in prior for key in proof.documents}
        self.direct = {key for proof in prior for key in proof.direct}
        self.private = {key for proof in prior for key in proof.private}

    def observe(self, ids: list[str]) -> None:
        if not all(valid_id(key) for key in ids) or len(self.documents.union(ids)) > MAX_INPUTS:
            raise invalid_history()
        self.documents.update(ids)
        levels = lookup(self.conn, self.documents)
        self.private.update(key for key, level in levels.items() if level == "confidential")
        if (
            self.documents != set(levels) or (self.private and not self.bodies)
            or self.private.intersection(self.direct)
        ):
            raise invalid_history()

    def finish(
        self, question: str, direct: tuple[str, ...], citations: list[str],
    ) -> Evidence:
        self.direct.update(direct)
        try:
            self.observe([*direct, *citations])
        except UiBadRequest:
            # Synthesis already finished. Preserve terminal state, but never
            # replay data that disappeared before the completion read-back.
            return Evidence(binding(question), frozenset(), frozenset(), frozenset(), False)
        return Evidence(
            binding(question), frozenset(self.documents), frozenset(self.direct),
            frozenset(self.private), True,
        )
