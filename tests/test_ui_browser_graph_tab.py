"""The Graph tab in a real browser (U2-02 §2.4–§2.6, §2.11, §2.12, §2.13; PR-S S8).

Runs the real ``index.html`` and the real ``css/`` and ``js/`` against stubbed
APIs (``tests/ui_graph_tab_harness.py``): no Postgres, no Ollama. Each test
names the parity row (§2.11 BT rows, §2.11a Ported/Superseded rows) or the
degraded state (§2.12) it pins. State is read from the view's ``debug()``
snapshot and from the DOM; the canvas pixels are never compared.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.ui_boot import wait_for_boot
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

_NETWORK_NOISE = "Failed to load resource"
_VIEWPORT = {"width": 1440, "height": 900}

#: §2.13 CI floor: pan/drag at 1500 nodes / 6000 edges holds ≥ 20 fps over 2 s.
FPS_FLOOR = 20
FPS_WINDOW_S = 2.0


@pytest.fixture(scope="module", name="origin")
def _origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture(scope="module", name="browser")
def _browser_fixture() -> Iterator[Any]:
    sync_api = pytest.importorskip(
        "playwright.sync_api", reason='Playwright not installed — `pip install -e ".[browser]"`')
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


class Page:
    """One booted page with its stub table, request log and error log."""

    def __init__(self, browser: Any, origin: str, api: H.Api, **context: Any) -> None:
        self.api = api
        self.errors: list[str] = []
        self.ctx = browser.new_context(viewport=context.pop("viewport", _VIEWPORT), **context)
        self.pg = self.ctx.new_page()
        self.static: list[str] = []
        self.pg.on("pageerror", lambda exc: self.errors.append(f"pageerror: {exc}"))
        self.pg.on("console", lambda msg: (
            self.errors.append(f"console: {msg.text}")
            if msg.type == "error" and _NETWORK_NOISE not in msg.text else None))
        self.pg.on("request", lambda req: self.static.append(req.url)
                   if "/static/" in req.url else None)
        self.pg.route("**/api/**", api.route)
        self.pg.goto(f"{origin}/static/index.html")
        wait_for_boot(self.pg)

    def close(self) -> None:
        self.ctx.close()


@pytest.fixture(name="page_for")
def _page_for(browser: Any, origin: str) -> Iterator[Any]:
    opened: list[Page] = []

    def make(api: H.Api | None = None, **context: Any) -> Page:
        page = Page(browser, origin, api or H.Api(), **context)
        opened.append(page)
        return page

    yield make
    for page in opened:
        page.close()


def _notice(pg: Any) -> str:
    text: str = pg.inner_text("#tab-graph .graph-notice")
    return text


def _wait_notice(pg: Any, fragment: str) -> None:
    pg.wait_for_function(
        "f => (document.querySelector('#tab-graph .graph-notice') || {}).textContent"
        "?.includes(f)", arg=fragment, timeout=15_000)


# ------------------------------------------------------------------ boot ---
def test_nothing_graph_related_loads_until_the_tab_is_shown(page_for: Any) -> None:
    """§2.13: no graph vendor (d3-force / d3-quadtree) and no graph module at boot.

    ``vendor/lucide-icons.js`` is the one vendor file the shell itself loads at
    boot (js/icons.js, foundation-owned); it is not the graph's.
    """
    page = page_for()
    booted = list(page.static)

    assert not [u for u in booted if "/static/vendor/d3-" in u], booted
    assert not [u for u in booted if "graph_tab" in u or "graph_canvas" in u], booted

    H.open_tab(page.pg)

    assert any("/static/vendor/d3-force.js" in u for u in page.static)
    assert page.errors == []


def test_the_tab_sits_between_notes_and_ingest_and_shows_four_modes(page_for: Any) -> None:
    """§2.6, §2.7: Global / Local / Workbench / Plain (PR-T registers the Workbench)."""
    page = page_for()
    H.open_tab(page.pg)

    tabs = page.pg.eval_on_selector_all(".tab", "bs => bs.map(b => b.dataset.tab)")
    modes = page.pg.eval_on_selector_all("#tab-graph .graph-modes .graph-chip",
                                         "bs => bs.map(b => b.textContent)")

    assert tabs[:3] == ["notes", "graph", "ingest"]
    assert modes == ["Global", "Local", "Workbench", "Plain"]
    assert page.pg.get_attribute('#tab-graph .graph-modes [data-value="global"]',
                                 "aria-pressed") == "true"
    assert page.pg.is_hidden("#tab-notes")


# ------------------------------------------------------------ rendering ---
def test_global_draws_every_connected_note_and_hides_the_orphan(page_for: Any) -> None:
    """BT Global: all notes, orphans hidden by default; "Show unconnected" reveals them."""
    page = page_for()
    H.open_tab(page.pg)

    drawn = {n["id"] for n in H.debug(page.pg)["nodes"]}
    assert len(drawn) == 6 and H.nid(6) not in drawn

    page.pg.click("#tab-graph .graph-switch")
    drawn_all = {n["id"] for n in H.debug(page.pg)["nodes"]}

    assert H.nid(6) in drawn_all
    assert "7 notes" in page.pg.get_attribute("#tab-graph .graph-host", "aria-label")


def test_the_legend_names_tier_and_link_kinds(page_for: Any) -> None:
    """2.11a Ported: the legend (current / vault / ingested / written / derived)."""
    page = page_for()
    H.open_tab(page.pg)

    legend = page.pg.inner_text("#tab-graph .graph-legend")

    for label in ("Vault note", "Ingested note", "Written link", "Derived link"):
        assert label in legend


def test_chips_filter_in_place_without_a_relayout(page_for: Any) -> None:
    """BT row 43: a tier chip filters what is drawn; positions do not move."""
    page = page_for()
    H.open_tab(page.pg)
    before = {n["id"]: (round(n["x"]), round(n["y"])) for n in H.debug(page.pg)["nodes"]}

    page.pg.click('#tab-graph .graph-tiers [data-value="vault"]')
    after = {n["id"]: (round(n["x"]), round(n["y"])) for n in H.debug(page.pg)["nodes"]}

    # Vault only: the ingested notes go, and so does nothing else connected.
    assert set(after) == {H.ROOT_ID, H.nid(2), H.nid(4), H.nid(5)}
    assert all(after[i] == before[i] for i in after)
    focused = page.pg.evaluate("document.activeElement.dataset.value")
    assert focused == "vault", "a chip click keeps keyboard focus on the chip"

    page.pg.click('#tab-graph .graph-tiers [data-value="vault"]')
    assert len(H.debug(page.pg)["nodes"]) == 6


def test_filters_that_match_nothing_offer_a_reset(page_for: Any) -> None:
    """§2.12: "No notes match these filters." with a Reset filters button."""
    page = page_for()
    H.open_tab(page.pg)

    page.pg.click('#tab-graph .graph-tiers [data-value="ingested"]')
    page.pg.click('#tab-graph .graph-sources [data-value="manual"]')
    _wait_notice(page.pg, "No notes match these filters.")
    page.pg.click("#tab-graph .graph-reset")

    # Reset clears every chip AND shows the unconnected notes: everything is back.
    assert len(H.debug(page.pg)["nodes"]) == 7
    assert "No notes match" not in _notice(page.pg)


# --------------------------------------------------------------- tooltip ---
def test_hovering_a_node_shows_the_g14_derived_lines(page_for: Any) -> None:
    """G14: "Same email thread · 1.00", "Same day with a shared participant · 0.70",
    "3 shared participants · 0.40" — strongest first."""
    page = page_for()
    H.open_tab(page.pg)
    x, y = H.node_at(page.pg, H.ROOT_ID)

    page.pg.mouse.move(x, y)
    page.pg.wait_for_selector("#tab-graph .graph-tooltip:not([hidden])")
    lines = page.pg.eval_on_selector_all("#tab-graph .graph-tooltip > *",
                                         "ns => ns.map(n => n.textContent)")

    # The title is not repeated (design review m3): hover draws it as the label.
    assert lines == [
        "Vendor Evaluation — Same email thread · 1.00",
        "Retro Notes — Same day with a shared participant · 0.70",
        "Roadmap Draft — 3 shared participants · 0.40",
    ]
    page.pg.mouse.move(2, 2)
    assert page.pg.is_hidden("#tab-graph .graph-tooltip")


def test_an_edge_with_a_confidential_endpoint_shows_the_rule_name_only(page_for: Any) -> None:
    """G14: the server omits ``evidence`` (and the weight is withheld from the line)."""
    graph = H.small_graph()
    for edge in graph["edges"]:
        edge.pop("evidence", None)
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)
    x, y = H.node_at(page.pg, H.ROOT_ID)

    page.pg.mouse.move(x, y)
    page.pg.wait_for_selector("#tab-graph .graph-tooltip:not([hidden])")
    text = page.pg.inner_text("#tab-graph .graph-tooltip")

    assert "Vendor Evaluation — Same email thread" in text
    assert "Roadmap Draft — Shared participant" in text
    assert "·" not in text and "3 shared" not in text


# -------------------------------------------------------- search / keys ---
def test_search_counts_matches_and_escape_clears_it(page_for: Any) -> None:
    """BT search: title and tag match, a live count, Escape clears first."""
    page = page_for()
    H.open_tab(page.pg)

    page.pg.fill("#graph-search", "planning")
    page.pg.wait_for_function(
        "() => document.getElementById('graph-count').textContent === '3 matches'")
    page.pg.fill("#graph-search", "budget")
    page.pg.wait_for_function(
        "() => document.getElementById('graph-count').textContent === '1 match'")
    page.pg.press("#graph-search", "Escape")

    assert page.pg.input_value("#graph-search") == ""
    assert page.pg.evaluate("document.body.dataset.tab") == "graph"


def test_keyboard_moves_focus_and_announces_the_note(page_for: Any) -> None:
    """2.11a Ported: arrows / ] [ move a focus ring; the announcer reads it."""
    page = page_for()
    H.open_tab(page.pg)

    page.pg.focus("#tab-graph .graph-host")
    page.pg.keyboard.press("ArrowRight")
    focused = H.debug(page.pg)["focusedId"]
    page.pg.keyboard.press("]")

    assert focused
    assert H.debug(page.pg)["focusedId"]
    announced = page.pg.inner_text("#tab-graph p.graph-sr[aria-live]")
    assert "link" in announced


def test_escape_walks_back_to_the_previous_tab(page_for: Any) -> None:
    """§2.6: Escape clears search, then focus, then returns to the tab you came from."""
    page = page_for()
    page.pg.click('.tab[data-tab="ingest"]')
    H.open_tab(page.pg)

    page.pg.focus("#tab-graph .graph-host")
    page.pg.keyboard.press("Escape")

    assert page.pg.evaluate("document.body.dataset.tab") == "ingest"
    assert page.errors == []


def test_cmd_g_toggles_the_graph(page_for: Any) -> None:
    """2.11a Ported: ⌘G / Ctrl+G opens the graph (Global with no note open) and back."""
    page = page_for()
    page.pg.focus("body")

    page.pg.keyboard.press("Control+g")
    page.pg.wait_for_function(H.READY)
    assert page.pg.evaluate("document.body.dataset.tab") == "graph"

    page.pg.keyboard.press("Control+g")
    page.pg.wait_for_function("() => document.body.dataset.tab === 'notes'")


def test_cmd_g_opens_local_around_the_open_note(page_for: Any) -> None:
    """BT row 35: with a note open, ⌘G opens Local rooted on THAT note."""
    page = page_for()
    page.pg.evaluate("async (id) => { window.__store = await import('/static/js/store.js');"
                     " (await import('/static/js/inspector.js')).openNote(id); }", H.ROOT_ID)
    page.pg.wait_for_function("(id) => window.__store.state.selectedId === id", arg=H.ROOT_ID)
    page.pg.focus("body")

    page.pg.keyboard.press("Control+g")
    page.pg.wait_for_function(H.READY)

    pressed = page.pg.get_attribute(
        '#tab-graph .graph-modes [data-value="local"]', "aria-pressed")
    assert pressed == "true"
    assert any(r.startswith(f"/api/notes/{H.ROOT_ID}/graph?depth=1") for r in page.api.requests)
    assert {n["id"] for n in H.debug(page.pg)["nodes"]} >= {H.ROOT_ID, H.nid(101)}


def test_slash_focuses_the_graph_search_on_the_graph_tab(page_for: Any) -> None:
    page = page_for()
    H.open_tab(page.pg)
    page.pg.focus("#tab-graph .graph-host")

    page.pg.keyboard.press("/")
    page.pg.wait_for_function("() => document.activeElement.id === 'graph-search'")


# ------------------------------------------------------------- opening ---
def test_clicking_a_node_opens_the_note_in_the_notes_tab(page_for: Any) -> None:
    """BT Global: a click opens the note (through the inspector's draft guard)."""
    page = page_for()
    H.open_tab(page.pg)
    x, y = H.node_at(page.pg, H.ROOT_ID)

    page.pg.mouse.click(x, y)
    page.pg.wait_for_function("() => document.body.dataset.tab === 'notes'")

    assert any(r.startswith(f"/api/notes/{H.ROOT_ID}") and "graph" not in r
               for r in page.api.requests)


def test_a_drag_does_not_open_the_note(page_for: Any) -> None:
    """GI:1797-1842: a press that moves ≥ 4 px is a drag; the node is pinned."""
    page = page_for()
    H.open_tab(page.pg)
    x, y = H.node_at(page.pg, H.nid(4))

    page.pg.mouse.move(x, y)
    page.pg.mouse.down()
    page.pg.mouse.move(x + 30, y + 20, steps=6)
    page.pg.mouse.up()

    assert page.pg.evaluate("document.body.dataset.tab") == "graph"
    (moved,) = [n for n in H.debug(page.pg)["nodes"] if n["id"] == H.nid(4)]
    assert moved["pinned"] is True


# --------------------------------------------------------------- modes ---
def test_local_mode_fetches_the_rooted_graph_and_depth_refetches(page_for: Any) -> None:
    """BT Local: openGraph("local", id) → /api/notes/{id}/graph?depth=1; depth 2 refetches."""
    page = page_for()
    page.pg.evaluate(f"async () => (await import('/static/js/graph_tab.js'))"
                     f".openGraph('local', '{H.ROOT_ID}')")
    page.pg.wait_for_function(H.READY)

    assert f"/api/notes/{H.ROOT_ID}/graph?depth=1" in page.api.requests
    assert page.pg.is_visible("#tab-graph .graph-depth")
    assert len(H.debug(page.pg)["nodes"]) == 13

    page.pg.click('#tab-graph .graph-depth [data-value="2"]')
    page.pg.wait_for_function("() => document.querySelector('#tab-graph .graph-root')"
                              ".getAttribute('aria-busy') === 'false'")
    page.pg.wait_for_function(H.READY)

    assert f"/api/notes/{H.ROOT_ID}/graph?depth=2" in page.api.requests
    assert len(H.debug(page.pg)["nodes"]) == 14


def test_local_with_no_note_open_says_so(page_for: Any) -> None:
    page = page_for()
    H.open_tab(page.pg)

    page.pg.click('#tab-graph .graph-modes [data-value="local"]')

    _wait_notice(page.pg, "Open a note to see its local graph.")


def test_plain_adds_tag_nodes_and_shows_the_chips(page_for: Any) -> None:
    """BT Plain: notes plus ``#tag`` nodes; the tier/source chips apply.

    GS-00 ruling (§2.14): tag nodes are off by default, behind the Tags chip.
    """
    page = page_for()
    H.open_tab(page.pg)

    page.pg.click('#tab-graph .graph-modes [data-value="plain"]')
    page.pg.wait_for_function(H.READY)
    before = {n["id"] for n in H.debug(page.pg)["nodes"]}
    page.pg.click('#tab-graph .graph-tags [data-value="all"]')
    page.pg.wait_for_function(H.READY)
    ids = {n["id"] for n in H.debug(page.pg)["nodes"]}

    assert not any(i.startswith("tag:") for i in before)
    assert {"tag:planning", "tag:retro"} <= ids
    assert page.pg.is_visible("#tab-graph .graph-tiers")


def test_the_list_view_is_the_text_alternative(page_for: Any) -> None:
    """Gate 5: the List button shows a table of the visible notes, most linked first."""
    page = page_for()
    H.open_tab(page.pg)

    page.pg.click("#graph-list-toggle")
    rows = page.pg.eval_on_selector_all(
        "#tab-graph .graph-table tbody tr",
        "rs => rs.map(r => r.cells[0].querySelector('.graph-link').textContent)",
    )
    assert page.pg.locator(".graph-table .graph-note-focus").all_inner_texts() == ["Focus"] * 6
    assert rows[0] == "Planning Sync"
    assert len(rows) == 6
    assert page.pg.get_attribute("#graph-list-toggle", "aria-pressed") == "true"
    page.pg.click("#tab-graph .graph-table .graph-link >> nth=0")
    page.pg.wait_for_function("() => document.body.dataset.tab === 'notes'")


# ------------------------------------------------------- degraded §2.12 ---
@pytest.mark.parametrize(("stub", "expected"), [
    ((403, {"error": {"code": "graph_withheld", "message": "x"}}),
     "The graph is hidden for confidential notes on this server."),
    ((503, {"error": {"code": "db_unavailable", "message": "x"}}),
     "The graph could not be loaded: the database is unavailable."),
    ((200, {"nodes": "nope"}), "The graph could not be drawn."),
    ((200, H.payload([], [])), "Nothing to draw yet. Add a note or ingest something."),
])
def test_degraded_states_say_what_happened(page_for: Any, stub: Any, expected: str) -> None:
    page = page_for(H.Api(graph=stub))
    page.pg.click('.tab[data-tab="graph"]')

    _wait_notice(page.pg, expected)

    assert page.errors == []


def test_a_503_retries(page_for: Any) -> None:
    api = H.Api(graph=(503, {"error": {"code": "db_unavailable", "message": "x"}}))
    page = page_for(api)
    page.pg.click('.tab[data-tab="graph"]')
    _wait_notice(page.pg, "database is unavailable")

    api.stubs["/api/graph"] = H.small_graph()
    page.pg.click("#tab-graph .graph-retry")
    page.pg.wait_for_function(H.READY)

    assert len(H.debug(page.pg)["nodes"]) == 6


def test_draft_root_says_drafts_are_not_in_the_graph(page_for: Any) -> None:
    api = H.Api(local=(403, {"error": {"code": "graph_draft", "message": "x"}}))
    page = page_for(api)
    page.pg.evaluate(f"async () => (await import('/static/js/graph_tab.js'))"
                     f".openGraph('local', '{H.ROOT_ID}')")

    _wait_notice(page.pg, "Drafts are not in the graph until published.")


def test_unlinked_corpus_and_unbuilt_derived_links_are_explained(page_for: Any) -> None:
    graph = H.small_graph()
    graph.update(corpus_linked=False, derived_built=False, truncated_nodes=4, total_nodes=11)
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)

    notice = _notice(page.pg)

    assert "brain vault relink-derived" in notice
    assert "Showing 7 of 11 notes, most connected first." in page.pg.inner_text(".graph-scope")


# -------------------------------------------------- layout / a11y gates ---
def _contrast_script() -> str:
    return """() => {
      const probe = document.createElement('span');
      document.body.append(probe);
      const rgb = (token) => {
        probe.style.color = `var(${token})`;
        const c = getComputedStyle(probe).color;
        const ctx = document.createElement('canvas').getContext('2d');
        ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1);
        return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3);
      };
      const lum = ([r, g, b]) => [r, g, b].map(v => v / 255)
        .map(v => v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
        .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
      const ratio = (a, b) => { const [x, y] = [lum(rgb(a)), lum(rgb(b))].sort((p, q) => q - p);
        return (x + 0.05) / (y + 0.05); };
      const out = Object.fromEntries(['--tier-vault', '--tier-ingested', '--accent']
        .map(t => [t, ratio(t, '--paper')]));
      probe.remove();
      return out;
    }"""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_tier_colours_hold_3_to_1_against_paper(page_for: Any, theme: str) -> None:
    """Gate 4 (WCAG 1.4.11 non-text contrast): node fills ≥ 3:1 on --paper."""
    page = page_for(color_scheme=theme)
    page.pg.evaluate(f"document.documentElement.dataset.theme = '{theme}'")

    ratios = page.pg.evaluate(_contrast_script())

    assert all(r >= 3.0 for r in ratios.values()), ratios


# ---------------------------------------------------------- perf floor ---
def test_pan_holds_the_ci_fps_floor_at_1500_nodes(page_for: Any) -> None:
    """§2.13 CI floor: pan ≥ 20 fps over 2 s at 1500 nodes / 6000 edges."""
    page = page_for(H.Api(graph=H.big_graph(1500, 6000)))
    page.pg.click('.tab[data-tab="graph"]')
    page.pg.wait_for_function(H.READY, timeout=60_000)
    box = page.pg.eval_on_selector("#tab-graph .graph-canvas",
                                   "c => { const r = c.getBoundingClientRect();"
                                   " return [r.x, r.y, r.width, r.height]; }")
    x, y = box[0] + 8, box[1] + box[3] - 8  # a corner: background, so a pan

    page.pg.mouse.move(x, y)
    page.pg.mouse.down()
    start_draws = int(page.pg.get_attribute("#tab-graph .graph-canvas", "data-draws") or 0)
    started = time.monotonic()
    step = 0
    while time.monotonic() - started < FPS_WINDOW_S:
        step += 1
        page.pg.mouse.move(x + (step % 60) * 3, y - (step % 40) * 2)
    elapsed = time.monotonic() - started
    end_draws = int(page.pg.get_attribute("#tab-graph .graph-canvas", "data-draws") or 0)
    page.pg.mouse.up()

    fps = (end_draws - start_draws) / elapsed
    assert fps >= FPS_FLOOR, f"{fps:.1f} fps over {elapsed:.2f}s"


# ------------------------------------------------- GS-00 corpus-scale stopgap ---
def _graphemes(text: str, pg: Any) -> int:
    count: int = pg.evaluate(
        "t => [...new Intl.Segmenter(undefined, {granularity: 'grapheme'}).segment(t)].length",
        text)
    return count


def _wait_hidden(pg: Any, count: int) -> None:
    pg.wait_for_function(
        "t => document.querySelector('#tab-graph .graph-legend-note')?.textContent === t",
        arg=f"{count:,} link{'' if count == 1 else 's'} hidden by Backbone", timeout=10_000)


def _filters_badge(pg: Any) -> str:
    text: str = pg.eval_on_selector(
        "#tab-graph .graph-filters-badge", "b => b.hidden ? '' : b.textContent")
    return text


def _clique_api() -> H.Api:
    api = H.Api(graph=H.clique_graph())
    api.stubs["/api/graph?derived=all"] = H.clique_graph(derived="all")
    return api


def test_global_at_fit_labels_a_budget_of_short_non_overlapping_hubs(page_for: Any) -> None:
    """GS-00 (§2.6; research: "Global at fit draws <= 16 labels"): at 1440x900 and fit,
    only the budgeted hubs (at most 14 for that area) are labelled; each <= 28
    graphemes (GS-00b MINOR-5) and distinct; none overlapping."""
    page = page_for(_clique_api())
    H.open_tab(page.pg)
    page.pg.click("#graph-all-notes")
    page.pg.wait_for_function(H.READY)

    labels = H.debug(page.pg)["labels"]

    assert 0 < len(labels) <= 14, labels
    assert all(lab["hub"] for lab in labels), [lab for lab in labels if not lab["hub"]]
    assert all(_graphemes(lab["text"], page.pg) <= 28 for lab in labels), labels
    assert len({lab["text"] for lab in labels}) == len(labels), labels
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            assert (a["x1"] <= b["x0"] or b["x1"] <= a["x0"]
                    or a["y1"] <= b["y0"] or b["y1"] <= a["y0"]), (a, b)


def test_global_ships_the_backbone_and_links_refetch_all(page_for: Any) -> None:
    page = page_for(_clique_api())
    H.open_tab(page.pg)
    backbone = len(page.api.stubs["/api/graph"]["edges"])
    hidden = H.clique_graph()["hidden_derived"]
    _wait_hidden(page.pg, hidden)
    all_links = page.pg.locator("#graph-derived-all")
    assert "subject to the graph limits" in (all_links.get_attribute("aria-description") or "")
    all_links.focus()
    page.pg.keyboard.press("Space")
    page.pg.wait_for_function(
        "n => import('/static/js/graph_tab.js')"
        ".then(m => m.currentView().debug().edges.length > n)",
        arg=backbone, timeout=60_000)
    page.pg.wait_for_selector("#graph-derived-all[aria-pressed=true]:enabled")
    assert all_links.get_attribute("aria-pressed") == "true"
    assert all_links.is_visible()
    assert "/api/graph?derived=all" in page.api.requests
    assert page.pg.is_hidden(".graph-legend-note")
    assert _filters_badge(page.pg) == "1"
    page.pg.focus("#graph-derived-backbone")
    page.pg.keyboard.press("Space")
    page.pg.wait_for_function(
        "n => import('/static/js/graph_tab.js')"
        ".then(m => m.currentView().debug().edges.length === n)",
        arg=backbone, timeout=60_000)
    _wait_hidden(page.pg, hidden)
    assert all_links.get_attribute("aria-pressed") == "false"
    assert _filters_badge(page.pg) == ""


def test_plain_hides_tags_and_orphans_until_asked(page_for: Any) -> None:
    """GS-00 (§2.14): Plain draws no tag nodes and no orphans by default; the Tags chip
    and "Show unconnected" bring them back from the keyboard, with announced state."""
    page = page_for(_clique_api())
    H.open_tab(page.pg)
    page.pg.click('#tab-graph .graph-modes [data-value="plain"]')
    page.pg.wait_for_function(H.READY, timeout=60_000)
    plain = H.debug(page.pg)["nodes"]
    badge_at_default = _filters_badge(page.pg)
    total = len(H.clique_graph()["nodes"])
    all_tags = page.pg.locator('#tab-graph .graph-tags [data-value="all"]')
    unconnected = page.pg.locator("#graph-unconnected")

    all_tags.focus()
    page.pg.keyboard.press("Enter")
    page.pg.wait_for_function(H.READY, timeout=60_000)
    tagged = H.debug(page.pg)["nodes"]
    badge_with_tags = _filters_badge(page.pg)
    unconnected.focus()
    page.pg.keyboard.press("Space")
    page.pg.wait_for_function(H.READY, timeout=60_000)
    everything = H.debug(page.pg)["nodes"]

    assert not any(n["id"].startswith("tag:") for n in plain)
    assert len(plain) < total, "orphans hidden behind Show unconnected"
    assert any(n["id"].startswith("tag:") for n in tagged)
    assert all_tags.get_attribute("aria-pressed") == "true"
    assert (badge_at_default, badge_with_tags) == ("", "1"), "GS-00b MINOR-7"
    assert unconnected.is_checked() and unconnected.get_attribute("role") == "switch"
    assert len([n for n in everything if not n["id"].startswith("tag:")]) == total


def test_scope_chips_hide_when_no_shared_participant_edge_can_change(page_for: Any) -> None:
    graph = H.small_graph()
    graph["edges"] = [e for e in graph["edges"] if e.get("rule") != "shared_participant"]
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)
    assert page.pg.is_hidden("#graph-derived-all")
    assert page.pg.is_hidden("#graph-derived-backbone")
    assert page.pg.is_hidden("#graph-derived-strong")
    assert page.pg.is_visible("#graph-focus-links"), "thread and same-day links still respond"


