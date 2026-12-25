"""U2-12, U2-19, U2-21, U2-22, U2-27 and the N8a seam: the shell's behaviour, EXECUTED.

* U2-12: the rail toggle and ⌘\\ hide and show the rail at column width, the
  state survives a reload, ``aria-pressed`` follows it, and the note column takes
  the freed width; below 1280 they open and close the drawer instead, focus moves
  in and returns to the toggle. ⌘B hides and shows the tree at 1920, 1440 and 1024.
* U2-19: a closed drawer is ``inert`` (out of the tab order); Escape and the scrim
  close it; choosing a note closes the tree drawer and ``aria-expanded`` follows;
  the drawers are full width at <=780; the toggles show only on the Notes tab.
* U2-21: the narrow boot view is the list; the back control names the origin;
  the top bar is two rows at <=480, its badge one line, every tab label inside.
* U2-22: the shared chrome's targets are 44px at touch widths or a coarse
  pointer, and at least 24x24 at 1280 with a fine pointer.
* U2-27: Create is disabled until the title has a non-space character, with the
  hint saying why; Enter does not submit; the folder field's label and example.
* N8a: the filter row is drawn by js/filters.js and re-seeds from state.

The real ``index.html``, ``css/`` and ``js/`` off disk, every API call stubbed
(``tests/ui_layout_support.py``). Synthetic data only.
"""
from __future__ import annotations

from typing import Any

import pytest

from tests.ui_layout_support import (
    READ_ONLY_HEALTH,
    RESULT_ID,
    Knobs,
    _browser_fixture,  # noqa: F401 — registers `browser`
    _origin_fixture,  # noqa: F401 — registers `origin`
    boot,
    open_root,
    settle,
)

pytestmark = pytest.mark.browser

_SHOWING_JS = """(id) => { const el = document.getElementById(id);
  const r = el.getBoundingClientRect();
  return el.checkVisibility({visibilityProperty: true}) && r.width > 0
    && r.right > 0.5 && r.left < innerWidth - 0.5; }"""


def _showing(page: Any, element_id: str) -> bool:
    settle(page)
    return bool(page.evaluate(_SHOWING_JS, element_id))


def _attr(page: Any, selector: str, name: str) -> str | None:
    return page.get_attribute(selector, name)


def _focus_inside(page: Any, element_id: str) -> bool:
    return bool(page.evaluate(
        "(id) => document.getElementById(id).contains(document.activeElement)", element_id))


def _note_width(page: Any) -> float:
    return float(page.evaluate(
        "() => document.getElementById('inspector').getBoundingClientRect().width"))


# ------------------------------------------------------------- U2-12 rail --


@pytest.mark.parametrize("width", [1280, 1440, 1920, 2560])
def test_the_rail_toggle_hides_and_shows_the_rail_and_persists(
    browser: Any, origin: str, width: int,
) -> None:
    page = boot(browser, origin, width)
    try:
        open_root(page)
        assert _showing(page, "note-aside")
        assert _attr(page, "#aside-toggle", "aria-pressed") == "true"
        shown_width = _note_width(page)

        page.click("#aside-toggle")
        assert not _showing(page, "note-aside")
        assert _attr(page, "#aside-toggle", "aria-pressed") == "false"
        assert _attr(page, "#aside-toggle", "aria-expanded") == "false"
        assert _note_width(page) > shown_width + 100, "the note did not take the freed width"

        page.reload()
        page.wait_for_selector("#inspector .note-body")
        assert not _showing(page, "note-aside"), "the hidden rail came back on reload"
        assert _attr(page, "#aside-toggle", "aria-pressed") == "false"

        page.keyboard.press("ControlOrMeta+Backslash")
        assert _showing(page, "note-aside")
        assert _attr(page, "#aside-toggle", "aria-pressed") == "true"
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [375, 1024])
def test_below_1280_the_rail_is_a_drawer_with_focus_return(
    browser: Any, origin: str, width: int,
) -> None:
    page = boot(browser, origin, width)
    try:
        open_root(page)
        assert not _showing(page, "note-aside")
        assert page.evaluate("() => document.getElementById('note-aside').inert")
        assert _attr(page, "#aside-toggle", "aria-expanded") == "false"

        page.click("#aside-toggle")
        assert _showing(page, "note-aside")
        assert _attr(page, "#aside-toggle", "aria-expanded") == "true"
        assert _focus_inside(page, "note-aside")
        if width <= 780:
            box = page.locator("#note-aside").bounding_box()
            assert abs(box["width"] - width) <= 1, "not full width on a phone"

        page.keyboard.press("Escape")
        assert not _showing(page, "note-aside")
        assert page.evaluate("() => document.activeElement.id") == "aside-toggle"

        page.keyboard.press("ControlOrMeta+Backslash")
        assert _showing(page, "note-aside")
        if width > 780:  # a phone drawer is full width: no scrim shows beside it
            page.click("#scrim", position={"x": 5, "y": 200})
            assert not _showing(page, "note-aside"), "the scrim did not close the drawer"
            assert page.evaluate("() => document.activeElement.id") == "aside-toggle"
        else:
            page.keyboard.press("Escape")

        page.keyboard.press("ControlOrMeta+Backslash")
        page.reload()
        page.wait_for_selector("#inspector .note-body")
        assert not _showing(page, "note-aside"), "a drawer reopened itself on reload"
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [1920, 1440, 1024])
def test_cmd_b_hides_and_shows_the_tree(browser: Any, origin: str, width: int) -> None:
    page = boot(browser, origin, width)
    try:
        column = width >= 1600
        assert _showing(page, "vault-rail") is column
        page.keyboard.press("ControlOrMeta+b")
        assert _showing(page, "vault-rail") is not column
        assert _attr(page, "#rail-toggle", "aria-expanded") == str(not column).lower()
        page.keyboard.press("ControlOrMeta+b")
        assert _showing(page, "vault-rail") is column
        if column:
            page.keyboard.press("ControlOrMeta+b")
            page.reload()
            page.wait_for_selector('[role="treeitem"]', state="attached")
            assert not _showing(page, "vault-rail"), "the hidden tree came back on reload"
    finally:
        page.context.close()


