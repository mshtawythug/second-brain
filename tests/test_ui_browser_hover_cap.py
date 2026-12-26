"""NIT-A (GS-00b design review): hovering a hub in a budgeted view, in a real browser.

On the synthetic clique corpus, the Workbench's largest hub has about 150
neighbours. Hovering it used to name every neighbour that fitted, packed with no
air. Under a budget the hovered node's lit neighbours are now capped like a lens's
lit notes: ``hubBudget`` of them, best connected first, 4 px apart when crowded.
Every id and title is synthetic.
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
from tests.test_ui_browser_workbench_scale import _ALL, _HUB, SIZES, _next_frame, _workbench

pytestmark = pytest.mark.browser

#: graph_model.LENS_LABEL_PAD: the air between crowded lit labels.
AIR = 4

_NEIGHBOURS = {e["dst"] if e["src"] == _HUB else e["src"]
               for e in _ALL["edges"] if _HUB in (e["src"], e["dst"])}


def _hover(pg: Any, node_id: str) -> None:
    x, y = H.node_at(pg, node_id)
    pg.mouse.move(x, y)
    pg.wait_for_function("id => window.__graphView.debug().hoveredId === id", arg=node_id,
                         timeout=30_000)
    _next_frame(pg)


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_hovering_the_largest_hub_names_a_budget_of_neighbours_with_air(
        page_for: Any, width: int, height: int) -> None:
    pg = _workbench(page_for, width, height)
    _hover(pg, _HUB)

    info = H.debug(pg)
    lit = [lab for lab in info["labels"] if lab["id"] in _NEIGHBOURS]
    cap = pg.evaluate("async ([w, h]) => (await import('/static/graph_model.js')).hubBudget(w, h)",
                      [info["w"], info["h"]])

    assert len(_NEIGHBOURS) > cap, "the fixture's hub must out-number the budget"
    assert 0 < len(lit) <= cap, (len(lit), cap)
    named = [lab for lab in info["labels"] if lab["id"] in _NEIGHBOURS | {_HUB}]
    for i, a in enumerate(named):
        for b in named[i + 1:]:
            if a["x1"] <= b["x0"] or b["x1"] <= a["x0"]:
                continue
            gap = max(b["y0"] - a["y1"], a["y0"] - b["y1"])
            assert gap >= AIR - 1e-6, (a["text"], b["text"], gap)
