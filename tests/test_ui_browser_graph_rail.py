"""The rail's "Graph view" card in a real browser (U2-02 §2.8, §2.12; PR-U U1).

Every §2.11b row marked BR (38 the card, 39 its search, 40 the four buttons),
the §2.8 test (depth-1 labels at rest: at least 8 of 12 at 1440, the rest culled
only by an overlap), the depth control, ⌘/Ctrl+wheel, and the rail's degraded
states. Also the home of the retired ring suites' (PR-U, spec §2.10) rail-side
behaviours: hover lighting only incident edges, titles as text, the lens gate
mirrored by ``graphRefusedHere``, a withheld note never asked about, and a
failed request leaving the note readable. Runs the real ``index.html``, ``css/``
and ``js/`` against stubbed APIs (``tests/ui_graph_tab_harness.py``): no
Postgres, no Ollama. Every id and title is synthetic.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_tab import (  # noqa: F401  (fixtures)
    Page,
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser

CARD = "#note-aside .local-graph"
READY = ("() => { const c = document.querySelector('#note-aside .local-graph .graph-canvas');"
         " return c && c.dataset.state === 'ready'; }")
DEBUG = ("async () => { const v = (await import('/static/js/graph_rail.js')).railView();"
         " return v ? v.debug() : null; }")
RAIL = "(await import('/static/js/graph_rail.js')).railView()"
NEIGHBOURS = {H.nid(100 + i) for i in range(1, 13)}


class RailApi(H.Api):
    """The graph-tab stub, with a settable note payload and a graph-request log."""

    def __init__(self, note: dict[str, Any] | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.note = {**H.NOTE_PAYLOAD, **(note or {})}
        self.stubs["/api/notes/" + H.ROOT_ID] = self.note
        self.stubs["/api/notes/" + H.nid(101)] = {**H.NOTE_PAYLOAD, "id": H.nid(101),
                                                  "title": "Neighbour 01"}

    def route(self, route: Any) -> None:
        path = "/" + route.request.url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
        if path in self.stubs and path.startswith("/api/notes/"):
            self.requests.append(path)
            import json
            route.fulfill(status=200, body=json.dumps(self.stubs[path]),
                          content_type="application/json")
            return
        super().route(route)

    def graph_requests(self) -> list[str]:
        return [r for r in self.requests if "/graph" in r and r.startswith("/api/notes/")]


def _open(page: Page, note_id: str = H.ROOT_ID, *, ready: bool = True) -> None:
    page.pg.evaluate(
        "async id => (await import('/static/js/inspector.js')).openNote(id)", note_id)
    if ready:
        page.pg.wait_for_function(READY, timeout=30_000)


def _debug(page: Page) -> dict[str, Any]:
    info: dict[str, Any] = page.pg.evaluate(DEBUG)
    return info


def _node_at(page: Page, node_id: str) -> tuple[float, float]:
    box = page.pg.eval_on_selector(
        f"{CARD} .graph-canvas", "c => { const r = c.getBoundingClientRect(); return [r.x, r.y]; }")
    (found,) = [n for n in _debug(page)["nodes"] if n["id"] == node_id]
    return box[0] + found["x"], box[1] + found["y"]


def _until(page: Page, script: str, arg: Any = None, timeout: float = 15.0) -> None:
    """Poll an async predicate. (`wait_for_function` takes an async function's
    Promise as truthy, so it cannot wait on a dynamic import.)"""
    deadline = time.monotonic() + timeout
    while not page.pg.evaluate(script, arg):
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {script}")
        time.sleep(0.05)


def _pressed(page: Page, value: str) -> bool:
    selector = f'{CARD} .rail-graph-chip[data-value="{value}"]'
    return page.pg.get_attribute(selector, "aria-pressed") == "true"


def _overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    apart = a["x1"] <= b["x0"] or b["x1"] <= a["x0"] or a["y1"] <= b["y0"] or b["y1"] <= a["y0"]
    return not apart


# --------------------------------------------------------------- the card ---
def test_the_card_is_first_in_the_rail_full_width_with_a_16rem_canvas(page_for: Any) -> None:
    """§2.11b row 38, §2.8 (as amended in PR-U): top of the rail, full rail width,
    a 16rem drawing area."""
    page = page_for(RailApi())
    _open(page)
    first = page.pg.eval_on_selector("#note-aside", "a => a.firstElementChild.className")
    rail_w = page.pg.eval_on_selector("#note-aside", "a => a.clientWidth")
    w, h, rem = page.pg.eval_on_selector(
        CARD, "c => [c.getBoundingClientRect().width,"
              " c.querySelector('.graph-canvas').getBoundingClientRect().height,"
              " parseFloat(getComputedStyle(document.documentElement).fontSize)]")

    assert "local-graph" in first.split()
    assert h == pytest.approx(16 * rem, abs=1)
    assert w >= rail_w - 48  # the rail's inline padding is the only gutter
    assert page.pg.text_content(f"{CARD} > .rail-heading") == "Graph view"
    assert not page.errors, page.errors


def test_every_depth1_neighbour_is_labelled_at_rest_unless_culled_by_an_overlap(
        page_for: Any) -> None:
    """§2.8 BR test: at rest at 1440, ≥8 of 12 depth-1 neighbours labelled; a
    missing one is culled by an overlap (never by a resting fade)."""
    api = RailApi()
    page = page_for(api)
    _open(page)
    info = _debug(page)
    labelled = [lab for lab in info["labels"] if lab["id"] in NEIGHBOURS]

    assert len(labelled) >= 8, [lab["text"] for lab in labelled]
    assert all(lab["alpha"] == 1 for lab in labelled)
    assert len(api.graph_requests()) == 1, api.graph_requests()
    assert all(not _overlap(a, b) for i, a in enumerate(info["labels"])
               for b in info["labels"][i + 1:])
    cut = [lab["text"] for lab in info["labels"]
           if lab["y0"] < 0 or lab["y1"] > info["h"] or lab["x0"] < 0 or lab["x1"] > info["w"]]
    assert not cut, f"names cut by the canvas edge: {cut}"
    root = [lab for lab in info["labels"] if lab["id"] == H.ROOT_ID]
    assert root and root[0]["text"] == "Planning Sync"
    assert min(lab["size"] for lab in labelled) >= 10


def test_nothing_vendored_loads_before_a_note_with_a_rail_graph_is_shown(page_for: Any) -> None:
    """§2.9: the canvas and d3 load with the first rail graph, not at boot."""
    page = page_for(RailApi())
    booted = list(page.static)
    _open(page)

    assert not [u for u in booted if "/static/vendor/d3-" in u or "graph_canvas" in u], booted
    assert [u for u in page.static if "/static/vendor/d3-force" in u]
    assert not [u for u in page.static if "graph_tab" in u]


# ---------------------------------------------------------------- buttons ---
@pytest.mark.parametrize(("label", "mode", "rooted"), [
    ("Local graph", "local", True), ("Workbench", "workbench", True),
    ("Global graph (plain)", "plain", False), ("Global graph", "global", False)])
def test_each_button_opens_its_graph_tab_mode(
        page_for: Any, label: str, mode: str, rooted: bool) -> None:
    """§2.11b row 40: the four buttons open the Graph tab's modes via openGraph."""
    api = RailApi()
    page = page_for(api)
    _open(page)
    before = len(api.graph_requests())
    page.pg.click(f'{CARD} button[aria-label="{label}"]')
    page.pg.wait_for_function(H.READY, timeout=30_000)

    pressed = page.pg.get_attribute(f'#tab-graph .graph-chip[data-value="{mode}"]', "aria-pressed")
    assert pressed == "true"
    assert page.pg.is_visible("#tab-graph")
    tab_rooted = [r for r in api.graph_requests()[before:] if H.ROOT_ID in r]
    assert bool(tab_rooted) == (mode == "local")
    if mode == "workbench" and rooted:
        _until(page, "async id => (await import('/static/js/workbench.js'))"
               ".workbenchState().selectedId === id", H.ROOT_ID)
    assert not page.errors, page.errors


