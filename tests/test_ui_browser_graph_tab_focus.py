"""The Graph tab's focus, tooltip, label and camera behaviour in a real browser
(U2-02 §2.4-§2.6; PR-S round-1 review fixes: code M2, design M3, M4, m2, m3, m6).

A companion of ``tests/test_ui_browser_graph_tab.py`` (whose page fixtures it
reuses), split out so no file passes the 800-line ceiling. State is read from the
view's ``debug()`` snapshot; canvas pixels are never compared. Synthetic data.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_tab import (  # noqa: F401  (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser

_FADE = 0.2
_HALO_PX = 4
_ORPHANS = 80
_APART = (H.nid(901), H.nid(902))


def _positions(pg: Any) -> dict[str, tuple[float, float]]:
    """Node positions in layout space (screen position undone by the camera)."""
    info = H.debug(pg)
    cam = info["cam"]
    return {n["id"]: (round((n["x"] - cam["x"]) / cam["k"], 3),
                      round((n["y"] - cam["y"]) / cam["k"], 3)) for n in info["nodes"]}


def _star(long_titles: bool = True) -> dict[str, Any]:
    """A root joined to six notes by a derived link each, so every node has a tooltip."""
    word = "with a deliberately long synthetic title" if long_titles else ""
    nodes = [H.node(H.ROOT_ID, f"Centre note {word}".strip())]
    edges = []
    for i in range(1, 7):
        nodes.append(H.node(H.nid(i), f"Spoke {i} {word}".strip()))
        a, b = sorted((H.ROOT_ID, H.nid(i)))
        edges.append({"src": a, "dst": b, "kind": "derived", "rule": "shared_thread",
                      "weight": 1.0, "evidence": {}})
    # A pair apart from the star: never a neighbour of whichever star node is focused.
    nodes += [H.node(_APART[0], "Apart one"), H.node(_APART[1], "Apart two")]
    edges.append({"src": _APART[0], "dst": _APART[1], "kind": "wiki"})
    return H.payload(nodes, edges)


# ------------------------------------------------- code M2: reduced motion ---
def _drag_and_count_others_moved(page: Any) -> int:
    H.open_tab(page.pg)
    before = _positions(page.pg)
    x, y = H.node_at(page.pg, H.nid(4))
    page.pg.mouse.move(x, y)
    page.pg.mouse.down()
    page.pg.mouse.move(x + 40, y + 30, steps=8)
    page.pg.mouse.up()
    page.pg.wait_for_timeout(400)  # any reheated simulation gets time to move things
    after = _positions(page.pg)
    return sum(1 for i, p in after.items() if i != H.nid(4) and p != before[i])


def test_under_reduced_motion_a_drag_moves_only_the_dragged_node(page_for: Any) -> None:
    """Gate 5 / §2.6: no reheated simulation under prefers-reduced-motion."""
    page = page_for(reduced_motion="reduce")

    moved = _drag_and_count_others_moved(page)

    assert moved == 0


def test_without_reduced_motion_a_drag_reheats_the_layout(page_for: Any) -> None:
    """The control: the same drag with motion allowed moves the neighbours too, so
    the test above can tell the two apart."""
    page = page_for(reduced_motion="no-preference")

    assert _drag_and_count_others_moved(page) > 0


# ------------------------------------------- design M3: refit, no re-layout ---
def _with_orphans() -> dict[str, Any]:
    graph = H.small_graph()
    graph["nodes"] += [H.node(H.nid(400 + i), f"Orphan {i:02d}") for i in range(_ORPHANS)]
    return graph


def _all_in_view(pg: Any) -> bool:
    info = H.debug(pg)
    return all(0 <= n["x"] <= info["w"] and 0 <= n["y"] <= info["h"] for n in info["nodes"])


def test_show_unconnected_refits_the_camera_without_moving_a_node(page_for: Any) -> None:
    page = page_for(H.Api(graph=_with_orphans()), reduced_motion="reduce",
                    viewport={"width": 900, "height": 640})
    H.open_tab(page.pg)
    H.open_filters(page.pg)
    before = _positions(page.pg)

    page.pg.click("#tab-graph .graph-switch")
    after = _positions(page.pg)

    assert len(after) == 7 + _ORPHANS
    assert all(after[i] == before[i] for i in before), "row 43: a camera move, not a re-layout"
    assert _all_in_view(page.pg), "the revealed notes are brought into view"


def test_a_filter_change_never_overrides_the_readers_own_zoom(page_for: Any) -> None:
    page = page_for(H.Api(graph=_with_orphans()), reduced_motion="reduce")
    H.open_tab(page.pg)
    H.open_filters(page.pg)
    page.pg.click("#tab-graph .graph-tool >> nth=1")  # zoom in
    cam = H.debug(page.pg)["cam"]

    page.pg.click("#tab-graph .graph-switch")

    assert H.debug(page.pg)["cam"] == cam


# ------------------------------------------ design M4: keyboard focus = hover ---
def test_a_keyboard_focused_node_gets_the_hovered_treatment(page_for: Any) -> None:
    page = page_for(H.Api(graph=_star()))
    H.open_tab(page.pg)

    page.pg.focus("#tab-graph .graph-host")
    page.pg.keyboard.press("ArrowRight")
    info = H.debug(page.pg)
    focused = info["focusedId"]
    title = {n["id"]: n for n in _star()["nodes"]}[focused]["title"]
    (label,) = [lab for lab in info["labels"] if lab["id"] == focused]

    assert label["text"] == title and label["alpha"] == 1, "full title, full opacity"
    assert page.pg.is_visible("#tab-graph .graph-tooltip")
    apart = [n["alpha"] for n in info["nodes"] if n["id"] in _APART]
    assert apart == [pytest.approx(_FADE)] * 2, "everything outside its neighbourhood fades"

    page.pg.keyboard.press("Escape")
    assert page.pg.is_hidden("#tab-graph .graph-tooltip")


# --------------------------------------------- design m3: tooltip placement ---
def _rect_overlap(a: dict[str, float], b: dict[str, float]) -> bool:
    return not (a["x1"] <= b["x0"] or b["x1"] <= a["x0"] or a["y1"] <= b["y0"]
                or b["y1"] <= a["y0"])


def test_the_tooltip_never_covers_the_hovered_nodes_label(page_for: Any) -> None:
    page = page_for(H.Api(graph=_star()))
    H.open_tab(page.pg)
    x, y = H.node_at(page.pg, H.ROOT_ID)

    page.pg.mouse.move(x, y)
    page.pg.wait_for_selector("#tab-graph .graph-tooltip:not([hidden])")
    (label,) = [lab for lab in H.debug(page.pg)["labels"] if lab["id"] == H.ROOT_ID]
    tip = page.pg.evaluate(
        "() => { const c = document.querySelector('#tab-graph .graph-canvas')"
        ".getBoundingClientRect(); const t = document.querySelector('#tab-graph .graph-tooltip')"
        ".getBoundingClientRect(); return { x0: t.left - c.left, x1: t.right - c.left,"
        " y0: t.top - c.top, y1: t.bottom - c.top }; }")

    assert not _rect_overlap(tip, label)
    assert "Centre note" not in page.pg.inner_text("#tab-graph .graph-tooltip")


def test_a_node_with_no_derived_relation_has_no_tooltip(page_for: Any) -> None:
    page = page_for()
    H.open_tab(page.pg)
    x, y = H.node_at(page.pg, H.nid(2))  # wiki-linked only

    page.pg.mouse.move(x, y)

    assert H.debug(page.pg)["hoveredId"] == H.nid(2)
    assert page.pg.is_hidden("#tab-graph .graph-tooltip")


# ------------------------------------------------ design m2, m6: the labels ---
def test_at_375_every_label_stays_inside_the_canvas(page_for: Any) -> None:
    page = page_for(viewport={"width": 375, "height": 800})
    H.open_tab(page.pg)

    info = H.debug(page.pg)

    assert info["labels"]
    assert all(lab["x0"] >= 0 and lab["x1"] <= info["w"] for lab in info["labels"])


def test_an_outside_label_has_a_4px_halo(page_for: Any) -> None:
    page = page_for()
    H.open_tab(page.pg)

    outside = [lab for lab in H.debug(page.pg)["labels"] if lab["halo"]]

    assert outside and all(lab["haloWidth"] >= _HALO_PX for lab in outside)
