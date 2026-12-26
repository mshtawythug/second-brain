"""Opening a note moves keyboard focus to its title, EXECUTED in a real browser.

Before this, every open (a Recent row, a search hit, a link) left focus on
<body>: the row that opened the note is redrawn away, at every width. The title
is focusable by script only (``tabindex="-1"``), and focus is never taken from
a text field, so someone typing a new search while a note loads keeps the caret.

Hermetic: the real ``static/`` tree, every ``/api/**`` call stubbed
(``tests/ui_middle_harness.py``). Synthetic data only.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_controls_support import browser_fixture  # noqa: F401
from tests.ui_middle_harness import boot, result_row, search_payload, type_query
from tests.ui_note_page_harness import note_payload, tree_for
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

NOTE_ID = "r-001"
NOTE_PATH = f"/api/notes/{NOTE_ID}"
RECENT = [{"id": NOTE_ID, "title": "Synthetic result 1", "vault_path": "notes/r-001.md",
           "source_kind": None, "content_type": "note", "date": "2026-03-06"}]
# At the vault root, so its tree item is visible without expanding a folder.
NOTE = note_payload(NOTE_ID, "Synthetic result 1", "A synthetic body.",
                    vault_path="r-001.md")
OTHER_ID = "r-002"
OTHER = note_payload(OTHER_ID, "Synthetic result 2", "Another synthetic body.",
                     vault_path="r-002.md")
STUBS = {
    "/api/recent": {"documents": RECENT, "count": len(RECENT), "brief": None},
    "/api/tree": tree_for([NOTE, OTHER]),
    NOTE_PATH: NOTE,
    f"/api/notes/{OTHER_ID}": OTHER,
}
TREE_ITEM = f'#tree a.tree-label[href="?id={NOTE_ID}"]'
WIDTHS = [375, 1440]

TITLE_HAS_FOCUS = "() => document.activeElement?.matches('#inspector .note-title')"


@pytest.fixture(scope="module", name="origin")
def origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


def _search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    return 200, search_payload([result_row(1)])


@pytest.mark.parametrize("width", WIDTHS)
def test_clicking_a_recent_row_focuses_the_note_title(
        browser: Any, origin: str, width: int) -> None:
    loaded = boot(browser, origin, stubs=STUBS, width=width)
    page = loaded.page
    try:
        page.click(f'#discovery a.disc-row[href="?id={NOTE_ID}"]')

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        title = page.locator("#inspector .note-title")
        assert title.is_visible()
        assert title.get_attribute("tabindex") == "-1"
    finally:
        page.context.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_enter_on_a_search_hit_focuses_the_note_title(
        browser: Any, origin: str, width: int) -> None:
    loaded = boot(browser, origin, stubs=STUBS, search=_search, width=width)
    page = loaded.page
    try:
        type_query(page, "synthetic")
        page.focus("#results a.result")
        page.keyboard.press("Enter")

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        assert page.locator("#inspector .note-title").is_visible()
    finally:
        page.context.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_typing_while_a_note_loads_keeps_the_caret(
        browser: Any, origin: str, width: int) -> None:
    loaded = boot(browser, origin, stubs=STUBS, hold=frozenset({NOTE_PATH}), width=width)
    page = loaded.page
    try:
        with page.expect_request(lambda request: request.url.endswith(NOTE_PATH)):
            page.click(f'#discovery a.disc-row[href="?id={NOTE_ID}"]')
        assert loaded.held, "the note request was not held"
        page.evaluate("() => { document.body.dataset.view = 'list'; }")
        page.focus("#q")
        page.keyboard.type("gard")

        route = loaded.held.pop()
        route.fulfill(status=200, body=json.dumps(STUBS[NOTE_PATH]),
                      content_type="application/json")

        page.wait_for_selector("#inspector .note-title", state="attached")
        assert page.evaluate("() => document.activeElement?.id") == "q"
        assert page.input_value("#q") == "gard"
    finally:
        page.context.close()


def test_a_deep_link_to_a_note_does_not_take_focus_on_load(browser: Any, origin: str) -> None:
    """Design M1: a fresh page on ?id= opens the note but leaves focus alone."""
    loaded = boot(browser, origin, stubs=STUBS, query=f"?id={NOTE_ID}")
    page = loaded.page
    try:
        page.wait_for_selector("#inspector .note-title", state="visible")
        # Focus is decided right after the dispatch that draws the title.
        assert page.evaluate("() => document.activeElement === document.body")
    finally:
        page.context.close()


def test_a_keyboard_open_marks_the_title_with_an_accent_underline_not_a_box(
        browser: Any, origin: str) -> None:
    """Design M2: the focused title reads as "you are here", not as a text field."""
    loaded = boot(browser, origin, stubs=STUBS)
    page = loaded.page
    try:
        page.focus(f'#discovery a.disc-row[href="?id={NOTE_ID}"]')
        page.keyboard.press("Enter")
        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        style = page.evaluate("""() => {
            const s = getComputedStyle(document.querySelector('#inspector .note-title'));
            const probe = document.createElement('span');
            probe.style.color = 'var(--accent)';
            document.body.appendChild(probe);
            const accent = getComputedStyle(probe).color;
            probe.remove();
            return { outline: s.outlineStyle, line: s.textDecorationLine,
                     color: s.textDecorationColor, accent,
                     visible: document.querySelector('#inspector .note-title')
                         .matches(':focus-visible') };
        }""")
        assert style["visible"], style
        assert style["outline"] == "none", style
        assert "underline" in style["line"], style
        assert style["color"] == style["accent"], style
    finally:
        page.context.close()


def test_enter_in_the_tree_column_keeps_focus_in_the_tree(browser: Any, origin: str) -> None:
    """Code review M-A: at >=1600 the tree is a column; walking it must not lose the place."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")

        page.wait_for_selector("#inspector .note-title", state="visible")
        assert page.evaluate("() => Boolean(document.activeElement?.closest('#tree'))")
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [375, 1024, 1440])
def test_enter_in_the_tree_drawer_lands_on_the_note_title(
        browser: Any, origin: str, width: int) -> None:
    """Below 1600 the tree is a drawer that closes on a pick; focus goes to the note."""
    loaded = boot(browser, origin, stubs=STUBS, width=width)
    page = loaded.page
    try:
        page.click("#rail-toggle")
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
    finally:
        page.context.close()