def test_the_workbench_diagnoses_every_derived_link(page_for: Any) -> None:
    """GS-00 x PR-T: the Workbench's counts and lenses read ``?derived=all``, never the
    backbone (code review M1 / design MAJOR-W1 @ aa7478c9); no switch, no notice."""
    api = _clique_api()
    page = page_for(api)
    H.open_tab(page.pg)
    backbone = len(H.debug(page.pg)["edges"])

    page.pg.click('#tab-graph .graph-modes [data-value="workbench"]')
    page.pg.wait_for_function(
        "n => import('/static/js/graph_tab.js')"
        ".then(m => m.currentView().debug().edges.length > n)",
        arg=backbone, timeout=60_000)

    assert "/api/graph?derived=all" in api.requests
    assert len(H.debug(page.pg)["edges"]) == len(H.clique_graph(derived="all")["edges"])
    assert page.pg.is_hidden("#graph-derived-all")
    assert "weaker shared-participant" not in _notice(page.pg)


def test_a_backbone_that_hid_nothing_is_reused_by_the_workbench(page_for: Any) -> None:
    """No refetch and no new layout when the backbone already holds every link."""
    page = page_for()
    H.open_tab(page.pg)

    page.pg.click('#tab-graph .graph-modes [data-value="workbench"]')
    page.pg.wait_for_function("() => document.querySelector('#tab-graph .graph-body')"
                              ".dataset.mode === 'workbench'")
    page.pg.wait_for_function(H.READY)
    page.pg.wait_for_timeout(500)

    assert "/api/graph?derived=all" not in page.api.requests
    assert page.api.requests.count("/api/graph") == 1


