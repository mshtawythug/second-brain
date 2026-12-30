"""Gate-2 screenshots of a running `brain ui` (spec §0.3 gate 2): surfaces × widths × themes.

Point it at a LOOPBACK `brain ui` started against the `brain demo` sandbox (synthetic data
only). It refuses any origin whose host is not 127.0.0.1, ::1 or localhost, so it can
never be aimed at a shared or remote server; it refuses ports 8765 and 8766 (the owner's
own `brain ui` and the integration preview, both on real data); and before it captures
anything it asks the server's `/api/health` and requires `"demo": true`, which a `brain
ui` reports only when its database is the `brain demo` sandbox (PRM-D1). For each width
and theme it opens a fresh browser context, prepares each named surface, and writes
`<surface>-<width>-<theme>.png`
plus one `metrics.json` holding, per shot, the page's and each pane's horizontal overflow
(px past the client width) and the console errors the page logged.

Themes: `light` / `dark` force the app's own mechanism (the `brain-ui-theme` key that
`theme.js` turns into `data-theme` before first paint) with the matching OS scheme;
`os-light` / `os-dark` store nothing and emulate only `prefers-color-scheme`.

usage: python scripts/ui_screens.py --origin http://127.0.0.1:8799 --out DIR
           [--widths 375 1024 1440 1920] [--themes light dark] [--surfaces home note ...]
           [--note-id PREFIX] [--query TEXT] [--height 1000]

Exit codes: 0 all shots taken; 1 a surface failed to prepare (the rest are still taken
and `metrics.json` still written); 2 bad arguments, a non-loopback origin, a refused port,
or a server that is not the demo sandbox.

The screenshots are local review artefacts written outside every repository; they are
never committed (gate 2's ruling).
"""

from __future__ import annotations

import argparse
import http.client
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

#: Gate 2's widths; gate 1 adds 320, 768, 1280 and 2560 (pass them with --widths).
DEFAULT_WIDTHS: tuple[int, ...] = (375, 1024, 1440, 1920)
THEMES: tuple[str, ...] = ("light", "dark", "os-light", "os-dark")
DEFAULT_THEMES: tuple[str, ...] = ("light", "dark")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
#: PRM-D1: the owner's `brain ui` (8765, master, real data) and the read-only integration
#: preview (8766, real data). Loopback alone cannot tell them from the demo sandbox.
REFUSED_PORTS = frozenset({8765, 8766})
HEALTH_TIMEOUT_S = 5
#: `/api/health` is a few hundred bytes; anything larger is not a brain ui.
HEALTH_MAX_BYTES = 64 * 1024
DEFAULT_HEIGHT = 1000
DEFAULT_QUERY = "project"
MIN_WIDTH = 200
MAX_WIDTH = 4000
#: Bounds a slow boot or fetch, not a broken one (which still fails, only later).
WAIT_MS = 20_000
#: Lets transitions and late layout (icons, truncation titles) settle before a shot.
SETTLE_MS = 500
THEME_KEY = "brain-ui-theme"

#: Same predicate as tests/ui_boot.py: boot() has drawn the tree and the facets.
BOOTED_JS = (
    "() => document.getElementById('tree').childElementCount > 0"
    " && document.getElementById('f-source').options.length > 1"
)

#: Horizontal overflow of the page and of every visible pane / scroll container.
MEASURE_JS = """() => {
  const over = (n) => Math.max(0, n.scrollWidth - n.clientWidth);
  const shown = (n) => n.getClientRects().length > 0;
  const panes = {};
  for (const sel of ['.topbar', '.rail', '.ledger', '#inspector', '#tab-ingest', '#tab-agent',
                     '.picker-popover:not([hidden])']) {
    const n = document.querySelector(sel);
    if (n && shown(n)) panes[sel] = over(n);
  }
  const scrollers = [];
  for (const n of document.querySelectorAll('body *')) {
    const ox = getComputedStyle(n).overflowX;
    if ((ox === 'auto' || ox === 'scroll') && shown(n) && over(n) > 0) {
      scrollers.push({node: n.id ? '#' + n.id : n.tagName.toLowerCase() + '.'
                        + [...n.classList].join('.'), overflow: over(n)});
    }
  }
  const root = document.scrollingElement;
  return {page: over(root), panes, scrollers,
          theme: document.documentElement.getAttribute('data-theme')};
}"""