def test_the_tree_column_announces_the_opened_note(browser: Any, origin: str) -> None:
    """Focus stays in the tree at >=1600, so the open is said in a polite live region."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")

        page.wait_for_function(
            "() => document.getElementById('note-announce')?.textContent"
            " === 'Opened Synthetic result 1'", timeout=5000)
        region = page.locator("#note-announce")
        assert region.get_attribute("aria-live") == "polite"
        assert region.get_attribute("role") == "status"
        assert page.evaluate("() => Boolean(document.activeElement?.closest('#tree'))")
        # The hidden region adds no scroll to the fixed app shell (#184 design M1).
        assert page.evaluate("""() => document.scrollingElement.scrollHeight
            === document.scrollingElement.clientHeight""")
    finally:
        page.context.close()


def test_a_title_is_announced_as_text_not_markup(browser: Any, origin: str) -> None:
    """The title goes in with textContent: markup in a title is read, not parsed."""
    tricky = {**NOTE, "title": "<b>Bold</b> & co"}
    loaded = boot(browser, origin, stubs={**STUBS, NOTE_PATH: tricky}, width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")

        page.wait_for_function(
            "() => document.getElementById('note-announce')?.textContent"
            " === 'Opened <b>Bold</b> & co'", timeout=5000)
        assert page.locator("#note-announce b").count() == 0
    finally:
        page.context.close()


ANNOUNCED = "() => document.getElementById('note-announce')?.textContent"


def test_going_home_clears_the_announcement(browser: Any, origin: str) -> None:
    """Sec I1: once no note is open, the region no longer names the closed note."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")
        page.wait_for_function(f"{ANNOUNCED} === 'Opened Synthetic result 1'", timeout=5000)

        page.click("a.brand")

        page.wait_for_function("() => !document.querySelector('#inspector .note-title')",
                               timeout=5000)
        assert page.evaluate(ANNOUNCED) == ""
    finally:
        page.context.close()


