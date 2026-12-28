"""Shared harness for the note rail's browser suites: every card fed by a fetch.

Imported by ``tests/test_ui_browser_related.py`` (the related-notes rail),
``tests/test_ui_browser_inspector_blocks.py`` (the canonical card order) and
``tests/test_ui_browser_refresh.py`` (the refresh after a save), and for its
payloads by ``tests/ui_layout_support.py`` and
``tests/test_ui_browser_store_seams.py``. ONE copy of the stub routing, the
per-test knobs and the fixtures, so the modules cannot drift apart. (It was the
ring's harness until PR-U retired the ring; the rail's "Graph view" card is
``js/graph_rail.js``, whose own suite, ``tests/test_ui_browser_graph_rail.py``,
runs on ``tests/ui_graph_tab_harness.py``.)

**Deliberately not a ``test_*`` module and deliberately unmarked.** It holds no
tests, so pytest never collects it, and it carries no ``browser`` marker, so
``tests/test_ci_workflow.py`` (which discovers browser modules by the marker
in their source) does not ask the CI glob to cover it. Every module that
imports it applies ``pytestmark = pytest.mark.browser`` itself. Same
shape as ``tests/backup_fakes.py``: a plain helper module whose fixtures a test
module imports (``# noqa: F401``), which registers them with pytest.

Everything runs against the real ``index.html`` and the real ``css/`` and
``js/`` off disk with every API call stubbed at the network layer — no
Postgres, no Ollama, no contention for the test-database lock. The ``/graph``
payload is the rooted wire shape ``routes_graph.note_graph`` serves (U2-02 §2.3,
built with ``tests/ui_graph_tab_harness.py``'s ``node``/``payload``): ``scope``,
``root``, ``depth``, nodes with a ``distance``, no geometry, titles as plain
strings. The card asks for it as ``graph?depth=N``; :data:`_REQUESTS` records
each request's path WITH its query string. Every id and title here is synthetic.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from functools import partial
from typing import Any

import pytest

from tests.ui_graph_tab_harness import node, payload
from tests.ui_static_server import serve_static_tree

ROOT_ID = "aaaaaaaa-0000-4000-8000-00000000000a"
ALPHA_ID = "aaaaaaaa-0000-4000-8000-00000000000b"
BRAVO_ID = "aaaaaaaa-0000-4000-8000-00000000000c"
CHARLIE_ID = "aaaaaaaa-0000-4000-8000-00000000000d"
LINKER_ID = "aaaaaaaa-0000-4000-8000-00000000000e"

ROOT_TITLE = "Synthetic Root Note"
VAULT_PATH = "projects/synthetic-root-note.md"

#: ``(id, title, tier)`` of each depth-1 neighbour, in the order the server sends them.
NEIGHBOURS: list[tuple[str, str, str]] = [
    (ALPHA_ID, "Alpha Synthetic Note", "vault"),
    (BRAVO_ID, "Bravo Synthetic Note With A Deliberately Long Title", "ingested"),
    (CHARLIE_ID, "Charlie Synthetic Note", "vault"),
]

#: Edges chosen so hovering ALPHA touches exactly two lines (root-alpha and
#: alpha-charlie) and leaves two untouched (root-bravo, root-charlie). All three
#: kinds appear (``links.link_kind`` allows ``embed``); a derived edge is in the
#: wire shape's canonical ``src < dst`` order and carries its rule and weight.
EDGES: list[dict[str, Any]] = [
    {"src": ROOT_ID, "dst": ALPHA_ID, "kind": "wiki"},
    {"src": ROOT_ID, "dst": BRAVO_ID, "kind": "derived", "rule": "shared_thread",
     "weight": 1.0},
    {"src": ROOT_ID, "dst": CHARLIE_ID, "kind": "embed"},
    {"src": ALPHA_ID, "dst": CHARLIE_ID, "kind": "derived", "rule": "shared_thread",
     "weight": 1.0},
]


def graph_payload(
    *,
    neighbours: list[tuple[str, str, str]] | None = None,
    edges: list[dict[str, Any]] | None = None,
    truncated: int = 0,
    corpus_linked: bool = True,
    root_id: str = ROOT_ID,
) -> dict[str, Any]:
    """A ``/api/notes/{id}/graph?depth=1`` body in the rooted wire shape.

    ``root_id`` re-roots the payload (the root node and every edge end that is
    :data:`ROOT_ID`), so a stub can answer for whichever note was opened.
    """
    chosen = NEIGHBOURS if neighbours is None else neighbours
    nodes = [node(root_id, ROOT_TITLE, distance=0)]
    nodes += [node(node_id, title, tier=tier, distance=1) for node_id, title, tier in chosen]

    def rooted(end: str) -> str:
        return root_id if end == ROOT_ID else end

    wire_edges = [{**e, "src": rooted(e["src"]), "dst": rooted(e["dst"])}
                  for e in (EDGES if edges is None else edges)]
    return payload(
        nodes, wire_edges, scope="note", root=root_id, depth=1,
        total_nodes=len(nodes) + truncated, truncated_nodes=truncated,
        corpus_linked=corpus_linked,
    )


#: Headings so the marginalia renders: the last-child test needs a SECOND
#: appender present, or "the figure is last" is vacuously true.
NOTE_PAYLOAD: dict[str, Any] = {
    "id": ROOT_ID,
    "title": ROOT_TITLE,
    "tier": "vault",
    "content_type": "note",
    "draft": False,
    "tags": [],
    "source_kind": "manual",
    "vault_path": VAULT_PATH,
    "ingested_at": None,
    "editable": True,
    "movable": True,
    "body": f"# {ROOT_TITLE}\n\n## Scope\n",
    "body_hash": "sha256:x",
    "html": '<h2 id="scope">Scope</h2><p>Synthetic prose.</p>',
    "headings": [{"level": 2, "text": "Scope", "id": "scope"}],
}

LINKS_PAYLOAD: dict[str, Any] = {
    "id": ROOT_ID,
    "backlinks": [{"id": LINKER_ID, "title": "Synthetic Linker", "kind": "vault",
                   "link_text": "linker", "link_kind": "wiki",
                   "rule": None, "weight": None}],
    "outgoing": [],
    "counts": {"backlinks": 1, "outgoing": 0},
}

TREE: dict[str, Any] = {
    "count": 1, "name": "", "path": "", "empty_hint": "Nothing here yet.",
    "children": [],
    "notes": [{"id": ROOT_ID, "title": ROOT_TITLE, "path": VAULT_PATH,
               "draft": False, "tier": "vault", "date": "2026-01-04"}],
}

#: Each note answers with its OWN title, so a test can tell which note the
#: inspector is showing.
_TITLES: dict[str, str] = {node_id: title for node_id, title, _ in NEIGHBOURS}

#: The two confidential lenses as a server with the DEFAULT configuration
#: reports them (``UiContext``: bodies served, titles not; ``routes_meta.health``
#: carries both). graph_rail.js and related.js read them to mirror their routes'
#: gates, so a stub that omitted them would test the fail-closed path only.
DEFAULT_LENSES: dict[str, bool] = {
    "serve_confidential_bodies": True,
    "serve_confidential_titles": False,
}

_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": [], **DEFAULT_LENSES},
    "/api/tree": TREE,
    "/api/facets": {"sources": [], "content_types": [], "tags": []},
    "/api/search": {"results": [], "total_documents": 0,
                    "timing_ms": {"total": 1, "embed": 0, "sql": 1},
                    "session_id": "s-synthetic"},
}

#: Neighbours for ``/api/notes/{id}/related`` — ``(id, title, snippet,
#: snippet_truncated)``. Synthetic, like everything here.
RELATED: list[tuple[str, str, str, bool]] = [
    (ALPHA_ID, "Alpha Synthetic Note", "A synthetic snippet about alpha.", False),
    (CHARLIE_ID, "Charlie Synthetic Note", "A synthetic snippet that was cut", True),
]


def related_payload(
    rows: list[tuple[str, str, str, bool]] | None = None, *, note_id: str = ROOT_ID,
) -> dict[str, Any]:
    """A ``/api/notes/{id}/related`` body in the contract's exact shape."""
    chosen = RELATED if rows is None else rows
    return {
        "id": note_id,
        "related": [
            {"id": rid, "title": title, "vault_path": f"synthetic/{rid[-2:]}.md",
             "source": "vault", "score": 0.5, "snippet": snippet,
             "snippet_truncated": truncated}
            for rid, title, snippet, truncated in chosen
        ],
        "count": len(chosen),
        "vector_sim_floor": 0.25,
    }


