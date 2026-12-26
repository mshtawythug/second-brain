"""The Workbench at owner scale (U2-02 §2.5-§2.7, the GS-00 follow-up), in a real browser.

On the synthetic clique corpus (``tests/graph_clique_fixture.py``, served as the
``?derived=all`` payload the Workbench always reads), the Workbench gets Global's
GS-00 treatment:

- At rest it labels only a budget of hubs (at most ``HUB_BUDGET_MAX``, 16), each cut
  at 20 graphemes.
- No disc's radius is over 24 px.
- Edges are thinned by density.

A lens still names what it lights: the selection and the notes the lens lights keep
their full titles, and the edges it lights keep their full strength. Every id and
title is synthetic.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_tab import (  # noqa: F401  (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser

HUB_BUDGET_MAX = 16
#: A budgeted hub's resting label: 28 graphemes, cut in the middle (GS-00b MINOR-5).
HUB_LABEL_MAX = 28
RADIUS_MAX_PX = 24
SIZES = [(1440, 900), (2560, 1440)]
#: The subject's accent ring is drawn at r + 3, 3 px wide: its outer edge.
RING_OUTER_PX = 4.5
#: WCAG AA for the subject's label (accent ink on the paper halo).
AA = 4.5

_ALL = H.clique_graph(derived="all")
_TITLES = {n["id"]: n["title"] for n in _ALL["nodes"]}
_DEGREE = Counter(x for e in _ALL["edges"] for x in (e["src"], e["dst"]))
_HUB = _DEGREE.most_common(1)[0][0]
#: The subject check runs over several hubs: each selection is a new layout of
#: labels around a ring, so a crossing has several chances to show.
_HUBS = [i for i, _ in _DEGREE.most_common(8)]


def _api() -> H.Api:
    api = H.Api(graph=H.clique_graph())
    api.stubs["/api/graph?derived=all"] = _ALL
    return api


def _workbench(page_for: Any, width: int, height: int) -> Any:
    page = page_for(_api(), viewport={"width": width, "height": height})
    pg = page.pg
    H.open_tab(pg)
    pg.click('#tab-graph .graph-modes [data-value="workbench"]')
    pg.wait_for_function(
        "n => import('/static/js/graph_tab.js')"
        ".then(m => { const v = m.currentView(); return v && v.debug().state === 'ready'"
        " && v.debug().edges.length === n; })",
        arg=len(_ALL["edges"]), timeout=120_000)
    pg.mouse.move(1, 1)
    _next_frame(pg)
    return pg


def _next_frame(pg: Any) -> None:
    """``debug()`` reports the LAST frame. A frame drawn mid-layout keeps the last
    labels, and a settled layout draws no more, so: wait for "ready", then ask for a
    frame (``setStyle({})`` changes nothing and requests a draw) and wait for it."""
    pg.evaluate("async () => { window.__graphView ="
                " (await import('/static/js/graph_tab.js')).currentView(); }")
    pg.wait_for_function("() => window.__graphView.debug().state === 'ready'", timeout=60_000)
    drawn = pg.evaluate("() => { const v = window.__graphView; const n = v.debug().draws;"
                        " v.setStyle({}); return n; }")
    pg.wait_for_function("n => { const d = window.__graphView.debug();"
                         " return d.draws > n && d.state === 'ready'; }", arg=drawn,
                         timeout=30_000)


def _graphemes(pg: Any, text: str) -> int:
    count: int = pg.evaluate(
        "t => [...new Intl.Segmenter(undefined, {granularity: 'grapheme'}).segment(t)].length",
        text)
    return count


def _select(pg: Any, note_id: str) -> None:
    pg.evaluate("async (id) => (await import('/static/js/workbench.js'))"
                ".workbenchMode.onSelect(id)", note_id)
    pg.wait_for_function("id => { const l = window.__graphView.debug().lens;"
                         " return l && l.ring === id; }", arg=note_id, timeout=30_000)
    _next_frame(pg)


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_at_rest_the_workbench_labels_a_budget_of_short_hubs(page_for: Any, width: int,
                                                             height: int) -> None:
    """GS-00 label budget for the Workbench: <= 16 resting labels, all budgeted hubs,
    each <= 28 graphemes (GS-00b) and distinct; no two overlapping."""
    pg = _workbench(page_for, width, height)

    labels = H.debug(pg)["labels"]

    assert 0 < len(labels) <= HUB_BUDGET_MAX, len(labels)
    assert all(lab["hub"] for lab in labels), [lab["text"] for lab in labels if not lab["hub"]]
    assert all(_graphemes(pg, lab["text"]) <= HUB_LABEL_MAX for lab in labels), labels
    assert len({lab["text"] for lab in labels}) == len(labels), labels
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            assert (a["x1"] <= b["x0"] or b["x1"] <= a["x0"]
                    or a["y1"] <= b["y0"] or b["y1"] <= a["y0"]), (a, b)


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_no_workbench_disc_is_over_24_px(page_for: Any, width: int, height: int) -> None:
    """GS-00 radius ceiling: 12 x radiusMult 2 = 24 px. ``debug().nodes[].r`` is the
    on-screen radius (world radius x zoom); at fit the zoom is at most 1, and the
    world radius is checked too, so zooming in cannot hide an oversized disc."""
    pg = _workbench(page_for, width, height)

    info = H.debug(pg)
    k = info["cam"]["k"]

    assert max(n["r"] for n in info["nodes"]) <= RADIUS_MAX_PX + 1e-6
    assert max(n["r"] / k for n in info["nodes"]) <= RADIUS_MAX_PX + 1e-6


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_a_lens_keeps_full_titles_and_full_strength_edges(page_for: Any, width: int,
                                                          height: int) -> None:
    """The selection and the notes its lens lights keep their full titles at alpha 1;
    the edges the lens lights are drawn unthinned, the dimmed ones thinned and faded."""
    pg = _workbench(page_for, width, height)

    _select(pg, _HUB)
    info = H.debug(pg)
    lit = {n["id"] for n in info["nodes"] if n["alpha"] == 1}
    labels = {lab["id"]: lab for lab in info["labels"]}
    on = [e for e in info["edges"] if e["lit"] == "on"]
    dim = [e for e in info["edges"] if e["lit"] == "dim"]

    assert labels[_HUB]["text"] == _TITLES[_HUB] and labels[_HUB]["alpha"] == 1
    named = [lab for lab_id, lab in labels.items() if lab_id in lit]
    assert len(named) > 1, "the lens names more than its selection"
    for lab in named:
        assert lab["text"] == _TITLES[lab["id"]] and lab["alpha"] == 1, lab
    cap = pg.evaluate("async ([w, h]) => (await import('/static/graph_model.js')).hubBudget(w, h)",
                      [info["w"], info["h"]])
    assert len(named) - 1 <= cap, f"at most {cap} lit notes named beside the selection"
    assert set(labels) <= lit | {_HUB}, "a note the lens dims gets no label"
    assert on and dim
    derived_on = {e["alpha"] for e in on if e["kind"] == "derived"}
    derived_dim = {e["alpha"] for e in dim if e["kind"] == "derived"}
    assert derived_on == {0.4}, "a lit derived edge keeps its full 0.4"
    assert max(derived_dim) < 0.4 * 0.2, "a dimmed derived edge is thinned, then faded"


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_at_rest_derived_edges_are_thinned_by_density(page_for: Any, width: int,
                                                      height: int) -> None:
    """With nothing selected every edge is "on", so the density factor thins the
    derived ones (10k of them would otherwise fill the canvas)."""
    pg = _workbench(page_for, width, height)

    edges = H.debug(pg)["edges"]
    derived = {e["alpha"] for e in edges if e["kind"] == "derived"}

    assert all(e["lit"] == "on" for e in edges)
    assert max(derived) < 0.4, derived


def _crosses(label: dict[str, Any], disc: dict[str, Any], radius: float) -> bool:
    dx = disc["x"] - min(max(disc["x"], label["x0"]), label["x1"])
    dy = disc["y"] - min(max(disc["y"], label["y0"]), label["y1"])
    return bool(dx * dx + dy * dy < radius * radius)


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_the_subject_stands_out(page_for: Any, width: int, height: int) -> None:
    """PR #193 design review MAJOR-1: no other label crosses the selected hub's ring,
    and its own label is the subject's: bold, larger than every other, in --accent."""
    pg = _workbench(page_for, width, height)

    for hub in _HUBS:
        _select(pg, hub)
        info = H.debug(pg)
        (disc,) = [n for n in info["nodes"] if n["id"] == hub]
        (subject,) = [lab for lab in info["labels"] if lab["id"] == hub]
        others = [lab for lab in info["labels"] if lab["id"] != hub]

        crossing = [lab["text"] for lab in others
                    if _crosses(lab, disc, disc["r"] + RING_OUTER_PX)]
        assert not crossing, (hub, crossing)
        assert (subject["style"], subject["weight"], subject["ink"]) == (
            "subject", 700, "--accent")
        assert others and all(lab["style"] != "subject" and lab["size"] < subject["size"]
                              for lab in others)