class ScreensError(ValueError):
    """A bad argument: a non-loopback origin, an unknown theme or surface, a bad width."""


@dataclass(frozen=True)
class Config:
    """One run's parsed arguments."""

    origin: str
    out: Path
    widths: tuple[int, ...] = DEFAULT_WIDTHS
    themes: tuple[str, ...] = DEFAULT_THEMES
    surfaces: tuple[str, ...] = ()
    note_id: str | None = None
    query: str = DEFAULT_QUERY
    height: int = DEFAULT_HEIGHT


@dataclass
class ShotResult:
    """What one surface produced at one width and theme."""

    name: str
    metrics: dict[str, Any] = field(default_factory=dict)
    console_errors: list[str] = field(default_factory=list)
    error: str | None = None
    skipped: str | None = None


def check_loopback(origin: str) -> str:
    """Return `origin` without a trailing slash, or raise if it is not a loopback http URL."""
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https"):
        raise ScreensError(f"origin must be http(s), got {origin!r}")
    if parts.username is not None or parts.password is not None:
        raise ScreensError(f"origin must not carry credentials: {origin!r}")
    if parts.hostname not in LOOPBACK_HOSTS:
        raise ScreensError(
            f"origin host must be one of {sorted(LOOPBACK_HOSTS)}, got {parts.hostname!r}"
        )
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ScreensError(f"origin must be scheme://host:port only, got {origin!r}")
    try:
        port = parts.port
    except ValueError as exc:
        raise ScreensError(f"origin has an invalid port: {origin!r}") from exc
    if port in REFUSED_PORTS:
        raise ScreensError(
            f"refusing port {port}: it serves real data (8765 is the owner's brain ui, "
            "8766 the integration preview); start `brain ui` on the demo sandbox elsewhere"
        )
    return f"{parts.scheme}://{parts.netloc}"


