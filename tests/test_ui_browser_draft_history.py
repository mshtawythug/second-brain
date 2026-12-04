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

The harness is the real ``index.html`` and ``js/`` off disk with every API call
routed, as in ``tests/test_ui_browser_history.py``; ``/api/notes/<id>`` answers
from the id in the request, so a test cannot pass on a fixed payload. Synthetic
data only. Not in ``tests/test_ui_browser_api.py``, which is near the 800-line
ceiling.

Found in PR #149 review and pinned here too: Back while the shared confirm
dialog is open for another action ("Replace on disk", "Delete note") closes that
action as a Cancel before the discard prompt reuses the dialog, so the stale
action can never fire; a second Back while the discard prompt is open waits on
the same prompt; and a pending keystroke URL write is dropped when Back fires,
so it cannot overwrite the entry Back moved to. Every routed request is logged
in ``api_log``, and ``_barrier`` makes "no request was sent" a deterministic
check rather than a sleep.

PR #149 review round 2: ``held`` holds the "Replace on disk" GET to open its
dialog late; the button's ``aria-busy="false"`` says the response was read.
"""
from __future__ import annotations

import contextlib
import json
import re
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from brain.ui.app import static_dir

pytestmark = pytest.mark.browser

#: id -> title. ``n-readonly``'s payload omits ``body``, as a read-only server
#: sends it (T8).
TITLES: dict[str, str] = {
    "n-alpha": "Synthetic Alpha", "n-bravo": "Synthetic Bravo",
    "n-charlie": "Synthetic Charlie", "n-readonly": "Synthetic Readonly",
}
ALPHA, BRAVO, CHARLIE, READONLY = "n-alpha", "n-bravo", "n-charlie", "n-readonly"
SAVED_BODY = "a synthetic saved body\n"
DRAFT = "a synthetic draft that was never saved"
DISCARD_TITLE = "Discard your unsaved changes?"
REPLACE_TITLE = "Replace the version on disk?"
DELETE_TITLE = "Delete note"

_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": []},
    "/api/tree": {"count": 0, "name": "", "path": "", "empty_hint": "none",
                  "children": [], "notes": []},
    "/api/facets": {"sources": [], "content_types": [], "tags": []},
    "/api/search": {"results": [], "total_documents": 0,
                    "timing_ms": {"total": 1, "embed": 0, "sql": 1},
                    "session_id": "s-synthetic"},
}


def _note(note_id: str) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": note_id, "title": TITLES.get(note_id, f"UNKNOWN {note_id}"),
        "tier": "vault", "content_type": "note", "draft": False, "tags": [],
        "source_kind": "vault", "vault_path": f"{note_id}.md", "ingested_at": None,
        "editable": note_id != READONLY, "movable": False,
        "body_hash": "sha256:x", "html": "<p>synthetic</p>", "headings": [],
    }
    if note_id != READONLY:
        payload["body"] = SAVED_BODY
    return payload


@pytest.fixture(scope="module")
def static_origin() -> Iterator[str]:
    handler = partial(SimpleHTTPRequestHandler, directory=str(static_dir().parent))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def api_log() -> list[tuple[str, str]]:
    """Every routed API request as ``(method, path)``, in the order the route saw it."""
    return []


@pytest.fixture
def put_log() -> list[tuple[str, Any]]:
    """Every note ``PUT`` as ``(path, json body)``: what was written, and where."""
    return []


class _Held:
    """Note GETs held at the route until the test releases them, in order."""

    def __init__(self) -> None:
        self.armed: set[str] = set()
        self.routes: list[tuple[Any, str]] = []

    def release(self) -> None:
        route, note_id = self.routes.pop(0)
        route.fulfill(status=200, body=json.dumps(_note(note_id)),
                      content_type="application/json")


@pytest.fixture
def held() -> _Held:
    return _Held()


@pytest.fixture
def page(
    static_origin: str, api_log: list[tuple[str, str]],
    put_log: list[tuple[str, Any]], held: _Held,
) -> Iterator[Any]:
    """A booted app, every API call routed; uncaught errors fail the test.

    A note ``PUT`` always answers 409 ``stale_write``, so a Save raises the
    "Replace on disk" exit; a ``DELETE`` answers 200. Both are logged, which is
    what the stale-action tests count. The next GET of a note id in
    ``held.armed`` is held until ``held.release()``.
    """
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )

    def route_api(route: Any) -> None:
        path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
        path = path.split("?")[0]
        note = re.fullmatch(r"/api/notes/(?P<id>[^/]+)", path)
        method = route.request.method
        api_log.append((method, path))
        if note and method == "PUT":
            put_log.append((path, json.loads(route.request.post_data or "null")))
            route.fulfill(status=409, content_type="application/json", body=json.dumps(
                {"error": {"code": "stale_write", "message": "synthetic conflict"}}))
            return
        if note and method == "GET" and note.group("id") in held.armed:
            held.armed.discard(note.group("id"))
            held.routes.append((route, note.group("id")))
            return
        if note and method == "DELETE":
            route.fulfill(status=200, content_type="application/json", body="{}")
            return
        body = _note(note.group("id")) if note else _STUBS.get(path)
        route.fulfill(status=200 if body is not None else 404,
                      body=json.dumps(body if body is not None else {}),
                      content_type="application/json")

    errors: list[str] = []
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page()
            pg.on("pageerror", lambda error: errors.append(str(error)))
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html")
            pg.wait_for_selector("#inspector", timeout=8000)
            yield pg
            assert errors == [], f"uncaught page errors: {errors}"
        finally:
            browser.close()


def _shown_title(page: Any) -> str | None:
    return page.evaluate("() => document.querySelector('.note-title')?.textContent ?? null")


def _settle(page: Any, title: str) -> None:
    """Timing only: the assertion after it is the oracle, so a timeout is not fatal."""
    with contextlib.suppress(Exception):
        page.wait_for_function(
            "(t) => document.querySelector('.note-title')?.textContent === t",
            arg=title, timeout=4000,
        )


def _open(page: Any, note_id: str) -> None:
    page.evaluate(
        "async (id) => { const m = await import('/static/js/inspector.js'); "
        "await m.openNote(id); }",
        note_id,
    )
    _settle(page, TITLES[note_id])
    assert _shown_title(page) == TITLES[note_id], f"setup: {note_id} never opened"


def _draft(page: Any, *, preview: bool) -> None:
    page.click('.note-bar button:has-text("Edit")')
    page.wait_for_selector(".editor")
    page.fill(".editor", DRAFT)
    if preview:
        page.click('.note-bar button:has-text("Preview")')
        page.wait_for_selector(".note-body")


def _draft_body(page: Any) -> str:
    return page.evaluate(
        "async () => (await import('/static/js/store.js')).state.draftBody"
    )


def _url_id(page: Any) -> str | None:
    """The address bar's ``id``, read in the page (``page.url`` can trail a
    ``replaceState``)."""
    result: str | None = page.evaluate(
        "() => new URLSearchParams(location.search).get('id')"
    )
    return result


def _prompt_open(page: Any) -> bool:
    return page.evaluate("() => document.getElementById('confirm-dialog').open")


def _wait_for_dialog(page: Any, title: str) -> None:
    """Timing only: waits for the confirm dialog to be open AND titled ``title``."""
    with contextlib.suppress(Exception):
        page.wait_for_function(
            "(t) => document.getElementById('confirm-dialog').open"
            " && document.getElementById('confirm-title').textContent === t",
            arg=title, timeout=4000,
        )


def _wait_for_prompt(page: Any) -> None:
    _wait_for_dialog(page, DISCARD_TITLE)
    assert _prompt_open(page), "Back discarded the unsaved draft without asking"
    assert page.locator("#confirm-title").text_content() == DISCARD_TITLE


def _wait_for_url_id(page: Any, note_id: str) -> None:
    """Timing only: the assertion after it is the oracle."""
    with contextlib.suppress(Exception):
        page.wait_for_function(
            "(id) => new URLSearchParams(location.search).get('id') === id",
            arg=note_id, timeout=4000,
        )


def _barrier(page: Any) -> None:
    """One round trip through the route. Requests are routed in the order the
    page issued them, so once this returns every request issued before it has
    been logged; "nothing was sent" is then a count, not a sleep."""
    page.evaluate("() => fetch('/api/__barrier').then((r) => r.status)")


def _sent(log: list[tuple[str, str]], method: str, path: str) -> int:
    return sum(1 for entry in log if entry == (method, path))


def _note_reads(log: list[tuple[str, str]]) -> list[str]:
    """The note-payload GETs (``/api/notes/<id>`` exactly) in ``log``."""
    return [path for method, path in log
            if method == "GET" and re.fullmatch(r"/api/notes/[^/]+", path)]


def _answer(page: Any, button: str) -> None:
    """Click a confirm button and return after the dialog's ``close`` event. It
    is queued, not fired in the click; the app's listeners, added earlier, have
    run by the time this one does, so a barrier after it sees their requests."""
    page.evaluate("() => { window.__closed = new Promise((resolve) => document"
                  ".getElementById('confirm-dialog').addEventListener("
                  "'close', () => resolve(true), { once: true })); }")
    page.click(button)
    page.evaluate("() => window.__closed")


def _cancel(page: Any) -> None:
    _answer(page, '#confirm-dialog button[value="cancel"]')


def _confirm(page: Any) -> None:
    _answer(page, "#confirm-ok")


def _cancel_and_check_nothing_reopened(
    page: Any, api_log: list[tuple[str, str]], shown: str,
) -> None:
    """Cancel the prompt, wait for the URL to name ``shown`` again (Cancel's
    syncUrl), then prove by a barrier that no note payload was re-fetched."""
    sent_before = len(api_log)
    _cancel(page)
    page.wait_for_function("() => !document.getElementById('confirm-dialog').open")
    _wait_for_url_id(page, shown)
    _barrier(page)
    assert _note_reads(api_log[sent_before:]) == [], "Cancel re-fetched a note"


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


def test_back_that_keeps_the_same_note_keeps_the_draft_without_a_prompt(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    _open(page, ALPHA)
    _draft(page, preview=False)
    _push_filter_entry(page)
    sent_before = len(api_log)

    page.go_back()
    page.wait_for_function("() => !location.search.includes('source=')")
    # popstate's handler has run by now; the barrier flushes whatever it sent.
    _barrier(page)

    assert _note_reads(api_log[sent_before:]) == [], "Back reopened the note"
    assert not _prompt_open(page), "Back asked although the note stays open"
    assert _shown_title(page) == TITLES[ALPHA]
    assert _draft_body(page) == DRAFT, "Back reopened the note and lost the draft"
    assert _url_id(page) == ALPHA


def test_a_second_back_while_the_prompt_is_open_is_settled_by_the_one_answer(
    page: Any,
) -> None:
    """Back pressed again while the prompt is open: the second popstate waits on
    the same dialog, and one Discard leaves the screen and the URL agreeing on
    the note the browser ended on, with no prompt left open."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _open(page, CHARLIE)
    _draft(page, preview=False)

    page.go_back()
    _wait_for_prompt(page)
    page.go_back()
    page.wait_for_function("(id) => !location.search.includes(id)", arg=BRAVO)
    _confirm(page)
    _settle(page, TITLES[ALPHA])

    assert not _prompt_open(page), "a second prompt was left open"
    assert _shown_title(page) == TITLES[ALPHA]
    assert _url_id(page) == ALPHA, "the screen and the URL disagree"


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
    page.go_back()
    _wait_for_url_id(page, ALPHA)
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