#: Per-test knobs, reset by the ``page`` fixture so nothing leaks between tests.
#:
#: ``_RELATED`` DEFAULTS TO 404, i.e. "not stubbed", and that is deliberate: the
#: harness predates the related rail, and a default rail would change what a
#: structural assertion (e.g. which block is last) is measuring. A test that
#: wants the rail sets ``_RELATED["status"] = 200`` (the ``serve_related`` fixture).
#:
#: ``_HOLD`` names the supplementary routes (``"links"``, ``"graph"``,
#: ``"related"``) whose responses are NOT fulfilled on arrival but parked in
#: ``_HELD`` as ``(kind, release)`` pairs, so a test can deliver them in an order
#: of its choosing — see :func:`release_held`.
_GRAPH: dict[str, Any] = {}
_LINKS: dict[str, Any] = {}
_RELATED: dict[str, Any] = {}
_NOTE_EXTRA: dict[str, Any] = {}
#: ``/api/health`` overrides, read at request time: ``status`` (non-200 answers
#: a failure, as an unreachable or broken server would) and ``payload`` (a whole
#: replacement body, e.g. one missing a lens key). Empty = the default stub.
#: Only boot() asks for health, so a test that sets this calls :func:`reboot`.
_HEALTH: dict[str, Any] = {}
_HOLD: set[str] = set()
_HELD: list[tuple[str, Any]] = []
_PUTS: list[dict[str, Any]] = []
_REQUESTS: list[str] = []
_ERRORS: list[str] = []

