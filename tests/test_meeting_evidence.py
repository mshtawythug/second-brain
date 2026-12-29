"""Selection tests over real, synthetic transcript rows."""
from __future__ import annotations

from datetime import date

import pytest

from brain import latest_call
from brain.meeting_evidence import find_meetings
from brain.meeting_intent import MeetingQuery
from tests.test_ask_latest_call import DB, NAME, _seed


def _noop() -> None:
    pass


def test_short_label_and_one_full_form_return_observed_label(test_db: DB) -> None:
    initial = _seed(test_db, "2025-01-01")
    latest = _seed(test_db, "2025-02-02", speaker="Quill")
    _seed(test_db, "2025-02-03", speaker="Quill Forest", confidential=True)
    status, matches = find_meetings(test_db, MeetingQuery("date", "Quill"), _noop)
    assert status == "verified"
    assert [(m.document_id, m.participant, m.speaker) for m in matches] == [
        (latest, "quill", True)
    ]
    # A short label alone cannot prove a full identity.
    status, recorded = latest_call.latest_call(test_db, NAME.lower(), _noop)
    assert status == "verified" and recorded and recorded.document_id == initial
    _seed(test_db, "2025-02-04", speaker="Quill Forest")
    assert find_meetings(test_db, MeetingQuery("date", "quill"), _noop) == ("ambiguous", [])


def test_alias_requires_unique_independent_directory_binding(test_db: DB) -> None:
    latest = _seed(test_db, "2025-02-02", speaker="Finchy")
    q = MeetingQuery("date", NAME)
    for source in ("gmail", "people_yml"):
        for label in ("finchy", NAME.lower()):
            test_db.execute(
                "INSERT INTO directory_entries(display_name,email,source) VALUES(%s,%s,%s)",
                (label, "one@example.org", source),
            )
        status, matches = find_meetings(test_db, q, _noop)
        if source == "gmail":
            assert (status, matches) == ("unverified", [])
        else:
            assert status == "verified" and matches[0].document_id == latest
    test_db.execute(
        "INSERT INTO directory_entries(display_name,email,source) VALUES(%s,%s,'contacts')",
        ("finchy", "other@example.org"),
    )
    assert find_meetings(test_db, q, _noop) == ("ambiguous", [])


def test_require_title_phrase_or_multiple_distinct_topic_turns(test_db: DB) -> None:
    title = _seed(test_db, "2025-01-01", topic="ZRX rollout — checkpoint")
    repeated = _seed(test_db, "2025-02-02")
    incidental = _seed(test_db, "2025-02-03", topic="ZRX rollout2")
    for key, second in ((repeated, "ZRX rollout needs signoff"), (incidental, "Unrelated")):
        test_db.execute(
            "UPDATE documents SET content = %s WHERE id = %s",
            ("**Quill Finch | 00:10** ZRX rollout, ZRX rollout.\n"
             f"**Speaker 3 | 01:00:01** {second}", key),
        )
    _seed(test_db, "2025-02-04", topic="ZRX rollout", speaker="Other Speaker")
    q = MeetingQuery("compare", NAME, "zrx rollout", limit=2)
    status, matches = find_meetings(test_db, q, _noop)
    assert status == "verified"
    assert [m.document_id for m in matches] == [repeated, title]
    assert "01:00:01" in matches[0].body


def test_earliest_global_range_includes_edges_and_orders_utc(test_db: DB) -> None:
    _seed(test_db, "2024-12-31")
    first = _seed(test_db, "2024-12-31T21:00:00-04:00", speaker="Speaker 1")
    second = _seed(test_db, "2025-01-02", speaker=None)
    _seed(test_db, "2025-01-03")
    q = MeetingQuery("list", order="earliest", limit=4, start=date(2025, 1, 1),
                     end=date(2025, 1, 2))
    status, matches = find_meetings(test_db, q, _noop)
    assert status == "verified"
    assert [(m.document_id, m.date_text, m.participant) for m in matches] == [
        (first, "2025-01-01 at 01:00 UTC", ""), (second, "2025-01-02", "")
    ]


@pytest.mark.parametrize("extra", ["2025-02-02", "2025-02-02T08:00:00Z", None])
def test_incomplete_order_prevents_rank_claim(test_db: DB, extra: str | None) -> None:
    _seed(test_db, "2025-02-02T09:00:00Z")
    _seed(test_db, "2025-02-02T08:00:00Z")
    _seed(test_db, extra)
    q = MeetingQuery("compare", limit=2)
    assert find_meetings(test_db, q, _noop) == ("unverified", [])


def test_dated_candidates_require_complete_visible_scan(
    test_db: DB, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed(test_db, "2025-02-02")
    _seed(test_db, "2025-02-03", draft=True)
    _seed(test_db, "2025-02-04", confidential=True)
    _seed(test_db, "2999-02-05")
    q = MeetingQuery("date")
    assert find_meetings(test_db, q, _noop)[1][0].date_text == "2025-02-02"
    monkeypatch.setattr(latest_call, "MAX_TRANSCRIPTS", 1)
    assert find_meetings(test_db, q, _noop) == ("unverified", [])


def test_tied_topic_summary_can_identify_unique_title_without_claiming_order(test_db: DB) -> None:
    title = _seed(test_db, "2025-02-02", topic="ZRX project review")
    other = _seed(test_db, "2025-02-02")
    test_db.execute(
        "UPDATE documents SET content = %s WHERE id = %s",
        ("**Quill | 00:01** ZRX matters.\n**Wren | 00:05** ZRX is on track.", other),
    )
    q = MeetingQuery("summary", topic="zrx")
    status, meetings = find_meetings(test_db, q, _noop)
    assert status == "verified" and meetings[0].document_id == title
    assert meetings[0].title_match_only
    assert find_meetings(test_db, MeetingQuery("date", topic="zrx"), _noop) == ("unverified", [])
    _seed(test_db, "2025-02-02", topic="ZRX planning")
    assert find_meetings(test_db, q, _noop) == ("unverified", [])