def test_a_second_ask_while_the_discard_prompt_is_open_reuses_it(page: Any) -> None:
    """One pending discard prompt: asking again while it is open returns the
    same promise, so the dialog is not rebuilt under the user."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.go_back()
    _wait_for_prompt(page)

    same = page.evaluate(
        "async () => { const m = await import('/static/js/inspector.js'); "
        "return m.confirmDiscardDraft() === m.confirmDiscardDraft(); }"
    )

    assert same, "a second ask rebuilt the discard prompt instead of reusing it"
    _cancel(page)


def _save_into_a_conflict_and_ask_to_replace(page: Any) -> None:
    page.click('.note-bar button:has-text("Save")')
    page.wait_for_selector(".conflict-action")
    page.click(".conflict-action")
    _wait_for_dialog(page, REPLACE_TITLE)
    assert page.locator("#confirm-title").text_content() == REPLACE_TITLE, "setup"


def test_back_while_replace_on_disk_is_asked_never_writes_the_draft(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    """Regression (PR #149 review, F1): Back retitled the open "Replace on disk"
    dialog to the discard prompt with the replace still bound, so "Discard
    changes" WROTE the draft over the version on disk."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    _save_into_a_conflict_and_ask_to_replace(page)
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "setup: the refused save"

    page.go_back()
    _wait_for_prompt(page)
    _confirm(page)
    _settle(page, TITLES[ALPHA])
    _barrier(page)

    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, (
        "Discard changes ran the stale Replace on disk and wrote the draft"
    )
    assert _shown_title(page) == TITLES[ALPHA]
    assert _url_id(page) == ALPHA


def test_back_while_delete_is_asked_never_deletes(
    page: Any, api_log: list[tuple[str, str]],
) -> None:
    """Regression (PR #149 review, F1): Back retitled the open "Delete note"
    dialog to the discard prompt with the delete still bound, so "Discard
    changes" sent a DELETE (with an empty typed title)."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Delete")')
    _wait_for_dialog(page, DELETE_TITLE)
    assert page.locator("#confirm-title").text_content() == DELETE_TITLE, "setup"

    page.go_back()
    _wait_for_prompt(page)
    _confirm(page)
    _settle(page, TITLES[ALPHA])
    _barrier(page)

    assert _sent(api_log, "DELETE", f"/api/notes/{BRAVO}") == 0, (
        "Discard changes ran the stale Delete"
    )
    assert _shown_title(page) == TITLES[ALPHA]
    assert _url_id(page) == ALPHA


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


def _replace_with_its_get_held(page: Any, held: _Held, api_log: list[tuple[str, str]]) -> Any:
    """BRAVO's draft, a refused save, then "Replace on disk" with its GET held."""
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Save")')
    page.wait_for_selector(".conflict-action")
    button = page.query_selector(".conflict-action")
    held.armed.add(BRAVO)
    button.click()
    _barrier(page)
    assert len(held.routes) == 1 and not _prompt_open(page), "setup: the GET is not held"
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "setup: the refused save"
    return button


def _release_the_replace_get(page: Any, held: _Held, button: Any) -> None:
    """Release it; wait until it was read (or, unguarded, Replace opened)."""
    held.release()
    page.wait_for_function(
        "([b, t]) => b.getAttribute('aria-busy') === 'false'"
        " || (document.getElementById('confirm-dialog').open"
        "     && document.getElementById('confirm-title').textContent === t)",
        arg=[button, REPLACE_TITLE],
    )


def _title(page: Any) -> str | None:
    return page.locator("#confirm-title").text_content()


def test_a_late_replace_never_takes_over_the_discard_prompt_back_then_discard(
    page: Any, api_log: list[tuple[str, str]], held: _Held,
) -> None:
    """Regression (PR #149 review 2, R2-1): the Replace GET returned while
    Back's discard prompt was open, and the Replace dialog took the prompt
    over with both listeners bound. "Replace on disk" then wrote the draft AND
    discarded it; a click as the title changed turned a Discard into a write."""
    button = _replace_with_its_get_held(page, held, api_log)
    page.go_back()
    _wait_for_prompt(page)

    _release_the_replace_get(page, held, button)
    assert _title(page) == DISCARD_TITLE, "the late Replace took over the discard prompt"
    _confirm(page)
    _settle(page, TITLES[ALPHA])
    _barrier(page)

    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "Discard wrote the draft"
    assert not _prompt_open(page), "Replace opened after the draft was discarded"
    assert _shown_title(page) == TITLES[ALPHA]


def test_a_late_replace_waits_for_the_discard_prompt_and_asks_after_cancel(
    page: Any, api_log: list[tuple[str, str]], put_log: list[tuple[str, Any]], held: _Held,
) -> None:
    """Cancel keeps the note and its draft, so the Replace the user asked for
    is asked after the prompt, and it writes that note's draft."""
    button = _replace_with_its_get_held(page, held, api_log)
    page.go_back()
    _wait_for_prompt(page)

    _release_the_replace_get(page, held, button)
    _cancel(page)
    _wait_for_dialog(page, REPLACE_TITLE)
    assert _prompt_open(page) and _title(page) == REPLACE_TITLE, (
        "Cancel dropped the Replace the user asked for"
    )
    _confirm(page)
    _barrier(page)

    assert put_log[-1] == (f"/api/notes/{BRAVO}", {"body_hash": "sha256:x", "body": DRAFT})
    assert len(put_log) == 2


def test_a_late_replace_after_discard_from_opening_another_note_never_opens(
    page: Any, api_log: list[tuple[str, str]], held: _Held,
) -> None:
    """R2-1 through openNote: its Discard keeps the old note in `state` until
    the new one arrives, so only the prompt's answer says the draft is gone."""
    button = _replace_with_its_get_held(page, held, api_log)
    held.armed.add(CHARLIE)
    page.evaluate("async () => { const m = await import('/static/js/inspector.js'); "
                  "m.openNote('n-charlie'); }")
    _wait_for_prompt(page)

    _release_the_replace_get(page, held, button)
    assert _title(page) == DISCARD_TITLE, "the late Replace took over the discard prompt"
    _confirm(page)
    _barrier(page)
    assert len(held.routes) == 1, "setup: CHARLIE's GET is not held"
    assert not _prompt_open(page), "Replace opened after the draft was discarded"
    held.release()
    _settle(page, TITLES[CHARLIE])

    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1, "Discard wrote the draft"
    assert _shown_title(page) == TITLES[CHARLIE]


def test_a_late_replace_for_a_note_no_longer_shown_never_opens(
    page: Any, api_log: list[tuple[str, str]], held: _Held,
) -> None:
    """Regression (PR #149 review 2, R2-2): Back, Discard, and another note
    opened; the late Replace dialog for the OLD note then opened over it, and
    confirming it sent ``PUT /api/notes/<old id>`` with the NEW note's draft."""
    button = _replace_with_its_get_held(page, held, api_log)
    page.go_back()
    _wait_for_prompt(page)
    _confirm(page)
    _settle(page, TITLES[ALPHA])
    assert _shown_title(page) == TITLES[ALPHA], "setup"
    _draft(page, preview=False)  # the NEW note has a draft of its own

    _release_the_replace_get(page, held, button)
    _barrier(page)

    assert not _prompt_open(page), f"Replace for {BRAVO!r} opened over {ALPHA!r}"
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1


def test_a_late_replace_after_the_edit_was_undone_never_opens(
    page: Any, api_log: list[tuple[str, str]], held: _Held,
) -> None:
    """Typed back to the saved text during the GET: there is nothing to replace."""
    button = _replace_with_its_get_held(page, held, api_log)
    page.fill(".editor", SAVED_BODY)

    _release_the_replace_get(page, held, button)
    _barrier(page)

    assert not _prompt_open(page), "Replace asked with nothing unsaved"
    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1


def test_a_late_replace_never_takes_over_the_delete_dialog(
    page: Any, api_log: list[tuple[str, str]], held: _Held,
) -> None:
    """A Replace GET still out when Delete opened took over the Delete dialog."""
    button = _replace_with_its_get_held(page, held, api_log)
    page.click('.note-bar button:has-text("Delete")')
    _wait_for_dialog(page, DELETE_TITLE)
    assert _title(page) == DELETE_TITLE, "setup"

    _release_the_replace_get(page, held, button)
    assert _title(page) == DELETE_TITLE, "the late Replace took over the Delete dialog"
    _cancel(page)
    _barrier(page)

    assert _sent(api_log, "PUT", f"/api/notes/{BRAVO}") == 1
    assert _sent(api_log, "DELETE", f"/api/notes/{BRAVO}") == 0
    assert not _prompt_open(page)


def test_replace_never_writes_a_note_that_changed_under_its_dialog(
    page: Any, api_log: list[tuple[str, str]], held: _Held,
) -> None:
    """The PUT re-checks the note: a late openNote response (pre-existing,
    deferred) swapped the note under the open Replace dialog, and confirming
    it wrote the new note's text over the old one."""
    _open(page, ALPHA)
    held.armed.add(BRAVO)
    page.evaluate("async () => { const m = await import('/static/js/inspector.js'); "
                  "m.openNote('n-bravo'); }")
    _barrier(page)
    assert len(held.routes) == 1 and _shown_title(page) == TITLES[ALPHA], "setup"
    _draft(page, preview=False)
    page.click('.note-bar button:has-text("Save")')
    page.wait_for_selector(".conflict-action")
    page.click(".conflict-action")
    _wait_for_dialog(page, REPLACE_TITLE)
    assert _title(page) == REPLACE_TITLE, "setup"

    held.release()
    _settle(page, TITLES[BRAVO])
    assert _shown_title(page) == TITLES[BRAVO], "setup: the late openNote did not land"
    _confirm(page)
    _barrier(page)

    assert _sent(api_log, "PUT", f"/api/notes/{ALPHA}") == 1, "wrote BRAVO's text over ALPHA"