def test_opening_another_note_clears_the_announcement(browser: Any, origin: str) -> None:
    """Audit LOW-1: a note opened another way (here the palette, from outside the
    tree, whose open moves focus to the title, so it is not announced) leaves no
    sentence about the previous note. Focus leaves the tree first: closing the
    palette returns focus to where it was, and a tree item there would make
    this a tree open, which is announced."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")
        page.wait_for_function(f"{ANNOUNCED} === 'Opened Synthetic result 1'", timeout=5000)

        page.focus("a.brand")
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        page.keyboard.press("Enter")

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        assert page.text_content("#inspector .note-title") == "Synthetic result 2"
        assert page.evaluate(ANNOUNCED) == ""
    finally:
        page.context.close()


def test_a_palette_pick_from_the_tree_focuses_the_title(browser: Any, origin: str) -> None:
    """#190 design: the palette, opened while a tree item has focus, returns focus
    to that item when it closes. Its pick is still not a tree open: the title
    takes focus and nothing is announced. A tree open comes first, so a tree
    flag left set from it would show here."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")
        page.wait_for_function(f"{ANNOUNCED} === 'Opened Synthetic result 1'", timeout=5000)
        assert page.evaluate("() => Boolean(document.activeElement?.closest('#tree'))")
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        page.keyboard.press("Enter")

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        assert page.text_content("#inspector .note-title") == "Synthetic result 2"
        assert page.evaluate(ANNOUNCED) == ""
    finally:
        page.context.close()


