"""The Workbench lens edge cap (U2-02 §2.7, the WB-scale follow-up), in a real browser.

The test runs on the synthetic clique corpus (``?derived=all``, about 10,000 links).
Evidence, Suspicious, and Missing with nothing selected light thousands of derived
links. Only ``LENS_EDGE_BUDGET`` (40) of them keep the full 0.4. The rest stay lit at
the density alpha. The status line under the rail counts them: "+N more lit". Every id
and title is synthetic.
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
from tests.test_ui_browser_workbench_scale import _HUB, SIZES, _next_frame, _select, _workbench

pytestmark = pytest.mark.browser

BUDGET = 40
#: What a capped lens's kept derived link is drawn at (graph_model.STRONG_EDGE).
STRONG = 0.85
#: An uncapped lens's lit derived link.
FULL = 0.4


def _lens(pg: Any, name: str) -> None:
    pg.click(f'#tab-graph .graph-lens[data-lens="{name}"]')
    pg.wait_for_function("n => document.querySelector("
                         "`#tab-graph .graph-lens[data-lens=\"${n}\"]`)"
                         ".getAttribute('aria-pressed') === 'true'", arg=name)
    _next_frame(pg)


def _lit_derived(pg: Any) -> list[dict[str, Any]]:
    return [e for e in H.debug(pg)["edges"] if e["kind"] == "derived" and e["lit"] == "on"]


def _status(pg: Any) -> str:
    text: str = pg.eval_on_selector("#tab-graph .graph-lens-status", "s => s.textContent")
    return text


@pytest.mark.parametrize("lens", ["evidence", "suspicious", "missing"])
@pytest.mark.parametrize(("width", "height"), SIZES)
def test_a_graph_wide_lens_lights_at_most_40_links_at_full_strength(
        page_for: Any, width: int, height: int, lens: str) -> None:
    """Nothing selected: 40 derived links at 0.4, every other lit one under it, and
    the status line counts the rest."""
    pg = _workbench(page_for, width, height)
    _lens(pg, lens)

    lit = _lit_derived(pg)
    full = [e for e in lit if e["strong"]]
    faint = [e for e in lit if not e["strong"]]

    assert len(lit) > BUDGET, f"{lens} lights {len(lit)}: the fixture must exceed the cap"
    assert len(full) == BUDGET, len(full)
    assert {e["alpha"] for e in full} == {STRONG}
    assert faint and max(e["alpha"] for e in faint) < FULL
    assert _status(pg) == (f"Strongest {BUDGET} derived links shown;"
                           f" +{len(lit) - BUDGET:,} more lit.")


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_under_evidence_the_selection_keeps_its_own_links_first(page_for: Any, width: int,
                                                               height: int) -> None:
    """With a hub selected, Evidence spends its budget on the hub's links first."""
    pg = _workbench(page_for, width, height)
    _lens(pg, "evidence")
    _select(pg, _HUB)

    lit = _lit_derived(pg)
    own = [e for e in lit if _HUB in (e["src"], e["dst"])]
    full = [e for e in lit if e["strong"]]

    assert own, "the hub has derived links"
    assert len(full) == BUDGET
    if len(own) >= BUDGET:
        assert all(_HUB in (e["src"], e["dst"]) for e in full)
    else:
        assert all(e["strong"] for e in own)


@pytest.mark.parametrize(("width", "height"), SIZES[:1])
def test_overview_is_not_capped_and_says_nothing(page_for: Any, width: int,
                                                 height: int) -> None:
    """Overview lights the selection's links only: all at full strength, no count."""
    pg = _workbench(page_for, width, height)
    _select(pg, _HUB)

    lit = _lit_derived(pg)

    assert lit and {e["alpha"] for e in lit} == {FULL}
    assert not any(e["strong"] for e in lit)
    assert _status(pg) == ""


def test_missing_with_a_selection_is_not_capped(page_for: Any) -> None:
    """Missing with a hub selected lights the hub's links only, all at 0.4 (code
    review of #199: the hub's 151 links read "+111 more lit")."""
    pg = _workbench(page_for, *SIZES[0])
    _lens(pg, "missing")
    _select(pg, _HUB)

    lit = _lit_derived(pg)

    assert len(lit) > BUDGET
    assert {e["alpha"] for e in lit} == {FULL}
    assert _status(pg) == ""


def test_at_375_a_capped_lens_does_not_move_the_canvas(page_for: Any) -> None:
    """Stacked, the status row is held even when empty (design review of #199)."""
    pg = _workbench(page_for, 375, 800)
    top = "() => document.querySelector('#tab-graph .graph-canvas').getBoundingClientRect().top"
    before = pg.evaluate(top)

    _lens(pg, "evidence")

    assert _status(pg).startswith("Strongest")
    assert pg.evaluate(top) == before