@pytest.mark.parametrize(("width", "pointer_px"), [(1440, 28), (1024, 44)])
def test_the_buttons_are_labelled_icons_sized_for_the_pointer(
        page_for: Any, width: int, pointer_px: int) -> None:
    """§2.8: 28 px icon buttons at ≥1280 with a fine pointer, 44 px at ≤1279;
    each has a tooltip label, an aria-label and a Lucide icon."""
    page = page_for(RailApi(), viewport={"width": width, "height": 900})
    _open(page)
    buttons = page.pg.eval_on_selector_all(
        f"{CARD} .rail-graph-button",
        "bs => bs.map(b => [b.getAttribute('aria-label'), b.title, !!b.querySelector('svg'),"
        " b.getBoundingClientRect().width, b.getBoundingClientRect().height])")

    assert [b[0] for b in buttons] == ["Local graph", "Workbench", "Global graph (plain)",
                                       "Global graph"]
    assert all(b[0] == b[1] and b[2] for b in buttons)
    assert all(b[3] == pytest.approx(pointer_px, abs=0.5) for b in buttons), buttons
    assert all(b[4] == pytest.approx(pointer_px, abs=0.5) for b in buttons), buttons


# ------------------------------------------------------------------ depth ---
def test_the_depth_control_refetches_at_that_depth_and_persists(page_for: Any) -> None:
    """§2.8: 1 | 2 | 3 under the canvas, default 1, persisted in brain-ui-graph-depth;
    one perNoteFetch per depth (`graph?depth=N`)."""
    api = RailApi()
    page = page_for(api)
    _open(page)
    assert api.graph_requests()[-1].endswith("/graph?depth=1")
    assert _pressed(page, "1")

    page.pg.click(f'{CARD} .rail-graph-chip[data-value="2"]')
    _until(page, f"async id => {RAIL}.debug().nodes.some(n => n.id === id)", H.nid(200), 30)

    assert api.graph_requests()[-1].endswith("/graph?depth=2")
    assert page.pg.evaluate("() => localStorage.getItem('brain-ui-graph-depth')") == "2"
    page.pg.reload()
    from tests.ui_boot import wait_for_boot
    wait_for_boot(page.pg)
    _open(page)
    assert api.graph_requests()[-1].endswith("/graph?depth=2")
    assert _pressed(page, "2")


