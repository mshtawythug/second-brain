"""The Graph tab's Workbench mode in a real browser (U2-02 §2.7; §2.11b rows 44-49, BW).

The lens rail, the canvas and the inspector; the six lenses; the inspector's
metrics, NEEDS REVIEW and ranked STRONG RELATIONS; hover, keyboard focus and a
relation button each select; a click opens; the layout stacks below 900 px. Runs
the real ``index.html``, ``css/`` and ``js/`` against stubbed APIs
(``tests/ui_graph_tab_harness.py``); every id and title is synthetic.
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
from tests.test_ui_browser_graph_tab_layout import _OVERFLOW

pytestmark = pytest.mark.browser

#: The small corpus's ids (``H.small_graph``): the hub and its partners.
HUB, VENDOR, BUDGET, RETRO, HIRING, ROADMAP, LONELY = [H.ROOT_ID] + [H.nid(i) for i in range(1, 7)]
_HOVER_FADE = 0.2
_REM = 16
_TEXTS = "ls => ls.map(l => l.textContent)"

_BIND = ("async () => { window.__graphView ="
         " (await import('/static/js/graph_tab.js')).currentView(); }")


def _open_note(pg: Any, note_id: str) -> None:
    pg.evaluate("async (id) => { window.__store = await import('/static/js/store.js');"
                " (await import('/static/js/inspector.js')).openNote(id); }", note_id)
    pg.wait_for_function("(id) => window.__store.state.selectedId === id", arg=note_id)


def _workbench(pg: Any) -> None:
    pg.click('#tab-graph .graph-modes [data-value="workbench"]')
    pg.wait_for_function(H.READY)
    pg.wait_for_function("() => document.querySelector('#tab-graph .graph-body')"
                         ".dataset.mode === 'workbench'")


def _open(page: Any, note: str | None = None) -> Any:
    if note:
        _open_note(page.pg, note)
    H.open_tab(page.pg)
    _workbench(page.pg)
    page.pg.mouse.move(1, 1)
    return page.pg


def _title(pg: Any) -> str:
    text: str = pg.text_content("#tab-graph .graph-inspector-title") or ""
    return text


def _wait_title(pg: Any, title: str) -> None:
    pg.wait_for_function(
        "(t) => { const h = document.querySelector('#tab-graph .graph-inspector-title');"
        " return h && h.textContent === t; }", arg=title, timeout=10_000)


def _lit(pg: Any) -> set[str]:
    return {n["id"] for n in H.debug(pg)["nodes"] if n["alpha"] == 1}


def _lens(pg: Any, name: str) -> None:
    pg.click(f'#tab-graph .graph-lens[data-lens="{name}"]')
    pg.wait_for_function(
        "(n) => document.querySelector(`#tab-graph .graph-lens[data-lens='${n}']`)"
        ".getAttribute('aria-pressed') === 'true'", arg=name)
    pg.evaluate(_BIND)
    pg.wait_for_function("() => window.__graphView.debug().draws > 0")


def _box(pg: Any, selector: str) -> dict[str, float]:
    box: dict[str, float] = pg.eval_on_selector(
        selector, "e => { const r = e.getBoundingClientRect();"
                  " return {x: r.x, y: r.y, w: r.width, h: r.height}; }")
    return box


# ------------------------------------------------- row 44: the shell ---
def test_workbench_sits_between_local_and_plain_and_leaves_cleanly(page_for: Any) -> None:
    page = page_for()
    pg = _open(page)

    modes = pg.eval_on_selector_all("#tab-graph .graph-modes .graph-chip",
                                    "bs => bs.map(b => b.textContent)")
    assert modes == ["Global", "Local", "Workbench", "Plain"]
    assert pg.is_visible("#tab-graph .graph-lenses")
    assert pg.is_visible("#tab-graph .graph-inspector")

    pg.click('#tab-graph .graph-modes [data-value="global"]')
    pg.wait_for_function(H.READY)

    assert not pg.is_visible("#tab-graph .graph-lenses")
    assert not pg.is_visible("#tab-graph .graph-inspector")
    assert all(n["alpha"] == 1 for n in H.debug(pg)["nodes"]), "the lens is gone with the mode"
    assert page.errors == []


def test_wide_layout_is_rail_canvas_inspector(page_for: Any) -> None:
    pg = _open(page_for())
    rail = _box(pg, "#tab-graph .graph-lenses")
    host = _box(pg, "#tab-graph .graph-host")
    inspector = _box(pg, "#tab-graph .graph-inspector")

    assert rail["w"] == pytest.approx(9.5 * _REM, abs=1)
    assert inspector["w"] == pytest.approx(18 * _REM, abs=1)
    assert rail["x"] + rail["w"] <= host["x"] + 1
    assert host["x"] + host["w"] <= inspector["x"] + 1
    assert host["w"] > 600


def test_below_900_px_it_stacks_with_no_scroller_inside(page_for: Any) -> None:
    """Row 49 (BW at 768): rail, then canvas, then the inspector at its natural
    height, its four metrics on one row (design review m1; spec §2.7 amended)."""
    pg = _open(page_for(viewport={"width": 768, "height": 900}), note=HUB)
    _wait_title(pg, "Planning Sync")
    rail = _box(pg, "#tab-graph .graph-lenses")
    host = _box(pg, "#tab-graph .graph-host")
    inspector = _box(pg, "#tab-graph .graph-inspector")
    tops = pg.eval_on_selector_all("#tab-graph .graph-metric",
                                   "ms => ms.map(m => Math.round(m.getBoundingClientRect().y))")
    inner = pg.eval_on_selector("#tab-graph .graph-inspector",
                                "e => e.scrollHeight - e.clientHeight")

    assert rail["y"] + rail["h"] <= host["y"] + 1 <= inspector["y"] + 1
    assert host["y"] + host["h"] <= inspector["y"] + 1
    assert inspector["w"] == pytest.approx(768, abs=24)
    assert len(set(tops)) == 1 and len(tops) == 4, "one row of four metrics"
    assert inner <= 1, "the stacked inspector is not a scroller of its own"


@pytest.mark.parametrize("width", [375, 1024])
def test_lens_buttons_are_touch_targets(page_for: Any, width: int) -> None:
    pg = _open(page_for(viewport={"width": width, "height": 900}))
    heights = pg.eval_on_selector_all("#tab-graph .graph-lens",
                                      "bs => bs.map(b => b.getBoundingClientRect().height)")
    assert len(heights) == 6 and min(heights) >= 44


# ------------------------------------------- row 47: the inspector ---
def test_the_inspector_starts_on_the_open_note(page_for: Any) -> None:
    pg = _open(page_for(), note=HUB)
    _wait_title(pg, "Planning Sync")

    assert pg.text_content("#tab-graph .graph-inspector-meta") == "vault / manual"
    metrics = pg.eval_on_selector_all(
        "#tab-graph .graph-metric",
        "ms => ms.map(m => [m.querySelector('span').textContent,"
        " m.querySelector('strong').textContent])")
    assert metrics == [["incoming", "1"], ["outgoing", "2"], ["derived", "3"], ["issues", "1"]]
    issues = pg.eval_on_selector_all("#tab-graph .graph-issues li", _TEXTS)
    assert issues == ["low-confidence relation (shared participant only)"]
    relations = pg.eval_on_selector_all("#tab-graph .graph-relation .graph-relation-title",
                                        "ls => ls.map(l => l.textContent)")
    assert relations == ["Roadmap Draft", "Budget Review", "Hiring Plan",
                         "Vendor Evaluation", "Retro Notes"], (
        "written (the better-connected partner first, then title), then derived by weight")
    lines = pg.eval_on_selector_all("#tab-graph .graph-relation .graph-relation-kind", _TEXTS)
    assert lines == ["written link", "written link", "written link",
                     "Same email thread · 1.00", "Same day with a shared participant · 0.70"]
    assert H.debug(pg)["lens"]["ring"] == HUB


def test_with_nothing_open_the_inspector_says_how_to_start(page_for: Any) -> None:
    pg = _open(page_for())

    empty = pg.text_content("#tab-graph .graph-inspector-empty")
    assert empty == "Select a node to inspect relations."
    assert _lit(pg) == {HUB, VENDOR, BUDGET, RETRO, HIRING, ROADMAP, LONELY}


def test_a_note_with_no_issue_says_so(page_for: Any) -> None:
    graph = H.small_graph()
    graph["edges"].append({"src": BUDGET, "dst": HUB, "kind": "wiki"})
    page = page_for(H.Api(graph=graph))
    pg2 = _open(page, note=BUDGET)
    _wait_title(pg2, "Budget Review")

    issues = pg2.eval_on_selector_all("#tab-graph .graph-issues li", _TEXTS)
    assert issues == ["No obvious graph issues from available data."]


# -------------------------------------------------- row 46: lenses ---
def test_each_lens_lights_its_own_set(page_for: Any) -> None:
    pg = _open(page_for(), note=HUB)
    _wait_title(pg, "Planning Sync")

    expected = {
        "overview": {HUB, VENDOR, BUDGET, RETRO, HIRING, ROADMAP},
        "incoming": {HUB, ROADMAP},
        "outgoing": {HUB, BUDGET, HIRING},
        "missing": {VENDOR, BUDGET, RETRO, HIRING, ROADMAP, LONELY},
        "suspicious": {HUB, ROADMAP},
        "evidence": {HUB, VENDOR, RETRO, ROADMAP},
    }
    for name, lit in expected.items():
        _lens(pg, name)
        nodes = H.debug(pg)["nodes"]
        assert _lit(pg) == lit, name
        assert {n["alpha"] for n in nodes if n["id"] not in lit} <= {_HOVER_FADE}, name


def test_the_evidence_lens_lights_derived_links_only(page_for: Any) -> None:
    pg = _open(page_for(), note=HUB)
    _lens(pg, "evidence")

    lit = {e["kind"] for e in H.debug(pg)["edges"] if e["lit"] != "dim"}
    dim = {e["kind"] for e in H.debug(pg)["edges"] if e["lit"] == "dim"}
    assert lit == {"derived"} and dim == {"wiki", "embed"}


def test_an_inactive_note_is_not_labelled(page_for: Any) -> None:
    """Workbench at scale: under the label budget a note the lens dims gets no label
    (it used to be placed, faded to ~0.03 on a large graph)."""
    pg = _open(page_for(), note=HUB)
    _lens(pg, "incoming")
    labels = {label["id"]: label["alpha"] for label in H.debug(pg)["labels"]}

    assert labels.get(HUB) == 1
    assert set(labels) <= _lit(pg) | {HUB}, set(labels) - _lit(pg)


def test_lens_buttons_carry_the_old_hints_and_one_is_pressed(page_for: Any) -> None:
    pg = _open(page_for())
    rows = pg.eval_on_selector_all(
        "#tab-graph .graph-lens",
        "bs => bs.map(b => [b.dataset.lens, b.querySelector('.graph-lens-label').textContent,"
        " b.querySelector('.graph-lens-hint').textContent, b.getAttribute('aria-pressed')])")
    assert rows[0] == ["overview", "Overview", "All useful relations", "true"]
    assert [r[3] for r in rows[1:]] == ["false"] * 5
    assert rows[4][1:3] == ["Suspicious", "Low-confidence edges"]


# ---------------------------------------------- row 48: selection ---
def test_hover_selects_and_the_selection_stays(page_for: Any) -> None:
    pg = _open(page_for(), note=HUB)
    x, y = H.node_at(pg, BUDGET)

    pg.mouse.move(x, y)
    _wait_title(pg, "Budget Review")
    pg.mouse.move(1, 1)

    assert _title(pg) == "Budget Review"
    assert H.debug(pg)["lens"]["ring"] == BUDGET


def test_keyboard_focus_selects(page_for: Any) -> None:
    pg = _open(page_for(), note=HUB)
    pg.focus("#tab-graph .graph-host")
    pg.keyboard.press("]")
    pg.wait_for_function(
        "async () => (await import('/static/js/graph_tab.js')).currentView().debug().focusedId")
    focused = H.debug(pg)["focusedId"]
    title = {n["id"]: n["title"] for n in H.small_graph()["nodes"]}[focused]

    _wait_title(pg, title)


def test_a_relation_button_selects_it(page_for: Any) -> None:
    pg = _open(page_for(), note=HUB)
    pg.click(f'#tab-graph .graph-relation[data-id="{HIRING}"]')

    _wait_title(pg, "Hiring Plan")
    assert H.debug(pg)["lens"]["ring"] == HIRING
    assert pg.evaluate("document.body.dataset.tab") == "graph", "a relation selects, it never opens"


def test_a_relation_button_keeps_the_keyboard_in_the_inspector(page_for: Any) -> None:
    """Code review M2: the inspector is rebuilt; focus must not fall to <body>."""
    pg = _open(page_for(), note=HUB)
    pg.focus(f'#tab-graph .graph-relation[data-id="{HIRING}"]')
    pg.keyboard.press("Enter")
    _wait_title(pg, "Hiring Plan")

    where = pg.evaluate("() => { const a = document.activeElement;"
                        " return a && a.closest('.graph-inspector') ? a.className : a.tagName; }")
    assert where in ("graph-inspector-title", "graph-relation"), where


def test_a_lens_with_nothing_to_show_says_so(page_for: Any) -> None:
    """Design review m2: an empty lens is explained, not just dark."""
    pg = _open(page_for(), note=LONELY)
    _lens(pg, "incoming")
    pg.wait_for_selector("#tab-graph .graph-lens-status:not([hidden])")
    status = pg.text_content("#tab-graph .graph-lens-status")
    assert status == "No written links point to this note."

    _lens(pg, "overview")
    pg.wait_for_function("() => document.querySelector('#tab-graph .graph-lens-status')"
                         ".textContent === ''")
    region = pg.eval_on_selector("#tab-graph .graph-lens-status",
                                 "s => [s.getAttribute('role'), s.hasAttribute('hidden')]")
    assert region == ["status", False], (
        "design review round 2, n3: the live region stays rendered; only its text changes")


def test_leaving_the_workbench_lifts_a_dimming_lens(page_for: Any) -> None:
    """Code review M3: a lens that dims (a note open, Incoming) must go with the mode."""
    pg = _open(page_for(), note=HUB)
    _wait_title(pg, "Planning Sync")
    _lens(pg, "incoming")
    assert _lit(pg) == {HUB, ROADMAP}, "the lens dims before we leave"

    pg.click('#tab-graph .graph-modes [data-value="global"]')
    pg.wait_for_function(H.READY)

    info = H.debug(pg)
    assert info["lens"] is None
    assert all(n["alpha"] == 1 for n in info["nodes"])


@pytest.mark.parametrize("width", [1024, 1440])
def test_the_notes_a_lens_lights_are_named(page_for: Any, width: int) -> None:
    """Design review M1: every lit note on the canvas has a label at full strength,
    unless another lit label already holds its place."""
    pg = _open(page_for(viewport={"width": width, "height": 900}), note=HUB)
    _wait_title(pg, "Planning Sync")
    for name in ("outgoing", "overview"):
        _lens(pg, name)
        info = H.debug(pg)
        lit = {n["id"] for n in info["nodes"] if n["alpha"] == 1}
        named = {label["id"] for label in info["labels"] if label["alpha"] >= 0.9}
        assert lit <= named, (name, lit - named)


@pytest.mark.parametrize("width", [768, 1440])
def test_the_lens_buttons_are_one_even_set(page_for: Any, width: int) -> None:
    """Design review m3: equal heights, labels on one line per row."""
    pg = _open(page_for(viewport={"width": width, "height": 900}))
    heights = pg.eval_on_selector_all(
        "#tab-graph .graph-lens", "bs => bs.map(b => Math.round(b.getBoundingClientRect().height))")
    assert max(heights) - min(heights) <= 1, heights
    assert max(heights) <= 6 * _REM, ("even, but not stretched down the rail", heights)
    offsets = pg.eval_on_selector_all(
        "#tab-graph .graph-lens",
        "bs => bs.map(b => Math.round(b.querySelector('.graph-lens-label')"
        ".getBoundingClientRect().y - b.getBoundingClientRect().y))")
    assert max(offsets) - min(offsets) <= 1, ("design review round 2, m3: labels on one line",
                                              offsets)


def test_a_relation_reads_as_a_button_at_rest(page_for: Any) -> None:
    """Design review m4."""
    pg = _open(page_for(), note=HUB)
    border = pg.eval_on_selector("#tab-graph .graph-relation",
                                 "b => getComputedStyle(b).borderTopColor")
    assert border not in ("transparent", "rgba(0, 0, 0, 0)")


def test_on_a_phone_depth_shares_the_search_row(page_for: Any) -> None:
    """Design review m5: the fourth mode must not push Local's Depth onto a row alone."""
    page = page_for(viewport={"width": 375, "height": 800})
    _open_note(page.pg, HUB)
    H.open_tab(page.pg)
    page.pg.click('#tab-graph .graph-modes [data-value="local"]')
    page.pg.wait_for_function(H.READY)
    depth = _box(page.pg, "#tab-graph .graph-depth")
    search = _box(page.pg, "#tab-graph .graph-search")

    assert abs((depth["y"] + depth["h"] / 2) - (search["y"] + search["h"] / 2)) < 12


