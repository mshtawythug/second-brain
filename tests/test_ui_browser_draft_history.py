"""UI-13: Back and Forward ask before discarding an unsaved draft.

``onPopState`` (``static/js/main.js``) cleared the open note with
``dispatch({ note: null })`` before it called ``openNote``. That made
``hasUnsavedDraft()`` (``store.js``) false, so ``openNote``'s discard prompt
("Discard your unsaved changes?") never appeared, and Back or Forward threw an
unsaved draft away in edit mode and in Preview alike.

The decision these tests pin (spec ``docs/specs/2026-12-02-ui-rough-edges-design.md``,
UI-13): Back or Forward away from a note with an unsaved draft raises the same
prompt. **Discard changes** goes where the browser went. **Cancel** keeps the
note and its draft on screen and puts that note's URL back with
``history.pushState``, so the address bar names what is shown. A history entry
that keeps the same note (only a filter differs) is not a "leave": the note is
not reopened and the draft stays, with no prompt.

PR #149 rulings 1 and 2: while any confirm dialog is open (the discard prompt
itself, "Replace on disk", "Delete note"), Back or Forward only puts the shown
note's URL back; the open dialog is never reused or relabelled and still works,
and a second ask is refused. A pending keystroke URL write is dropped when Back
fires (F2). The harness is ``tests/ui_draft_harness.py``; the "Replace on disk"
flight is ``tests/test_ui_browser_draft_replace.py``. Synthetic data only.
"""
from __future__ import annotations

import contextlib
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from tests.ui_draft_harness import (
    ALPHA,
    BRAVO,
    CHARLIE,
    DELETE_TITLE,
    DISCARD_TITLE,
    DRAFT,
    READONLY,
    REPLACE_TITLE,
    SAVED_BODY,
    TITLES,
    _api_log_fixture,  # noqa: F401 — registers `api_log`
    _back,
    _barrier,
    _cancel,
    _cancel_and_check_nothing_reopened,
    _confirm,
    _draft,
    _draft_body,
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


@pytest.mark.parametrize("preview", [False, True], ids=["edit", "preview"])
def test_back_from_a_draft_asks_and_cancel_keeps_the_draft_and_its_url(
    page: Any, api_log: list[tuple[str, str]], preview: bool,
) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=preview)

    page.go_back()
    _wait_for_prompt(page)
    _cancel_and_check_nothing_reopened(page, api_log, BRAVO)

    assert _shown_title(page) == TITLES[BRAVO], "Cancel did not keep the note on screen"
    assert _draft_body(page) == DRAFT, "Cancel lost the draft"
    if not preview:
        assert page.input_value(".editor") == DRAFT, "the editor no longer holds the draft"
    assert _url_id(page) == BRAVO, (
        f"after Cancel the URL names {_url_id(page)!r} while {BRAVO!r} is shown"
    )


@pytest.mark.parametrize("preview", [False, True], ids=["edit", "preview"])
def test_back_from_a_draft_then_discard_navigates_and_drops_the_draft(
    page: Any, preview: bool,
) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=preview)

    page.go_back()
    _wait_for_prompt(page)
    _confirm(page)
    _settle(page, TITLES[ALPHA])

    assert _shown_title(page) == TITLES[ALPHA]
    assert _url_id(page) == ALPHA
    assert _draft_body(page) == SAVED_BODY, "the discarded draft survived"


def test_forward_from_a_draft_asks_and_cancel_restores_the_url(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    page.go_back()
    _settle(page, TITLES[ALPHA])
    _draft(page, preview=False)

    page.go_forward()
    _wait_for_prompt(page)
    _cancel_and_check_nothing_reopened(page, api_log, ALPHA)

    assert _shown_title(page) == TITLES[ALPHA]
    assert _draft_body(page) == DRAFT
    assert _url_id(page) == ALPHA


def test_forward_from_a_draft_then_discard_navigates_and_drops_the_draft(page: Any) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    page.go_back()
    _settle(page, TITLES[ALPHA])
    _draft(page, preview=False)

    page.go_forward()
    _wait_for_prompt(page)
    _confirm(page)
    _settle(page, TITLES[BRAVO])

    assert _shown_title(page) == TITLES[BRAVO]
    assert _url_id(page) == BRAVO
    assert _draft_body(page) == SAVED_BODY, "the discarded draft survived"


def test_back_with_no_draft_navigates_without_a_prompt(page: Any) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)

    page.go_back()
    _settle(page, TITLES[ALPHA])

    assert _shown_title(page) == TITLES[ALPHA]
    assert _url_id(page) == ALPHA
    assert not _prompt_open(page), "Back asked about a draft that does not exist"


