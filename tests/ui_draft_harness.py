"""Shared harness for the draft-safety browser suites (UI-13).

Imported by ``tests/test_ui_browser_draft_history.py`` (Back and Forward with an
unsaved draft) and ``tests/test_ui_browser_draft_replace.py`` ("Replace on disk"
in flight). One copy of the routing, the fixtures and the helpers.

Deliberately not a ``test_*`` module and unmarked, like
``tests/ui_graph_harness.py``: pytest never collects it, and each importing
module applies ``pytestmark = pytest.mark.browser`` itself. The fixtures are
registered by importing them (``# noqa: F401``).

The page is the real ``index.html`` and ``js/`` off disk with every API call
routed; ``/api/notes/<id>`` answers from the id in the request, so a test cannot
pass on a fixed payload. Every routed request is logged in ``api_log``, and
``_barrier`` makes "no request was sent" a count rather than a sleep. ``held``
holds a note's next GET until the test releases it. Synthetic data only.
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

import pytest

from brain.ui.app import static_dir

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
    # One source bucket, so a filled dropdown says boot() got past its facets.
    "/api/facets": {"sources": [{"value": "manual", "count": 1}],
                    "content_types": [], "tags": []},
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


@pytest.fixture(scope="module", name="static_origin")
def _static_origin_fixture() -> Iterator[str]:
    handler = partial(SimpleHTTPRequestHandler, directory=str(static_dir().parent))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(name="api_log")
def _api_log_fixture() -> list[tuple[str, str]]:
    """Every routed API request as ``(method, path)``, in the order the route saw it."""
    return []


@pytest.fixture(name="put_log")
def _put_log_fixture() -> list[tuple[str, Any]]:
    """Every note ``PUT`` as ``(path, json body)``: what was written, and where."""
    return []


_STALE = json.dumps({"error": {"code": "stale_write", "message": "synthetic conflict"}})
FAILED_MESSAGE = "synthetic server failure"
_FAILED = json.dumps({"error": {"code": "internal", "message": FAILED_MESSAGE}})


class _Held:
    """Note requests held at the route until the test releases them, in order.

    Arm with ``(method, note id)``; the next such request is held. A released
    GET answers the note, a released PUT answers 409 like an unheld one.
    ``release(fail=True)`` answers 500 with ``FAILED_MESSAGE`` instead.
    """

    def __init__(self) -> None:
        self.armed: set[tuple[str, str]] = set()
        self.routes: list[tuple[Any, str, str]] = []

    def release(self, *, fail: bool = False) -> None:
        route, method, note_id = self.routes.pop(0)
        if fail:
            route.fulfill(status=500, content_type="application/json", body=_FAILED)
            return
        if method == "PUT":
            route.fulfill(status=409, content_type="application/json", body=_STALE)
            return
        route.fulfill(status=200, body=json.dumps(_note(note_id)),
                      content_type="application/json")


@pytest.fixture(name="held")
def _held_fixture() -> _Held:
    return _Held()


@pytest.fixture(name="page")
def _page_fixture(
    static_origin: str, api_log: list[tuple[str, str]],
    put_log: list[tuple[str, Any]], held: _Held,
) -> Iterator[Any]:
    """A booted app, every API call routed; uncaught errors fail the test.

    A note ``PUT`` always answers 409 ``stale_write``, so a Save raises the
    "Replace on disk" exit; a ``DELETE`` answers 200. Both are logged, which is
    what the stale-action tests count. A request armed in ``held`` waits for
    ``held.release()``.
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
        if note and (method, note.group("id")) in held.armed:
            held.armed.discard((method, note.group("id")))
            held.routes.append((route, method, note.group("id")))
            return
        if note and method == "PUT":
            route.fulfill(status=409, content_type="application/json", body=_STALE)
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
            # #inspector is static markup, so it says nothing about boot().
            # boot() ends with loadTree and loadFacets, then reopens the URL's
            # note; a test's openNote before that raced it (subscribers not yet
            # wired, or a second open of the same note). Both loaded, in a
            # later task than their dispatches, means boot() has finished
            # (the stub tree's empty hint is "none").
            pg.wait_for_function(
                "() => [...document.querySelectorAll('p.empty')]"
                ".some((p) => p.textContent === 'none')"
                " && document.getElementById('f-source').options.length > 1",
                timeout=30000,
            )
            yield pg
            assert errors == [], f"uncaught page errors: {errors}"
        finally:
            browser.close()


def _shown_title(page: Any) -> str | None:
    title: str | None = page.evaluate(
        "() => document.querySelector('.note-title')?.textContent ?? null"
    )
    return title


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
    body: str = page.evaluate(
        "async () => (await import('/static/js/store.js')).state.draftBody"
    )
    return body


def _url_id(page: Any) -> str | None:
    """The address bar's ``id``, read in the page (``page.url`` can trail a
    ``replaceState``)."""
    result: str | None = page.evaluate(
        "() => new URLSearchParams(location.search).get('id')"
    )
    return result


def _prompt_open(page: Any) -> bool:
    is_open: bool = page.evaluate("() => document.getElementById('confirm-dialog').open")
    return is_open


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


def _back(page: Any) -> None:
    """Back, returning after the page's ``popstate``: the app's handler, added
    earlier, has run its synchronous part (a held Back's URL restore) by then."""
    page.evaluate("() => { window.__popped = new Promise((resolve) => "
                  "addEventListener('popstate', () => resolve(true), { once: true })); }")
    page.go_back()
    page.evaluate("() => window.__popped")


def _title(page: Any) -> str | None:
    title: str | None = page.locator("#confirm-title").text_content()
    return title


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

