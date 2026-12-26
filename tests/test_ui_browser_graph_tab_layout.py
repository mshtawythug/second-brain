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


# -------------------------------- code M3 / design M2: the switch's target ---
@pytest.mark.parametrize(("width", "touch"), [(1024, False), (1279, False), (1440, True)])
def test_the_show_unconnected_switch_is_a_44px_target(
    page_for: Any, width: int, touch: bool
) -> None:
    """Gate 1: ≤1279 px, or any coarse pointer, the switch's label is ≥ 44 px tall."""
    page = page_for(viewport={"width": width, "height": 900}, has_touch=touch)
    page.pg.evaluate("document.querySelector('.tab[data-tab=\"graph\"]').click()")
    page.pg.wait_for_function(H.READY)
    assert page.pg.evaluate("matchMedia('(pointer: coarse)').matches") is touch

    height = page.pg.eval_on_selector("#tab-graph .graph-switch",
                                      "s => s.getBoundingClientRect().height")

    assert height >= 44


# ------------------------------------------- design m1: toolbar at 1024-1440 ---
@pytest.mark.parametrize("width", [1024, 1280, 1440])
def test_the_tool_buttons_sit_on_the_first_toolbar_row(page_for: Any, width: int) -> None:
    page = page_for(viewport={"width": width, "height": 900})
    H.open_tab(page.pg)

    modes, tools = page.pg.evaluate(
        "() => ['.graph-modes', '.graph-tools'].map((s) => document.querySelector("
        "'#tab-graph ' + s).getBoundingClientRect()).map((r) => [r.top, r.bottom])")

    assert tools[0] < modes[1] and modes[0] < tools[1], "the tools share the modes' row"


# ------------------------------------------------- design m4: list rows ---
def test_list_rows_are_centred_on_their_row(page_for: Any) -> None:
    page = page_for(viewport={"width": 1024, "height": 900})
    H.open_tab(page.pg)
    page.pg.click("#graph-list-toggle")

    aligns = page.pg.eval_on_selector_all(
        "#tab-graph .graph-table td", "ts => [...new Set(ts.map(t => getComputedStyle(t)"
        ".verticalAlign))]")

    assert aligns == ["middle"]


# -------------------------------------------- code M4: no overflow anywhere ---
_OVERFLOW = """() => {
  const doc = document.documentElement;
  const out = [];
  if (doc.scrollWidth > doc.clientWidth) out.push(`page +${doc.scrollWidth - doc.clientWidth}`);
  const pane = document.querySelector('#tab-graph');
  for (const el of [pane, ...pane.querySelectorAll('*')]) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || !el.getClientRects().length) continue;
    if (el.closest('.graph-sr, .graph-heading')) continue;  // visually hidden on purpose
    const scrolls = /(auto|scroll|hidden)/.test(cs.overflowX);
    if (scrolls && el.scrollWidth > el.clientWidth + 1) {
      out.push(`${el.className || el.tagName} +${el.scrollWidth - el.clientWidth}`);
    }
    const r = el.getBoundingClientRect();
    if (r.width && (r.right > doc.clientWidth + 1 || r.left < -1)
        && !el.closest('.graph-tooltip')) {
      out.push(`${el.className || el.tagName} sticks out`);
    }
  }
  return out;
}"""


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("width", [320, 375, 768, 1024, 1280, 1440, 1920, 2560])
def test_nothing_overflows_sideways(page_for: Any, width: int, theme: str) -> None:
    """Gate 1 at the eight widths, both themes: the page AND every scroll container
    in the graph pane (canvas view, then the List view)."""
    page = page_for(viewport={"width": width, "height": 900}, color_scheme=theme)
    page.pg.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
    H.open_tab(page.pg)

    on_canvas = page.pg.evaluate(_OVERFLOW)
    page.pg.click("#graph-list-toggle")
    on_list = page.pg.evaluate(_OVERFLOW)

    assert on_canvas == [] and on_list == []


@pytest.mark.parametrize("width", [320, 375])
def test_the_filters_badge_does_not_push_filters_onto_its_own_row(
    page_for: Any, width: int
) -> None:
    """GS-00b design MINOR-C: in Plain on a phone, a changed Tags choice lights the
    badge without moving the Filters toggle to a new row or growing the toolbar.

    The lit toggle is never wider than the unlit one: the badge takes the place of
    the chevron and the leading icon. That holds on any font; CI's wider fonts
    moved the toggle when the badge only replaced the chevron (#200 @ a1113f75)."""
    page = page_for(viewport={"width": width, "height": 812})
    H.open_tab(page.pg)
    page.pg.click('#tab-graph .graph-modes [data-value="plain"]')
    page.pg.wait_for_function(H.READY)
    toggle = "#graph-filters-toggle"
    height = ("() => document.querySelector('#tab-graph .graph-toolbar')"
              ".getBoundingClientRect().height")
    top = "s => document.querySelector(s).getBoundingClientRect().top"
    wide = "s => document.querySelector(s).getBoundingClientRect().width"
    before = page.pg.evaluate(height)
    toggle_top = page.pg.evaluate(top, toggle)
    toggle_width = page.pg.evaluate(wide, toggle)

    page.pg.click(toggle)
    page.pg.click('#tab-graph .graph-tags [data-value="all"]')
    page.pg.wait_for_function(H.READY)
    page.pg.click(toggle)
    page.pg.wait_for_function(
        "() => !document.querySelector('#tab-graph .graph-filters-badge').hidden")

    assert page.pg.evaluate(wide, toggle) <= toggle_width
    assert page.pg.evaluate(height) == before
    assert page.pg.evaluate(top, toggle) == toggle_top