#: Chromium logs every non-2xx fetch as a console error of this form. It is the
#: browser reporting the network, not the app throwing, so it is not counted.
_NETWORK_NOISE = "Failed to load resource"


#: Fixture FUNCTIONS are named ``_..._fixture`` and registered under their
#: public names with ``name=``: a test module imports the function, which
#: registers the fixture, and its tests take ``page`` as a parameter without
#: that parameter shadowing an imported name (ruff F811).
@pytest.fixture(scope="module", name="static_origin")
def _static_origin_fixture() -> Iterator[str]:
    """Serve the PACKAGE dir over HTTP (index.html uses absolute /static/ paths)."""
    with serve_static_tree() as origin:
        yield origin


def _route_api(route: Any) -> None:
    path_q = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
    path = path_q.split("?")[0]
    _REQUESTS.append(path_q)

    def ok(body: Any) -> None:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    supplementary = re.fullmatch(r"/api/notes/[^/]+/(graph|links|related)", path)
    if supplementary is not None:
        kind = supplementary.group(1)
        # The body is decided NOW, at request time, from the knobs as they are
        # when the request arrives — a held response must not pick up a knob a
        # test changes while it is parked.
        respond = partial(_fulfil_supplementary, route, kind, _supplementary_reply(kind))
        if kind in _HOLD:
            _HELD.append((kind, respond))
        else:
            respond()
        return
    match = re.fullmatch(r"/api/notes/([^/]+)", path)
    if match is not None and route.request.method == "PUT":
        # The save path (inspector.js saveNote): PUT {body_hash, body} ->
        # {body_hash, html}. Recorded so a test can prove the save happened.
        _PUTS.append(json.loads(route.request.post_data or "{}"))
        ok({"body_hash": f"sha256:saved-{len(_PUTS)}",
            "html": "<p>Synthetic saved prose.</p>"})
        return
    if match is not None:
        note_id = match.group(1)
        ok({**NOTE_PAYLOAD, **_NOTE_EXTRA, "id": note_id,
            "title": _TITLES.get(note_id, ROOT_TITLE)})
        return
    if path == "/api/health" and _HEALTH.get("status", 200) != 200:
        route.fulfill(status=_HEALTH["status"], content_type="application/json",
                      body=json.dumps({"error": {"code": "synthetic", "message": "x"}}))
        return
    if path == "/api/health" and "payload" in _HEALTH:
        ok(_HEALTH["payload"])
        return
    body = _STUBS.get(path)
    if body is None:
        route.fulfill(status=404, body="{}", content_type="application/json")
        return
    ok(body)


