"""UI-13, PR #149 round 2: "Replace on disk" in flight.

``overwriteOnDisk`` (``static/js/inspector.js``) opens its confirm only after a
GET for the fresh ``body_hash``, and its PUT is a second round trip. Round 2 of
the review found that a dialog opening late took over Back's discard prompt (a
Discard could then write the draft), or asked to replace a note no longer shown
and sent that note's draft to the old id.

The rulings these tests pin (spec ``docs/specs/2026-12-02-ui-rough-edges-design.md``,
UI-13): from the click to the PUT's answer the app is busy. Back and Forward
only put the URL back, and opening another note or Delete is refused. The PUT
sends the note id and draft snapshotted at the click, and nothing is sent if the
open note is no longer that one. The draft is cleared only after the PUT
succeeds. Requests are held at the route with ``held`` and released on cue; the
button's ``aria-busy="false"`` says the flight is over. No sleeps. The harness
is ``tests/ui_draft_harness.py``. Synthetic data only.
"""
from __future__ import annotations

from typing import Any

import pytest

from tests.ui_draft_harness import (
    ALPHA,
    BRAVO,
    CHARLIE,
    DISCARD_TITLE,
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
    _note_reads,
    _open,
    _page_fixture,  # noqa: F401 — registers `page`
    _prompt_open,
    _put_log_fixture,  # noqa: F401 — registers `put_log`
    _sent,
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


def _conflict(page: Any) -> Any:
    """ALPHA then BRAVO, a draft on BRAVO, a refused save. Returns the button."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Save")')
    page.wait_for_selector(".conflict-action")
    return page.query_selector(".conflict-action")


def _click_with_the_get_held(page: Any, held: _Held, button: Any) -> None:
    held.armed.add(("GET", BRAVO))
    button.click()
    _barrier(page)
    assert len(held.routes) == 1 and not _prompt_open(page), "setup: the GET is not held"


def _flight_over(page: Any, button: Any) -> None:
    page.wait_for_function("(b) => b.getAttribute('aria-busy') === 'false'", arg=button)


def _toast(page: Any) -> str | None:
    return page.locator("#toast").text_content()


def test_back_during_a_loading_replace_only_restores_the_url(
    page: Any, api_log: Log, put_log: list[tuple[str, Any]], held: _Held,
) -> None:
    button = _conflict(page)
    _click_with_the_get_held(page, held, button)
    sent_before = len(api_log)

    _back(page)
    _barrier(page)

    assert _url_id(page) == BRAVO, "Back during the flight was not undone"
    assert not _prompt_open(page), "Back during the flight asked"
    assert _note_reads(api_log[sent_before:]) == [], "Back during the flight navigated"
    assert _shown_title(page) == TITLES[BRAVO]
    assert _draft_body(page) == DRAFT, "Back during the flight lost the draft"

    held.release()
    _wait_for_dialog(page, REPLACE_TITLE)
    assert _prompt_open(page) and _title(page) == REPLACE_TITLE, "the Replace never asked"
    _confirm(page)
    _barrier(page)
    assert put_log[-1] == (f"/api/notes/{BRAVO}", {"body_hash": "sha256:x", "body": DRAFT})


def test_back_while_the_replace_put_is_out_only_restores_the_url(
    page: Any, held: _Held,
) -> None:
    """Busy lasts until the PUT answers (ruling 4); after it, Back asks again."""
    button = _conflict(page)
    button.click()
    _wait_for_dialog(page, REPLACE_TITLE)
    held.armed.add(("PUT", BRAVO))
    _confirm(page)
    _barrier(page)
    assert len(held.routes) == 1, "setup: the PUT is not held"

    _back(page)
    _barrier(page)
    assert _url_id(page) == BRAVO, "Back while the PUT was out was not undone"
    assert not _prompt_open(page)

    held.release()
    _flight_over(page, button)
    page.go_back()
    _wait_for_prompt(page)


def test_a_failed_replace_put_keeps_the_draft(page: Any, api_log: Log) -> None:
    """Ruling 5: the draft is cleared only after the PUT succeeds."""
    button = _conflict(page)
    button.click()
    _wait_for_dialog(page, REPLACE_TITLE)
    _confirm(page)
    _flight_over(page, button)

    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 2, "setup: the Replace PUT"
    assert page.input_value(".editor") == DRAFT, "the failed Replace closed the editor"
    assert _draft_body(page) == DRAFT, "the failed Replace dropped the draft"
    assert "Conflict" in page.locator(".save-state").inner_text()
    assert _toast(page) == "synthetic conflict", "the error was not shown"


def _late_open_of_bravo_over_an_alpha_draft(page: Any, held: _Held) -> Any:
    """ALPHA with a draft in conflict while an earlier openNote(BRAVO) is held
    (that late response is pre-existing and deferred). Returns the button."""
    _open(page, ALPHA)
    held.armed.add(("GET", BRAVO))
    page.evaluate("async () => { const m = await import('/static/js/inspector.js'); "
                  "m.openNote('n-bravo'); }")
    _barrier(page)
    assert len(held.routes) == 1 and _shown_title(page) == TITLES[ALPHA], "setup"
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Save")')
    page.wait_for_selector(".conflict-action")
    return page.query_selector(".conflict-action")


def test_replace_never_writes_a_note_that_changed_under_its_dialog(
    page: Any, api_log: Log, held: _Held,
) -> None:
    """Ruling 3: the PUT is checked against the snapshot. A late openNote lands
    under the open dialog; confirming it must not write over ALPHA."""
    button = _late_open_of_bravo_over_an_alpha_draft(page, held)
    button.click()
    _wait_for_dialog(page, REPLACE_TITLE)
    assert _title(page) == REPLACE_TITLE, "setup"

    held.release()
    _settle(page, TITLES[BRAVO])
    assert _shown_title(page) == TITLES[BRAVO], "setup: the late openNote did not land"
    _confirm(page)
    _flight_over(page, button)
    _barrier(page)

    assert _sent(api_log, "PUT", f"/api/notes/{ALPHA}") == 1, "wrote over ALPHA"


def test_replace_never_asks_for_a_note_that_changed_during_its_get(
    page: Any, api_log: Log, held: _Held,
) -> None:
    button = _late_open_of_bravo_over_an_alpha_draft(page, held)
    held.armed.add(("GET", ALPHA))
    button.click()
    _barrier(page)
    assert len(held.routes) == 2, "setup: the Replace GET is not held"

    held.release()  # BRAVO's late openNote lands first
    _settle(page, TITLES[BRAVO])
    held.release()  # then the Replace GET
    _flight_over(page, button)
    _barrier(page)

    assert not _prompt_open(page), "Replace asked about a note no longer shown"
    assert _sent(api_log, "PUT", f"/api/notes/{ALPHA}") == 1


def test_delete_during_a_loading_replace_is_refused(page: Any, held: _Held) -> None:
    button = _conflict(page)
    _click_with_the_get_held(page, held, button)

    page.click('.note-bar button:has-text("Delete")')
    _barrier(page)
    assert not _prompt_open(page), "Delete opened while the Replace was in flight"
    assert _toast(page) == "Replace on disk is still in progress"

    held.release()
    _wait_for_dialog(page, REPLACE_TITLE)
    assert _prompt_open(page) and _title(page) == REPLACE_TITLE, "the Replace never asked"


def test_opening_a_note_during_a_loading_replace_is_refused(
    page: Any, api_log: Log, held: _Held,
) -> None:
    button = _conflict(page)
    _click_with_the_get_held(page, held, button)
    sent_before = len(api_log)

    # Not awaited: refused, it returns at once; unguarded, it waits on a prompt.
    page.evaluate("async () => { const m = await import('/static/js/inspector.js'); "
                  f"m.openNote('{CHARLIE}'); }}")
    _barrier(page)

    assert _note_reads(api_log[sent_before:]) == [], "a note was opened during the flight"
    assert not _prompt_open(page)
    assert _shown_title(page) == TITLES[BRAVO]
    assert _draft_body(page) == DRAFT


def test_a_second_replace_click_during_the_flight_is_ignored(
    page: Any, api_log: Log, held: _Held,
) -> None:
    button = _conflict(page)
    _click_with_the_get_held(page, held, button)
    sent_before = len(api_log)

    button.click()
    _barrier(page)

    assert _note_reads(api_log[sent_before:]) == [], "a second Replace started"


def _a_later_back_asks(page: Any) -> None:
    """The flight is over, so Back is no longer held: it asks about the draft."""
    _back(page)
    _wait_for_dialog(page, DISCARD_TITLE)
    assert _prompt_open(page) and _title(page) == DISCARD_TITLE, (
        "a Back after the flight was still held"
    )
    assert _url_id(page) == ALPHA


def test_cancel_on_the_replace_dialog_sends_nothing_and_ends_the_flight(
    page: Any, api_log: Log, put_log: list[tuple[str, Any]],
) -> None:
    """Cancel is a no: the only PUT is the Save that hit the conflict, and the
    flight ends, so Back behaves normally afterwards."""
    button = _conflict(page)
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "setup: the Save's PUT"
    button.click()
    _wait_for_dialog(page, REPLACE_TITLE)
    assert _title(page) == REPLACE_TITLE, "setup"

    _cancel(page)
    _flight_over(page, button)
    _barrier(page)

    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "Cancel wrote over disk"
    assert len(put_log) == 1
    assert _draft_body(page) == DRAFT, "Cancel dropped the draft"
    _a_later_back_asks(page)


def test_a_failed_replace_get_ends_the_flight_and_keeps_the_draft(
    page: Any, api_log: Log, held: _Held,
) -> None:
    """The GET for the fresh hash fails: no dialog, no PUT, the error shows,
    the draft stays, and the flight ends."""
    button = _conflict(page)
    _click_with_the_get_held(page, held, button)

    held.release(fail=True)
    _flight_over(page, button)
    _barrier(page)

    assert not _prompt_open(page), "a failed GET still asked"
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "a failed GET still wrote"
    assert _toast(page) == FAILED_MESSAGE, "the error was not shown"
    assert _draft_body(page) == DRAFT, "the failed GET dropped the draft"
    assert page.input_value(".editor") == DRAFT
    _a_later_back_asks(page)
