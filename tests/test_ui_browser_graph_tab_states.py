"""The Graph tab's empty and edge states, legend truth and mode wiring (U2-02 §2.12,
§2.6; PR-S round-1 review fixes: code M1, M5, L1 and design m5).

A companion of ``tests/test_ui_browser_graph_tab.py`` (whose page fixtures it
reuses), split out so no file passes the 800-line ceiling. Every state here was a
review finding: an unlinked corpus and an isolated Local root both drew nothing
and said "No notes match these filters." with no filter set; the legend listed a
"Derived link" row with no dashed line on screen; a mode opened through
``openGraph`` skipped its ``setup``. Synthetic data only.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_tab import (  # noqa: F401  (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
    _wait_notice,
)

pytestmark = pytest.mark.browser

_NO_MATCH = "No notes match these filters."
_UNLINKED = "Nothing in this brain is linked yet."
_ISOLATED = "No links to or from this note."


def _notice(pg: Any) -> str:
    text: str = pg.inner_text("#tab-graph .graph-notice")
    return text


def _drawn(pg: Any) -> set[str]:
    return {n["id"] for n in H.debug(pg)["nodes"]}


def _open_local(pg: Any, root: str = H.ROOT_ID) -> None:
    pg.evaluate("async (id) => (await import('/static/js/graph_tab.js')).openGraph('local', id)",
                root)
    pg.wait_for_function(H.READY)


# ------------------------------------------------------- code M1, §2.12 ---
def test_an_unlinked_corpus_draws_its_notes_as_dots(page_for: Any) -> None:
    """§2.12: "the nodes as dots" + the sentence — never the no-match notice."""
    nodes = [H.node(H.nid(i), f"Loose note {i}") for i in range(1, 5)]
    page = page_for(H.Api(graph=H.payload(nodes, [], corpus_linked=False)))
    H.open_tab(page.pg)
    _wait_notice(page.pg, _UNLINKED)

    assert _drawn(page.pg) == {H.nid(i) for i in range(1, 5)}
    assert _NO_MATCH not in _notice(page.pg)
    assert page.pg.is_hidden("#tab-graph .graph-reset")


def test_local_around_an_isolated_note_draws_the_lone_node(page_for: Any) -> None:
    """§2.8 wording: the lone node is drawn with "No links to or from this note"."""
    def lone(depth: int) -> dict[str, Any]:
        return H.payload([H.node(H.ROOT_ID, "Planning Sync", distance=0)], [],
                         scope="note", root=H.ROOT_ID, depth=depth)

    page = page_for(H.Api(local=lone))
    _open_local(page.pg)
    _wait_notice(page.pg, _ISOLATED)

    assert _drawn(page.pg) == {H.ROOT_ID}
    assert _NO_MATCH not in _notice(page.pg)


def test_with_no_chip_set_an_empty_view_says_how_to_see_the_notes(page_for: Any) -> None:
    """A linked corpus whose payload holds no link among these notes (truncation):
    orphan hiding empties the view, and the notice names the switch, not a filter."""
    nodes = [H.node(H.nid(i), f"Loose note {i}") for i in range(1, 4)]
    page = page_for(H.Api(graph=H.payload(nodes, [], truncated_nodes=40, total_nodes=43)))
    page.pg.click('.tab[data-tab="graph"]')
    _wait_notice(page.pg, "Turn on Show unconnected")

    assert _NO_MATCH not in _notice(page.pg)
    page.pg.click("#tab-graph .graph-reset")
    assert len(_drawn(page.pg)) == 3


# ------------------------------------------------- design m5: the legend ---
def test_the_legend_lists_only_the_link_kinds_drawn(page_for: Any) -> None:
    graph = H.small_graph()
    graph["edges"] = [e for e in graph["edges"] if e["kind"] != "derived"]
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)

    legend = page.pg.inner_text("#tab-graph .graph-legend")

    assert "Written link" in legend
    assert "Derived link" not in legend


def test_colour_by_source_names_the_notes_with_no_source(page_for: Any) -> None:
    graph = H.small_graph()
    graph["nodes"][2]["source"] = None
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)
    H.open_filters(page.pg)

    page.pg.click('#tab-graph .graph-colour [data-value="source"]')
    legend = page.pg.inner_text("#tab-graph .graph-legend")

    assert "No source" in legend


def test_plain_does_not_explain_unbuilt_derived_links(page_for: Any) -> None:
    """Plain draws no derived styling, so the relink-derived notice is Global/Local's."""
    graph = H.small_graph()
    graph.update(derived_built=False)
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)
    _wait_notice(page.pg, "relink-derived")

    page.pg.click('#tab-graph .graph-modes [data-value="plain"]')
    page.pg.wait_for_function(H.READY)

    assert "relink-derived" not in _notice(page.pg)