def test_a_click_opens_the_note(page_for: Any) -> None:
    pg = _open(page_for())
    x, y = H.node_at(pg, BUDGET)
    pg.mouse.click(x, y)

    pg.wait_for_function("() => document.body.dataset.tab === 'notes'")


def test_a_filter_that_hides_the_selection_empties_the_inspector(page_for: Any) -> None:
    pg = _open(page_for(), note=HUB)
    _wait_title(pg, "Planning Sync")
    H.open_filters(pg)
    pg.click('#tab-graph .graph-tiers [data-value="ingested"]')

    pg.wait_for_selector("#tab-graph .graph-inspector-empty")
    assert H.debug(pg)["lens"]["ring"] is None


# ---------------------------------------------------- gate 1: overflow ---
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("width", [320, 375, 768, 1024, 1280, 1440, 1920, 2560])
def test_nothing_overflows_sideways(page_for: Any, width: int, theme: str) -> None:
    page = page_for(viewport={"width": width, "height": 900}, color_scheme=theme)
    page.pg.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
    pg = _open(page, note=HUB)

    assert pg.evaluate(_OVERFLOW) == []
    assert page.errors == []


# ------------------------------------------------- PR-T review round 2 ---
def test_reentry_trusts_nothing_from_the_last_visit(page_for: Any) -> None:
    """Code review round 2, finding 2 (round-1 L4): entering the mode again, a hover
    before the first render must not select from the previous visit's diagnostics."""
    pg = _open(page_for(), note=HUB)
    _wait_title(pg, "Planning Sync")
    pg.click('#tab-graph .graph-modes [data-value="global"]')
    pg.wait_for_function(H.READY)

    selected = pg.evaluate(
        "async (id) => { const W = await import('/static/js/workbench.js');"
        " const ctx = { ui: { body: document.querySelector('#tab-graph .graph-body') },"
        " view: null };"
        " W.workbenchMode.setup(ctx); W.workbenchMode.onHover(id);"
        " const s = W.workbenchState().selectedId;"
        " const empty = document.querySelector('#tab-graph .graph-inspector-empty');"
        " const text = empty ? empty.textContent : null;"
        " W.workbenchMode.teardown(ctx); return [s, text]; }", VENDOR)

    assert selected == [None, "Select a node to inspect relations."]


