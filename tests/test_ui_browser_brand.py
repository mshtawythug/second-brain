"""U2-01 in a browser: the logo, the "Second Brain" wordmark, and the favicon.

Acceptance (spec U2-01): the logo and the wordmark show in light, forced-dark and
OS-dark, with exactly one logo image visible per theme; the brand's accessible name
is "Second Brain" at 1280 and 375 px (the wordmark is only VISUALLY hidden at
≤780); nothing scrolls sideways at 320; loading the page asks for no asset that
404s. The brand link's draft-safety routing is
``tests/test_ui_browser_brand_guard.py``.

The real ``index.html``, ``css/`` and ``js/`` off disk, every API call stubbed.
Synthetic data only.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

WORDMARK = "Second Brain"

_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": []},
    "/api/tree": {"count": 0, "name": "", "path": "", "empty_hint": "none",
                  "children": [], "notes": []},
    "/api/facets": {"sources": [{"value": "vault", "count": 1}],
                    "content_types": [], "tags": []},
}

#: (stored theme or None for "follow the OS", the OS scheme, the logo that shows).
THEMES = (
    ("light", "light", "light"),
    ("light", "dark", "light"),
    ("dark", "light", "dark"),
    (None, "dark", "dark"),
    (None, "light", "light"),
)


@pytest.fixture(scope="module", name="static_origin")
def _static_origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture(scope="module", name="browser")
def _browser_fixture() -> Iterator[Any]:
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


def _route_api(route: Any) -> None:
    path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
    body = _STUBS.get(path.split("?")[0])
    route.fulfill(status=200 if body is not None else 404,
                  body=json.dumps(body if body is not None else {}),
                  content_type="application/json")


def _is_stubbed_api_404(msg: Any) -> bool:
    """Chromium logs every 4xx fetch as a console error. The ``/api/`` stubs answer
    404 for routes this suite does not serve (links, graph, related), which is the
    stub's shape, not a defect on load; anything else is counted."""
    url = (msg.location or {}).get("url", "")
    return "Failed to load resource" in msg.text and "/api/" in url


def _load(
    browser: Any, origin: str, *, width: int = 1280, stored: str | None = None,
    scheme: str = "light", failed: list[str] | None = None,
) -> Any:
    context = browser.new_context(viewport={"width": width, "height": 800},
                                  color_scheme=scheme)
    if stored is not None:
        context.add_init_script(
            f"try {{ localStorage.setItem('brain-ui-theme', {json.dumps(stored)}); }}"
            " catch (e) {}"
        )
    page = context.new_page()
    if failed is not None:
        page.on("response", lambda r: failed.append(f"{r.status} {r.url}")
                if r.status >= 400 and "/api/" not in r.url else None)
        page.on("pageerror", lambda error: failed.append(f"pageerror: {error}"))
        page.on("console", lambda msg: failed.append(f"console: {msg.text}")
                if msg.type == "error" and not _is_stubbed_api_404(msg) else None)
    page.route("**/api/**", _route_api)
    page.goto(f"{origin}/static/index.html")
    wait_for_boot(page)
    return page


_VISIBLE_LOGOS = """() => [...document.querySelectorAll('.brand img')]
  .filter((img) => getComputedStyle(img).display !== 'none'
                   && img.getBoundingClientRect().width > 0)
  .map((img) => img.getAttribute('src'))"""


@pytest.mark.parametrize(("stored", "scheme", "shown"), THEMES)
def test_exactly_one_logo_shows_per_theme(
    browser: Any, static_origin: str, stored: str | None, scheme: str, shown: str
) -> None:
    """Light, forced dark, forced light on a dark OS, and the OS's own choice."""
    page = _load(browser, static_origin, stored=stored, scheme=scheme)
    try:
        assert page.evaluate(_VISIBLE_LOGOS) == [f"/static/brain-logo-{shown}.png"]
        assert page.locator(".brand .brand-word").is_visible()
        loaded = page.evaluate(
            "() => [...document.querySelectorAll('.brand img')]"
            ".every((img) => img.complete && img.naturalWidth > 0)"
        )
        assert loaded, "a logo image did not load"
    finally:
        page.context.close()


def test_the_theme_toggle_swaps_the_logo(browser: Any, static_origin: str) -> None:
    page = _load(browser, static_origin, stored="light")
    try:
        page.click("#theme-toggle")
        assert page.evaluate(_VISIBLE_LOGOS) == ["/static/brain-logo-dark.png"]
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [1280, 375])
def test_the_brand_is_a_home_link_named_second_brain(
    browser: Any, static_origin: str, width: int
) -> None:
    """The accessible name holds at both widths; at 375 the wordmark is clipped, not gone."""
    page = _load(browser, static_origin, width=width)
    try:
        link = page.get_by_role("link", name=WORDMARK, exact=True)
        assert link.count() == 1
        assert link.get_attribute("href") == "/"
        assert link.is_visible()
        word = page.evaluate(
            "() => document.querySelector('.brand-word').getBoundingClientRect().width"
        )
        if width <= 780:
            assert word <= 1, f"the wordmark is not visually hidden at {width}px"
        else:
            assert word > 20, f"the wordmark is not shown at {width}px"
    finally:
        page.context.close()


def test_no_horizontal_scroll_at_320(browser: Any, static_origin: str) -> None:
    page = _load(browser, static_origin, width=320)
    try:
        overflow = page.evaluate(
            "() => document.scrollingElement.scrollWidth"
            " - document.scrollingElement.clientWidth"
        )
        assert overflow <= 0
        right = page.evaluate(
            "() => document.querySelector('.brand').getBoundingClientRect().right"
        )
        assert right <= 320
    finally:
        page.context.close()


def test_loading_the_page_requests_no_missing_asset(
    browser: Any, static_origin: str
) -> None:
    """U2-01 acceptance 2: no asset 404s, no uncaught error and no console error on load."""
    failed: list[str] = []
    page = _load(browser, static_origin, failed=failed)
    try:
        page.wait_for_load_state("networkidle")
        assert failed == []
    finally:
        page.context.close()


def test_every_icon_link_in_the_head_resolves_to_an_image(
    browser: Any, static_origin: str
) -> None:
    """Headless Chromium may never fetch ``<link rel=icon>`` itself, so the test does.

    Each href is read from the LIVE page and resolved against its URL, then requested
    through the browser context's request API. Not a ``fetch()`` from the page: with
    request interception on, Chromium fails a page fetch of ``favicon.ico`` outright
    (measured), which says nothing about the server.
    """
    page = _load(browser, static_origin)
    try:
        hrefs = page.evaluate(
            """() => [...document.querySelectorAll(
                'link[rel~="icon"], link[rel="apple-touch-icon"]')]
                .map((link) => link.href)"""
        )
        assert len(hrefs) == 3, hrefs
        for href in hrefs:
            response = page.context.request.get(href)
            assert response.status == 200, href
            assert response.headers["content-type"].startswith("image/"), href
    finally:
        page.context.close()
