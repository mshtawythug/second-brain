"""U2-12 / U2-06: the layout shell's grid, the note's rail and its cards, and overflow.

Spec §0.3 gate 1, measured in a real browser:

* the columns showing at each of the eight gate-1 widths, left to right, each
  touching the next and inside the viewport: tree | ledger | note | rail at
  >=1600, ledger | note | rail at 1280-1599, ledger | note at 781-1279, one view
  at <=780 — and each column's width inside its token's bounds;
* at 1280, 1440, 1920 and 2560 the rail shows all four cards — Graph view, Table
  of contents, Related, Linked from — with the rail's top in the first viewport
  and the page itself not scrolling (the rail scrolls on its own);
* no horizontal overflow at any gate-1 width, on every tab, in both themes;
* every rail card's heading has one computed style, and a card's border is the
  ``--rule`` colour (U2-06, U2-23's divider check).

The real ``index.html``, ``css/`` and ``js/`` off disk, every API call stubbed
(``tests/ui_layout_support.py``). Synthetic data only.
"""
from __future__ import annotations

from typing import Any

import pytest

from tests.ui_layout_support import (
    GATE_1_WIDTHS,
    HEIGHT,
    RAIL_CARDS,
    READ_ONLY_HEALTH,
    Knobs,
    _browser_fixture,  # noqa: F401 — registers `browser`
    _origin_fixture,  # noqa: F401 — registers `origin`
    boot,
    open_root,
    rem,
    settle,
    shown_panes,
)

pytestmark = pytest.mark.browser

#: The columns gate 1 shows at each width, left to right, with a note open.
EXPECTED_COLUMNS = {
    320: ["inspector"], 375: ["inspector"], 768: ["inspector"],
    1024: ["ledger-pane", "inspector"],
    1280: ["ledger-pane", "inspector", "note-aside"],
    1440: ["ledger-pane", "inspector", "note-aside"],
    1920: ["vault-rail", "ledger-pane", "inspector", "note-aside"],
    2560: ["vault-rail", "ledger-pane", "inspector", "note-aside"],
}

#: Gate 1's column widths, in rem, as (min, max).
WIDTH_BOUNDS_REM = {
    "vault-rail": (15, 20), "ledger-pane": (21, 28),
}

ABOVE_THE_FOLD_WIDTHS = (1280, 1440, 1920, 2560)


@pytest.mark.parametrize("width", GATE_1_WIDTHS)
def test_the_columns_at_each_gate_1_width(browser: Any, origin: str, width: int) -> None:
    page = boot(browser, origin, width)
    try:
        open_root(page)
        panes = shown_panes(page)
        assert [p[0] for p in panes] == EXPECTED_COLUMNS[width], (width, panes)
        # Left to right, each touching the next, the last at the viewport's edge.
        for (_, _, right, _), (name, left, _, _) in zip(panes, panes[1:], strict=False):
            assert abs(left - right) <= 1, f"{width}px: a gap or overlap before {name}"
        assert panes[0][1] <= 1 and abs(panes[-1][2] - width) <= 1, (width, panes)
        r = rem(page)
        for name, _, _, measured in panes:
            if name in WIDTH_BOUNDS_REM:
                low, high = WIDTH_BOUNDS_REM[name]
                assert low * r - 1 <= measured <= high * r + 1, (width, name, measured)
            if name == "note-aside":
                expected = (20 if width >= 1600 else 18) * r
                assert abs(measured - expected) <= 1, (width, name, measured)
    finally:
        page.context.close()


@pytest.mark.parametrize("width", ABOVE_THE_FOLD_WIDTHS)
def test_the_rail_shows_all_four_cards_above_the_fold(
    browser: Any, origin: str, width: int,
) -> None:
    """U2-12 acceptance 1: beside the body, the rail's top in the first viewport."""
    page = boot(browser, origin, width)
    try:
        open_root(page)
        got = page.evaluate("""() => {
          const rail = document.getElementById('note-aside');
          const body = document.querySelector('#inspector .note-body').getBoundingClientRect();
          const cards = [...rail.children].map((c) => [c.classList[0],
            c.querySelector(':scope > h2')?.textContent, c.getBoundingClientRect().top]);
          const root = document.scrollingElement;
          const r = rail.getBoundingClientRect();
          return {cards, railTop: r.top, railLeft: r.left, bodyRight: body.right,
                  pageScroll: root.scrollHeight - root.clientHeight,
                  railOverflow: getComputedStyle(rail).overflowY};
        }""")
        assert [(c[0], c[1]) for c in got["cards"]] == list(RAIL_CARDS), got
        assert 0 <= got["railTop"] < HEIGHT, got
        assert got["cards"][0][2] < HEIGHT, got
        assert got["railLeft"] >= got["bodyRight"] - 1, "the rail is not beside the body"
        assert got["pageScroll"] <= 0, "the page scrolls; only the panes may"
        assert got["railOverflow"] == "auto", got
    finally:
        page.context.close()