def test_a_cut_relations_list_says_how_many_more(page_for: Any) -> None:
    """§2.7: STRONG RELATIONS shows five and says how many it left out."""
    graph = H.small_graph()
    graph["edges"].append({"src": HUB, "dst": LONELY, "kind": "wiki"})
    pg = _open(page_for(H.Api(graph=graph)), note=HUB)
    _wait_title(pg, "Planning Sync")

    assert len(pg.query_selector_all("#tab-graph .graph-relation")) == 5
    assert pg.text_content("#tab-graph .graph-relations-more") == "+1 more"


@pytest.mark.parametrize(("width", "height", "floor"), [(768, 1000, 600), (375, 667, 400)])
def test_the_stacked_canvas_keeps_the_first_screen(page_for: Any, width: int, height: int,
                                                   floor: int) -> None:
    """Design review round 2, m6: stacked, the canvas keeps 60% of the viewport
    (never under 22rem); the inspector follows it in the tab's one scroll."""
    pg = _open(page_for(viewport={"width": width, "height": height}), note=HUB)
    _wait_title(pg, "Planning Sync")

    assert _box(pg, "#tab-graph .graph-stage")["h"] >= floor - 1


def test_under_a_lens_the_selection_is_named_and_the_open_note_follows_it(
        page_for: Any) -> None:
    """Design review round 2, m7: the lens's selection is labelled at full strength
    even when the lens does not light it; the open note is not its rival."""
    pg = _open(page_for(), note=HUB)
    pg.click(f'#tab-graph .graph-relation[data-id="{HIRING}"]')
    _wait_title(pg, "Hiring Plan")

    _lens(pg, "suspicious")
    labels = {label["id"]: label["alpha"] for label in H.debug(pg)["labels"]}
    assert HIRING not in _lit(pg), "the selection is not what Suspicious lights"
    assert labels.get(HIRING) == 1, "yet it is named in full under its ring"

    _lens(pg, "outgoing")
    labels = {label["id"]: label["alpha"] for label in H.debug(pg)["labels"]}
    assert HUB not in _lit(pg)
    assert labels.get(HUB, 0) < 0.5, "the open note, unlit, is faded like any other"
