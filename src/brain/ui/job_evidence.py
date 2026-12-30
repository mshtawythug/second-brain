"""Server-only job evidence. Retention is exactly the lifetime of the owning job."""
from __future__ import annotations

import hashlib
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..near_dup_store import CHECK_LIMIT

# Per-process key. Retained jobs never store the question itself.
_KEY = secrets.token_bytes(32)
MAX_INPUTS = 512


def binding(question: str) -> bytes:
    return hashlib.blake2b(question.strip().encode(), key=_KEY).digest()


@dataclass(frozen=True)
class Evidence:
    question: bytes
    documents: frozenset[str]
    direct: frozenset[str]
    private: frozenset[str]
    complete: bool


class Answer(dict[str, Any]):
    """Separate the runner's private inputs from its public, JSON-shaped result."""

    def __init__(
        self, payload: dict[str, Any], evidence: Evidence, parents: tuple[str, ...],
    ) -> None:
        super().__init__(payload)
        self.evidence = evidence
        self.parents = parents


@dataclass(frozen=True)
class Observations:
    """An observed restriction can only raise the minimum access needed for replay."""

    private: frozenset[str] = frozenset()
    unavailable: frozenset[str] = frozenset()

    def merge(self, other: Observations) -> Observations:
        return Observations(self.private | other.private, self.unavailable | other.unavailable)


def receipt_documents(result: Mapping[str, Any]) -> frozenset[str]:
    """The bounded set of named candidates whose restrictions can affect a receipt."""
    rows = result.get("possible_duplicates")
    entries = rows[:CHECK_LIMIT] if isinstance(rows, (list, tuple)) else ()
    return frozenset(
        row["document_id"] for row in (result, *entries)
        if isinstance(row, Mapping) and isinstance(row.get("document_id"), str)
    )
