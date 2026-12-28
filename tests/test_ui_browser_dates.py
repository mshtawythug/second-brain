"""U2-04 and U2-17 in the middle column: one-line dates and no id tooltips.

U2-04: the recent rail and the tag view printed ``display_date.isoformat()`` of a
``timestamptz`` verbatim (``2026-03-09`` then ``14:05:33.123456+00:00``). The
server half of PR-M makes ``_discovery_row`` date-only; the client half, pinned
here, renders every row's date through ``js/dates.js`` ``formatDay`` in a
``<time datetime="YYYY-MM-DD">``, so even a full timestamp with an offset shows
its day only. The stubs below deliberately serve full ISO timestamps with
offsets on BOTH the discovery and the search rows.

U2-17: no row's tooltip is its document id. A row carries a ``title`` only while
its one-line display title is truncated, and then it holds the full title.

Built like the other browser modules (real ``index.html``, ``css/``, ``js/``,
``tests/ui_static_server``, every ``/api/**`` call stubbed). Rostered in
``ci.yml``'s browser job. No Postgres, no Ollama.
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

LONG_TITLE = "Synthetic " + " ".join(["quarterly planning review"] * 12)

#: Years before this one, so the expected text carries the year whatever the clock says.
RECENT = [
    {"id": "d-recent-1", "title": "Synthetic Standup", "vault_path": "inbox/standup.md",
     "source_kind": "krisp", "date": "2024-03-09T14:05:33.123456+00:00"},
    {"id": "d-recent-2", "title": LONG_TITLE, "vault_path": "inbox/long.md",
     "source_kind": None, "date": "2025-11-30T23:59:59-08:00"},
    {"id": "d-recent-3", "title": "Synthetic Dateless", "vault_path": "inbox/none.md",
     "source_kind": "gmail", "date": None},
]
SEARCH = {
    "results": [
        {"id": "s-one", "title": "Synthetic Result", "snippet": "synthetic snippet",
         "tags": [], "source_kind": "slack", "date": "2024-07-04T08:15:00+02:00",
         "content_type": "note", "withheld": None},
        {"id": "s-two", "title": LONG_TITLE, "snippet": "synthetic snippet",
         "tags": [], "source_kind": "gmail", "date": "2025-01-02",
         "content_type": "note", "withheld": None},
    ],
    "total_documents": 2,
    "timing_ms": {"total": 4, "embed": 1, "sql": 3},
    "session_id": "s-synthetic",
}
TREE = {
    "count": 1, "name": "", "path": "", "empty_hint": "", "children": [],
    "note_count": 1, "vault_count": 1, "ingested_count": 0,
    "notes": [{"id": "d-recent-1", "title": "Synthetic Standup", "path": "inbox/standup.md",
               "draft": False, "tier": "vault", "date": "2024-03-09"}],
}
STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": []},
    "/api/tree": TREE,
    "/api/facets": {"sources": [{"value": "krisp", "count": 1}], "content_types": [],
                    "tags": []},
    "/api/recent": {"documents": RECENT},
    "/api/tags": {"tags": []},
    "/api/search": SEARCH,
}

#: Any time of day (``14:05``) or UTC offset (``+00:00``, ``-08:00``) or the ISO ``T``.
_TIME_TEXT = re.compile(r"\d{1,2}:\d{2}|[+-]\d{2}:?\d{2}\b|\d{4}-\d{2}-\d{2}T")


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
            pg = browser.new_page(viewport={"width": 1280, "height": 800})
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html")
            wait_for_boot(pg)
            pg.wait_for_selector("#discovery .disc-row")
            yield pg
        finally:
            browser.close()


def _search(page: Any) -> None:
    page.fill("#q", "synthetic")
    page.wait_for_selector("#results .result")


def _ledger_text(page: Any) -> str:
    return str(page.locator(".ledger").inner_text())


def test_recent_rows_show_one_line_days_not_timestamps(page: Any) -> None:
    stamps = page.eval_on_selector_all(
        "#discovery .disc-row .disc-meta",
        "els => els.map(e => [(e.querySelector('time') || {}).dateTime || null, e.innerText])",
    )
    assert stamps == [
        ["2024-03-09", "Mar 9, 2024"],
        ["2025-11-30", "Nov 30, 2025"],
        [None, "\N{EM DASH}"],
    ], stamps


def test_no_time_or_offset_anywhere_in_the_idle_column(page: Any) -> None:
    text = _ledger_text(page)
    assert "Synthetic Standup" in text, "the recent rail did not render"
    assert not _TIME_TEXT.search(text), _TIME_TEXT.search(text)


def test_no_time_or_offset_anywhere_in_the_search_rows(page: Any) -> None:
    _search(page)
    stamps = page.eval_on_selector_all(
        "#results .result .gutter time",
        "els => els.map(e => [e.dateTime, e.innerText])",
    )
    assert stamps == [["2024-07-04", "Jul 4, 2024"], ["2025-01-02", "Jan 2, 2025"]], stamps
    text = _ledger_text(page)
    assert not _TIME_TEXT.search(text), _TIME_TEXT.search(text)


def _row_titles(page: Any, row: str, text: str) -> list[list[Any]]:
    return list(page.eval_on_selector_all(
        row,
        f"""els => els.map(e => [
            e.getAttribute('href'), e.getAttribute('title'),
            e.querySelector('{text}').textContent])""",
    ))


def test_no_row_tooltip_is_an_id_and_only_a_cut_title_has_one(page: Any) -> None:
    for selector, text in (("#discovery .disc-row", ".disc-title"),):
        rows = _row_titles(page, selector, text)
        assert rows, selector
        for href, title, shown in rows:
            assert title is None or (title == shown and title not in href), (href, title)
        by_text = {shown: title for _, title, shown in rows}
        assert by_text["Synthetic Standup"] is None, "a short title has no tooltip"
        assert by_text[LONG_TITLE] == LONG_TITLE, "a truncated title carries the full title"

    _search(page)
    rows = _row_titles(page, "#results .result", ".result-title")
    by_text = {shown: title for _, title, shown in rows}
    assert by_text == {"Synthetic Result": None, LONG_TITLE: LONG_TITLE}, by_text


def test_a_resize_that_cuts_a_title_gives_it_the_tooltip(page: Any) -> None:
    _search(page)
    page.evaluate("document.getElementById('results').style.width = '6rem'")
    page.wait_for_function(
        """() => [...document.querySelectorAll('#results .result')]
                .every((row) => row.getAttribute('title'))"""
    )
    page.evaluate("document.getElementById('results').style.width = ''")
    page.wait_for_function(
        """() => [...document.querySelectorAll('#results .result')]
                .some((row) => row.getAttribute('title') === null)"""
    )