class _NoRedirect(HTTPRedirectHandler):
    """Refuse every redirect: the answer must come from the server that is captured."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> None:
        fp.close()  # The opener never returns this response to the context manager.
        raise ScreensError(f"{req.full_url} redirected ({code}); refusing to follow")


def fetch_health(origin: str) -> Any:
    """GET `<origin>/api/health` (loopback, already checked) and return the parsed JSON.

    No redirect is followed, the body is capped, and anything that is not a small
    JSON answer from this origin is a ScreensError (exit 2), never a traceback.
    """
    opener = build_opener(_NoRedirect)
    try:
        with opener.open(Request(f"{origin}/api/health"), timeout=HEALTH_TIMEOUT_S) as response:
            body = response.read(HEALTH_MAX_BYTES + 1)
    except (URLError, OSError, http.client.HTTPException) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
        raise ScreensError(f"could not read {origin}/api/health: {exc}") from exc
    if len(body) > HEALTH_MAX_BYTES:
        raise ScreensError(f"{origin}/api/health answered more than {HEALTH_MAX_BYTES} bytes")
    try:
        return json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ScreensError(f"could not read {origin}/api/health: {exc}") from exc


def check_demo(origin: str, fetch: Callable[[str], Any] = fetch_health) -> None:
    """Raise unless the server reports the `brain demo` database (PRM-D1).

    `"demo": true` exactly: a missing key, a string, or any other value is refused, so
    a server too old to report the marker is treated as real data.
    """
    payload = fetch(origin)
    if not isinstance(payload, dict) or payload.get("demo") is not True:
        raise ScreensError(
            f"{origin} does not report the brain demo database (/api/health \"demo\" is "
            "not true); screenshots are taken from the demo sandbox only"
        )


def shot_name(surface: str, width: int, theme: str) -> str:
    """The PNG file name for one shot: `<surface>-<width>-<theme>.png`."""
    if surface not in SURFACES:
        raise ScreensError(f"unknown surface {surface!r}")
    if theme not in THEMES:
        raise ScreensError(f"unknown theme {theme!r}")
    return f"{surface}-{width}-{theme}.png"


def _width(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"width must be an integer, got {text!r}") from exc
    if not MIN_WIDTH <= value <= MAX_WIDTH:
        raise argparse.ArgumentTypeError(f"width must be {MIN_WIDTH}-{MAX_WIDTH}, got {value}")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--origin", required=True, help="loopback URL of a running brain ui")
    parser.add_argument("--out", required=True, type=Path, help="output directory")
    parser.add_argument("--widths", nargs="+", type=_width, default=list(DEFAULT_WIDTHS))
    parser.add_argument("--themes", nargs="+", choices=THEMES, default=list(DEFAULT_THEMES))
    parser.add_argument("--surfaces", nargs="+", choices=tuple(SURFACES), default=None,
                        help="default: every surface")
    parser.add_argument("--note-id", default=None,
                        help="note to open (default: the first recent note on home)")
    parser.add_argument("--query", default=DEFAULT_QUERY, help="search for the search surface")
    parser.add_argument("--height", type=_width, default=DEFAULT_HEIGHT)
    return parser


def parse_args(argv: Sequence[str]) -> Config:
    """Parse and validate `argv`; raise ScreensError (or exit 2 via argparse) on bad input."""
    ns = _parser().parse_args(list(argv))
    return Config(
        origin=check_loopback(ns.origin),
        out=ns.out,
        widths=tuple(dict.fromkeys(ns.widths)),
        themes=tuple(dict.fromkeys(ns.themes)),
        surfaces=tuple(dict.fromkeys(ns.surfaces or SURFACES)),
        note_id=ns.note_id,
        query=ns.query,
        height=ns.height,
    )


# --------------------------------------------------------------------- surfaces --

Page = Any  # playwright.sync_api.Page; kept untyped so the pure parts import without it.


@dataclass(frozen=True)
class RunContext:
    """What a surface needs besides the page: the origin, the note and the query."""

    origin: str
    note_id: str
    query: str


class SkipSurface(Exception):  # noqa: N818 - a control-flow signal, not an error
    """The surface does not exist at this width; the shot is recorded as skipped."""


def _boot(page: Page, url: str) -> None:
    page.goto(url)
    page.wait_for_function(BOOTED_JS, timeout=WAIT_MS)


def _home(page: Page, run: RunContext) -> None:
    _boot(page, f"{run.origin}/")
    page.wait_for_selector("#discovery .disc-panel", timeout=WAIT_MS)


def _note(page: Page, run: RunContext) -> None:
    _boot(page, f"{run.origin}/?id={quote(run.note_id)}")
    page.wait_for_selector("#inspector .note-body", timeout=WAIT_MS)


def _search(page: Page, run: RunContext) -> None:
    _boot(page, f"{run.origin}/?q={quote(run.query)}")
    page.wait_for_selector("#results > li", timeout=WAIT_MS)


def _picker(select_id: str) -> Callable[[Page, RunContext], None]:
    def prepare(page: Page, run: RunContext) -> None:
        _home(page, run)
        page.click(f"#{select_id}-picker")
        page.wait_for_selector(f"#{select_id}-picker[aria-expanded='true']", timeout=WAIT_MS)

    return prepare


def _tab(name: str) -> Callable[[Page, RunContext], None]:
    def prepare(page: Page, run: RunContext) -> None:
        _boot(page, f"{run.origin}/")
        page.click(f".tab[data-tab='{name}']")
        page.wait_for_selector(f"#tab-{name}:not([hidden])", timeout=WAIT_MS)

    return prepare


def _tag(page: Page, run: RunContext) -> None:
    _home(page, run)
    page.click("#discovery .disc-tag")
    page.wait_for_selector("#discovery .disc-back", timeout=WAIT_MS)


def _tree_drawer(page: Page, run: RunContext) -> None:
    _boot(page, f"{run.origin}/")
    if page.evaluate("() => matchMedia('(min-width: 1600px)').matches"):
        raise SkipSurface("no drawer at this width (the tree is a column)")
    page.click("#rail-toggle")
    page.wait_for_selector(".rail.is-open", timeout=WAIT_MS)


def _aside_drawer(page: Page, run: RunContext) -> None:
    _note(page, run)
    if page.evaluate("() => matchMedia('(min-width: 1280px)').matches"):
        raise SkipSurface("no drawer at this width (the note's rail is a column)")
    page.click("#aside-toggle")
    page.wait_for_selector(".note-aside.is-open", timeout=WAIT_MS)


def _rail_hidden(page: Page, run: RunContext) -> None:
    _note(page, run)
    if not page.evaluate("() => matchMedia('(min-width: 1280px)').matches"):
        raise SkipSurface("the note's rail is a drawer at this width")
    page.click("#aside-toggle")
    page.wait_for_function("() => document.body.dataset.aside === 'hidden'", timeout=WAIT_MS)


SURFACES: dict[str, Callable[[Page, RunContext], None]] = {
    "home": _home,
    "note": _note,
    "search": _search,
    "picker-source": _picker("f-source"),
    "picker-type": _picker("f-type"),
    "picker-tag": _picker("f-tag"),
    "tag": _tag,
    "ingest": _tab("ingest"),
    "agent": _tab("agent"),
    "tree-drawer": _tree_drawer,
    "aside-drawer": _aside_drawer,
    "rail-hidden": _rail_hidden,
}


# ---------------------------------------------------------------------- capture --


def _context_options(width: int, height: int, theme: str) -> dict[str, Any]:
    scheme = "dark" if theme.endswith("dark") else "light"
    return {"viewport": {"width": width, "height": height}, "color_scheme": scheme}


def _theme_script(theme: str) -> str:
    if theme in ("light", "dark"):
        return f"localStorage.setItem({THEME_KEY!r}, {theme!r})"
    return f"localStorage.removeItem({THEME_KEY!r})"


def _first_note_id(browser: Any, origin: str, height: int) -> str:
    context = browser.new_context(viewport={"width": 1440, "height": height})
    try:
        page = context.new_page()
        _home(page, RunContext(origin, "", ""))
        href = page.get_attribute("#discovery a.disc-row", "href")
    finally:
        context.close()
    if not href or "id=" not in href:
        raise ScreensError("no recent note on home to open; pass --note-id")
    return str(href).split("id=", 1)[1]


def _take(context: Any, surface: str, width: int, theme: str, run: RunContext,
          out: Path) -> ShotResult:
    result = ShotResult(shot_name(surface, width, theme))
    page = context.new_page()

    def on_console(msg: Any) -> None:
        if msg.type == "error":
            result.console_errors.append(msg.text)

    page.on("console", on_console)
    page.on("pageerror", lambda exc: result.console_errors.append(f"pageerror: {exc}"))
    try:
        SURFACES[surface](page, run)
        page.wait_for_timeout(SETTLE_MS)
        page.screenshot(path=str(out / result.name))
        result.metrics = page.evaluate(MEASURE_JS)
    except SkipSurface as skip:
        result.skipped = str(skip)
    except Exception as exc:  # noqa: BLE001 - record any playwright failure, keep going
        result.error = f"{type(exc).__name__}: {exc}".splitlines()[0]
    finally:
        page.close()
    return result


def capture(config: Config) -> list[ShotResult]:
    """Take every shot in `config` and return the results (playwright imported here).

    The demo check runs here too, so a caller that skips `main()` cannot skip it.
    """
    check_demo(config.origin)
    from playwright.sync_api import sync_playwright

    config.out.mkdir(parents=True, exist_ok=True)
    results: list[ShotResult] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            note_id = config.note_id or _first_note_id(browser, config.origin, config.height)
            run = RunContext(config.origin, note_id, config.query)
            for theme in config.themes:
                for width in config.widths:
                    context = browser.new_context(**_context_options(width, config.height, theme))
                    context.add_init_script(_theme_script(theme))
                    try:
                        for surface in config.surfaces:
                            results.append(_take(context, surface, width, theme, run, config.out))
                    finally:
                        context.close()
        finally:
            browser.close()
    return results


def metrics_document(results: Sequence[ShotResult]) -> dict[str, Any]:
    """The `metrics.json` body: one entry per shot, keyed by file name."""
    return {
        r.name: {"metrics": r.metrics, "console_errors": r.console_errors,
                 "error": r.error, "skipped": r.skipped}
        for r in results
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Run the capture; see the module docstring for the exit codes."""
    try:
        config = parse_args(sys.argv[1:] if argv is None else argv)
    except ScreensError as exc:
        print(f"ui_screens: {exc}", file=sys.stderr)
        return 2
    try:
        check_demo(config.origin)
        results = capture(config)
    except ScreensError as exc:
        print(f"ui_screens: {exc}", file=sys.stderr)
        return 2
    (config.out / "metrics.json").write_text(json.dumps(metrics_document(results), indent=2))
    failed = [r for r in results if r.error]
    taken = sum(1 for r in results if not r.error and not r.skipped)
    print(f"ui_screens: {taken} shots, {len(failed)} failed, "
          f"{sum(1 for r in results if r.skipped)} skipped -> {config.out}")
    for r in failed:
        print(f"  FAILED {r.name}: {r.error}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