# ------------------------------------------------ code M5 and L1: wiring ---
def test_the_forces_from_the_view_config_reach_the_simulation(page_for: Any) -> None:
    """2.11a GI:1036-1043: charge −100·repel, centre, link distance, collide, radial."""
    page = page_for()
    H.open_tab(page.pg)
    configs = page.pg.evaluate(
        "async () => { const M = await import('/static/graph_model.js');"
        " return { g: M.VIEW_CONFIGS.global, l: M.VIEW_CONFIGS.local }; }")

    forces = H.debug(page.pg)["forces"]

    assert forces["charge"] == pytest.approx(-100 * configs["g"]["repel"])
    assert forces["centre"] == pytest.approx(configs["g"]["centre"])
    assert forces["linkDistance"] == pytest.approx(configs["g"]["linkDistance"])
    assert forces["collideRadius"] is True and forces["collideIterations"] == 3
    info = H.debug(page.pg)
    # The radius follows the pane on every resize, so it matches the current size.
    assert forces["radial"]["strength"] == pytest.approx(0.2)
    assert forces["radial"]["radius"] == pytest.approx(0.8 * min(info["w"], info["h"]) / 2)
    page.pg.set_viewport_size({"width": 900, "height": 700})
    page.pg.evaluate("async () => { window.__graphView ="
                     " (await import('/static/js/graph_tab.js')).currentView(); }")
    page.pg.wait_for_function(
        "w => { const d = window.__graphView.debug();"
        " return Math.abs(d.w - w) > 50"
        " && Math.abs(d.forces.radial.radius - 0.8 * Math.min(d.w, d.h) / 2) < 1e-6; }",
        arg=info["w"], timeout=10_000)
    resized = H.debug(page.pg)
    assert abs(resized["w"] - info["w"]) > 50, "the view saw the resize"
    assert resized["forces"]["radial"]["radius"] == pytest.approx(
        0.8 * min(resized["w"], resized["h"]) / 2)

    _open_local(page.pg)
    local = H.debug(page.pg)["forces"]
    assert local["charge"] == pytest.approx(-100 * configs["l"]["repel"])
    assert local["linkDistance"] == pytest.approx(configs["l"]["linkDistance"])
    assert local["centre"] == pytest.approx(configs["l"]["centre"])
    assert local["radial"] is None, "Local has no radial force"


def test_one_view_per_surface_and_destroy_releases_it(page_for: Any) -> None:
    """2.11a GI:1994, 2055-2080: switching modes keeps ONE canvas; destroy() removes
    the canvas and tooltip and stops drawing."""
    page = page_for()
    H.open_tab(page.pg)
    for mode in ("local", "plain", "global"):
        page.pg.click(f'#tab-graph .graph-modes [data-value="{mode}"]')
    page.pg.wait_for_function(H.READY)

    assert page.pg.eval_on_selector_all("#tab-graph .graph-canvas", "cs => cs.length") == 1
    assert page.pg.eval_on_selector_all("#tab-graph .graph-tooltip", "ts => ts.length") == 1

    left = page.pg.evaluate(
        "async () => { const v = (await import('/static/js/graph_tab.js')).currentView();"
        " v.destroy(); return document.querySelectorAll("
        "'#tab-graph .graph-canvas, #tab-graph .graph-tooltip').length; }")
    assert left == 0


def test_a_mode_opened_through_open_graph_runs_its_setup(page_for: Any) -> None:
    """Review L1 (PR-T's seam): a registered mode's ``setup`` runs on openGraph too,
    and its ``teardown`` when openGraph leaves it: the Workbench's rail and
    inspector appear, then go."""
    page = page_for()
    page.pg.evaluate("async () => (await import('/static/js/graph_tab.js'))"
                     ".openGraph('workbench', null)")
    page.pg.wait_for_function(H.READY)

    pressed = page.pg.get_attribute(
        '#tab-graph .graph-modes [data-value="workbench"]', "aria-pressed")
    assert pressed == "true"
    assert page.pg.is_visible("#tab-graph .graph-lenses")

    page.pg.click('.tab[data-tab="notes"]')
    page.pg.evaluate("async () => (await import('/static/js/graph_tab.js'))"
                     ".openGraph('global', null)")
    page.pg.wait_for_function(H.READY)

    assert not page.pg.is_visible("#tab-graph .graph-lenses")
    assert page.pg.get_attribute("#tab-graph .graph-body", "data-mode") is None


def test_a_reload_keeps_keyboard_focus_on_its_button(page_for: Any) -> None:
    """Review L2: the toolbar is disabled while loading; focus comes back after."""
    page = page_for()
    H.open_tab(page.pg)
    reload_button = '#tab-graph .graph-tool[aria-label="Reload the graph"]'
    page.pg.focus(reload_button)

    page.pg.keyboard.press("Enter")
    page.pg.wait_for_function(
        "() => document.querySelector('#tab-graph .graph-root')"
        ".getAttribute('aria-busy') === 'false'")

    assert page.pg.evaluate("document.activeElement.getAttribute('aria-label')") \
        == "Reload the graph"
