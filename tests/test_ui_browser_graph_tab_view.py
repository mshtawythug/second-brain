"""The Graph tab's canvas view in a real browser: the §2.11b BT rows on the camera,
hover, search, session state, colour and sizing (U2-02 §2.4–§2.6; PR-S S8).

The companion of ``tests/test_ui_browser_graph_tab.py``, split out so neither
file passes the 800-line ceiling; it reuses that module's page fixtures. State is
read from the view's ``debug()`` snapshot (``currentView().debug()``) and from the
DOM and ``localStorage``; canvas pixels are never compared. Synthetic data only.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_tab import (  # noqa: F401  (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_FADE = 0.2
_K_MIN, _K_MAX = 0.25, 4.0
#: 1.25 ** 20 > 16 = 4 / 0.25: enough presses to cross the whole extent.
_PRESSES = 20


def _cam(pg: Any) -> dict[str, float]:
    cam: dict[str, float] = H.debug(pg)["cam"]
    return cam


_BIND = ("async () => { window.__graphView ="
         " (await import('/static/js/graph_tab.js')).currentView(); }")


def _wait_view(pg: Any, predicate: str, arg: Any = None) -> None:
    """Poll a SYNCHRONOUS predicate over ``d`` (the view's debug snapshot).

    ``wait_for_function`` does not await a returned promise (a promise is truthy),
    so the view is bound to ``window`` first and read synchronously.
    """
    pg.evaluate(_BIND)
    pg.wait_for_function(
        f"(arg) => {{ const d = window.__graphView.debug(); return {predicate}; }}",
        arg=arg, timeout=10_000)


def _wait_cam(pg: Any, predicate: str) -> None:
    """Wait (out any camera tween) until ``predicate`` holds for ``cam``."""
    _wait_view(pg, f"(cam => {predicate})(d.cam)")


def _open_note(pg: Any, note_id: str) -> None:
    pg.evaluate("async (id) => { window.__store = await import('/static/js/store.js');"
                " (await import('/static/js/inspector.js')).openNote(id); }", note_id)
    pg.wait_for_function("(id) => window.__store.state.selectedId === id", arg=note_id)


def _fill_of(pg: Any, node_id: str) -> str:
    (found,) = [n for n in H.debug(pg)["nodes"] if n["id"] == node_id]
    fill: str = found["fill"]
    return fill


# ---------------------------------------------------------- row 3: rest ---
def test_no_frames_are_drawn_at_rest(page_for: Any) -> None:
    """Row 3: pre-settle, recentre, stop — once laid out, nothing redraws while idle."""
    page = page_for()
    H.open_tab(page.pg)
    page.pg.wait_for_timeout(300)  # let the post-layout frame land
    before = H.debug(page.pg)["draws"]

    page.pg.wait_for_timeout(1_000)

    assert H.debug(page.pg)["draws"] == before


# ----------------------------------------------------------- row 4: fit ---
def _inside_padding(info: dict[str, Any]) -> bool:
    w, h = info["w"], info["h"]
    return all(0.12 * w - 1 <= n["x"] <= 0.88 * w + 1 and 0.12 * h - 1 <= n["y"] <= 0.88 * h + 1
               for n in info["nodes"])


def test_the_initial_fit_pads_12_percent_and_never_zooms_past_one(page_for: Any) -> None:
    """Row 4: every node inside the 12% margin, zoom ≤ 1.0; Fit and `0` refit."""
    page = page_for()
    H.open_tab(page.pg)
    first = H.debug(page.pg)

    assert first["cam"]["k"] <= 1.0
    assert _inside_padding(first), first["nodes"]

    page.pg.click('#tab-graph .graph-tool[aria-label="Zoom in"]')
    page.pg.click('#tab-graph .graph-tool[aria-label="Zoom in"]')
    _wait_cam(page.pg, "cam.k > 1.2")
    page.pg.click('#tab-graph .graph-tool[aria-label="Fit the graph"]')
    _wait_cam(page.pg, f"Math.abs(cam.k - {first['cam']['k']}) < 1e-6")
    assert _inside_padding(H.debug(page.pg))

    page.pg.focus("#tab-graph .graph-host")
    page.pg.keyboard.press("+")
    _wait_cam(page.pg, f"cam.k > {first['cam']['k']} * 1.2")
    page.pg.keyboard.press("0")
    _wait_cam(page.pg, f"Math.abs(cam.k - {first['cam']['k']}) < 1e-6")


def test_a_graph_larger_than_the_pane_fits_edge_to_edge_at_12_percent(page_for: Any) -> None:
    """Row 4: when the fit is not capped at 1.0, the outermost node sits ON the
    12% margin (the binding axis), not merely inside it."""
    page = page_for(H.Api(graph=H.big_graph(200, 400)))
    H.open_tab(page.pg)
    info = H.debug(page.pg)
    w, h = info["w"], info["h"]
    xs = [n["x"] for n in info["nodes"]]
    ys = [n["y"] for n in info["nodes"]]

    assert info["cam"]["k"] < 1.0
    assert _inside_padding(info)
    on_x = abs(min(xs) - 0.12 * w) < 1 and abs(max(xs) - 0.88 * w) < 1
    on_y = abs(min(ys) - 0.12 * h) < 1 and abs(max(ys) - 0.88 * h) < 1
    assert on_x or on_y, (min(xs), max(xs), min(ys), max(ys), w, h)


# ---------------------------------------------------------- row 5: zoom ---
def test_zoom_is_clamped_to_a_quarter_and_four_by_wheel_buttons_and_keys(
        page_for: Any) -> None:
    """Row 5: the extent [0.25, 4] holds for the wheel, the buttons and the keys."""
    page = page_for()
    H.open_tab(page.pg)
    box = page.pg.eval_on_selector("#tab-graph .graph-canvas",
                                   "c => { const r = c.getBoundingClientRect();"
                                   " return [r.x + r.width / 2, r.y + r.height / 2]; }")
    page.pg.mouse.move(box[0], box[1])

    for _ in range(12):
        page.pg.mouse.wheel(0, -800)
    _wait_cam(page.pg, f"cam.k === {_K_MAX}")
    for _ in range(12):
        page.pg.mouse.wheel(0, 800)
    _wait_cam(page.pg, f"cam.k === {_K_MIN}")

    for _ in range(_PRESSES):
        page.pg.click('#tab-graph .graph-tool[aria-label="Zoom in"]')
    _wait_cam(page.pg, f"cam.k === {_K_MAX}")
    for _ in range(_PRESSES):
        page.pg.click('#tab-graph .graph-tool[aria-label="Zoom out"]')
    _wait_cam(page.pg, f"cam.k === {_K_MIN}")

    page.pg.focus("#tab-graph .graph-host")
    for _ in range(_PRESSES):
        page.pg.keyboard.press("+")
    _wait_cam(page.pg, f"cam.k === {_K_MAX}")
    for _ in range(_PRESSES):
        page.pg.keyboard.press("-")
    _wait_cam(page.pg, f"cam.k === {_K_MIN}")


# --------------------------------------------------------- row 16: hover ---
def test_hover_keeps_the_neighbourhood_and_lights_only_incident_edges(page_for: Any) -> None:
    """Row 16: the hovered node and its neighbours stay; the rest fade to 0.2; only
    incident edges are lit (in --accent); the rest drop to a fifth of their alpha."""
    page = page_for()
    H.open_tab(page.pg)
    target = H.nid(2)  # Budget Review: linked to the root only
    x, y = H.node_at(page.pg, target)

    page.pg.mouse.move(x, y)
    _wait_view(page.pg, "d.hoveredId === arg", target)
    info = H.debug(page.pg)

    alpha = {n["id"]: n["alpha"] for n in info["nodes"]}
    assert alpha[target] == 1 and alpha[H.ROOT_ID] == 1
    assert {a for i, a in alpha.items() if i not in {target, H.ROOT_ID}} == {_FADE}
    lit = {(e["src"], e["dst"]): e["lit"] for e in info["edges"]}
    assert [k for k, v in lit.items() if v == "active"] == [(H.ROOT_ID, target)]
    assert all(v == "dim" for k, v in lit.items() if k != (H.ROOT_ID, target))

    page.pg.mouse.move(2, 2)
    assert {n["alpha"] for n in H.debug(page.pg)["nodes"]} == {1}


# -------------------------------------------------------- row 23: jump ---
def _jump_graph() -> dict[str, Any]:
    ids = [H.nid(i) for i in range(1, 5)]
    nodes = [
        H.node(ids[0], "Quarterly budget"),             # "budget" at 10
        H.node(ids[1], "Budget Review"),                # "budget" at 0: the target
        H.node(ids[2], "Lonely idea", tags=["zeta"]),   # tag-only for "zeta"
        H.node(ids[3], "Retro"),
    ]
    edges = [{"src": ids[0], "dst": ids[1], "kind": "wiki"},
             {"src": ids[1], "dst": ids[2], "kind": "wiki"},
             {"src": ids[2], "dst": ids[3], "kind": "wiki"}]
    return H.payload(nodes, edges)


def test_enter_jumps_to_the_earliest_title_match_and_zooms_to_two(page_for: Any) -> None:
    """Row 23: Enter centres, zooms 2× and focuses the title match with the lowest
    substring index; a tag-only match is never a jump target."""
    page = page_for(H.Api(graph=_jump_graph()))
    H.open_tab(page.pg)
    before = _cam(page.pg)

    page.pg.fill("#graph-search", "zeta")
    page.pg.press("#graph-search", "Enter")
    page.pg.wait_for_timeout(400)
    assert H.debug(page.pg)["focusedId"] is None
    assert _cam(page.pg) == before

    page.pg.fill("#graph-search", "budget")
    page.pg.press("#graph-search", "Enter")
    _wait_cam(page.pg, "cam.k === 2")
    info = H.debug(page.pg)
    (hit,) = [n for n in info["nodes"] if n["id"] == H.nid(2)]

    assert info["focusedId"] == H.nid(2)
    assert abs(hit["x"] - info["w"] / 2) < 1 and abs(hit["y"] - info["h"] / 2) < 1


# ----------------------------------------------- row 24: search lifetime ---
def test_search_survives_a_chip_change_and_clears_on_navigation(page_for: Any) -> None:
    """Row 24: a chip change keeps the query (re-counted over what is shown); opening
    a note clears it."""
    page = page_for()
    H.open_tab(page.pg)
    page.pg.fill("#graph-search", "planning")
    page.pg.wait_for_function(
        "() => document.getElementById('graph-count').textContent === '3 matches'")

    page.pg.click('#tab-graph .graph-tiers [data-value="vault"]')

    assert page.pg.input_value("#graph-search") == "planning"
    assert page.pg.inner_text("#graph-count") == "2 matches"  # Retro Notes is ingested
    assert set(H.debug(page.pg)["searchMatches"] or []) >= {H.ROOT_ID, H.nid(5)}

    _open_note(page.pg, H.ROOT_ID)
    page.pg.click('.tab[data-tab="graph"]')
    page.pg.wait_for_function(H.READY)

    assert page.pg.input_value("#graph-search") == ""
    assert page.pg.inner_text("#graph-count") == ""
    assert H.debug(page.pg)["searchMatches"] is None


# ------------------------------------------------ row 28: chip session ---
def test_chip_selections_survive_leaving_the_tab_and_opening_a_note(page_for: Any) -> None:
    """Row 28: chips are session state: away to Notes, a note opened, and back."""
    page = page_for()
    H.open_tab(page.pg)
    page.pg.click('#tab-graph .graph-tiers [data-value="vault"]')
    page.pg.click('#tab-graph .graph-sources [data-value="manual"]')
    shown = {n["id"] for n in H.debug(page.pg)["nodes"]}

    page.pg.click('.tab[data-tab="notes"]')
    _open_note(page.pg, H.ROOT_ID)
    page.pg.click('.tab[data-tab="graph"]')
    page.pg.wait_for_function(H.READY)

    for row, value in (("graph-tiers", "vault"), ("graph-sources", "manual")):
        assert page.pg.get_attribute(f'#tab-graph .{row} [data-value="{value}"]',
                                     "aria-pressed") == "true"
    assert {n["id"] for n in H.debug(page.pg)["nodes"]} == shown


# ------------------------------------------------------ row 30: visited ---
def test_plain_colours_notes_visited_before_the_graph_ever_loaded(page_for: Any) -> None:
    """Row 30: a note opened before the Graph tab was first shown is visited; Plain
    colours visited notes --ink-muted and the rest --graph-dim; the list keeps the
    newest 500 ids and no titles."""
    page = page_for()
    older = [f"c0000000-0000-4000-8000-{i:012d}" for i in range(600)]
    page.pg.evaluate("(ids) => localStorage.setItem('brain-ui-graph-visited',"
                     " JSON.stringify(ids))", [H.nid(2), *older])
    assert not any("graph_tab" in u for u in page.static)

    _open_note(page.pg, H.ROOT_ID)
    page.pg.wait_for_function(
        "(id) => (JSON.parse(localStorage.getItem('brain-ui-graph-visited')) || [])[0] === id",
        arg=H.ROOT_ID)
    raw = page.pg.evaluate("localStorage.getItem('brain-ui-graph-visited')")
    stored = json.loads(raw)

    assert not any("graph_tab" in u for u in page.static), "recorded without the graph"
    assert len(stored) == 500 and stored[:2] == [H.ROOT_ID, H.nid(2)]
    assert all(_UUID.match(i) for i in stored)
    assert "Planning Sync" not in raw

    H.open_tab(page.pg)
    page.pg.click('#tab-graph .graph-modes [data-value="plain"]')
    page.pg.wait_for_function(H.READY)

    assert _fill_of(page.pg, H.ROOT_ID) == "--accent"   # the open note
    assert _fill_of(page.pg, H.nid(2)) == "--ink-muted"
    assert _fill_of(page.pg, H.nid(4)) == "--graph-dim"


# ------------------------------------------------- rows 32/33: colours ---
def _source_graph() -> dict[str, Any]:
    """Ten sources with distinct counts: s0 most frequent … s9 least."""
    nodes = [H.node(H.ROOT_ID, "Planning Sync", source="s0")]
    n = 1
    for rank in range(10):
        for _ in range(12 - rank - (1 if rank == 0 else 0)):
            nodes.append(H.node(H.nid(n), f"Synthetic {n}", source=f"s{rank}"))
            n += 1
    edges = [{"src": H.ROOT_ID, "dst": x["id"], "kind": "wiki"} for x in nodes[1:]]
    return H.payload(nodes, edges)


def test_colour_by_source_ranks_eight_sources_and_the_rest_are_other(page_for: Any) -> None:
    """Rows 32/33: --source-1…8 go to the eight most frequent sources, the rest share
    --source-other and the legend says "Other"; the current note stays --accent."""
    page = page_for(H.Api(graph=_source_graph()))
    _open_note(page.pg, H.ROOT_ID)
    H.open_tab(page.pg)
    assert _fill_of(page.pg, H.nid(1)) == "--tier-vault"

    page.pg.click('#tab-graph .graph-colour [data-value="source"]')
    fills: dict[str, set[str]] = {}
    graph = _source_graph()
    by_id = {x["id"]: x["source"] for x in graph["nodes"]}
    for n in H.debug(page.pg)["nodes"]:
        fills.setdefault(by_id[n["id"]], set()).add(n["fill"])

    assert fills.pop("s0") == {"--accent", "--source-1"}  # the root is s0
    for rank in range(1, 8):
        assert fills[f"s{rank}"] == {f"--source-{rank + 1}"}
    assert fills["s8"] == fills["s9"] == {"--source-other"}
    assert "Other" in page.pg.inner_text("#tab-graph .graph-legend")


# -------------------------------------------------------- row 41: theme ---
def test_a_theme_switch_re_reads_the_colours_without_a_reload(page_for: Any) -> None:
    """Row 41: flipping data-theme re-resolves every token the canvas paints with."""
    page = page_for(color_scheme="light")
    page.pg.evaluate("document.documentElement.dataset.theme = 'light'")
    H.open_tab(page.pg)
    light = H.debug(page.pg)["colours"]
    draws = H.debug(page.pg)["draws"]

    page.pg.evaluate("document.documentElement.dataset.theme = 'dark'")
    _wait_view(page.pg, "d.draws > arg", draws)
    dark = H.debug(page.pg)["colours"]

    assert dark["--tier-vault"] != light["--tier-vault"]
    assert dark["--paper"] != light["--paper"]


# ------------------------------------------------------- row 42: resize ---
def test_a_resize_resizes_the_backing_store_and_refits(page_for: Any) -> None:
    """Row 42: ResizeObserver → the canvas backing store follows the box at the
    device pixel ratio, and the graph refits inside the 12% margin."""
    page = page_for(device_scale_factor=2)
    H.open_tab(page.pg)
    before = H.debug(page.pg)

    page.pg.set_viewport_size({"width": 1100, "height": 700})
    _wait_view(page.pg, "d.w !== arg", before["w"])
    _wait_cam(page.pg, "true")
    page.pg.wait_for_timeout(200)
    after = H.debug(page.pg)
    backing = page.pg.eval_on_selector("#tab-graph .graph-canvas", "c => [c.width, c.height]")

    assert after["dpr"] == 2
    assert backing == [after["w"] * 2, after["h"] * 2]
    assert _inside_padding(after), after["nodes"]
    assert after["cam"] != before["cam"]


def _tag_boundary(page_for: Any, *, touch: bool = False) -> Any:
    nodes = [
        H.node(H.nid(i), f"Topic {i}", tags=["focus", "focus"] if i < 21 else [],
               source="primary" if i < 20 else "other")
        for i in range(22)
    ]
    edges = [{"src": H.nid(0), "dst": H.nid(21), "kind": "wiki"}]
    pg = page_for(H.Api(graph=H.payload(nodes, edges)), has_touch=touch).pg
    H.open_tab(pg)
    pg.click('.graph-modes [data-value="plain"]')
    pg.wait_for_function(H.READY)
    pg.click('.graph-tags [data-value="all"]')
    pg.wait_for_function(H.READY)
    return pg


def _spokes(pg: Any, expected: int) -> None:
    pg.evaluate("async () => { window.__graph = await import('/static/js/graph_tab.js'); }")
    pg.wait_for_function(
        "n => window.__graph.currentView().debug().edges.filter("
        "e => e.kind === 'tag' && e.alpha !== null).length === n",
        arg=expected, timeout=3000,
    )


def test_plain_collapsed_hub_keyboard_and_list(page_for: Any) -> None:
    pg = _tag_boundary(page_for)
    _spokes(pg, 0)
    choose = pg.locator("#graph-tag-focus-picker")
    assert choose.is_visible()
    assert H.debug(pg)["forces"]["linkCount"] == 1
    assert "#focus · 21" in [label["text"] for label in H.debug(pg)["labels"]]
    choose.focus()
    pg.keyboard.press("Enter")
    pg.keyboard.press("End")
    pg.keyboard.press("Enter")
    assert "#focus · 21" in choose.inner_text()
    _spokes(pg, 21)
    pg.focus("#tab-graph .graph-host")
    pg.keyboard.press("Enter")
    assert pg.locator(".graph-table tbody tr").count() == 21
    assert pg.is_visible(".graph-table")
    choose.click()
    pg.get_by_role("option", name="All notes").click()
    assert pg.locator(".graph-table tbody tr").count() == 22
    pg.click("#graph-list-toggle")
    _spokes(pg, 0)


def test_plain_filters_cross_tag_cap_and_reset(page_for: Any) -> None:
    pg = _tag_boundary(page_for)
    source = pg.locator('.graph-sources [data-value="primary"]')
    assert source.is_visible()
    before = H.node_at(pg, H.nid(0))
    source.click()
    _spokes(pg, 20)
    assert H.node_at(pg, H.nid(0)) == pytest.approx(before)
    assert H.debug(pg)["forces"]["linkCount"] == 1
    assert pg.inner_text(".graph-filter-count") == "1 link filtered out"
    assert pg.inner_text(".graph-filters-badge") == "2"
    pg.click('.graph-tags [data-value="small"]')
    pg.wait_for_function(H.READY)
    _spokes(pg, 20)
    source.click()
    _spokes(pg, 0)
    assert not any(n["id"].startswith("tag:") for n in H.debug(pg)["nodes"])
    pg.click('.graph-tags [data-value="all"]')
    pg.wait_for_function(H.READY)
    pg.click("#graph-tag-focus-picker")
    pg.get_by_role("option", name="#focus · 21").click()
    _spokes(pg, 21)
    source.click()
    source.click()
    _spokes(pg, 0)


def test_plain_search_and_folded_chips(page_for: Any) -> None:
    pg = page_for().pg
    pg.set_viewport_size({"width": 390, "height": 844})
    H.open_tab(pg)
    pg.click('.graph-modes [data-value="plain"]')
    pg.wait_for_function(H.READY)
    assert pg.is_hidden(".graph-tiers") and pg.is_visible(".graph-search-input")
    pg.fill(".graph-search-input", "Budget")
    pg.wait_for_function("() => document.querySelector('#graph-count').textContent === '1 match'")
    assert H.debug(pg)["searchMatches"] == [H.nid(2)]
    pg.click("#graph-filters-toggle")
    assert pg.is_visible(".graph-sources") and pg.is_hidden(".graph-colour")
    pg.click('.graph-tiers [data-value="vault"]')
    pg.click('.graph-sources [data-value="manual"]')
    assert pg.inner_text(".graph-filters-badge") == "2"
    pg.click("#graph-list-toggle")
    assert pg.locator(".graph-table tbody .graph-link").all_inner_texts() == [
        "Planning Sync", "Roadmap Draft", "Hiring Plan",
    ]


def test_plain_touch_focus_and_escape(page_for: Any) -> None:
    pg = _tag_boundary(page_for, touch=True)
    _spokes(pg, 0)
    x, y = H.node_at(pg, "tag:focus")
    pg.mouse.move(x, y)
    pg.wait_for_function("() => window.__graph.currentView().debug().hoveredId === 'tag:focus'")
    _spokes(pg, 0)
    pg.touchscreen.tap(x, y)
    _spokes(pg, 21)
    assert pg.locator(".graph-card-title").inner_text() == "#focus · 21"
    pg.keyboard.press("Escape")
    _spokes(pg, 0)
    assert pg.is_hidden(".graph-card")
    pg.touchscreen.tap(x, y)
    pg.get_by_role("button", name="List notes").tap()
    assert pg.locator(".graph-table tbody tr").count() == 21


def test_plain_all_without_tags_has_no_picker(page_for: Any) -> None:
    graph = H.small_graph()
    for note in graph["nodes"]:
        note["tags"] = []
    pg = page_for(H.Api(graph=graph)).pg
    H.open_tab(pg)
    pg.click('.graph-modes [data-value="plain"]')
    pg.wait_for_function(H.READY)
    pg.click('.graph-tags [data-value="all"]')
    pg.wait_for_function(H.READY)
    assert pg.is_hidden("#graph-tag-focus-picker")
    assert not any(n["id"].startswith("tag:") for n in H.debug(pg)["nodes"])


def test_plain_focus_tag_while_layout_is_pending(page_for: Any) -> None:
    """A picker change during pre-settle must survive until the overlay exists."""
    pg = _tag_boundary(page_for)
    state = pg.evaluate("""() => {
      document.querySelector('.graph-tags [data-value=all]').click();
      const picker = document.querySelector('#graph-tag-focus');
      picker.value = 'tag:focus';
      picker.dispatchEvent(new Event('change', { bubbles: true }));
      return document.querySelector('#tab-graph .graph-canvas').dataset.state;
    }""")
    assert state == "layout"
    pg.wait_for_function(H.READY)
    _spokes(pg, 21)
    assert H.debug(pg)["focusedId"] == "tag:focus"
    assert "#focus · 21" in pg.inner_text("#graph-tag-focus-picker")