# ------------------------------------------------------------ input, search ---
def test_a_plain_wheel_scrolls_the_rail_and_only_a_modified_wheel_zooms(page_for: Any) -> None:
    """§2.11b row 5 (rail): ⌘/Ctrl+wheel zooms; a plain wheel leaves the camera alone."""
    page = page_for(RailApi())
    _open(page)
    x, y = _node_at(page, H.ROOT_ID)
    k0 = _debug(page)["cam"]["k"]
    page.pg.mouse.move(x, y)
    page.pg.mouse.wheel(0, -200)
    page.pg.wait_for_timeout(150)
    assert _debug(page)["cam"]["k"] == k0

    page.pg.keyboard.down("Control")
    page.pg.mouse.wheel(0, -200)
    page.pg.keyboard.up("Control")
    _until(page, f"async k => {RAIL}.debug().cam.k > k", k0, 5)


def test_search_highlights_counts_and_enter_jumps(page_for: Any) -> None:
    """§2.11b row 39: "Search graph…" above the canvas, title search, Enter jumps."""
    page = page_for(RailApi())
    _open(page)
    box = f"{CARD} .rail-graph-search-input"
    assert page.pg.get_attribute(box, "placeholder") == "Search graph…"
    page.pg.fill(box, "Neighbour 05")
    _until(page, f"async id => JSON.stringify({RAIL}.debug().searchMatches)"
           " === JSON.stringify([id])", H.nid(105), 5)
    assert page.pg.inner_text(f"{CARD} .rail-graph-count")

    page.pg.press(box, "Enter")
    _until(page, f"async id => {RAIL}.debug().focusedId === id", H.nid(105), 5)


def _with_derived(depth: int, title: str | None = None) -> dict[str, Any]:
    """The 12-neighbour graph with the root–Neighbour 01 link a derived one."""
    body = H.local_graph(depth)
    body["edges"][0] = H._derived(H.ROOT_ID, H.nid(101), "shared_thread", 1.0, {})
    if title is not None:
        body["nodes"][1] = {**body["nodes"][1], "title": title}
    return body


