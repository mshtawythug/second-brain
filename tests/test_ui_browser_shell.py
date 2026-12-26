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


@pytest.mark.parametrize("width", [375, 768, 1024])
def test_the_tree_drawer_closes_and_returns_focus(
    browser: Any, origin: str, width: int,
) -> None:
    page = boot(browser, origin, width)
    try:
        page.click("#rail-toggle")
        assert _showing(page, "vault-rail")
        assert _focus_inside(page, "vault-rail")
        if width <= 780:
            box = page.locator("#vault-rail").bounding_box()
            assert abs(box["width"] - width) <= 1, "the tree drawer is not full width"

        page.keyboard.press("Escape")
        assert not _showing(page, "vault-rail")
        assert page.evaluate("() => document.activeElement.id") == "rail-toggle"

        page.keyboard.press("ControlOrMeta+b")
        assert _showing(page, "vault-rail")
        if width > 780:  # a phone drawer is full width: no scrim shows beside it
            page.click("#scrim", position={"x": width - 5, "y": 200})
            assert not _showing(page, "vault-rail"), "the scrim did not close the drawer"
            assert page.evaluate("() => document.activeElement.id") == "rail-toggle"
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [375, 768, 1024])
def test_a_closed_drawer_is_out_of_the_tab_order(
    browser: Any, origin: str, width: int,
) -> None:
    page = boot(browser, origin, width)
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


def test_the_pane_shortcuts_do_nothing_off_the_notes_tab(
    browser: Any, origin: str,
) -> None:
    """At 1024 both panes are drawers: off the Notes tab, ⌘B and ⌘\\ must not
    open an invisible one that would then swallow Escape."""
    page = boot(browser, origin, 1024)
    try:
        for tab in ("ingest", "agent"):
            page.click(f'.tab[data-tab="{tab}"]')
            page.keyboard.press("ControlOrMeta+b")
            page.keyboard.press("ControlOrMeta+Backslash")
            settle(page)
            assert page.evaluate("() => document.body.dataset.drawer || ''") == "", tab
            assert _attr(page, "#rail-toggle", "aria-expanded") == "false", tab
            assert _attr(page, "#aside-toggle", "aria-expanded") == "false", tab
    finally:
        page.context.close()


def test_escape_closes_a_dialog_not_a_drawer_behind_it(browser: Any, origin: str) -> None:
    """At 1024 "+ New" lives in the tree drawer. One Escape closes the dialog;
    the drawer is shut before the dialog opens, and no shortcut opens one
    behind it."""
    page = boot(browser, origin, 1024)
    try:
        page.click("#rail-toggle")
        page.click("#new-note")
        page.wait_for_selector("#new-dialog[open]")
        assert not _showing(page, "vault-rail"), "the drawer stayed open behind the dialog"
        page.keyboard.press("ControlOrMeta+Backslash")
        page.keyboard.press("ControlOrMeta+b")
        settle(page)
        assert page.evaluate("() => document.body.dataset.drawer || ''") == ""
        page.keyboard.press("Escape")
        page.wait_for_selector("#new-dialog:not([open])", state="attached", timeout=2000)
        assert page.evaluate("() => document.activeElement.id") == "rail-toggle"
    finally:
        page.context.close()


def test_escape_behind_a_dialog_is_the_dialogs(browser: Any, origin: str) -> None:
    """The keys.js guard on its own: a drawer open under a modal (opened before
    it, by code) does not take the Escape meant for the dialog."""
    page = boot(browser, origin, 1024)
    try:
        page.click("#rail-toggle")
        assert _showing(page, "vault-rail")
        page.evaluate("() => document.getElementById('new-dialog').showModal()")
        page.keyboard.press("Escape")
        page.wait_for_selector("#new-dialog:not([open])", state="attached", timeout=2000)
    finally:
        page.context.close()


def _toggles_inert(page: Any) -> list[bool]:
    return [bool(page.evaluate(f"() => document.getElementById('{i}').inert"))
            for i in ("rail-toggle", "aside-toggle")]


def test_the_pane_toggles_show_only_on_the_notes_tab(browser: Any, origin: str) -> None:
    page = boot(browser, origin, 1440)
    try:
        assert page.is_visible("#rail-toggle") and page.is_visible("#aside-toggle")
        assert _toggles_inert(page) == [False, False]
        for tab in ("graph", "ingest", "agent"):
            page.click(f'.tab[data-tab="{tab}"]')
            assert not page.is_visible("#rail-toggle"), tab
            assert not page.is_visible("#aside-toggle"), tab
            assert _toggles_inert(page) == [True, True], f"a hidden toggle is live on {tab}"
        page.click('.tab[data-tab="notes"]')
        assert page.is_visible("#rail-toggle") and page.is_visible("#aside-toggle")
        assert _toggles_inert(page) == [False, False]
    finally:
        page.context.close()


#: Where the top bar's tabs and right-hand controls sit, to the pixel.
_TOPBAR_X_JS = """() => ['.brand', '.tabs', '#theme-toggle', '#watcher-status'].map(
    (s) => { const r = document.querySelector(s).getBoundingClientRect();
             return [s, Math.round(r.left), Math.round(r.top)]; })"""


@pytest.mark.parametrize("width", [375, 768, 1440])
def test_the_top_bar_does_not_move_when_the_tab_changes(
    browser: Any, origin: str, width: int,
) -> None:
    """The pane toggles hide off Notes but keep their slot: the tabs beside the
    vault toggle and the controls beside the rail toggle stay put (display:none
    moved them 56-68px)."""
    page = boot(browser, origin, width)
    try:
        on_notes = page.evaluate(_TOPBAR_X_JS)
        for tab in ("graph", "ingest", "agent", "notes"):
            page.click(f'.tab[data-tab="{tab}"]')
            assert page.evaluate(_TOPBAR_X_JS) == on_notes, f"the top bar moved on {tab}"
    finally:
        page.context.close()


