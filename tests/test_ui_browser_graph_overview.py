"""GS-03 group navigation and scope. Every graph here is synthetic."""

from __future__ import annotations

from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_tab import (  # noqa: F401 (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser


def _api() -> H.Api:
    nodes = [H.node(H.nid(i), name, source="hidden" if i == 0 else "other",
                    tags=["topic"] if i in {1, 4} else [], community=i // 3 if i < 6 else None)
             for i, name in enumerate(["First hub", "Needle", "Second", "Third hub", "Fourth",
                                       "Fifth", "Alone"])]
    edges = [{"src": H.nid(a), "dst": H.nid(b), "kind": "wiki"}
             for a, b in [(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (0, 3), (1, 3)]]
    groups = [{"id": i, "size": 3, "hub_ids": [H.nid(i * 3), H.nid(i * 3 + 1)],
               "edge_counts": [{"to": 1 - i, "n": 2}]} for i in range(2)]
    return H.Api(graph=H.payload(nodes, edges, communities=groups))


def _open(page_for: Any, **kwargs: Any) -> Any:
    page = page_for(_api(), reduced_motion="reduce", **kwargs)
    pg = page.pg
    H.open_tab(pg)
    assert pg.is_visible("#graph-overview")
    pg.set_default_timeout(3500)
    pg.wait_for_function(H.READY)
    return page


def _after_paint(pg: Any) -> None:
    pg.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _ids(pg: Any) -> set[str]:
    return {n["id"] for n in H.debug(pg)["nodes"]}


def test_overview_default_edges_filters_and_ungrouped(page_for: Any) -> None:
    pg = _open(page_for).pg
    assert _ids(pg) == {"group:0", "group:1"}
    assert [e["count"] for e in H.debug(pg)["edges"]] == [2]
    pg.click('.graph-sources [data-value="other"]')
    assert [e["count"] for e in H.debug(pg)["edges"]] == [1]
    assert "First hub" not in str(H.debug(pg)["labels"])
    pg.check("#graph-unconnected")
    assert _ids(pg) == {"group:0", "group:1", H.nid(6)}
    pg.click("#graph-list-toggle")
    assert "First hub" not in pg.inner_text(".graph-list")
    assert "Alone" in pg.inner_text(".graph-list")


@pytest.mark.parametrize("key", ["Backspace", "Shift+Enter"])
def test_overview_keyboard_expand_and_restore(page_for: Any, key: str) -> None:
    pg = _open(page_for).pg
    pg.focus("#tab-graph .graph-host")
    pg.keyboard.press("ArrowRight")
    group = H.debug(pg)["focusedId"]
    assert group.startswith("group:")
    pg.keyboard.press("Enter")
    assert group not in _ids(pg) and len(_ids(pg)) == 4
    assert H.debug(pg)["focusedId"] in _ids(pg)
    pg.keyboard.press(key)
    assert H.debug(pg)["focusedId"] == group and group in _ids(pg)
    assert pg.is_visible("#tab-graph")
    assert "group:" not in pg.url


def test_overview_search_enter_reveals_member(page_for: Any) -> None:
    pg = _open(page_for).pg
    pg.fill("#graph-search", "Needle")
    pg.press("#graph-search", "Enter")
    assert pg.inner_text("#graph-count") == "1 match"
    assert H.debug(pg)["focusedId"] == H.nid(1)
    assert "group:0" not in _ids(pg) and "group:1" in _ids(pg)
    assert pg.locator("#tab-graph .graph-host").evaluate("e => e === document.activeElement")
    # Enter moves to the revealed note. Return to the end of the query to edit it.
    pg.press("#graph-search", "End")
    pg.press("#graph-search", "Backspace")
    assert pg.input_value("#graph-search") == "Needl"
    pg.click("#graph-collapse-all")
    assert len(_ids(pg)) == 2
    pg.click("#graph-expand-all")
    assert len(_ids(pg)) == 6
    pg.click("#graph-all-notes")
    pg.wait_for_function(H.READY)
    assert H.debug(pg)["forces"] is not None
    assert len(_ids(pg)) == 6


def test_overview_list_disclosure_keeps_focus_and_canvas_state(page_for: Any) -> None:
    page = _open(page_for)
    pg = page.pg
    pg.click("#graph-list-toggle")
    first = pg.locator('.graph-group-disclosure[data-id="0"]')
    assert "First hub" in first.inner_text()
    assert first.get_attribute("aria-expanded") == "false"
    assert first.locator('svg[data-icon="chevron-right"][aria-hidden="true"]').count() == 1
    first.press("Enter")
    assert first.locator('svg[data-icon="chevron-down"][aria-hidden="true"]').count() == 1
    assert first.get_attribute("aria-expanded") == "true"
    assert first.evaluate("b => b === document.activeElement")
    assert "Needle" in pg.inner_text(".graph-list")
    pg.click("#graph-list-toggle")
    assert "group:0" not in _ids(pg)
    pg.click('.graph-modes [data-value="plain"]')
    pg.wait_for_function(H.READY)
    assert len(_ids(pg)) == 6
    pg.click("#graph-overview")
    assert len(_ids(pg)) == 2
    pg.click('.graph-modes [data-value="global"]')
    assert "group:0" not in _ids(pg)
    assert page.api.requests.count("/api/graph") == 1


def test_overview_retains_individual_tag_membership(page_for: Any) -> None:
    pg = _open(page_for).pg
    pg.click('.graph-modes [data-value="plain"]')
    pg.click("#graph-overview")
    pg.click('.graph-tags [data-value="all"]')
    assert "tag:topic" in _ids(pg)
    pg.click("#graph-tag-focus-picker")
    pg.get_by_role("option", name="#topic").click()
    pg.click("#graph-list-toggle")
    pg.click("#graph-expand-all")
    assert "Needle" in pg.inner_text(".graph-list")
    assert "Fourth" in pg.inner_text(".graph-list")
    assert "Fifth" not in pg.inner_text(".graph-list")


def test_overview_real_fixture_and_single_edges(page_for: Any) -> None:
    api = H.Api(graph=H.clique_graph(2200))
    api.stubs["/api/graph?derived=strong"] = H.clique_graph(2200, derived="strong")
    pg = page_for(api).pg
    H.open_tab(pg)
    assert pg.is_visible("#graph-overview")
    assert len(_ids(pg)) == len(api.stubs["/api/graph"]["communities"])
    pg.click("#graph-derived-strong")
    pg.wait_for_selector('#graph-derived-strong[aria-pressed=true]:enabled')
    groups = api.stubs["/api/graph?derived=strong"]["communities"]
    expected = [e["n"] for g in groups for e in g["edge_counts"] if e["to"] > g["id"]]
    assert 1 in expected
    assert sorted(e["count"] for e in H.debug(pg)["edges"]) == sorted(expected)


def test_overview_paint_and_pan_budget(page_for: Any) -> None:
    from scripts.measure_graph_view import overview_trial

    pg = page_for(H.Api(graph=H.clique_graph(2200))).pg
    initial, expansion, fps = overview_trial(pg)
    assert 0 < initial <= 500
    assert 0 < expansion <= 500
    assert fps >= 20


def test_overview_touch_card_expands_and_collapses_without_note_request(page_for: Any) -> None:
    page = _open(page_for, viewport={"width": 375, "height": 800}, has_touch=True)
    pg = page.pg
    pg.touchscreen.tap(*H.node_at(pg, "group:0"))
    pg.get_by_role("button", name="Expand group").tap()
    assert H.debug(pg)["focusedId"] == H.nid(0)
    pg.get_by_role("button", name="Collapse group").tap()
    assert H.debug(pg)["focusedId"] == "group:0"
    assert not any("group" in req for req in page.api.requests)


def test_overview_selection_survives_and_disappears_with_source(page_for: Any) -> None:
    page = page_for(_api(), reduced_motion="reduce")
    pg = page.pg
    pg.evaluate("async id => { window.__store = await import('/static/js/store.js');"
                " window.__store.state.selectedId = id; }", H.nid(0))
    H.open_tab(pg)
    assert H.debug(pg)["rootId"] == "group:0"
    pg.mouse.click(*H.node_at(pg, "group:0"))
    assert H.debug(pg)["rootId"] == H.nid(0)
    pg.click('.graph-sources [data-value="other"]')
    assert H.debug(pg)["rootId"] is None
    assert not pg.is_visible(".graph-card")
    assert pg.evaluate("window.__store.state.selectedId") == H.nid(0)


def test_overview_discards_expansion_on_reassigned_membership(page_for: Any) -> None:
    page = _open(page_for)
    pg = page.pg
    pg.click("#graph-expand-all")
    body = page.api.stubs["/api/graph"]
    body["nodes"][2]["community"] = 1
    body["nodes"][5]["community"] = 0
    body["nodes"][0]["title"] = "New hub"
    pg.get_by_role("button", name="Reload the graph").click()
    pg.wait_for_selector('#graph-expand-all:enabled')
    assert _ids(pg) == {"group:0", "group:1"}
    pg.click("#graph-list-toggle")
    assert "First hub" not in pg.inner_text(".graph-list")
    assert "New hub" in pg.inner_text(".graph-list")
    del body["communities"]
    pg.get_by_role("button", name="Reload the graph").click()
    pg.wait_for_selector("#graph-overview", state="hidden")
    assert not pg.locator(".graph-group-disclosure").count()
    assert "New hub" in pg.inner_text(".graph-list")


def test_filtered_and_replaced_group_leaves_no_announced_title(page_for: Any) -> None:
    page = _open(page_for)
    pg = page.pg
    pg.click("#graph-list-toggle")
    button = pg.locator('.graph-group-disclosure[data-id="0"]')
    button.click()
    button.click()
    assert "First hub" in pg.inner_text('#tab-graph .graph-sr[aria-live]')
    pg.click('.graph-sources [data-value="other"]')
    assert "First hub" not in pg.text_content("#tab-graph")
    button.click()
    assert pg.inner_text('#tab-graph .graph-sr[aria-live]')
    page.api.stubs["/api/graph"] = H.payload([], [])
    pg.get_by_role("button", name="Reload the graph").click()
    pg.wait_for_selector("#graph-overview", state="hidden")
    assert not pg.inner_text('#tab-graph .graph-sr[aria-live]')


def test_dragged_group_keeps_its_anchor_while_another_expands(page_for: Any) -> None:
    pg = _open(page_for).pg
    x, y = H.node_at(pg, "group:1")
    pg.mouse.move(x, y)
    pg.mouse.down()
    pg.mouse.move(x - 70, y + 8, steps=8)
    pg.mouse.up()
    before = H.node_at(pg, "group:1")
    assert before != (x, y)
    pg.mouse.click(*H.node_at(pg, "group:0"))
    assert "group:0" not in _ids(pg)
    assert H.node_at(pg, "group:1") == pytest.approx(before, abs=1)


def test_overview_fits_groups_and_expanded_notes_through_resize(page_for: Any) -> None:
    pg = page_for(H.Api(graph=H.clique_graph(2200)), reduced_motion="reduce").pg
    H.open_tab(pg)
    for width in (1440, 375, 1440):
        pg.set_viewport_size({"width": width, "height": 900})
        for choice in ("collapse", "expand"):
            button = pg.locator(f"#graph-{choice}-all")
            if button.is_enabled():
                button.click()
            _after_paint(pg)
            info = H.debug(pg)
            assert info["nodes"] and 0.25 <= info["cam"]["k"] <= 1
            assert all(node["r"] <= node["x"] <= info["w"] - node["r"] and
                       node["r"] <= node["y"] <= info["h"] - node["r"]
                       for node in info["nodes"]), (choice, width)


def test_overview_no_canvas_list_can_expand_and_open_a_note(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    pg.evaluate("""() => {
      const getContext = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function(...args) {
        if (this.classList.contains('graph-canvas')) return null;
        return getContext.apply(this, args);
      };
    }""")
    pg.click('.tab[data-tab="graph"]')
    pg.locator('.graph-group-disclosure[data-id="0"]').click(timeout=5_000)
    pg.get_by_role("button", name="Needle", exact=True).click()
    pg.wait_for_selector("#tab-notes")
    assert f"/api/notes/{H.nid(1)}" in page.api.requests
    assert not page.errors


def test_busy_tag_focus_survives_overview_expansion(page_for: Any) -> None:
    nodes = [H.node(H.nid(i), f"Note {i}", community=0, tags=["busy"]) for i in range(21)]
    graph = H.payload(nodes, [], communities=[
        {"id": 0, "size": 21, "hub_ids": [H.nid(0), H.nid(1)], "edge_counts": []}
    ])
    pg = page_for(H.Api(graph), reduced_motion="reduce").pg
    H.open_tab(pg)
    pg.click('.graph-modes [data-value="plain"]')
    pg.click("#graph-overview")
    pg.click('.graph-tags [data-value="all"]')
    _after_paint(pg)
    edge, = H.debug(pg)["edges"]
    assert edge["count"] == 21 and edge["alpha"] is None
    pg.click("#graph-tag-focus-picker")
    pg.get_by_role("option", name="#busy").click()
    pg.click("#graph-expand-all")
    _after_paint(pg)
    info = H.debug(pg)
    assert info["focusedId"] == "tag:busy"
    assert len(info["edges"]) == 21 and all(e["alpha"] for e in info["edges"])