def test_hover_shows_a_text_tooltip_and_a_click_opens_the_note(page_for: Any) -> None:
    """§2.8: hover highlight and the derived-relation tooltip (§2.11b row 19, G14
    wording); click to open (in Notes)."""
    api = RailApi(local=_with_derived)
    page = page_for(api)
    _open(page)
    x, y = _node_at(page, H.nid(101))
    page.pg.mouse.move(x, y)
    page.pg.wait_for_function(
        "() => !document.querySelector('#note-aside .local-graph .graph-tooltip').hidden",
        timeout=5_000)
    tip = page.pg.inner_text(f"{CARD} .graph-tooltip")
    assert tip == "Planning Sync — Same email thread · 1.00"

    page.pg.evaluate("() => { window.__noReload = 1; }")
    page.pg.mouse.click(x, y)
    page.pg.wait_for_function(
        "() => document.querySelector('#note-title, h1')?.textContent.includes('Neighbour 01')",
        timeout=10_000)
    assert f"/api/notes/{H.nid(101)}" in api.requests
    assert page.pg.evaluate("() => window.__noReload") == 1, "the click reloaded the page"


def test_a_depth_change_or_a_save_keeps_the_card_and_its_search(page_for: Any) -> None:
    """The card and its view survive a depth change and a save (a new revision):
    the same figure re-lays its view out, and the query in "Search graph…" stays."""
    api = RailApi()
    page = page_for(api)
    _open(page)
    page.pg.eval_on_selector(CARD, "c => { c.dataset.probe = 'kept'; }")
    page.pg.fill(f"{CARD} .rail-graph-search-input", "Neighbour 05")
    matched = (f"async id => JSON.stringify({RAIL}.debug().searchMatches)"
               " === JSON.stringify([id])")
    _until(page, matched, H.nid(105), 5)

    page.pg.click(f'{CARD} .rail-graph-chip[data-value="2"]')
    _until(page, f"async id => {RAIL}.debug().nodes.some(n => n.id === id)", H.nid(200), 30)
    assert page.pg.get_attribute(CARD, "data-probe") == "kept"
    _until(page, matched, H.nid(105), 5)

    asked = len(api.graph_requests())
    page.pg.evaluate("async () => { const s = await import('/static/js/store.js');"
                     " s.bumpNoteRevision(s.state.note.id);"
                     " s.dispatch({ note: { ...s.state.note } }); }")
    deadline = time.monotonic() + 15
    while len(api.graph_requests()) == asked and time.monotonic() < deadline:
        page.pg.wait_for_timeout(50)
    assert api.graph_requests()[asked:] == [f"/api/notes/{H.ROOT_ID}/graph?depth=2"]
    page.pg.wait_for_function(READY, timeout=30_000)
    assert page.pg.get_attribute(CARD, "data-probe") == "kept"
    assert page.pg.input_value(f"{CARD} .rail-graph-search-input") == "Neighbour 05"
    _until(page, matched, H.nid(105), 5)


def test_at_depth_2_the_open_note_stays_near_the_middle(page_for: Any) -> None:
    """The rail anchors the open note (PR-U design review): a root with one
    neighbour that leads to ten more is not pushed to the card's edge."""
    def lopsided(depth: int) -> dict[str, Any]:
        nodes = [H.node(H.ROOT_ID, "Planning Sync", distance=0),
                 H.node(H.nid(101), "Neighbour 01", distance=1)]
        edges = [{"src": H.ROOT_ID, "dst": H.nid(101), "kind": "wiki"}]
        for i in range(2, 12):
            nodes.append(H.node(H.nid(200 + i), f"Far Note {i:02d}", distance=2))
            edges.append({"src": H.nid(101), "dst": H.nid(200 + i), "kind": "wiki"})
        return H.payload(nodes, edges, scope="note", root=H.ROOT_ID, depth=2)

    page = page_for(RailApi(local=lopsided))
    _open(page)
    info = _debug(page)
    (root,) = [n for n in info["nodes"] if n["id"] == H.ROOT_ID]

    assert abs(root["x"] / info["w"] - 0.5) <= 0.2, root
    assert abs(root["y"] / info["h"] - 0.5) <= 0.2, root