_CLEAR_NOTE_JS = """async () => {
    const store = await import('/static/js/store.js');
    store.dispatch({selectedId: null});
}"""


def test_the_disabled_rail_toggle_is_not_pressed(browser: Any, origin: str) -> None:
    """With no note the rail toggle is disabled, and a disabled button is not
    "pressed": aria-pressed is absent, not "true"."""
    page = boot(browser, origin, 1440)
    try:
        settle(page)
        assert page.is_disabled("#aside-toggle")
        assert _attr(page, "#aside-toggle", "aria-pressed") is None
        open_root(page)
        assert _attr(page, "#aside-toggle", "aria-pressed") == "true"
        page.evaluate(_CLEAR_NOTE_JS)
        assert page.is_disabled("#aside-toggle")
        assert _attr(page, "#aside-toggle", "aria-pressed") is None
    finally:
        page.context.close()


def test_focus_leaves_the_rail_toggle_for_search_when_it_disables(
    browser: Any, origin: str,
) -> None:
    """A focused button that becomes disabled would drop focus to <body>."""
    page = boot(browser, origin, 1440)
    try:
        open_root(page)
        page.focus("#aside-toggle")
        page.evaluate(_CLEAR_NOTE_JS)
        assert page.is_disabled("#aside-toggle")
        assert page.evaluate("() => document.activeElement.id") == "q"
    finally:
        page.context.close()


# ------------------------------------------------------- U2-21 narrow view --

#: Home's discovery panel, so a note can be opened from "Recent".
_DISCOVERY = {
    "GET /api/recent": {"documents": [{"id": RESULT_ID, "title": "Synthetic Result Note",
                                       "vault_path": "result.md", "source_kind": "manual",
                                       "date": "2026-01-06"}], "count": 1},
    "GET /api/tags": {"tags": [], "count": 0},
}


@pytest.mark.parametrize("width", [320, 375, 768])
def test_the_narrow_boot_view_is_the_list_and_back_names_the_origin(
    browser: Any, origin: str, width: int,
) -> None:
    page = boot(browser, origin, width, knobs=Knobs(routes=_DISCOVERY))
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
        # Focus lands on the row of the note just left, not on the page.
        assert page.evaluate("() => document.activeElement.classList.contains('result')")
        page.click(".brand")
        page.locator("#discovery a.disc-row").first.click()
        page.wait_for_selector("#inspector .note-body")
        assert page.locator(".back-btn").inner_text().strip() == "Recent"

        page.click(".back-btn")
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

#: Every shared control a touch user hits (U2-22), measured on EVERY rendered
#: match — not the first of each — in the list view (tree drawer open) and in
#: the note view (its bar, and Back at <=780).
_LIST_CHROME = (".icon-btn", ".tab", "#new-note", ".tree-label", ".search-box",
                ".filters .picker-trigger", ".date-trigger")
_NOTE_CHROME = (".note-head .ghost-btn",)

_SIZES_JS = """(sels) => sels.flatMap((s) => [...document.querySelectorAll(s)]
  .filter((el) => el.checkVisibility({visibilityProperty: true}))
  .map((el, i) => { const r = el.getBoundingClientRect();
    return [`${s}[${i}]`, r.width, r.height]; }))"""


def _chrome_sizes(page: Any) -> list[list[Any]]:
    """Every rendered shared control, in the list view and then the note view."""
    page.click("#rail-toggle")  # #new-note and the tree rows live in the tree drawer
    settle(page)
    sizes: list[list[Any]] = page.evaluate(_SIZES_JS, list(_LIST_CHROME))
    open_root(page)
    sizes += page.evaluate(_SIZES_JS, list(_NOTE_CHROME))
    seen = {name.split("[")[0] for name, _, _ in sizes}
    assert seen == set(_LIST_CHROME) | set(_NOTE_CHROME), f"nothing rendered for {seen}"
    return sizes


@pytest.mark.parametrize(("width", "touch"), [(375, False), (768, False), (1024, False),
                                              (1280, True)])
def test_the_shared_chrome_is_44px_on_touch(
    browser: Any, origin: str, width: int, touch: bool,
) -> None:
    page = boot(browser, origin, width, has_touch=touch)
    try:
        if touch:
            assert page.evaluate("() => matchMedia('(pointer: coarse)').matches")
        sizes = _chrome_sizes(page)
        small = [s for s in sizes
                 if s[2] < 43.5 or (s[0].startswith(".icon-btn") and s[1] < 43.5)]
        assert small == [], small
    finally:
        page.context.close()


def test_the_shared_chrome_is_at_least_24px_with_a_fine_pointer(
    browser: Any, origin: str,
) -> None:
    page = boot(browser, origin, 1280)
    try:
        sizes = _chrome_sizes(page)
        small = [s for s in sizes if s[1] < 23.5 or s[2] < 23.5]
        assert small == [], small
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
        # Three picker selects and the Date button (PR-P, U2-09: no date input).
        assert page.evaluate(
            "() => document.getElementById('filter-row').querySelectorAll("
            "'select[data-upgrade=picker], #f-date').length") == 4
        assert page.locator("input[type=date]").count() == 0
        page.evaluate("""async () => {
          const store = await import('/static/js/store.js');
          store.dispatch({filters: {...store.state.filters, tag: 'synthetic'}});
        }""")
        assert page.evaluate("() => document.getElementById('f-tag').value") == "synthetic"
        trigger = page.locator("#f-tag").locator("xpath=following-sibling::*[1]")
        assert "synthetic" in trigger.inner_text()
    finally:
        page.context.close()