def _supplementary_reply(kind: str) -> tuple[int, Any]:
    """``(status, body)`` for a ``/graph``, ``/links`` or ``/related`` request."""
    knob = {"graph": _GRAPH, "links": _LINKS, "related": _RELATED}[kind]
    status = knob["status"]
    if status == 200:
        return 200, knob["payload"]
    # 403 is each route's confidential-note refusal; anything else is a failure.
    code = f"{kind}_withheld" if status == 403 else "database_unavailable"
    if status == 404:
        code = "not_found"
    return status, {"error": {"code": code, "message": "synthetic failure"}}


def _fulfil_supplementary(route: Any, kind: str, reply: tuple[int, Any]) -> None:
    status, body = reply
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


def wait_for_held(page: Any, count: int, timeout_ms: int = 8000) -> None:
    """Pump the page until ``count`` responses are parked in ``_HELD``.

    The route handler runs on Playwright's dispatcher, which only turns while
    the test thread is inside a Playwright call — so this waits with
    ``page.wait_for_timeout`` (a Playwright call) rather than ``time.sleep``.
    """
    waited = 0
    while len(_HELD) < count:
        assert waited < timeout_ms, (
            f"only {len(_HELD)} of {count} held responses arrived: "
            f"{[kind for kind, _ in _HELD]}"
        )
        page.wait_for_timeout(20)
        waited += 20


def settle(page: Any) -> None:
    """Two animation frames: a delivered tiny response's `.then` chain and any
    re-render it triggers have run by the second frame."""
    page.evaluate(
        "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"
    )


def release_held(page: Any, order: list[str]) -> None:
    """Deliver EVERY parked response, in ``order`` (by kind), settling after each
    so each response is fully handled before the next one is delivered.

    ``order`` must name each parked request exactly once — a kind parked twice
    is named twice, and its requests are released in the order they were
    parked. The count is asserted first: keying the parked requests by kind (as
    the first version of this function did) silently dropped one of two
    same-kind requests, left that route unfulfilled, and still passed its own
    sanity check.
    """
    assert len(_HELD) == len(order), (
        f"{len(_HELD)} responses are parked ({[kind for kind, _ in _HELD]}) "
        f"but {len(order)} were asked for ({order})"
    )
    pending = list(_HELD)
    for kind in order:
        index = next((i for i, (k, _) in enumerate(pending) if k == kind), None)
        assert index is not None, (
            f"asked to release a {kind!r} response, but none is parked: "
            f"{[k for k, _ in pending]}"
        )
        _, respond = pending.pop(index)
        with page.expect_response(re.compile(rf"/api/notes/[^/]+/{kind}(\?depth=\d)?$")):
            respond()
        settle(page)
    _HELD.clear()


#: The supplementary fetches behind the three blocks after the note.
KINDS = ("links", "graph", "related")

#: The request each kind makes for a note, as :data:`_REQUESTS` records it: the
#: rail's graph card asks at its depth (1 unless the reader chose another).
REQUEST_SUFFIX = {"links": "links", "graph": "graph?depth=1", "related": "related"}

#: The rail's graph card, drawn and laid out (``js/graph_canvas.js`` marks its
#: canvas ``data-state="ready"``).
GRAPH_READY = '#note-aside > figure.local-graph .graph-canvas[data-state="ready"]'


def requested(note_id: str, kind: str) -> int:
    """How many times ``kind``'s request was made for ``note_id``."""
    return _REQUESTS.count(f"/api/notes/{note_id}/{REQUEST_SUFFIX[kind]}")


