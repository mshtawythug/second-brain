"""Measure the Graph tab's layout time and pan frame rate (U2-02 §2.13, PR-S S9).

Runs headless Chromium against the real static tree with every API stubbed by a
synthetic corpus from ``tests/ui_graph_tab_harness.py``. It needs no Postgres,
Ollama or real data. For each size it reports

* elapsed time from activating the graph to ``canvas[data-state=ready]``
  after the 300 time-sliced ticks. This does not time first paint.
* canvas draws per second while the mouse drags the background for 2 s.

Usage::

    python scripts/measure_graph_view.py              # 1500/6000 and 3000/15000
    python scripts/measure_graph_view.py --sizes 500x2000 1500x6000
    python scripts/measure_graph_view.py --shape clique --docs 2200

The clique run uses the GS-08 corpus at seed 7. Pair it with the server
benchmark at the same document count. It measures both Global and Plain
(or just one with --mode global or --mode plain). Global measures three
Overview visits from response end through the frame after drawing and from
keyboard expansion through that next frame. Individual layout timing starts
at All notes in Global when available, otherwise at tab activation. Then it
times All and Strong separately. Drawn counts describe the filtered
graph, including any tag spokes. Missing counts compare drawn document IDs
with every document connected in the uncapped fixture. All can still be capped.

The §2.13 budget, on the owner's Mac: layout (300 ticks) ≤ 1.0 s at 1,500 nodes
and ≤ 2.5 s at 3,000 / 15,000; pan ≥ 55 fps at 1,500 and ≥ 30 fps at 3,000. The CI
floor (20 fps at 1,500 / 6,000) is tests/test_ui_browser_graph_tab.py. Record
these numbers in the PR body. The initial random layout includes module
loading and the stubbed fetch, an upper bound on the ticks themselves.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tests import ui_graph_tab_harness as H  # noqa: E402
from tests.graph_clique_fixture import DEFAULT_DOCS, DEFAULT_SEED, clique_corpus  # noqa: E402
from tests.ui_boot import wait_for_boot  # noqa: E402
from tests.ui_static_server import serve_static_tree  # noqa: E402

DEFAULT_SIZES = ("1500x6000", "3000x15000")
PAN_SECONDS = 2.0
LAYOUT_TIMEOUT_MS = 120_000
VIEWPORT = {"width": 1440, "height": 900}


def _parse(size: str) -> tuple[int, int]:
    left, _, right = size.partition("x")
    nodes, edges = int(left), int(right)
    # big_graph samples distinct directed pairs without self-loops. More
    # edges than possible would leave the fixture generator looping forever.
    if nodes < 2 or not 1 <= edges <= nodes * (nodes - 1):
        raise argparse.ArgumentTypeError("expected a positive, feasible NODESxEDGES pair")
    return nodes, edges


def _measure(browser: Any, origin: str, nodes: int, edges: int) -> tuple[float, float]:
    api = H.Api(graph=H.big_graph(nodes, edges))
    ctx = browser.new_context(viewport=VIEWPORT)
    try:
        page = ctx.new_page()
        page.route("**/api/**", api.route)
        page.goto(f"{origin}/static/index.html")
        wait_for_boot(page)
        started = time.monotonic()
        page.click('.tab[data-tab="graph"]')
        page.wait_for_function(H.READY, timeout=LAYOUT_TIMEOUT_MS)
        layout_s = time.monotonic() - started
        frames, elapsed = _pan(page)
        return layout_s, frames / elapsed
    finally:
        ctx.close()


def _pan(page: Any) -> tuple[int, float]:
    x0, y0, _, height = page.eval_on_selector(
        "#tab-graph .graph-canvas",
        "c => { const r = c.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }")
    x, y = x0 + 8, y0 + height - 8
    draws = 'Number(document.querySelector("#tab-graph .graph-canvas").dataset.draws || 0)'
    page.mouse.move(x, y)
    page.mouse.down()
    first = page.evaluate(draws)
    started = time.monotonic()
    step = 0
    while time.monotonic() - started < PAN_SECONDS:
        step += 1
        page.mouse.move(x + (step % 60) * 3, y - (step % 40) * 2)
    elapsed = time.monotonic() - started
    last = page.evaluate(draws)
    page.mouse.up()
    return int(last - first), elapsed


def _options(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shape", choices=("random", "clique"), default="random")
    parser.add_argument("--sizes", nargs="+", type=_parse, help="Random NODESxEDGES pairs")
    parser.add_argument("--docs", type=int, help="Clique documents (default 2200)")
    parser.add_argument("--mode", choices=("global", "plain", "both"), help="Clique views")
    args = parser.parse_args(argv)
    if args.shape == "random":
        if args.docs is not None or args.mode:
            parser.error("--docs and --mode require --shape clique")
        args.sizes = args.sizes or [_parse(size) for size in DEFAULT_SIZES]
    else:
        if args.sizes:
            parser.error("Clique edges come from the corpus. Use --docs instead of --sizes.")
        if args.docs is None:
            args.docs = DEFAULT_DOCS
        # Shared-participant pairs can grow quadratically. Keep this probe
        # within the documented range of the 3,000-document benchmark.
        if not 2 <= args.docs <= 3000:
            parser.error("--docs must be between 2 and 3000")
        args.mode = args.mode or "both"
    return args


def _clique_api(docs: int) -> H.Api:
    api = H.Api(graph=H.clique_graph(docs, seed=DEFAULT_SEED))
    api.stubs["/api/graph?derived=all"] = H.clique_graph(
        docs, derived="all", seed=DEFAULT_SEED,
    )
    api.stubs["/api/graph?derived=strong"] = H.clique_graph(
        docs, derived="strong", seed=DEFAULT_SEED,
    )
    return api


def overview_fit_count(info: dict[str, Any]) -> tuple[int, int]:
    """Count fully in-bounds group names. All group nodes form the denominator."""
    groups = {node["id"] for node in info["nodes"] if node["id"].startswith("group:")}
    shown = set()
    for label in info["labels"]:
        if label["id"] not in groups or label["alpha"] < 0.7 or label["size"] < 11:
            continue
        halo = label["haloWidth"] / 2
        if (halo <= label["x0"] < label["x1"] <= info["w"] - halo and
                halo <= label["y0"] < label["y1"] <= info["h"] - halo):
            shown.add(label["id"])
    return len(shown), len(groups)


def overview_trial(
    page: Any, *, counts: list[tuple[int, int]] | None = None,
) -> tuple[float, float, float]:
    """One fresh page with the canonical connected Backbone.

    The responseEnd entry excludes transport. Observe the canvas draw counter,
    then wait until the next frame, giving Chromium a paint opportunity. Use
    keyboard activation of the first (largest) group, with no list toggle.
    """
    initial, expansion, fitted = page.evaluate(
        """async () => {
          const tab = await import('/static/js/graph_tab.js');
          const afterDraw = () => new Promise((resolve, reject) => {
            const timer = setTimeout(() => {
              observer.disconnect();
              reject(Error("draw timeout"));
            }, 10000);
            const observer = new MutationObserver(records => {
              if (!records.some(r => r.target.matches('#tab-graph .graph-canvas')) ||
                  !document.querySelector('#graph-overview[aria-pressed=true]')) return;
              observer.disconnect();
              requestAnimationFrame(() => { clearTimeout(timer); resolve(performance.now()); });
            });
            observer.observe(document.body, { subtree: true, attributeFilter: ['data-draws'] });
          });
          const first = afterDraw();
          tab.openGraph('global', null);
          const painted = await first;
          const url = new URL('/api/graph', location).href;
          const response = performance.getEntriesByName(url).at(-1);
          if (!response?.responseEnd || response.responseEnd > painted) {
            throw Error("missing timing");
          }
          await new Promise(resolve => requestAnimationFrame(resolve));
          const view = tab.currentView();
          const {nodes, labels, w, h} = view.debug();
          const fitted = {nodes: nodes.map(n => ({id:n.id})), labels, w, h};
          const host = document.querySelector('#tab-graph .graph-host');
          const key = key => host.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true}));
          host.focus();
          key('ArrowRight');
          if (view.debug().focusedId !== 'group:0') throw Error("largest group not focused");
          const expanded = afterDraw();
          const start = performance.now();
          key('Enter');
          const end = await expanded;
          if (view.debug().nodes.some(n => n.id === 'group:0')) throw Error("no expansion");
          return [painted - response.responseEnd, end - start, fitted];
        }"""
    )
    if counts is not None:
        counts.append(overview_fit_count(fitted))
    frames, elapsed = _pan(page)
    return initial, expansion, frames / elapsed


def _overview(browser: Any, origin: str, api: H.Api) -> None:
    groups = api.stubs["/api/graph"].get("communities")
    if not groups:
        return
    counts: list[tuple[int, int]] = []
    trials = []
    for _ in range(3):
        ctx = browser.new_context(viewport=VIEWPORT)
        try:
            page = ctx.new_page()
            page.route("**/api/**", api.route)
            page.goto(f"{origin}/static/index.html")
            wait_for_boot(page)
            trials.append(overview_trial(page, counts=counts))
        finally:
            ctx.close()
    print(f"Overview {len(groups)} groups, largest {groups[0]['size']}, "
          f"{sum(len(g['edge_counts']) for g in groups) // 2} group links")
    print("Fit group labels within canvas bounds",
          ", ".join(f"{shown}/{total}" for shown, total in counts))
    labels = ("paint ms", "expand ms", "pan fps")
    for label, values in zip(labels, zip(*trials, strict=True), strict=True):
        low, middle, high = sorted(values)
        print(f"{label} median {middle:.1f} range {low:.1f}–{high:.1f}")


def _measure_clique(
    browser: Any, origin: str, api: H.Api, mode: str, connected: set[str],
) -> None:
    """Time the initial view, then the All and Strong requests separately."""
    ctx = browser.new_context(viewport=VIEWPORT)
    try:
        page = ctx.new_page()
        page.route("**/api/**", api.route)
        page.goto(f"{origin}/static/index.html")
        wait_for_boot(page)
        for path in ("/api/graph", "/api/graph?derived=all", "/api/graph?derived=strong"):
            body = api.stubs[path]
            api.requests.clear()
            if body["derived_mode"] == "backbone":
                started = time.monotonic()
                page.evaluate(
                    "async mode => (await import('/static/js/graph_tab.js')).openGraph(mode, null)",
                    mode,
                )
            else:
                choice = body["derived_mode"]
                selector = f"#graph-derived-{choice}"
                button = page.locator(selector)
                if not button.is_visible():
                    if api.stubs["/api/graph?derived=strong"]["hidden_derived"]:
                        raise RuntimeError(f"missing Links group in {mode}")
                    print(f"{mode}: no shared-participant links to change")
                    break
                started = time.monotonic()
                button.click()
                # The previous canvas can still be ready while the request is pending.
                page.wait_for_selector(f'{selector}[aria-pressed="true"]:enabled')
            page.wait_for_function(H.READY, timeout=LAYOUT_TIMEOUT_MS)
            if mode == "global" and body["derived_mode"] == "backbone" and body.get("communities"):
                started = time.monotonic()
                page.click("#graph-all-notes")
                page.wait_for_function(H.READY, timeout=LAYOUT_TIMEOUT_MS)
            ready = time.monotonic() - started
            active = page.locator('.graph-modes [aria-pressed="true"]')
            if active.get_attribute("data-value") != mode:
                raise RuntimeError(f"expected {mode} mode")
            if path not in api.requests:
                raise RuntimeError(f"missing request for {path} in {mode}")
            frames, elapsed = _pan(page)
            drawn_ids, drawn_edges, tags = page.evaluate(
                """async () => {
                    const tab = await import('/static/js/graph_tab.js');
                    const {nodes, edges} = tab.currentView().debug();
                    return [nodes.map(n => n.id), edges.length,
                            edges.filter(e => e.kind === 'tag').length];
                }"""
            )
            print(f"{mode} All notes {body['derived_mode']}: "
                  f"shipped {len(body['nodes'])} nodes, {len(body['edges'])} edges, "
                  f"hidden {body['hidden_derived']}, truncated {body['truncated_edges']}, "
                  f"drawn {len(drawn_ids)} nodes, {drawn_edges} edges ({tags} tag edges), "
                  f"missing {len(connected.difference(drawn_ids))} connected docs, "
                  f"ready {ready:.3f} s, pan {frames} draws in {elapsed:.3f} s "
                  f"({frames / elapsed:.1f} fps)")
    finally:
        ctx.close()


def _clique(browser: Any, origin: str, docs: int, mode: str) -> None:
    corpus = clique_corpus(n_docs=docs, seed=DEFAULT_SEED)
    if not corpus.wiki and not corpus.r2:
        raise SystemExit("No connections in this fixture. Increase --docs.")
    connected = {doc for pair in corpus.wiki for doc in pair}
    connected.update(doc for a, b, _ in corpus.r2 for doc in (a, b))
    print(f"clique seed {DEFAULT_SEED}, {docs} docs, {len(connected)} connected, "
          f"{len(corpus.wiki)} written, "
          f"{sum(count for _, _, count in corpus.r2)} shared pairs, "
          f"{len(corpus.r2)} distinct shared edges")
    api = _clique_api(docs)
    if mode != "plain":
        _overview(browser, origin, api)
    for view in ("global", "plain") if mode == "both" else (mode,):
        _measure_clique(browser, origin, api, view, connected)


def main(argv: list[str] | None = None) -> int:
    args = _options(argv)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print('Playwright is not installed: pip install -e ".[browser]"', file=sys.stderr)
        return 1
    with serve_static_tree() as origin, sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            if args.shape == "clique":
                _clique(browser, origin, args.docs, args.mode)
                return 0
            print(f"{'nodes':>6} {'edges':>7} {'layout (s)':>11} {'pan (fps)':>10}")
            for nodes, edges in args.sizes:
                layout_s, fps = _measure(browser, origin, nodes, edges)
                print(f"{nodes:>6} {edges:>7} {layout_s:>11.2f} {fps:>10.1f}")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