# ---------------------------------------------------------- U2-19 drawers --


@pytest.mark.parametrize("width", [375, 768, 1024])
def test_choosing_a_note_closes_the_tree_drawer(browser: Any, origin: str, width: int) -> None:
    page = boot(browser, origin, width)
    try:
        assert page.evaluate("() => document.getElementById('vault-rail').inert")
        assert _attr(page, "#rail-toggle", "aria-expanded") == "false"
        page.click("#rail-toggle")
        assert _showing(page, "vault-rail")
        assert _attr(page, "#rail-toggle", "aria-expanded") == "true"
        page.locator('[role="treeitem"]').first.click()
        page.wait_for_selector("#inspector .note-body")
        assert not _showing(page, "vault-rail")
        assert _attr(page, "#rail-toggle", "aria-expanded") == "false"
        assert not _focus_inside(page, "vault-rail")
    finally:
        page.context.close()


def test_a_closed_drawer_is_out_of_the_tab_order(browser: Any, origin: str) -> None:
    page = boot(browser, origin, 1024)
    try:
        open_root(page)
        page.focus("#rail-toggle")
        for _ in range(40):
            page.keyboard.press("Tab")
            inside = page.evaluate("""() => ['vault-rail', 'note-aside'].some(
              (id) => document.getElementById(id).contains(document.activeElement))""")
            assert not inside, "Tab reached a control inside a closed drawer"
    finally:
        page.context.close()


def test_the_pane_toggles_show_only_on_the_notes_tab(browser: Any, origin: str) -> None:
    page = boot(browser, origin, 1440)
    try:
        assert page.is_visible("#rail-toggle") and page.is_visible("#aside-toggle")
        for tab in ("ingest", "agent"):
            page.click(f'.tab[data-tab="{tab}"]')
            assert not page.is_visible("#rail-toggle"), tab
            assert not page.is_visible("#aside-toggle"), tab
        page.click('.tab[data-tab="notes"]')
        assert page.is_visible("#rail-toggle") and page.is_visible("#aside-toggle")
    finally:
        page.context.close()


# ------------------------------------------------------- U2-21 narrow view --