def test_the_rail_keeps_its_place_while_the_note_scrolls(browser: Any, origin: str) -> None:
    """The rail is its own scroll box: scrolling the note does not move it."""
    page = boot(browser, origin, 1440, height=400)
    try:
        open_root(page)
        page.evaluate("""() => { const b = document.querySelector('#inspector .note-body');
          const p = document.createElement('p'); p.textContent = 'x '.repeat(4000);
          b.appendChild(p); }""")
        before = page.evaluate(
            "() => document.getElementById('note-aside').getBoundingClientRect().top")
        page.evaluate("() => { document.getElementById('inspector').scrollTop = 1e6; }")
        settle(page)
        after = page.evaluate(
            "() => document.getElementById('note-aside').getBoundingClientRect().top")
        assert page.evaluate("() => document.getElementById('inspector').scrollTop") > 0
        assert after == before
        assert page.evaluate(
            "() => getComputedStyle(document.getElementById('note-aside'))"
            ".overscrollBehaviorY") == "contain"
    finally:
        page.context.close()


#: Every element that would scroll sideways: the page and each pane.
_OVERFLOW_JS = """() => {
  const root = document.scrollingElement;
  const out = {page: root.scrollWidth - root.clientWidth};
  for (const sel of ['.rail', '.ledger', '#inspector', '#note-aside', '.topbar',
                     '#tab-ingest', '#tab-agent']) {
    const el = document.querySelector(sel);
    if (el && el.checkVisibility()) out[sel] = el.scrollWidth - el.clientWidth;
  }
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v > 0));
}"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", GATE_1_WIDTHS)
def test_nothing_scrolls_sideways_on_any_tab(
    browser: Any, origin: str, width: int, scheme: str,
) -> None:
    """U2-12 acceptance 3: no horizontal overflow, every tab, both themes."""
    page = boot(browser, origin, width, scheme=scheme)
    try:
        open_root(page)
        seen = {"notes": page.evaluate(_OVERFLOW_JS)}
        for tab in ("ingest", "agent"):
            page.click(f'.tab[data-tab="{tab}"]')
            page.wait_for_selector(f"#tab-{tab}:not([hidden])")
            settle(page)
            seen[tab] = page.evaluate(_OVERFLOW_JS)
        assert {tab: found for tab, found in seen.items() if found} == {}, (width, scheme)
    finally:
        page.context.close()


def test_the_overflow_sweep_sees_a_pane_that_scrolls_sideways(
    browser: Any, origin: str,
) -> None:
    """Guard the guard: an unbreakable row in the rail and in the ledger is reported."""
    page = boot(browser, origin, 1440)
    try:
        open_root(page)
        page.evaluate("""() => {
          for (const sel of ['#note-aside > .rail-card', '.ledger']) {
            const wide = document.createElement('div');
            wide.style.cssText = 'width: 3000px; height: 1px';
            document.querySelector(sel).appendChild(wide);
          }
        }""")
        found = page.evaluate(_OVERFLOW_JS)
        assert "#note-aside" in found and ".ledger" in found, found
    finally:
        page.context.close()


#: Each rail card's heading text and the computed properties of its style.
_HEADINGS_JS = """() => [...document.querySelectorAll('#note-aside > .rail-card > h2')]
  .map((h) => { const cs = getComputedStyle(h);
    return [h.textContent, [cs.fontFamily, cs.fontSize, cs.fontWeight, cs.letterSpacing,
            cs.textTransform, cs.color, cs.lineHeight, cs.marginBottom]]; })"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_rail_card_heading_has_one_style(browser: Any, origin: str, scheme: str) -> None:
    """U2-06: one heading style for every card; the TOC's says "Table of contents"."""
    page = boot(browser, origin, 1440, scheme=scheme)
    try:
        open_root(page)
        headings = page.evaluate(_HEADINGS_JS)
        assert [h[0] for h in headings] == [heading for _, heading in RAIL_CARDS]
        styles = {tuple(h[1]) for h in headings}
        assert len(styles) == 1, f"the card headings differ: {headings}"
    finally:
        page.context.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_rail_card_border_is_the_rule_colour(browser: Any, origin: str, scheme: str) -> None:
    """U2-23's divider check on the cards: a hairline in ``--rule``, every side."""
    page = boot(browser, origin, 1440, scheme=scheme)
    try:
        open_root(page)
        got = page.evaluate("""() => {
          const probe = document.createElement('div');
          probe.style.color = 'var(--rule)';
          document.body.appendChild(probe);
          const rule = getComputedStyle(probe).color;
          probe.remove();
          return [rule, [...document.querySelectorAll('#note-aside > .rail-card')].map((c) => {
            const cs = getComputedStyle(c);
            return [cs.borderTopColor, cs.borderRightColor, cs.borderBottomColor,
                    cs.borderLeftColor, cs.borderTopWidth];
          })];
        }""")
        rule, cards = got
        assert len(cards) == len(RAIL_CARDS)
        for card in cards:
            assert card[:4] == [rule] * 4 and card[4] == "1px", (rule, card)
    finally:
        page.context.close()