def test_with_storage_off_the_depth_lasts_the_session(page_for: Any) -> None:
    """Regression (PR #208 code review): with the depth key unreadable, a chosen
    depth still carries to the next note's card."""
    api = RailApi()
    page = page_for(api)
    page.pg.add_init_script("""(() => {
      const off = (fn) => function (k, ...rest) {
        if (k === 'brain-ui-graph-depth') throw new Error('storage off');
        return fn.call(this, k, ...rest); };
      Storage.prototype.getItem = off(Storage.prototype.getItem);
      Storage.prototype.setItem = off(Storage.prototype.setItem); })()""")
    page.pg.reload()
    from tests.ui_boot import wait_for_boot
    wait_for_boot(page.pg)
    _open(page)
    page.pg.click(f'{CARD} .rail-graph-chip[data-value="2"]')
    _until(page, f"async id => {RAIL}.debug().nodes.some(n => n.id === id)", H.nid(200), 30)

    _open(page, H.nid(101))
    assert api.graph_requests()[-1] == f"/api/notes/{H.nid(101)}/graph?depth=2"
    assert _pressed(page, "2")


def test_discs_stop_growing_while_the_fit_zooms_on(page_for: Any) -> None:
    """The rail's discs stay at their world size past zoom 1 (`discZoomMax`), and
    the fit keeps equal room over and under the nodes (`fitLabelRoom`, both edges)."""
    page = page_for(RailApi())
    _open(page)
    info = _debug(page)
    (root,) = [n for n in info["nodes"] if n["id"] == H.ROOT_ID]
    world = page.pg.evaluate("async () => { const M = await import('/static/graph_model.js');"
                             " return M.radius(12, M.VIEW_CONFIGS.rail, '2026-11-02'); }")

    assert info["cam"]["k"] > 1.2
    assert root["r"] == pytest.approx(world, abs=0.05)
    top = min(n["y"] - n["r"] for n in info["nodes"])
    bottom = info["h"] - max(n["y"] + n["r"] for n in info["nodes"])
    assert abs(top - bottom) < 2, (top, bottom)


def test_escape_clears_the_search(page_for: Any) -> None:
    """Escape in "Search graph…" empties it and lifts the highlight, and that
    Escape stops at the box: nothing above it (a page-level Escape) sees it. With
    the box already empty, Escape goes on up as usual. Chromium clears a search
    box on Escape by itself, so the bubbling is what pins the card's handler."""
    page = page_for(RailApi())
    _open(page)
    page.pg.evaluate("() => { window.__escapes = 0; window.addEventListener('keydown',"
                     " (e) => { if (e.key === 'Escape') window.__escapes += 1; }); }")
    box = f"{CARD} .rail-graph-search-input"
    page.pg.fill(box, "Neighbour 05")
    _until(page, f"async () => ({RAIL}.debug().searchMatches || []).length === 1", None, 5)
    page.pg.press(box, "Escape")

    assert page.pg.input_value(box) == ""
    _until(page, f"async () => {RAIL}.debug().searchMatches === null", None, 5)
    assert page.pg.inner_text(f"{CARD} .rail-graph-count") == ""
    assert page.pg.evaluate("() => window.__escapes") == 0, "the clearing Escape bubbled"
    page.pg.press(box, "Escape")
    assert page.pg.evaluate("() => window.__escapes") == 1, "an Escape on an empty box is kept"


def test_the_legend_names_the_tiers_and_link_kinds_drawn(page_for: Any) -> None:
    """§2.8: the compact legend: the tier dots and the solid and dashed lines, only
    for what the card draws."""
    def local(depth: int) -> dict[str, Any]:
        body = _with_derived(depth)
        body["nodes"][2] = {**body["nodes"][2], "tier": "ingested"}
        return body

    page = page_for(RailApi(local=local))
    _open(page)
    items = page.pg.eval_on_selector_all(
        f"{CARD} .rail-graph-legend .graph-legend-item",
        "rows => rows.map(r => [r.textContent, r.firstElementChild.className])")

    assert items == [["Vault note", "graph-legend-dot"], ["Ingested note", "graph-legend-dot"],
                     ["Written link", "graph-legend-line is-solid"],
                     ["Derived link", "graph-legend-line is-dashed"]]


