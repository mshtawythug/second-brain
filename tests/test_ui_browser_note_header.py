"""Real-browser tests for the note header and edit flow (PR-R: U2-11, U2-26).

U2-11: the folder breadcrumb (one line, middle segments folded behind "…"),
the meta line, tag chips, the Draft switch and the Move dialog that replaced
``prompt()``. U2-26: the caret lands where the reader was, the reading
position survives edit → read, and the save state shows only in edit mode.
Harness: ``tests/ui_note_page_harness.py``. Every value is synthetic.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_note_page_harness import (
    DEEP_ID,
    OTHER_ID,
    ApiStub,
    boot,
    note_payload,
    open_note,
    store_state,
    tree_for,
)
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

LONG_ID = "0d0d0d0d-0000-4000-8000-000000000004"
INGESTED_ID = "0e0e0e0e-0000-4000-8000-000000000005"

LONG_BODY = "\n\n".join(
    ["# Top"] + [f"Paragraph {n} of filler text for scrolling." for n in range(40)]
    + ["## Middle Section"] + [f"Later paragraph {n}." for n in range(40)]
)

#: Folders the Move dialog offers (besides the notes' own).
FOLDERS = ("archive", "projects/alpha")

_DENY_WRITE = """
    if (navigator.clipboard) {
      navigator.clipboard.writeText = () =>
        Promise.reject(new DOMException("Write permission denied.", "NotAllowedError"));
    }
