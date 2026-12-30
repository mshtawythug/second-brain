"""The Agent tab's mode select (UI-05), EXECUTED in a real browser.

Hermetic: ``/api/ask/config`` and ``/api/ask`` are the routed stubs of
``tests/ui_ask_harness.py``, whose config keys ``tests/test_ui_ask_wire_contract.py``
proves equal to the real route's. The select lists what the config offers, stays
hidden when that is ``hybrid`` alone, and the submitted body carries the chosen
mode; a follow-up keeps its turn's mode. The harness fixture fails a test on any
page error, logged error or dialog.

No PII: nonsense words.
"""
from __future__ import annotations

from typing import Any

import pytest

from tests.ui_ask_harness import (
    ALL_MODES,
    SETTLE_MS,
    AskHarness,
    _ask_harness_fixture,  # noqa: F401 — registers `ask_harness`
)
from tests.ui_ingest_harness import (
    _browser_fixture,  # noqa: F401 — registers `browser`
    _static_origin_fixture,  # noqa: F401 — registers `static_origin`
)

pytestmark = pytest.mark.browser


def _offer_all(ask_harness: AskHarness) -> None:
    ask_harness.fake.config = {
        **ask_harness.fake.config, "modes": ALL_MODES, "graph_modes_reason": None,
    }


def _ask_and_settle(ask_harness: AskHarness, words: str) -> None:
    count = len(ask_harness.fake.asks)
    ask_harness.ask("quick", words=words)
    ask_harness.page.wait_for_function(
        "(n) => document.querySelectorAll('#agent-turns > li').length > n",
        arg=count, timeout=SETTLE_MS)
    ask_harness.settled()


def test_the_select_lists_the_offered_modes_and_sends_the_chosen_one(
    ask_harness: AskHarness,
) -> None:
    page = ask_harness.page
    _offer_all(ask_harness)
    ask_harness.open_tab()

    select = page.locator("#agent-mode")
    assert page.locator("#agent-mode-field").is_visible()
    values = select.locator("option").evaluate_all("(os) => os.map((o) => o.value)")
    assert values == ALL_MODES
    assert select.input_value() == "hybrid"
    assert page.locator("label[for='agent-mode']").inner_text() == "Search mode"
    assert select.get_attribute("aria-describedby") == "agent-mode-hint"
    assert "entity graph" in page.locator("#agent-mode-hint").inner_text()

    # Chosen the way a reader does: through the designed picker (M5), which
    # writes the hidden select. The select stays the value holder ask.js reads.
    _pick(page, "Fuse: notes and the entity graph")
    assert select.input_value() == "fuse"
    _ask_and_settle(ask_harness, "fused")
    _pick(page, "Hybrid: notes only")
    _ask_and_settle(ask_harness, "plain")

    assert [body.get("mode") for body in ask_harness.fake.asks] == ["fuse", None]
    # A hybrid ask's body is unchanged from before UI-05: no mode key at all.
    assert set(ask_harness.fake.asks[-1]) == {"question", "no_loop"}


def _pick(page: Any, label: str) -> None:
    page.click("#agent-mode-picker")
    page.locator("#agent-mode + .picker [role=option]", has_text=label).click()


