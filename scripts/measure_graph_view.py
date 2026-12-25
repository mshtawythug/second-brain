"""Measure the Graph tab's layout time and pan frame rate (U2-02 §2.13, PR-S S9).

Runs headless Chromium against the real static tree with every API stubbed by a
synthetic corpus (``tests/ui_graph_tab_harness.big_graph``) — no Postgres, no
Ollama, no real data. For each size it prints:

* layout: wall time from the Graph tab click to ``canvas[data-state=ready]``,
  which is the 300-tick pre-settle (time-sliced) plus the first fit and draw;
* pan fps: canvas draws per second while the mouse drags the background for 2 s.

Usage::

    python scripts/measure_graph_view.py              # 1500/6000 and 3000/15000
    python scripts/measure_graph_view.py --sizes 500x2000 1500x6000

The §2.13 budget, on the owner's Mac: layout (300 ticks) ≤ 1.0 s at 1,500 nodes
and ≤ 2.5 s at 3,000 / 15,000; pan ≥ 55 fps at 1,500 and ≥ 30 fps at 3,000. The CI
floor (20 fps at 1,500 / 6,000) is tests/test_ui_browser_graph_tab.py. The numbers
this prints go in the PR body; they are a record, not a gate. The layout figure
includes the module import, the fetch and the first fit, so it is an upper bound
on the ticks themselves.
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
from tests.ui_boot import wait_for_boot  # noqa: E402
from tests.ui_static_server import serve_static_tree  # noqa: E402

DEFAULT_SIZES = ("1500x6000", "3000x15000")
PAN_SECONDS = 2.0
LAYOUT_TIMEOUT_MS = 120_000
VIEWPORT = {"width": 1440, "height": 900}


def _parse(size: str) -> tuple[int, int]:
    nodes, _, edges = size.partition("x")
    return int(nodes), int(edges)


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
        return layout_s, _pan_fps(page)
    finally:
        ctx.close()


def _pan_fps(page: Any) -> float:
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
    return float((last - first) / elapsed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sizes", nargs="+", default=list(DEFAULT_SIZES),
                        help="NODESxEDGES pairs (default: %(default)s)")
    args = parser.parse_args(argv)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print('Playwright is not installed: pip install -e ".[browser]"', file=sys.stderr)
        return 1
    with serve_static_tree() as origin, sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            print(f"{'nodes':>6} {'edges':>7} {'layout (s)':>11} {'pan (fps)':>10}")
            for size in args.sizes:
                nodes, edges = _parse(size)
                layout_s, fps = _measure(browser, origin, nodes, edges)
                print(f"{nodes:>6} {edges:>7} {layout_s:>11.2f} {fps:>10.1f}")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
