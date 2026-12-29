"""PR-V (UI round 2): the Ingest and Agent sheets — U2-25, U2-30 and U2-22, in a real browser.

* U2-25: at 1440, 1920 and 2560 px Recent jobs sits directly under Jobs, the
  Ingest pane is at most 80rem wide (equal to it at 1920 and 2560) and centred,
  and the Agent pane is centred at its 46rem measure; nothing scrolls sideways.
* U2-30: an Agent failure shows no literal backtick and no raw error code (a
  backticked span is a ``<code>`` node); after a ``chat_unavailable`` failure a
  notice above the form stays until an ask succeeds; the Inbox's "not set up"
  state is a plain sentence naming ``drop-folders.toml`` and the guide; Ingest is
  disabled in inbox mode until a file is picked; job times carry no seconds
  today, and ``formatDay`` plus the time beyond today.
* U2-22: at <=1279 px or on a coarse pointer every button, field, picker and
  switch/radio label in both sheets is at least 44 px tall; at 1280 px with a
  fine pointer every control is at least 24x24.

Hermetic: the RM-11 / RM-18b harnesses (``tests/ui_ingest_harness.py``,
``tests/ui_ask_harness.py``) and the layout shell's stubs
(``tests/ui_layout_support.py``) answer every ``/api/**`` call. Synthetic data
only: nonsense words and file names.
"""
from __future__ import annotations

import re
from typing import Any

import pytest

from brain.ask_errors import OLLAMA_UNAVAILABLE
from tests.ui_ask_harness import (
    SCRIPTS,
    AskHarness,
    Frame,
    _ask_harness_fixture,  # noqa: F401 — registers `ask_harness`
    result,
)
from tests.ui_ingest_harness import (
    Harness,
    _browser_fixture,  # noqa: F401 — registers `browser`
    _harness_fixture,  # noqa: F401 — registers `harness`
    _static_origin_fixture,  # noqa: F401 — registers `static_origin`
)
from tests.ui_layout_support import boot, rem, settle

pytestmark = pytest.mark.browser

WIDE = (1440, 1920, 2560)
HEIGHT = 900

#: The start command OLLAMA_UNAVAILABLE carries between backticks.
START_COMMAND = "brew services start ollama"

#: Spec U2-30's Inbox sentence, as rendered (the backticked spans become <code>).
INBOX_UNCONFIGURED = (
    "No inbox folder is set up yet. Add a manual drop folder to drop-folders.toml in "
    "your brain home\u00a0— docs/guides/drop-folders.md explains it."
)

#: Box of a selector, or None when it is not rendered.
_BOX_JS = """(sel) => {
  const el = document.querySelector(sel);
  if (!el || !el.checkVisibility()) return null;
  const r = el.getBoundingClientRect();
  return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width};
}"""

#: Every element inside a pane that would scroll sideways.
_OVERFLOW_JS = """(pane) => {
  const out = {};
  const root = document.scrollingElement;
  if (root.scrollWidth > root.clientWidth) out.page = root.scrollWidth - root.clientWidth;
  for (const el of [document.querySelector(pane), ...document.querySelectorAll(`${pane} *`)]) {
    if (!el.checkVisibility()) continue;
    const style = getComputedStyle(el);
    const scrolls = ['auto', 'scroll'].includes(style.overflowX);
    if ((scrolls || el.matches(pane)) && el.scrollWidth > el.clientWidth + 0.5) {
      out[el.id || el.className || el.tagName] = el.scrollWidth - el.clientWidth;
    }
  }
  return out;
}"""


def _box(page: Any, selector: str) -> dict[str, float]:
    box: dict[str, float] | None = page.evaluate(_BOX_JS, selector)
    assert box is not None, f"{selector} is not rendered"
    return box


def _centred_in(page: Any, inner: str, outer: str) -> None:
    pane = page.evaluate(
        "(sel) => { const el = document.querySelector(sel);"
        " const r = el.getBoundingClientRect();"
        " return {left: r.left, inner: el.clientWidth}; }", outer)
    box = _box(page, inner)
    left_gap = box["left"] - pane["left"]
    right_gap = pane["left"] + pane["inner"] - box["right"]
    assert abs(left_gap - right_gap) <= 1, (inner, left_gap, right_gap)


# ------------------------------------------------------------- U2-25 layout --


