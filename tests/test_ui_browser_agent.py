"""The Agent tab, EXECUTED in a real browser (RM-18b's five acceptance criteria).

Hermetic, like the rest of the CI browser job (``tests/test_ui_browser.py``, "WHY
IT IS HERMETIC"): ``/api/ask/config``, ``/api/ask`` and ``/api/jobs/{id}`` are
stubbed through ``page.route`` by ``tests/ui_ask_harness.py``, with the malicious
payloads the ticket names. The harness's payload keys are proven equal to the real
server's by ``tests/test_ui_ask_wire_contract.py`` (5434), the route test that
injects a fake ``ChatJson`` through ``UiContext``.

Every test also fails if the page raised, logged an error, or opened a dialog:
the harness fixture asserts all three at teardown.

No PII: nonsense words and synthetic UUIDs.
"""
from __future__ import annotations

import json
from typing import Any

import pytest

from tests.ui_ask_harness import (
    AFTER,
    BEFORE,
    DOC_ID,
    HOSTILE_ANSWER,
    HOSTILE_ERROR,
    HOSTILE_NOTE,
    HOSTILE_SNIPPET,
    HOSTILE_SUBQUERY,
    HOSTILE_TITLE,
    SCRIPTS,
    SETTLE_MS,
    AskHarness,
    Frame,
    _ask_harness_fixture,  # noqa: F401 — registers `ask_harness`
    citation,
    listed_job,
    result,
)
from tests.ui_ingest_harness import (
    _browser_fixture,  # noqa: F401 — registers `browser`
    _static_origin_fixture,  # noqa: F401 — registers `static_origin`
)

pytestmark = pytest.mark.browser

_PANE = "#tab-agent"


def _assert_announcement(harness: AskHarness, text: str) -> None:
    # Announcements are published on the frame after the turn settles.
    harness.page.wait_for_function(
        "expected => document.getElementById('agent-announce').textContent === expected",
        arg=text, timeout=SETTLE_MS)
    assert harness.announced()[-1] == text


def _elements(page: Any, selector: str) -> int:
    count: int = page.locator(f"{_PANE} {selector}").count()
    return count


# ------------------------------------------------- AC1: model text is text --


def test_a_hostile_answer_renders_as_text_and_builds_no_element(
    ask_harness: AskHarness,
) -> None:
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("hostile")
    turn = ask_harness.settled()

    answer = turn.locator(".turn-answer")
    # Every character visible, as typed by the model.
    assert answer.inner_text() == HOSTILE_ANSWER
    text = turn.inner_text()
    for hostile in (HOSTILE_SUBQUERY, "<script>alert(11)</script>", HOSTILE_TITLE,
                    HOSTILE_SNIPPET, "<i>manual</i>"):
        assert hostile in text, hostile
    # The fallback code is mapped to fixed copy, never printed: an unknown one
    # reads as the transient case, as on the search page.
    assert HOSTILE_NOTE not in text
    assert turn.locator(".turn-notice").inner_text().startswith(
        "Answered from keyword matches only")
    # No element came out of any of it.
    assert _elements(page, "img") == 0
    assert _elements(page, "script") == 0
    for tag in ("b", "i", "iframe"):
        assert _elements(page, tag) == 0, tag
    # Exactly two links: [1] in the answer and its "Open in Notes". [99] is not a
    # citation, [2]'s id is not a UUID, [3]'s is a UUID with more after it, and [4]
    # is withheld (though it carries an id), so all four stay text.
    links = page.locator(f"{_PANE} [data-action=open]")
    assert links.count() == 2
    assert {links.nth(i).get_attribute("href") for i in range(2)} == {None}
    cites = answer.locator("button.turn-cite")
    assert cites.count() == 1
    assert cites.first.inner_text() == "[1]"
    for marker in ("[99]", "[2]", "[3]", "[4]"):
        assert marker in answer.inner_text(), marker
    assert "A confidential note (withheld on this server)" in text
    # The only attributes on a link are the ones this tab sets.
    for i in range(links.count()):
        names = links.nth(i).evaluate("a => [...a.attributes].map((x) => x.name).sort()")
        assert names == ["class", "data-action", "type"], names
    # Give a would-be onerror a moment to run; the fixture then asserts no dialog.
    page.wait_for_timeout(300)
    assert ask_harness.dialogs == []


