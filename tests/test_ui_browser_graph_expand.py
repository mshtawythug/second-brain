"""GS-06. Synthetic local stars, real graph controls and in-flight cancellation."""
from __future__ import annotations

import json
from itertools import combinations, islice
from typing import Any

import pytest

from tests import ui_graph_tab_harness as H
from tests.test_ui_browser_graph_overview import _after_paint
from tests.test_ui_browser_graph_tab import (  # noqa: F401 (fixtures)
    _browser_fixture,
    _origin_fixture,
    _page_for,
)

pytestmark = pytest.mark.browser
ROOT, NEXT, NEW = (H.nid(i) for i in (51, 52, 53))
OPEN = f"/api/notes/{ROOT}/graph?depth=1"
EXPAND = f"/api/notes/{NEXT}/graph?depth=1&derived=backbone"
NAV = ".graph-navigation"


def _star(root: str = ROOT, peer: str = NEXT, **meta: Any) -> dict[str, Any]:
    titles = {ROOT: "Library", NEXT: "Index", NEW: "Appendix"}
    pair = [H.node(n, titles[n], distance=i) for i, n in enumerate([root, peer])]
    return H.payload(pair, [{"src": root, "dst": peer, "kind": "wiki"}],
                     scope="note", root=root, depth=1, derived_mode="backbone",
                     hidden_derived=0, **meta)


def _api() -> H.Api:
    nodes = [H.node(ROOT, "Library", tags=["reference"], community=0),
             H.node(NEXT, "Index", community=0)]
    return H.Api(graph=H.payload(
        nodes, [{"src": ROOT, "dst": NEXT, "kind": "wiki"}],
        communities=[{"id": 0, "size": 2, "hub_ids": [ROOT, NEXT], "edge_counts": []}],
    ), local=_star())


def _jump(pg: Any, title: str) -> None:
    pg.fill("#graph-search", title)
    pg.press("#graph-search", "Enter")


def _focus(page: Any) -> None:
    pg = page.pg
    H.open_tab(pg)
    _jump(pg, "library")
    assert pg.locator("#tab-graph .graph-host").evaluate("e => e === document.activeElement")
    pg.keyboard.press("f")
    pg.wait_for_selector(".graph-modes [data-value=local][aria-pressed=true]")
    pg.wait_for_function(H.READY)
    assert OPEN in page.api.requests
    _after_paint(pg)


@pytest.mark.parametrize("mode", ["global", "plain"])
@pytest.mark.parametrize("surface", ["overview", "flat", "list"])
def test_enter_f_follows_match_and_preserves_notes(page_for: Any, mode: str, surface: str) -> None:
    page = page_for(_api(), reduced_motion="reduce")
    pg = page.pg
    H.open_tab(pg)
    pg.click(f".graph-modes [data-value={mode}]")
    if surface == "flat":
        pg.click("#graph-all-notes")
    if surface == "list":
        pg.click("#graph-list-toggle")
    store = """async () => {
      const {state, dispatch} = await import('/static/js/store.js');
      dispatch({selectedId: 'different'});
      return [location.href,history.length,state.selectedId];
    }"""
    before = pg.evaluate(store)
    _jump(pg, "reference")
    assert pg.locator("#graph-search").evaluate("e => e === document.activeElement")
    _jump(pg, "library")
    assert pg.evaluate("document.activeElement.matches('.graph-host, .graph-link')")
    pg.keyboard.press("f")
    pg.wait_for_selector(".graph-modes [data-value=local][aria-pressed=true]")
    pg.wait_for_function(H.READY)
    assert OPEN in page.api.requests
    assert pg.evaluate("""async () => [location.href,history.length,
      (await import('/static/js/store.js')).state.selectedId]""") == before
    pg.click('.tab[data-tab=notes]')
    pg.click('.tab[data-tab=graph]')
    pg.wait_for_function(H.READY)
    assert not any("/different/graph" in path for path in page.api.requests)


def test_expand_keyboard_camera_repeat_and_reset(page_for: Any) -> None:
    page = page_for(_api(), reduced_motion="reduce")
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    _after_paint(pg)
    before = H.debug(pg)
    page.api.local = _star(NEXT, NEW, truncated_edges=2)
    pg.keyboard.press("e")
    pg.wait_for_selector(".graph-reset-expansion")
    _after_paint(pg)
    after = H.debug(pg)
    assert after["cam"] == before["cam"]
    assert {n["id"] for n in after["nodes"]} == {ROOT, NEXT, NEW}
    assert [(n["x"], n["y"]) for n in before["nodes"]] == [
        (n["x"], n["y"]) for n in after["nodes"] if n["id"] != NEW]
    assert "Expanded" in pg.inner_text(".graph-scope")
    assert "limit" in pg.inner_text(".graph-scope").lower()
    pg.keyboard.press("e")
    pg.wait_for_function("document.querySelector('.graph-navigation').innerText.includes('0 new')")
    assert page.api.requests.count(EXPAND) == 2
    page.api.local = _star()
    pg.click(".graph-reset-expansion")
    pg.wait_for_selector(".graph-reset-expansion", state="hidden")
    pg.wait_for_function(H.READY)
    assert page.api.requests.count(OPEN) == 2
    assert len(H.debug(pg)["nodes"]) == 2


