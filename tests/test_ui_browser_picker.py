"""M5 (spec §0.3 gate 3, gate 5, U2-08): the designed picker, ``js/picker.js``, in a browser.

Every ``<select data-upgrade="picker">`` is hidden and drawn as an APG combobox +
listbox at boot; the select stays the value holder. Pinned here:

* all five selects are upgraded, none is visible, each picker is named by the
  select's label and value;
* open and close by pointer; ``aria-expanded`` follows;
* the keyboard path: Down opens on the chosen option with
  ``aria-activedescendant``, Down, Up, Home and End move, Enter chooses, writes the
  select and fires its ``change`` (so main.js's filter runs the search and writes
  the URL), and focus returns to the trigger; Escape closes without a change and
  returns focus; Tab closes and moves on (no keyboard trap);
* type-ahead into the filter field of a long list (the Tag filter), narrowing it;
* the automatic filter rule on a plain picker (no ``data-filter-noun``): a
  filter field over 8 options, none at exactly 8;
* the select is still the source: options added later (facets, ingest config)
  and a script setting ``select.value`` (Back restoring a filter) redraw the
  picker; ``disabled`` follows the select;
* the generic API PR-P configures: sections from ``<optgroup>``, counts,
  sort by count, the collapsed "Show N more" group, the footer slot;
* options are 44px tall on touch widths (gate 1), dense at desktop.

Synthetic data only; every API call stubbed (``tests/ui_controls_support.py``).
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_controls_support import Loaded, browser_fixture, load, show_tab  # noqa: F401
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

SELECTS = ("f-source", "f-type", "f-tag", "ingest-content-type", "agent-mode")
_ACTIVE_ID = "() => document.activeElement && document.activeElement.id"


@pytest.fixture(scope="module", name="origin")
def origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture(name="loaded")
def loaded_fixture(browser: Any, origin: str) -> Iterator[Loaded]:
    loaded = load(browser, origin)
    try:
        yield loaded
    finally:
        loaded.page.context.close()


def _picker(page: Any, select_id: str) -> Any:
    return page.locator(f"#{select_id} + .picker")


def _options(page: Any, select_id: str) -> list[str]:
    return _picker(page, select_id).locator(
        '[role="option"] .picker-option-label').all_inner_texts()


def _active_text(page: Any, select_id: str) -> str:
    return page.evaluate(
        """(id) => { const root = document.querySelector(`#${id} + .picker`);
           const field = root.querySelector('.picker-filter');
           const owner = field.hidden ? root.querySelector('[role=listbox]') : field;
           const at = owner.getAttribute('aria-activedescendant');
           const node = at ? document.getElementById(at) : null;
           // The label only: a count sits beside it in .picker-count (PR-P, U2-08).
           return node ? (node.querySelector('.picker-option-label') || node).textContent
             : null; }""",
        select_id)


# ----------------------------------------------------------- the upgrade --


def test_every_select_is_upgraded_hidden_and_named(loaded: Loaded) -> None:
    page = loaded.page
    for select_id in SELECTS:
        select = page.locator(f"#{select_id}")
        assert select.count() == 1
        assert select.get_attribute("data-upgrade") == "picker"
        assert page.evaluate(
            "(id) => getComputedStyle(document.getElementById(id)).display", select_id
        ) == "none", f"#{select_id} is still drawn"
        assert _picker(page, select_id).count() == 1, f"#{select_id} has no picker"
    trigger = page.locator("#f-source-picker")
    assert trigger.is_visible()
    assert trigger.get_attribute("aria-haspopup") == "listbox"
    assert trigger.get_attribute("aria-expanded") == "false"
    show_tab(page, "agent")
    agent = page.locator("#agent-mode-picker")
    assert agent.is_visible()
    labelled = agent.get_attribute("aria-labelledby").split()
    assert page.locator(f"#{labelled[0]}").inner_text() == "Search mode"
    assert agent.get_attribute("aria-describedby") == "agent-mode-hint"
    assert "Hybrid" in agent.inner_text()


def test_facets_loaded_after_the_upgrade_are_listed(loaded: Loaded) -> None:
    page = loaded.page
    page.click("#f-source-picker")
    assert _options(page, "f-source") == ["Source", "manual", "krisp", "slack"]
    # PR-P (U2-08): each count is right-aligned beside its label, not in it.
    assert _picker(page, "f-source").locator(".picker-count").all_inner_texts() == [
        "3", "2", "1"]
    assert page.locator("#f-source-picker").get_attribute("aria-expanded") == "true"
    page.click("#f-source-picker")
    assert page.locator("#f-source + .picker .picker-popover").is_hidden()
    assert page.locator("#f-source-picker").get_attribute("aria-expanded") == "false"


# ------------------------------------------------------------- keyboard --


def test_the_keyboard_path_chooses_writes_the_select_and_searches(loaded: Loaded) -> None:
    page = loaded.page
    page.fill("#q", "synthetic")
    page.wait_for_timeout(300)
    page.evaluate("() => { window.__changes = 0; document.getElementById('f-source')"
                  ".addEventListener('change', () => { window.__changes += 1; }); }")
    page.focus("#f-source-picker")
    page.keyboard.press("ArrowDown")
    # A filter picker (owner, 2026-12-24): its filter field, the combobox, holds focus.
    assert page.evaluate("() => document.activeElement.getAttribute('role')") == "combobox"
    assert _active_text(page, "f-source") == "Source", "opens on the chosen option"
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    assert _active_text(page, "f-source") == "krisp"
    page.keyboard.press("End")
    assert _active_text(page, "f-source") == "slack"
    page.keyboard.press("Home")
    assert _active_text(page, "f-source") == "Source"
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")

    assert page.input_value("#f-source") == "manual"
    assert page.evaluate("() => window.__changes") == 1
    assert page.evaluate(_ACTIVE_ID) == "f-source-picker", "focus returns to the trigger"
    assert page.locator("#f-source + .picker .picker-popover").is_hidden()
    assert page.locator("#f-source-picker").inner_text().strip() == "manual"
    page.wait_for_function("() => new URLSearchParams(location.search).get('source')"
                           " === 'manual'")
    assert loaded.searches()[-1].get("source") == ["manual"]


def test_escape_closes_without_a_change_and_returns_focus(loaded: Loaded) -> None:
    page = loaded.page
    page.focus("#f-type-picker")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Escape")
    assert page.locator("#f-type + .picker .picker-popover").is_hidden()
    assert page.evaluate(_ACTIVE_ID) == "f-type-picker"
    assert page.input_value("#f-type") == ""


def test_tab_closes_and_moves_on_no_trap(loaded: Loaded) -> None:
    page = loaded.page
    page.focus("#f-source-picker")
    page.keyboard.press("Enter")
    assert page.locator("#f-source + .picker .picker-popover").is_visible()
    page.keyboard.press("Tab")
    assert page.locator("#f-source + .picker .picker-popover").is_hidden()
    assert page.evaluate(_ACTIVE_ID) == "f-type-picker", "Tab lands on the next control"
    page.keyboard.press("Shift+Tab")
    assert page.evaluate(_ACTIVE_ID) == "f-source-picker"


def test_typing_opens_the_tag_filter_and_narrows_it(loaded: Loaded) -> None:
    page = loaded.page
    page.focus("#f-tag-picker")
    page.keyboard.press("h")
    field = page.locator("#f-tag + .picker .picker-filter")
    assert field.is_visible(), "a ten-tag list carries the filter field"
    assert page.evaluate("() => document.activeElement.classList.contains('picker-filter')")
    assert field.input_value() == "h"
    assert field.get_attribute("role") == "combobox"
    assert field.get_attribute("aria-expanded") == "true"
    page.keyboard.type("ote")
    assert _options(page, "f-tag") == ["Tag", "synthetic-hotel"]
    assert _active_text(page, "f-tag") == "synthetic-hotel", (
        "the first match, not the reset row")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert page.input_value("#f-tag") == "synthetic-hotel"
    page.wait_for_function("() => new URLSearchParams(location.search).get('tag')"
                           " === 'synthetic-hotel'")
    page.focus("#f-tag-picker")
    page.keyboard.press("q")
    page.keyboard.type("zzz")
    assert page.locator("#f-tag + .picker .picker-empty").is_visible(), (
        "the reset row stays while searching but is not a match: 'No tags match'")
    assert _options(page, "f-tag") == ["Tag"]


def test_the_listbox_type_ahead_without_a_filter(loaded: Loaded) -> None:
    # The Agent mode picker: a short list that is not a filter picker, so it has
    # no filter field and the listbox takes the type-ahead. (The Source picker was
    # this case until the owner made the three filter pickers searchable.)
    page = loaded.page
    show_tab(page, "agent")
    before = page.input_value("#agent-mode")
    page.focus("#agent-mode-picker")
    page.keyboard.press("l")
    assert page.locator("#agent-mode + .picker .picker-filter").is_hidden()
    assert page.evaluate("() => document.activeElement.getAttribute('role')") == "listbox"
    assert "local" in _active_text(page, "agent-mode").lower()
    page.wait_for_timeout(600)  # past the type-ahead window: a new word
    page.keyboard.press("f")
    assert "fuse" in _active_text(page, "agent-mode").lower()
    page.keyboard.press("Escape")
    assert page.input_value("#agent-mode") == before


# ----------------------------------------------- the select is the source --


def test_back_restores_the_filter_into_the_picker(loaded: Loaded) -> None:
    page = loaded.page
    for select_id, label in (("f-source", "krisp"), ("f-type", "note")):
        page.click(f"#{select_id}-picker")
        _picker(page, select_id).locator('[role="option"]', has_text=label).click()
    assert page.locator("#f-type-picker").inner_text().strip() == "note"
    page.go_back()
    page.wait_for_function("() => !new URLSearchParams(location.search).has('type')")
    assert page.input_value("#f-type") == ""
    assert page.locator("#f-type-picker").inner_text().strip() == "Type", (
        "seedControls() set select.value on Back and the picker did not redraw")
    assert page.locator("#f-source-picker").inner_text().strip() == "krisp"


def test_options_and_disabled_follow_the_select(loaded: Loaded) -> None:
    page = loaded.page
    page.evaluate("() => { const s = document.getElementById('f-source');"
                  " s.append(new Option('voice (5)', 'voice')); }")
    page.click("#f-source-picker")
    assert _options(page, "f-source")[-1] == "voice (5)"
    page.keyboard.press("Escape")
    page.evaluate("() => { document.getElementById('f-source').disabled = true; }")
    page.wait_for_function("() => document.getElementById('f-source-picker').disabled")
    page.evaluate("() => { document.getElementById('f-source').disabled = false; }")
    page.wait_for_function("() => !document.getElementById('f-source-picker').disabled")


def test_the_ingest_type_is_chosen_through_its_picker(loaded: Loaded) -> None:
    page = loaded.page
    show_tab(page, "ingest")
    trigger = page.locator("#ingest-content-type-picker")
    assert trigger.inner_text().strip() == "note", "the config's default is shown"
    page.click("label[for='ingest-content-type']")
    assert page.evaluate(_ACTIVE_ID) == "ingest-content-type-picker", (
        "the field's label focuses the picker")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert page.input_value("#ingest-content-type") == "transcript"
    assert trigger.inner_text().strip() == "transcript"


# --------------------------------------------------- the generic API (PR-P) --


_SAMPLE = """async () => {
  const { upgradeSelect } = await import('/static/js/picker.js');
  const host = document.createElement('div');
  host.id = 'sample-host';
  document.querySelector('.filters').append(host);
  const select = document.createElement('select');
  select.id = 'sample';
  select.setAttribute('aria-label', 'Synthetic sample');
  const add = (parent, value, text, count) => {
    const o = new Option(text, value); if (count !== undefined) o.dataset.count = count;
    parent.append(o); };
  add(select, '', 'Any');
  const top = document.createElement('optgroup'); top.label = 'Top';
  add(top, 'b', 'bravo', 2); add(top, 'a', 'alpha', 7);
  add(top, 'c', 'charlie', 1); add(top, 'd', 'delta', 1);
  select.append(top);
  host.append(select);
  upgradeSelect(select, {
    sort: 'count', minor: (o) => o.count === 1,
    footer: (node) => { node.textContent = 'Synthetic footer hint.'; },
  });
}"""


def test_sections_counts_the_fold_and_the_footer(loaded: Loaded) -> None:
    page = loaded.page
    page.evaluate(_SAMPLE)
    page.click("#sample-picker")
    root = _picker(page, "sample")
    assert root.locator(".picker-section-label").all_text_contents() == ["Top"]
    assert root.locator('[role="group"]').get_attribute("aria-labelledby")
    assert _options(page, "sample") == ["Any", "alpha", "bravo"], "sorted by count"
    assert root.locator(".picker-count").all_inner_texts() == ["7", "2"]
    more = root.locator(".picker-more")
    assert more.inner_text() == "Show 2 more"
    assert root.locator(".picker-footer").inner_text() == "Synthetic footer hint."
    page.keyboard.press("End")
    assert _active_text(page, "sample") == "Show 2 more"
    page.keyboard.press("Enter")
    assert root.locator(".picker-more").count() == 0
    assert _options(page, "sample") == ["Any", "alpha", "bravo", "charlie", "delta"]
    # The active option's label is "charlie"; its count, "1", sits beside it.
    assert _active_text(page, "sample") == "charlie", "the first revealed option is active"
    assert page.evaluate("""() => { const root = document.querySelector('#sample + .picker');
        const at = root.querySelector('[role=listbox]').getAttribute('aria-activedescendant')
          || root.querySelector('.picker-filter').getAttribute('aria-activedescendant');
        return document.getElementById(at).querySelector('.picker-count').textContent; }""") \
        == "1", "the count beside the revealed option"
    assert root.locator(".picker-popover").is_visible(), "expanding does not close"
    page.keyboard.press("Enter")
    assert page.input_value("#sample") == "c"


_PLAIN = """async (count) => {
  const { upgradeSelect } = await import('/static/js/picker.js');
  const select = document.createElement('select');
  select.id = `plain-${count}`;
  select.setAttribute('aria-label', 'Synthetic plain');
  for (let i = 0; i < count; i += 1) select.append(new Option(`option ${i}`, `v${i}`));
  document.querySelector('.filters').append(select);
  upgradeSelect(select);
}"""


@pytest.mark.parametrize(("count", "filtered"), [(8, False), (9, True)])
def test_a_plain_picker_gets_a_filter_only_above_eight_options(loaded: Loaded, count: int,
                                                               filtered: bool) -> None:
    # A picker with no data-filter-noun and no config keeps the automatic rule
    # (spec U2-08, plan M5): a filter field over FILTER_AUTO (8) options, none at 8.
    page = loaded.page
    select_id = f"plain-{count}"
    page.evaluate(_PLAIN, count)
    assert page.get_attribute(f"#{select_id}", "data-filter-noun") is None
    page.click(f"#{select_id}-picker")
    root = _picker(page, select_id)
    assert root.locator(".picker-popover").is_visible()
    assert len(_options(page, select_id)) == count
    assert root.locator(".picker-filter").is_visible() is filtered, (
        f"{count} options: filter field {'shown' if filtered else 'hidden'}")


# ----------------------------------------------------- touch sizing (gate 1) --


@pytest.mark.parametrize(("width", "tall"), [(1024, True), (1440, False)])
def test_option_rows_are_44px_on_touch_widths(browser: Any, origin: str, width: int,
                                              tall: bool) -> None:
    loaded = load(browser, origin, width=width)
    try:
        page = loaded.page
        page.click("#f-source-picker")
        heights = page.locator("#f-source + .picker [role=option]").evaluate_all(
            "(os) => os.map((o) => o.getBoundingClientRect().height)")
        assert heights
        if tall:
            assert min(heights) >= 44, heights
        else:
            assert min(heights) >= 24, heights
            assert max(heights) < 44, heights
    finally:
        loaded.page.context.close()