def test_a_hostile_error_message_is_text(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    ask_harness.ask("fails")
    turn = ask_harness.settled()

    assert turn.locator(".turn-outcome").inner_text() == "Failed"
    assert HOSTILE_ERROR in turn.inner_text()
    # U2-30: the raw code is never shown.
    assert turn.locator(".turn-code").count() == 0
    assert "chat_unavailable" not in ask_harness.page.locator(_PANE).inner_text()
    assert _elements(ask_harness.page, "img") == 0


# --------------------------------------- AC2: [1] opens the cited note -------


def test_a_citation_marker_opens_the_cited_note_in_the_notes_tab(
    ask_harness: AskHarness,
) -> None:
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("answer")
    turn = ask_harness.settled()

    cite = turn.locator(".turn-answer button.turn-cite")
    assert cite.inner_text() == "[1]"
    assert cite.get_attribute("href") is None
    cite.click()

    page.wait_for_selector("#tab-notes:not([hidden])")
    assert page.locator(_PANE).is_hidden()
    page.wait_for_function(
        "() => document.querySelector('.note-title')"
        " && document.querySelector('.note-title').textContent === 'Quarkle ledger'",
        timeout=SETTLE_MS)
    assert f"id={DOC_ID}" in page.url


def test_the_steps_render_in_order_and_the_answer_is_cited(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("answer")
    page.wait_for_selector(f"{_PANE} .turn-progress", timeout=SETTLE_MS)
    turn = ask_harness.settled()

    steps = turn.locator(".turn-step").all_inner_texts()
    assert steps == [
        "Planning the search",
        "Retrieving notes (round 1 of 3)",
        "Checking whether that is enough (round 1 of 3)",
        "Writing the answer",
    ]
    assert turn.locator(".turn-question").inner_text() == "scenario:answer quarkle zibbit"
    assert turn.locator(".turn-answer").inner_text() == "Quarkle ships on Fridays [1]."
    assert turn.locator(".turn-citation").inner_text().startswith("[1] Quarkle ledger")
    assert turn.locator("progress").count() == 0
    assert ask_harness.fake.asks == [
        {"question": "scenario:answer quarkle zibbit", "no_loop": False}]
    _assert_announcement(ask_harness, "Agent: answer ready with citations.")


def test_a_withheld_answer_says_so_and_links_nothing(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    ask_harness.ask("withheld")
    turn = ask_harness.settled()

    assert turn.locator(".turn-state").text_content() == "Withheld"
    _assert_announcement(ask_harness, "Agent: answer withheld.")
    assert "This answer is withheld" in turn.inner_text()
    assert "confidential" not in turn.inner_text().lower()
    assert turn.locator(".turn-citation, .turn-follow-up").count() == 0
    assert turn.locator("a, [data-action=open]").count() == 0
    assert turn.locator(".turn-answer").count() == 0


# ------------------------------- AC3: cancel, and the waiting-for-ingest state --


def test_cancel_ends_the_ask_and_the_button_goes(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("hold")
    cancel = ask_harness.turn().locator("button.turn-cancel")
    cancel.wait_for(timeout=SETTLE_MS)
    # One question at a time: the Ask button waits for this one.
    assert page.locator("#agent-submit").is_disabled()
    cancel.click()
    turn = ask_harness.settled()

    assert turn.locator(".turn-outcome").inner_text() == "Cancelled."
    assert turn.locator("button.turn-cancel").count() == 0
    assert [body for _, body in ask_harness.fake.cancels] == [{}]
    assert page.locator("#agent-submit").is_enabled()


@pytest.mark.parametrize("flag", [True, False], ids=["with-flag", "state-only"])
def test_a_cancelling_ask_says_so_until_it_ends(ask_harness: AskHarness, flag: bool) -> None:
    """UI-04: the server answers ``cancelling`` until the test ends it; the turn keeps polling.

    ``state-only``: ``cancel_requested`` stays false, so only the state can say it.
    Deterministic: the ask winds down until :meth:`FakeAsk.release`, never on a clock.
    """
    page = ask_harness.page
    ask_harness.fake.cancel_linger = None
    ask_harness.fake.cancel_flag = flag
    ask_harness.open_tab()
    ask_harness.ask("hold")
    # Running, not queued: a queued ask's cancel goes straight to "cancelled".
    page.wait_for_selector("#agent-turns .turn-state[data-state='running']", timeout=SETTLE_MS)
    ask_harness.turn().locator("button.turn-cancel").click()
    page.wait_for_selector("#agent-turns .turn-state[data-state='cancelling']",
                           timeout=SETTLE_MS)
    turn = ask_harness.turn()

    assert turn.locator(".turn-state").text_content() == "cancelling"
    assert turn.locator(".turn-phase").inner_text() == "Cancelling…"
    assert turn.locator("button.turn-cancel").count() == 0
    assert turn.locator("progress").count() == 1  # still running: the bar stays
    assert page.locator("#agent-submit").is_disabled()  # not settled: one at a time
    polls = ask_harness.polls()
    ask_harness.wait_until(lambda: ask_harness.polls() > polls, "a poll while cancelling")
    assert turn.locator(".turn-state").text_content() == "cancelling"  # not terminal
    ask_harness.fake.release()
    turn = ask_harness.settled()
    assert turn.locator(".turn-outcome").inner_text() == "Cancelled."
    assert ask_harness.announced()[-2:] == ["Agent: cancelling.", "Agent: cancelled."]
    assert ask_harness.announced().count("Agent: working on it.") == 1


def test_a_stale_running_poll_cannot_undo_a_cancelling_ask(ask_harness: AskHarness) -> None:
    """UI-04: a poll sent before the cancel answers ``running`` after the 202.

    Deterministic: the poller sends its next poll only after it applied the stale
    answer, so holding that next poll freezes the page right after the stale apply.
    """
    page = ask_harness.page
    ask_harness.fake.cancel_linger = None
    ask_harness.open_tab()
    ask_harness.ask("hold")
    page.wait_for_selector("#agent-turns .turn-state[data-state='running']", timeout=SETTLE_MS)
    job = next(iter(ask_harness.fake.jobs.values()))
    stale = ask_harness.fake.snapshot(job, after=10**6)  # running, cancel not yet requested
    assert stale["state"] == "running"
    held = ask_harness.hold("GET")
    ask_harness.wait_until(lambda: held, "the next poll")

    ask_harness.turn().locator("button.turn-cancel").click()
    page.wait_for_selector("#agent-turns .turn-state[data-state='cancelling']")
    after = ask_harness.hold("GET")
    held[0].fulfill(status=200, content_type="application/json", body=json.dumps(stale))
    ask_harness.wait_until(lambda: after, "the poll after the stale answer")
    turn = ask_harness.turn()

    # The stale answer is applied (its successor was sent) and ignored.
    assert turn.locator(".turn-state").text_content() == "cancelling"
    assert turn.locator(".turn-phase").inner_text() == "Cancelling…"
    assert turn.locator("button.turn-cancel").count() == 0
    after[0].fallback()
    ask_harness.fake.release()
    ask_harness.settled()
    assert ask_harness.announced().count("Agent: working on it.") == 1


def test_a_queued_ask_says_it_waits_for_the_ingest_job(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    ask_harness.fake.listed = [listed_job("running", BEFORE)]
    ask_harness.open_tab()
    ask_harness.ask("queue")

    phase = ask_harness.turn().locator(".turn-phase")
    page.wait_for_function(
        "() => document.querySelector('#agent-turns .turn-phase')?.textContent"
        " === 'Waiting for the ingest job to finish'", timeout=SETTLE_MS)
    assert ask_harness.turn().locator("button.turn-cancel").is_visible()

    ask_harness.fake.listed = []
    page.wait_for_function(
        "() => document.querySelector('#agent-turns .turn-phase')?.textContent"
        " === 'Queued: waiting for the job runner'", timeout=SETTLE_MS)
    assert phase.is_visible()
    ask_harness.turn().locator("button.turn-cancel").click()
    assert ask_harness.settled().locator(".turn-outcome").inner_text() == "Cancelled."


_WAITING = "Waiting for the ingest job to finish"
_QUEUED = "Queued: waiting for the job runner"


@pytest.mark.parametrize(
    ("state", "created_at", "kind", "ahead"),
    [
        ("queued", BEFORE, "ingest.paste", True),    # queued first: FIFO runs it first
        ("queued", AFTER, "ingest.paste", False),    # queued after the ask: BEHIND it
        ("running", AFTER, "ingest.paste", True),    # running holds the worker, any age
        ("cancelling", AFTER, "ingest.paste", True),  # still running (UI-04)
        ("succeeded", BEFORE, "ingest.paste", False),
        # UI-03: asks are listed too (anonymously). An earlier ask is not an ingest.
        ("running", BEFORE, "ask", False),
        ("queued", BEFORE, "ask", False),
    ],
)
def test_only_an_ingest_ahead_of_the_ask_is_waited_for(
    ask_harness: AskHarness, state: str, created_at: str, kind: str, ahead: bool
) -> None:
    """The queue is FIFO (``JobRegistry.run_next`` pops the left end)."""
    page = ask_harness.page
    ask_harness.fake.listed = [listed_job(state, created_at, kind=kind)]
    ask_harness.open_tab()
    ask_harness.ask("queue")
    expected = _WAITING if ahead else _QUEUED
    page.wait_for_function(
        f"() => document.querySelector('#agent-turns .turn-phase')?.textContent === '{expected}'",
        timeout=SETTLE_MS)
    page.wait_for_timeout(2500)          # two more polls, two more listings
    assert (_WAITING in ask_harness.phases()) is ahead
    ask_harness.turn().locator("button.turn-cancel").click()
    ask_harness.settled()


def test_a_resumed_settled_ask_never_shows_the_waiting_text(ask_harness: AskHarness) -> None:
    """A resumed placeholder is "queued" only until its first poll says otherwise."""
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("answer")
    ask_harness.settled()
    ask_harness.fake.listed = [listed_job("running", BEFORE)]
    page.reload()
    page.wait_for_selector("#tab-notes")
    before = len(ask_harness.requests)
    ask_harness.open_tab()
    turn = ask_harness.settled()

    assert turn.locator(".turn-answer").inner_text() == "Quarkle ships on Fridays [1]."
    assert _WAITING not in ask_harness.phases()
    assert "GET /api/jobs" not in ask_harness.requests[before:]


def test_a_phase_named_on_object_prototype_is_never_a_step(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    ask_harness.ask("proto")
    turn = ask_harness.settled()

    assert turn.locator(".turn-step").all_inner_texts() == ["Planning the search"]


def test_a_tampered_remembered_id_is_dropped_before_any_request(
    ask_harness: AskHarness,
) -> None:
    """jobs.js keeps only ids shaped like the server's (``uuid4().hex``) in the ask scope."""
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("answer")
    ask_harness.settled()
    bad = ["not-a-job", "../ask/config", "A" * 32, "0" * 31 + "g", "0" * 33, 7]
    page.evaluate(
        """(bad) => {
          const key = "brain-ui-jobs:ask";
          const ids = JSON.parse(sessionStorage.getItem(key));
          sessionStorage.setItem(key, JSON.stringify([...bad, ...ids]));
        }""", bad)
    page.reload()
    page.wait_for_selector("#tab-notes")
    before = len(ask_harness.requests)
    ask_harness.open_tab()
    ask_harness.settled()
    page.wait_for_timeout(1500)

    assert page.locator("#agent-turns > li").count() == 1
    polled = [r for r in ask_harness.requests[before:] if r.startswith("GET /api/jobs/")]
    assert polled and all(r == f"GET /api/jobs/{1:032x}" for r in polled), polled


# --------------------------------------------------- availability and storage --


@pytest.mark.parametrize(
    ("reason", "says"),
    [("requires_loopback", "bound to this machine"), ("read_only", "read-only"),
     ("jobs_unavailable", "job runner")],
)
def test_a_server_that_cannot_ask_says_why(
    ask_harness: AskHarness, reason: str, says: str
) -> None:
    page = ask_harness.page
    ask_harness.fake.config = {**ask_harness.fake.config, "enabled": False, "reason": reason}
    page.click('.tab[data-tab="agent"]')
    notice = page.locator("#agent-unavailable")
    notice.wait_for(state="visible", timeout=SETTLE_MS)

    assert says in notice.inner_text()
    assert page.locator("#agent-mode-field").is_hidden()  # UI-05: no modes to pick
    assert page.locator("#agent-fieldset").get_attribute("disabled") is not None
    assert page.locator("#agent-question").is_disabled()
    assert page.locator("#agent-submit").is_disabled()
    assert ask_harness.fake.asks == []


def test_a_question_over_the_limit_is_refused_before_any_request(
    ask_harness: AskHarness,
) -> None:
    ask_harness.fake.config = {**ask_harness.fake.config, "max_question_chars": 20}
    ask_harness.open_tab()
    ask_harness.ask("answer", words="a question well past twenty characters")

    error = ask_harness.page.locator("#agent-error")
    error.wait_for(state="visible")
    assert "the limit is 20" in error.inner_text()
    assert ask_harness.fake.asks == []


def test_an_ask_resumes_after_a_reload_and_never_shows_in_the_ingest_tab(
    ask_harness: AskHarness,
) -> None:
    """Plan doc D2/D3: ask ids live in their own scope, and ids only are stored."""
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("answer")
    ask_harness.settled()

    stored = page.evaluate("() => JSON.stringify(Object.entries(sessionStorage))")
    assert "quarkle" not in stored.lower()       # no question, no answer
    page.reload()
    page.wait_for_selector("#tab-notes")
    ask_harness.open_tab()
    turn = ask_harness.settled()
    assert turn.locator(".turn-question").inner_text().startswith("Asked at ")
    assert turn.locator(".turn-answer").inner_text() == "Quarkle ships on Fridays [1]."

    page.click('.tab[data-tab="ingest"]')
    page.wait_for_selector("#ingest-fieldset:not([disabled])")
    page.wait_for_timeout(1500)           # past one poll: nothing else is resumed
    assert page.locator("#ingest-jobs > li").count() == 0
    assert page.locator("#ingest-jobs-empty").is_visible()


# ------------------------------------------- RM-18c: follow-up questions -----

_QUICK_ANSWER = "Plonk ships quarkle [1]."


def _ask_next(ask_harness: AskHarness, scenario: str, **kwargs: Any) -> Any:
    """Ask, then wait for THIS turn: until it is prepended, turn 0 is the last one.

    Keyed on the newest row's job id, not the row count: at 20 turns a new ask
    evicts the oldest, so the count does not move.
    """
    page = ask_harness.page
    newest = "() => document.querySelector('#agent-turns > li')?.dataset.jobId || ''"
    before = page.evaluate(newest)
    ask_harness.ask(scenario, **kwargs)
    page.wait_for_function(f"(before) => ({newest})() !== before", arg=before,
                           timeout=SETTLE_MS)
    return ask_harness.settled()


def _follow_up(ask_harness: AskHarness, index: int = 0) -> None:
    ask_harness.turn(index).locator("button.turn-follow-up").click()
    ask_harness.page.locator("#agent-follow-up").wait_for(state="visible")


def test_a_fresh_ask_sends_no_history(ask_harness: AskHarness) -> None:
    # RM-18c AC2: the body is exactly what RM-18b sent.
    ask_harness.open_tab()
    _ask_next(ask_harness, "quick", words="first")
    _ask_next(ask_harness, "quick", words="second")

    assert [set(body) for body in ask_harness.fake.asks] == [{"question", "no_loop"}] * 2


def test_follow_up_sends_the_previous_turns_and_then_stops(ask_harness: AskHarness) -> None:
    """Pressing Follow up is the only way history is sent, at most three turns of it."""
    page = ask_harness.page
    ask_harness.open_tab()
    _ask_next(ask_harness, "quick", words="turn one")

    _follow_up(ask_harness)
    notice = page.locator("#agent-follow-up")
    assert "scenario:quick turn one" in notice.inner_text()
    # A complete latest-call question bypasses the planner even in a follow-up.
    hint = page.locator("#agent-follow-up-hint").inner_text()
    assert "Meeting questions can reuse the earlier person, topic and dates." in hint
    assert "Quick answer is off." in hint
    assert "always plans" not in hint
    assert page.locator("#agent-no-loop").is_disabled()
    assert not page.locator("#agent-no-loop").is_checked()
    # A11y (rev-85 item 4): the button names the question it follows up, by a job
    # id (never model text).
    button = ask_harness.turn(0).locator("button.turn-follow-up")
    question_id = ask_harness.turn(0).locator(".turn-question").get_attribute("id")
    assert question_id == f"turn-{1:032x}-question"   # the harness's first job id
    assert button.get_attribute("aria-describedby") == question_id
    follow = _ask_next(ask_harness, "quick", words="turn two")
    assert page.locator("#agent-follow-up").is_hidden()   # back to a fresh ask
    assert page.locator("#agent-no-loop").is_enabled()
    assert "Follow-up to: scenario:quick turn one" in follow.inner_text()

    # Chain three more: each carries the conversation, never more than three turns.
    for n in ("three", "four", "five"):
        _follow_up(ask_harness)
        _ask_next(ask_harness, "quick", words=f"turn {n}")

    histories = [body.get("history") for body in ask_harness.fake.asks]
    def turn(name: str) -> dict[str, str]:
        return {"question": f"scenario:quick turn {name}", "answer": _QUICK_ANSWER}
    assert histories == [
        None,
        [turn("one")],
        [turn("one"), turn("two")],
        [turn("one"), turn("two"), turn("three")],
        [turn("two"), turn("three"), turn("four")],       # the oldest went first
    ]
    assert all(body["no_loop"] is False for body in ask_harness.fake.asks)

    # And the next plain ask is fresh again.
    _ask_next(ask_harness, "quick", words="unrelated")
    assert "history" not in ask_harness.fake.asks[-1]
    # D1: the conversation lives in the page, never in storage.
    stored = page.evaluate("() => JSON.stringify(Object.entries(sessionStorage))"
                           " + JSON.stringify(Object.entries(localStorage))")
    assert "quarkle" not in stored.lower() and "turn" not in stored.lower()


def test_new_question_clears_a_follow_up(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    ask_harness.open_tab()
    _ask_next(ask_harness, "quick", words="turn one")
    _follow_up(ask_harness)

    page.click("#agent-follow-up-clear")
    assert page.locator("#agent-follow-up").is_hidden()
    assert page.locator("#agent-no-loop").is_enabled()
    _ask_next(ask_harness, "quick", words="turn two")

    assert "history" not in ask_harness.fake.asks[-1]


@pytest.mark.parametrize("scenario", ["withheld", "fails", "hostile"])
def test_only_a_shown_answer_can_be_followed_up(ask_harness: AskHarness, scenario: str) -> None:
    # A withheld answer is null and a failed ask has none: nothing to send. A hostile
    # answer is a string, so it CAN be followed up, and its text is sent as typed.
    ask_harness.open_tab()
    turn = _ask_next(ask_harness, scenario)

    assert turn.locator(".turn-suggestion").count() == 0
    offered = turn.locator("button.turn-follow-up").count()
    assert offered == (1 if scenario == "hostile" else 0)
    if offered:
        _follow_up(ask_harness)
        _ask_next(ask_harness, "quick")
        assert ask_harness.fake.asks[-1]["history"] == [
            {"question": "scenario:hostile quarkle zibbit", "answer": HOSTILE_ANSWER}]
        assert _elements(ask_harness.page, "img") == 0


def test_a_resumed_turn_offers_no_follow_up(ask_harness: AskHarness) -> None:
    # After a reload the question is not known (ids only are stored), so there is
    # no conversation to continue.
    page = ask_harness.page
    ask_harness.open_tab()
    _ask_next(ask_harness, "quick")
    page.reload()
    page.wait_for_selector("#tab-notes")
    ask_harness.open_tab()
    turn = ask_harness.settled()

    assert turn.locator(".turn-answer").inner_text() == _QUICK_ANSWER
    assert turn.locator("button.turn-follow-up").count() == 0
    assert page.locator("#agent-follow-up").is_hidden()


def test_the_follow_up_hint_and_chain_use_the_servers_turn_cap(ask_harness: AskHarness) -> None:
    # rev-85 item 5: the number comes from /api/ask/config, never from index.html.
    page = ask_harness.page
    ask_harness.fake.config = {**ask_harness.fake.config, "max_history_turns": 2}
    ask_harness.open_tab()
    _ask_next(ask_harness, "quick", words="turn one")
    for n in ("two", "three"):
        _follow_up(ask_harness)
        assert "the last 2 questions and answers" in page.locator("#agent-follow-up").inner_text()
        _ask_next(ask_harness, "quick", words=f"turn {n}")
    _follow_up(ask_harness)
    _ask_next(ask_harness, "quick", words="turn four")

    assert [len(body.get("history", [])) for body in ask_harness.fake.asks] == [0, 1, 2, 2]
    assert [t["question"] for t in ask_harness.fake.asks[-1]["history"]] == [
        "scenario:quick turn two", "scenario:quick turn three"]


def test_a_follow_up_is_spent_by_the_submit_that_evicts_its_turn(ask_harness: AskHarness) -> None:
    """rev-85 item 6. The oldest of 20 turns is followed up; sending that follow-up
    adds a 21st turn, which evicts the one it quoted. The context is already spent:
    the notice is gone and the next ask is fresh."""
    page = ask_harness.page
    ask_harness.open_tab()
    _ask_next(ask_harness, "quick", words="turn oldest")
    for n in range(2, 21):
        _ask_next(ask_harness, "quick", words=f"filler {n}")
    assert page.locator("#agent-turns > li").count() == 20
    _follow_up(ask_harness, 19)
    assert "turn oldest" in page.locator("#agent-follow-up").inner_text()

    _ask_next(ask_harness, "quick", words="after eviction")

    questions = page.locator("#agent-turns .turn-question").all_inner_texts()
    assert len(questions) == 20 and "scenario:quick turn oldest" not in questions
    assert ask_harness.fake.asks[-1]["history"] == [
        {"question": "scenario:quick turn oldest", "answer": _QUICK_ANSWER}]
    assert page.locator("#agent-follow-up").is_hidden()
    assert page.locator("#agent-no-loop").is_enabled()
    _ask_next(ask_harness, "quick", words="fresh again")
    assert "history" not in ask_harness.fake.asks[-1]


# A completed job and an answer backed by a source are distinct outcomes.


@pytest.mark.parametrize("answer", [
    "The latest call I can verify from a transcript was on 2026-04-12 [1].",
    "The latest call I can verify from a transcript was on 2026-04-12 at 18:10 UTC [1].",
    "The latest recorded call I found with this participant listed was on 2026-04-12 [1].",
])
def test_latest_call_keeps_the_transcript_date_and_opens_its_source(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch, answer: str,
) -> None:
    page = ask_harness.page
    page.set_viewport_size({"width": 375, "height": 812})
    role = "Listed participant" if "participant listed" in answer else "Speaker"
    stamp = "2026-04-12 at 18:10 UTC" if "UTC" in answer else "2026-04-12"
    evidence = f"{role}: quarkle · {stamp}"
    source = citation(1, DOC_ID, source_kind="krisp", snippet=evidence)
    payload = result(answer=answer, call_status="verified", sub_queries=[], fallback_used=True,
                     citations=[source])
    monkeypatch.setitem(SCRIPTS, "latest", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    ask_harness.ask("latest", words="When was my last call with Quarkle?")
    turn = ask_harness.settled()
    assert turn.locator(".turn-state").text_content() == "Call found"
    assert turn.locator(".turn-answer").inner_text() == answer
    assert turn.locator(".turn-answer button.turn-cite").get_attribute("href") is None
    assert turn.locator(".turn-snippet").inner_text() == evidence
    assert turn.locator(".turn-citation button.turn-open").get_attribute("href") is None
    _assert_announcement(ask_harness, "Agent: dated transcript found.")
    assert turn.evaluate("(el) => el.scrollWidth <= el.clientWidth")
    assert turn.locator(".turn-follow-up").is_visible()
    turn.locator(".turn-citation button.turn-open").press("Enter")
    page.wait_for_selector("#tab-notes:not([hidden])")
    page.wait_for_url(f"**/*id={DOC_ID}*", timeout=SETTLE_MS)


@pytest.mark.parametrize(("status", "answer", "label", "spoken"), [
    ("ambiguous", "I couldn’t identify a single participant. Try a full name or email address.",
     "Clarify name", "Agent: clarify the participant’s name."),
    ("unverified", "I couldn’t verify the latest call from a dated transcript.",
     "Unverified", "Agent: no call could be verified."),
    (None, "I found no supporting notes.", "Uncited", "Agent: no sources cited."),
])
def test_no_evidence_never_looks_or_sounds_like_a_cited_answer(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch, status: str | None,
    answer: str, label: str, spoken: str,
) -> None:
    payload = result(answer=answer, citations=[], sub_queries=[])
    if status:
        payload.update(call_status=status, fallback_used=True)
    monkeypatch.setitem(SCRIPTS, "empty", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    ask_harness.ask("empty", words="When was my last call with Quarkle?")
    turn = ask_harness.settled()
    badge = turn.locator(".turn-state")
    assert badge.text_content() == label
    assert badge.get_attribute("data-state") == "succeeded"
    _assert_announcement(ask_harness, spoken)
    assert turn.locator(".turn-answer").inner_text() == answer
    assert turn.locator("a, [data-action=open], .turn-outcome, .turn-citations").count() == 0
    assert turn.locator(".turn-uncited").is_visible()
    if status == "unverified":
        assert "full name" in turn.inner_text()
    assert badge.evaluate(
        "el => getComputedStyle(el).color === getComputedStyle(el.closest('.turn')"
        ".querySelector('.turn-uncited')).color")


@pytest.mark.parametrize(("citations", "expected"), [
    ([], "Unverified"),
    ([citation(1, "broken-id", source_kind="krisp")], "Unverified"),
    ([citation(2, DOC_ID, source_kind="krisp")], "Unverified"),
    ([citation(1, DOC_ID, source_kind="calendar")], "Unverified"),
    ([None, citation(1, DOC_ID, source_kind="krisp")], "Unverified"),
    ([citation(1, DOC_ID, withheld=True)], "Withheld"),
    ([citation(1, DOC_ID, source_kind="krisp", sensitivity=None)], "Withheld"),
    ([citation(1, DOC_ID, source_kind="krisp", sensitivity="confidential")], "Withheld"),
])
@pytest.mark.parametrize("partial", [False, True])
def test_a_malformed_call_reply_cannot_claim_a_date_or_reveal_a_withheld_source(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch, partial: bool,
    citations: list[dict[str, Any] | None], expected: str,
) -> None:
    # Defend the presentation even when the server sent inconsistent fields.
    payload = result(call_status="unverified" if partial else "verified",
                     answer="Claim on 2026-04-12 [1].", incomplete=partial,
                     meeting_evidence=partial, citations=citations, sub_queries=[])
    monkeypatch.setitem(SCRIPTS, "broken", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    ask_harness.ask("broken")
    turn = ask_harness.settled()
    assert turn.locator(".turn-state").text_content() == expected
    assert turn.locator("a, [data-action=open]").count() == 0
    assert turn.locator(".turn-suggestion").count() == 0
    assert "2026-04-12" not in turn.inner_text()
    assert "Quarkle ledger" not in turn.inner_text()
    assert DOC_ID not in turn.inner_html()


def test_transcript_evidence_badge(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = result(answer="Aster spoke [1].", meeting_evidence=True, used_chat=False,
                     citations=[citation(1, DOC_ID, source_kind="krisp")])
    monkeypatch.setitem(SCRIPTS, "speakers", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    ask_harness.ask("speakers", words="Who spoke at the last meeting?")
    turn = ask_harness.settled()
    assert turn.locator(".turn-state").text_content() == "Transcript evidence"
    assert turn.locator(".turn-answer button.turn-cite").get_attribute("href") is None


def test_agent_examples_fill_editable_questions_and_open_tasks(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = ask_harness.page
    page.set_viewport_size({"width": 375, "height": 812})
    payload = result(answer="Open · Send the draft [1].", action_items=True,
                     meeting_evidence=True, used_chat=False,
                     citations=[citation(1, DOC_ID, source_kind="manual")])
    monkeypatch.setitem(SCRIPTS, "tasks", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    for label, question in [
        ("Recent meetings", "List my last 5 meetings"),
        ("Decisions", "What did we decide in our last meeting?"),
        ("Open tasks", "What are my open action items?"),
    ]:
        page.get_by_role("button", name=label, exact=True).click()
        assert page.input_value("#agent-question") == question
    assert page.locator("#agent-examples").evaluate("(el) => el.scrollWidth <= el.clientWidth")
    ask_harness.ask("tasks")
    turn = ask_harness.settled()
    assert turn.locator(".turn-state").text_content() == "Recorded tasks"
    assert turn.locator(".turn-suggestion").count() == 0
    assert turn.locator(".turn-answer button.turn-cite").get_attribute("href") is None


def test_incomplete_empty_tasks_badge(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = result(answer="Partial results.", action_items=True, incomplete=True,
                     meeting_evidence=True, used_chat=False, citations=[])
    monkeypatch.setitem(SCRIPTS, "partial", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    ask_harness.ask("partial", words="List tasks")
    turn = ask_harness.settled()
    assert turn.locator(".turn-state").text_content() == "Partial results"


def test_more_examples_selects_placeholders_on_mobile(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    page.set_viewport_size({"width": 375, "height": 812})
    ask_harness.open_tab()
    toggle = page.get_by_role("button", name="More examples", exact=True)
    field = page.locator("#agent-question")
    assert toggle.get_attribute("aria-expanded", timeout=1800) == "false"
    toggle.press("Enter")
    page.keyboard.press("Tab")
    assert page.get_by_role("button", name="Last conversation").evaluate(
        "el => el === document.activeElement"
    )
    page.keyboard.press("Escape")
    assert toggle.evaluate("el => el === document.activeElement")
    for label, question, placeholder in [
        ("Last conversation", "When did I last talk to [person]?", "[person]"),
        ("Meeting recap", "What did we discuss in the last [topic] meeting?", "[topic]"),
    ]:
        toggle.press("Enter")
        assert toggle.get_attribute("aria-expanded") == "true"
        assert page.locator("#agent-examples").evaluate("el => el.scrollWidth <= el.clientWidth")
        choice = page.get_by_role("button", name=label)
        assert choice.evaluate("el => el.offsetHeight >= 44")
        choice.press("Enter")
        assert toggle.get_attribute("aria-expanded") == "false"
        assert field.input_value() == question
        selected = field.evaluate("el => el.value.slice(el.selectionStart, el.selectionEnd)")
        assert selected == placeholder
        page.keyboard.insert_text("Quill")
        assert field.input_value() == question.replace(placeholder, "Quill")
    assert ask_harness.fake.asks == []


@pytest.mark.parametrize("dated", [True, False])
def test_meeting_shortcuts_reuse_history_and_mode_without_auto_submit(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch, dated: bool,
) -> None:
    page = ask_harness.page
    page.set_viewport_size({"width": 375, "height": 812})
    ask_harness.fake.config = {**ask_harness.fake.config, "modes": ["hybrid", "auto"]}
    answer = "Meeting on 2026-01-01 [1]."
    flags = {"call_status": "verified"} if dated else {"meeting_evidence": True}
    payload = result(answer=answer, citations=[citation(1, DOC_ID, source_kind="krisp")], **flags)
    monkeypatch.setitem(SCRIPTS, "meeting", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    page.locator("#agent-mode").select_option("auto", force=True)
    ask_harness.ask("meeting", words="Summarize the last ZRX meeting.")
    turn = ask_harness.settled()
    assert turn.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.locator("#agent-mode").select_option("hybrid", force=True)
    page.check("#agent-no-loop")
    assert turn.get_by_role("button", name="Who owns it?").is_hidden()
    page.uncheck("#agent-no-loop")
    for label in ["Who owns it?", "When is it due?", "What changed?"]:
        button = turn.get_by_role("button", name=label, exact=True)
        assert button.evaluate("el => el.offsetHeight >= 44")
        button.click()
        page.locator("#agent-follow-up").wait_for()
        assert page.locator("#agent-no-loop").is_disabled()
        assert page.locator("#agent-mode").input_value() == "auto"
        assert page.locator("#agent-question").is_editable()
        expected = "What changed since the previous meeting?" if label == "What changed?" else label
        ask_harness.wait_until(
            lambda expected=expected: page.input_value("#agent-question") == expected,
            "confirmed meeting shortcut",
        )
        assert len(ask_harness.fake.asks) == 1
    page.click("#agent-submit")
    ask_harness.wait_until(lambda: len(ask_harness.fake.asks) == 2, "follow-up submitted")
    assert ask_harness.fake.asks[-1] == {
        "question": "What changed since the previous meeting?",
        "mode": "auto", "no_loop": False,
        "history": [{"question": ask_harness.fake.asks[0]["question"], "answer": answer}],
        "history_job_ids": [next(iter(ask_harness.fake.jobs))],
    }


def test_incomplete_transcripts_show_dated_examples_without_a_winner(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = result(answer="Some dates are missing. Example [1].", call_status="unverified",
                     meeting_evidence=True, used_chat=False, incomplete=True,
                     citations=[citation(1, DOC_ID, source_kind="krisp")])
    monkeypatch.setitem(SCRIPTS, "partial", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    ask_harness.ask("partial", words="When was the last transcript?")
    turn = ask_harness.settled()
    assert turn.locator(".turn-state").text_content() == "Partial results"
    assert turn.locator(".turn-answer button.turn-cite").get_attribute("href") is None
    assert turn.locator(".turn-suggestion").count() == 0
    _assert_announcement(ask_harness, "Agent: meeting dates incomplete.")


def test_unknown_suggestions_are_linked_separately_from_open_tasks(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = result(answer="Unknown · Draft summary [1].", action_items=True,
                     meeting_suggestions=True, meeting_evidence=True, used_chat=False,
                     citations=[citation(1, DOC_ID, source_kind="krisp")])
    monkeypatch.setitem(SCRIPTS, "ideas", [Frame("succeeded", [], payload, cancellable=False)])
    ask_harness.open_tab()
    ask_harness.ask("ideas", words="List meeting action items")
    turn = ask_harness.settled()
    assert turn.locator(".turn-state").text_content() == "Meeting suggestions"
    assert turn.locator(".turn-answer button.turn-cite").get_attribute("href") is None
    assert turn.locator(".turn-suggestion").count() == 0


def test_follow_up_posts_managed_history_ids(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    first = _ask_next(ask_harness, "quick")
    job = first.get_attribute("data-job-id")
    _follow_up(ask_harness)
    _ask_next(ask_harness, "quick")
    assert ask_harness.fake.asks[-1]["history_job_ids"] == [job]


@pytest.mark.parametrize("action", [".turn-follow-up", ".turn-answer [data-action=open]"])
def test_withdrawn_answer_cannot_be_used(ask_harness: AskHarness, action: str) -> None:
    ask_harness.open_tab()
    page = ask_harness.page
    turn = _ask_next(ask_harness, "answer")
    job = next(iter(ask_harness.fake.jobs.values()))
    assert job.frame.result
    answer = turn.locator(".turn-answer").inner_text()
    response = {**ask_harness.fake.snapshot(job), "result": {
        "answer": None, "sub_queries": None, "citations": [], "title_withheld": True,
    }}
    page.route("**/api/jobs/*", lambda route: route.fulfill(json=response))
    turn.locator(action).click()
    page.wait_for_timeout(250)
    assert page.is_visible("#tab-agent") and not page.is_visible("#agent-follow-up")
    assert answer not in page.inner_text("#tab-agent")
    assert turn.locator(".turn-withheld").count() == 1
    assert DOC_ID not in page.inner_html("#tab-agent")


def test_recheck_rejects_denied_context_before_submit(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    page = ask_harness.page
    turn = _ask_next(ask_harness, "quick")
    _follow_up(ask_harness)
    job = next(iter(ask_harness.fake.jobs.values()))
    response = {**ask_harness.fake.snapshot(job), "result": {
        "answer": None, "sub_queries": None, "citations": [], "title_withheld": True,
    }}
    page.route("**/api/jobs/*", lambda route: route.fulfill(json=response))
    page.fill("#agent-question", "A second question")
    page.click("#agent-submit")
    turn.locator(".turn-withheld").wait_for(timeout=SETTLE_MS)
    assert len(ask_harness.fake.asks) == 1 and not page.is_visible("#agent-follow-up")
    assert page.input_value("#agent-question") == "A second question"


def test_retained_sources_recheck_after_pageshow(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    page = ask_harness.page
    turn = _ask_next(ask_harness, "answer")
    answer = turn.locator(".turn-answer").inner_text()
    held: list[Any] = []
    page.route("**/api/jobs/*", lambda route: held.append(route))
    with page.expect_request("**/api/jobs/*"):
        page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted:true}))")
    assert answer not in turn.inner_text() and DOC_ID not in turn.inner_html()
    held[0].fulfill(status=503, json={})
    turn.locator(".turn-withheld").wait_for(timeout=SETTLE_MS)
    page.unroute("**/api/jobs/*")
    turn.locator(".turn-retry").click()
    assert turn.locator(".turn-answer").inner_text() == answer


def test_delayed_citation_cannot_reopen_a_retired_tab(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    page = ask_harness.page
    turn = _ask_next(ask_harness, "answer")
    held: list[Any] = []
    page.route("**/api/jobs/*", lambda route: held.append(route))
    with page.expect_request("**/api/jobs/*"):
        turn.locator(".turn-open").click()
    with page.expect_event("requestfailed", predicate=lambda r: "/api/jobs/" in r.url):
        page.click('.tab[data-tab="ingest"]')
    assert turn.locator(".turn-answer, .turn-open, .turn-cite").count() == 0
    held[0].fulfill(json=ask_harness.fake.snapshot(next(iter(ask_harness.fake.jobs.values()))))
    assert DOC_ID not in page.url and page.is_visible("#tab-ingest")