@pytest.mark.parametrize("code", ["graph_withheld", "graph_draft", "not_found"])
def test_expand_denial_clears_names(page_for: Any, code: str) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    page.api.local = (404 if code == "not_found" else 403,
                      {"error": {"code": code, "message": "Withheld detail"}})
    pg.click(NAV + " .graph-note-expand")
    pg.wait_for_selector(".graph-retry")
    assert not H.debug(pg)["nodes"]
    for value in ("Library", "Index", "Withheld detail"):
        assert value not in pg.text_content("#tab-graph")
    assert not pg.input_value("#graph-search")


def test_expand_ignores_response_after_filter(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    pending: list[Any] = []
    pg.route("**/api/notes/**/graph?depth=1&derived=backbone", lambda route: pending.append(route))
    with pg.expect_request("**/api/notes/**/graph?depth=1&derived=backbone"):
        pg.keyboard.press("e")
    pg.keyboard.press("e")
    pg.click(".graph-tiers [data-value=vault]")
    assert len(pending) == 1
    pending[0].fulfill(body=json.dumps(_star(NEXT, NEW)), content_type="application/json")
    _after_paint(pg)
    assert len(H.debug(pg)["nodes"]) == 2
    assert "Appendix" not in pg.text_content("#tab-graph")


@pytest.mark.parametrize("touch", [True, False])
def test_expand_tap_or_shift_click_then_buttons(page_for: Any, touch: bool) -> None:
    page = page_for(_api(), has_touch=touch, reduced_motion="reduce")
    pg = page.pg
    _focus(page)
    x, y = H.node_at(pg, NEXT)
    if touch:
        pg.touchscreen.tap(x, y)
    else:
        pg.keyboard.down("Shift")
        pg.mouse.click(x, y)
        pg.keyboard.up("Shift")
    assert pg.is_visible(NAV + " .graph-note-expand")
    page.api.local = _star(NEXT, NEW)
    pg.click(NAV + " .graph-note-expand")
    pg.wait_for_selector(".graph-reset-expansion")
    assert page.api.requests.count(EXPAND) == 1
    assert len(H.debug(pg)["nodes"]) == 3


def test_expand_stale_rejected_after_access_change(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    held: list[Any] = []
    pattern = "**/api/notes/**/graph?depth=1&derived=backbone"
    pg.route(pattern, lambda route: held.append(route))
    with pg.expect_request(pattern):
        pg.keyboard.press("e")
    pg.evaluate("""async () => {
      const {state,dispatch}=await import('/static/js/store.js');
      const health=state.health || {};
      dispatch({health:{...health,serve_confidential_titles: !health.serve_confidential_titles}});
    }""")
    held[0].fulfill(body=json.dumps(_star(NEXT, NEW)), content_type="application/json")
    _after_paint(pg)
    assert not H.debug(pg)["nodes"]
    assert "Appendix" not in pg.text_content("#tab-graph")
    assert pg.is_visible(".graph-retry")


@pytest.mark.parametrize("reason", ["revision", "reload", "depth", "mode", "tab"])
def test_expand_late_completion_never_repaints(page_for: Any, reason: str) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    held: list[Any] = []
    pattern = "**/api/notes/**/graph?depth=1&derived=backbone"
    pg.route(pattern, lambda route: held.append(route))
    with pg.expect_request(pattern):
        pg.keyboard.press("e")
    if reason == "revision":
        pg.evaluate("async () => (await import('/static/js/store.js')).bumpCorpusRevision()")
    elif reason == "reload":
        pg.click('.graph-tool[aria-label="Reload the graph"]')
    elif reason == "depth":
        page.api.local = {**_star(), "depth": 2}
        pg.click('.graph-depth [data-value="2"]')
    elif reason == "mode":
        pg.click('.graph-modes [data-value=global]')
    else:
        pg.click('.tab[data-tab=notes]')
    held[0].fulfill(body=json.dumps(_star(NEXT, NEW)), content_type="application/json")
    _after_paint(pg)
    assert NEW not in {n["id"] for n in H.debug(pg)["nodes"]}
    assert "Appendix" not in pg.text_content("#tab-graph")
    assert not pg.is_visible(".graph-reset-expansion")


def test_expand_retry_transient_error_in_list(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    pg.click("#graph-list-toggle")
    page.api.local = (503, {"error": {"code": "unavailable", "message": "Never show this"}})
    pg.locator(".graph-table tr", has_text="Index").locator(".graph-note-expand").click()
    pg.wait_for_selector(".graph-retry-expand")
    assert "Never show this" not in pg.inner_text("#tab-graph")
    assert len(H.debug(pg)["nodes"]) == 2
    page.api.local = _star(NEXT, NEW)
    pg.click(".graph-retry-expand")
    pg.wait_for_selector(".graph-reset-expansion")
    assert "Appendix" in pg.inner_text(".graph-table")
    assert page.api.requests.count(EXPAND) == 2


def test_expand_conflicting_title_retires_graph(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    payload = _star(NEXT, NEW)
    payload["nodes"][0]["title"] = "Changed"
    page.api.local = payload
    pg.keyboard.press("e")
    pg.wait_for_selector(".graph-retry")
    assert not H.debug(pg)["nodes"]
    assert all(t not in pg.text_content("#tab-graph") for t in ("Changed", "Index", "Appendix"))


def test_expand_over_budget_offers_new_root(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    nodes = [_star(NEXT, NEW)["nodes"][0]]
    nodes.extend(H.node(H.nid(i), f"Extra {i}", distance=1) for i in range(100, 499))
    edges = [{"src": NEXT, "dst": n["id"], "kind": "wiki"} for n in nodes[1:]]
    page.api.local = H.payload(nodes, edges, scope="note", root=NEXT, depth=1,
                               hidden_derived=0, derived_mode="backbone")
    pg.keyboard.press("e")
    pg.wait_for_selector(".graph-new-local")
    assert len(H.debug(pg)["nodes"]) == 2
    assert "Extra" not in pg.inner_text("#tab-graph")
    page.api.local = _star(NEXT, NEW)
    pg.click(".graph-new-local")
    pg.wait_for_selector(".graph-root[aria-busy=false]")
    assert {n["id"] for n in H.debug(pg)["nodes"]} == {NEXT, NEW}


def test_expand_shortcuts_ignore_typing_ime_modifier_and_repeat(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    before = page.api.requests.copy()
    pg.evaluate("""() => {
      const host = document.querySelector('#tab-graph .graph-host');
      for (const key of ["e","f"]) {
        for (const flags of [{repeat:true},{isComposing:true},{ctrlKey:true},{shiftKey:true}])
          host.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true,...flags}));
      }
      const input = document.querySelector('#graph-search');
      input.focus();
      input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,isComposing:true}));
    }""")
    assert pg.locator("#graph-search").evaluate("e => e === document.activeElement")
    pg.fill("#graph-search", "")
    pg.keyboard.type("ef")
    assert pg.input_value("#graph-search") == "ef"
    assert page.api.requests == before


@pytest.mark.parametrize("change", ["revision", "access"])
def test_hidden_graph_drops_stale_titles_before_reentry(page_for: Any, change: str) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    pg.click(".tab[data-tab=notes]")
    pg.evaluate("""async change => {
      const {state,dispatch,bumpCorpusRevision}=await import('/static/js/store.js');
      const health=state.health || {};
      if (change === "revision") bumpCorpusRevision();
      else dispatch({health:{...health,
        serve_confidential_titles: !health.serve_confidential_titles}});
    }""", change)
    assert "Index" not in pg.text_content("#tab-graph")
    assert not H.debug(pg)["nodes"]


def test_focus_blocked_while_match_filtered_or_not_a_note(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    H.open_tab(pg)
    pg.click(".graph-tiers [data-value=ingested]")
    _jump(pg, "library")
    pg.keyboard.press("f")
    assert pg.input_value("#graph-search") == "libraryf"
    pg.click(".graph-tiers [data-value=vault]")
    pg.focus("#tab-graph .graph-host")
    pg.keyboard.press("ArrowRight")
    pg.keyboard.press("f")
    assert OPEN not in page.api.requests


def test_expand_refuses_wrong_response_root(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    page.api.local = _star(ROOT, NEW)
    pg.keyboard.press("e")
    pg.wait_for_function("document.querySelector('.graph-navigation').innerText.includes('verify')")
    assert len(H.debug(pg)["nodes"]) == 2
    assert "Appendix" not in pg.text_content("#tab-graph")


def test_expand_keeps_drag_pin(page_for: Any) -> None:
    page = page_for(_api(), reduced_motion="reduce")
    pg = page.pg
    _focus(page)
    x, y = H.node_at(pg, ROOT)
    pg.mouse.move(x, y)
    pg.mouse.down()
    pg.mouse.move(x + 12, y + 14)
    pg.mouse.up()
    _jump(pg, "index")
    _after_paint(pg)
    pinned = next(n for n in H.debug(pg)["nodes"] if n["id"] == ROOT)
    assert pinned["pinned"]
    page.api.local = _star(NEXT, NEW)
    pg.keyboard.press("e")
    pg.wait_for_selector(".graph-reset-expansion")
    _after_paint(pg)
    node = next(n for n in H.debug(pg)["nodes"] if n["id"] == ROOT)
    assert node["pinned"]
    assert (node["x"], node["y"]) == (pinned["x"], pinned["y"])


@pytest.mark.parametrize("width", [320, 375, 1280])
def test_expand_list_wraps_unbroken_titles(page_for: Any, width: int) -> None:
    api = _api()
    assert isinstance(api.local, dict)
    api.local["nodes"][1]["title"] = "Index " + "W" * 110
    page = page_for(api, viewport={"width": width, "height": 900}, has_touch=True)
    _focus(page)
    pg = page.pg
    pg.click("#graph-list-toggle")
    assert pg.eval_on_selector(".graph-table-scroll", "el => el.scrollWidth <= el.clientWidth + 1")
    assert pg.eval_on_selector_all(".graph-table .graph-note-expand",
                                   "els => els.length === 2 && els.every(e => e.offsetHeight>=44)")


def test_expand_persists_across_tabs_until_reload(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    page.api.local = _star(NEXT, NEW)
    pg.keyboard.press("e")
    pg.wait_for_selector(".graph-reset-expansion")
    page.api.local = _star()
    pg.click(".tab[data-tab=notes]")
    pg.click(".tab[data-tab=graph]")
    pg.wait_for_selector(".graph-root[aria-busy=false]")
    assert NEW in {n["id"] for n in H.debug(pg)["nodes"]}
    assert page.api.requests.count(OPEN) == 1
    pg.click('.graph-tool[aria-label="Reload the graph"]')
    pg.wait_for_selector(".graph-root[aria-busy=false]")
    assert NEW not in {n["id"] for n in H.debug(pg)["nodes"]}


def test_expand_late_response_cannot_steal_a_new_target(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    held: list[Any] = []
    pattern = "**/api/notes/**/graph?depth=1&derived=backbone"
    pg.route(pattern, lambda route: held.append(route))
    with pg.expect_request(pattern):
        pg.keyboard.press("e")
    _jump(pg, "library")
    held[0].fulfill(body=json.dumps(_star(NEXT, NEW)), content_type="application/json")
    _after_paint(pg)
    assert pg.inner_text(".graph-nav-title") == "Library"
    assert len(H.debug(pg)["nodes"]) == 2


@pytest.mark.parametrize(("titles", "bodies", "draft", "allowed"), [
    (False, True, False, False),
    (False, False, False, False),
    (True, False, False, True),
    (True, True, False, True),
    (True, True, True, False),
])
def test_known_root_checks_title_gate_before_focusing(
    page_for: Any, titles: bool, bodies: bool, draft: bool, allowed: bool,
) -> None:
    api = _api()
    api.stubs["/api/health"] = {
        **api.stubs["/api/health"],
        "serve_confidential_titles": titles, "serve_confidential_bodies": bodies,
    }
    page = page_for(api)
    pg = page.pg
    # Synthetic metadata exercises the mirror independently of the route.
    # Editing keeps the rail's automatic graph lookup out of this test.
    note = {**H.NOTE_PAYLOAD, "id": ROOT, "draft": draft, "sensitivity": "confidential"}
    pg.evaluate("""async note => {
        const store = await import('/static/js/store.js');
        store.dispatch({note,selectedId:note.id,editing:true,draftBody:note.body});
    }""", note)
    H.open_tab(pg)
    _jump(pg, "library")
    assert pg.is_visible(NAV + " .graph-note-focus") == allowed
    pg.keyboard.press("f")
    if allowed:
        pg.wait_for_selector(".graph-modes [data-value=local][aria-pressed=true]")
        pg.wait_for_selector(".graph-root[aria-busy=false]")
    assert (OPEN in api.requests) == allowed
    assert f"/api/notes/{ROOT}" not in api.requests


def test_focus_rejects_unrelated_root(page_for: Any) -> None:
    api = _api()
    api.local = _star(NEXT, NEW)
    page = page_for(api)
    pg = page.pg
    H.open_tab(pg)
    _jump(pg, "library")
    pg.keyboard.press("f")
    pg.wait_for_selector(".graph-retry")
    assert not H.debug(pg)["nodes"]
    assert "Appendix" not in pg.text_content("#tab-graph")


def test_expand_scopes_original_and_incoming_caps(page_for: Any) -> None:
    api = _api()
    api.local = _star(truncated_nodes=3, total_nodes=5, truncated_edges=4)
    page = page_for(api)
    pg = page.pg
    _focus(page)
    pg.click("#graph-list-toggle")
    row = pg.locator(".graph-table tr", has_text="Index")
    button = row.locator(".graph-note-expand")
    reference = button.get_attribute("aria-describedby")
    assert reference and reference == row.locator(".graph-link").get_attribute("id")
    api.local = _star(NEXT, NEW, truncated_nodes=2, total_nodes=4)
    button.click()
    pg.wait_for_selector(".graph-reset-expansion")
    scope = pg.inner_text(".graph-scope")
    assert "Expanded Local · 3 notes" in scope
    assert "Original view showed 2 of 5 notes" in scope
    assert "Original graph limit excluded 4 links" in scope
    assert "during expansion" in scope


def test_shift_selection_retires_on_keyboard_jump(page_for: Any) -> None:
    page = page_for(_api(), reduced_motion="reduce")
    pg = page.pg
    _focus(page)
    x, y = H.node_at(pg, NEXT)
    pg.keyboard.down("Shift")
    pg.mouse.click(x, y)
    pg.keyboard.up("Shift")
    assert "Index" in pg.inner_text(".graph-card")
    _jump(pg, "library")
    assert pg.inner_text(".graph-nav-title") == "Library"
    assert not pg.is_visible(".graph-card")


@pytest.mark.parametrize("width", [320, 375, 1440])
def test_local_docks_persistent_notices_away_from_nodes(page_for: Any, width: int) -> None:
    api = _api()
    api.local = _star(derived_built=False)
    page = page_for(api, viewport={"width": width, "height": 812}, reduced_motion="reduce")
    _focus(page)
    pg = page.pg
    for expanded in (False, True):
        if expanded:
            _jump(pg, "index")
            page.api.local = _star(NEXT, NEW, derived_built=False)
            pg.keyboard.press("e")
            pg.wait_for_selector(".graph-reset-expansion")
        pg.get_by_role("button", name="Fit the graph").click()
        _after_paint(pg)
        assert pg.eval_on_selector("#tab-graph .graph-canvas", """canvas => {
          const c = canvas.getBoundingClientRect();
          return ['.graph-legend','.graph-notice'].every(selector => {
            const r = document.querySelector('#tab-graph '+selector).getBoundingClientRect();
            return r.height > 0 && (r.bottom <= c.top + 1 || r.top >= c.bottom - 1);
          });
        }""")


def test_expand_singular_counts_and_root_label(page_for: Any) -> None:
    page = page_for(_api())
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    page.api.local = _star(NEXT, NEW)
    pg.keyboard.press("e")
    pg.wait_for_selector(".graph-reset-expansion")
    assert pg.inner_text(".graph-nav-status") == "1 new note · 1 new link."
    assert "Local root" in pg.inner_text("#tab-graph .graph-legend")


def test_expanded_local_fit_at_node_cap_on_phone(page_for: Any) -> None:
    page = page_for(_api(), viewport={"width": 320, "height": 920}, reduced_motion="reduce")
    pg = page.pg
    _focus(page)
    _jump(pg, "index")
    nodes = [_star(NEXT, NEW)["nodes"][0]]
    nodes.extend(H.node(H.nid(i), f"Extra {i}", distance=1) for i in range(100, 498))
    edges = [{"src": NEXT, "dst": n["id"], "kind": "wiki"} for n in nodes[1:]]
    for a, b in islice(combinations(nodes[1:], 2), 3999 - len(edges)):
        edges.append({"src": a["id"], "dst": b["id"], "kind": "wiki"})
    page.api.local = H.payload(nodes, edges, scope="note", root=NEXT, depth=1,
                               hidden_derived=0, derived_mode="backbone")
    pg.keyboard.press("e")
    pg.wait_for_selector(".graph-reset-expansion")
    pg.get_by_role("button", name="Fit the graph").click()
    _after_paint(pg)
    info = H.debug(pg)
    assert len(info["nodes"]) == 400
    for node in info["nodes"]:
        assert node["r"] <= node["x"] <= info["w"] - node["r"]
        assert node["r"] <= node["y"] <= info["h"] - node["r"]
