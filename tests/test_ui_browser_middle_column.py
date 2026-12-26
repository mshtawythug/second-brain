"""PR-P, the middle column, EXECUTED in a real browser (U2-08, U2-09, U2-14, U2-16,
U2-18, U2-31, and the folder view).

Hermetic: the real ``static/`` tree, every ``/api/**`` call stubbed
(``tests/ui_middle_harness.py``). Synthetic data only.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_controls_support import FACETS, browser_fixture  # noqa: F401
from tests.ui_middle_harness import boot, result_row, search_payload, type_query
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

#: Forty tags: counts 40 … 1 for the first thirty, then ten used once.
MANY_TAGS = [{"value": f"syn-tag-{n:02d}", "count": 41 - n} for n in range(1, 31)] + [
    {"value": f"syn-once-{n:02d}", "count": 1} for n in range(1, 11)]
TAG_FACETS = {**FACETS, "tags": MANY_TAGS}

BRIEF = {"id": "b-1", "title": "Brain Brief · 2026-03-09", "content_type": "note",
         "vault_path": "daily/2026/2026-03-09-brief.md", "source_kind": None,
         "date": "2026-03-09"}
RECENT = [
    {"id": "n-1", "title": "Kickoff (1).docx", "vault_path": None, "source_kind": "gmail",
     "content_type": "email", "date": "2026-03-08"},
    {"id": "n-2", "title": "Standup", "vault_path": None, "source_kind": "krisp",
     "content_type": "transcript", "date": "2026-03-07"},
    {"id": "n-3", "title": "Garden plan", "vault_path": "notes/garden-plan.md",
     "source_kind": None, "content_type": "note", "date": "2026-03-06"},
] + [{"id": f"n-x{n}", "title": f"Filler {n}", "vault_path": f"notes/f{n}.md",
      "source_kind": None, "content_type": "note", "date": "2026-03-01"} for n in range(9)]
TREE = {
    "count": 4, "name": "", "path": "", "empty_hint": "none", "vault_count": 4,
    "ingested_count": 0, "notes": [],
    "children": [
        {"name": "daily", "path": "daily", "notes": [], "children": [
            {"name": "2026", "path": "daily/2026", "children": [], "notes": [
                {"id": "b-0", "title": "Brain Brief · 2026-03-02", "draft": False,
                 "path": "daily/2026/2026-03-02-brief.md", "tier": "vault",
                 "date": "2026-03-02"},
                {"id": "b-1", "title": "Brain Brief · 2026-03-09", "draft": False,
                 "path": "daily/2026/2026-03-09-brief.md", "tier": "vault",
                 "date": "2026-03-09"},
                {"id": "b-2", "title": "Brain Brief draft", "draft": True,
                 "path": "daily/2026/2026-03-05-brief.md", "tier": "vault",
                 "date": "2026-03-05"},
            ]}]},
        {"name": "empty", "path": "empty", "notes": [], "children": []},
    ],
}
IDLE = {
    "/api/facets": TAG_FACETS,
    "/api/recent": {"documents": RECENT, "count": len(RECENT), "brief": BRIEF},
    "/api/tags": {"tags": MANY_TAGS, "count": len(MANY_TAGS)},
    "/api/tree": TREE,
}


@pytest.fixture(scope="module", name="origin")
def origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


def _close(loaded: Any) -> None:
    loaded.page.context.close()


def _tag_options(page: Any) -> list[tuple[str, str]]:
    return page.evaluate("""() => [...document.querySelectorAll(
        '#f-tag + .picker [role="option"].picker-option')].map((o) => [
        o.querySelector('.picker-option-label').textContent,
        (o.querySelector('.picker-count') || {textContent: ''}).textContent])""")


# ---------------------------------------------------------- U2-08 / U2-18 --


def test_tag_picker_sorts_by_count_shows_counts_and_folds_one_offs(
        browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.click("#f-tag-picker")
        options = _tag_options(page)[1:]  # after the reset row
        assert [label for label, _ in options] == [t["value"] for t in MANY_TAGS[:30]]
        assert [count for _, count in options] == [str(t["count"]) for t in MANY_TAGS[:30]]
        more = page.locator("#f-tag + .picker .picker-more")
        assert more.inner_text() == "Show 10 tags used once"
        footer = page.locator("#f-tag + .picker .picker-footer")
        assert footer.is_visible()
        assert footer.inner_text().strip() == "Similar tags? Run brain tags suggest-merges."
        more.click()
        labels = [label for label, _ in _tag_options(page)]
        assert "syn-once-01" in labels
        # Scroll containment: the list scrolls inside a popover the window holds.
        box = page.evaluate("""() => { const l = document.querySelector(
            '#f-tag + .picker .picker-list'); const p = l.closest('.picker-popover');
            const r = p.getBoundingClientRect(); return [l.scrollHeight > l.clientHeight,
            getComputedStyle(l).overflowY, r.bottom <= innerHeight]; }""")
        assert box == [True, "auto", True], box
    finally:
        _close(loaded)


def test_tag_picker_opens_from_the_ui_request_and_from_all_tags(
        browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        assert page.evaluate("async () => (await import('/static/js/store.js'))"
                             ".requestUi('tag-picker')") is True
        assert page.locator("#f-tag + .picker .picker-popover").is_visible()
        assert page.evaluate("() => document.activeElement.classList"
                             ".contains('picker-filter')")
        page.keyboard.press("Escape")
        assert page.evaluate("() => document.activeElement.id") == "f-tag-picker"
        page.click("#discovery .disc-all-tags")
        assert page.locator("#f-tag + .picker .picker-popover").is_visible()
        # Keyboard: type, move, choose; the URL carries the tag.
        page.keyboard.type("tag-03")
        page.keyboard.press("Enter")
        page.wait_for_function("() => new URLSearchParams(location.search).get('tag')"
                               " === 'syn-tag-03'")
    finally:
        _close(loaded)


def test_tag_picker_refills_from_the_search_facets(browser: Any, origin: str) -> None:
    scoped = {"source": [], "content_type": [], "tag_truncated": False,
              "tag": [{"value": "syn-tag-05", "count": 2}, {"value": "syn-tag-09", "count": 7}]}

    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        return 200, search_payload([result_row(1)], facets=scoped)

    loaded = boot(browser, origin, stubs=IDLE, search=search)
    page = loaded.page
    try:
        type_query(page, "kelp")
        page.click("#f-tag-picker")
        assert _tag_options(page)[1:] == [["syn-tag-09", "7"], ["syn-tag-05", "2"]]
        page.keyboard.press("Escape")
        page.fill("#q", "")
        page.wait_for_function("() => !document.getElementById('discovery').hidden")
        page.click("#f-tag-picker")
        assert len(_tag_options(page)) == 31, "idle again: the corpus counts"
    finally:
        _close(loaded)


# ------------------------------------------------------------- U2-09 row --


def _row_boxes(page: Any) -> list[dict[str, float]]:
    return page.evaluate("""() => ['#f-source-picker', '#f-type-picker', '#f-tag-picker',
        '#f-date'].map((s) => { const r = document.querySelector(s).getBoundingClientRect();
        return {top: r.top, height: r.height, right: r.right}; })""")


@pytest.mark.parametrize("width", [1280, 1920])
def test_the_filter_row_is_one_row(browser: Any, origin: str, width: int) -> None:
    loaded = boot(browser, origin, stubs=IDLE, width=width,
                  query="?tag=syn-tag-02&after=2026-03-01&before=2026-03-09")
    page = loaded.page
    try:
        boxes = _row_boxes(page)
        assert len({round(b["top"]) for b in boxes}) == 1, boxes
        assert page.locator('input[type="date"]').count() == 0
        assert page.locator("#f-date").inner_text().strip() == "Mar 1–Mar 9"
        assert page.get_attribute("#f-date", "aria-label") == "Date: Mar 1 – Mar 9"
        assert page.input_value("#f-tag") == "syn-tag-02"
        chips = page.locator("#filter-chips .filter-chip").all_inner_texts()
        assert [c.strip() for c in chips] == ["Tag: syn-tag-02", "Mar 1 – Mar 9"]
    finally:
        _close(loaded)


@pytest.mark.parametrize("width", [375, 768, 1024])
def test_the_filter_row_controls_are_one_height(browser: Any, origin: str, width: int) -> None:
    loaded = boot(browser, origin, stubs=IDLE, width=width)
    page = loaded.page
    try:
        heights = [round(b["height"], 1) for b in _row_boxes(page)]
        assert len(set(heights)) == 1 and heights[0] >= 44, heights
        assert len({round(b["top"]) for b in _row_boxes(page)}) == 1
    finally:
        _close(loaded)


# ---------------------------------------------------------- U2-09 picker --


def _open_dates(page: Any) -> None:
    page.click("#f-date")
    page.wait_for_selector(".date-popover", state="visible")


def test_a_preset_sets_the_after_param(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        _open_dates(page)
        page.click(".date-preset:text-is('Past week')")
        expected = page.evaluate("""() => { const d = new Date(); d.setDate(d.getDate() - 7);
            const p = (n) => String(n).padStart(2, '0');
            return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; }""")
        assert loaded.url_params().get("after") == expected
        assert "before" not in loaded.url_params()
        assert page.locator(".date-popover").is_hidden()
        assert page.evaluate("() => document.activeElement.id") == "f-date"
    finally:
        _close(loaded)


def test_a_typed_range_applies_and_an_invalid_one_does_not(
        browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        _open_dates(page)
        page.fill(".date-popover input >> nth=0", "2026-03-09")
        page.fill(".date-popover input >> nth=1", "2026-03-01")
        page.click(".date-apply")
        assert page.locator(".date-error").inner_text() == "From is after To."
        assert "after" not in loaded.url_params()
        page.fill(".date-popover input >> nth=1", "2026-03-20")
        page.click(".date-apply")
        params = loaded.url_params()
        assert (params.get("after"), params.get("before")) == ("2026-03-09", "2026-03-20")
        _open_dates(page)
        page.click(".date-clear")
        assert "after" not in loaded.url_params() and "before" not in loaded.url_params()
        assert page.locator("#f-date").inner_text().strip() == "Date"
    finally:
        _close(loaded)


def test_the_grid_keyboard_path(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE, query="?after=2026-03-11")
    page = loaded.page
    try:
        _open_dates(page)
        page.focus('.date-cell[data-date="2026-03-11"]')
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowDown")
        assert page.evaluate("() => document.activeElement.dataset.date") == "2026-03-19"
        page.keyboard.press("PageDown")
        assert page.evaluate("() => document.activeElement.dataset.date") == "2026-04-19"
        assert page.locator(".date-month").inner_text() == "Apr 2026"
        page.keyboard.press("PageUp")
        page.keyboard.press("Enter")  # first pick: From
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Enter")  # second pick: To
        assert page.input_value(".date-popover input >> nth=0") == "2026-03-19"
        assert page.input_value(".date-popover input >> nth=1") == "2026-03-20"
        page.keyboard.press("Escape")
        assert page.locator(".date-popover").is_hidden()
        assert page.evaluate("() => document.activeElement.id") == "f-date"
        assert loaded.url_params().get("after") == "2026-03-11", "Escape applies nothing"
    finally:
        _close(loaded)


# --------------------------------------------------------- U2-14 / U2-16 --


def test_the_idle_column_composition(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-row")
        got = page.evaluate("""() => { const d = document.getElementById('discovery');
            return { heads: [...d.querySelectorAll('h2')].map((h) => h.textContent),
              rows: d.querySelectorAll('.disc-list .disc-row').length,
              pinned: d.querySelectorAll('.disc-pinned').length,
              first: d.querySelector('.disc-list .disc-title').textContent,
              tags: d.querySelectorAll('.disc-tag').length,
              counts: [...d.querySelectorAll('.disc-tag-count')].every((c) => c.textContent),
              heavy: d.querySelectorAll('.disc-tag.is-heavy').length,
              notes: d.querySelectorAll('.disc-note').length,
              all: !!d.querySelector('.disc-all-tags') }; }""")
        assert got["heads"] == ["Recent", "Top tags"]
        assert got["rows"] <= 13 and got["pinned"] == 1
        assert got["first"] == "Daily brief · Mar 9"
        assert got["tags"] == 15 and got["counts"] and got["heavy"] == 5
        assert got["notes"] == 0 and got["all"]
    finally:
        _close(loaded)


def test_recent_rows_have_type_icons_and_no_extensions(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-row")
        titles = page.locator("#discovery .disc-title").all_inner_texts()
        assert "Kickoff (1)" in titles
        assert not any(t.endswith((".docx", ".md", ".pdf")) for t in titles)
        icons = page.evaluate("""() => [...document.querySelectorAll(
            '#discovery .disc-list .disc-icon')].slice(0, 4).map((s) => s.innerHTML)""")
        assert len(set(icons)) == 4, "brief, email, meeting and note rows share an icon"
        dates = page.locator("#discovery .disc-list .disc-meta").all_inner_texts()
        assert all("T" not in d and ":" not in d for d in dates), dates
    finally:
        _close(loaded)


def test_all_briefs_opens_the_daily_folder_view(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.click("#discovery .disc-all-briefs")
        page.wait_for_selector("#discovery .disc-folder-view")
        assert loaded.url_params().get("folder") == "daily"
        assert page.locator("#discovery h2.view-head .view-head-name").inner_text() == "daily"
        titles = page.locator("#discovery .disc-title").all_inner_texts()
        assert titles == ["Brain Brief · 2026-03-09", "Brain Brief draft",
                          "Brain Brief · 2026-03-02"], "newest first"
        badges = page.locator("#discovery .disc-draft").count()
        assert badges == 1
        page.go_back()
        page.wait_for_selector("#discovery .disc-all-briefs")
    finally:
        _close(loaded)


def test_an_empty_folder_says_so(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE, query="?folder=empty")
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-folder-view")
        assert page.locator("#discovery .disc-empty").inner_text() == "No notes in this folder"
    finally:
        _close(loaded)


def test_recent_rows_have_separators_in_the_rule_colour(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-row")
        got = page.evaluate("""() => { const probe = document.createElement('div');
            probe.style.color = 'var(--rule)'; document.body.append(probe);
            const rule = getComputedStyle(probe).color; probe.remove();
            const rows = [...document.querySelectorAll('#discovery .disc-list .disc-row')];
            return [rule, rows.slice(0, -1).map((r) => [getComputedStyle(r).borderBottomWidth,
              getComputedStyle(r).borderBottomColor])]; }""")
        rule, borders = got
        assert borders and all(w == "1px" and c == rule for w, c in borders), got
    finally:
        _close(loaded)


def test_the_keyboard_path_runs_down_the_column_in_order(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-tag")
        page.focus("#q")
        seen = []
        for _ in range(26):
            page.keyboard.press("Tab")
            seen.append(page.evaluate("""() => { const a = document.activeElement;
                return a.id || a.className || a.tagName; }"""))
        assert seen[:4] == ["f-source-picker", "f-type-picker", "f-tag-picker", "f-date"], seen
        assert "disc-row" in " ".join(seen) and "disc-tag" in " ".join(seen), seen
        assert seen.index(next(s for s in seen if "disc-row" in s)) < seen.index(
            next(s for s in seen if "disc-tag" in s))
    finally:
        _close(loaded)


# ------------------------------------------------------------------ U2-31 --


@pytest.mark.parametrize("width", [375, 1024])
def test_the_tag_view_has_a_heading_and_a_full_size_back(
        browser: Any, origin: str, width: int) -> None:
    stubs = {**IDLE, "/api/tags/syn-tag-01": {"tag": "syn-tag-01", "documents": RECENT[:2],
                                               "count": 2}}
    loaded = boot(browser, origin, stubs=stubs, width=width)
    page = loaded.page
    try:
        page.click('#discovery .disc-tag[data-tag="syn-tag-01"]')
        page.wait_for_selector("#discovery h2.view-head")
        assert page.locator("#discovery h2.view-head .view-head-name").inner_text() == "syn-tag-01"
        assert page.locator("#discovery h2.view-head .view-head-count").inner_text() == "2 notes"
        box = page.locator("#discovery .disc-back").bounding_box()
        assert box["height"] >= 44, box
        assert page.evaluate("() => document.activeElement.classList.contains('disc-back')")
        # A redraw (any dispatch) keeps the focused back button focused.
        page.evaluate("""async () => {
            const store = await import("/static/js/store.js");
            store.dispatch({});
        }""")
        assert page.evaluate("() => document.activeElement.classList.contains('disc-back')")
    finally:
        _close(loaded)


# ------------------------------------------------------- U2-16 the states --


def test_loading_is_a_skeleton_then_rows(browser: Any, origin: str) -> None:
    loaded = boot(browser, origin, stubs=IDLE, hold_search=True)
    page = loaded.page
    try:
        page.fill("#q", "kelp")
        page.wait_for_selector("#results .result-skeleton")
        assert page.locator("#results .result-skeleton").count() == 3
        assert page.get_attribute("#results", "aria-busy") == "true"
        route = loaded.held[-1]
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(search_payload([result_row(1)])))
        page.wait_for_selector("#results .result")
        assert page.locator("#results .result-skeleton").count() == 0
        assert page.text_content("#meta") == "1 note"
    finally:
        _close(loaded)


def test_no_results_names_the_query_and_offers_the_filters(browser: Any, origin: str) -> None:
    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        return 200, search_payload([])

    loaded = boot(browser, origin, stubs=IDLE, search=search, query="?tag=syn-tag-02")
    page = loaded.page
    try:
        type_query(page, "kelp")
        state = page.locator("#results .empty-state")
        assert "“kelp”" in state.inner_text() and "Try fewer filters" in state.inner_text()
        assert state.locator(".filter-chip").count() == 0, "the row's chips are not repeated"
        assert page.locator("#filter-chips .filter-chip").count() == 1
        assert page.text_content("#meta") == "", "the empty state says it; no '0 notes'"
        assert state.locator(".filter-clear").count() == 0, "the row's Clear is not repeated"
        page.click("#filter-chips .filter-clear")
        page.wait_for_function("() => !new URLSearchParams(location.search).has('tag')")
        page.wait_for_selector("#results .empty-state")
        text = page.locator("#results .empty-state").inner_text()
        assert "Try fewer filters" not in text, "no filter set: no hint"
        assert page.locator("#results .empty-state .filter-clear").count() == 0
    finally:
        _close(loaded)


def test_an_error_gives_the_reason_and_retry(browser: Any, origin: str) -> None:
    calls = []

    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        calls.append(1)
        if len(calls) == 1:
            return 500, {"error": {"code": "internal", "message": "synthetic failure"}}
        return 200, search_payload([result_row(1)])

    loaded = boot(browser, origin, stubs=IDLE, search=search)
    page = loaded.page
    try:
        page.fill("#q", "kelp")
        page.wait_for_selector("#results .error-state .state-retry")
        text = page.locator("#results .error-state").inner_text()
        assert "The search failed on the server" in text
        assert "synthetic failure" not in text, "a 5xx's server text is not shown"
        assert page.evaluate("""() => getComputedStyle(document.querySelector(
            '#results .state-retry')).fontStyle""") == "normal"
        page.click("#results .state-retry")
        page.wait_for_selector("#results .result")
    finally:
        _close(loaded)


def test_an_empty_corpus_offers_new_and_ingest(browser: Any, origin: str) -> None:
    stubs = {**IDLE, "/api/recent": {"documents": [], "count": 0, "brief": None}}
    loaded = boot(browser, origin, stubs=stubs)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-empty-state")
        buttons = page.locator("#discovery .disc-actions button").all_inner_texts()
        assert [b.strip() for b in buttons] == ["New note", "Ingest"]
    finally:
        _close(loaded)


def test_a_focused_row_is_never_under_the_sticky_head(browser: Any, origin: str) -> None:
    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        return 200, search_payload([result_row(n) for n in range(25)])

    loaded = boot(browser, origin, stubs=IDLE, search=search, width=1024, height=700)
    page = loaded.page
    try:
        type_query(page, "kelp")
        page.evaluate("() => { document.querySelector('.ledger').scrollTop = 1e6; }")
        page.focus("#results .result >> nth=3")
        page.keyboard.press("Shift+Tab")
        got = page.evaluate("""() => { const head = document.querySelector('.search-head')
            .getBoundingClientRect(); const row = document.activeElement
            .getBoundingClientRect(); return [row.top, head.bottom]; }""")
        assert got[0] >= got[1] - 1, got
    finally:
        _close(loaded)


@pytest.mark.parametrize("width", [320, 375, 768, 1024, 1280, 1440, 1920, 2560])
def test_no_horizontal_overflow_in_the_column(browser: Any, origin: str, width: int) -> None:
    loaded = boot(browser, origin, stubs=IDLE, width=width,
                  query="?tag=syn-tag-02&after=2025-11-01&before=2026-03-09")
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-row")
        _open_dates(page)
        over = page.evaluate("""() => [document.scrollingElement, document.querySelector(
            '.ledger'), document.querySelector('.filter-controls')].filter(
            (e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.className || e.tagName)""")
        assert over == [], over
        box = page.locator(".date-popover").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width, box
    finally:
        _close(loaded)


# ------------------------------------------- review regressions (PR-P loop) --


def test_tabbing_to_the_grid_does_not_spend_the_fresh_start(browser: Any, origin: str) -> None:
    # Code review M1: blurring the untouched From/To fields on the way to the
    # grid made the first grid pick set To.
    loaded = boot(browser, origin, stubs=IDLE, query="?after=2026-03-11")
    page = loaded.page
    try:
        _open_dates(page)
        page.focus(".date-popover input >> nth=0")
        page.keyboard.press("Tab")  # To
        page.keyboard.press("Tab")  # previous month
        page.keyboard.press("Tab")  # next month
        page.keyboard.press("Tab")  # the grid
        assert page.evaluate("() => document.activeElement.dataset.date") == "2026-03-11"
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Enter")
        assert page.input_value(".date-popover input >> nth=0") == "2026-03-12"
        assert page.input_value(".date-popover input >> nth=1") == ""
    finally:
        _close(loaded)


@pytest.mark.parametrize("value", ["garbage", "2026-01-01T00:00", "2026-01-0'1"])
def test_a_bad_url_date_does_not_break_the_picker(browser: Any, origin: str,
                                                  value: str) -> None:
    # Security review L1: the raw URL value reached the grid and a selector.
    loaded = boot(browser, origin, stubs=IDLE, query=f"?after={value}")
    page = loaded.page
    try:
        _open_dates(page)
        assert page.locator(".date-grid [data-date]").count() >= 28
        assert page.input_value(".date-popover input >> nth=0") == ""
    finally:
        _close(loaded)


@pytest.mark.parametrize(("width", "least"), [(375, 44), (1024, 44), (1440, 24)])
def test_date_cells_are_full_size_targets(browser: Any, origin: str, width: int,
                                          least: int) -> None:
    # Code review M4: cells measured 42 x 22.8 px.
    loaded = boot(browser, origin, stubs=IDLE, width=width)
    page = loaded.page
    try:
        _open_dates(page)
        sizes = page.evaluate("""() => [...document.querySelectorAll('.date-grid [data-date]')]
            .map((c) => { const r = c.getBoundingClientRect(); return [r.width, r.height]; })""")
        assert min(h for _, h in sizes) >= least, sizes[:3]
        assert min(w for w, _ in sizes) >= least, sizes[:3]
    finally:
        _close(loaded)


def test_the_folder_view_moves_focus_in_and_back(browser: Any, origin: str) -> None:
    # Code review M3: opening and leaving the folder view dropped focus to <body>.
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.focus("#discovery .disc-all-briefs")
        page.keyboard.press("Enter")
        page.wait_for_selector("#discovery .disc-folder-view")
        assert page.evaluate("() => document.activeElement.classList.contains('disc-back')")
        # Any dispatch redraws the column; the focused back button keeps focus
        # (follow-up design H1: a second render dropped it to <body>).
        page.evaluate("""async () => {
            const store = await import("/static/js/store.js");
            store.dispatch({});
        }""")
        assert page.evaluate("() => document.activeElement.classList.contains('disc-back')")
        page.keyboard.press("Enter")
        page.wait_for_selector("#discovery .disc-all-briefs")
        assert page.evaluate(
            "() => document.activeElement.classList.contains('disc-all-briefs')")
    finally:
        _close(loaded)


def test_retry_after_a_failed_tag_load_reopens_the_tag(browser: Any, origin: str) -> None:
    # Code review M2: Retry redrew the failed tag as "0 notes".
    calls: list[int] = []
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        def tag_route(route: Any) -> None:
            calls.append(1)
            if len(calls) == 1:
                route.fulfill(status=500, content_type="application/json", body=json.dumps(
                    {"error": {"code": "internal", "message": "synthetic failure"}}))
                return
            route.fulfill(status=200, content_type="application/json", body=json.dumps(
                {"tag": "syn-tag-01", "documents": RECENT[:2], "count": 2}))

        page.route("**/api/tags/syn-tag-01", tag_route)
        page.click('#discovery .disc-tag[data-tag="syn-tag-01"]')
        page.wait_for_selector("#discovery .disc-error .state-retry")
        page.click("#discovery .disc-error .state-retry")
        page.wait_for_selector("#discovery h2.view-head")
        assert page.locator("#discovery .view-head-count").inner_text() == "2 notes"
        assert len(calls) == 2
    finally:
        _close(loaded)


@pytest.mark.parametrize("width", [375, 1024, 1440])
def test_the_tag_filter_field_spans_its_popover(browser: Any, origin: str, width: int) -> None:
    # Self-review: `.filters input` (0,1,1) outranked `.picker-filter` and held
    # the filter field to 9rem in mono inside a wider popover.
    loaded = boot(browser, origin, stubs=IDLE, width=width)
    page = loaded.page
    try:
        page.click("#f-tag-picker")
        got = page.evaluate("""() => { const f = document.querySelector(
            '#f-tag + .picker .picker-filter'); const list = f.closest('.picker-popover')
            .querySelector('.picker-list'); return [f.getBoundingClientRect().width,
            list.getBoundingClientRect().width, getComputedStyle(f).fontFamily]; }""")
        assert got[0] >= got[1] - 2, got
        assert "mono" not in got[2].lower(), got
    finally:
        _close(loaded)


# ------------------------------------------- design review (b18d1915) fixes --


def test_the_date_popover_fits_a_short_phone(browser: Any, origin: str) -> None:
    # H1: at 375x667 the popover ran off the bottom and Apply was unreachable.
    # 480 high (a phone held sideways) is shorter than the popover itself, so
    # placement alone cannot save it: it must scroll inside.
    loaded = boot(browser, origin, stubs=IDLE, width=375, height=480)
    page = loaded.page
    try:
        _open_dates(page)
        box = page.locator(".date-popover").bounding_box()
        assert box["y"] >= 0 and box["y"] + box["height"] <= 480, box
        page.locator(".date-apply").scroll_into_view_if_needed()
        apply = page.locator(".date-apply").bounding_box()
        assert apply["y"] >= 0 and apply["y"] + apply["height"] <= 480, apply
    finally:
        _close(loaded)


@pytest.mark.parametrize("width", [375, 1440])
def test_a_tag_chip_centres_its_words(browser: Any, origin: str, width: int) -> None:
    # H2: baseline alignment left the words at the top of a 44px chip.
    loaded = boot(browser, origin, stubs=IDLE, width=width)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-tag")
        got = page.evaluate("""() => { const chip = document.querySelector('#discovery .disc-tag');
            const name = chip.querySelector('.disc-tag-name').getBoundingClientRect();
            const box = chip.getBoundingClientRect();
            return [(name.top + name.bottom) / 2, (box.top + box.bottom) / 2]; }""")
        assert abs(got[0] - got[1]) <= 2, got
    finally:
        _close(loaded)


def test_a_vault_hit_reads_like_a_recent_row(browser: Any, origin: str) -> None:
    # M1: a vault hit's gutter said "-" and its title was in the UI sans.
    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        return 200, search_payload([result_row(1, source_kind=None)])

    loaded = boot(browser, origin, stubs=IDLE, search=search)
    page = loaded.page
    try:
        type_query(page, "kelp")
        assert page.locator("#results .source-cell").inner_text().strip() == "vault"
        # The ledger is the instrument (spec "Instrument & Page"): a hit's title
        # and a Recent row's title share the system sans and its size.
        page.fill("#q", "")
        page.wait_for_selector("#discovery .disc-list .disc-title")
        recent = page.evaluate("""() => { const s = getComputedStyle(document.querySelector(
            '#discovery .disc-list .disc-title')); return [s.fontFamily, s.fontSize]; }""")
        assert recent[0].startswith("ui-sans-serif"), recent
        type_query(page, "kelp")
        hit = page.evaluate("""() => { const s = getComputedStyle(document.querySelector(
            '#results .result-title')); return [s.fontFamily, s.fontSize]; }""")
        assert hit == recent, (hit, recent)
    finally:
        _close(loaded)


def test_view_headings_outrank_their_rows(browser: Any, origin: str) -> None:
    # M2: the view heading was smaller than the rows under it.
    loaded = boot(browser, origin, stubs=IDLE, query="?folder=daily")
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-folder-view .disc-title")
        sizes = page.evaluate("""() => [document.querySelector('#discovery .view-head'),
            document.querySelector('#discovery .disc-title')].map((n) =>
            parseFloat(getComputedStyle(n).fontSize))""")
        assert sizes[0] > sizes[1], sizes
    finally:
        _close(loaded)


def test_the_pinned_brief_is_not_dressed_as_selected(browser: Any, origin: str) -> None:
    # M3: the pinned brief had the selected row's fill and a repeated date.
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-pinned")
        got = page.evaluate("""() => { const row = document.querySelector(
            '#discovery .disc-pinned .disc-row'); const s = getComputedStyle(row);
            return [s.backgroundColor, s.boxShadow,
                    row.querySelector('.disc-meta').textContent]; }""")
        assert got[0] in ("rgba(0, 0, 0, 0)", "transparent"), got
        assert "inset" in got[1] or "2px" in got[1], got
        assert got[2] == "", got
    finally:
        _close(loaded)


def test_the_idle_tag_picker_counts_match_top_tags(browser: Any, origin: str) -> None:
    # M4: the picker showed /api/facets counts, Top tags /api/tags counts.
    index = [{"value": "syn-index-a", "count": 9}, {"value": "syn-index-b", "count": 4}]
    stubs = {**IDLE, "/api/tags": {"tags": index, "count": 2}}
    loaded = boot(browser, origin, stubs=stubs)
    page = loaded.page
    try:
        page.click("#f-tag-picker")
        assert _tag_options(page)[1:] == [["syn-index-a", "9"], ["syn-index-b", "4"]]
    finally:
        _close(loaded)


def test_source_picker_by_count_without_empties_and_named_vault(
        browser: Any, origin: str) -> None:
    # M5: alphabetical, empty sources listed, and a raw "none".
    facets = {**TAG_FACETS, "sources": [
        {"value": "gmail", "count": 0}, {"value": "krisp", "count": 3},
        {"value": "none", "count": 12}, {"value": "slack", "count": 5}]}
    loaded = boot(browser, origin, stubs={**IDLE, "/api/facets": facets},
                  query="?source=none")
    page = loaded.page
    try:
        page.click("#f-source-picker")
        labels = page.locator('#f-source + .picker [role="option"] .picker-option-label')
        assert labels.all_inner_texts() == ["Source", "Vault notes", "slack", "krisp"]
        assert page.locator("#filter-chips .filter-chip").inner_text().strip() == (
            "Source: Vault notes")
    finally:
        _close(loaded)


def test_a_filter_without_a_search_says_when_it_applies(browser: Any, origin: str) -> None:
    # M6: chips showed but the idle column did not change.
    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        return 200, search_payload([result_row(1)])

    loaded = boot(browser, origin, stubs=IDLE, search=search, query="?tag=syn-tag-02")
    page = loaded.page
    try:
        hint = page.locator("#filter-idle-hint")
        assert hint.is_visible() and hint.inner_text() == "Filters apply when you search."
        type_query(page, "kelp")
        assert hint.is_hidden()
    finally:
        _close(loaded)


def test_folder_rows_carry_the_note_icon_and_back_says_recent(
        browser: Any, origin: str) -> None:
    # M8: every folder row had the vault sprout, and the button said only "Back".
    loaded = boot(browser, origin, stubs=IDLE)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-row")
        note_icon = page.evaluate("""() => [...document.querySelectorAll(
            '#discovery .disc-list .disc-row')].find((r) => r.querySelector('.disc-title')
            .textContent === 'Garden plan').querySelector('.disc-icon').innerHTML""")
        page.click("#discovery .disc-all-briefs")
        page.wait_for_selector("#discovery .disc-folder-view .disc-row")
        assert page.locator("#discovery .disc-back").inner_text().strip() == "Recent"
        icons = page.evaluate("""() => [...document.querySelectorAll(
            '#discovery .disc-folder-view .disc-icon')].map((s) => s.innerHTML)""")
        assert icons and all(i == note_icon for i in icons)
    finally:
        _close(loaded)


@pytest.mark.parametrize("width", [375, 1440])
def test_skeleton_rows_are_as_tall_as_rows(browser: Any, origin: str, width: int) -> None:
    # L2: skeleton rows were ~29px against ~43px rows, and the tags a bar.
    loaded = boot(browser, origin, stubs=IDLE, width=width,
                  hold=frozenset({"/api/recent"}))
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-skeleton-row")
        assert page.locator("#discovery .disc-tag-skeleton").count() > 0
        skeleton = page.evaluate("""() => document.querySelector(
            '#discovery .disc-skeleton-row').getBoundingClientRect().height""")
        held = list(loaded.held)
        loaded.held.clear()
        for route in held:
            path = route.request.url.split("?")[0].rsplit("/api", 1)[1]
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(IDLE[f"/api{path}"]))
        page.wait_for_selector("#discovery .disc-list .disc-row")
        row = page.evaluate("""() => document.querySelectorAll(
            '#discovery .disc-list .disc-row')[1].getBoundingClientRect().height""")
        assert abs(skeleton - row) <= 2, (skeleton, row)
    finally:
        _close(loaded)


def test_an_empty_corpus_says_one_sentence(browser: Any, origin: str) -> None:
    # L3: an empty corpus also said "No tags yet."
    stubs = {**IDLE, "/api/recent": {"documents": [], "count": 0, "brief": None},
             "/api/tags": {"tags": [], "count": 0}}
    loaded = boot(browser, origin, stubs=stubs)
    page = loaded.page
    try:
        page.wait_for_selector("#discovery .disc-empty-state")
        assert page.locator("#discovery .disc-empty").count() == 1
        assert page.locator("#discovery-tags-head, #disc-tags-head").count() == 0
    finally:
        _close(loaded)


# ------------------------------------------- design review (f495572b) fixes --

_CUT = """() => [...document.querySelectorAll(
    '.filter-controls .picker-trigger, .filter-controls .date-trigger')].map((t) => {
    const v = t.querySelector(
    '.picker-value, .date-value'); const chars = v.textContent.length || 1;
    return {set: t.classList.contains('is-set'), text: v.textContent,
      cut: v.scrollWidth > v.clientWidth + 1,
      shown: v.clientWidth / (v.scrollWidth / chars), title: t.title}; })"""


@pytest.mark.parametrize("width", [1024, 1280, 1440])
@pytest.mark.parametrize("query", [
    "?source=none&after=2026-11-25",
    "?source=manual&type=transcript&tag=syn-tag-02&after=2026-11-01&before=2026-12-09",
])
def test_no_unset_label_is_cut_and_set_values_stay_legible(
        browser: Any, origin: str, width: int, query: str) -> None:
    # H1 (round 2): at the ledger's narrowest band the row cut "Type" to "Ty…".
    loaded = boot(browser, origin, stubs=IDLE, width=width, query=query)
    page = loaded.page
    try:
        controls = page.evaluate(_CUT)
        for control in controls:
            if not control["set"]:
                assert not control["cut"], controls
            elif control["cut"]:
                # Four characters plus the ellipsis must fit (round 4 M1: three
                # did, and a bare ">= 4 chars" counted the ellipsis as one).
                assert control["shown"] >= 5, controls
                assert control["title"], controls
        assert len({round(b["top"]) for b in _row_boxes(page)}) == 1
        if width == 1440 and "type=" not in query:
            # Round 3 L1: a set Date takes only its value's width, so with two
            # filters set at 1440 nothing is cut.
            assert not any(c["cut"] for c in controls), controls
    finally:
        _close(loaded)


def test_vector_only_hits_are_counted(browser: Any, origin: str) -> None:
    # Code review L4 (round 2): total_documents counts lexical matches only.
    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        return 200, search_payload([result_row(1), result_row(2)], total=0)

    loaded = boot(browser, origin, stubs=IDLE, search=search)
    page = loaded.page
    try:
        type_query(page, "kelp")
        assert page.text_content("#meta") == "2 notes"
        assert page.locator("#results .source-cell").first.inner_text().strip() == "manual"
    finally:
        _close(loaded)


def test_a_hit_without_a_source_kind_says_vault(browser: Any, origin: str) -> None:
    # Design L1 / security L3 (round 2): the payload has no vault_path to ask.
    def search(_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        row = {k: v for k, v in result_row(1, source_kind=None).items() if k != "vault_path"}
        return 200, search_payload([row])

    loaded = boot(browser, origin, stubs=IDLE, search=search)
    page = loaded.page
    try:
        type_query(page, "kelp")
        assert page.locator("#results .source-cell").inner_text().strip() == "vault"
    finally:
        _close(loaded)
