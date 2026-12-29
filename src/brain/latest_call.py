"""Answer a standalone last-call question from recorded events, never search rank."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import psycopg

from .ingest.sent_at import parse_sent_at
from .vault.derived_links.participants import (
    is_email_like,
    krisp_speaker_evidence,
    normalize_participant,
)

CallStatus = Literal["verified", "ambiguous", "unverified"]
MAX_TRANSCRIPTS = 10_000
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_RECORD_BYTES = 4 * 1024 * 1024
UNVERIFIED = "I couldn’t verify the latest call from a dated transcript."
AMBIGUOUS = "I couldn’t identify a single participant. Try a full name or email address."

_QUESTION = re.compile(
    r"when was (?:my|our|the) (?:last|latest|most recent) (?:call|meeting) with "
    r"([^?\n]{1,120})\??", re.IGNORECASE,
)
_NAME = re.compile(r"[^\W\d_]+(?:[-’'][^\W\d_]+)*")
# Don't treat a topic, time constraint or a second person as a longer name.
_QUALIFIERS = {"about", "after", "and", "before", "during", "for", "in", "on", "or", "regarding"}


def call_target(question: str) -> str | None:
    """Only a complete, explicit question. Never infer the participant from history."""
    match = _QUESTION.fullmatch(question.strip())
    if not match:
        return None
    raw = match[1].strip()
    if raw.lower() in {"them", "him", "her", "us", "you", "me", "myself", "everyone"}:
        return None
    if is_email_like(raw):
        return raw.lower()
    words = raw.lower().split()
    if not 1 <= len(words) <= 5 or any(
        w in _QUALIFIERS or not _NAME.fullmatch(w) for w in words
    ):
        return None
    return normalize_participant(raw)


@dataclass(frozen=True)
class RecordedCall:
    document_id: str
    title: str
    when: datetime
    day_only: bool
    participant: str
    speaker: bool

    @property
    def date_text(self) -> str:
        day = self.when.date().isoformat()
        if self.day_only:
            return day
        time_text = self.when.time().isoformat(
            timespec="auto" if self.when.second or self.when.microsecond else "minutes"
        )
        return f"{day} at {time_text} UTC"


_CALENDAR_DAY = re.compile(r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{8})")
_ZONED = re.compile(
    r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-][0-9]{2}:?[0-5][0-9])|"
    r"(?:[A-Za-z]{3}, )?[0-9]{1,2} [A-Za-z]{3} [0-9]{4} [0-9]{2}:[0-9]{2}(?::[0-9]{2})?"
    r" (?:GMT|UTC|[+-][0-9]{2}[0-5][0-9]))"
)


def _event_date(raw: object) -> tuple[datetime | None, bool]:
    # The ingest parser assigns UTC to a naive clock. A transcript's local
    # clock without an offset is insufficient for a cross-zone comparison.
    if not isinstance(raw, str):
        return None, False
    text = raw.strip()
    day_only = bool(_CALENDAR_DAY.fullmatch(text))
    if not day_only and (not _ZONED.fullmatch(text) or text.endswith(("-0000", "-00:00"))):
        return None, False
    return parse_sent_at(text), day_only


def _keys(values: object) -> set[str]:
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        return set()
    return {key for value in values if (key := normalize_participant(value))}


# A Krisp transcript is the recorded event. Invitations, action items, mail,
# title mentions, drafts and private records never participate in resolution.
# Read speakers from the current body because an edit can leave ingest-time
# _participant_keys stale. Only unlabelled transcripts with no evidence of
# removed speakers can fall back to a recorded participant list.
_TRANSCRIPTS = """
    WITH eligible AS MATERIALIZED (
        SELECT d.id, octet_length(d.content) AS bytes
          FROM documents d JOIN sources s ON s.id = d.source_id
         WHERE s.kind = 'krisp' AND d.content_type = 'transcript'
           AND d.sensitivity = 'normal' AND NOT d.draft
         LIMIT %s
    )
    SELECT d.id::text, d.title, d.metadata->'date', d.metadata->'_participant_keys',
           d.metadata->'participants', d.content
      FROM eligible e JOIN documents d ON d.id = e.id
     WHERE (SELECT count(*) <= %s AND sum(bytes) <= %s AND max(bytes) <= %s FROM eligible)
"""


def latest_call(
    conn: psycopg.Connection[Any], target: str, checkpoint: Callable[[], None],
) -> tuple[CallStatus, RecordedCall | None]:
    """Find a unique latest event across all applicable visible transcripts.

    A day-only event may be anywhere on that day. Missing dates and unresolved
    ties cannot be broken using import time, title, relevance or document id.
    """
    now = datetime.now(UTC)
    identities: set[str] = set()
    matches: list[RecordedCall] = []
    missing_date = False
    # Stream bodies one at a time. A search top-k can omit the most recent
    # call, and fetching the entire transcript corpus at once is unbounded.
    # Gate the entire snapshot before returning any evidence. An over-budget
    # corpus yields an unverified answer, never a claim about a partial scan.
    limits = (MAX_TRANSCRIPTS + 1, MAX_TRANSCRIPTS, MAX_TOTAL_BYTES, MAX_RECORD_BYTES)
    with conn.cursor() as cur:
        for index, row in enumerate(cur.stream(_TRANSCRIPTS, limits)):
            if index % 16 == 0:
                checkpoint()
            doc_id, title, raw, keys, listed, body = row
            if not body.strip():
                continue
            speakers = krisp_speaker_evidence(body)
            if speakers is None and keys not in (None, []):
                continue
            names = _keys(listed) if speakers is None else speakers
            for key in names:
                if key != target and ("@" in key or key.split()[0] != target):
                    continue
                identities.add(key)
                when, day_only = _event_date(raw)
                if when is None:
                    missing_date = True
                    continue
                if when <= now:
                    matches.append(RecordedCall(
                        doc_id, title, when, day_only, key, bool(speakers),
                    ))

    if len(identities) > 1:
        return "ambiguous", None
    if missing_date or not matches:
        return "unverified", None

    best = max(matches, key=lambda call: call.when)
    # Never assume two directory identities sharing a speaker label are one.
    # Restrict this check to a visible label and independent address books.
    # Mail/calendar directory rows can come from confidential documents.
    if "@" not in best.participant:
        collision = conn.execute(
            "SELECT 1 FROM directory_entries WHERE display_name = %s "
            "AND source IN ('contacts', 'people_yml') HAVING count(DISTINCT email) > 1",
            (best.participant,),
        ).fetchone()
        if collision:
            return "ambiguous", None
    for other in matches:
        if other is best:
            continue
        if other.when == best.when or (
            (other.day_only or best.day_only) and other.when.date() == best.when.date()
        ):
            return "unverified", None
    return "verified", best