def test_a_click_in_the_tree_column_keeps_focus_and_announces(
        browser: Any, origin: str) -> None:
    """#191 audit LOW-1: a pointer click on a tree note is a tree open, like Enter."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")

        page.click(TREE_ITEM)

        page.wait_for_function(f"{ANNOUNCED} === 'Opened Synthetic result 1'", timeout=5000)
        assert page.evaluate("() => Boolean(document.activeElement?.closest('#tree'))")
        assert not page.evaluate(TITLE_HAS_FOCUS)
    finally:
        page.context.close()


def test_arrowing_on_in_the_tree_while_a_palette_pick_loads_keeps_focus_there(
        browser: Any, origin: str) -> None:
    """#191 audit LOW-2: the palette returns focus to a tree item and opens a note
    (not a tree open). If the user arrows to another tree item while it loads,
    focus stays on that item: only the rebuilt opener itself counts as not moved."""
    other_path = f"/api/notes/{OTHER_ID}"
    loaded = boot(browser, origin, stubs=STUBS, hold=frozenset({other_path}), width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        with page.expect_request(lambda request: request.url.endswith(other_path)):
            page.keyboard.press("Enter")
        page.keyboard.press("ArrowDown")
        moved_to = page.evaluate("() => document.activeElement?.getAttribute('href')")
        assert moved_to not in (None, f"?id={NOTE_ID}")

        loaded.wait_held(other_path).fulfill(
            status=200, body=json.dumps(OTHER), content_type="application/json")

        page.wait_for_function(
            "() => document.querySelector('#inspector .note-title')?.textContent"
            " === 'Synthetic result 2'", timeout=5000)
        assert page.evaluate("() => document.activeElement?.getAttribute('href')") == moved_to
        assert not page.evaluate(TITLE_HAS_FOCUS)
    finally:
        page.context.close()


FOLDER_ROW = '#tree div.tree-label[role="treeitem"]'


def _stubs_with_a_folder() -> dict[str, Any]:
    """STUBS plus a filed note, so the tree has a folder row (which has no href)."""
    filed = note_payload("r-003", "Synthetic result 3", "A filed synthetic body.",
                         vault_path="synthetic-folder/r-003.md")
    tree = tree_for([NOTE, OTHER, filed])
    # The rail drops folders with no vault notes (tree.js pruneIngested).
    tree["children"] = [{**child, "note_count": 1, "vault_count": 1}
                        for child in tree["children"]]
    return {**STUBS, "/api/tree": tree}


def test_a_palette_pick_from_a_tree_folder_focuses_the_title(
        browser: Any, origin: str) -> None:
    """#191 design/audit: a folder row has no href; it is still the same tree item
    after the rebuild (renderTree restores it by tree id), so the palette's
    pick moves focus to the title rather than leaving the open silent."""
    loaded = boot(browser, origin, stubs=_stubs_with_a_folder(), width=1920)
    page = loaded.page
    try:
        folder = page.locator(FOLDER_ROW).first
        folder.wait_for(state="visible")
        folder.focus()
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        page.keyboard.press("Enter")

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        assert page.text_content("#inspector .note-title") == "Synthetic result 2"
        assert page.evaluate(ANNOUNCED) == ""
    finally:
        page.context.close()


def test_back_from_a_tree_folder_focuses_the_title(browser: Any, origin: str) -> None:
    """#191 design: Back while a folder row has focus is not a tree open; the
    folder row is rebuilt as the same tree item, so focus goes to the title of
    the note Back opened and nothing is announced."""
    loaded = boot(browser, origin, stubs=_stubs_with_a_folder(), width=1920)
    page = loaded.page
    try:
        page.click(f'#discovery a.disc-row[href="?id={NOTE_ID}"]')
        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('#inspector .note-title')?.textContent"
            " === 'Synthetic result 2'", timeout=5000)
        folder = page.locator(FOLDER_ROW).first
        folder.wait_for(state="visible")
        folder.focus()

        page.go_back()

        page.wait_for_function(
            "() => document.activeElement?.matches('#inspector .note-title')"
            " && document.activeElement.textContent === 'Synthetic result 1'", timeout=5000)
        # A keyboard user sees where focus went (design LOW on #194).
        assert page.evaluate("() => document.activeElement.matches(':focus-visible')")
        # An announcement is written 50 ms after the open (note_announce.js). A
        # timer queued now fires after any such timer, so the region is read
        # once a misfired one would have landed (audit observation on #194).
        page.evaluate("() => new Promise((resolve) => setTimeout(resolve, 200))")
        assert page.evaluate(ANNOUNCED) == ""
    finally:
        page.context.close()


def test_a_failed_open_leaves_no_announcement(browser: Any, origin: str) -> None:
    """Sec (#190): after a tree-column announcement, an open of another note that
    fails leaves no sentence about the note that was open before."""
    other_path = f"/api/notes/{OTHER_ID}"
    loaded = boot(browser, origin, stubs=STUBS, hold=frozenset({other_path}), width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        page.keyboard.press("Enter")
        page.wait_for_function(f"{ANNOUNCED} === 'Opened Synthetic result 1'", timeout=5000)
        page.focus("a.brand")
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        with page.expect_request(lambda request: request.url.endswith(other_path)):
            page.keyboard.press("Enter")

        loaded.wait_held(other_path).fulfill(
            status=500, body=json.dumps({"detail": "synthetic failure"}),
            content_type="application/json")

        page.wait_for_function(
            "() => !document.getElementById('toast').hidden"
            " && document.getElementById('toast').dataset.kind === 'error'", timeout=5000)
        assert page.evaluate(ANNOUNCED) == ""
    finally:
        page.context.close()


@pytest.mark.parametrize("width", WIDTHS + [1920])
def test_a_note_link_focuses_the_linked_note_title(
        browser: Any, origin: str, width: int) -> None:
    """A link in a note's body opens the linked note; focus goes to its title
    (the route the #190 design sweep could not reach)."""
    linking = note_payload(NOTE_ID, "Synthetic result 1", "See [the other note](r-002.md).",
                           vault_path="r-001.md")
    loaded = boot(browser, origin, stubs={**STUBS, NOTE_PATH: linking}, width=width,
                  query=f"?id={NOTE_ID}")
    page = loaded.page
    try:
        link = page.locator('#inspector .note-body a[href="r-002.md"]')
        link.wait_for(state="visible")

        link.click()

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        assert page.text_content("#inspector .note-title") == "Synthetic result 2"
        assert page.evaluate(ANNOUNCED) == ""
    finally:
        page.context.close()


#: Drives js/note_announce.js in the page (the same module instance the app
#: uses), then waits on a timer queued after the announcement's own, so the
#: answer is read once that timer has fired: an ordering, not a sleep.
DRIVE_ANNOUNCE = """async (steps) => {
  const { announceOpened } = await import('/static/js/note_announce.js');
  const { state } = await import('/static/js/store.js');
  const region = document.getElementById('note-announce');
  let said = 0;
  new MutationObserver(() => { if (region.textContent) said += 1; })
    .observe(region, { childList: true, characterData: true, subtree: true });
  for (const [selected, id, title] of steps) {
    state.selectedId = selected;
    if (id) announceOpened(id, title);
  }
  await new Promise((resolve) => setTimeout(resolve, 200));
  await new Promise((resolve) => requestAnimationFrame(resolve));
  return [region.textContent, said];
}"""


def test_a_second_open_within_the_delay_is_the_only_one_said(
        browser: Any, origin: str) -> None:
    """Sec race: two announcements under 50 ms apart; only the later note is named."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        said = page.evaluate(DRIVE_ANNOUNCE, [
            [NOTE_ID, NOTE_ID, "Synthetic result 1"],
            [OTHER_ID, OTHER_ID, "Synthetic result 2"],
        ])

        assert said == ["Opened Synthetic result 2", 1]
    finally:
        page.context.close()


def test_the_same_note_announced_twice_at_once_is_said_once(
        browser: Any, origin: str) -> None:
    """A new announcement cancels the waiting one, rather than both being said."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        said = page.evaluate(DRIVE_ANNOUNCE, [
            [NOTE_ID, NOTE_ID, "Synthetic result 1"],
            [NOTE_ID, NOTE_ID, "Synthetic result 1"],
        ])

        assert said == ["Opened Synthetic result 1", 1]
    finally:
        page.context.close()


