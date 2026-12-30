"""GS-04. Test the actual canvas boxes against the 2,200-note synthetic fixture."""
from __future__ import annotations

from itertools import combinations
from math import hypot
from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_overview import _after_paint, _api
from tests.test_ui_browser_graph_tab import (  # noqa: F401 (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser


def _open(page_for: Any, width: int, mode: str, *, scale: int = 1) -> Any:
    page = page_for(H.Api(H.clique_graph(2200)), reduced_motion="reduce", device_scale_factor=scale,
                    viewport={"width": width, "height": 812 if width <= 430 else 920})
    pg = page.pg
    H.open_tab(pg)
    if mode == "plain":
        pg.click('.graph-modes [data-value="plain"]')
        pg.click("#graph-overview")
    _after_paint(pg)
    return page


def _bounds(pg: Any) -> dict[str, Any]:
    _after_paint(pg)
    info = H.debug(pg)
    width, height = info["w"], info["h"]
    assert info["nodes"] and width > 0 and height > 0
    for n in info["nodes"]:
        assert n["r"] <= n["x"] <= width - n["r"], (width, n)
        assert n["r"] <= n["y"] <= height - n["r"], (height, n)
    return info


def _fit(pg: Any) -> None:
    pg.mouse.move(4, 4)
    pg.get_by_role("button", name="Fit the graph").click()
    info = _bounds(pg)
    labels = info["labels"]
    groups = {n["id"] for n in info["nodes"] if n["id"].startswith("group:")}
    visible = {label["id"] for label in labels}
    assert groups and visible <= groups
    assert len(visible) * 5 >= len(groups) * 4, (info["w"], len(visible), len(groups))
    assert len({label["text"] for label in labels}) == len(labels)
    for label in labels:
        halo = label["haloWidth"] / 2
        assert halo <= label["x0"] < label["x1"] <= info["w"] - halo + 1e-6
        assert halo <= label["y0"] < label["y1"] <= info["h"] - halo + 1e-6
        assert label["size"] >= 11 and label["alpha"] >= 0.7
        assert "+" in label["text"] and any(c.isalpha() for c in label["text"])
    for a, b in combinations(labels, 2):
        margin = (a["haloWidth"] + b["haloWidth"]) / 2 - 1e-6
        assert (a["x1"] + margin <= b["x0"] or b["x1"] + margin <= a["x0"]
                or a["y1"] + margin <= b["y0"] or b["y1"] + margin <= a["y0"]), (a, b)


@pytest.mark.parametrize("mode", ["global", "plain"])
def test_graph_detail_fit_fraction_resize_and_largest(page_for: Any, mode: str) -> None:
    page = _open(page_for, 375, mode)
    pg = page.pg
    for width in (320, 375, 1024, 1280, 1440, 1680, 1920, 2560):
        pg.set_viewport_size({"width": width, "height": 812 if width <= 375 else 920})
        _fit(pg)
    pg.click("#graph-list-toggle")
    pg.locator(".graph-group-disclosure").first.click()
    pg.click("#graph-list-toggle")
    for width in (1440, 375, 320):
        pg.set_viewport_size({"width": width, "height": 812 if width <= 375 else 920})
        _fit(pg)
    assert not page.errors


def test_graph_detail_plain_off_and_on_key(page_for: Any) -> None:
    pg = page_for(_api(), reduced_motion="reduce").pg
    H.open_tab(pg)
    pg.click('.graph-modes [data-value="plain"]')
    pg.click("#graph-overview")
    pg.click("#graph-expand-all")
    legend = pg.locator("#tab-graph .graph-legend")
    assert "Tag" not in legend.inner_text()
    pg.click('.graph-tags [data-value="all"]')
    assert "Tag" in legend.inner_text()
    pg.click('.graph-tags [data-value="off"]')
    assert "Tag" not in legend.inner_text()


def test_graph_detail_legend_notice_and_card_outside_canvas(page_for: Any) -> None:
    api = _api()
    api.stubs["/api/graph"]["derived_built"] = False
    page = page_for(api, viewport={"width": 375, "height": 812}, reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    pg.focus("#tab-graph .graph-host")
    pg.keyboard.press("ArrowRight")
    pg.keyboard.press("Enter")
    _after_paint(pg)
    bounds = pg.evaluate("""() => ['host','legend','notice','card'].map(k => {
      const r = document.querySelector('#tab-graph .graph-' + k).getBoundingClientRect();
      return [r.top, r.bottom];
    })""")
    host, legend, notice, card = bounds
    assert legend[0] < legend[1] <= host[0]
    assert host[1] <= card[0] < card[1]
    if notice[0] != notice[1]:
        assert host[1] <= notice[0] < notice[1]
    assert not page.errors


def test_graph_detail_expanded_zoom_progression_and_keyboard_reset(page_for: Any) -> None:
    page = _open(page_for, 1440, "global", scale=2)
    pg = page.pg
    pg.click("#graph-expand-all")
    initial = _bounds(pg)
    assert not initial["labels"]
    pg.focus("#tab-graph .graph-host")
    for _ in range(5):
        pg.keyboard.press("+")
    _after_paint(pg)
    zoomed = H.debug(pg)
    assert zoomed["cam"]["k"] > initial["cam"]["k"]
    assert zoomed["labels"] and all(lab["size"] >= 11 for lab in zoomed["labels"])
    assert len({lab["text"] for lab in zoomed["labels"]}) == len(zoomed["labels"])
    pg.keyboard.press("0")
    assert not _bounds(pg)["labels"]
    pg.keyboard.press("ArrowRight")
    _after_paint(pg)
    focused = H.debug(pg)
    assert focused["focusedId"] in {lab["id"] for lab in focused["labels"]}
    assert not page.errors


@pytest.mark.parametrize("mode", ["global", "plain"])
def test_graph_detail_all_notes_clique_fits_at_minimum_zoom(page_for: Any, mode: str) -> None:
    page = _open(page_for, 375, mode)
    pg = page.pg
    pg.click("#graph-all-notes")
    pg.wait_for_function(H.READY, timeout=60_000)
    for width in (375, 1440):
        pg.set_viewport_size({"width": width, "height": 812})
        info = _bounds(pg)
        assert 0.25 <= info["cam"]["k"] <= 1
        assert info["forces"] is not None
    assert not page.errors


def test_graph_detail_focus_names_compacted_hub_and_search_target(page_for: Any) -> None:
    api = _api()
    title = "Guide to the instruments in the northern observatory " * 3
    api.stubs["/api/graph"]["nodes"][0]["title"] = title.strip()
    page = page_for(api, reduced_motion="reduce", viewport={"width": 375, "height": 812})
    pg = page.pg
    H.open_tab(pg)
    _after_paint(pg)
    pg.mouse.move(*H.node_at(pg, "group:0"))
    _after_paint(pg)
    assert title.strip() in pg.inner_text("#tab-graph .graph-tooltip")
    pg.mouse.move(1, 1)
    pg.fill("#graph-search", "Needle")
    pg.press("#graph-search", "Enter")
    _after_paint(pg)
    info = H.debug(pg)
    assert info["focusedId"] == H.nid(1)
    assert "Needle" in pg.inner_text('#tab-graph .graph-sr[aria-live]')
    assert info["focusedId"] in {lab["id"] for lab in info["labels"]}
    assert not page.errors


def test_graph_detail_focus_ring_clears_all_label_halos(page_for: Any) -> None:
    page = _open(page_for, 375, "global")
    pg = page.pg
    pg.focus("#tab-graph .graph-host")
    for key in ("ArrowRight", "ArrowDown", "Enter", "Backspace"):
        pg.keyboard.press(key)
        _after_paint(pg)
        info = H.debug(pg)
        node = next(n for n in info["nodes"] if n["id"] == info["focusedId"])
        for label in info["labels"]:
            halo = label["haloWidth"] / 2
            dx = max(0, label["x0"] - node["x"] - halo, node["x"] - label["x1"] - halo)
            dy = max(0, label["y0"] - node["y"] - halo, node["y"] - label["y1"] - halo)
            assert hypot(dx, dy) >= node["r"] + 4.5 - 1e-6, (label, node)


def test_graph_detail_wide_metrics_at_smallest_canvas(page_for: Any) -> None:
    # System UI text can be considerably wider on Linux. Measure the actual
    # fixed-width family at the minimum height the docked canvas reserves.
    page = page_for(H.Api(H.clique_graph(2200)), reduced_motion="reduce",
                    viewport={"width": 320, "height": 700})
    pg = page.pg
    pg.add_style_tag(content=".graph-stage[data-detail] .graph-host {"
                     "font-family: monospace; max-height: 18rem; }")
    H.open_tab(pg)
    _fit(pg)
    pg.click("#graph-list-toggle")
    pg.locator(".graph-group-disclosure").first.click()
    pg.click("#graph-list-toggle")
    _fit(pg)
    assert not page.errors
