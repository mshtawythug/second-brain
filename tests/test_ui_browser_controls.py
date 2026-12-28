"""M5b + M6 (spec §0.3 gates 1, 3 and 5): no default-browser control is visible.

At every gate-1 width (320 … 2560) on the Notes (with a note holding a task
list open), Ingest (paste and inbox modes) and Agent surfaces:

* no ``select`` is visible (each is upgraded to the picker);
* no native date input is visible except one carrying its ``u2-native-ok``
  marker (a comment after it in markup, ``data-native-ok`` when built by JS: the
  two filter dates, ``js/filters.js``, until PR-P);
* every visible checkbox and radio is drawn by the app (computed ``appearance``
  is ``none``): the switches, the segmented radios, the radio cards and the
  task-list boxes;
* every visible button, field and text area carries token styles: no user-agent
  bevel (an ``outset``/``inset`` border) and no user-agent button face.

Plus the switches' semantics (``role="switch"``, still a working checkbox) and
the 44px label hit area on touch widths (gate 1). Synthetic data only; every API
call stubbed (``tests/ui_controls_support.py``).
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_controls_support import (  # noqa: F401
    TASK_NOTE_ID,
    browser_fixture,
    load,
    show_tab,
)
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

WIDTHS = (320, 375, 768, 1024, 1280, 1440, 1920, 2560)

#: Every visible native control the app did not draw, as "kind: description".
_OFFENDERS = r"""() => {
  const shown = (el) => el.checkVisibility() && el.getBoundingClientRect().width > 0;
  const name = (el) => `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}`
    + `${el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : ''}`
    + `[${el.type || ''}]`;
  const marked = (el) => {
    // A JS-built control carries the marker as data-native-ok (PR-N moved the
    // filter dates into js/filters.js); static markup as a comment after it.
    if (el.dataset.nativeOk === 'U2-09') return true;
    for (let n = el.nextSibling; n; n = n.nextSibling) {
      if (n.nodeType === Node.COMMENT_NODE) return /u2-native-ok:\s*U2-09/.test(n.data);
      if (n.nodeType === Node.TEXT_NODE && !n.data.trim()) continue;
      return false;
    }
    return false;
  };
  const UA_FACES = new Set(['rgb(239, 239, 239)', 'rgb(107, 107, 107)', 'buttonface']);
  const out = [];
  for (const el of document.querySelectorAll('select')) {
    if (shown(el)) out.push(`select: ${name(el)}`);
  }
  for (const el of document.querySelectorAll('input, button, textarea')) {
    if (!shown(el)) continue;
    const cs = getComputedStyle(el);
    const type = el.tagName === 'INPUT' ? el.type : '';
    if (['date', 'datetime-local', 'month', 'week'].includes(type)) {
      if (!marked(el)) out.push(`date: ${name(el)}`);
      continue;
    }
    if (type === 'checkbox' || type === 'radio') {
      if (cs.appearance !== 'none') out.push(`ua ${type}: ${name(el)}`);
      continue;
    }
    const bevel = ['Top', 'Right', 'Bottom', 'Left'].some(
      (side) => ['outset', 'inset'].includes(cs[`border${side}Style`]));
    if (bevel) out.push(`ua bevel: ${name(el)}`);
    if ((el.tagName === 'BUTTON' || type === 'submit') && UA_FACES.has(cs.backgroundColor)) {
      out.push(`ua face: ${name(el)}`);
    }
  }
  return out;
}"""


@pytest.fixture(scope="module", name="origin")
def origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


def _counted(page: Any, selector: str) -> int:
    return page.evaluate(
        "(s) => [...document.querySelectorAll(s)].filter((e) => e.checkVisibility()).length",
        selector)


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_no_default_browser_control_is_visible(browser: Any, origin: str, width: int,
                                               scheme: str) -> None:
    loaded = load(browser, origin, width=width, scheme=scheme, query=f"?id={TASK_NOTE_ID}")
    page = loaded.page
    try:
        page.wait_for_selector(".note-body .task-list-item-checkbox")
        seen: dict[str, list[str]] = {}
        seen["notes"] = page.evaluate(_OFFENDERS)
        # The sweep is not vacuous: the task boxes are on screen to be judged.
        assert _counted(page, ".note-body .task-list-item-checkbox") == 2
        show_tab(page, "ingest")
        seen["ingest"] = page.evaluate(_OFFENDERS)
        assert _counted(page, "#tab-ingest .ui-radio") >= 4
        assert _counted(page, "#tab-ingest .ui-switch") == 1
        assert _counted(page, "#ingest-content-type-picker") == 1
        page.click("label[for='ingest-mode-inbox']")
        page.wait_for_selector(".ingest-inbox-file .ui-radio")
        seen["ingest inbox"] = page.evaluate(_OFFENDERS)
        show_tab(page, "agent")
        seen["agent"] = page.evaluate(_OFFENDERS)
        assert _counted(page, "#agent-mode-picker") == 1
        assert {surface: found for surface, found in seen.items() if found} == {}
    finally:
        page.context.close()


def test_the_sweep_sees_a_native_control(browser: Any, origin: str) -> None:
    """Guard the guard: an unupgraded select, an unmarked date, a UA checkbox, a bevel."""
    loaded = load(browser, origin)
    page = loaded.page
    try:
        page.evaluate("""() => {
          const host = document.querySelector('.filters');
          const s = document.createElement('select'); s.id = 'bare-select';
          const d = document.createElement('input'); d.type = 'date'; d.id = 'bare-date';
          const c = document.createElement('input'); c.type = 'checkbox'; c.id = 'bare-box';
          const b = document.createElement('button'); b.id = 'bare-button'; b.textContent = 'x';
          host.append(s, d, c, b);
        }""")
        found = page.evaluate(_OFFENDERS)
        assert "select: select#bare-select[select-one]" in found
        assert "date: input#bare-date[date]" in found
        assert "ua checkbox: input#bare-box[checkbox]" in found
        assert any(f.startswith(("ua bevel: button#bare-button", "ua face: button#bare-button"))
                   for f in found), found
        assert not any("f-after" in f or "f-before" in f for f in found), (
            "the marked filter dates are allowed")
    finally:
        page.context.close()


#: The switch's background, unchecked then checked, as parsed RGBA. Any running
#: transition is finished before each read (a read at t=0 returns the old colour),
#: and each computed colour is painted on a 1x1 canvas and read back, so two
#: notations of one colour (oklch vs oklab) compare equal.
_SWITCH_INK = r"""() => {
  const b = document.querySelector('.show-ingested input');
  const ctx = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgba = (css) => {
    ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = css; ctx.fillRect(0, 0, 1, 1);
    return [...ctx.getImageData(0, 0, 1, 1).data];
  };
  const read = () => {
    b.getAnimations().forEach((a) => a.finish());
    return rgba(getComputedStyle(b).backgroundColor);
  };
  if (b.checked) b.click();
  const off = read(); b.click();
  const on = read(); b.click();
  return [off, on];
}"""


def test_setting_checkboxes_are_switches(browser: Any, origin: str) -> None:
    loaded = load(browser, origin)
    page = loaded.page
    try:
        # 1440: the vault tree, where the switch lives, is a drawer (U2-12). Wait
        # for its slide to end, so no click lands on a moving target.
        page.click("#rail-toggle")
        page.wait_for_function(
            "() => document.querySelector('.show-ingested').checkVisibility()"
            " && document.getElementById('vault-rail').getAnimations().length === 0")
        toggle = page.locator(".show-ingested input")
        assert toggle.get_attribute("role") == "switch"
        assert toggle.get_attribute("type") == "checkbox"
        before = toggle.is_checked()
        page.click(".show-ingested span")
        assert toggle.is_checked() is not before, "the label still toggles the switch"
        page.focus(".show-ingested input")
        page.keyboard.press("Space")
        assert toggle.is_checked() is before, "Space still toggles it"
        for selector in ("#ingest-no-enrich", "#agent-no-loop"):
            box = page.locator(selector)
            assert box.get_attribute("role") == "switch"
            assert "ui-switch" in (box.get_attribute("class") or "").split()
        # The pointer is still over the label from the click above, and the hover rule
        # repaints a checked switch: move it away so the resting colours are read.
        page.mouse.move(0, 0)
        off, on = page.evaluate(_SWITCH_INK)
        assert off != on, f"checked and unchecked are drawn differently: {off} vs {on}"
    finally:
        page.context.close()


@pytest.mark.parametrize("width", [375, 1024])
def test_switch_and_radio_labels_are_44px_on_touch_widths(browser: Any, origin: str,
                                                          width: int) -> None:
    loaded = load(browser, origin, width=width)
    page = loaded.page
    try:
        page.click("#rail-toggle")
        page.wait_for_function(
            "() => document.querySelector('.show-ingested').checkVisibility()")
        heights = {".show-ingested": page.locator(".show-ingested").bounding_box()["height"]}
        show_tab(page, "ingest")
        for selector in ("label[for='ingest-no-enrich']", "label[for='ingest-mode-paste']",
                         "#ingest-sensitivity .ingest-radio > label"):
            heights[selector] = page.locator(selector).first.bounding_box()["height"]
        show_tab(page, "agent")
        heights["label[for='agent-no-loop']"] = page.locator(
            "label[for='agent-no-loop']").bounding_box()["height"]
        assert {s: h for s, h in heights.items() if h < 44} == {}, heights
    finally:
        page.context.close()