def test_a_note_no_longer_selected_is_not_announced(browser: Any, origin: str) -> None:
    """Sec race: another note is chosen while the sentence waits (its own open has
    not got that far yet), so the waiting sentence is dropped, not said late."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        said = page.evaluate(DRIVE_ANNOUNCE, [
            [NOTE_ID, NOTE_ID, "Synthetic result 1"],
            [OTHER_ID, None, None],
        ])

        assert said == ["", 0]
    finally:
        page.context.close()


def test_the_announcement_region_is_in_the_page_from_boot(browser: Any, origin: str) -> None:
    """Code review L-C: the region exists before its first sentence, so the
    first announcement is not added together with the region it is in."""
    loaded = boot(browser, origin, stubs=STUBS, width=1920)
    page = loaded.page
    try:
        region = page.locator("#note-announce")
        assert region.count() == 1
        assert region.get_attribute("aria-live") == "polite"
        assert region.text_content() == ""
    finally:
        page.context.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_a_key_during_a_slow_deep_link_does_not_pull_focus(
        browser: Any, origin: str, width: int) -> None:
    """Ruling 2: an open the user did not start never moves focus, even if they
    press a key while it loads (the press is their first input, so a check made
    on arrival would let it through)."""
    loaded = boot(browser, origin, stubs=STUBS, hold=frozenset({NOTE_PATH}), width=width,
                  query=f"?id={NOTE_ID}")
    page = loaded.page
    try:
        # The boot open (main.js) asks for the note; the stub holds it.
        route = loaded.wait_held(NOTE_PATH)
        page.keyboard.press("Escape")

        route.fulfill(status=200, body=json.dumps(NOTE), content_type="application/json")

        page.wait_for_selector("#inspector .note-title", state="attached")
        assert page.evaluate("() => document.activeElement === document.body")
    finally:
        page.context.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_moving_focus_while_a_note_loads_keeps_it_there(
        browser: Any, origin: str, width: int) -> None:
    """Design LOW on #178: open a note, move focus while it loads, and it stays."""
    loaded = boot(browser, origin, stubs=STUBS, hold=frozenset({NOTE_PATH}), width=width)
    page = loaded.page
    try:
        with page.expect_request(lambda request: request.url.endswith(NOTE_PATH)):
            page.click(f'#discovery a.disc-row[href="?id={NOTE_ID}"]')
        page.focus("a.brand")

        loaded.wait_held(NOTE_PATH).fulfill(
            status=200, body=json.dumps(NOTE), content_type="application/json")

        page.wait_for_selector("#inspector .note-title", state="attached")
        assert page.evaluate("() => document.activeElement?.matches('a.brand')")
    finally:
        page.context.close()


