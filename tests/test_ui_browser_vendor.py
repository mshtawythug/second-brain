"""Nothing under ``/static/vendor/`` loads at boot (U2-02, spec §2.9).

The layout engine is about 35 KB and only the Graph tab and a note's rail graph need
it, so it must arrive through a dynamic import when one of those is first shown.
The icon module is the one exception the spec allows: it is small and the chrome
draws with it. This drives the real page to the landing state and to an open note,
both with every ``/api/**`` call stubbed, and lists every vendor request made.

Built like the other browser modules (real ``index.html``, real ``css/`` and ``js/``,
``tests/ui_static_server``). Rostered in ``ci.yml``'s ``browser`` job, which
``tests/test_ci_workflow.py`` checks. No Postgres, no Ollama.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

#: Vendor modules allowed at boot: the icon data the chrome draws with.
BOOT_ALLOWED = {"/static/vendor/lucide-icons.js"}

NOTE = {
    "id": "n-vendor", "title": "A Synthetic Note", "tier": "vault", "content_type": "note",
    "draft": False, "tags": [], "source_kind": "manual", "vault_path": "vendor.md",
    "ingested_at": None, "editable": True, "movable": True, "body": "x\n",
    "body_hash": "sha256:x", "html": "<p>Synthetic body.</p>",
}
TREE = {
    "count": 1, "name": "", "path": "", "empty_hint": "", "children": [],
    "note_count": 1, "vault_count": 1, "ingested_count": 0,
    "notes": [{"id": "n-vendor", "title": "A Synthetic Note", "path": "vendor.md",
               "draft": False, "tier": "vault", "date": "2026-01-06"}],
}
STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": []},
    "/api/tree": TREE,
    # ui_boot.wait_for_boot needs one source bucket to see the filter fill.
    "/api/facets": {"sources": [{"value": "manual", "count": 1}], "content_types": [],
                    "tags": []},
    "/api/notes/n-vendor": NOTE,
}


@pytest.fixture(scope="module")
def static_origin() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture
def browser_page(static_origin: str) -> Iterator[tuple[Any, list[str]]]:
    """A fresh page recording every request path, with ``/api/**`` stubbed."""
    sync_api = pytest.importorskip("playwright.sync_api")
    requested: list[str] = []

    def route_api(route: Any) -> None:
        path = "/" + route.request.url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
        body = STUBS.get(path)
        if body is None:
            route.fulfill(status=404, body="{}", content_type="application/json")
            return
        route.fulfill(status=200, body=json.dumps(body), content_type="application/json")

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.on("request", lambda request: requested.append(
                "/" + request.url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
            ))
            page.route("**/api/**", route_api)
            yield page, requested
        finally:
            browser.close()


def _vendor(requested: list[str]) -> set[str]:
    return {path for path in requested if path.startswith("/static/vendor/")}


def test_boot_loads_no_vendored_engine(
    browser_page: tuple[Any, list[str]], static_origin: str
) -> None:
    page, requested = browser_page
    page.goto(f"{static_origin}/static/index.html")
    wait_for_boot(page)
    page.wait_for_load_state("networkidle")
    assert any(re.fullmatch(r"/static/js/main\.js", path) for path in requested), (
        "the recorder saw no module load, so an empty vendor list proves nothing"
    )
    assert _vendor(requested) <= BOOT_ALLOWED, sorted(_vendor(requested))


def test_opening_a_note_loads_no_vendored_engine(
    browser_page: tuple[Any, list[str]], static_origin: str
) -> None:
    page, requested = browser_page
    page.goto(f"{static_origin}/static/index.html?id=n-vendor")
    wait_for_boot(page)
    page.wait_for_selector("text=Synthetic body.")
    page.wait_for_load_state("networkidle")
    assert "/api/notes/n-vendor" in requested
    assert _vendor(requested) <= BOOT_ALLOWED, sorted(_vendor(requested))