@pytest.mark.parametrize("width", WIDE)
def test_recent_jobs_sits_directly_under_jobs_and_the_pane_is_capped_and_centred(
    harness: Harness, width: int,
) -> None:
    page = harness.page
    page.set_viewport_size({"width": width, "height": HEIGHT})
    harness.open_tab()
    settle(page)

    jobs = _box(page, ".ingest-jobs")
    history = _box(page, ".ingest-history")
    form = _box(page, ".ingest-form")
    gap = float(page.evaluate(
        "() => parseFloat(getComputedStyle(document.querySelector('.ingest-layout')).rowGap)"))
    # Directly under: one row gap between them, whatever the form's height.
    assert abs(history["top"] - (jobs["bottom"] + gap)) <= 1, (width, jobs, history)
    assert form["bottom"] - form["top"] > history["top"] - jobs["top"], (
        "the form must be taller than Jobs for this to test anything")
    assert abs(history["left"] - jobs["left"]) <= 1
    cap = 80 * rem(page)
    layout = _box(page, ".ingest-layout")
    assert layout["width"] <= cap + 0.5, (width, layout)
    if width >= 1920:
        assert abs(layout["width"] - cap) <= 0.5, (width, layout)
    _centred_in(page, ".ingest-layout", "#tab-ingest")
    assert page.evaluate(_OVERFLOW_JS, "#tab-ingest") == {}


@pytest.mark.parametrize("width", WIDE)
def test_the_agent_pane_is_centred_at_its_measure(ask_harness: AskHarness, width: int) -> None:
    page = ask_harness.page
    page.set_viewport_size({"width": width, "height": HEIGHT})
    ask_harness.open_tab()
    settle(page)

    layout = _box(page, ".agent-layout")
    assert abs(layout["width"] - 46 * rem(page)) <= 0.5, (width, layout)
    _centred_in(page, ".agent-layout", "#tab-agent")
    assert page.evaluate(_OVERFLOW_JS, "#tab-agent") == {}


# ---------------------------------------------------- U2-30 Agent failures --


@pytest.fixture(name="scripts")
def _scripts_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two failures with the real server's codes and sentences (``ask_service``)."""
    monkeypatch.setitem(SCRIPTS, "ollama", [Frame(
        "failed", [], None, {"code": "chat_unavailable", "message": OLLAMA_UNAVAILABLE},
        cancellable=False)])
    monkeypatch.setitem(SCRIPTS, "synth", [Frame(
        "failed", [], None,
        {"code": "synthesis_failed", "message": "answer synthesis failed (EnrichmentError)"},
        cancellable=False)])


def _notice(page: Any) -> Any:
    return page.locator("#tab-agent .agent-model-notice")


def _ask_and_settle(ask_harness: AskHarness, scenario: str, turns: int) -> Any:
    """Ask, wait for the new turn to be the newest of ``turns``, then for it to settle."""
    ask_harness.ask(scenario)
    ask_harness.page.wait_for_function(
        "(n) => document.querySelectorAll('#agent-turns > li').length === n", arg=turns)
    return ask_harness.settled()


@pytest.mark.usefixtures("scripts")
def test_a_failure_shows_code_spans_as_code_and_never_the_raw_code(
    ask_harness: AskHarness,
) -> None:
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("ollama")
    turn = ask_harness.settled()

    message = turn.locator(".turn-message")
    assert "`" not in message.inner_text()
    assert message.locator("code").all_inner_texts() == [START_COMMAND]
    assert message.inner_text() == OLLAMA_UNAVAILABLE.replace("`", "")
    pane = page.locator("#tab-agent").inner_text()
    assert "chat_unavailable" not in pane
    assert "`" not in pane