_CAPPED = [{"truncated_nodes": 3, "total_nodes": 10}, {"truncated_edges": 4}]


def _wait_request(page: Any, url: str) -> None:
    for _ in range(50):
        if url in page.api.requests:
            return
        page.pg.wait_for_timeout(100)


@pytest.mark.parametrize("cap", _CAPPED, ids=["node-cap", "edge-cap"])
@pytest.mark.parametrize("caller", ["workbench", "chip"])
def test_a_capped_backbone_is_refetched_for_all_links(
    page_for: Any, cap: dict[str, int], caller: str
) -> None:
    """Under a node or edge cap ``hidden_derived`` 0 does not make the backbone the
    all-links payload, so both callers refetch (GS-00 audit @ 8d47221e; GS-00b)."""
    graph = {**H.small_graph(), "derived_mode": "backbone", "hidden_derived": 0, **cap}
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)
    if caller == "workbench":
        page.pg.click('#tab-graph .graph-modes [data-value="workbench"]')
    else:
        page.pg.click("#graph-derived-all")

    _wait_request(page, "/api/graph?derived=all")

    assert "/api/graph?derived=all" in page.api.requests


def test_link_choices_hide_when_derived_links_are_not_built(page_for: Any) -> None:
    """A stale count with ``derived_built`` false still hides the switch (MINOR-3)."""
    graph = {**H.small_graph(), "derived_built": False, "derived_mode": "backbone",
             "hidden_derived": 4}
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)

    assert page.pg.is_hidden("#graph-derived-all")


