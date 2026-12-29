"""Meeting answers use dated evidence, independent of search rank."""

from typing import Any

import pytest

from brain.config import Config
from brain.meeting_answer import answer_meetings
from brain.meeting_evidence import Meeting
from brain.meeting_intent import MeetingQuery

CFG = Config(database_url="postgresql://unused/none")
BODY = (
    "**Speaker 1 | 00:01**\nHello.\n"
    "**Quill Finch | 00:02**\nI will send the draft by Friday.\n"
    "**Wren | 01:01:22**\nWe decided to delay ZRX."
)


def _meeting(body: str = BODY, day: str = "2026-02-01") -> Meeting:
    return Meeting(day, "Synthetic sync", day, body, "quill finch", True)


class _Chat:
    def __init__(self, answer: str | None = None) -> None:
        self.answer = answer
        self.prompt = ""

    def __call__(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        assert self.answer is not None and not self.prompt
        self.prompt = prompt
        return {"answer": self.answer}


@pytest.mark.parametrize("intent", ["date", "list", "speakers", "quotes"])
def test_direct_answers_need_no_model(intent: str) -> None:
    query = MeetingQuery(intent, person="quill")
    result = answer_meetings("Question", query, [_meeting()], _Chat(), CFG)
    assert result.citations and result.citations[0].document_id == "2026-02-01"
    assert (result.call_status == "verified") == (intent == "date")
    if intent == "quotes":
        assert "00:02" in result.answer and "draft" in result.answer
        assert "Wren" not in result.answer
    elif intent == "speakers":
        assert "Wren" in result.answer and "Quill" in result.answer
        assert "Speaker 1" not in result.answer
    else:
        assert "2026-02-01" in result.answer


def test_listed_does_not_imply_spoke() -> None:
    meeting = Meeting("m", "Sync", "2026-02-01", "No labels", "quill", False)
    result = answer_meetings("When?", MeetingQuery("date"), [meeting], _Chat(), CFG)
    assert "listed" in result.answer and "Listed participant" in result.citations[0].snippet
    result = answer_meetings("Quote", MeetingQuery("quotes", "quill"), [meeting], _Chat(), CFG)
    assert not result.citations and "No labels" not in result.answer


@pytest.mark.parametrize(
    ("intent", "phrase"),
    [
        ("decisions", "We decided to wait."),
        ("actions", "I will publish by Friday."),
        ("blockers", "We are blocked by testing."),
        ("summary", "ZRX launch plans."),
    ],
)
def test_late_passage_with_real_time_and_bounded_context(intent: str, phrase: str) -> None:
    body = "**Wren | 00:01**" + "Filler. " * 1800 + phrase
    chat = _Chat(f"{phrase} [1].")
    query = MeetingQuery(intent, topic="zrx")
    result = answer_meetings("What happened?", query, [_meeting(body)], chat, CFG)
    assert phrase in chat.prompt and len(chat.prompt) < 5000
    assert phrase in result.citations[0].snippet and "00:01" in result.citations[0].snippet
    assert len(result.citations[0].snippet) <= 400
    assert body not in str(result.to_dict())


@pytest.mark.parametrize("unsupported", ["", "Invented.", "Invented [88].", "[1]"])
def test_unsupported_synthesis_falls_back_to_dated_passages(unsupported: str) -> None:
    query = MeetingQuery("summary", topic="zrx")
    result = answer_meetings("What did I discuss?", query, [_meeting()], _Chat(unsupported), CFG)
    assert "Invented" not in result.answer and "delay ZRX" in result.answer
    assert "[1]" in result.answer and "2026-02-01" in result.answer
    assert result.call_status is None


def test_comparison_requires_evidence_from_both_dates() -> None:
    meetings = [_meeting(), _meeting("**Wren | 01:02**\nReady.", "2026-01-01")]
    query = MeetingQuery("compare", limit=2)
    result = answer_meetings("Changes?", query, meetings, _Chat("Invented [1]."), CFG)
    assert "Invented" not in result.answer
    assert {c.document_id for c in result.citations} == {m.document_id for m in meetings}
    assert all(m.date_text in result.answer for m in meetings)


def test_excerpt_numbers_are_stable_and_source_markers_are_untrusted() -> None:
    body = "**Quill | 00:01**\nCheck [99].\n**Wren | 00:05**\nReady."
    chat = _Chat("Ready [2]. Check [1].")
    result = answer_meetings("Summary?", MeetingQuery("summary"), [_meeting(body)], chat, CFG)
    assert [c.ref for c in result.citations] == [2, 1]
    assert "Wren" in result.citations[0].snippet and "[99]" not in chat.prompt


def test_anonymous_commitment_is_not_assigned_to_named_owner() -> None:
    body = "**Speaker 1 | 00:12**\nI will send the report tomorrow."
    result = answer_meetings(
        "Who owns it?", MeetingQuery("actions"), [_meeting(body)], _Chat(), CFG
    )
    assert "Speaker 1" in result.answer and "send the report" in result.answer
    assert "Quill" not in result.answer and "anonymous" in result.answer


def test_weak_synthesis_with_a_citation_still_shows_the_evidence() -> None:
    chat = _Chat("I don't have enough information to answer your question [1].")
    result = answer_meetings(
        "What did I discuss?", MeetingQuery("summary"), [_meeting()], chat, CFG
    )
    assert "delay ZRX" in result.answer and "which speaker" in result.answer


def test_personal_summary_uses_only_configured_owner_turns() -> None:
    from dataclasses import replace

    cfg = replace(CFG, owner_participants=frozenset({"quill finch"}))
    chat = _Chat("Send the draft by Friday [1].")
    result = answer_meetings(
        "What did I discuss?", MeetingQuery("summary"), [_meeting()], chat, cfg
    )
    assert "draft by Friday" in chat.prompt and "delay ZRX" not in chat.prompt
    assert "which speaker" not in result.answer and "Quill Finch" in result.citations[0].snippet


def test_title_selection_caveat_survives_excerpt_fallback() -> None:
    from dataclasses import replace

    meeting = replace(_meeting(), title_match_only=True)
    result = answer_meetings(
        "What was discussed?",
        MeetingQuery("summary", topic="zrx"),
        [meeting],
        _Chat("No citation"),
        CFG,
    )
    assert "order is unknown" in result.answer
    assert result.citations[0].document_id == meeting.document_id


@pytest.mark.parametrize(
    "response",
    [
        "I don't know [1].",
        "A decision was made [1]. Invented.",
        "Invented.\nA decision [1].",
    ],
)
def test_fallback_for_uncited_points_or_abstention(response: str) -> None:
    result = answer_meetings(
        "Discuss?", MeetingQuery("summary"), [_meeting()], _Chat(response), CFG
    )
    assert result.answer.startswith("Transcript excerpts") and "delay ZRX" in result.answer


def test_anonymous_action_is_not_attributed_to_unrelated_speaker() -> None:
    body = "**Wren | 00:02** Hello.\n**Speaker 2 | 01:12** I will publish by Friday."
    result = answer_meetings(
        "Who owns it?", MeetingQuery("actions"), [_meeting(body)], _Chat(), CFG
    )
    assert "anonymous" in result.answer and "publish" in result.answer