def test_the_select_is_hidden_when_only_hybrid_is_offered(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    ask_harness.fake.config = {
        **ask_harness.fake.config, "modes": ["hybrid"], "graph_modes_reason": "age_unavailable",
    }
    ask_harness.open_tab()

    assert page.locator("#agent-mode-field").is_hidden()
    _ask_and_settle(ask_harness, "plain")
    assert "mode" not in ask_harness.fake.asks[-1]


def test_a_follow_up_keeps_the_mode_of_its_turn(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    _offer_all(ask_harness)
    ask_harness.open_tab()
    select = page.locator("#agent-mode")
    select.select_option("local", force=True)
    _ask_and_settle(ask_harness, "first")
    select.select_option("hybrid", force=True)

    ask_harness.turn(0).locator("button.turn-follow-up").click()
    page.locator("#agent-follow-up").wait_for(state="visible")
    assert select.input_value() == "local"
    assert select.is_disabled()
    _ask_and_settle(ask_harness, "second")

    assert [body.get("mode") for body in ask_harness.fake.asks] == ["local", "local"]
    assert ask_harness.fake.asks[-1]["history"][0]["question"] == "scenario:quick first"
    assert select.is_enabled()  # the follow-up is spent: the select is free again


def test_the_select_starts_on_hybrid_wherever_the_config_lists_it(
    ask_harness: AskHarness,
) -> None:
    """The server lists hybrid first, but the tab does not rely on the order."""
    page = ask_harness.page
    ask_harness.fake.config = {
        **ask_harness.fake.config, "modes": ["fuse", "hybrid", "local"],
        "graph_modes_reason": None,
    }
    ask_harness.open_tab()

    assert page.locator("#agent-mode").input_value() == "hybrid"
    _ask_and_settle(ask_harness, "plain")
    assert "mode" not in ask_harness.fake.asks[-1]


def test_a_follow_up_sends_its_turns_mode_not_the_selects_value(
    ask_harness: AskHarness,
) -> None:
    """The follow-up's mode is the record's, whatever the disabled select now shows."""
    page = ask_harness.page
    _offer_all(ask_harness)
    ask_harness.open_tab()
    page.locator("#agent-mode").select_option("local", force=True)
    _ask_and_settle(ask_harness, "first")

    ask_harness.turn(0).locator("button.turn-follow-up").click()
    page.locator("#agent-follow-up").wait_for(state="visible")
    # Not a user path (the select is disabled): a script moves the widget under
    # the follow-up, which must not change what is sent.
    page.evaluate("() => { document.getElementById('agent-mode').value = 'auto'; }")
    _ask_and_settle(ask_harness, "second")

    assert [body.get("mode") for body in ask_harness.fake.asks] == ["local", "local"]


def _set_modes(ask_harness: AskHarness, modes: Any, *, drop: bool = False) -> None:
    config = {**ask_harness.fake.config, "modes": modes, "graph_modes_reason": None}
    if drop:
        del config["modes"]
    ask_harness.fake.config = config


def test_a_failed_config_load_leaves_the_select_hidden(ask_harness: AskHarness) -> None:
    """A 500 from /api/ask/config: the notice says so, and no mode field appears."""
    page = ask_harness.page
    page.route("**/api/ask/config", lambda route: route.fulfill(
        status=500, content_type="application/json",
        body='{"error": {"code": "internal_error", "message": "synthetic"}}'))
    page.click('.tab[data-tab="agent"]')
    notice = page.locator("#agent-unavailable")
    notice.wait_for(state="visible", timeout=SETTLE_MS)

    assert "Could not load the agent settings" in notice.inner_text()
    assert page.locator("#agent-mode-field").is_hidden()
    assert page.locator("#agent-fieldset").get_attribute("disabled") is not None


def test_an_unknown_mode_is_offered_under_its_own_name(ask_harness: AskHarness) -> None:
    """A mode the server adds later, with no label in ask.js, shows its name."""
    page = ask_harness.page
    _set_modes(ask_harness, ["hybrid", "global"])
    ask_harness.open_tab()

    assert page.locator("#agent-mode-field").is_visible()
    labels = page.locator("#agent-mode option").evaluate_all(
        "(os) => os.map((o) => [o.value, o.textContent])")
    assert labels == [["hybrid", "Hybrid: notes only"], ["global", "global"]]
    page.locator("#agent-mode").select_option("global", force=True)
    _ask_and_settle(ask_harness, "globed")
    assert ask_harness.fake.asks[-1]["mode"] == "global"


@pytest.mark.parametrize(
    ("modes", "drop"),
    [("hybrid,fuse", False), ({"0": "fuse"}, False), (None, False), (7, False), (None, True)],
    ids=["string", "object", "null", "number", "missing"],
)
def test_modes_that_are_not_a_list_fall_back_to_hybrid(
    ask_harness: AskHarness, modes: Any, drop: bool
) -> None:
    """No page error (the harness fails on one), no field, and a hybrid ask works."""
    page = ask_harness.page
    _set_modes(ask_harness, modes, drop=drop)
    ask_harness.open_tab()

    assert page.locator("#agent-mode-field").is_hidden()
    assert page.locator("#agent-mode option").count() == 0
    _ask_and_settle(ask_harness, "plain")
    assert set(ask_harness.fake.asks[-1]) == {"question", "no_loop"}


def test_only_string_modes_become_options(ask_harness: AskHarness) -> None:
    page = ask_harness.page
    _set_modes(ask_harness, ["hybrid", "global", 7, None])
    ask_harness.open_tab()

    values = page.locator("#agent-mode option").evaluate_all("(os) => os.map((o) => o.value)")
    assert values == ["hybrid", "global"]
    assert page.locator("#agent-mode").input_value() == "hybrid"


def _choice(h: AskHarness, *, follow: bool) -> None:
    _offer_all(h)
    h.open_tab()
    h.page.locator("#agent-mode").select_option("fuse", force=True)
    if follow:
        _ask_and_settle(h, "start")
        h.turn().locator(".turn-follow-up").first.click()
        h.page.wait_for_selector("#agent-follow-up")
    h.page.fill("#agent-question", "scenario:quick continue")
    h.page.locator("#agent-question").evaluate("q=>q.setSelectionRange(1, 6, 'backward')")


def _wait_for_decision(page: Any) -> None:
    page.wait_for_function(
        """() => !!document.querySelector('#agent-mode-warning:not([hidden]),'
             + '#agent-error:not([hidden]),#agent-turns li')""", timeout=SETTLE_MS,
    )


@pytest.mark.parametrize("follow", [False, True])
def test_lost_mode_requires_decision_and_another_submit(
    ask_harness: AskHarness, follow: bool,
) -> None:
    h, page = ask_harness, ask_harness.page
    _choice(h, follow=follow)
    _set_modes(h, ["hybrid"])
    for button in ("cancel", "hybrid"):
        page.click("#agent-submit")
        page.wait_for_selector("#agent-mode-warning", timeout=SETTLE_MS)
        assert len(h.fake.asks) == int(follow)
        assert page.input_value("#agent-mode") == "fuse"
        page.click("#agent-mode-" + button)
        field = page.locator("#agent-question")
        assert field.input_value() == "scenario:quick continue"
        assert field.evaluate("""q=>q===document.activeElement && q.selectionStart===1
                                && q.selectionEnd===6 && q.selectionDirection==='backward'""")
        assert page.is_visible("#agent-follow-up") is follow
        if button == "cancel":
            assert page.input_value("#agent-mode") == "fuse"
    assert len(h.fake.asks) == int(follow)
    assert page.input_value("#agent-mode") == "hybrid"
    assert page.is_hidden("#agent-mode-field")
    page.click("#agent-submit")
    page.wait_for_function("(n)=>document.querySelectorAll('#agent-turns > li').length>n",
                           arg=int(follow), timeout=SETTLE_MS)
    h.settled()
    body = h.fake.asks[-1]
    assert "mode" not in body
    if follow:
        assert body["history_job_ids"] == [h.turn(1).get_attribute("data-job-id")]
        assert body["history"][0]["question"] == "scenario:quick start"
    else:
        assert set(body) == {"question", "no_loop"}


@pytest.mark.parametrize("change", ["mode", "text", "tab", "quick", "none"])
def test_submission_checks_capability_once_and_ignores_changed_intent(
    ask_harness: AskHarness, change: str,
) -> None:
    h, page = ask_harness, ask_harness.page
    _choice(h, follow=False)
    held: list[Any] = []
    page.route("**/api/ask/config", held.append)
    page.evaluate("""() => {
        const form = document.getElementById('agent-form');
        form.requestSubmit(); form.requestSubmit();
    }""")
    h.wait_until(lambda: held or h.fake.asks, "mode verification")
    assert len(held) == 1 and not h.fake.asks
    if change == "mode":
        page.locator("#agent-mode").select_option("auto", force=True)
    elif change == "text":
        page.fill("#agent-question", "new question")
    elif change == "tab":
        page.click('.tab[data-tab="notes"]')
        page.click('.tab[data-tab="agent"]')
    elif change == "quick":
        page.check("#agent-no-loop")
    held[0].fulfill(json=h.fake.config)
    if change == "none":
        h.wait_until(lambda: h.fake.asks, "authorized request")
        assert len(h.fake.asks) == 1 and h.fake.asks[0]["mode"] == "fuse"
    else:
        page.wait_for_selector("#agent-submit:enabled", timeout=SETTLE_MS)
        assert not h.fake.asks
        assert page.input_value("#agent-question") == (
            "new question" if change == "text" else "scenario:quick continue")


@pytest.mark.parametrize("code", ["mode_unavailable", "unknown_field", "internal_error",
                                  "invalid_history"])
def test_submit_errors_are_bounded_and_do_not_resend(
    ask_harness: AskHarness, code: str,
) -> None:
    h, page = ask_harness, ask_harness.page
    _choice(h, follow=True)
    posts: list[dict[str, Any]] = []

    def deny(route: Any) -> None:
        posts.append(route.request.post_data_json)
        route.fulfill(status=400, json={"error": {"code": code,
                      "message": "<img onerror=alert(1)> SYNTHETIC_KEY" * 250}})

    page.route("**/api/ask", deny)
    page.click("#agent-submit")
    page.wait_for_selector("#agent-mode-warning" if code == "mode_unavailable" else "#agent-error",
                           timeout=SETTLE_MS)
    assert "SYNTHETIC_KEY" not in page.content()
    assert len(posts) == 1 and posts[0]["mode"] == "fuse"
    assert posts[0]["history_job_ids"] == [h.turn().get_attribute("data-job-id")]
    assert page.input_value("#agent-question") == "scenario:quick continue"
    if code == "invalid_history":
        assert "earlier answer" in page.inner_text("#agent-error")
        assert not page.is_visible("#agent-follow-up")


@pytest.mark.parametrize("disabled", [True, False])
def test_changed_capability_cannot_submit(ask_harness: AskHarness, disabled: bool) -> None:
    h, page = ask_harness, ask_harness.page
    _choice(h, follow=False)
    if disabled:
        h.fake.config.update(enabled=False, reason="read_only")
    else:
        page.route("**/api/ask/config", lambda r: r.fulfill(
            status=503, json={"error": {"code": "internal_error", "message": "SYNTHETIC_KEY"}}))
    page.click("#agent-submit")
    _wait_for_decision(page)
    assert not h.fake.asks
    assert "SYNTHETIC_KEY" not in page.content()
    assert page.input_value("#agent-question") == "scenario:quick continue"
    assert page.locator("#agent-question").evaluate("q => q === document.activeElement")


def test_explicit_hybrid_rechecks_a_withdrawn_parent(ask_harness: AskHarness) -> None:
    h, page = ask_harness, ask_harness.page
    _choice(h, follow=True)
    _set_modes(h, ["hybrid"])
    page.click("#agent-submit")
    page.wait_for_selector("#agent-mode-warning")
    assert "follow-up" in page.inner_text("#agent-mode-message")
    page.click("#agent-mode-hybrid")
    job = next(iter(h.fake.jobs.values()))
    denied = {**h.fake.snapshot(job), "result": {"title_withheld": True, "answer": None,
              "citations": [], "sub_queries": None}}
    page.route("**/api/jobs/" + job.id + "*", lambda r: r.fulfill(json=denied))
    page.click("#agent-submit")
    page.wait_for_selector("#agent-error", timeout=SETTLE_MS)
    assert "earlier answer" in page.inner_text("#agent-error")
    assert not page.is_visible("#agent-follow-up")
    assert page.input_value("#agent-question") == "scenario:quick continue"
    assert len(h.fake.asks) == 1


def test_fresh_question_limit_applies_before_post(ask_harness: AskHarness) -> None:
    h, page = ask_harness, ask_harness.page
    _choice(h, follow=False)
    h.fake.config.update(max_question_chars=10)
    page.click("#agent-submit")
    _wait_for_decision(page)
    assert not h.fake.asks
    assert "limit is 10" in page.inner_text("#agent-error")


def test_checked_choice_survives_reentry_when_old_config_arrives_last(
    ask_harness: AskHarness,
) -> None:
    h, page = ask_harness, ask_harness.page
    held: list[Any] = []
    page.route("**/api/ask/config", held.append, times=1)
    page.click('.tab[data-tab="agent"]')
    h.wait_until(lambda: held, "initial config")
    page.click('.tab[data-tab="notes"]')
    _set_modes(h, ["hybrid"])
    page.click('.tab[data-tab="agent"]')
    held[0].fulfill(json={**h.fake.config, "modes": ALL_MODES})
    page.wait_for_selector("#agent-fieldset:enabled")
    assert page.locator("#agent-mode-field").is_hidden()
    assert page.locator("#agent-mode option").count() == 1


def test_late_acceptance_does_not_erase_later_typing(ask_harness: AskHarness) -> None:
    h, page = ask_harness, ask_harness.page
    _choice(h, follow=False)
    held: list[Any] = []
    page.route("**/api/ask", held.append, times=1)
    page.click("#agent-submit")
    h.wait_until(lambda: held, "held submit")
    page.fill("#agent-question", "new draft")
    held[0].fallback()
    h.settled()
    assert page.input_value("#agent-question") == "new draft"
    assert h.fake.asks == [{"question": "scenario:quick continue", "mode": "fuse",
                            "no_loop": False}]


def test_late_follow_up_cannot_attach_to_a_new_question(ask_harness: AskHarness) -> None:
    h, page = ask_harness, ask_harness.page
    _offer_all(h)
    h.open_tab()
    _ask_and_settle(h, "earlier")
    held: list[Any] = []
    job = h.turn().get_attribute("data-job-id")
    page.route("**/api/jobs/" + job + "*", lambda route: held.append(route), times=1)
    with page.expect_request("**/api/jobs/" + job + "*"):
        h.turn().locator(".turn-follow-up").first.click()
    question = page.locator("#agent-question")
    question.fill("A separate question")
    with page.expect_response("**/api/jobs/" + job + "*") as check:
        held[0].fallback()
    check.value.finished()
    page.evaluate("() => new Promise(done => requestAnimationFrame(done))")
    assert question.input_value() == "A separate question"
    assert page.locator("#agent-follow-up").is_hidden()
    assert not page.locator("#agent-mode").is_disabled()