_CONTRAST = """(colours) => {
  const c = document.createElement('canvas'); c.width = c.height = 1;
  const x = c.getContext('2d');
  const rgb = (css) => { x.clearRect(0, 0, 1, 1); x.fillStyle = css; x.fillRect(0, 0, 1, 1);
    return [...x.getImageData(0, 0, 1, 1).data.slice(0, 3)]; };
  const lum = (v) => { const [r, g, b] = v.map((u) => { u /= 255;
    return u <= 0.03928 ? u / 12.92 : ((u + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const a = lum(rgb(colours['--accent'])), p = lum(rgb(colours['--paper']));
  return [(Math.max(a, p) + 0.05) / (Math.min(a, p) + 0.05), p];
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_subject_label_ink_is_readable(page_for: Any, theme: str) -> None:
    """The subject's --accent label on its --paper halo is at least 4.5:1 in both themes."""
    page = page_for(_api(), viewport={"width": 1440, "height": 900}, color_scheme=theme)
    H.open_tab(page.pg)

    ratio, paper = page.pg.evaluate(_CONTRAST, H.debug(page.pg)["colours"])

    assert (paper < 0.2) == (theme == "dark"), "the theme followed the colour scheme"
    assert ratio >= AA, ratio


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_the_named_lit_notes_follow_the_inspector_order(page_for: Any, width: int,
                                                        height: int) -> None:
    """PR #193 design review minor 1: the lit notes named are the subject's closest
    relations in the inspector's STRONG RELATIONS order, not the corpus's hubs."""
    pg = _workbench(page_for, width, height)
    _select(pg, _HUB)
    info = H.debug(pg)
    order: list[str] = pg.evaluate(
        "async (id) => { const G = await import('/static/graph_model.js');"
        " const W = await import('/static/workbench_model.js');"
        " const g = G.normalise(await (await fetch('/api/graph?derived=all')).json());"
        " return [...W.diagnostics(g).get(id).order]; }", _HUB)
    cap: int = pg.evaluate(
        "async ([w, h]) => (await import('/static/graph_model.js')).hubBudget(w, h)",
        [info["w"], info["h"]])
    on_screen = {n["id"] for n in info["nodes"] if n["alpha"] == 1
                 and -200 < n["x"] < info["w"] + 200 and -50 < n["y"] < info["h"] + 50}
    candidates = [i for i in order if i in on_screen]
    named = {lab["id"] for lab in info["labels"] if lab["id"] in on_screen and lab["id"] != _HUB}

    ranks = sorted(candidates.index(i) for i in named)

    # Labels the lit cluster has no room for are culled and the next in order is
    # named, so the check is that the head of the inspector's order dominates: by
    # global degree, about cap/151 of the first `cap` would be named.
    assert named, "the lens names some of what it lights"
    assert len(named & set(candidates[:cap])) >= cap // 2, ranks