def test_laying_out_shows_inline_and_clears_when_drawn(page_for: Any) -> None:
    """§2.12: "Laying out…" inline while the layout runs; empty once drawn."""
    page = page_for(RailApi())
    page.pg.evaluate("""() => { window.__statuses = [];
      new MutationObserver(() => { const s = document.querySelector(
        '#note-aside .local-graph .rail-graph-status');
        if (s && s.textContent) window.__statuses.push(s.textContent); })
      .observe(document.body, { subtree: true, childList: true, characterData: true }); }""")
    _open(page)

    assert "Laying out…" in page.pg.evaluate("() => window.__statuses")
    assert page.pg.inner_text(f"{CARD} .rail-graph-status") == ""


def test_an_empty_title_is_called_untitled(page_for: Any) -> None:
    """The ring named a nameless note "Untitled"; the card does too (its label, and search)."""
    def local(depth: int) -> dict[str, Any]:
        body = H.local_graph(depth)
        body["nodes"][1] = {**body["nodes"][1], "title": ""}
        return body

    page = page_for(RailApi(local=local))
    _open(page)
    assert "Untitled" in [lab["text"] for lab in _debug(page)["labels"]]
    page.pg.fill(f"{CARD} .rail-graph-search-input", "untitled")
    _until(page, f"async id => JSON.stringify({RAIL}.debug().searchMatches)"
           " === JSON.stringify([id])", H.nid(101), 5)


def test_hover_lights_only_the_hovered_notes_edges(page_for: Any) -> None:
    """Exactly the edges touching the hovered node are lit; every other edge dims."""
    page = page_for(RailApi())
    _open(page)
    target = H.nid(105)
    x, y = _node_at(page, target)
    page.pg.mouse.move(x, y)
    _until(page, f"async id => {RAIL}.debug().hoveredId === id", target, 5)
    lit = {(e["src"], e["dst"]): e["lit"] for e in _debug(page)["edges"]}

    assert [k for k, v in lit.items() if v == "active"] == [(H.ROOT_ID, target)]
    assert len(lit) == 12 and all(v == "dim" for k, v in lit.items() if k[1] != target)
    page.pg.mouse.move(2, 2)
    _until(page, f"async () => !{RAIL}.debug().hoveredId", None, 5)


def test_a_long_title_is_cut_at_rest_and_whole_on_hover(page_for: Any) -> None:
    """The rail's label cap (``labelMax`` 30): cut with an ellipsis at rest, the
    whole title while the node is hovered, cut only where the card is narrower than
    it (GS-00b §2.6: any label wider than the canvas is cut to fit it)."""
    long_title = "Neighbour With A Deliberately Long Synthetic Title"
    body = H.payload([H.node(H.ROOT_ID, "Planning Sync", distance=0),
                      H.node(H.nid(101), long_title, distance=1)],
                     [{"src": H.ROOT_ID, "dst": H.nid(101), "kind": "wiki"}],
                     scope="note", root=H.ROOT_ID, depth=1)
    page = page_for(RailApi(local=lambda depth: body))
    _open(page)

    def label() -> str:
        (found,) = [lab["text"] for lab in _debug(page)["labels"] if lab["id"] == H.nid(101)]
        return found

    assert label() == long_title[:29] + "…"
    x, y = _node_at(page, H.nid(101))
    page.pg.mouse.move(x, y)
    _until(page, f"async ([id, n]) => {RAIL}.debug().labels"
           ".some(lab => lab.id === id && [...lab.text].length > n)", [H.nid(101), 30], 5)
    info = _debug(page)
    (hovered,) = [lab for lab in info["labels"] if lab["id"] == H.nid(101)]

    text = hovered["text"]
    full_width = page.pg.eval_on_selector(f"{CARD} .graph-canvas", """(canvas, [lab, title]) => {
      const ctx = document.createElement('canvas').getContext('2d');
      ctx.font = `${lab.weight} ${lab.size}px ${getComputedStyle(canvas.parentElement).fontFamily}`;
      return ctx.measureText(title).width;
    }""", [hovered, long_title])
    if full_width <= info["w"] - 4:
        assert text == long_title
    else:
        assert text.endswith("\u2026") and long_title.startswith(text[:-1]), text
    assert hovered["x0"] >= 0 and hovered["x1"] <= info["w"], "the hovered name fits the card"