@pytest.mark.parametrize("width", [320, 375, 768])
def test_the_narrow_boot_view_is_the_list_and_back_names_the_origin(
    browser: Any, origin: str, width: int,
) -> None:
    page = boot(browser, origin, width)
    try:
        assert page.evaluate("() => document.body.dataset.view") == "list"
        assert page.is_visible(".ledger") and not page.is_visible("#inspector")

        page.fill("#q", "synthetic")
        page.locator("#results .result").first.click()
        page.wait_for_selector("#inspector .note-body")
        assert page.evaluate("() => document.body.dataset.view") == "note"
        assert page.locator(".back-btn").inner_text().strip() == "Results"

        page.click(".back-btn")
        assert page.is_visible(".ledger")
        page.evaluate(
            "async (id) => (await import('/static/js/inspector.js')).openNote(id)", RESULT_ID)
        page.wait_for_selector("#inspector .note-body")
        assert page.locator(".back-btn").inner_text().strip() == "Back"
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [320, 375])
def test_the_narrow_top_bar_is_two_rows(browser: Any, origin: str, width: int) -> None:
    page = boot(browser, origin, width, knobs=Knobs(health=READ_ONLY_HEALTH))
    try:
        page.wait_for_selector("#mode-badge:not([hidden])")
        got = page.evaluate("""() => {
          const badge = document.getElementById('mode-badge');
          const lh = parseFloat(getComputedStyle(badge).lineHeight)
            || parseFloat(getComputedStyle(badge).fontSize) * 1.5;
          const strip = document.querySelector('.tabs').getBoundingClientRect();
          const brand = document.querySelector('.brand').getBoundingClientRect();
          const tabs = [...document.querySelectorAll('.tab')].map((t) => {
            const r = t.getBoundingClientRect();
            return [r.left >= strip.left - 0.5 && r.right <= strip.right + 0.5,
                    t.scrollWidth <= t.clientWidth];
          });
          const tabsEl = document.querySelector('.tabs');
          return {badgeRows: badge.getClientRects().length,
                  badgeTall: badge.getBoundingClientRect().height <= lh * 1.6 + 8,
                  stripBelow: strip.top >= brand.bottom - 0.5,
                  stripScrolls: tabsEl.scrollWidth > tabsEl.clientWidth,
                  tabs};
        }""")
        assert got["badgeRows"] == 1 and got["badgeTall"], got
        assert got["stripBelow"], "the tabs are not on their own row"
        assert not got["stripScrolls"], got
        assert all(inside and fits for inside, fits in got["tabs"]), got
    finally:
        page.context.close()


# ------------------------------------------------------ U2-22 hit targets --

_CHROME = ("#rail-toggle", "#aside-toggle", "#theme-toggle", ".tab", "#new-note")

_SIZES_JS = """(sels) => sels.map((s) => { const r = document.querySelector(s)
  .getBoundingClientRect(); return [s, r.width, r.height]; })"""


@pytest.mark.parametrize(("width", "touch"), [(375, False), (768, False), (1024, False),
                                              (1280, True)])
def test_the_shared_chrome_is_44px_on_touch(
    browser: Any, origin: str, width: int, touch: bool,
) -> None:
    page = boot(browser, origin, width, has_touch=touch)
    try:
        if touch:
            assert page.evaluate("() => matchMedia('(pointer: coarse)').matches")
        page.click("#rail-toggle")  # #new-note lives in the tree drawer
        settle(page)
        sizes = page.evaluate(_SIZES_JS, list(_CHROME))
        small = [s for s in sizes if s[2] < 44 or (s[0].endswith("toggle") and s[1] < 44)]
        assert small == [], sizes
    finally:
        page.context.close()


def test_the_shared_chrome_is_at_least_24px_with_a_fine_pointer(
    browser: Any, origin: str,
) -> None:
    page = boot(browser, origin, 1280)
    try:
        page.click("#rail-toggle")
        settle(page)
        sizes = page.evaluate(_SIZES_JS, list(_CHROME))
        assert [s for s in sizes if s[1] < 24 or s[2] < 24] == [], sizes
    finally:
        page.context.close()


# -------------------------------------------------- U2-27 new-note dialog --


def test_the_new_note_dialog_needs_a_title(browser: Any, origin: str) -> None:
    page = boot(browser, origin, 1920)
    try:
        page.click("#new-note")
        page.wait_for_selector("#new-dialog[open]")
        assert page.is_disabled("#new-create")
        assert page.is_visible("#new-title-hint")
        assert page.inner_text("#new-title-hint") == "A title is required"
        page.fill("#new-title", "   ")
        assert page.is_disabled("#new-create"), "a spaces-only title enabled Create"
        page.focus("#new-title")
        page.keyboard.press("Enter")
        assert page.is_visible("#new-dialog"), "Enter submitted an untitled note"
        page.fill("#new-title", "Synthetic New Note")
        assert page.is_enabled("#new-create")
        assert not page.is_visible("#new-title-hint")
        folder = page.locator("label.field", has=page.locator("#new-folder"))
        assert folder.locator("span").inner_text() == "Folder (optional)"
        assert _attr(page, "#new-folder", "placeholder") == "e.g. projects"
    finally:
        page.context.close()


# ------------------------------------------------------------- N8a filters --


def test_the_filter_row_reseeds_from_state(browser: Any, origin: str) -> None:
    page = boot(browser, origin, 1440)
    try:
        assert page.evaluate(
            "() => document.getElementById('filter-row').querySelectorAll("
            "'select[data-upgrade=picker], input[type=date]').length") == 5
        page.evaluate("""async () => {
          const store = await import('/static/js/store.js');
          store.dispatch({filters: {...store.state.filters, tag: 'synthetic'}});
        }""")
        assert page.evaluate("() => document.getElementById('f-tag').value") == "synthetic"
        trigger = page.locator("#f-tag").locator("xpath=following-sibling::*[1]")
        assert "synthetic" in trigger.inner_text()
    finally:
        page.context.close()
