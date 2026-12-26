"""Hermetic page loads for the PR-P middle-column browser tests.

The real ``index.html``, ``css/`` and ``js/`` off disk, with every ``/api/**``
call answered from a per-test stub table (``ui_controls_support.STUBS`` plus the
test's overrides), every request recorded, and ``/api/search`` answerable by a
callable so a test can shape the response to the query. A search route can also
be HELD (not answered) so the loading state can be seen. Synthetic data only.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_controls_support import STUBS

SearchFn = Callable[[dict[str, list[str]]], tuple[int, dict[str, Any]]]


@dataclass
class Page:
    """A booted page, the API requests it made, and any held search routes."""

    page: Any
    requests: list[tuple[str, dict[str, list[str]]]] = field(default_factory=list)
    held: list[Any] = field(default_factory=list)

    def searches(self) -> list[dict[str, list[str]]]:
        return [query for path, query in self.requests if path == "/api/search"]

    def wait_held(self, path: str, timeout_ms: int = 5000) -> Any:
        """The held route for ``path`` once the page has asked for it.

        For a request made at boot, which ``page.expect_request`` cannot wrap
        (``boot`` has already navigated), and for taking a held route out of
        ``held`` by path. Playwright's sync API delivers route callbacks only
        while it is being called, so this yields to it in short steps until the
        route is there; it waits on the route arriving, not for a fixed time.
        """
        step = 20
        for _ in range(timeout_ms // step):
            for route in self.held:
                if urlparse(route.request.url).path == path:
                    self.held.remove(route)
                    return route
            self.page.wait_for_timeout(step)
        raise AssertionError(f"{path} was never requested")

    def url_params(self) -> dict[str, str]:
        return dict(self.page.evaluate(
            "() => Object.fromEntries(new URLSearchParams(location.search))"))


def search_payload(results: list[dict[str, Any]], *, facets: Any = None,
                   total: int | None = None) -> dict[str, Any]:
    """A ``/api/search`` answer in the route's U2-24 shape."""
    return {
        "session_id": "s-synthetic", "query": "q", "offset": 0, "limit": 25,
        "returned": len(results),
        "total_documents": len(results) if total is None else total,
        "fts_count": len(results), "results_tokens": None, "embed_cached": False,
        "fts_only": False, "facets": facets,
        "ranking": {"status": "exhausted", "ranked_documents": len(results),
                    "max_ranked_documents": 100},
        "fallback": None, "fallback_code": None, "results": results,
    }


def result_row(n: int, **extra: Any) -> dict[str, Any]:
    row = {"id": f"r-{n:03d}", "title": f"Synthetic result {n}", "source_kind": "manual",
           "date": "2026-03-01", "snippet": "a plain synthetic snippet", "score": 0.5,
           "content_type": "note", "tags": [], "vault_path": f"notes/r-{n:03d}.md"}
    row.update(extra)
    return row


def boot(browser: Any, origin: str, *, stubs: dict[str, Any] | None = None,
         search: SearchFn | None = None, hold_search: bool = False,
         hold: frozenset[str] = frozenset(), wait_boot: bool = True,
         width: int = 1440, height: int = 900, query: str = "",
         scheme: str = "light", has_touch: bool = False) -> Page:
    """Boot ``index.html`` with the stubs; fail on any page error.

    ``hold`` names API paths left unanswered (in ``Page.held``) so a loading
    state can be seen. Holding a path the boot WAITS for (the tree, the facets)
    needs ``wait_boot=False``; a request made after boot, like the note a
    ``?id=`` URL opens, does not (``Page.wait_held``).
    """
    table = {**STUBS, **(stubs or {})}
    context = browser.new_context(viewport={"width": width, "height": height},
                                  color_scheme=scheme, has_touch=has_touch)
    page = context.new_page()
    loaded = Page(page)
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def route(route: Any) -> None:
        url = urlparse(route.request.url)
        params = parse_qs(url.query)
        loaded.requests.append((url.path, params))
        if (url.path == "/api/search" and hold_search) or url.path in hold:
            loaded.held.append(route)
            return
        if url.path == "/api/search" and search is not None:
            status, body = search(params)
        else:
            body = table.get(url.path)
            status = 200 if body is not None else 404
        route.fulfill(status=status, body=json.dumps(body if body is not None else {}),
                      content_type="application/json")

    page.route("**/api/**", route)
    page.goto(f"{origin}/static/index.html{query}")
    if wait_boot:
        wait_for_boot(page)
    assert not errors, errors
    page.on("pageerror", lambda exc: pytest.fail(f"page error: {exc}"))
    return loaded


def type_query(page: Any, text: str) -> None:
    """Type a search and wait for the ledger to leave its loading state."""
    page.fill("#q", text)
    page.wait_for_function(
        "() => document.getElementById('meta').textContent !== 'Searching…'"
        " && document.getElementById('discovery').hidden", timeout=5000)
