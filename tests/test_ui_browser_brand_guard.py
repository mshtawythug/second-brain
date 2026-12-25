"""U2-01: the brand link goes home through the draft-safety guard (UI-13's rules).

``<a class="brand" href="/">`` is intercepted like any other navigation: with no
unsaved draft it closes the note and returns to the empty home state at once; with
one, it asks the same "Discard your unsaved changes?" prompt Back does. Cancel keeps
the note, its draft and its URL; Discard goes home. The harness is
``tests/ui_draft_harness.py``. Synthetic data only.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from tests.ui_draft_harness import (
    ALPHA,
    BRAVO,
    DELETE_TITLE,
    DRAFT,
    FAILED_MESSAGE,
    REPLACE_TITLE,
    TITLES,
    _api_log_fixture,  # noqa: F401 — registers `api_log`
    _back,
    _barrier,
    _cancel,
    _confirm,
    _draft,
    _draft_body,
    _Held,
    _held_fixture,  # noqa: F401 — registers `held`, which `page` uses
    _open,
    _page_fixture,  # noqa: F401 — registers `page`
    _prompt_open,
    _put_log_fixture,  # noqa: F401 — registers `put_log`
    _settle,
    _shown_title,
    _static_origin_fixture,  # noqa: F401 — registers `static_origin`
    _title,
    _url_id,
    _wait_for_dialog,
    _wait_for_prompt,
)

pytestmark = pytest.mark.browser

Log = list[tuple[str, str]]


def _wait_home(page: Any) -> None:
    page.wait_for_function(
        "() => !document.querySelector('.note-title')"
        " && new URLSearchParams(location.search).get('id') === null",
        timeout=4000,
    )


def test_the_brand_goes_home_when_nothing_is_unsaved(page: Any) -> None:
    _open(page, ALPHA)
    page.click(".brand")
    _wait_home(page)
    assert not _prompt_open(page)
    assert _shown_title(page) is None
    assert _url_id(page) is None
    # A same-document navigation, not a reload: the app's module state survives.
    assert page.evaluate("() => location.pathname") == "/static/index.html"


def test_the_brand_asks_before_discarding_a_draft_and_cancel_keeps_it(page: Any) -> None:
    _open(page, ALPHA)
    _draft(page, preview=False)
    page.click(".brand")
    _wait_for_prompt(page)
    _cancel(page)
    assert _shown_title(page) == TITLES[ALPHA]
    assert _draft_body(page) == DRAFT
    assert _url_id(page) == ALPHA


def test_the_brand_goes_home_after_discard(page: Any) -> None:
    _open(page, ALPHA)
    _draft(page, preview=True)
    page.click(".brand")
    _wait_for_prompt(page)
    _confirm(page)
    _wait_home(page)
    assert _shown_title(page) is None
    assert _url_id(page) is None


def test_the_brand_returns_to_the_notes_tab(page: Any) -> None:
    page.click('.tab[data-tab="ingest"]')
    assert page.locator("#tab-notes").is_hidden()
    page.click(".brand")
    page.wait_for_function("() => !document.getElementById('tab-notes').hidden")
    assert page.locator('.tab[data-tab="notes"]').get_attribute("aria-current") == "page"


def _click_brand_in_script(page: Any) -> None:
    """A real primary-button click event, dispatched from script.

    Playwright's pointer click is refused while a modal ``<dialog>`` covers the page,
    which is the point of a modal; the guard under test is the handler's own check,
    so the event is delivered to the link directly.
    """
    page.evaluate("() => document.querySelector('.brand').click()")


def test_the_brand_does_nothing_while_a_confirm_dialog_is_open(
    page: Any, api_log: Log,
) -> None:
    """Held like Back (UI-13 ruling 2): a clean note, "Delete note" open, a brand click.

    With no unsaved draft the discard question has nothing to ask, so without the
    held check the click would close the note under the open Delete dialog.
    """
    _open(page, ALPHA)
    page.click('.note-bar button:has-text("Delete")')
    _wait_for_dialog(page, DELETE_TITLE)
    sent_before = len(api_log)

    _click_brand_in_script(page)
    _barrier(page)

    assert _prompt_open(page) and _title(page) == DELETE_TITLE
    assert _shown_title(page) == TITLES[ALPHA]
    assert _url_id(page) == ALPHA
    assert api_log[sent_before:] == [("GET", "/api/__barrier")]
    _cancel(page)


def test_the_brand_does_nothing_while_a_replace_is_saving(
    page: Any, api_log: Log, held: _Held,
) -> None:
    """Held like Back (UI-13 ruling 4): the Replace PUT is out, a brand click changes nothing.

    The draft still differs from the note, so without the held check the click asks
    the discard question mid-save.
    """
    _open(page, ALPHA)
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Save")')
    page.wait_for_selector(".conflict-action")
    page.click(".conflict-action")
    _wait_for_dialog(page, REPLACE_TITLE)
    held.armed.add(("PUT", ALPHA))
    _confirm(page)
    _barrier(page)
    assert len(held.routes) == 1, "setup: the PUT is not held"
    sent_before = len(api_log)

    page.click(".brand")
    _barrier(page)

    assert not _prompt_open(page), "the brand asked during the Replace"
    assert _shown_title(page) == TITLES[ALPHA]
    assert _draft_body(page) == DRAFT
    assert _url_id(page) == ALPHA
    assert api_log[sent_before:] == [("GET", "/api/__barrier")]
    assert page.locator("#toast").text_content() == "Replace on disk is still in progress"
    held.release()


def test_back_after_the_brand_returns_to_the_note(page: Any) -> None:
    """Home is ONE pushed history entry, so Back reopens the note it left."""
    _open(page, ALPHA)
    page.click(".brand")
    _wait_home(page)

    _back(page)
    _settle(page, TITLES[ALPHA])

    assert _shown_title(page) == TITLES[ALPHA]
    assert _url_id(page) == ALPHA


def test_the_brand_clears_the_query_and_the_filters(page: Any) -> None:
    """Home means no query and no filter, in the controls and in the address bar."""
    page.fill("#q", "synthetic")
    page.click("#f-source-picker")  # the designed picker (M5) writes the hidden select
    page.locator("#f-source + .picker [role=option]", has_text="manual").click()
    _open(page, ALPHA)

    page.click(".brand")
    _wait_home(page)
    page.wait_for_timeout(300)  # past the 200ms keystroke URL debounce

    assert page.input_value("#q") == ""
    assert page.input_value("#f-source") == ""
    query = parse_qs(urlparse(page.evaluate("() => location.href")).query)
    assert "q" not in query and "source" not in query, query


@pytest.mark.parametrize("fail", [False, True], ids=["answers", "fails"])
def test_a_note_that_answers_after_the_brand_is_not_shown(
    page: Any, held: _Held, fail: bool,
) -> None:
    """A note GET still out when the brand goes home must not land under the home URL,
    and its failure, if it fails, is not reported against a note no longer asked for."""
    _open(page, ALPHA)
    held.armed.add(("GET", BRAVO))
    page.evaluate("async () => { const m = await import('/static/js/inspector.js'); "
                  "m.openNote('n-bravo'); }")
    _barrier(page)
    assert len(held.routes) == 1, "setup: the GET is not held"

    page.click(".brand")
    _wait_home(page)
    held.release(fail=fail)
    _barrier(page)
    page.wait_for_timeout(200)

    assert _shown_title(page) is None, "the late note landed on the home view"
    assert _url_id(page) is None
    assert page.locator("#toast").text_content() != FAILED_MESSAGE