def test_one_hidden_link_is_announced(page_for: Any) -> None:
    graph = {**H.small_graph(), "derived_mode": "backbone", "hidden_derived": 1}
    page = page_for(H.Api(graph=graph))
    H.open_tab(page.pg)

    _wait_hidden(page.pg, 1)
    assert page.pg.is_visible("#graph-derived-all")
    help_text = page.pg.get_attribute("#graph-derived-backbone", "aria-description")
    assert "top three" in (help_text or "")


_TOOLBAR_ROWS = """() => {
  const bar = document.querySelector('#tab-graph .graph-toolbar');
  const items = [...bar.querySelectorAll(':scope > *, :scope > .graph-filters > *')]
    .filter((e) => getComputedStyle(e).display !== 'contents' && e.offsetParent !== null);
  const mid = (e) => { const r = e.getBoundingClientRect(); return (r.top + r.bottom) / 2; };
  const mids = items.map(mid).sort((a, b) => a - b);
  const rows = mids.filter((m, i) => i === 0 || m - mids[i - 1] > 12).length;
  const name = (e) => [...e.classList].find((c) => c !== 'graph-group') || e.className;
  return { rows, items: items.map((e) => [name(e), mid(e)]) };
}"""


_SOURCES = ("krisp", "slack", "gmail", "manual", "calendar")


