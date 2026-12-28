"""Real-browser tests: the folder view, breadcrumb and note title name things as the tree does.

PR-Q design review, out of scope there: (1) the folder view's heading read
``_ingested/gmail`` where the tree's row reads "ingested"; (2) the note header's
title kept its source file's ``.docx``. Both now come from the one display helper,
``static/display_name.js`` (``folderPathLabel`` / ``folderLabel`` and
``displayTitle``), which the tree already used. Display only: the URL, the links
and the stored title keep the real path and name.

Harness: ``tests/ui_note_page_harness.py``. Every value is synthetic.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_note_page_harness import ApiStub, boot, note_payload, store_state
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

MAIL_ID = "1a1a1a1a-0000-4000-8000-000000000011"
DOC_ID = "1b1b1b1b-0000-4000-8000-000000000012"

#: "Show ingested" on, so the tree draws the `_ingested/` folder to compare with.
_SHOW_INGESTED = 'localStorage.setItem("brain-ui-show-ingested", "true");'


def _notes() -> dict[str, dict[str, Any]]:
    return {
        MAIL_ID: note_payload(
            MAIL_ID, "Synthetic Thread", "Body.\n", tier="ingested", source_kind="gmail",
            vault_path="_ingested/gmail/synthetic-thread.md", editable=False, movable=False,
        ),
        DOC_ID: note_payload(
            DOC_ID, "Synthetic Kickoff (1).docx", "Agenda.\n",
            vault_path="_ingested/files/synthetic-kickoff-1.md",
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


def test_the_folder_view_heading_names_the_folder_as_the_tree_does(
    browser: Any, static_origin: str
) -> None:
    # Regression: the heading printed `state.folder` raw ("_ingested/gmail").
    page = boot(browser, static_origin, ApiStub(notes=_notes()),
                query="?folder=_ingested/gmail", init_script=_SHOW_INGESTED)
    try:
        page.wait_for_selector("#discovery h2.view-head .view-head-count")
        heading = page.locator("#discovery h2.view-head .view-head-name").inner_text()
        assert heading == "ingested / gmail"
        rows = page.locator("#tree .tree-label .tree-title").all_text_contents()
        assert "ingested" in rows and "gmail" in rows, rows
        assert "_ingested" not in rows, rows
        # Display only: the folder the app navigates by is the stored path.
        assert store_state(page, "state.folder") == "_ingested/gmail"
        folder = page.evaluate("new URLSearchParams(location.search).get('folder')")
        assert folder == "_ingested/gmail"
    finally:
        page.context.close()


def test_the_note_title_drops_the_source_file_extension(
    browser: Any, static_origin: str
) -> None:
    # Regression: the header showed "Synthetic Kickoff (1).docx".
    page = boot(browser, static_origin, ApiStub(notes=_notes()))
    try:
        page.evaluate(
            """async (id) => (await import("/static/js/inspector.js")).openNote(id)""", DOC_ID,
        )
        # Wait on the open note's breadcrumb, not the title, so the assertion below
        # is what fails if the title is wrong.
        page.wait_for_function(
            "() => [...document.querySelectorAll('#inspector .crumb-link')]"
            ".some((a) => a.getAttribute('href') === '?folder=_ingested%2Ffiles')",
            timeout=8000,
        )
        assert page.text_content("#inspector .note-title") == "Synthetic Kickoff (1)"
        assert store_state(page, "state.note.title") == "Synthetic Kickoff (1).docx"
        crumbs = page.locator("#inspector .crumb-link")
        assert crumbs.all_inner_texts() == ["ingested", "files"]
        # The breadcrumb's links still open the stored folder.
        assert crumbs.first.get_attribute("href") == "?folder=_ingested"
    finally:
        page.context.close()
