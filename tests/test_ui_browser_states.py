"""U2-20 theme toggle, U2-29 search focus ring and U2-32 reduced motion, in a browser.

* U2-20: with the OS dark or light and nothing stored, one click always flips the
  rendered theme; the toggle's icon is Lucide ``sun`` while dark is showing and
  ``moon`` while light is (it names the theme a click switches to), before and
  after the click; its ``aria-label`` names that action.
* U2-29: ``.search-box:focus-within`` shows the 2px accent ring.
* U2-29: a button and a switch inside a disabled ``<fieldset>`` (no attribute of
  their own) are drawn disabled, and the button takes no hover.
* PR-V follow-up: a disabled ``.accent-btn`` is not the enabled button at half
  strength. It drops the accent fill for the sunk ground, a muted label and a
  dashed edge at full opacity, in both themes. The edge clears 3:1 on both its
  grounds yet stays quieter than the enabled Cancel beside it.
* U2-32: with reduced motion emulated, a Related row and a discovery row change
  colour on hover with no transition (computed ``transition-duration`` 0s); with
  no preference they do transition, so the check is not vacuous.

The real ``index.html``, ``css/`` and ``js/`` off disk, every API call stubbed.
No Postgres, no Ollama. Synthetic data only.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

NOTE_ID = "n-states"
NOTE: dict[str, Any] = {
    "id": NOTE_ID, "title": "A Synthetic State Note", "tier": "vault",
    "content_type": "note", "draft": False, "tags": [], "source_kind": "manual",
    "vault_path": "synthetic/states.md", "ingested_at": None, "editable": True,
    "movable": True, "body": "x\n", "body_hash": "sha256:x", "html": "<p>Synthetic.</p>",
}
RELATED: dict[str, Any] = {
    "id": NOTE_ID,
    "related": [{"id": "n-other", "title": "Another Synthetic Note",
                 "vault_path": "synthetic/other.md", "source": "vault", "score": 0.5,
                 "snippet": "A synthetic snippet.", "snippet_truncated": False}],
}
_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": [],
                    "serve_confidential_bodies": True, "serve_confidential_titles": False},
    "/api/tree": {"count": 0, "name": "", "path": "", "empty_hint": "none",
                  "children": [], "notes": []},
    "/api/facets": {"sources": [{"value": "manual", "count": 1}],
                    "content_types": [], "tags": []},
    "/api/recent": {"documents": [{"id": "n-recent", "title": "A Synthetic Recent Note",
                                   "vault_path": "synthetic/recent.md",
                                   "source_kind": "manual", "content_type": "note",
                                   "date": "2026-03-04"}], "count": 1},
    "/api/tags": {"tags": [], "count": 0},
    f"/api/notes/{NOTE_ID}": NOTE,
    f"/api/notes/{NOTE_ID}/related": RELATED,
}

_RENDERED_DARK = "getComputedStyle(document.documentElement).colorScheme === 'dark'"
_TOGGLE = (
    "() => { const b = document.getElementById('theme-toggle');"
    " return [b.getAttribute('aria-label'),"
    " b.querySelector('svg[data-icon]').getAttribute('data-icon'),"
    " b.querySelector('svg[data-icon]').childElementCount]; }"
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


def _load(browser: Any, origin: str, *, scheme: str = "light",
          reduced_motion: str = "no-preference", query: str = "") -> Any:
    context = browser.new_context(viewport={"width": 1440, "height": 900},
                                  color_scheme=scheme, reduced_motion=reduced_motion)
    page = context.new_page()
    page.route("**/api/**", _route_api)
    page.goto(f"{origin}/static/index.html{query}")
    wait_for_boot(page)
    return page


# ------------------------------------------------------------------- U2-20 --


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_one_click_flips_the_rendered_theme_with_nothing_stored(
    browser: Any, static_origin: str, scheme: str
) -> None:
    page = _load(browser, static_origin, scheme=scheme)
    try:
        assert page.evaluate("localStorage.getItem('brain-ui-theme')") is None
        dark = page.evaluate(_RENDERED_DARK)
        assert dark is (scheme == "dark"), "the OS scheme did not render"
        for _ in range(2):
            page.click("#theme-toggle")
            flipped = page.evaluate(_RENDERED_DARK)
            assert flipped is not dark, f"a click under an OS-{scheme} scheme did not flip"
            dark = flipped
    finally:
        page.context.close()


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_the_icon_names_the_target_theme_and_the_label_the_action(
    browser: Any, static_origin: str, scheme: str
) -> None:
    page = _load(browser, static_origin, scheme=scheme)
    try:
        for _ in range(3):
            label, icon, children = page.evaluate(_TOGGLE)
            if page.evaluate(_RENDERED_DARK):
                assert (icon, label) == ("sun", "Switch to light theme")
            else:
                assert (icon, label) == ("moon", "Switch to dark theme")
            assert children > 0, "the toggle's icon was renamed but never drawn"
            page.click("#theme-toggle")
    finally:
        page.context.close()


def test_the_toggle_follows_an_os_change_while_nothing_is_stored(
    browser: Any, static_origin: str
) -> None:
    page = _load(browser, static_origin, scheme="light")
    try:
        page.emulate_media(color_scheme="dark")
        page.wait_for_function(
            "() => document.querySelector('#theme-toggle svg').getAttribute('data-icon')"
            " === 'sun'"
        )
        assert page.evaluate(_TOGGLE)[0] == "Switch to light theme"
    finally:
        page.context.close()


# ------------------------------------------------------------------- U2-29 --


def test_the_focused_search_box_shows_the_2px_accent_ring(
    browser: Any, static_origin: str
) -> None:
    page = _load(browser, static_origin)
    try:
        page.focus("#q")
        ring = page.evaluate(
            """() => {
                const box = getComputedStyle(document.querySelector('.search-box'));
                const probe = document.createElement('span');
                probe.style.color = 'var(--accent)';
                document.body.append(probe);
                const accent = getComputedStyle(probe).color;
                probe.remove();
                return [box.outlineStyle, box.outlineWidth, box.outlineColor === accent];
            }"""
        )
        assert ring == ["solid", "2px", True]
        page.locator("#q").blur()
        assert page.evaluate(
            "getComputedStyle(document.querySelector('.search-box')).outlineStyle"
        ) == "none", "the ring is not tied to focus"
    finally:
        page.context.close()


_DISABLED_LOOK = (
    "() => ['agent-submit', 'agent-no-loop'].map((id) => {"
    " const s = getComputedStyle(document.getElementById(id));"
    " return [id, s.opacity, s.cursor, s.backgroundColor]; })"
)

#: WCAG contrast of the disabled Create's edge and Cancel's edge against the
#: grounds they sit on, each colour resolved to sRGB through a canvas so a
#: color-mix() value is measured as painted.
_EDGE_CONTRAST = """() => {
  const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgb = (css) => { ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = '#000';
    ctx.fillStyle = css; ctx.fillRect(0, 0, 1, 1); return [...ctx.getImageData(0, 0, 1, 1).data]; };
  const lin = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const ratio = (a, b) => { const [x, y] = [lum(rgb(a)), lum(rgb(b))];
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const css = (id) => getComputedStyle(document.getElementById(id));
  const create = css('new-create'), cancel = css('new-cancel');
  const dialog = css('new-dialog').backgroundColor;
  return {
    disabled_on_own: ratio(create.borderTopColor, create.backgroundColor),
    disabled_on_dialog: ratio(create.borderTopColor, dialog),
    cancel_on_dialog: ratio(cancel.borderTopColor, dialog),
  };
}"""

#: A disabled accent button's paint, and the two tokens it must resolve to, read
#: off a probe so the test never hardcodes a colour.
_ACCENT_PAINT = (
    "(id) => { const s = getComputedStyle(document.getElementById(id));"
    " const probe = document.createElement('span');"
    " probe.style.background = 'var(--paper-sunk)'; probe.style.color = 'var(--ink-muted)';"
    " document.body.append(probe); const p = getComputedStyle(probe);"
    " const tokens = [p.backgroundColor, p.color]; probe.remove();"
    " return {opacity: s.opacity, cursor: s.cursor, ground: s.backgroundColor,"
    " label: s.color, border: s.borderTopStyle, borderColor: s.borderTopColor,"
    " sunk: tokens[0], muted: tokens[1]}; }"
)


def test_controls_in_a_disabled_fieldset_are_drawn_disabled_and_take_no_hover(
    browser: Any, static_origin: str
) -> None:
    page = _load(browser, static_origin)
    try:
        page.click(".tab[data-tab='agent']")
        page.wait_for_selector("#tab-agent:not([hidden])")
        page.evaluate("document.getElementById('agent-fieldset').disabled = false")
        enabled_ground = page.evaluate(_DISABLED_LOOK)[0][3]
        page.evaluate("document.getElementById('agent-fieldset').disabled = true")
        assert page.evaluate("document.getElementById('agent-submit').hasAttribute('disabled')") \
            is False, "the button must be disabled by its fieldset alone"
        resting = page.evaluate(_DISABLED_LOOK)[0]
        page.hover("#agent-submit", force=True)
        submit, switch = page.evaluate(_DISABLED_LOOK)
        assert submit[1:3] == ["1", "not-allowed"], submit
        assert submit[3] != enabled_ground, "a disabled accent button kept the accent fill"
        assert submit == resting, "a disabled button took the hover ground"
        assert switch[1:3] == ["0.5", "not-allowed"], switch
    finally:
        page.context.close()


# ------------------------------------------------------------------- U2-32 --

_ROWS = ("nav.related-rail a[data-note-id]", "#discovery .disc-row")


def _durations(page: Any) -> dict[str, str]:
    out = {}
    for selector in _ROWS:
        row = page.locator(selector).first
        row.wait_for()
        row.hover()
        out[selector] = row.evaluate("e => getComputedStyle(e).transitionDuration")
    return out


def test_reduced_motion_rows_change_colour_with_no_transition(
    browser: Any, static_origin: str
) -> None:
    page = _load(browser, static_origin, reduced_motion="reduce", query=f"?id={NOTE_ID}")
    try:
        durations = _durations(page)
        assert all(set(d.replace(" ", "").split(",")) == {"0s"} for d in durations.values()), (
            durations
        )
    finally:
        page.context.close()


def test_with_no_preference_the_same_rows_do_transition(
    browser: Any, static_origin: str
) -> None:
    """The control: without it, a row with no transition at all would pass above."""
    page = _load(browser, static_origin, query=f"?id={NOTE_ID}")
    try:
        durations = _durations(page)
        assert all(set(d.replace(" ", "").split(",")) != {"0s"} for d in durations.values()), (
            durations
        )
    finally:
        page.context.close()


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_a_disabled_accent_button_drops_the_fill_rather_than_fading(
    browser: Any, static_origin: str, scheme: str
) -> None:
    """Create in the new-note dialog, disabled until a title is typed."""
    page = _load(browser, static_origin, scheme=scheme)
    try:
        page.evaluate("document.getElementById('new-dialog').showModal()")
        assert page.locator("#new-create").is_disabled()
        paint = page.evaluate(_ACCENT_PAINT, "new-create")
        assert paint["opacity"] == "1", paint
        assert paint["cursor"] == "not-allowed", paint
        assert paint["ground"] == paint["sunk"], paint
        assert paint["label"] == paint["muted"], paint
        assert paint["border"] == "dashed", paint
        edges = page.evaluate(_EDGE_CONTRAST)
        # Non-text contrast (WCAG 1.4.11): the edge clears 3:1 on both grounds it
        # touches, the button's own and the dialog's.
        assert edges["disabled_on_own"] >= 3.0, edges
        assert edges["disabled_on_dialog"] >= 3.0, edges
        # ...and stays quieter than Cancel's, the enabled neighbour (design review):
        # in dark the old --ink-muted edge was the brightest in the row.
        assert edges["disabled_on_dialog"] < edges["cancel_on_dialog"], edges

        page.fill("#new-title", "A synthetic title")
        enabled = page.evaluate(_ACCENT_PAINT, "new-create")
        assert enabled["ground"] != paint["ground"], "the enabled button lost its fill"
        assert enabled["border"] == "solid", enabled
    finally:
        page.context.close()
