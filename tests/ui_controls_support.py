"""Hermetic page loads for the PR-M control tests (picker, switches, native-control sweep).

The real ``index.html``, ``css/`` and ``js/`` off disk (``serve_static_tree``),
every ``/api/**`` call answered from :data:`STUBS`, and every request recorded so
a test can read what the page asked for (the URL round-trip of a filter). Used by
``tests/test_ui_browser_picker.py`` and ``tests/test_ui_browser_controls.py``.
Synthetic data only. No Postgres, no Ollama.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from tests.ui_ask_harness import ALL_MODES
from tests.ui_ask_harness import ENABLED as ASK_CONFIG
from tests.ui_boot import wait_for_boot
from tests.ui_ingest_harness import ENABLED_CONFIG as INGEST_CONFIG
from tests.ui_ingest_harness import INBOX_LISTING

#: Ten tags, so the Tag picker is long enough to carry its filter field.
TAGS = [{"value": f"synthetic-{word}", "count": n} for n, word in enumerate(
    ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel",
     "india", "juliet"], start=1)]
FACETS: dict[str, Any] = {
    "sources": [{"value": "manual", "count": 3}, {"value": "krisp", "count": 2},
                {"value": "slack", "count": 1}],
    "content_types": [{"value": "note", "count": 4}, {"value": "transcript", "count": 2}],
    "tags": TAGS,
}
TASK_NOTE_ID = "n-tasks"
TASK_NOTE: dict[str, Any] = {
    "id": TASK_NOTE_ID, "title": "A Synthetic Task Note", "tier": "vault",
    "content_type": "note", "draft": False, "tags": [], "source_kind": "manual",
    "vault_path": "synthetic/tasks.md", "ingested_at": None, "editable": True,
    "movable": True, "body": "- [ ] one\n- [x] two\n", "body_hash": "sha256:t",
    "html": ('<ul class="contains-task-list">'
             '<li class="task-list-item"><input class="task-list-item-checkbox" '
             'disabled="disabled" type="checkbox"> one</li>'
             '<li class="task-list-item"><input class="task-list-item-checkbox" '
             'checked="checked" disabled="disabled" type="checkbox"> two</li></ul>'),
}
STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": [],
                    "ingest_enabled": True, "serve_confidential_bodies": True,
                    "serve_confidential_titles": False},
    "/api/tree": {"count": 1, "name": "", "path": "", "empty_hint": "none",
                  "vault_count": 1, "ingested_count": 0, "children": [],
                  "notes": [{"id": TASK_NOTE_ID, "title": "A Synthetic Task Note",
                             "path": "synthetic/tasks.md", "tier": "vault",
                             "draft": False, "date": "2026-01-06"}]},
    "/api/facets": FACETS,
    "/api/search": {"results": [], "total_documents": 0,
                    "timing_ms": {"total": 1, "embed": 0, "sql": 1},
                    "session_id": "s-synthetic"},
    "/api/recent": {"documents": [], "count": 0},
    # The tag index carries the facets' tags: since PR-P the idle Tag picker
    # takes its counts from /api/tags (the same numbers as Top tags).
    "/api/tags": {"tags": FACETS["tags"], "count": len(FACETS["tags"])},
    "/api/ingest/config": INGEST_CONFIG,
    "/api/ingest/inbox": INBOX_LISTING,
    "/api/ask/config": {**ASK_CONFIG, "modes": ALL_MODES, "graph_modes_reason": None},
    "/api/jobs": {"jobs": []},
    f"/api/notes/{TASK_NOTE_ID}": TASK_NOTE,
}


@dataclass
class Loaded:
    """A booted page and the API requests it made, as ``(path, query)`` pairs."""

    page: Any
    requests: list[tuple[str, dict[str, list[str]]]] = field(default_factory=list)

    def searches(self) -> list[dict[str, list[str]]]:
        """The query of every ``/api/search`` request, in order."""
        return [query for path, query in self.requests if path == "/api/search"]


@pytest.fixture(scope="module", name="browser")
def browser_fixture() -> Iterator[Any]:
    """One Chromium per module."""
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


def load(browser: Any, origin: str, *, width: int = 1440, height: int = 900,
         query: str = "", scheme: str = "light", has_touch: bool = False) -> Loaded:
    """Boot ``index.html`` at ``width`` with every API stubbed; fail on a page error."""
    context = browser.new_context(viewport={"width": width, "height": height},
                                  color_scheme=scheme, has_touch=has_touch)
    page = context.new_page()
    loaded = Loaded(page)
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(route: Any) -> None:
        url = urlparse(route.request.url)
        loaded.requests.append((url.path, parse_qs(url.query)))
        body = STUBS.get(url.path)
        route.fulfill(status=200 if body is not None else 404,
                      body=json.dumps(body if body is not None else {}),
                      content_type="application/json")

    page.route("**/api/**", route)
    page.goto(f"{origin}/static/index.html{query}")
    wait_for_boot(page)
    assert not errors, errors
    page.on("pageerror", lambda exc: pytest.fail(f"page error: {exc}"))
    return loaded


def show_tab(page: Any, name: str) -> None:
    """Click a top tab and wait for its form to be enabled (Ingest, Agent)."""
    page.click(f'.tab[data-tab="{name}"]')
    if name == "ingest":
        page.wait_for_selector("#ingest-fieldset:not([disabled])")
    elif name == "agent":
        page.wait_for_selector("#agent-fieldset:not([disabled])")
