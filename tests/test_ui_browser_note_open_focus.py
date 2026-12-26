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
from tests.ui_note_page_harness import note_payload
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

NOTE_ID = "r-001"
NOTE_PATH = f"/api/notes/{NOTE_ID}"
RECENT = [{"id": NOTE_ID, "title": "Synthetic result 1", "vault_path": "notes/r-001.md",
           "source_kind": None, "content_type": "note", "date": "2026-03-06"}]
STUBS = {
    "/api/recent": {"documents": RECENT, "count": len(RECENT), "brief": None},
    NOTE_PATH: note_payload(NOTE_ID, "Synthetic result 1", "A synthetic body.",
                            vault_path="notes/r-001.md"),
}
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
        page.click(f'#discovery a.disc-row[href="?id={NOTE_ID}"]')
        for _ in range(50):
            if loaded.held:
                break
            page.wait_for_timeout(50)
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
        page.wait_for_timeout(100)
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