def _five_source_api(hidden: int, sources: int = 5) -> H.Api:
    """Exercise source chips and a five-digit count without a large layout."""
    graph = H.small_graph()
    nodes = [{**n, "source": _SOURCES[i % sources]} for i, n in enumerate(graph["nodes"])]
    return H.Api(graph={**graph, "nodes": nodes, "hidden_derived": hidden})


def _rows_of(pg: Any) -> dict[str, int]:
    """Each visible toolbar item's row, 0-based, by vertical centre."""
    rows = pg.evaluate(_TOOLBAR_ROWS)
    centres = sorted({c for _, c in rows["items"]})
    starts = [c for i, c in enumerate(centres) if i == 0 or c - centres[i - 1] > 12]
    return {name: max(i for i, s in enumerate(starts) if c >= s - 0.5)
            for name, c in rows["items"]}


@pytest.mark.parametrize(("width", "sources"), [
    (1280, 5), (1440, 5), (1599, 1), (1680, 5), (1920, 5)])
@pytest.mark.parametrize("mode", ["global", "plain", "workbench"])
def test_the_toolbar_keeps_deliberate_rows_from_1280(
    page_for: Any, mode: str, width: int, sources: int
) -> None:
    """GS-00b design review of MINOR-A (MINOR-6): one row cannot hold every filter
    group for a real corpus, so at >=1280 px the fixed-width controls share row
    one (mode, search, Show unconnected, Colour by, the tools) and the
    larger groups (Tier, Source and Links with its switch) take row two at 1599 with
    one source, where Tier alone would fit row one. Plain substitutes Tags for Colour by.
    Nothing folds above 780."""
    # Workbench always uses the full graph, so offer it the same five sources.
    api = _five_source_api(0 if mode == "workbench" else 33_288, sources)
    page = page_for(api, viewport={"width": width, "height": 900})
    H.open_tab(page.pg)
    if mode != "global":
        page.pg.click(f'#tab-graph .graph-modes [data-value="{mode}"]')
        page.pg.wait_for_selector(
            f'#tab-graph .graph-modes [data-value="{mode}"][aria-pressed="true"]')
        page.pg.wait_for_function(H.READY)
    if mode != "workbench":
        _wait_hidden(page.pg, 33_288)

    rows = _rows_of(page.pg)

    assert page.pg.is_hidden("#graph-filters-toggle"), "nothing folds above 780"
    first = {k for k, r in rows.items() if r == 0}
    if mode == "plain":
        assert {"graph-tags", "graph-switch", "graph-tools"} <= first, rows
    assert set(rows.values()) == {0, 1}, rows
    colour = "graph-tags" if mode == "plain" else "graph-colour"
    assert {"graph-modes", "graph-search", colour, "graph-tools"} <= first, rows
    if mode == "global":
        assert "graph-switch" in first, rows
    if mode != "workbench":
        assert rows["graph-links"] == 1, rows
    assert rows["graph-tiers"] == 1 and rows["graph-sources"] == 1, rows
    gap = page.pg.eval_on_selector("#tab-graph .graph-toolbar", """bar =>
        bar.querySelector('.graph-tiers').getBoundingClientRect().top -
        bar.querySelector('.graph-tools').getBoundingClientRect().bottom""")
    assert 0 <= gap <= 6, gap
    chips = page.pg.eval_on_selector_all(
        "#tab-graph .graph-tiers .graph-chip, #tab-graph .graph-sources .graph-chip",
        "cs => cs.map((c) => { const r = c.getBoundingClientRect();"
        " return c.offsetParent !== null && r.left >= 0 && r.right <= innerWidth; })")
    assert len(chips) == 3 + 1 + sources and all(chips), "every chip is visible"