def test_at_375_the_lens_titles_fit_the_canvas(page_for: Any) -> None:
    """PR #193 design review minor 3: a full lens or subject title wider than the
    canvas is cut to fit, and the bold subject is measured bold, so none runs off."""
    pg = _workbench(page_for, 375, 812)

    _select(pg, _HUB)
    info = H.debug(pg)
    # The INK as drawn (the label's own weight and size, in the canvas's font), not
    # the planned box: a box measured at the wrong weight is self-consistent.
    inked = pg.evaluate(
        "(labels) => { const c = document.querySelector('#tab-graph .graph-canvas');"
        " const x = document.createElement('canvas').getContext('2d');"
        " const family = getComputedStyle(c.parentElement).fontFamily;"
        " return labels.map((l) => { x.font = `${l.weight} ${l.size}px ${family}`;"
        " const w = x.measureText(l.text).width;"
        " const mid = (l.x0 + l.x1) / 2; return [l.text, l.style, mid - w / 2, mid + w / 2];"
        " }); }",
        [lab for lab in info["labels"] if lab["alpha"] == 1])

    assert any(style == "subject" for _, style, _, _ in inked)
    off = [(text, round(x0), round(x1)) for text, _, x0, x1 in inked
           if x0 < 0 or x1 > info["w"]]
    assert not off, off
