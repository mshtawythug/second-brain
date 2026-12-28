"""Gate 3 "One icon set", rendered: the chrome draws inline SVG from ``js/icons.js``.

The static guard (``tests/test_ui_icons.py``) proves no listed glyph is in the
source. This proves the other half in the real page: index.html's static
placeholders are filled at boot, the tree twisty, the draft dot, the note bar,
the save state and the tag view's back button carry icons, an icon-only control
keeps its accessible name, and no listed glyph is visible as text anywhere.

Built like the other browser modules (real ``index.html``, ``css/``, ``js/``,
``tests/ui_static_server``, every ``/api/**`` call stubbed). Rostered in
``ci.yml``'s browser job. No Postgres, no Ollama.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.test_ui_icons import CHROME_GLYPHS
from tests.ui_boot import wait_for_boot
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

NOTE = {
    "id": "n-icons", "title": "A Synthetic Draft", "tier": "vault", "content_type": "note",
    "draft": True, "tags": [], "source_kind": "manual", "vault_path": "projects/icons.md",
    "ingested_at": None, "editable": True, "movable": True, "body": "x\n",
    "body_hash": "sha256:x",
    "html": '<p>See <a href="https://example.com/" data-brain-link-kind="external">out</a>.</p>',
}
#: Two folders. The page opens ``n-icons``, and the tree reveals the open note
#: (U2-10), so ``projects`` opens; ``archive`` stays collapsed for the closed twisty.
TREE = {
    "count": 2, "name": "", "path": "", "empty_hint": "", "note_count": 2,
    "vault_count": 2, "ingested_count": 0, "notes": [],
    "children": [{
        "name": "archive", "path": "archive", "count": 1, "note_count": 1,
        "vault_count": 1, "ingested_count": 0, "children": [],
        "notes": [{"id": "n-archived", "title": "A Synthetic Archive", "path": "archive/a.md",
                   "draft": False, "tier": "vault", "date": "2026-01-05"}],
    }, {
        "name": "projects", "path": "projects", "count": 1, "note_count": 1,
        "vault_count": 1, "ingested_count": 0, "children": [],
        "notes": [{"id": "n-icons", "title": "A Synthetic Draft", "path": "projects/icons.md",
                   "draft": True, "tier": "vault", "date": "2026-01-06"}],
    }],
}
STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": []},
    "/api/tree": TREE,
    "/api/facets": {"sources": [{"value": "manual", "count": 1}], "content_types": [],
                    "tags": []},
    "/api/recent": {"documents": []},
    "/api/tags": {"tags": [{"value": "synthetic-tag", "count": 1}]},
    "/api/tags/synthetic-tag": {"tag": "synthetic-tag", "documents": []},
    "/api/notes/n-icons": NOTE,
}


@pytest.fixture(scope="module")
def static_origin() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture
def page(static_origin: str) -> Iterator[Any]:
    sync_api = pytest.importorskip("playwright.sync_api")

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
            # 1600px: the vault tree is a column from 1600 (U2-12); below it, a closed drawer.
            pg = browser.new_page(viewport={"width": 1600, "height": 900})
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html?id=n-icons")
            wait_for_boot(pg)
            pg.wait_for_selector("#inspector .note-body")
            yield pg
        finally:
            browser.close()


def _drawn(page: Any, selector: str) -> list[list[Any]]:
    """``[data-icon, child count, aria-hidden]`` for every svg matching ``selector``."""
    return list(page.eval_on_selector_all(
        selector,
        "els => els.map(e => [e.getAttribute('data-icon'), e.childElementCount,"
        " e.getAttribute('aria-hidden')])",
    ))


def test_static_chrome_placeholders_are_filled_at_boot(page: Any) -> None:
    drawn = {row[0]: row for row in _drawn(page, "svg[data-icon]")}
    for name in ("menu", "moon", "search", "chevron-left", "chevron-right"):
        assert name in drawn, f"no {name} icon in the page"
        assert drawn[name][1] > 0, f"the {name} placeholder was never filled"
    assert all(row[1] > 0 for row in drawn.values()), drawn


def test_icon_only_controls_keep_an_accessible_name(page: Any) -> None:
    for control in ("#rail-toggle", "#theme-toggle"):
        name = page.eval_on_selector(control, "e => e.getAttribute('aria-label')")
        assert name, f"{control} lost its accessible name"
        assert page.eval_on_selector(
            control, "e => e.querySelector('svg[aria-hidden=\"true\"]') !== null"
        ), f"{control}'s icon is not decorative"


def test_the_tree_and_the_note_bar_draw_icons(page: Any) -> None:
    folder = page.locator('[role="treeitem"][aria-expanded="false"]').first
    assert folder.locator("svg.twisty").get_attribute("data-icon") == "chevron-right"
    folder.click()
    page.wait_for_selector('[role="treeitem"][aria-expanded="true"] svg.twisty')
    opened = page.locator('[role="treeitem"][aria-expanded="true"] svg.twisty')
    assert opened.evaluate_all("els => els.map(e => e.dataset.icon)") == ["chevron-down"] * 2

    dot = page.locator("svg.dot-draft").first
    assert dot.get_attribute("data-icon") == "circle-dot"
    assert dot.get_attribute("role") == "img" and dot.get_attribute("aria-label") == "Draft"

    # PR-R: the read-mode bar no longer carries the save state's circle-check
    # (U2-26: edit mode only) or the Draft button's circle-dot (U2-11: a switch).
    bar = [row[0] for row in _drawn(page, ".note-bar svg")]
    for name in ("folder-input", "trash-2"):
        assert name in bar, f"the note bar has no {name}: {bar}"
    out = page.locator('.note-body a[data-brain-link-kind="external"] svg.link-out')
    assert out.get_attribute("data-icon") == "arrow-up-right"
    assert out.get_attribute("aria-hidden") == "true"


def test_the_tag_view_back_button_draws_an_icon(page: Any) -> None:
    page.click('.disc-tag[data-tag="synthetic-tag"]')
    page.wait_for_selector(".disc-back")
    assert page.locator(".disc-back svg").get_attribute("data-icon") == "arrow-left"
    assert page.locator(".disc-back").inner_text().strip() == "All tags"


def test_no_listed_glyph_is_visible_as_text(page: Any) -> None:
    text = page.evaluate("document.body.innerText")
    found = sorted({ch for ch in text if ch in CHROME_GLYPHS})
    assert not found, f"chrome glyphs still rendered as text: {found}"