@pytest.mark.usefixtures("scripts")
def test_the_model_down_notice_stays_until_a_model_answer_succeeds(
    ask_harness: AskHarness, monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = ask_harness.page
    ask_harness.open_tab()
    assert _notice(page).count() == 0 or _notice(page).is_hidden()

    _ask_and_settle(ask_harness, "ollama", 1)
    notice = _notice(page)
    notice.wait_for(state="visible")
    assert notice.inner_text().startswith("The local model isn't running.")
    assert notice.locator("code").all_inner_texts() == [START_COMMAND]
    # Above the form, and the form stays usable: retrying is the next action.
    assert _box(page, "#tab-agent .agent-model-notice")["bottom"] <= _box(
        page, "#agent-form")["top"]
    assert page.locator("#agent-submit").is_enabled()
    assert page.locator("#agent-question").is_enabled()

    # Another kind of failure: the notice stays.
    assert _ask_and_settle(ask_harness, "synth", 2).locator(
        ".turn-outcome").text_content() == "Failed"
    assert notice.is_visible()

    # A transcript lookup does not contact the model, even when its job succeeds.
    lookup = result(answer="I couldn’t verify the latest call from a dated transcript.",
                    call_status="unverified", sub_queries=[], citations=[], fallback_used=True)
    monkeypatch.setitem(SCRIPTS, "lookup", [Frame("succeeded", [], lookup, cancellable=False)])
    _ask_and_settle(ask_harness, "lookup", 3)
    assert notice.is_visible()

    assert _ask_and_settle(ask_harness, "answer", 4).locator(
        ".turn-state").text_content() == "Cited"
    notice.wait_for(state="hidden")


def test_a_hostile_failure_message_still_raises_the_notice_without_a_command(
    ask_harness: AskHarness,
) -> None:
    """``fails`` is chat_unavailable with a message carrying no code span."""
    page = ask_harness.page
    ask_harness.open_tab()
    ask_harness.ask("fails")
    ask_harness.settled()

    notice = _notice(page)
    notice.wait_for(state="visible")
    assert notice.locator("code").count() == 0
    assert notice.locator("img").count() == 0
    assert "isn't running" in notice.inner_text()


# ------------------------------------------- the Agent's text-only notice --


@pytest.fixture(name="fallbacks")
def _fallbacks_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answers retrieved text-only, in the route's shape (``ui/fallback_payload``)."""
    for code in ("transient", "permanent"):
        monkeypatch.setitem(SCRIPTS, f"fb{code}", [Frame(
            "succeeded", [], result(fallback="fts_only", fallback_code=code),
            cancellable=False)])
    # Text-only AND nothing cited: the two used to stack as twin amber callouts.
    monkeypatch.setitem(SCRIPTS, "fbuncited", [Frame(
        "succeeded", [], result(fallback="fts_only", fallback_code="transient", citations=[]),
        cancellable=False)])
    # A stale server's shape: the CLI's note, no code. Never rendered.
    monkeypatch.setitem(SCRIPTS, "fbstale", [Frame(
        "succeeded", [], {**result(), "fallback_note": "OllamaEmbedError stale note"},
        cancellable=False)])


@pytest.mark.usefixtures("fallbacks")
@pytest.mark.parametrize(("code", "words"), [
    ("transient", "the local embedding model isn't running"),
    ("permanent", "Run brain doctor to see why."),
])
def test_a_text_only_answer_says_so_from_the_code(
    ask_harness: AskHarness, code: str, words: str
) -> None:
    ask_harness.open_tab()
    ask_harness.ask(f"fb{code}")
    notice = ask_harness.settled().locator(".turn-notice")

    assert notice.count() == 1
    text = notice.inner_text()
    assert text.startswith("Answered from keyword matches only")
    assert words in text
    assert "`" not in text
    assert notice.locator("code").all_inner_texts() == (
        ["brain doctor"] if code == "permanent" else [])
    if code == "permanent":   # the command never breaks across lines (design review)
        assert notice.locator("code").evaluate(
            "(el) => getComputedStyle(el).whiteSpace") == "nowrap"


#: Every callout in a turn: an element ruled on its LEFT edge only (a badge or a
#: button, boxed on all four sides, is not one).
_CALLOUTS_JS = """(turn) => [...turn.querySelectorAll('*')].filter((el) => {
  const s = getComputedStyle(el);
  const ruled = (side) => s[`border${side}Style`] !== 'none'
    && parseFloat(s[`border${side}Width`]) > 0;
  return ruled('Left') && !ruled('Top') && !ruled('Right') && !ruled('Bottom');
}).map((el) => el.className)"""


@pytest.mark.usefixtures("fallbacks")
def test_a_text_only_uncited_answer_shows_one_callout(ask_harness: AskHarness) -> None:
    """Design review: the notice is the turn's one amber callout; "No note was cited."
    is a plain muted line, so the caveat is shown once."""
    ask_harness.open_tab()
    ask_harness.ask("fbuncited")
    turn = ask_harness.settled()

    uncited = turn.locator(".turn-uncited")
    assert uncited.inner_text() == "No note was cited."
    assert turn.evaluate(_CALLOUTS_JS) == ["turn-notice"]
    assert uncited.evaluate(
        "(el) => { const probe = document.createElement('span');"
        " probe.style.color = 'var(--ink-muted)'; el.after(probe);"
        " const want = getComputedStyle(probe).color; probe.remove();"
        " return getComputedStyle(el).color === want; }")


@pytest.mark.usefixtures("fallbacks")
def test_a_note_without_a_fallback_is_never_shown(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    ask_harness.ask("fbstale")
    turn = ask_harness.settled()

    assert turn.locator(".turn-notice").count() == 0
    assert "OllamaEmbedError" not in turn.inner_text()


def test_an_ordinary_answer_carries_no_notice(ask_harness: AskHarness) -> None:
    ask_harness.open_tab()
    ask_harness.ask("answer")
    assert ask_harness.settled().locator(".turn-notice").count() == 0


# ------------------------------------------------------ U2-30 Ingest states --


def _inbox_mode(harness: Harness) -> Any:
    harness.open_tab()
    page = harness.page
    page.check("#ingest-mode-inbox")
    page.wait_for_selector("#ingest-inbox-fields:not([hidden])")
    return page


def test_the_inbox_not_set_up_state_is_a_plain_sentence(harness: Harness) -> None:
    harness.jobs.inbox = {**harness.jobs.inbox, "available": False,
                          "reason": "inbox_unconfigured", "files": []}
    page = _inbox_mode(harness)
    page.wait_for_selector("#ingest-inbox-empty:not([hidden])")

    empty = page.locator("#ingest-inbox-empty")
    assert empty.inner_text() == INBOX_UNCONFIGURED
    assert empty.locator("code").all_inner_texts() == [
        "drop-folders.toml", "docs/guides/drop-folders.md"]
    for jargon in ("kind =", "auto =", "`"):
        assert jargon not in empty.inner_text(), jargon
    # Nothing to pick without an inbox: the hint says what comes first.
    assert page.is_disabled("#ingest-submit")
    assert page.text_content("#ingest-submit-hint") == "Set up an inbox folder first."


def test_ingest_is_disabled_in_inbox_mode_until_a_file_is_picked(harness: Harness) -> None:
    page = _inbox_mode(harness)
    page.wait_for_selector("#ingest-inbox-list li")

    assert page.is_disabled("#ingest-submit")
    page.check("#ingest-inbox-file-0")
    assert page.is_enabled("#ingest-submit")
    page.click("#ingest-submit")
    harness.settled()
    # The picked file left the list, so nothing is picked again.
    page.wait_for_function("() => document.querySelectorAll('#ingest-inbox-list li').length === 1")
    assert page.is_disabled("#ingest-submit")
    # Paste mode has nothing to pick: Ingest is enabled there.
    page.check("#ingest-mode-paste")
    assert page.is_enabled("#ingest-submit")


def test_an_empty_inbox_keeps_ingest_disabled(harness: Harness) -> None:
    harness.jobs.inbox = {**harness.jobs.inbox, "files": []}
    page = _inbox_mode(harness)
    page.wait_for_selector("#ingest-inbox-empty:not([hidden])")

    assert page.is_disabled("#ingest-submit")


# ----------------------------------------------------------- U2-30 job times --

_TIME_LABELS_JS = """async () => {
  const { timeLabel } = await import('/static/js/jobs.js');
  const now = new Date(2026, 11, 24, 21, 5, 0);   // local Dec 24 2026, 9:05 PM
  const at = (...parts) => new Date(...parts).toISOString();
  return {
    today: timeLabel(at(2026, 11, 24, 18, 41, 43), now),
    morning: timeLabel(at(2026, 11, 24, 0, 7, 2), now),
    noon: timeLabel(at(2026, 11, 24, 12, 30, 0), now),
    yesterday: timeLabel(at(2026, 11, 23, 18, 41, 43), now),
    lastYear: timeLabel(at(2025, 11, 9, 9, 3, 0), now),
    bad: timeLabel('not a time', now),
    missing: timeLabel(null, now),
  };
}"""


def test_job_times_drop_seconds_and_name_the_day_beyond_today(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()

    labels = page.evaluate(_TIME_LABELS_JS)

    assert labels == {
        "today": "6:41 PM", "morning": "12:07 AM", "noon": "12:30 PM",
        "yesterday": "Dec 23, 6:41 PM", "lastYear": "Dec 9, 2025, 9:03 AM",
        "bad": "", "missing": "",
    }


def test_no_rendered_job_time_shows_seconds(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()
    harness.paste("added")
    row = harness.settled()
    page.wait_for_selector("#ingest-history > li")

    for text in (row.locator(".job-time").inner_text(),
                 page.locator("#ingest-history .history-time").first.inner_text()):
        assert text, "no time rendered"
        assert not re.search(r"\d:\d\d:\d\d", text), text


# ------------------------------------------------------- U2-22 touch targets --

#: Every visible control inside the two panes: [kind, selector-ish, width, height].
_CONTROLS_JS = """() => {
  const out = [];
  const panes = ['#tab-ingest', '#tab-agent'];
  const sel = 'button, input:not([type=radio]):not([type=checkbox]):not([type=file]), '
    + 'textarea, .picker-trigger';
  for (const pane of panes) {
    const root = document.querySelector(pane);
    if (!root.checkVisibility()) continue;
    for (const el of root.querySelectorAll(sel)) {
      if (!el.checkVisibility()) continue;
      const r = el.getBoundingClientRect();
      out.push(['control', `${pane} ${el.id || el.className || el.tagName}`, r.width, r.height]);
    }
    for (const input of root.querySelectorAll('input[type=radio], input[type=checkbox]')) {
      const label = input.labels && input.labels[0];
      if (!label || !label.checkVisibility()) continue;
      const r = label.getBoundingClientRect();
      out.push(['label', `${pane} label[for=${input.id}]`, r.width, r.height]);
    }
  }
  return out;
}"""


def _controls_on(page: Any, tab: str) -> list[list[Any]]:
    page.click(f'.tab[data-tab="{tab}"]')
    page.wait_for_selector(f"#tab-{tab}:not([hidden])")
    settle(page)
    found: list[list[Any]] = page.evaluate(_CONTROLS_JS)
    assert found, f"nothing measured on {tab}"
    return found


@pytest.mark.parametrize(("width", "touch"), [(375, False), (768, False), (1024, False),
                                              (1280, True)])
def test_both_sheets_are_44px_on_touch(
    browser: Any, static_origin: str, width: int, touch: bool,
) -> None:
    page = boot(browser, static_origin, width, has_touch=touch)
    try:
        if touch:
            assert page.evaluate("() => matchMedia('(pointer: coarse)').matches")
        sizes = _controls_on(page, "ingest") + _controls_on(page, "agent")
        small = [s for s in sizes if s[3] < 43.5]
        assert small == [], small
    finally:
        page.context.close()


def test_both_sheets_are_at_least_24px_with_a_fine_pointer(
    browser: Any, static_origin: str,
) -> None:
    page = boot(browser, static_origin, 1280)
    try:
        sizes = _controls_on(page, "ingest") + _controls_on(page, "agent")
        small = [s for s in sizes if s[2] < 23.5 or s[3] < 23.5]
        assert small == [], small
    finally:
        page.context.close()


def _ingest_modes(harness: Harness) -> list[list[Any]]:
    """The Ingest pane's controls in each of its three modes (audit LOW-1).

    The sheet-wide tests see paste mode only; file mode (drop zone, Remove, its
    title) and inbox mode (Refresh, the file labels, its title) are measured here.
    """
    page = harness.page
    harness.open_tab()
    found: list[list[Any]] = []
    for mode, ready in (("paste", "#ingest-body"),
                        ("file", "#ingest-drop"),
                        ("inbox", "#ingest-inbox-list li")):
        page.check(f"#ingest-mode-{mode}")
        page.wait_for_selector(ready)
        settle(page)
        measured: list[list[Any]] = page.evaluate(_CONTROLS_JS)
        assert measured, f"nothing measured in {mode} mode"
        found += [[mode, *row] for row in measured]
    assert any("ingest-inbox-file" in row[2] for row in found), "no inbox file label measured"
    return found


@pytest.mark.parametrize(("width", "floor"), [(1024, 43.5), (1280, 23.5)])
def test_every_ingest_mode_meets_its_target(harness: Harness, width: int, floor: float) -> None:
    harness.page.set_viewport_size({"width": width, "height": 900})
    sizes = _ingest_modes(harness)
    small = [s for s in sizes if s[4] < floor or (floor < 40 and s[3] < floor)]
    assert small == [], small