def test_titles_reach_the_card_as_text(page_for: Any) -> None:
    """Titles are never markup: a title written like HTML is drawn as its characters."""
    hostile = '<img src=x onerror="window.__pwned=1">'
    page = page_for(RailApi(local=lambda depth: _with_derived(depth, hostile)))
    _open(page)
    x, y = _node_at(page, H.ROOT_ID)
    page.pg.mouse.move(x, y)
    page.pg.wait_for_function(
        "() => !document.querySelector('#note-aside .local-graph .graph-tooltip').hidden",
        timeout=5_000)

    assert page.pg.evaluate("() => window.__pwned === undefined")
    assert not page.pg.query_selector(f"{CARD} img")
    assert hostile in page.pg.inner_text(f"{CARD} .graph-tooltip")
    assert any(lab["text"].startswith(hostile[:20]) for lab in _debug(page)["labels"])


# ----------------------------------------------------------------- states ---
def test_a_confidential_root_is_refused_without_asking(page_for: Any) -> None:
    """§2.12: strict lens, confidential root: the sentence, and no graph request."""
    api = RailApi(note={"sensitivity": "confidential"})
    page = page_for(api)
    _open(page, ready=False)
    page.pg.wait_for_selector(f"{CARD} .rail-graph-refused")

    assert page.pg.inner_text(f"{CARD} .rail-graph-refused") == (
        "The graph is hidden for confidential notes on this server.")
    assert not api.graph_requests()
    assert not page.pg.query_selector(f"{CARD} canvas")


def test_a_draft_root_says_so_without_asking(page_for: Any) -> None:
    """§2.12: "Drafts are not in the graph until published."; no request."""
    api = RailApi(note={"draft": True})
    page = page_for(api)
    _open(page, ready=False)
    page.pg.wait_for_selector(f"{CARD} .rail-graph-draft")

    assert page.pg.inner_text(f"{CARD} .rail-graph-draft") == (
        "Drafts are not in the graph until published.")
    assert not api.graph_requests()


@pytest.mark.parametrize(
    ("titles", "bodies", "requested"),
    [(False, True, False), (True, True, True), (True, False, True)],
    ids=["titles-off", "titles-and-bodies-on", "titles-on-bodies-off"],
)
def test_the_graph_gate_mirrors_the_route_on_the_titles_lens_alone(
        page_for: Any, titles: bool, bodies: bool, requested: bool) -> None:
    """``graphRefusedHere`` is ``routes_graph``'s gate and nothing else: a
    confidential note is graphed exactly when titles are served, whatever the
    bodies lens says. (``titles-on-bodies-off`` would be withheld by the note
    route on a real server; it pins that the predicate ignores the bodies lens.)"""
    api = RailApi(note={"sensitivity": "confidential"})
    api.stubs["/api/health"] = {**H.BASE_STUBS["/api/health"],
                                "serve_confidential_titles": titles,
                                "serve_confidential_bodies": bodies}
    page = page_for(api)
    _open(page, ready=requested)
    if not requested:
        page.pg.wait_for_selector(f"{CARD} .rail-graph-refused")

    assert bool(api.graph_requests()) is requested, api.graph_requests()
    assert (page.pg.query_selector(f"{CARD} .rail-graph-refused") is None) is requested
    assert not page.errors, page.errors


def test_a_withheld_note_never_requests_its_graph(page_for: Any) -> None:
    """Withheld (the body is not served) is stricter than the route's gate: nothing
    about a withheld note is drawn or asked for, not even who it links with."""
    api = RailApi(note={"withheld": "Synthetic withheld notice."})
    page = page_for(api)
    _open(page, ready=False)
    page.pg.wait_for_selector("#inspector p.withheld")
    # A BOUNDED ABSENCE CHECK, not a sleep-to-pass: absence has no event to wait
    # for, so this only gives a wrongly-issued request time to reach the stub.
    page.pg.wait_for_timeout(300)

    assert f"/api/notes/{H.ROOT_ID}" in api.requests, "precondition: the note was asked for"
    assert not api.graph_requests(), api.graph_requests()
    assert not page.pg.query_selector(CARD)
    assert not page.errors, page.errors


