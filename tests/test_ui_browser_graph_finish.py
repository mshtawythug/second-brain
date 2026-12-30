"""GS-13. Offer List for the delivered drawing. Keep the user's canvas."""
from __future__ import annotations

from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_overview import _after_paint
from tests.test_ui_browser_graph_tab import (  # noqa: F401 (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser
OFFER = ".graph-try-list"
HINT = ".graph-list-hint"
CAPTION = ".graph-table-caption"


def _drawing(count: int, lines: int) -> dict[str, Any]:
    nodes = [H.node(H.nid(i), f"Note {i}") for i in range(count)]
    # Directed rings guarantee that Show unconnected has no effect here.
    edges = [{"src": H.nid(i % count), "dst": H.nid((i + i // count + 1) % count),
              "kind": "wiki"} for i in range(lines)]
    return H.payload(nodes, edges)


@pytest.mark.parametrize(("count", "lines", "offer"), [
    (1499, 4999, False), (1500, 5000, False), (1501, 5000, True),
    (180, 4999, False), (180, 5000, False), (180, 5001, True), (1501, 5001, True),
])
def test_list_offer_strict_boundaries(
    page_for: Any, count: int, lines: int, offer: bool,
) -> None:
    page = page_for(H.Api(graph=_drawing(count, lines)), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    info = H.debug(pg)
    assert (len(info["nodes"]), len(info["edges"])) == (count, lines)
    assert pg.is_visible(OFFER) == offer
    if offer:
        hint = pg.inner_text(HINT)
        assert f"{count:,} nodes" in hint and f"{lines:,} lines" in hint
    assert not pg.is_visible(CAPTION)


@pytest.mark.parametrize("width", [320, 1440])
def test_list_offer_focus_and_restore(page_for: Any, width: int) -> None:
    page = page_for(H.Api(graph=_drawing(180, 5001)), reduced_motion="reduce",
                    viewport={"width": width, "height": 900}, has_touch=width == 320)
    pg = page.pg
    H.open_tab(pg)
    _after_paint(pg)
    requests = page.api.requests.copy()
    before = H.debug(pg)
    assert pg.is_visible(OFFER)
    if width == 320:
        pg.tap(OFFER)
    else:
        pg.focus(OFFER)
        pg.keyboard.press("Space")
    assert pg.locator(CAPTION).evaluate("""el => {
      const r=el.getBoundingClientRect();
      return el===document.activeElement && r.top>=0 && r.bottom<=innerHeight;
    }""")
    assert not pg.is_visible(OFFER)
    pg.keyboard.press("Tab")
    assert pg.evaluate("document.activeElement.matches('.graph-link')")
    pg.keyboard.press("Escape")
    assert pg.is_visible(OFFER)
    assert pg.evaluate("document.activeElement.id==='graph-list-toggle'")
    assert not pg.is_visible(CAPTION)
    _after_paint(pg)
    assert H.debug(pg)["cam"] == before["cam"]
    assert page.api.requests == requests


def test_extra_links_are_counted_only_at_rest(page_for: Any) -> None:
    graph = _drawing(180, 5001)
    graph["edges"][-1].update(kind="derived", rule="shared_thread", weight=0.8)
    page = page_for(H.Api(graph=graph), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    assert pg.is_visible(OFFER)
    pg.focus("#graph-focus-links")
    pg.keyboard.press("Space")
    assert not pg.is_visible(OFFER)
    x, y = H.node_at(pg, graph["edges"][-1]["src"])
    pg.mouse.move(x, y)
    _after_paint(pg)
    assert not pg.is_visible(OFFER)
    pg.keyboard.press("Space")
    assert pg.is_visible(OFFER)


@pytest.mark.parametrize("mode", ["global", "plain", "workbench"])
def test_list_hint_tracks_filtered_drawing(page_for: Any, mode: str) -> None:
    graph = _drawing(180, 5000)
    graph["nodes"].append(H.node(H.nid(180), "Older item", date="2000-01-01", tier="ingested"))
    graph["total_nodes"] += 1
    graph["edges"].append({"src": H.nid(0), "dst": H.nid(180), "kind": "wiki"})
    for n in graph["nodes"][:-1]:
        n["date"] = None
    api = H.Api(graph=graph)
    api.stubs["/api/graph?derived=all"] = graph
    page = page_for(api, reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    pg.click(f".graph-modes [data-value={mode}]")
    pg.wait_for_function(H.READY)
    assert pg.is_visible(OFFER)
    if mode != "workbench":
        pg.click('.graph-when [data-value="30d"]')
        assert len(H.debug(pg)["edges"]) == 5000
        assert not pg.is_visible(OFFER)
        pg.click('.graph-when [data-value="any"]')
        assert pg.is_visible(OFFER)
    pg.click(".graph-tiers [data-value=vault]")
    assert len(H.debug(pg)["edges"]) == 5000
    assert not pg.is_visible(OFFER)
    pg.click(".graph-tiers [data-value=vault]")
    assert pg.is_visible(OFFER)


def test_list_hint_counts_projected_lines(page_for: Any) -> None:
    graph = _drawing(180, 5001)
    for n in graph["nodes"]:
        n["community"] = 0
    graph["communities"] = [
        {"id": 0, "size": 180, "hub_ids": [H.nid(0), H.nid(1)], "edge_counts": []},
    ]
    page = page_for(H.Api(graph=graph), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    assert not pg.is_visible(OFFER)
    pg.click("#graph-expand-all")
    assert pg.is_visible(OFFER)
    pg.click(OFFER)
    assert pg.evaluate("document.activeElement.matches('.graph-table-caption')")
    assert "Groups by size" in pg.inner_text(CAPTION)
    pg.keyboard.press("Escape")
    pg.click("#graph-collapse-all")
    assert not pg.is_visible(OFFER)
    pg.click("#graph-all-notes")
    assert pg.is_visible(OFFER)


def test_no_large_graph_hint_when_only_list_is_available(page_for: Any) -> None:
    page = page_for(H.Api(graph=_drawing(180, 5001)))
    pg = page.pg
    pg.evaluate("""() => {
      const get = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function(...args) {
        return this.classList.contains('graph-canvas') ? null : get.apply(this,args);
      };
    }""")
    pg.click('.tab[data-tab="graph"]')
    pg.wait_for_selector(".graph-table .graph-link")
    assert not pg.is_visible(OFFER)


def test_crowded_rail_uses_both_sides_without_moving_notes(page_for: Any) -> None:
    from tests.test_ui_browser_graph_rail import (
        CARD,
        NEIGHBOURS,
        RAIL,
        RailApi,
        _debug,
        _node_at,
        _open,
        _until,
    )

    def crowded(depth: int) -> dict[str, Any]:
        result = H.local_graph(depth)
        if depth >= 2:
            for i in range(1, 24):
                more = H.nid(200 + i)
                result["nodes"].append(H.node(more, f"Collection {i}", distance=2))
                result["edges"].append({"src": H.nid(101 + i % 12), "dst": more, "kind": "wiki"})
                result["edges"].append({"src": H.nid(200), "dst": more, "kind": "embed"})
            result["total_nodes"] = len(result["nodes"])
        return result

    page = page_for(RailApi(local=crowded), reduced_motion="reduce")
    pg = page.pg
    _open(page)
    pg.click(f'{CARD} .rail-graph-chip[data-value="2"]')
    pg.mouse.move(1, 1)
    _until(page, f"async () => {RAIL}.debug().nodes.length === 37")
    _after_paint(pg)
    info = _debug(page)
    labels = info["labels"]
    direct = {a["id"] for a in labels} & NEIGHBOURS
    assert len(direct) >= 8
    for i, a in enumerate(labels):
        pad = a["haloWidth"] / 2
        assert pad <= a["x0"] and a["x1"] + pad <= info["w"]
        assert pad <= a["y0"] and a["y1"] + pad <= info["h"]
        for b in labels[:i]:
            gap = pad + b["haloWidth"] / 2
            assert max(a["x0"] - b["x1"], b["x0"] - a["x1"],
                       a["y0"] - b["y1"], b["y0"] - a["y1"]) >= gap
    hidden = next(n["id"] for n in info["nodes"]
                  if n["id"] not in {a["id"] for a in labels})
    pg.mouse.move(*_node_at(page, hidden))
    _until(page, f"async id => {RAIL}.debug().hoveredId === id", hidden, 5)
    _after_paint(pg)
    assert hidden in {a["id"] for a in _debug(page)["labels"]}
    pg.mouse.move(1, 1)
    _until(page, f"async () => !{RAIL}.debug().hoveredId")
    _after_paint(pg)
    assert labels == _debug(page)["labels"]
    assert info["nodes"] == _debug(page)["nodes"]


def test_single_resting_line_with_isolates(page_for: Any) -> None:
    page = page_for(H.Api(graph=_drawing(1501, 1)), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    assert not pg.is_visible(OFFER)
    pg.focus("#graph-unconnected")
    pg.keyboard.press("Space")
    assert pg.is_visible(OFFER)
    assert "1 line at rest" in pg.inner_text(HINT)


def test_retired_offer_cannot_open_list(page_for: Any) -> None:
    page = page_for(H.Api(graph=_drawing(180, 5001)), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    assert pg.is_visible(OFFER)
    pg.click('.tab[data-tab=notes]')
    pg.eval_on_selector(OFFER, "button => button.click()")
    pg.click('.tab[data-tab=graph]')
    pg.wait_for_function(H.READY)
    assert pg.is_visible(OFFER)
    held: list[Any] = []
    pg.route("**/api/graph", lambda route: held.append(route))
    with pg.expect_request("**/api/graph"):
        pg.get_by_role("button", name="Reload the graph").click()
    assert not pg.is_visible(OFFER)
    pg.eval_on_selector(OFFER, "button => button.click()")
    assert not pg.is_visible(CAPTION)
    held[0].fulfill(json=_drawing(180, 5000))
    pg.wait_for_selector(".graph-root[aria-busy=false]")
    assert not pg.is_visible(OFFER)
    assert not pg.is_visible(CAPTION)


def test_workbench_hint_ignores_off_canvas_counts(page_for: Any) -> None:
    from tests.test_ui_browser_workbench import _SCORE, _capped, _open, _score, _wait_result

    api = _capped()
    api.stubs["/api/graph?derived=all"].update(
        total_nodes=1800, truncated_nodes=1793, truncated_edges=6000,
    )
    api.stubs[_SCORE] = _score(visible_nodes=1600, visible_edges=5900)
    pg = _open(page_for(api))
    _wait_result(pg, "notes")
    assert not pg.is_visible(OFFER)
    assert "5900" in pg.inner_text(".graph-lens-status").replace(",", "")


def test_plain_collapsed_spokes_and_focus_do_not_trigger_the_hint(page_for: Any) -> None:
    graph = _drawing(180, 4980)
    for n in graph["nodes"][:21]:
        n["tags"] = ["busy"]
    for n in graph["nodes"][:20]:
        n["tags"].append("small")
    page = page_for(H.Api(graph=graph), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    pg.click(".graph-modes [data-value=plain]")
    pg.click(".graph-tags [data-value=all]")
    pg.wait_for_function(H.READY)
    _after_paint(pg)
    info = H.debug(pg)
    assert len(info["edges"]) == 5021 and info["paintedEdges"] == 5000
    assert not pg.is_visible(OFFER)
    pg.evaluate("""() => {
      const picker = document.querySelector('#graph-tag-focus');
      picker.value='tag:busy';
      picker.dispatchEvent(new Event('change'));
    }""")
    _after_paint(pg)
    assert H.debug(pg)["paintedEdges"] == 5021
    assert not pg.is_visible(OFFER)
