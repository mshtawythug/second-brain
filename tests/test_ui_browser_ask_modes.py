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