@pytest.mark.parametrize("width", [1280, 1360, 1599, 1680, 1920])
def test_local_keeps_two_deliberate_rows_with_depth_on_the_second(
    page_for: Any, width: int
) -> None:
    """GS-00b design re-review MINOR-1: Local adds the Depth group, which pushed the
    tools off row one at 1280-1390 (three rows). Depth goes to row two, ahead of
    Tier and Source, so Local keeps the same two deliberate rows."""
    api = _five_source_api(0)

    def local(depth: int) -> dict[str, Any]:
        graph = H.local_graph(depth)
        nodes = [{**n, "source": _SOURCES[i % 5]} for i, n in enumerate(graph["nodes"])]
        return {**graph, "nodes": nodes}

    api.local = local
    page = page_for(api, viewport={"width": width, "height": 900})
    page.pg.evaluate(f"async () => (await import('/static/js/graph_tab.js'))"
                     f".openGraph('local', '{H.ROOT_ID}')")
    page.pg.wait_for_function(H.READY)

    rows = _rows_of(page.pg)

    assert set(rows.values()) == {0, 1}, rows
    assert {"graph-modes", "graph-search", "graph-tools"} <= {
        k for k, r in rows.items() if r == 0}, rows
    assert rows["graph-depth"] == rows["graph-tiers"] == rows["graph-sources"] == 1, rows
    assert page.pg.eval_on_selector("#tab-graph .graph-toolbar", """bar =>
        bar.querySelector('.graph-depth').getBoundingClientRect().right <=
        bar.querySelector('.graph-tiers').getBoundingClientRect().left""")


@pytest.mark.parametrize(("width", "mode", "shown"), [
    (375, "global", True), (1440, "global", True), (375, "local", False)])
def test_the_legend_counts_hidden_links_even_when_filters_are_folded(
    page_for: Any, width: int, mode: str, shown: bool
) -> None:
    """Links stays explained in the legend even on phones. Local has no group."""
    hidden = H.clique_graph()["hidden_derived"]
    api = _clique_api()
    api.local = lambda depth: {**H.local_graph(depth), "derived_mode": "backbone",
                               "hidden_derived": 9}
    page = page_for(api, viewport={"width": width, "height": 900})
    if mode == "local":
        page.pg.evaluate(f"async () => (await import('/static/js/graph_tab.js'))"
                         f".openGraph('local', '{H.ROOT_ID}')")
        page.pg.wait_for_function(H.READY)
    else:
        H.open_tab(page.pg)
        _wait_hidden(page.pg, hidden)
    note = page.pg.locator("#tab-graph .graph-legend-note")

    assert note.count() == (0 if mode == "local" else 1)
    if mode == "local":
        return
    assert note.is_visible() is shown
    assert note.inner_text() == f"{hidden:,} links hidden by Backbone"
    assert note.locator(".graph-legend-line").count() == 0, "a note, not a line type"
    assert note.locator(".graph-legend-mark-off").count() == 1, "with its own mark"

    page.pg.evaluate("() => { const s = document.querySelector('#graph-derived-all');"
                     " s.click(); }")
    page.pg.wait_for_selector(".graph-legend-note", state="hidden")
    assert page.pg.locator("#tab-graph .graph-legend-note").count() == 0


_DRAWN_WIDTHS = """() => import('/static/js/graph_tab.js').then((m) => {
  const d = m.currentView().debug();
  const ctx = document.createElement('canvas').getContext('2d');
  const family = getComputedStyle(document.querySelector('#tab-graph .graph-canvas')).fontFamily;
  return { w: d.w, labels: d.labels.map((l) => {
    ctx.font = `${l.weight} ${l.size}px ${family}`;
    return { ...l, drawn: ctx.measureText(l.text).width };
  }) };
})"""


def test_at_375_a_hovered_hub_label_is_measured_as_drawn_and_stays_on_the_canvas(
    page_for: Any
) -> None:
    """GS-00b (from #193 code review): hub labels were measured at weight 400 and
    drawn at 600, so their boxes were too narrow to keep them apart or on screen.
    At 375 the hovered hub's long title is cut to the canvas; every box is at least
    as wide as its drawn text, inside the canvas, and overlaps no other."""
    page = page_for(_clique_api(), viewport={"width": 375, "height": 800})
    H.open_tab(page.pg)
    page.pg.click("#graph-all-notes")
    page.pg.wait_for_function(H.READY)
    hub = next(lab for lab in H.debug(page.pg)["labels"] if lab["hub"])
    page.pg.mouse.move(*H.node_at(page.pg, hub["id"]))
    page.pg.wait_for_function(
        "id => import('/static/js/graph_tab.js').then(m => m.currentView().debug()"
        ".hoveredId === id)", arg=hub["id"], timeout=10_000)

    seen = page.pg.evaluate(_DRAWN_WIDTHS)
    labels = seen["labels"]

    hovered = next(lab for lab in labels if lab["id"] == hub["id"])
    assert hovered["weight"] == 600 and hovered["text"].endswith("\u2026"), hovered
    for lab in labels:
        assert lab["x1"] - lab["x0"] >= lab["drawn"] - 0.5, lab
        assert lab["x0"] >= 0 and lab["x1"] <= seen["w"], lab
    for i, a in enumerate(labels):
        for b in labels[i + 1:]:
            assert (a["x1"] <= b["x0"] or b["x1"] <= a["x0"]
                    or a["y1"] <= b["y0"] or b["y1"] <= a["y0"]), (a, b)


