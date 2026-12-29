"""Recognize bounded transcript requests without using generated text as evidence."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta

from .ask_history import MAX_HISTORY_TURNS, AskTurn
from .latest_call import call_target


@dataclass(frozen=True)
class MeetingQuery:
    intent: str
    person: str | None = None
    topic: str | None = None
    order: str = "latest"
    limit: int = 1
    start: date | None = None
    end: date | None = None
    quote_speaker: str | None = None


_DAY = r"\d{4}-\d{2}-\d{2}"
_RANGE = re.compile(rf" (?:between|from) ({_DAY}) (?:and|to|through) ({_DAY})$")
_BOUND = re.compile(rf" (on|since|after|before|until|through) ({_DAY})$")


def _window(text: str) -> tuple[str, date | None, date | None]:
    if match := _RANGE.search(text):
        start, end = date.fromisoformat(match[1]), date.fromisoformat(match[2])
        if start > end:
            raise ValueError("Reversed date range")
        return text[: match.start()], start, end
    if match := _BOUND.search(text):
        day = date.fromisoformat(match[2])
        prefix = text[: match.start()]
        if match[1] == "on":
            return prefix, day, day
        if match[1] in {"since", "after"}:
            return prefix, day + timedelta(days=match[1] == "after"), None
        return prefix, None, day - timedelta(days=match[1] == "before")
    if match := re.search(r" (today|yesterday|(?:last|this) (?:week|month))$", text):
        today = datetime.now(UTC).date()
        prefix, period = text[: match.start()], match[1]
        if period in {"today", "yesterday"}:
            day = today - timedelta(days=period == "yesterday")
            return prefix, day, day
        week = period.endswith("week")
        start = today - timedelta(days=today.weekday()) if week else today.replace(day=1)
        if period.startswith("this"):
            return prefix, start, today
        end = start - timedelta(days=1)
        return prefix, end - timedelta(days=6) if week else end.replace(day=1), end
    return text, None, None


# Anchor the entire request. Leftover constraints must not turn into a person's name.
_TIME = r"last|latest|most recent|first|earliest"
_CONTACT = re.compile(
    rf"(?:when was (?:the )?({_TIME}) time (?:i|we) |when did (?:i|we) ({_TIME}) )"
    r"(?:(?:talk(?:ed)?|speak|spoke|chat(?:ted)?) (?:to|with)|(?:meet|met)(?: with)?) "
    r"(.{1,120})"
)
_SCOPE = re.compile(
    rf"(?:(?:my|our|the|that|this) )?(?:({_TIME}) )?"
    r"(?:(\d+|two|three|five) )?(?:(.{1,80}?) )?"
    r"(meeting|call|transcript|conversation)(s)?"
    r"(?: with (.{1,120}?))?(?: (?:about|on|regarding) (.{1,80}))?"
)
_UNSUPPORTED = re.compile(
    r"\b(?:and|or|except|excluding|without|before|after|until|since|between|during|from|"
    r"yesterday|tomorrow|today|next|last|first|previous|latest|this|past|week|month|year|"
    r"every|all|than|at|prior|in|on|with|about|for|only|not|via|around|where|when)\b"
)
_INTENTS = {
    "date": (
        r"when was|what date was|what day was|what was the date of|"
        r"when did we have|when did i have"
    ),
    "summary": (
        r"summarize|recap|give me a summary of|what happened|what was discussed|"
        r"what did (?:i|we|they) (?:talk about|discuss|cover)|what did i say"
    ),
    "speakers": r"who (?:attended|(?:else )?was there|was present|spoke|joined|participated|was)",
    "decisions": r"what did we (?:decide|agree on)|what (?:was decided|decisions were made)",
    "actions": (
        r"who owns (?:it|this|that)|when is (?:it|this|that) due|"
        r"what (?:were|are) (?:the |my |our )?(?:action items|next steps|follow-ups|deadlines)"
    ),
    "blockers": r"what (?:is|was) blocked|what (?:are|were) the blockers|what is blocking us",
    "compare": r"compare|what changed since the previous meeting",
    "list": r"(?:list|show|find)(?: me)?",
}
_PREFIXES = {
    intent: re.compile(rf"(?:{pattern})(?: (?:in|during|at|from|on))?(?: (.+))?")
    for intent, pattern in _INTENTS.items()
}


def _person(name: str) -> str | None:
    if name in {"i", "he", "she", "they", "we", "someone", "anyone"} or _UNSUPPORTED.search(name):
        return None
    return call_target(f"when was my last call with {name}")


def _parse(text: str, previous: MeetingQuery | None) -> MeetingQuery | None:
    if tail := re.fullmatch(r"when did (i|we) (.+) last", text):
        text = f"when did {tail[1]} last {tail[2]}"
    if contact := _CONTACT.fullmatch(text):
        person = _person(contact[3])
        order = "earliest" if (contact[1] or contact[2]) in {"first", "earliest"} else "latest"
        return MeetingQuery("date", person, order=order) if person else None

    speaker = None
    if about := re.fullmatch(r"what was (.+) about", text):
        intent, scope = "summary", about[1]
    elif quote := re.fullmatch(r"what did (?!i )(.+?) say(?: (?:in|during|at|on) (.+))?", text):
        speaker = _person(quote[1])
        if not speaker:
            return None
        intent, scope = "quotes", quote[2]
    else:
        for kind, pattern in _PREFIXES.items():
            if prefix := pattern.fullmatch(text):
                intent, scope = kind, prefix[1]
                break
        else:
            return None

    if intent == "date" and scope and scope.endswith("transcript from"):
        scope = scope.removesuffix(" from")
    if not scope or scope in {
        "it",
        "that",
        "there",
        "that meeting",
        "that call",
        "that transcript",
    }:
        if previous and intent != "list" and (scope or intent != "date"):
            return replace(
                previous,
                intent=intent,
                quote_speaker=speaker,
                limit=2 if intent == "compare" else 1,
            )
        return MeetingQuery(intent, speaker) if speaker else None

    match = _SCOPE.fullmatch(scope)
    if not match:
        return None
    time, count, title, noun, plural, raw_name, subject = match.groups()
    if bool(plural) != (intent in {"compare", "list"}) or (count and not plural):
        return None
    if title and subject:
        return None
    topic = title or subject
    if topic and (
        _UNSUPPORTED.search(topic)
        or not re.fullmatch(r"[\w’'.+-]+(?: [\w’'.+-]+)*", topic)
        or not any(char.isalpha() for char in topic)
    ):
        return None
    person = _person(raw_name) if raw_name else None
    if raw_name and (not person or (speaker and speaker != person)):
        return None

    limit = 2 if intent == "compare" else 5 if intent == "list" else 1
    if count:
        limit = int({"two": "2", "three": "3", "five": "5"}.get(count, count))
        if not 1 <= limit <= 10 or (intent == "compare" and limit != 2):
            return None
    order = "earliest" if time in {"first", "earliest"} else "latest"
    if previous and not (person or topic or speaker) and noun == "transcript":
        return replace(previous, intent=intent, order=order, limit=limit, quote_speaker=None)
    return MeetingQuery(intent, person or speaker, topic, order, limit)


def resolve_intent(
    question: str,
    history: Sequence[AskTurn] = (),
) -> MeetingQuery | None:
    """Apply already capped user turns in order. An unrelated turn breaks the scope."""
    result = None
    for raw in [*(turn.question for turn in history[-MAX_HISTORY_TURNS:]), question]:
        text = " ".join(raw.lower().split()).removesuffix("?").removesuffix(".").strip()
        text = text.replace("what’s ", "what is ").replace("what's ", "what is ")
        try:
            text, start, end = _window(text)
            result = _parse(text, result)
            if result and (start or end):
                result = replace(result, start=start, end=end)
        except (ValueError, OverflowError):
            # Impossible dates, out-of-range bounds and unbounded counts are unsupported.
            result = None
    return result
