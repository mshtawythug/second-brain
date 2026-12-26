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
LABEL_MAX = 20
RADIUS_MAX_PX = 24
SIZES = [(1440, 900), (2560, 1440)]

_ALL = H.clique_graph(derived="all")
_TITLES = {n["id"]: n["title"] for n in _ALL["nodes"]}
_DEGREE = Counter(x for e in _ALL["edges"] for x in (e["src"], e["dst"]))
_HUB = _DEGREE.most_common(1)[0][0]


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
    each <= 20 graphemes; no two overlapping."""
    pg = _workbench(page_for, width, height)

    labels = H.debug(pg)["labels"]

    assert 0 < len(labels) <= HUB_BUDGET_MAX, len(labels)
    assert all(lab["hub"] for lab in labels), [lab["text"] for lab in labels if not lab["hub"]]
    assert all(_graphemes(pg, lab["text"]) <= LABEL_MAX for lab in labels), labels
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
