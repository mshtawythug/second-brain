"""GS-12 paint policy through real controls, with synthetic payloads only."""
from __future__ import annotations

from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_overview import _after_paint, _api
from tests.test_ui_browser_graph_tab import (  # noqa: F401 (fixtures)
    _browser_fixture,
    _link_choices,
    _origin_fixture,
    _page_for,
)
from tests.test_ui_browser_graph_tab_view import _spokes, _tag_boundary

pytestmark = pytest.mark.browser
SWITCH = "#graph-focus-links"


def _toggle(pg: Any, enabled: bool = True) -> None:
    control = pg.get_by_role("switch", name="Extra links on focus")
    assert control.is_visible()
    control.focus()
    pg.keyboard.press("Space")
    _after_paint(pg)
    assert pg.is_checked(SWITCH) is enabled and H.debug(pg)["focusOnly"] is enabled
    if enabled or control.is_visible():
        assert control.evaluate("el => document.activeElement === el")


def _painted(pg: Any) -> list[dict[str, Any]]:
    _after_paint(pg)
    info = H.debug(pg)
    visible = [e for e in info["edges"] if e["alpha"] is not None]
    assert info["paintedEdges"] == len(visible)
    for e in info["edges"]:
        assert (e["alpha"] is None) == (e["width"] is None) == (e["paintedCount"] == 0)
    return visible


