"""On a read-only server, no note ever counts as an unsaved draft (PR #148 round 5).

A read-only note payload omits ``body`` (T8), so ``hasUnsavedDraft()`` in
``store.js`` compares the draft that ``openNote`` seeded (``note.body ?? ""``)
against ``note.body ?? ""``. Without the ``?? ""`` on both sides every read-only
note would read as dirty: leaving one would raise the discard prompt, and the
token notice would offer a copy box of nothing. These tests pin both sides.

Not in ``tests/test_ui_browser_api.py``, which is at the 800-line ceiling.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from brain.ui.app import static_dir

pytestmark = pytest.mark.browser


def _note(note_id: str, title: str) -> dict[str, Any]:
    """A read-only note payload: ``body`` is OMITTED, as T8 sends it."""
    return {
        "id": note_id, "title": title, "tier": "vault", "content_type": "note",
        "draft": False, "tags": [], "source_kind": "vault",
        "vault_path": f"{note_id}.md", "ingested_at": None,
        "editable": False, "movable": False, "body_hash": "sha256:x",
        "html": f"<p>{title}</p>",
    }


_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": True, "notices": []},
    "/api/tree": {"count": 2, "name": "", "path": "", "empty_hint": "none", "children": [],
                  "notes": [{"id": "n-one", "title": "Synthetic One", "path": "n-one.md",
                             "draft": False, "tier": "vault", "date": "2026-01-06"},
                            {"id": "n-two", "title": "Synthetic Two", "path": "n-two.md",
                             "draft": False, "tier": "vault", "date": "2026-01-05"}]},
    "/api/facets": {"sources": [], "content_types": [], "tags": []},
    "/api/notes/n-one": _note("n-one", "Synthetic One"),
    "/api/notes/n-two": _note("n-two", "Synthetic Two"),
}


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
def read_only_page(static_origin: str) -> Iterator[tuple[Any, dict[str, bool]]]:
    """A booted read-only app; set ``refuse["on"]`` to make every call a 403
    ``invalid_token`` (a restarted server)."""
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )
    refuse = {"on": False}

    def route_api(route: Any) -> None:
        if refuse["on"]:
            envelope = {"error": {"code": "invalid_token", "message": "refused"}}
            route.fulfill(status=403, body=json.dumps(envelope),
                          content_type="application/json")
            return
        path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
        body = _STUBS.get(path.split("?")[0])
        route.fulfill(status=200 if body else 404,
                      body=json.dumps(body) if body else "{}",
                      content_type="application/json")

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page()
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html")
            pg.wait_for_selector('[role="treeitem"]', timeout=8000)
            yield pg, refuse
        finally:
            browser.close()


def _open(page: Any, title: str) -> None:
    page.locator('[role="treeitem"]', has_text=title).first.click()
    page.wait_for_function(
        "(t) => document.querySelector('.note-title')?.textContent === t",
        arg=title, timeout=5000,
    )


def test_leaving_a_read_only_note_raises_no_discard_prompt(
    read_only_page: tuple[Any, dict[str, bool]],
) -> None:
    page, _refuse = read_only_page
    _open(page, "Synthetic One")

    _open(page, "Synthetic Two")   # would wait on the prompt if it were raised

    assert page.evaluate("() => document.querySelectorAll('dialog[open]').length") == 0


def test_the_token_notice_offers_no_copy_box_on_a_read_only_note(
    read_only_page: tuple[Any, dict[str, bool]],
) -> None:
    page, refuse = read_only_page
    _open(page, "Synthetic One")

    refuse["on"] = True
    page.evaluate(
        """async () => {
            const mod = await import("/static/js/api.js");
            try { await mod.api("/api/health"); } catch (error) { /* expected */ }
        }"""
    )
    page.wait_for_selector("#token-notice")

    assert page.evaluate("() => document.querySelectorAll('#token-notice textarea').length") == 0
    assert page.evaluate("() => document.querySelector('.token-notice-unsaved')") is None