def test_the_hover_tooltip_draws_above_the_legend(page_for: Any) -> None:
    """GS-00b design NIT-C: at 375 the legend painted over the hover tooltip's first
    rows. Laid over the legend, the tooltip is what the reader sees."""
    page = page_for(_clique_api(), viewport={"width": 375, "height": 800})
    H.open_tab(page.pg)
    hub = next(lab for lab in H.debug(page.pg)["labels"] if lab["hub"])
    page.pg.mouse.move(*H.node_at(page.pg, hub["id"]))
    page.pg.wait_for_selector("#tab-graph .graph-tooltip:not([hidden])")

    on_top = page.pg.evaluate("""() => {
      const tip = document.querySelector('#tab-graph .graph-tooltip');
      const legend = document.querySelector('#tab-graph .graph-legend').getBoundingClientRect();
      const host = tip.offsetParent.getBoundingClientRect();
      tip.style.left = `${legend.left - host.left}px`;
      tip.style.top = `${legend.top - host.top}px`;
      tip.style.transform = 'none';
      /* Both ignore the pointer; hit-testing follows paint order once they don't. */
      for (const e of [tip, document.querySelector('#tab-graph .graph-legend')]) {
        e.style.pointerEvents = 'auto';
      }
      const x = legend.left + 8, y = legend.top + 8;
      return tip.contains(document.elementFromPoint(x, y));
    }""")

    assert on_top


def test_phone_workbench_hover_keeps_the_relation_count_visible(page_for: Any) -> None:
    """GS-00b NIT-E: the ninth line must fit inside the phone's visible canvas."""
    page = page_for(H.Api(graph=H.wide_hub_graph()), viewport={"width": 375, "height": 812})
    H.open_tab(page.pg)
    page.pg.click('#tab-graph .graph-modes [data-value="workbench"]')
    page.pg.wait_for_function("() => document.querySelector('#tab-graph .graph-body')"
                              ".dataset.mode === 'workbench'")
    page.pg.wait_for_function(H.READY)
    hub = next(lab for lab in H.debug(page.pg)["labels"] if lab["id"] == H.ROOT_ID)
    assert hub["text"].startswith("…") and hub["text"].endswith("Atlas"), hub

    page.pg.mouse.move(*H.node_at(page.pg, H.ROOT_ID))
    tip = page.pg.locator("#tab-graph .graph-tooltip:not([hidden])")
    tip.wait_for()
    assert tip.locator("span").count() == 9
    assert tip.locator("span").last.inner_text() == "+4 more"
    bounds = tip.evaluate("""tip => {
      const canvas = document.querySelector('#tab-graph .graph-canvas').getBoundingClientRect();
      const box = tip.getBoundingClientRect();
      const footer = tip.lastElementChild.getBoundingClientRect();
      return [canvas.left, box.left, box.right, canvas.right, canvas.top, box.top,
              footer.top, footer.bottom, box.bottom, Math.min(canvas.bottom, innerHeight)];
    }""")
    left, x0, x1, right, top, y0, last_top, last_bottom, y1, bottom = bounds
    assert left <= x0 < x1 <= right and top <= y0 < last_top < last_bottom <= y1 <= bottom, bounds


@pytest.mark.parametrize("width", [781, 1024, 1279])
def test_plain_toolbar_on_tablets_wraps_filters_below_tools(page_for: Any, width: int) -> None:
    page = page_for(_five_source_api(33_288), viewport={"width": width, "height": 900})
    H.open_tab(page.pg)
    page.pg.click('#tab-graph .graph-modes [data-value="plain"]')
    _wait_hidden(page.pg, 33_288)
    page.pg.wait_for_selector("#tab-graph .graph-tags")
    rows = _rows_of(page.pg)
    assert rows["graph-modes"] == rows["graph-tools"] == rows["graph-search"] == 0, rows
    assert 1 <= rows["graph-tiers"] <= rows["graph-sources"] <= 3, rows
    assert page.pg.is_hidden("#graph-filters-toggle")
    assert page.pg.eval_on_selector(
        "#tab-graph .graph-toolbar", "bar => bar.scrollWidth <= innerWidth")


def _link_choices() -> H.Api:
    api = H.Api()
    normal = H.small_graph()
    strong = [edge for edge in normal["edges"] if edge.get("rule") != "shared_participant"]
    api.stubs["/api/graph?derived=strong"] = {
        **normal, "edges": strong, "derived_mode": "strong", "hidden_derived": 1,
    }
    api.stubs["/api/graph?derived=all"] = {**normal, "derived_mode": "all"}
    return api


def test_gs01_strong_keeps_focus_filters_and_its_own_session_choice(page_for: Any) -> None:
    page = page_for(_link_choices())
    pg = page.pg
    H.open_tab(pg)
    links = pg.get_by_role("group", name="Links", exact=True)
    assert links.is_visible(), "Strong changes this graph even when Backbone omitted nothing"
    assert links.get_by_role("button").all_text_contents() == ["Strong", "Backbone", "All"]
    assert links.get_by_text("Backbone").get_attribute("aria-pressed") == "true"
    pg.locator(".graph-sources [data-value=manual]").click()
    pg.locator(".graph-search input").fill("Budget")
    strong = links.get_by_role("button", name="Strong", exact=True)
    strong.focus()
    pg.keyboard.press("Enter")
    pg.wait_for_selector('.graph-links [data-value=strong][aria-pressed=true]:enabled')
    pg.wait_for_function(H.READY)
    assert pg.evaluate("document.activeElement.dataset.value") == "strong"
    assert "/api/graph?derived=strong" in page.api.requests
    assert pg.locator(".graph-search input").input_value() == "Budget"
    assert _filters_badge(pg) == "2"
    assert "1 link hidden" in pg.locator(".graph-legend-note").inner_text()
    assert "filtered" in pg.locator(".graph-link-legend").inner_text()
    pg.locator('.graph-modes [data-value="plain"]').click()
    pg.wait_for_selector('.graph-links [data-value=backbone][aria-pressed=true]:enabled')
    assert page.api.requests.count("/api/graph") == 2
    pg.locator('.graph-modes [data-value="global"]').click()
    pg.wait_for_selector('.graph-links [data-value=strong][aria-pressed=true]:enabled')
    assert page.api.requests.count("/api/graph?derived=strong") == 2