def asked_for_graph() -> bool:
    """Whether any note's graph was requested, at any depth."""
    return any("/graph?depth=" in r for r in _REQUESTS)


#: Binds the rail's module on ``window`` so a SYNCHRONOUS predicate (one
#: ``wait_for_function`` can poll) can read the card's view. Evaluate it before
#: polling.
BIND_RAIL = "async () => { window.__graphRail = await import('/static/js/graph_rail.js'); }"


def graph_neighbour_ids(page: Any) -> list[str]:
    """The ids the rail's card has drawn, the open note excluded."""
    ids: list[str] = page.evaluate(
        """async () => {
            const view = (await import('/static/js/graph_rail.js')).railView();
            const store = await import('/static/js/store.js');
            if (!view) return [];
            const root = store.state.note && store.state.note.id;
            return view.debug().nodes.map((n) => n.id).filter((id) => id !== root);
        }"""
    )
    return ids

#: The canonical order of the cards in the note's rail (``#note-aside``, U2-12),
#: as the block class each carries — the test-side statement of
#: ``INSPECTOR_BLOCKS`` in ``js/dom.js``: Graph view, Table of contents, Related,
#: Linked from (``backlinks-rail``, split out of the marginalia by PR-N).
CANONICAL_BLOCKS = ["local-graph", "marginalia", "related-rail", "backlinks-rail"]


def inspector_children(page: Any) -> list[str]:
    """The class names of ``#inspector``'s children, in DOM order."""
    return page.evaluate(
        "() => [...document.getElementById('inspector').children].map(c => c.className)"
    )


def rail_children(page: Any) -> list[str]:
    """The block class (the first class) of each card in the rail, in DOM order."""
    return page.evaluate(
        "() => [...document.getElementById('note-aside').children]"
        ".map(c => c.classList[0])"
    )


def assert_canonical_blocks(page: Any, context: str) -> None:
    """The note is only its head and body; the rail is exactly the four cards, in order."""
    note = inspector_children(page)
    assert note == ["note-head", "note-body"], (
        f"{context}: #inspector holds more than the note: {note}"
    )
    cards = rail_children(page)
    assert cards == CANONICAL_BLOCKS, (
        f"{context}: the rail's cards are out of the canonical order (graph, "
        f"contents, related, linked from), missing, or joined by strays: {cards}"
    )


def start_open(page: Any, note_id: str) -> None:
    """Open a note through the REAL inspector, waiting only for the note itself."""
    page.evaluate(
        """async (id) => {
            const inspector = await import("/static/js/inspector.js");
            await inspector.openNote(id);
        }""",
        note_id,
    )


#: How long :func:`open_without_waiting_on_blocks` lets a WRONGLY-issued
#: supplementary request show up before a test asserts it never happened.
ABSENCE_WINDOW_MS = 150


def open_without_waiting_on_blocks(page: Any, note_id: str = ROOT_ID) -> None:
    """Open a note through the REAL inspector, settle, and wait out a short
    window — for the tests whose claim is that a block's request is NEVER made.

    A BOUNDED ABSENCE CHECK, not a sleep-to-pass: absence has no event to wait
    for, so the window only gives a wrongly-issued request time to reach the
    stub router (``_REQUESTS``). With a correct client the caller's assertions
    pass whether or not the window elapses.
    """
    start_open(page, note_id)
    page.wait_for_selector(".note-body")
    settle(page)
    _dispatch(page, "{}")
    page.wait_for_timeout(ABSENCE_WINDOW_MS)


def set_lenses(page: Any, *, titles: bool, bodies: bool) -> None:
    """Re-dispatch ``state.health`` as a server with these two confidential
    lenses would report it (``routes_meta.health``). Call before opening a note."""
    health = {
        **_STUBS["/api/health"],
        "serve_confidential_titles": titles,
        "serve_confidential_bodies": bodies,
    }
    _dispatch(page, json.dumps({"health": health}))