def test_back_from_a_read_only_note_raises_no_prompt(page: Any) -> None:
    _open(page, ALPHA)
    _open(page, READONLY)

    page.go_back()
    _settle(page, TITLES[ALPHA])

    assert _shown_title(page) == TITLES[ALPHA]
    assert not _prompt_open(page), "a read-only note (no body) read as an unsaved draft"


def _push_filter_entry(page: Any) -> None:
    """A filter change pushes a history entry that keeps the same note."""
    page.evaluate(
        "async () => { const s = await import('/static/js/store.js'); "
        "s.state.filters.source = 'manual'; s.syncUrl(); }"
    )
    assert parse_qs(urlparse(page.url).query).get("source") == ["manual"], "setup"


def test_tab_back_cancel_preserves_the_tab_and_unsaved_draft(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.click('.tab[data-tab="ingest"]')
    page.go_back()
    _wait_for_prompt(page)
    _cancel_and_check_nothing_reopened(page, api_log, BRAVO)
    assert page.is_visible("#tab-ingest")
    assert _draft_body(page) == DRAFT

    page.go_back()
    _wait_for_prompt(page)
    _confirm(page)
    _settle(page, TITLES[ALPHA])
    assert page.is_visible("#inspector .note-title")
    assert _url_id(page) == ALPHA


@pytest.mark.parametrize("tab", ["notes", "ingest"])
def test_back_that_keeps_the_same_note_keeps_the_draft_without_a_prompt(
    page: Any, api_log: list[tuple[str, str]], tab: str,
) -> None:
    _open(page, ALPHA)
    _draft(page, preview=False)
    _push_filter_entry(page)
    if tab != "notes":
        page.click(f'.tab[data-tab="{tab}"]')
    sent_before = len(api_log)

    page.go_back()
    page.wait_for_function("() => !location.search.includes('source=')")
    # popstate's handler has run by now; the barrier flushes whatever it sent.
    _barrier(page)

    assert _note_reads(api_log[sent_before:]) == [], "Back reopened the note"
    assert page.is_visible("#tab-notes")
    assert not _prompt_open(page), "Back asked although the note stays open"
    assert _shown_title(page) == TITLES[ALPHA]
    assert _draft_body(page) == DRAFT, "Back reopened the note and lost the draft"
    assert _url_id(page) == ALPHA


def test_a_second_back_while_the_prompt_is_open_only_restores_the_url(page: Any) -> None:
    """Ruling 2: Back pressed again while the prompt is open puts the shown
    note's URL back and leaves the prompt alone. Its Discard then goes where the
    FIRST Back went, and the screen and the URL agree."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _open(page, CHARLIE)
    _draft(page, preview=False)

    page.go_back()
    _wait_for_prompt(page)
    _back(page)
    assert _url_id(page) == CHARLIE, "the held Back did not restore the shown note's URL"
    assert _prompt_open(page) and _title(page) == DISCARD_TITLE, "the held Back touched the prompt"
    _confirm(page)
    _settle(page, TITLES[BRAVO])

    assert not _prompt_open(page), "a second prompt was left open"
    assert _shown_title(page) == TITLES[BRAVO], "Discard did not go where the first Back went"
    assert _url_id(page) == BRAVO, "the screen and the URL disagree"


def test_back_that_keeps_the_same_note_without_a_draft_reopens_it(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    """The ``dirty`` half of the same-note guard: an editor with NO changes is
    not a draft, so a Back that keeps the note re-fetches it and leaves the
    editor, exactly as before UI-13."""
    _open(page, ALPHA)
    page.click('.note-bar button:has-text("Edit")')
    page.wait_for_selector(".editor")
    _push_filter_entry(page)
    sent_before = len(api_log)

    page.go_back()
    page.wait_for_function("() => !location.search.includes('source=')")
    with contextlib.suppress(Exception):
        page.wait_for_function("() => !document.querySelector('.editor')", timeout=4000)
    _barrier(page)

    assert _note_reads(api_log[sent_before:]) == [f"/api/notes/{ALPHA}"], (
        "Back that keeps a clean note did not re-fetch it"
    )
    assert page.evaluate(
        "async () => (await import('/static/js/store.js')).state.editing"
    ) is False, "Back left a clean note in the editor"
    assert not _prompt_open(page)


def test_a_second_back_then_cancel_keeps_the_note_and_a_later_back_asks_again(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    _open(page, CHARLIE)
    _draft(page, preview=False)

    page.go_back()
    _wait_for_prompt(page)
    _back(page)
    _cancel_and_check_nothing_reopened(page, api_log, CHARLIE)

    assert not _prompt_open(page), "a second prompt was left open"
    assert _shown_title(page) == TITLES[CHARLIE]
    assert _draft_body(page) == DRAFT, "Cancel lost the draft"
    assert _url_id(page) == CHARLIE, "the screen and the URL disagree"

    # The settled prompt is not reused: the next Back asks afresh.
    page.go_back()
    _wait_for_prompt(page)
    _cancel_and_check_nothing_reopened(page, api_log, CHARLIE)
    assert _draft_body(page) == DRAFT


def test_a_second_ask_while_the_discard_prompt_is_open_is_refused(page: Any) -> None:
    """Ruling 1: one open at a time. A second ask resolves false at once and
    leaves the open prompt as it was; that prompt still answers."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.go_back()
    _wait_for_prompt(page)

    # A refusal resolves in microtasks, before any timer; a pending prompt
    # (round 1's reuse) loses the race to a zero-delay timer instead of hanging.
    second = page.evaluate(
        "async () => { const m = await import('/static/js/inspector.js'); "
        "return Promise.race([m.confirmDiscardDraft(), "
        "new Promise((resolve) => setTimeout(() => resolve('pending'), 0))]); }"
    )

    assert second is False, f"a second ask was not refused: {second!r}"
    assert _prompt_open(page) and _title(page) == DISCARD_TITLE
    _cancel(page)
    assert not _prompt_open(page)
    assert _draft_body(page) == DRAFT


def _save_into_a_conflict_and_ask_to_replace(page: Any) -> None:
    page.click('.note-bar button:has-text("Save")')
    page.wait_for_selector(".conflict-action")
    page.click(".conflict-action")
    _wait_for_dialog(page, REPLACE_TITLE)
    assert _title(page) == REPLACE_TITLE, "setup"


def test_back_while_replace_on_disk_is_asked_only_restores_the_url(
    page: Any, api_log: list[tuple[str, str]], put_log: list[tuple[str, Any]],
) -> None:
    """Rulings 2 and 4: Back during the Replace dialog sends nothing, puts the
    URL back and leaves the dialog working. Round 1 relabelled the dialog to the
    discard prompt with Replace still bound, so Discard WROTE the draft."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    _save_into_a_conflict_and_ask_to_replace(page)

    _back(page)
    _barrier(page)
    assert _url_id(page) == BRAVO, "Back during the Replace dialog was not undone"
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "Back sent a PUT"
    assert _prompt_open(page) and _title(page) == REPLACE_TITLE, "Back touched the dialog"

    _confirm(page)
    _barrier(page)
    assert put_log[-1] == (f"/api/notes/{BRAVO}", {"body_hash": "sha256:x", "body": DRAFT}), (
        "the Replace dialog no longer works after the held Back"
    )
    assert _shown_title(page) == TITLES[BRAVO]


@pytest.mark.parametrize("dirty", [True, False], ids=["draft", "clean"])
def test_back_while_delete_is_asked_only_restores_the_url(
    page: Any, api_log: list[tuple[str, str]], dirty: bool,
) -> None:
    """Ruling 2: Back during the Delete dialog sends no DELETE, puts the URL
    back, and the dialog, typed-title gate included, still works. With no
    draft there is no discard prompt to refuse, so only the open-dialog hold
    keeps Back from navigating behind the dialog."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    if dirty:
        _draft(page, preview=False)
    page.click('.note-bar button:has-text("Delete")')
    _wait_for_dialog(page, DELETE_TITLE)
    assert _title(page) == DELETE_TITLE, "setup"
    sent_before = len(api_log)

    _back(page)
    _barrier(page)
    assert _url_id(page) == BRAVO, "Back during the Delete dialog was not undone"
    assert _sent(api_log, "DELETE", f"/api/notes/{BRAVO}") == 0, "Back sent a DELETE"
    assert _note_reads(api_log[sent_before:]) == [], "Back navigated behind the dialog"
    assert _shown_title(page) == TITLES[BRAVO]
    assert _prompt_open(page) and _title(page) == DELETE_TITLE, "Back touched the dialog"

    page.fill("#confirm-input", TITLES[BRAVO])
    _confirm(page)
    _barrier(page)
    assert _sent(api_log, "DELETE", f"/api/notes/{BRAVO}") == 1, "the Delete no longer works"


def test_a_cancelled_delete_never_fires_under_a_later_dialog(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    """Ruling 1: each open owns its listeners and its close aborts them. A
    Delete cancelled earlier must not run when a later dialog is confirmed."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Delete")')
    _wait_for_dialog(page, DELETE_TITLE)
    page.fill("#confirm-input", TITLES[BRAVO])
    _cancel(page)
    _save_into_a_conflict_and_ask_to_replace(page)

    _confirm(page)
    _barrier(page)

    assert _sent(api_log, "DELETE", f"/api/notes/{BRAVO}") == 0, "the cancelled Delete ran"
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 2


def test_typing_then_back_inside_the_debounce_then_discard_lands_on_the_back_target(
    page: Any,
) -> None:
    """Regression (PR #149 review, F2): the search box's debounced URL write
    fired while the prompt was open and overwrote the entry Back moved to, so
    Discard reopened the same note and went nowhere."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    # Type, then Back, inside one task: the keystroke's URL write is pending.
    page.evaluate(
        "() => { const q = document.getElementById('q'); q.value = 'synthetic query'; "
        "q.dispatchEvent(new Event('input')); history.back(); }"
    )
    _wait_for_prompt(page)
    # A page timer scheduled AFTER the 200 ms debounce timer with a later
    # deadline fires after it: by the time this returns, the write has either
    # happened or been cancelled. It orders, it does not hope.
    page.evaluate("() => new Promise((resolve) => setTimeout(resolve, 400))")
    assert _url_id(page) == ALPHA, "the pending URL write overwrote the Back target"

    _confirm(page)
    _settle(page, TITLES[ALPHA])

    assert _shown_title(page) == TITLES[ALPHA], "Discard did not go where Back went"
    assert _url_id(page) == ALPHA
    assert _draft_body(page) == SAVED_BODY


def test_after_a_held_back_the_next_back_goes_where_the_held_back_went(
    page: Any,
) -> None:
    """Ruling 2: a held Back puts the shown note's URL back as a NEW entry
    (``restoreUrl``, a push). A replace would overwrite the entry Back moved
    to, and the next Back would skip that note."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    page.click('.note-bar button:has-text("Delete")')
    _wait_for_dialog(page, DELETE_TITLE)
    assert _title(page) == DELETE_TITLE, "setup"
    _back(page)
    assert _url_id(page) == BRAVO, "setup: the held Back did not restore the URL"
    _cancel(page)

    page.go_back()
    _settle(page, TITLES[ALPHA])

    assert _url_id(page) == ALPHA, "the held Back overwrote the entry it moved to"
    assert _shown_title(page) == TITLES[ALPHA]
    assert not _prompt_open(page)


def test_back_between_a_close_and_its_close_event_is_held(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    """Ruling 1: a dialog counts as open from its close() until its queued
    ``close`` event has run. A Back in that gap must not open the discard
    prompt over the answered dialog: that reset its answer, so a confirmed
    Delete never ran and a listener-less prompt was left on screen."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Delete")')
    _wait_for_dialog(page, DELETE_TITLE)
    page.fill("#confirm-input", TITLES[BRAVO])

    # One task: answer "ok" (what the form's submit does), then a Back to
    # ALPHA's entry, before the queued close event can fire.
    seen = page.evaluate(
        "() => { const d = document.getElementById('confirm-dialog'); let fired = false;"
        " window.__closed = new Promise((resolve) => d.addEventListener('close',"
        " () => { fired = true; resolve(true); }, { once: true }));"
        " d.close('ok'); const openAfterClose = d.open;"
        f" history.pushState(null, '', '?id={ALPHA}');"
        " dispatchEvent(new PopStateEvent('popstate'));"
        " return { openAfterClose, firedBeforeBack: fired, dialogOpen: d.open,"
        " urlId: new URLSearchParams(location.search).get('id') }; }"
    )
    page.evaluate("() => window.__closed")
    _barrier(page)

    assert seen["openAfterClose"] is False and seen["firedBeforeBack"] is False, (
        f"setup: the Back did not land between the close and its event: {seen}"
    )
    assert seen["dialogOpen"] is False, "the Back opened a prompt over the answered dialog"
    assert seen["urlId"] == BRAVO, "the Back in the gap was not held"
    assert _sent(api_log, "DELETE", f"/api/notes/{BRAVO}") == 1, "the confirmed Delete never ran"
    assert not _prompt_open(page), "a prompt was left open"