"""


def _notes() -> dict[str, dict[str, Any]]:
    deep_path = "projects/alpha/very-long-folder-name-for-wrapping/subfolder/deep.md"
    return {
        OTHER_ID: note_payload(OTHER_ID, "Other Note", "Plain body.\n",
                               vault_path="projects/other-note.md",
                               tags=["planning", "retro"], date="2026-03-09T09:00:00+00:00"),
        DEEP_ID: note_payload(DEEP_ID, "Deep", "Body.\n", vault_path=deep_path),
        LONG_ID: note_payload(LONG_ID, "Long", LONG_BODY, vault_path="long.md"),
        INGESTED_ID: note_payload(
            INGESTED_ID, "Standup", "Call notes.\n", tier="ingested", source_kind="slack",
            content_type="thread", vault_path=None, editable=False, movable=False,
            date="2026-02-01T09:00:00+00:00",
        ),
    }


@pytest.fixture(scope="module")
def static_origin() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture
def browser() -> Iterator[Any]:
    sync_api = pytest.importorskip(
        "playwright.sync_api", reason="Playwright not installed — `pip install -e \".[browser]\"`",
    )
    with sync_api.sync_playwright() as p:
        launched = p.chromium.launch()
        try:
            yield launched
        finally:
            launched.close()


# ------------------------------------------------------------ breadcrumb --


@pytest.mark.parametrize("width", [320, 375, 1440])
def test_the_breadcrumb_is_one_line_and_never_starts_with_a_separator(
    browser: Any, static_origin: str, width: int
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()), width=width)
    open_note(page, DEEP_ID, "Deep")
    page.wait_for_function(
        """() => {
            const nav = document.querySelector('.crumbs');
            return nav.scrollWidth <= nav.clientWidth + 1
                || nav.classList.contains('crumbs--tight');
        }""",
        timeout=5000,
    )

    shape = page.evaluate(
        """() => {
            const items = [...document.querySelectorAll('.crumbs .crumb')]
                .filter((node) => !node.hidden);
            // Middles, not tops: the crumbs are centred on one line, and a
            // 44px touch-sized link and the "…" item have different heights.
            const mids = new Set(items.map((node) => {
                const box = node.getBoundingClientRect();
                return Math.round(box.top + box.height / 2);
            }));
            const nav = document.querySelector('.crumbs');
            return {
                lines: mids.size,
                first: items[0].textContent.trim(),
                last: items[items.length - 1].querySelector('.crumb-link').textContent,
                fits: nav.scrollWidth <= nav.clientWidth + 1
                    || nav.classList.contains('crumbs--tight'),
            };
        }"""
    )

    assert shape["lines"] == 1
    assert not shape["first"].startswith("/")
    assert shape["first"].startswith("projects")
    assert shape["last"] == "subfolder"
    assert shape["fits"]


def test_a_narrow_breadcrumb_folds_its_middle_behind_an_ellipsis(
    browser: Any, static_origin: str
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()), width=320)
    open_note(page, DEEP_ID, "Deep")

    # The fold runs from a ResizeObserver, so wait for it rather than read once.
    page.wait_for_function(
        "() => !document.querySelector('.crumbs .crumb-gap').hidden", timeout=5000,
    )
    texts = page.evaluate(
        """() => [...document.querySelectorAll('.crumbs .crumb')]
            .filter((node) => !node.hidden).map((node) => node.textContent)"""
    )

    assert texts == ["projects/", "…/", "subfolder/"]


def test_a_breadcrumb_segment_opens_its_folder(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")

    page.click(".crumbs .crumb-link")

    page.wait_for_function("() => location.search.includes('folder=projects')")
    assert store_state(page, "state.folder") == "projects"


# ------------------------------------------------------ meta line, chips --


def test_the_meta_line_for_a_vault_note(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")

    assert page.text_content(".frontmatter .note-meta") == "Note · Vault · Mar 9"


def test_the_meta_line_for_an_ingested_note_names_its_source(
    browser: Any, static_origin: str
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, INGESTED_ID, "Standup")

    meta = page.text_content(".frontmatter .note-meta")

    assert meta.startswith("Thread · Ingested · ")
    assert "Slack" in meta
    assert page.locator(".frontmatter .meta-source svg").count() == 1


def test_a_tag_chip_sets_the_tag_filter(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")

    page.click('.tag-chip:has-text("retro")')

    page.wait_for_function("() => location.search.includes('tag=retro')")
    assert store_state(page, "state.filters.tag") == "retro"


# ----------------------------------------------------------- Draft switch --


@pytest.mark.parametrize("width", [375, 1024])
def test_header_touch_targets_are_44px_below_1280(
    browser: Any, static_origin: str, width: int
) -> None:
    """Gate 1; design review @ 6f1c062b found the Draft switch 18px tall."""
    page = boot(browser, static_origin, ApiStub(_notes()), width=width)
    open_note(page, OTHER_ID, "Other Note")

    heights = page.evaluate(
        """() => ['.draft-switch', '.tag-chip', '.crumb-link'].map(
            (sel) => document.querySelector(sel).getBoundingClientRect().height)"""
    )

    assert all(height >= 44 for height in heights), heights


def test_the_draft_switch_is_a_switch_with_a_hint(browser: Any, static_origin: str) -> None:
    stub = ApiStub(_notes())
    page = boot(browser, static_origin, stub)
    open_note(page, OTHER_ID, "Other Note")
    switch = page.locator(".draft-switch input")

    assert switch.get_attribute("role") == "switch"
    assert switch.get_attribute("aria-checked") == "false"
    assert page.locator(".draft-hint").count() == 0

    page.click(".draft-switch")

    page.wait_for_selector(".draft-hint", timeout=5000)
    assert page.locator(".draft-switch input").get_attribute("aria-checked") == "true"
    assert page.text_content(".draft-hint") == "Hidden from Recent, Related and the graph"
    assert ("POST", f"/api/notes/{OTHER_ID}/draft", {"draft": True}) in stub.writes


# ------------------------------------------------------------ Move dialog --


def _choose_folder(page: Any, value: str) -> None:
    page.evaluate(
        """(value) => {
            const select = document.getElementById('move-folder');
            select.value = value;
            select.dispatchEvent(new Event('change', { bubbles: true }));
        }""",
        value,
    )


def test_move_picks_a_folder_and_posts_it(browser: Any, static_origin: str) -> None:
    dialogs: list[str] = []
    stub = ApiStub(_notes(), folders=FOLDERS)
    page = boot(browser, static_origin, stub)
    page.on("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.dismiss()))
    open_note(page, OTHER_ID, "Other Note")

    page.click("#inspector .move-btn")
    page.wait_for_selector("dialog.move-dialog[open]")
    _choose_folder(page, "archive")
    page.click('dialog.move-dialog button:has-text("Move")')

    page.wait_for_function("() => !document.querySelector('dialog.move-dialog')")
    assert ("POST", f"/api/notes/{OTHER_ID}/move",
            {"confirm": True, "new_folder": "archive"}) in stub.writes
    assert dialogs == []
    # After the note reopens, focus lands back on the (new) Move button.
    page.wait_for_function(
        "() => document.activeElement?.classList.contains('move-btn')", timeout=5000,
    )


def test_move_starts_on_the_notes_own_folder_even_when_the_tree_lacks_it(
    browser: Any, static_origin: str
) -> None:
    """Review @ 6f1c062b: a folder missing from the gated tree (only confidential
    notes in it, or no tree at all) left the picker on "" — the vault root — so
    one press of Move moved the note there unasked."""
    notes = _notes()
    hidden = note_payload(LONG_ID, "Long", LONG_BODY, vault_path="secret-only/long.md")
    visible = {OTHER_ID: notes[OTHER_ID]}
    stub = ApiStub({**visible, LONG_ID: hidden}, tree=tree_for(list(visible.values()), FOLDERS))
    page = boot(browser, static_origin, stub)
    open_note(page, LONG_ID, "Long")
    page.click("#inspector .move-btn")
    page.wait_for_selector("dialog.move-dialog[open]")

    state = page.evaluate(
        """() => ({
            value: document.getElementById('move-folder').value,
            disabled: document.querySelector('dialog.move-dialog button[type=submit]').disabled,
        })"""
    )
    page.keyboard.press("Enter")

    assert state == {"value": "secret-only", "disabled": True}
    assert not any(path.endswith("/move") for _, path, _ in stub.writes)


def test_move_offers_a_new_folder_field(browser: Any, static_origin: str) -> None:
    stub = ApiStub(_notes(), folders=FOLDERS)
    page = boot(browser, static_origin, stub)
    open_note(page, OTHER_ID, "Other Note")
    page.click("#inspector .move-btn")
    page.wait_for_selector("dialog.move-dialog[open]")

    assert page.locator(".move-new-field").is_hidden()
    _choose_folder(page, "\u0000new")
    assert page.locator(".move-new-field").is_visible()
    page.fill(".move-new-field input", "fresh/folder")
    page.click('dialog.move-dialog button:has-text("Move")')

    page.wait_for_function("() => !document.querySelector('dialog.move-dialog')")
    assert ("POST", f"/api/notes/{OTHER_ID}/move",
            {"confirm": True, "new_folder": "fresh/folder"}) in stub.writes


def test_escape_closes_move_without_a_request_and_returns_focus(
    browser: Any, static_origin: str
) -> None:
    stub = ApiStub(_notes(), folders=FOLDERS)
    page = boot(browser, static_origin, stub)
    open_note(page, OTHER_ID, "Other Note")
    page.click("#inspector .move-btn")
    page.wait_for_selector("dialog.move-dialog[open]")

    page.keyboard.press("Escape")

    page.wait_for_function("() => !document.querySelector('dialog.move-dialog')")
    assert stub.writes == []
    assert page.evaluate("document.activeElement.classList.contains('move-btn')")


def test_a_refused_move_keeps_the_dialog_open_with_the_reason(
    browser: Any, static_origin: str
) -> None:
    stub = ApiStub(_notes(), folders=FOLDERS, move_status=409)
    page = boot(browser, static_origin, stub)
    open_note(page, OTHER_ID, "Other Note")
    page.click("#inspector .move-btn")
    page.wait_for_selector("dialog.move-dialog[open]")
    _choose_folder(page, "archive")

    page.click('dialog.move-dialog button:has-text("Move")')

    page.wait_for_selector(".move-error:not([hidden])", timeout=5000)
    assert page.text_content(".move-error") == stub.move_error
    assert page.locator("dialog.move-dialog[open]").count() == 1


# --------------------------------------------------------------- U2-26 --


def test_no_save_state_in_read_mode(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")

    assert page.locator(".note-bar .save-state").count() == 0

    page.click('.note-bar button:has-text("Edit")')

    page.wait_for_selector(".note-bar .save-state", timeout=5000)


def test_edit_puts_the_caret_at_the_heading_in_view(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()), height=700)
    open_note(page, LONG_ID, "Long")
    page.evaluate("document.querySelector('.note-body h2').scrollIntoView({block: 'start'})")

    # The shortcut, not a click: clicking Edit scrolls the bar into view first.
    page.keyboard.press("Control+e")
    page.wait_for_selector("#inspector textarea", timeout=5000)

    line = page.evaluate(
        """() => {
            const area = document.querySelector('#inspector textarea');
            const start = area.value.lastIndexOf('\\n', area.selectionStart - 1) + 1;
            const end = area.value.indexOf('\\n', start);
            return area.value.slice(start, end === -1 ? undefined : end);
        }"""
    )

    assert line == "## Middle Section"


def test_edit_with_no_heading_in_view_puts_the_caret_at_the_start(
    browser: Any, static_origin: str
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")

    page.click('.note-bar button:has-text("Edit")')
    page.wait_for_selector("#inspector textarea", timeout=5000)

    assert page.evaluate("document.querySelector('#inspector textarea').selectionStart") == 0


def test_the_reading_position_survives_edit_and_back(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()), height=700)
    open_note(page, LONG_ID, "Long")
    page.evaluate("document.querySelector('.note-body h2').scrollIntoView({block: 'start'})")

    page.keyboard.press("Control+e")
    page.wait_for_selector("#inspector textarea", timeout=5000)
    page.keyboard.press("Control+e")
    page.wait_for_selector(".note-body h2", timeout=5000)

    in_view = page.evaluate(
        """() => {
            const box = document.querySelector('.note-body h2').getBoundingClientRect();
            return box.top >= 0 && box.top < window.innerHeight;
        }"""
    )

    assert in_view


_BAR_BOXES = """() => [...document.querySelectorAll('.note-bar > *')].map((node) => {
    const box = node.getBoundingClientRect();
    return [box.x, box.y, box.width, box.height].map(Math.round).join(',');
})"""


def test_a_copy_failure_toasts_and_keeps_the_bar(browser: Any, static_origin: str) -> None:
    """Every control in the bar keeps its box, and nothing is written inline
    (an inline "Copy failed…" status widens the copy control and shifts the
    rest — the bar's own width does not change, so it is not the measure)."""
    page = boot(browser, static_origin, ApiStub(_notes()), init_script=_DENY_WRITE)
    open_note(page, OTHER_ID, "Other Note")
    before = page.evaluate(_BAR_BOXES)

    page.click('.note-bar button:has-text("Copy path")')

    page.wait_for_function("() => !document.getElementById('toast').hidden", timeout=5000)
    assert page.text_content("#toast") == (
        "Couldn't copy — your browser blocked clipboard access."
    )
    assert page.text_content(".note-bar .copy-path-state") == ""
    assert page.evaluate(_BAR_BOXES) == before
