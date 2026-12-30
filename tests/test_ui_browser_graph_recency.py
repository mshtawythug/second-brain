"""GS-05. Exercise the real filter, timer, camera and paint with synthetic notes."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_overview import _after_paint
from tests.test_ui_browser_graph_tab import (  # noqa: F401 (fixtures)
    _browser_fixture,
    _five_source_api,
    _origin_fixture,
    _page_for,
    _rows_of,
)

pytestmark = pytest.mark.browser


def _api(*, grouped: bool = False) -> H.Api:
    dates = ["2027-12-01", "2027-12-02", None, "2027-11-30", "2028-03-01"]
    nodes = [H.node(H.nid(i), "Boundary" if i == 0 else f"Record {i}", date=d,
                    community=0 if i < 3 else None, source="demo") for i, d in enumerate(dates)]
    edges = [{"src": H.nid(i), "dst": H.nid(2), "kind": "wiki"} for i in (0, 1, 3, 4)]
    if grouped:
        edges.append({"src": H.nid(0), "dst": H.nid(1), "kind": "wiki"})
    groups = [{"id": 0, "size": 3, "hub_ids": [H.nid(0), H.nid(2)], "edge_counts": []}]
    return H.Api(H.payload(nodes, edges, communities=groups if grouped else None))


def _choose(pg: Any, when: str) -> None:
    button = pg.locator(f'.graph-when [data-value="{when}"]')
    button.focus()
    pg.keyboard.press("Space")
    _after_paint(pg)
    assert button.get_attribute("aria-pressed") == "true"
    assert pg.locator('.graph-when [aria-pressed="true"]').count() == 1


def _ids(pg: Any) -> set[str]:
    _after_paint(pg)
    return {n["id"] for n in H.debug(pg)["nodes"]}


@pytest.mark.parametrize("mode", ["global", "plain"])
def test_when_local_calendar_and_positions(page_for: Any, mode: str) -> None:
    page = page_for(_api(), timezone_id="Pacific/Kiritimati", reduced_motion="reduce")
    pg = page.pg
    pg.clock.set_fixed_time(datetime(2028, 2, 28, 11, tzinfo=UTC))  # Feb 29 at 01:00 local
    H.open_tab(pg)
    pg.set_default_timeout(3500)
    pg.click(f".graph-modes [data-value={mode}]")
    pg.wait_for_function(H.READY)
    _after_paint(pg)
    initial = H.debug(pg)
    calls = page.api.requests.copy()
    _choose(pg, "90d")
    assert _ids(pg) == {H.nid(i) for i in (0, 1, 2)}
    span = pg.inner_text(".graph-when-range")
    assert "2027-12-01" in span and "2028-02-29" in span and "undated" in span.lower()
    pg.click("#graph-list-toggle")
    assert "Boundary" in pg.inner_text(".graph-table")
    assert "Record 3" not in pg.inner_text(".graph-table")
    pg.click("#graph-list-toggle")
    _choose(pg, "30d")
    assert not _ids(pg)  # Undated note survives the date filter but loses every neighbour.
    pg.click(".graph-reset")
    assert _ids(pg) == {H.nid(i) for i in range(5)}
    _choose(pg, "1y")
    _choose(pg, "any")
    assert page.api.requests == calls
    assert H.debug(pg)["cam"] == initial["cam"]
    assert [(n["id"], n["x"], n["y"]) for n in H.debug(pg)["nodes"]] == [
        (n["id"], n["x"], n["y"]) for n in initial["nodes"]
    ]
    assert not page.errors


def test_when_consecutive_midnights_and_filtered_titles(page_for: Any) -> None:
    page = page_for(_api(grouped=True), timezone_id="Pacific/Kiritimati", reduced_motion="reduce")
    pg = page.pg
    pg.clock.install(time=datetime(2028, 2, 29, 9, 58, tzinfo=UTC))
    H.open_tab(pg)
    pg.set_default_timeout(4000)
    _choose(pg, "90d")
    pg.focus("#tab-graph .graph-host")
    pg.keyboard.press("ArrowRight")
    _after_paint(pg)
    assert "Boundary" in pg.inner_text("#tab-graph .graph-sr[aria-live]")
    pg.fill("#graph-search", "Boundary")
    pg.wait_for_timeout(350)
    assert H.debug(pg)["searchMatches"] == ["group:0"]
    calls = page.api.requests.copy()
    pg.clock.fast_forward(180_000)
    assert _ids(pg) == {"group:0", H.nid(4)}
    assert H.debug(pg)["searchMatches"] == []
    assert "Boundary" not in pg.inner_text("#tab-graph")
    assert "Boundary" not in str(H.debug(pg)["labels"])
    pg.clock.fast_forward(86_400_000)
    assert _ids(pg) == {"group:0", H.nid(4)}
    assert page.api.requests == calls
    assert not page.errors


def test_when_folded_badge_and_independent_modes(page_for: Any) -> None:
    page = page_for(_api(), viewport={"width": 375, "height": 812}, reduced_motion="reduce")
    pg = page.pg
    pg.clock.set_fixed_time(datetime(2028, 2, 29, 13, tzinfo=UTC))
    H.open_tab(pg)
    pg.set_default_timeout(4500)
    pg.click("#graph-filters-toggle")
    _choose(pg, "90d")
    assert pg.inner_text(".graph-filters-badge") == "1"
    pg.click(".graph-modes [data-value=plain]")
    pg.wait_for_function(H.READY)
    assert pg.get_attribute(".graph-when [data-value=any]", "aria-pressed") == "true"
    pg.click(".graph-modes [data-value=global]")
    pg.wait_for_function(H.READY)
    assert _ids(pg) == {H.nid(i) for i in (0, 1, 2)}
    pg.click(".graph-modes [data-value=local]")
    assert pg.is_hidden(".graph-when")
    assert not page.errors


def test_hub_dimming_once_for_both_endpoints(page_for: Any) -> None:
    nodes = [H.node(H.nid(i), f"Vertex {i}") for i in range(43)]
    pairs = [(i, i + 1) for i in range(2, 42)] + [(0, 1)]
    pairs += [(i, j) for i in (0, 1) for j in range(2, 8)]
    edges = [{"src": H.nid(i), "dst": H.nid(j), "kind": "wiki"} for i, j in pairs]
    page = page_for(H.Api(H.payload(nodes, edges)), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    pg.mouse.move(2, 2)
    _after_paint(pg)
    d = H.debug(pg)
    for edge in d["edges"]:
        assert edge["alpha"] == (0.125 if edge["src"] in {H.nid(0), H.nid(1)} else 0.25)
    pg.mouse.move(*H.node_at(pg, H.nid(0)))
    _after_paint(pg)
    assert all(e["alpha"] == 1 for e in H.debug(pg)["edges"] if e["src"] == H.nid(0))
    assert not page.errors


def _topics() -> H.Api:
    nodes = [H.node(H.nid(i), "Expired" if i == 0 else f"Topic {i}", tags=["focus", "focus"],
                    date="2028-01-30" if i == 0 else "2028-02-29", community=0)
             for i in range(21)]
    edges: list[dict[str, Any]] = [
        {"src": H.nid(i), "dst": H.nid((i + 1) % 21), "kind": "wiki"} for i in range(21)
    ]
    edges.append({"src": H.nid(2), "dst": H.nid(4), "kind": "derived",
                  "rule": "shared_thread", "weight": 0.8})
    groups = [{"id": 0, "size": 21, "hub_ids": [H.nid(0), H.nid(1)], "edge_counts": []}]
    return H.Api(H.payload(nodes, edges, communities=groups))


def test_when_clock_jump_before_timer_and_display_switch(page_for: Any) -> None:
    page = page_for(_topics(), timezone_id="Pacific/Kiritimati", reduced_motion="reduce")
    pg = page.pg
    pg.clock.install(time=datetime(2028, 2, 29, 9, 58, tzinfo=UTC))
    H.open_tab(pg)
    _choose(pg, "30d")
    pg.fill("#graph-search", "Expired")
    pg.press("#graph-search", "Enter")
    assert H.nid(0) in _ids(pg)
    calls = page.api.requests.copy()
    # A sleeping laptop can cross the boundary before the timeout gets a turn.
    pg.clock.set_fixed_time(datetime(2028, 2, 29, 10, 1, tzinfo=UTC))
    pg.click("#graph-focus-links")
    assert "2028-01-31" in pg.inner_text(".graph-when-range")
    assert H.nid(0) not in _ids(pg)
    assert H.debug(pg)["focusedId"] is None
    assert "Expired" not in pg.inner_text("#tab-graph")
    _choose(pg, "any")
    assert H.nid(0) in _ids(pg)
    assert H.debug(pg)["focusedId"] is None
    assert page.api.requests == calls
    assert not page.errors


def test_when_midnight_recomputes_tag_limit_and_clears_focus(page_for: Any) -> None:
    page = page_for(_topics(), timezone_id="Pacific/Kiritimati", reduced_motion="reduce")
    pg = page.pg
    pg.clock.install(time=datetime(2028, 2, 29, 9, 58, tzinfo=UTC))
    H.open_tab(pg)
    pg.click(".graph-modes [data-value=plain]")
    pg.wait_for_function(H.READY)
    pg.click(".graph-tags [data-value=all]")
    pg.wait_for_function(H.READY)
    _choose(pg, "30d")
    pg.click("#graph-tag-focus-picker")
    pg.get_by_role("option", name="#focus · 21").click()
    _after_paint(pg)
    assert H.debug(pg)["focusedId"] == "tag:focus"
    calls = page.api.requests.copy()
    pg.clock.fast_forward(180_000)
    assert H.nid(0) not in _ids(pg)
    info = H.debug(pg)
    assert info["focusedId"] is None
    assert len([e for e in info["edges"] if e["kind"] == "tag" and e["alpha"]]) == 20
    _choose(pg, "any")
    assert H.nid(0) in _ids(pg)
    assert not any(e["alpha"] for e in H.debug(pg)["edges"] if e["kind"] == "tag")
    assert page.api.requests == calls
    assert not page.errors


@pytest.mark.parametrize(("month", "day", "hour", "hours", "tomorrow"), [
    (3, 8, 8, 23, "2026-03-09"), (11, 1, 7, 25, "2026-11-02"),
])
def test_when_dst_midnight(page_for: Any, month: int, day: int, hour: int,
                           hours: int, tomorrow: str) -> None:
    page = page_for(_api(), timezone_id="America/Los_Angeles", reduced_motion="reduce")
    pg = page.pg
    pg.clock.install(time=datetime(2026, month, day, hour, 1, tzinfo=UTC))
    H.open_tab(pg)
    _choose(pg, "90d")
    pg.clock.fast_forward(hours * 3_600_000 - 180_000)
    assert tomorrow not in pg.inner_text(".graph-when-range")
    pg.clock.fast_forward(240_000)
    assert tomorrow in pg.inner_text(".graph-when-range")
    assert not page.errors


def test_when_jump_disallows_opening_an_expired_list_row(page_for: Any) -> None:
    page = page_for(_api(), timezone_id="Pacific/Kiritimati", reduced_motion="reduce")
    pg = page.pg
    pg.clock.install(time=datetime(2028, 2, 29, 9, 58, tzinfo=UTC))
    H.open_tab(pg)
    _choose(pg, "90d")
    pg.click("#graph-list-toggle")
    stale = pg.get_by_role("button", name="Boundary", exact=True)
    assert stale.is_visible()
    calls = page.api.requests.copy()
    pg.clock.set_fixed_time(datetime(2028, 2, 29, 10, 1, tzinfo=UTC))
    # Voice-control activation can dispatch click with no pointer or key event.
    stale.evaluate("button => button.click()")
    _after_paint(pg)
    assert not stale.count()
    assert page.api.requests == calls
    assert pg.is_visible(".graph-table")
    assert not page.errors


@pytest.mark.parametrize("mode", ["global", "plain"])
@pytest.mark.parametrize("touch", [False, True])
def test_when_wide_filters_share_second_row(page_for: Any, mode: str, touch: bool) -> None:
    page = page_for(_five_source_api(33_288), viewport={"width": 1280, "height": 900},
                    has_touch=touch)
    pg = page.pg
    H.open_tab(pg)
    if mode == "plain":
        pg.click(".graph-modes [data-value=plain]")
    pg.wait_for_selector("#graph-derived-all:visible")
    # Recreate a wide fallback font on the four second-row groups, including
    # the full five-source fixture and the switch alongside Links.
    pg.add_style_tag(content="""
      .graph-filters > :is(.graph-when, .graph-tiers, .graph-sources, .graph-links) * {
        font-family: var(--font-mono);
        letter-spacing: .4px;
      }""")
    pg.evaluate("document.fonts.ready")
    rows = _rows_of(pg)
    assert [rows["graph-" + key] for key in ("tiers", "sources", "links", "when")] == [1] * 4
    if touch:
        assert pg.eval_on_selector_all(
            ".graph-filters .graph-chip",
            "els => els.filter(el => el.offsetWidth).every(el => el.offsetHeight >= 44)",
        )