def test_an_isolated_note_shows_the_lone_node_and_says_so(page_for: Any) -> None:
    """§2.8: the lone node and "No links to or from this note"."""
    lone = H.payload([H.node(H.ROOT_ID, "Planning Sync", distance=0)], [],
                     scope="note", root=H.ROOT_ID, depth=1)
    page = page_for(RailApi(local=lambda depth: lone))
    _open(page)

    assert [n["id"] for n in _debug(page)["nodes"]] == [H.ROOT_ID]
    assert page.pg.inner_text(f"{CARD} .rail-graph-notes") == "No links to or from this note"


def test_an_unlinked_vault_names_the_commands(page_for: Any) -> None:
    """§2.12: corpus_linked false: "No links in this vault yet — run brain vault sync."
    and, with derived unbuilt, the relink-derived sentence. Neither is a button."""
    lone = H.payload([H.node(H.ROOT_ID, "Planning Sync", distance=0)], [], scope="note",
                     root=H.ROOT_ID, depth=1, corpus_linked=False, derived_built=False)
    page = page_for(RailApi(local=lambda depth: lone))
    _open(page)
    text = page.pg.inner_text(f"{CARD} .rail-graph-notes")

    assert "No links in this vault yet — run brain vault sync." in text
    assert "Derived links come from brain vault relink-derived." in text
    assert not page.pg.query_selector(f"{CARD} .rail-graph-notes button")


@pytest.mark.parametrize("truncated", [0, 7])
def test_a_capped_payload_says_how_many_more(page_for: Any, truncated: int) -> None:
    """§2.12: over the cap: "+N more not shown"; under it, no such line."""
    def local(depth: int) -> dict[str, Any]:
        return {**H.local_graph(depth), "truncated_nodes": truncated}

    page = page_for(RailApi(local=local))
    _open(page)
    more = page.pg.query_selector(f"{CARD} .rail-graph-more")
    if truncated:
        assert more is not None and more.inner_text() == f"+{truncated} more not shown"
    else:
        assert more is None


@pytest.mark.parametrize("reply", [
    (503, {"error": {"code": "db_unavailable", "message": "down"}}),
    (500, {"error": {"code": "internal", "message": "synthetic failure"}}),
    (403, {"error": {"code": "graph_withheld", "message": "synthetic refusal"}}),
    (200, {"nodes": "not a list"}),
], ids=["503", "500", "403-graph-withheld", "malformed"])
def test_a_failed_or_malformed_graph_is_silent(page_for: Any, reply: Any) -> None:
    """§2.12: a failure, the server's own 403 refusal or a malformed payload
    draws no card, raises nothing and leaves the note readable."""
    api = RailApi(local=lambda depth: reply)
    page = page_for(api)
    _open(page, ready=False)
    page.pg.wait_for_function(
        "n => performance.getEntriesByType('resource')"
        ".filter(e => e.name.includes('/graph?')).length >= n",
        arg=1, timeout=10_000)
    page.pg.wait_for_timeout(300)

    assert not page.pg.query_selector(CARD)
    assert page.pg.query_selector(".note-body") is not None, "the note is not readable"
    assert not [e for e in page.errors if "pageerror" in e]
    toasts = page.pg.eval_on_selector_all(".toast", "ts => ts.map(t => t.textContent)")
    assert not [t for t in toasts if t.strip()]


def test_editing_removes_the_card(page_for: Any) -> None:
    """A graph beside raw markdown describes a rendering the reader is not looking at."""
    page = page_for(RailApi())
    _open(page)
    patch = "async e => (await import('/static/js/store.js')).dispatch({ editing: e })"
    page.pg.evaluate(patch, True)
    assert not page.pg.query_selector(CARD)
    page.pg.evaluate(patch, False)
    page.pg.wait_for_function(READY, timeout=30_000)