def test_a_tree_column_open_never_takes_focus_even_if_it_moves(
        browser: Any, origin: str) -> None:
    """Ruling 4 judged at the start: Enter in the tree column, then a click on
    empty space while the note loads, and the title still does not take focus."""
    loaded = boot(browser, origin, stubs=STUBS, hold=frozenset({NOTE_PATH}), width=1920)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="visible")
        page.focus(TREE_ITEM)
        with page.expect_request(lambda request: request.url.endswith(NOTE_PATH)):
            page.keyboard.press("Enter")
        page.evaluate("() => document.activeElement.blur()")

        loaded.wait_held(NOTE_PATH).fulfill(
            status=200, body=json.dumps(NOTE), content_type="application/json")

        page.wait_for_function(
            "() => document.getElementById('note-announce')?.textContent"
            " === 'Opened Synthetic result 1'", timeout=5000)
        assert not page.evaluate(TITLE_HAS_FOCUS)
    finally:
        page.context.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_a_palette_pick_focuses_the_note_title(
        browser: Any, origin: str, width: int) -> None:
    loaded = boot(browser, origin, stubs=STUBS, width=width)
    page = loaded.page
    try:
        page.wait_for_selector(TREE_ITEM, state="attached")
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        page.keyboard.press("Enter")

        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        assert page.text_content("#inspector .note-title") == "Synthetic result 2"
    finally:
        page.context.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_back_and_forward_to_a_note_focus_its_title(browser: Any, origin: str, width: int) -> None:
    """Browser Back and Forward after use are navigations the user made: focus follows."""
    loaded = boot(browser, origin, stubs=STUBS, width=width)
    page = loaded.page
    try:
        page.click(f'#discovery a.disc-row[href="?id={NOTE_ID}"]')
        page.wait_for_function(TITLE_HAS_FOCUS, timeout=5000)
        page.keyboard.press("Control+p")
        page.wait_for_selector("dialog.palette[open] input", state="visible")
        page.keyboard.type("result 2")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('#inspector .note-title')?.textContent"
            " === 'Synthetic result 2'", timeout=5000)

        page.go_back()

        page.wait_for_function(
            "() => document.activeElement?.matches('#inspector .note-title')"
            " && document.activeElement.textContent === 'Synthetic result 1'", timeout=5000)

        page.go_forward()

        page.wait_for_function(
            "() => document.activeElement?.matches('#inspector .note-title')"
            " && document.activeElement.textContent === 'Synthetic result 2'", timeout=5000)
    finally:
        page.context.close()