@pytest.mark.parametrize("mode", ["global", "plain"])
@pytest.mark.parametrize(("scope", "extra"), [("backbone", 3), ("strong", 2), ("all", 3)])
def test_density_switch_preserves_scope_camera_and_keyboard(
    page_for: Any, mode: str, scope: str, extra: int,
) -> None:
    api = _link_choices()
    page = page_for(api, reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    pg.click(f".graph-modes [data-value={mode}]")
    pg.click(f"#graph-derived-{scope}")
    pg.wait_for_selector(f"#graph-derived-{scope}[aria-pressed=true]:enabled")
    pg.wait_for_function(H.READY)
    pg.get_by_role("button", name="Zoom in").click()
    _after_paint(pg)
    before = H.debug(pg)
    calls = api.requests.copy()
    _toggle(pg)
    info = H.debug(pg)
    assert before["cam"] == info["cam"] and before["nodes"] == info["nodes"]
    assert [e["kind"] for e in _painted(pg)] == ["wiki", "wiki", "embed"]
    pg.focus("#tab-graph .graph-host")
    pg.keyboard.press("ArrowRight")
    assert H.debug(pg)["focusedId"] == H.ROOT_ID
    assert len([e for e in _painted(pg) if e["kind"] == "derived" and e["alpha"] == 1]) == extra
    pg.mouse.move(*H.node_at(pg, H.nid(2)))
    assert len(_painted(pg)) == 3
    pg.mouse.move(1, 1)
    assert len(_painted(pg)) == 3 + extra
    pg.keyboard.press("Escape")
    assert len(_painted(pg)) == 3
    assert pg.get_attribute(f"#graph-derived-{scope}", "aria-pressed") == "true"
    assert api.requests == calls
    _toggle(pg, False)
    assert len(_painted(pg)) == 3 + extra
    assert not page.errors


def test_density_only_switch_keeps_derived_only_graph_navigable(page_for: Any) -> None:
    g = H.small_graph()
    graph = {**g, "edges": [g["edges"][3]]}
    page = page_for(H.Api(graph=graph), viewport={"width": 375, "height": 812})
    pg = page.pg
    H.open_tab(pg)
    pg.click("#graph-filters-toggle")
    assert pg.is_hidden("#graph-derived-all")
    _toggle(pg)
    pg.click("#graph-filters-toggle")
    assert not _painted(pg)
    assert "written" in pg.inner_text(".graph-link-legend").lower()
    assert pg.locator(".graph-filters-badge").inner_text() == "1"
    pg.click("#graph-list-toggle")
    assert pg.locator(".graph-table tbody tr").count() == 2
    pg.click("#graph-list-toggle")
    pg.click(".graph-modes [data-value=plain]")
    pg.click("#graph-filters-toggle")
    assert not pg.is_checked(SWITCH)
    pg.click(".graph-modes [data-value=global]")
    assert pg.is_checked(SWITCH)
    pg.click(".graph-modes [data-value=workbench]")
    assert pg.is_hidden(SWITCH)


def test_density_mixed_group_crossing_and_filtered_derived_only(page_for: Any) -> None:
    api = _api()
    edge = api.stubs["/api/graph"]["edges"][-1]
    edge.update(kind="derived", rule="shared_thread")
    page = page_for(api, reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    _toggle(pg)
    assert "2 links grouped · 1 written" in pg.inner_text("#tab-graph .graph-legend")
    [e] = _painted(pg)
    assert (e["count"], e["writtenCount"], e["derivedCount"], e["paintedCount"]) == (2, 1, 1, 1)
    pg.mouse.move(*H.node_at(pg, "group:1"))
    assert _painted(pg)[0]["paintedCount"] == 2
    pg.click(".graph-sources [data-value=other]")
    assert "1 link grouped · 0 written" in pg.inner_text("#tab-graph .graph-legend")
    assert not _painted(pg)
    pg.mouse.move(*H.node_at(pg, "group:1"))
    assert _painted(pg)[0]["paintKind"] == "derived"
    pg.click("#graph-expand-all")
    assert not any(e["kind"] == "derived" for e in _painted(pg))


def test_density_hub_spokes_require_deliberate_attention(page_for: Any) -> None:
    pg = _tag_boundary(page_for)
    _toggle(pg)
    pg.mouse.move(*H.node_at(pg, "tag:focus"))
    _spokes(pg, 0)
    pg.mouse.move(1, 1)
    choose = pg.locator("#graph-tag-focus-picker")
    choose.click()
    pg.keyboard.press("End")
    pg.keyboard.press("Enter")
    _spokes(pg, 21)
    pg.click(".graph-sources [data-value=primary]")
    _spokes(pg, 0)
    pg.emulate_media(reduced_motion="reduce")
    pg.get_by_role("button", name="Fit the graph").click()
    _after_paint(pg)
    pg.mouse.move(*H.node_at(pg, "tag:focus"))
    _spokes(pg, 20)


def test_density_selected_by_touch(page_for: Any) -> None:
    page = page_for(has_touch=True)
    pg = page.pg
    H.open_tab(pg)
    _toggle(pg)
    pg.touchscreen.tap(*H.node_at(pg, H.ROOT_ID))
    assert len(_painted(pg)) == 6
    assert H.debug(pg)["selectedId"] == H.ROOT_ID


def test_density_search_only_reveals_links_after_the_jump(page_for: Any) -> None:
    pg = page_for(reduced_motion="reduce").pg
    H.open_tab(pg)
    _toggle(pg)
    pg.fill("#graph-search", "planning")
    pg.wait_for_function("document.querySelector('#graph-count').textContent === '3 matches'")
    assert len(_painted(pg)) == 3
    pg.fill("#graph-search", "vendor")
    pg.wait_for_function("document.querySelector('#graph-count').textContent === '1 match'")
    assert len(_painted(pg)) == 3
    pg.press("#graph-search", "Enter")
    [edge] = [e for e in _painted(pg) if e["kind"] == "derived"]
    assert edge["dst"] == H.nid(1) and edge["alpha"] == 1


def test_density_switch_visibility_tracks_available_edges(page_for: Any) -> None:
    graph = H.small_graph()
    pg = page_for(H.Api(graph={**graph, "edges": graph["edges"][:3]})).pg
    H.open_tab(pg)
    assert pg.is_hidden(SWITCH)
    pg.click(".graph-modes [data-value=plain]")
    pg.click(".graph-tags [data-value=small]")
    _toggle(pg)
    assert not any(e["kind"] == "tag" for e in _painted(pg))
    pg.click(".graph-tags [data-value=off]")
    _toggle(pg, False)
    assert pg.is_hidden(SWITCH)
    assert pg.evaluate("document.activeElement.id") == "graph-unconnected"


@pytest.mark.parametrize("width", [320, 375, 780])
def test_density_help_keeps_canvas_and_fit_stable_on_phone(page_for: Any, width: int) -> None:
    page = page_for(H.Api(graph=H.clique_graph(2200)), reduced_motion="reduce",
                    viewport={"width": width, "height": 812})
    pg = page.pg
    H.open_tab(pg)
    for choice in ("overview", "all-notes"):
        pg.click("#graph-" + choice)
        pg.wait_for_function(H.READY, timeout=60_000)
        _after_paint(pg)
        start = H.debug(pg)
        for enabled in (True, False):
            pg.click("#graph-filters-toggle")
            _toggle(pg, enabled)
            pg.click("#graph-filters-toggle")
            _after_paint(pg)
            end = H.debug(pg)
            assert end["h"] == start["h"]
            assert end["cam"] == start["cam"]
