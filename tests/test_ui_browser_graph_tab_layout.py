"""The Graph tab's legibility at every width: labels inside a hub, the narrow
toolbar's Filters disclosure and the narrow List view (U2-02 §2.6, gates 1, 3, 5).

A companion of ``tests/test_ui_browser_graph_tab.py`` (whose page fixtures it
reuses), split out so no file passes the 800-line ceiling. Found on the demo
sandbox's gate-2 screenshots: the root's label inside its node was drawn on a
``--paper`` halo and smeared over the fill; at 375 px the toolbar took half the
viewport; the List view scrolled sideways and cut the Date column. Synthetic data.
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

#: WCAG 1.4.3: text drawn on the node's own fill, with no halo, needs 4.5:1.
_TEXT_CONTRAST = 4.5
_NEIGHBOURS = 30


def _hub_graph(depth: int = 1) -> dict[str, Any]:
    """A root with a short title and many neighbours: a hub big enough to hold its label."""
    nodes = [H.node(H.ROOT_ID, "Hub", distance=0, date="2026-12-20")]
    edges = []
    for i in range(1, _NEIGHBOURS + 1):
        nodes.append(H.node(H.nid(300 + i), f"Spoke {i:02d}", distance=1))
        edges.append({"src": H.ROOT_ID, "dst": H.nid(300 + i), "kind": "wiki"})
    return H.payload(nodes, edges, scope="note", root=H.ROOT_ID, depth=depth)


_RGB = """(colour) => {
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  c.fillStyle = colour; c.fillRect(0, 0, 1, 1);
  return [...c.getImageData(0, 0, 1, 1).data.slice(0, 3)];
}"""


def _luminance(rgb: list[int]) -> float:
    def lin(c: int) -> float:
        v = c / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def _contrast(a: list[int], b: list[int]) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_label_inside_a_hub_has_no_halo_and_ink_that_reads_on_the_fill(
    page_for: Any, scheme: str
) -> None:
    page = page_for(H.Api(local=lambda depth: _hub_graph(depth)), color_scheme=scheme)
    page.pg.evaluate(f"async () => (await import('/static/js/graph_tab.js'))"
                     f".openGraph('local', '{H.ROOT_ID}')")
    page.pg.wait_for_function(H.READY)
    info = H.debug(page.pg)
    (root,) = [label for label in info["labels"] if label["id"] == H.ROOT_ID]

    assert root["inside"] is True, "the hub holds its own label"
    assert root["halo"] is False, "a label inside a node is drawn without the --paper halo"
    ink = page.pg.evaluate(_RGB, info["colours"][root["ink"]])
    fill = page.pg.evaluate(_RGB, info["colours"][root["fill"]])
    assert _contrast(ink, fill) >= _TEXT_CONTRAST
    outside = [label for label in info["labels"] if not label["inside"]]
    assert outside and all(label["halo"] and label["ink"] == "--ink" for label in outside)


def _toolbar_share(pg: Any) -> float:
    share: float = pg.evaluate(
        "() => document.querySelector('#tab-graph .graph-toolbar')"
        ".getBoundingClientRect().height / window.innerHeight")
    return share


def test_at_375_the_filters_fold_behind_a_disclosure(page_for: Any) -> None:
    page = page_for(viewport={"width": 375, "height": 800})
    H.open_tab(page.pg)
    toggle = "#graph-filters-toggle"

    assert page.pg.is_visible(toggle)
    assert page.pg.get_attribute(toggle, "aria-expanded") == "false"
    assert page.pg.get_attribute(toggle, "aria-controls") == "graph-filters"
    assert page.pg.is_hidden("#tab-graph .graph-tiers")
    assert page.pg.is_visible("#tab-graph .graph-modes")
    assert page.pg.is_visible("#graph-search")
    assert page.pg.is_visible("#graph-list-toggle")
    assert _toolbar_share(page.pg) < 0.3
    box = page.pg.eval_on_selector(toggle, "b => b.getBoundingClientRect().height")
    assert box >= 44

    page.pg.focus(toggle)
    page.pg.keyboard.press("Enter")

    assert page.pg.get_attribute(toggle, "aria-expanded") == "true"
    assert page.pg.is_visible("#tab-graph .graph-tiers")
    assert page.pg.is_visible("#tab-graph .graph-colour")
    page.pg.click('#tab-graph .graph-tiers [data-value="vault"]')
    assert page.pg.inner_text("#graph-filters-toggle .graph-filters-badge") == "1"
    assert page.pg.get_attribute(toggle, "aria-label") == "Filters, 1 active"

    page.pg.keyboard.press("Tab")
    page.pg.focus(toggle)
    page.pg.keyboard.press("Space")
    assert page.pg.get_attribute(toggle, "aria-expanded") == "false"
    assert page.pg.is_hidden("#tab-graph .graph-tiers")


def test_at_1440_the_filters_stay_in_the_toolbar(page_for: Any) -> None:
    page = page_for()
    H.open_tab(page.pg)

    assert page.pg.is_hidden("#graph-filters-toggle")
    assert page.pg.is_visible("#tab-graph .graph-tiers")
    assert page.pg.is_visible("#tab-graph .graph-sources")
    assert page.pg.is_visible("#tab-graph .graph-colour")


def test_at_375_the_list_fits_and_keeps_title_tier_links_and_date(page_for: Any) -> None:
    page = page_for(viewport={"width": 375, "height": 800})
    H.open_tab(page.pg)

    page.pg.click("#graph-list-toggle")
    scroll = page.pg.eval_on_selector(
        "#tab-graph .graph-table-scroll", "s => s.scrollWidth - s.clientWidth")
    headers = page.pg.eval_on_selector_all(
        "#tab-graph .graph-table th",
        "hs => hs.filter(h => h.offsetParent).map(h => h.textContent)")
    date = page.pg.eval_on_selector(
        "#tab-graph .graph-table tbody tr td.graph-col-date",
        "td => [getComputedStyle(td).whiteSpace, td.textContent]")

    assert scroll <= 0
    assert headers == ["Title", "Tier", "Links", "Date"]
    assert date == ["nowrap", "2026-11-02"]
