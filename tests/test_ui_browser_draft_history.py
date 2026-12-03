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
def page(static_origin: str) -> Iterator[Any]:
    """A booted app, every API call routed; uncaught errors fail the test."""
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )

    def route_api(route: Any) -> None:
        path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
        path = path.split("?")[0]
        note = re.fullmatch(r"/api/notes/(?P<id>[^/]+)", path)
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
    values = parse_qs(urlparse(page.url).query).get("id")
    return values[0] if values else None


def _prompt_open(page: Any) -> bool:
    return page.evaluate("() => document.getElementById('confirm-dialog').open")


def _wait_for_prompt(page: Any) -> None:
    with contextlib.suppress(Exception):
        page.wait_for_selector("#confirm-dialog[open]", timeout=4000)
    assert _prompt_open(page), "Back discarded the unsaved draft without asking"
    assert page.locator("#confirm-title").text_content() == DISCARD_TITLE


def _cancel(page: Any) -> None:
    page.click('#confirm-dialog button[value="cancel"]')


def _confirm(page: Any) -> None:
    page.click("#confirm-ok")


@pytest.mark.parametrize("preview", [False, True], ids=["edit", "preview"])
def test_back_from_a_draft_asks_and_cancel_keeps_the_draft_and_its_url(
    page: Any, preview: bool,
) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    _draft(page, preview=preview)

    page.go_back()
    _wait_for_prompt(page)
    _cancel(page)
    page.wait_for_function("() => !document.getElementById('confirm-dialog').open")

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


def test_forward_from_a_draft_asks_and_cancel_restores_the_url(page: Any) -> None:
    _open(page, ALPHA)
    _open(page, BRAVO)
    page.go_back()
    _settle(page, TITLES[ALPHA])
    _draft(page, preview=False)

    page.go_forward()
    _wait_for_prompt(page)
    _cancel(page)
    page.wait_for_function("() => !document.getElementById('confirm-dialog').open")

    assert _shown_title(page) == TITLES[ALPHA]
    assert _draft_body(page) == DRAFT
    assert _url_id(page) == ALPHA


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


def test_back_that_keeps_the_same_note_keeps_the_draft_without_a_prompt(page: Any) -> None:
    _open(page, ALPHA)
    _draft(page, preview=False)
    # A filter change pushes a history entry that keeps the same note.
    page.evaluate(
        "async () => { const s = await import('/static/js/store.js'); "
        "s.state.filters.source = 'manual'; s.syncUrl(); }"
    )
    assert parse_qs(urlparse(page.url).query).get("source") == ["manual"], "setup"

    page.go_back()
    page.wait_for_function("() => !location.search.includes('source=')")
    page.wait_for_timeout(200)  # bounded absence check: no prompt has an event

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