def reboot(page: Any) -> None:
    """Reload the app so ``boot()`` asks ``/api/health`` again, under the
    current :data:`_HEALTH` knob, and wait for the tree as the fixture does.
    The request log is cleared so a test sees only the rebooted page's
    requests."""
    page.reload()
    page.wait_for_selector('[role="treeitem"]', state="attached", timeout=8000)
    _REQUESTS.clear()


@pytest.fixture(name="page")
def _page_fixture(static_origin: str) -> Iterator[Any]:
    """A booted app page with every API call stubbed and errors recorded."""
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason=(
            "Playwright not installed — `pip install -e \".[browser]\"` "
            "(browsers cache outside the venv, so this is a small install)"
        ),
    )
    _GRAPH.clear()
    _GRAPH.update({"status": 200, "payload": graph_payload()})
    _LINKS.clear()
    _LINKS.update({"status": 200, "payload": LINKS_PAYLOAD})
    _RELATED.clear()
    _RELATED.update({"status": 404, "payload": related_payload()})
    _NOTE_EXTRA.clear()
    _HEALTH.clear()
    _HOLD.clear()
    _HELD.clear()
    _PUTS.clear()
    _REQUESTS.clear()
    _ERRORS.clear()

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page(viewport={"width": 1280, "height": 900})
            pg.on("pageerror", lambda exc: _ERRORS.append(f"pageerror: {exc}"))
            pg.on("console", lambda msg: (
                _ERRORS.append(f"console: {msg.text}")
                if msg.type == "error" and _NETWORK_NOISE not in msg.text else None
            ))
            pg.route("**/api/**", _route_api)
            pg.goto(f"{static_origin}/static/index.html")
            pg.wait_for_selector('[role="treeitem"]', state="attached", timeout=8000)
            yield pg
        finally:
            browser.close()


@pytest.fixture(name="serve_related")
def _serve_related_fixture(page: Any) -> None:
    """Serve ``/related`` (the harness default is 404). Depends on ``page`` so it
    runs AFTER the page fixture has reset every knob — without that dependency
    an autouse use of it is set up first and immediately reset."""
    _RELATED["status"] = 200


def _open(page: Any, note_id: str = ROOT_ID) -> None:
    """Open a note through the REAL inspector, and wait until the /graph?depth=1
    response has been delivered AND handled.

    "Handled" is settled by two animation frames after the response: the
    response body is tiny and its `.then` is a microtask chain, so by the
    second frame the cache is populated and any re-render has run. Then a bare
    dispatch re-renders synchronously from that cache, so every assertion that
    follows reads a state the module has fully decided — including the
    "draws nothing" cases, where there is no element to wait for.
    """
    with page.expect_response(re.compile(r"/api/notes/[^/]+/graph\?depth=\d$")):
        page.evaluate(
            """async (id) => {
                const inspector = await import("/static/js/inspector.js");
                await inspector.openNote(id);
            }""",
            note_id,
        )
    page.wait_for_selector(".note-body")
    page.evaluate(
        """async () => {
            await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
            const store = await import("/static/js/store.js");
            store.dispatch({});
        }"""
    )
    show_rail(page)


def show_rail(page: Any) -> None:
    """Make the note's rail (``#note-aside``, the graph's host since PR-N) visible.

    A column at >=1280px (U2-12), so this is a no-op there; below 1280 it is a
    drawer, closed by default and closed again whenever a note is chosen
    (U2-19), so a test measuring the graph at a narrow width opens it after
    opening the note, through the real toggle, and waits for the slide to end.
    """
    page.evaluate(
        """async () => {
            const shell = await import("/static/js/shell.js");
            if (shell.isDrawer("aside") && !shell.isShowing("aside")) shell.toggleAside();
            const rail = document.getElementById("note-aside");
            await Promise.all(rail.getAnimations().map((a) => a.finished));
            await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
        }"""
    )


def _dispatch(page: Any, patch: str) -> None:
    page.evaluate(
        """async (patch) => {
            const store = await import("/static/js/store.js");
            store.dispatch(JSON.parse(patch));
        }""",
        patch,
    )