def test_gs01_capped_workbench_discloses_partial_scope(page_for: Any) -> None:
    api = _link_choices()
    api.stubs["/api/graph"]["truncated_edges"] = 1234
    api.stubs["/api/graph?derived=all"]["truncated_edges"] = 1500
    page = page_for(api)
    H.open_tab(page.pg)
    assert "1,234" in page.pg.inner_text(".graph-scope")
    page.pg.locator(".graph-modes [data-value=workbench]").click()
    page.pg.wait_for_selector(".graph-links", state="hidden")
    assert "1,500" in page.pg.inner_text(".graph-scope")
    assert "rankings" in page.pg.inner_text(".graph-scope")
    assert "partial" in page.pg.inner_text(".graph-scope")


def test_gs01_failure_allows_recovery_to_backbone(page_for: Any) -> None:
    api = _link_choices()
    api.stubs["/api/graph?derived=strong"] = (503, {"error": {"code": "unavailable"}})
    page = page_for(api)
    H.open_tab(page.pg)
    links = page.pg.locator(".graph-links")
    assert links.is_visible()
    links.locator("[data-value=strong]").click()
    page.pg.wait_for_selector(".graph-retry")
    links.locator("[data-value=backbone]").click()
    page.pg.wait_for_function(H.READY)
    assert page.api.requests.count("/api/graph") == 2
    assert page.pg.is_hidden(".graph-retry")


def test_gs01_a_cached_mode_invalidates_a_late_links_response(page_for: Any) -> None:
    page = page_for(_link_choices())
    pg = page.pg
    H.open_tab(pg)
    held: list[Any] = []
    pg.route("**/api/graph?derived=strong", held.append)
    with pg.expect_request("**/api/graph?derived=strong"):
        pg.click("#graph-derived-strong")
    pg.wait_for_selector(".graph-root[aria-busy=true]")
    # A programmatic opening of another mode can reuse the initial graph.
    # GS-06 cancels the old request on a mode switch, even with a warm cache.
    with pg.expect_event("requestfailed", predicate=lambda r: "/graph?derived=strong" in r.url,
                         timeout=5000):
        pg.evaluate("() => import('/static/js/graph_tab.js').then(m => m.openGraph('plain', null))")
    pg.wait_for_selector(".graph-tags")
    page.api.route(held.pop())
    pg.wait_for_function(H.READY)
    pg.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert pg.is_enabled("#graph-derived-backbone")
    assert pg.get_attribute("#graph-derived-backbone", "aria-pressed") == "true"
    assert len(H.debug(pg)["edges"]) == len(H.small_graph()["edges"])
    assert pg.is_hidden(".graph-legend-note")
    assert page.errors == []


def test_gs01_modes_explain_caps_separately_from_hidden_and_filter_counts(page_for: Any) -> None:
    api = _link_choices()
    api.stubs["/api/graph?derived=strong"]["truncated_edges"] = 2034
    page = page_for(api, viewport={"width": 375, "height": 812})
    pg = page.pg
    H.open_tab(pg)
    pg.click("#graph-filters-toggle")
    pg.click("#graph-derived-strong")
    pg.wait_for_selector("#graph-derived-strong[aria-pressed=true]:enabled")
    pg.click("#graph-filters-toggle")
    assert _filters_badge(pg) == "1"
    assert pg.inner_text(".graph-legend-note") == "1 link hidden by Strong"
    assert "2,034 links" in pg.inner_text(".graph-scope")
    pg.click("#graph-list-toggle")
    assert pg.is_visible(".graph-scope")
    assert "2,034 links" in pg.inner_text(".graph-scope")


@pytest.mark.parametrize("mode", ["global", "plain"])
def test_gs01_empty_strong_names_a_path_back_to_linked_notes(page_for: Any, mode: str) -> None:
    api = _link_choices()
    graph = H.small_graph()
    only_shared = [e for e in graph["edges"] if e.get("rule") == "shared_participant"]
    assert len(only_shared) == 1
    api.stubs["/api/graph"] = {**graph, "edges": only_shared}
    api.stubs["/api/graph?derived=strong"]["edges"] = []
    page = page_for(api)
    pg = page.pg
    H.open_tab(pg)
    if mode == "plain":
        pg.click(".graph-modes [data-value=plain]")
    pg.click("#graph-derived-strong")
    pg.wait_for_selector(".graph-reset", timeout=5000)
    assert "No notes are linked in this view." in _notice(pg)
    assert "Backbone" in _notice(pg) and "Show unconnected" in _notice(pg)
    pg.click(".graph-reset")
    assert len(H.debug(pg)["nodes"]) == len(graph["nodes"])
    pg.click("#graph-derived-backbone")
    pg.wait_for_selector("#graph-derived-backbone[aria-pressed=true]:enabled")
    assert pg.is_hidden(".graph-reset")


@pytest.mark.parametrize("width", [360, 781, 1440])
def test_gs01_links_legend_clears_the_canvas_and_survives_list(page_for: Any, width: int) -> None:
    page = page_for(_five_source_api(33_288), viewport={"width": width, "height": 812})
    pg = page.pg
    H.open_tab(pg)
    _wait_hidden(pg, 33_288)
    note = pg.locator(".graph-legend-note")
    assert note.evaluate("""el => el.getBoundingClientRect().bottom <=
        document.querySelector('#tab-graph .graph-canvas').getBoundingClientRect().top""")
    assert pg.eval_on_selector("#tab-graph", "tab => tab.scrollWidth <= innerWidth")
    pg.click("#graph-list-toggle")
    assert note.is_visible()


@pytest.mark.parametrize("touch", [False, True])
@pytest.mark.parametrize("mode", ["global", "plain"])
def test_gs01_at_1280_reserves_room_for_wider_font_metrics(
    page_for: Any, touch: bool, mode: str,
) -> None:
    page = page_for(_five_source_api(33_288), viewport={"width": 1280, "height": 900},
                    has_touch=touch)
    pg = page.pg
    H.open_tab(pg)
    if mode == "plain":
        pg.click(".graph-modes [data-value=plain]")
        _wait_hidden(pg, 33_288)
    # A fixed allowance per letter reproduces the wrapping seen with wider
    # Linux font metrics, regardless of which fonts are installed locally.
    pg.add_style_tag(content=".graph-toolbar, .graph-toolbar * { letter-spacing: .65px }")
    rows = _rows_of(pg)
    assert set(rows.values()) == {0, 1}, rows
    assert rows["graph-tools"] == rows["graph-modes"] == 0
    assert rows["graph-links"] == 1, rows
    assert rows["graph-tiers"] == rows["graph-sources"] == 1
    assert pg.eval_on_selector(".graph-toolbar", "bar => bar.scrollWidth <= innerWidth")
    assert pg.eval_on_selector(".graph-search", "box => box.offsetWidth >= 120")
    if touch:
        assert pg.eval_on_selector_all(
            ".graph-toolbar .graph-chip, .graph-toolbar .graph-tool",
            "items => items.filter(b => b.offsetWidth).every(b => b.offsetHeight >= 44)",
        )
