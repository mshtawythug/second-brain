"""Chronological selection over bounded, visible transcript evidence."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any

import psycopg

from . import latest_call as calls
from .latest_call import CallStatus, RecordedCall
from .meeting_intent import MeetingQuery
from .vault.derived_links.participants import (
    _KRISP_SPEAKER_RE,
    krisp_speaker_evidence,
    normalize_participant,
)


@dataclass(frozen=True)
class Meeting:
    document_id: str
    title: str
    date_text: str
    body: str = field(repr=False)
    participant: str
    speaker: bool
    title_match_only: bool = False


def _on_topic(pattern: re.Pattern[str], title: str, body: str) -> bool:
    if pattern.search(title):
        return True
    # Two occurrences in one aside or in speaker labels aren't a discussion.
    start: int | None = None
    hits = 0
    for label in _KRISP_SPEAKER_RE.finditer(body):
        if start is not None and pattern.search(body, start, label.start()):
            hits += 1
            if hits == 2:
                return True
        start = label.end()
    return hits == 1 and start is not None and pattern.search(body, start) is not None


def _aliases(conn: psycopg.Connection[Any], target: str) -> tuple[set[str], set[str]]:
    """Only independent address books may bridge labels or flag a collision."""
    rows = conn.execute(
        """
        WITH trusted AS (
            SELECT display_name, email FROM directory_entries
            WHERE source IN ('contacts', 'people_yml')
        ), candidates AS (
            SELECT DISTINCT email FROM trusted
            WHERE display_name = %s OR email = %s OR split_part(display_name, ' ', 1) = %s
        )
        SELECT t.display_name, t.email, count(DISTINCT other.email)
        FROM trusted t JOIN candidates USING (email)
        JOIN trusted other ON other.display_name = t.display_name
        GROUP BY t.display_name, t.email
        """, (target, target, target),
    ).fetchall()
    aliases = {target}
    conflicts: set[str] = set()
    emails = {email for _, email, _ in rows}
    if len(emails) > 1:
        conflicts.add(target)
    for name, email, count in rows:
        aliases.update((name, email))
        if count > 1:
            conflicts.add(name)
    return aliases, conflicts


def select_events(
    conn: psycopg.Connection[Any], query: MeetingQuery, checkpoint: Callable[[], None],
) -> tuple[CallStatus, list[tuple[RecordedCall, str]]]:
    """Keep at most the requested bodies plus one to detect a tie at the boundary."""
    target = normalize_participant(query.person) if query.person else None
    if (query.person is not None and not target) or not 1 <= query.limit <= 10:
        return "unverified", []
    aliases, conflicts = _aliases(conn, target) if target else (set(), set())
    topic = None
    if query.topic is not None:
        if not query.topic.strip():
            return "unverified", []
        phrase = r"\s+".join(map(re.escape, query.topic.split()))
        topic = re.compile(r"(?<!\w)" + phrase + r"(?!\w)", re.IGNORECASE)

    now = datetime.now(UTC)
    selected: list[tuple[RecordedCall, str]] = []
    identities: set[str] = set()
    days: set[date] = set()
    day_only_dates: set[date] = set()
    uncertain_days: set[date] = set()
    # Preserve a unique title match on the winning day even when more than
    # limit + 1 events share it. It can support a scoped summary, never a rank.
    title_day: date | None = None
    titled: tuple[RecordedCall, str] | None = None
    missing_date = False
    limits = (calls.MAX_TRANSCRIPTS + 1, calls.MAX_TRANSCRIPTS,
              calls.MAX_TOTAL_BYTES, calls.MAX_RECORD_BYTES)
    with conn.cursor() as cur:
        for index, row in enumerate(cur.stream(calls._TRANSCRIPTS, limits)):
            if index % 16 == 0:
                checkpoint()
            doc_id, title, raw, keys, listed, body = row
            if not body.strip():
                continue
            speaker = False
            participant = ""
            if target:
                speakers = krisp_speaker_evidence(body)
                if speakers is None and keys not in (None, []):
                    continue
                names = calls._keys(listed) if speakers is None else speakers
                matches = {key for key in names if key in aliases or
                           ("@" not in key and key.split()[0] == target)}
                if not matches:
                    continue
                identities.update(matches)
                participant = target if target in matches else min(matches)
                speaker = bool(speakers)

            if topic and not _on_topic(topic, title, body):
                continue
            when, day_only = calls._event_date(raw)
            if when is None:
                missing_date = True
                continue
            day = when.date()
            if when > now or (query.start and day < query.start) or (query.end and day > query.end):
                continue
            # A day-only row can overlap any instant that day, even if its
            # nominal midnight sorts far outside the retained window.
            if day in day_only_dates or (day_only and day in days):
                uncertain_days.add(day)
            days.add(day)
            if day_only:
                day_only_dates.add(day)
            call = RecordedCall(doc_id, title, when, day_only, participant, speaker)
            if query.intent == "summary" and topic and topic.search(title):
                if title_day == day:
                    titled = None
                elif title_day is None or (
                    day > title_day if query.order == "latest" else day < title_day
                ):
                    title_day, titled = day, (call, body)
            selected.append((call, body))
            selected.sort(
                key=lambda item: (item[0].when, item[0].document_id),
                reverse=query.order == "latest",
            )
            del selected[query.limit + 1:]

    # A first-token request can match a literal short label and a single
    # expanded form. Never merge two competing surnames by recency.
    if identities and (target in conflicts or identities & conflicts):
        return "ambiguous", []
    if len(identities - aliases) > 1 or (identities - aliases and len(aliases) > 1):
        return "ambiguous", []
    if not selected or missing_date:
        return "unverified", []
    # A browse list makes no relative claim within a day. A single winner
    # and a comparison still require sufficient precision to order the events.
    if query.intent == "list" and query.limit > 1:
        return "verified", selected[:query.limit]
    for i, (event, _) in enumerate(selected[:query.limit]):
        if event.when.date() in uncertain_days:
            if query.limit == 1 and titled and title_day == event.when.date():
                return "verified", [(replace(titled[0], title_match_only=True), titled[1])]
            return "unverified", []
        if i + 1 < len(selected) and event.when == selected[i + 1][0].when:
            return "unverified", []
    return "verified", selected[:query.limit]


def find_meetings(
    conn: psycopg.Connection[Any], query: MeetingQuery, checkpoint: Callable[[], None],
) -> tuple[CallStatus, list[Meeting]]:
    status, events = select_events(conn, query, checkpoint)
    return status, [
        Meeting(call.document_id, call.title, call.date_text, body,
                call.participant, call.speaker, call.title_match_only)
        for call, body in events
    ]
