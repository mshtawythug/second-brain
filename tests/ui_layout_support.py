"""Shared harness for the layout-shell browser suites (PR-N: U2-12, U2-19, U2-21, U2-22).

Imported by ``tests/test_ui_browser_layout.py`` (the grid, the rail cards, overflow)
and ``tests/test_ui_browser_shell.py`` (the pane toggles, the drawers, the narrow
top bar, the new-note dialog). One stub router serving a note whose rail has all
four cards — Graph view, Table of contents, Related, Linked from — reusing the
rail harness's payloads (``tests/ui_graph_harness.py``), so these suites and the rail suites
agree on the data.

**Deliberately not a ``test_*`` module and deliberately unmarked**, like
``tests/ui_graph_harness.py``: it holds no tests, so pytest never collects it, and
every module that imports it applies ``pytestmark = pytest.mark.browser`` itself.

Everything runs against the real ``index.html``, ``css/`` and ``js/`` off disk with
every API call stubbed at the network layer. Every id, title and snippet is
synthetic.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_graph_harness import (
    LINKS_PAYLOAD,
    NOTE_PAYLOAD,
    ROOT_ID,
    ROOT_TITLE,
    TREE,
    VAULT_PATH,
    graph_payload,
    related_payload,
)
from tests.ui_static_server import serve_static_tree

#: Spec §0.3 gate 1.
GATE_1_WIDTHS = (320, 375, 768, 1024, 1280, 1440, 1920, 2560)
HEIGHT = 900

#: The rail's cards, top to bottom, by block class and heading (U2-12, U2-06).
RAIL_CARDS = (
    ("local-graph", "Graph view"),
    ("marginalia", "Table of contents"),
    ("related-rail", "Related"),
    ("backlinks-rail", "Linked from"),
)

#: A second note in the ledger's results, so a note can be opened FROM the results.
RESULT_ID = "aaaaaaaa-0000-4000-8000-0000000000f1"

_SEARCH = {
    "results": [{"id": RESULT_ID, "title": "Synthetic Result Note", "snippet": "a snippet",
                 "tags": [], "source_kind": "manual", "date": "2026-01-06",
                 "withheld": None}],
    "total_documents": 2, "timing_ms": {"total": 1, "embed": 0, "sql": 1},
    "session_id": "s-synthetic",
}

_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": [],
                    "serve_confidential_bodies": True, "serve_confidential_titles": False},
    "/api/tree": TREE,
    "/api/facets": {"sources": [{"value": "manual", "count": 2}],
                    "content_types": [{"value": "note", "count": 2}],
                    "tags": [{"value": "synthetic", "count": 2}]},
    "/api/search": _SEARCH,
}

#: Read-only health, for the narrow top bar's badge.
READ_ONLY_HEALTH = {**_STUBS["/api/health"], "read_only": True}


@dataclass
class Knobs:
    """Per-page stub overrides."""

    health: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)
    #: Extra answers keyed "METHOD /path" (writes, jobs), checked before the stubs.
    routes: dict[str, Any] = field(default_factory=dict)


def _route(knobs: Knobs, route: Any) -> None:
    path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
    path = path.split("?")[0]

    def ok(body: Any) -> None:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    extra = knobs.routes.get(f"{route.request.method} {path}")
    if extra is not None:
        ok(extra)
        return

    supplementary = re.fullmatch(r"/api/notes/([^/]+)/(graph|links|related)", path)
    if supplementary is not None:
        note_id, kind = supplementary.groups()
        if kind == "graph":
            ok(graph_payload(root_id=note_id))
        elif kind == "links":
            ok({**LINKS_PAYLOAD, "id": note_id})
        else:
            ok(related_payload(note_id=note_id))
        return
    match = re.fullmatch(r"/api/notes/([^/]+)", path)
    if match is not None:
        note_id = match.group(1)
        title = ROOT_TITLE if note_id == ROOT_ID else "Synthetic Result Note"
        ok({**NOTE_PAYLOAD, "id": note_id, "title": title, "vault_path": VAULT_PATH})
        return
    if path == "/api/health" and knobs.health is not None:
        ok(knobs.health)
        return
    body = _STUBS.get(path)
    if body is None:
        route.fulfill(status=404, body="{}", content_type="application/json")
        return
    ok(body)


@pytest.fixture(scope="module", name="origin")
def _origin_fixture() -> Iterator[str]:
    with serve_static_tree() as served:
        yield served


@pytest.fixture(scope="module", name="browser")
def _browser_fixture() -> Iterator[Any]:
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )
    with sync_api.sync_playwright() as p:
        launched = p.chromium.launch()
        try:
            yield launched
        finally:
            launched.close()


def boot(browser: Any, origin: str, width: int, *, query: str = "",
         scheme: str = "light", has_touch: bool = False,
         knobs: Knobs | None = None, height: int = HEIGHT) -> Any:
    """A fresh context (fresh localStorage) booted at ``width``; reduced motion."""
    knobs = knobs or Knobs()
    context = browser.new_context(
        viewport={"width": width, "height": height}, color_scheme=scheme,
        has_touch=has_touch, reduced_motion="reduce",
    )
    page = context.new_page()
    page.on("pageerror", lambda exc: knobs.errors.append(str(exc)))
    page.route("**/api/**", lambda route: _route(knobs, route))
    page.goto(f"{origin}/static/index.html{query}")
    wait_for_boot(page)
    page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", scheme)
    return page


def open_root(page: Any) -> None:
    """Open the root note through the real inspector and wait for all four cards."""
    page.evaluate(
        "async (id) => { const m = await import('/static/js/inspector.js'); "
        "await m.openNote(id); }",
        ROOT_ID,
    )
    page.wait_for_selector("#inspector .note-body")
    for block, _ in RAIL_CARDS:
        page.wait_for_selector(f"#note-aside > .{block}", state="attached", timeout=8000)
    settle(page)


def settle(page: Any) -> None:
    """Two animation frames: layout, observers and any re-render have run."""
    page.evaluate(
        "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")


#: The four panes as [id, shown, left, right, width] — "shown" is rendered,
#: not visibility-hidden, and inside the viewport horizontally.
PANES_JS = """() => {
  const ids = ['vault-rail', 'ledger-pane', 'inspector', 'note-aside'];
  return ids.map((id) => {
    const el = id === 'ledger-pane' ? document.querySelector('.ledger')
                                    : document.getElementById(id);
    const r = el.getBoundingClientRect();
    const shown = el.checkVisibility({visibilityProperty: true}) && r.width > 0
      && r.right > 0.5 && r.left < innerWidth - 0.5;
    return [id, shown, r.left, r.right, r.width];
  });
}"""


def shown_panes(page: Any) -> list[tuple[str, float, float, float]]:
    """``(id, left, right, width)`` of every pane showing, left to right."""
    rows = [(i, left, right, w) for i, shown, left, right, w in page.evaluate(PANES_JS)
            if shown]
    return sorted(rows, key=lambda row: row[1])


def rem(page: Any) -> float:
    return float(page.evaluate(
        "() => parseFloat(getComputedStyle(document.documentElement).fontSize)"))