# ------------------------------------------------- the top bar (U2-21/22) --

#: Every child of the bar (and of its right group) inside the bar; the bar not
#: scrolling; the page below starting at or under its bottom edge.
_BAR_JS = """() => {
  const bar = document.querySelector('.topbar');
  const b = bar.getBoundingClientRect();
  const kids = [...bar.children, ...document.querySelector('.topbar-right').children]
    .filter((el) => el.checkVisibility());
  const outside = kids.filter((el) => el.getBoundingClientRect().bottom > b.bottom + 0.5)
    .map((el) => el.id || el.className);
  const below = ['.shell', '.ledger', '#inspector'].map((s) => document.querySelector(s))
    .filter((el) => el.checkVisibility())
    .filter((el) => el.getBoundingClientRect().top < b.bottom - 0.5)
    .map((el) => el.id || el.className);
  return {overflow: bar.scrollHeight - bar.clientHeight, outside, below,
          height: b.height, rem: parseFloat(getComputedStyle(document.documentElement).fontSize),
          pageScroll: document.scrollingElement.scrollHeight - innerHeight};
}"""


@pytest.mark.parametrize("watcher", ["unknown", "running"])
@pytest.mark.parametrize("width", [320, 375])
def test_the_narrow_top_bar_never_covers_the_page(
    browser: Any, origin: str, width: int, watcher: str,
) -> None:
    """Read-only (the badge shows) at 320 and 375: whatever the watcher says, the
    bar holds every row it needs, and the page starts below it. "unknown" is the
    widest watcher line; "running" leaves the line empty."""
    routes = {"GET /api/watcher": {"state": "running"}} if watcher == "running" else {}
    page = boot(browser, origin, width, knobs=Knobs(health=READ_ONLY_HEALTH, routes=routes))
    try:
        page.wait_for_selector("#mode-badge:not([hidden])")
        open_root(page)
        got = page.evaluate(_BAR_JS)
        assert got["overflow"] <= 0.5, got
        assert got["outside"] == [], got
        assert got["below"] == [], got
        # The shell subtracts the bar's REAL height: no page-level scroll.
        assert got["pageScroll"] <= 0.5, got
        if watcher == "running":  # nothing extra to show: exactly the two rows
            assert got["height"] <= 6.25 * got["rem"] + 0.5, got
        # A drawer opens below the bar, not under it.
        page.click("#aside-toggle")
        settle(page)
        top = page.evaluate("() => document.getElementById('note-aside')"
                            ".getBoundingClientRect().top")
        bar_bottom = page.evaluate("() => document.querySelector('.topbar')"
                                   ".getBoundingClientRect().bottom")
        assert top >= bar_bottom - 0.5, (top, bar_bottom)
    finally:
        page.context.close()


@pytest.mark.parametrize(("width", "touch"), [(375, False), (768, False), (1024, False),
                                              (1280, True)])
def test_the_44px_toggles_sit_inside_the_bar_with_air(
    browser: Any, origin: str, width: int, touch: bool,
) -> None:
    """The 44px icon buttons do not touch the window's top or the bar's rule."""
    page = boot(browser, origin, width, has_touch=touch)
    try:
        got = page.evaluate("""() => {
          const b = document.querySelector('.topbar').getBoundingClientRect();
          return [...document.querySelectorAll('.topbar .icon-btn')]
            .filter((el) => el.checkVisibility())
            .map((el) => { const r = el.getBoundingClientRect();
              return [el.id, r.top - b.top, b.bottom - r.bottom]; });
        }""")
        assert got, "no icon button measured"
        assert [g for g in got if g[1] < 4 or g[2] < 4] == [], got
    finally:
        page.context.close()


# ------------------------------------------------ no note, no rail (U2-12) --


@pytest.mark.parametrize("width", [1280, 1920])
def test_with_no_note_open_the_rail_takes_no_column(
    browser: Any, origin: str, width: int,
) -> None:
    page = boot(browser, origin, width)
    try:
        settle(page)
        assert [p[0] for p in shown_panes(page)][-1] == "inspector", shown_panes(page)
        right = page.evaluate(
            "() => document.getElementById('inspector').getBoundingClientRect().right")
        assert abs(right - width) <= 1, f"the note column stops at {right}, not {width}"
        assert page.is_disabled("#aside-toggle"), "a rail toggle with nothing to show"
        border = "() => getComputedStyle(document.getElementById('aside-toggle')).borderColor"
        idle = page.evaluate(border)

        open_root(page)
        assert [p[0] for p in shown_panes(page)][-1] == "note-aside", shown_panes(page)
        assert page.is_enabled("#aside-toggle")
        # The pressed look belongs to a live toggle, not to a disabled one.
        assert page.evaluate(border) != idle, "the disabled toggle still looked pressed"
    finally:
        page.context.close()
