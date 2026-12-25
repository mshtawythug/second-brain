"""Gate 3 semantic colour and U2-23 contrast, measured in a real browser.

Spec §0.3 gate 3 and U2-23: every node/icon colour (``--tier-*``, ``--graph-*``,
``--source-1..8``, ``--source-other``) and the control-border colour
``--rule-strong`` clear 3:1 against ``--paper`` and ``--paper-raised``; each flag
text ink (``--flag-draft-ink``, ``--flag-ok-ink``, ``--flag-danger-ink``) clears
4.5:1 against ``--paper``, ``--paper-raised`` and ``--paper-sunk``. Both themes,
and all three theme scopes that carry them (forced light, forced dark, the OS
dark scheme with nothing stored).

The colours are resolved the ``tests/test_ui_browser.py`` way
(``test_quiet_text_meets_AA_against_its_own_background``): the browser resolves
each custom property, and a 1x1 canvas turns any CSS colour syntax (oklch here)
into sRGB bytes, so the ratio is computed from what is painted, not from a
parse of the token text.

The real ``index.html`` and ``css/`` off disk, every API call stubbed. No
Postgres, no Ollama. Synthetic data only.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

#: Non-text colours: 3:1 against these grounds (WCAG 1.4.11).
NON_TEXT_TOKENS = (
    "--tier-vault", "--tier-ingested",
    "--graph-edge", "--graph-edge-derived", "--graph-dim",
    *(f"--source-{n}" for n in range(1, 9)), "--source-other",
    "--rule-strong",
)
NON_TEXT_GROUNDS = ("--paper", "--paper-raised")

#: Flag text inks: 4.5:1 against every ground flag text sits on (WCAG 1.4.3).
INK_TOKENS = ("--flag-draft-ink", "--flag-ok-ink", "--flag-danger-ink")
INK_GROUNDS = ("--paper", "--paper-raised", "--paper-sunk")

#: (scope id, OS colour scheme, the stored theme or None to follow the OS).
SCOPES = (
    ("forced-light", "dark", "light"),
    ("forced-dark", "light", "dark"),
    ("os-dark", "dark", None),
    ("os-light", "light", None),
)

_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": []},
    "/api/tree": {"count": 0, "name": "", "path": "", "empty_hint": "none",
                  "children": [], "notes": []},
    "/api/facets": {"sources": [{"value": "vault", "count": 1}],
                    "content_types": [], "tags": []},
}

#: ``{token: {ground: ratio}}`` for every token/ground pair asked for.
_RATIOS_JS = """([tokens, grounds]) => {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d', {willReadFrequently: true});
    const root = getComputedStyle(document.documentElement);
    const rgb = (name) => {
        const value = root.getPropertyValue(name).trim();
        if (!value) return null;
        ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = '#000'; ctx.fillStyle = value;
        ctx.fillRect(0, 0, 1, 1);
        return Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3);
    };
    const lum = ([r, g, b]) => {
        const f = v => {
            v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
        };
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    const out = {};
    for (const token of tokens) {
        out[token] = {};
        const fg = rgb(token);
        for (const ground of grounds) {
            const bg = rgb(ground);
            if (fg === null || bg === null) { out[token][ground] = null; continue; }
            const [a, b] = [lum(fg), lum(bg)];
            out[token][ground] = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        }
    }
    return out;
}"""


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


def _ratios(browser: Any, origin: str, scheme: str, stored: str | None,
            tokens: tuple[str, ...], grounds: tuple[str, ...]) -> dict[str, Any]:
    context = browser.new_context(viewport={"width": 1280, "height": 800},
                                  color_scheme=scheme)
    try:
        if stored is not None:
            context.add_init_script(
                f"try {{ localStorage.setItem('brain-ui-theme', {json.dumps(stored)}); }}"
                " catch (e) {}"
            )
        page = context.new_page()
        page.route("**/api/**", _route_api)
        page.goto(f"{origin}/static/index.html")
        wait_for_boot(page)
        expected_dark = stored == "dark" or (stored is None and scheme == "dark")
        assert page.evaluate(
            "getComputedStyle(document.documentElement).colorScheme"
        ) == ("dark" if expected_dark else "light"), "the scope under test did not apply"
        return dict(page.evaluate(_RATIOS_JS, [list(tokens), list(grounds)]))
    finally:
        context.close()


def _failures(ratios: dict[str, Any], floor: float) -> list[str]:
    bad = []
    for token, by_ground in ratios.items():
        for ground, ratio in by_ground.items():
            if ratio is None:
                bad.append(f"{token} or {ground} is not defined in this scope")
            elif ratio < floor:
                bad.append(f"{token} on {ground} is {ratio:.2f}:1, under {floor}:1")
    return bad


@pytest.mark.parametrize(("scope", "scheme", "stored"), SCOPES, ids=[s[0] for s in SCOPES])
def test_every_node_icon_and_control_border_colour_clears_3_to_1(
    browser: Any, static_origin: str, scope: str, scheme: str, stored: str | None
) -> None:
    ratios = _ratios(browser, static_origin, scheme, stored, NON_TEXT_TOKENS,
                     NON_TEXT_GROUNDS)
    assert set(ratios) == set(NON_TEXT_TOKENS)
    assert not _failures(ratios, 3.0), f"{scope}: {_failures(ratios, 3.0)}"


@pytest.mark.parametrize(("scope", "scheme", "stored"), SCOPES, ids=[s[0] for s in SCOPES])
def test_every_flag_text_ink_clears_4_5_to_1_on_every_paper(
    browser: Any, static_origin: str, scope: str, scheme: str, stored: str | None
) -> None:
    ratios = _ratios(browser, static_origin, scheme, stored, INK_TOKENS, INK_GROUNDS)
    assert set(ratios) == set(INK_TOKENS)
    assert not _failures(ratios, 4.5), f"{scope}: {_failures(ratios, 4.5)}"


def test_the_dividers_quiet_rule_is_not_the_control_border(
    browser: Any, static_origin: str
) -> None:
    """U2-23's ruling: dividers stay quiet. ``--rule`` is under 3:1 on purpose,
    so a check that passed it would not be measuring anything (the control)."""
    ratios = _ratios(browser, static_origin, "light", "light", ("--rule",),
                     NON_TEXT_GROUNDS)
    assert _failures(ratios, 3.0), "--rule now clears 3:1; this oracle cannot tell them apart"
