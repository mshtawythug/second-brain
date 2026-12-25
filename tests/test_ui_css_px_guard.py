"""Spec §0.3 gate 3, spacing: no ad-hoc ``px`` in new CSS (M11).

"Spacing from ``--s-1 … --s-7`` only; no ad-hoc px except hairlines and icon
sizes. A guard test greps new CSS for ``px`` values outside an allowlist
(``1px``, icon sizes, media queries)."

WHAT COUNTS AS ALLOWED, recorded as rulings:

* **Hairlines:** ``1px`` (and ``-1px``) anywhere.
* **Strokes:** a border, outline, box-shadow, stroke or text-decoration value of
  at most 3px: the 2px accent focus ring and its offsets, the 2-3px flag stripes.
  A stroke is a line weight, not spacing.
* **Icon sizes:** 12, 14, 16, 20 or 24px on a width/height property.
* **Media queries:** a breakpoint is an at-rule prelude, never a declaration
  value, so the parser never hands one to this check.
* Custom properties (the token definitions in ``tokens.css``) are not scanned:
  the tokens are where a value is supposed to live.

WHAT "NEW" MEANS. Every other px declaration that shipped before this guard is
frozen in :data:`FROZEN` by ``(sheet, selector, property, value)``. Anything not
allowed and not frozen fails, so a new rule cannot add ad-hoc px; and a frozen
entry that no longer matches the CSS fails too, so the list can only shrink (fix
or delete a frozen rule and its entry goes with it). Editing a frozen value is a
visible edit to this file.
"""
from __future__ import annotations

import re

import pytest

from tests.test_ui_static_behaviour import CSS, _Decl, _parse_css

pytestmark = pytest.mark.nodb

_PX = re.compile(r"(?<![\w.#-])(-?\d*\.?\d+)px\b")
_STROKE_PROPS = ("border", "outline", "box-shadow", "stroke", "text-decoration",
                 "text-underline-offset")
_SIZE_PROPS = frozenset({"width", "height", "min-width", "min-height", "max-width",
                         "max-height", "inline-size", "block-size"})
_ICON_SIZES = frozenset({12.0, 14.0, 16.0, 20.0, 24.0})
_MAX_STROKE = 3.0

#: The ad-hoc px that shipped before this guard. Shrink only.
FROZEN = frozenset({
    ("components.css", ".tree-label", "padding", "2px var(--s-4)"),
    ("components.css", ".filters select", "padding", "2px var(--s-1)"),
    ("components.css", ".filters input", "padding", "2px var(--s-1)"),
    ("components.css", ".result-snippet", "margin-top", "2px"),
    ("components.css", ".frontmatter", "gap", "2px"),
    ("components.css", ".modal", "box-shadow", "0 12px 40px oklch(0% 0 0 / 0.28)"),
    ("palette.css", ".palette", "box-shadow", "0 12px 40px oklch(0% 0 0 / 0.28)"),
    ("graph.css", ".local-graph .node text", "font-size", "13.5px"),
    ("related.css", ".related-rail .related-snippet", "padding",
     "0 var(--s-2) var(--s-1) calc(var(--s-2) + 2px)"),
})

def _allowed(decl: _Decl, px: float) -> bool:
    if abs(px) <= 1.0:
        return True
    if decl.prop.startswith(_STROKE_PROPS) and abs(px) <= _MAX_STROKE:
        return True
    return decl.prop in _SIZE_PROPS and px in _ICON_SIZES


def px_failures(sheets: dict[str, str], frozen: frozenset[tuple[str, str, str, str]]
                ) -> list[str]:
    """Not-allowed px declarations outside ``frozen``, and stale ``frozen`` entries."""
    seen: set[tuple[str, str, str, str]] = set()
    bad = []
    for name, text in sheets.items():
        for d in _parse_css(name, text, 0):
            values = [float(v) for v in _PX.findall(d.value)]
            if all(_allowed(d, v) for v in values):
                continue
            key = (d.sheet, d.selector, d.prop, d.value)
            if key in frozen:
                seen.add(key)
                continue
            bad.append(f"{d.sheet} {d.selector} {{ {d.prop}: {d.value} }}: use a --s-* token")
    bad.extend(f"stale frozen entry (no longer in the CSS): {key}"
               for key in sorted(frozen - seen))
    return bad


def test_no_new_css_uses_ad_hoc_px() -> None:
    assert px_failures(CSS, FROZEN) == []


def test_a_new_px_spacing_value_fails() -> None:
    sheets = dict(CSS)
    sheets["components.css"] += "\n.new-thing { margin: 5px var(--s-2); }\n"
    assert px_failures(sheets, FROZEN) == [
        "components.css .new-thing { margin: 5px var(--s-2) }: use a --s-* token"
    ]


def test_hairlines_strokes_icon_sizes_and_media_queries_pass() -> None:
    sample = {"sample.css": (
        ".a { border: 1px solid var(--rule-strong); padding: 1px; }\n"
        ".b:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }\n"
        ".c { border-left: 3px solid var(--flag-draft); }\n"
        ".d { width: 16px; height: 16px; }\n"
        "@media (max-width: 780px) { .e { gap: var(--s-2); } }\n"
    )}
    assert px_failures(sample, frozenset()) == []


def test_a_wide_stroke_and_a_non_icon_size_fail() -> None:
    sample = {"sample.css": ".a { border: 4px solid red; }\n.b { width: 300px; }\n"}
    assert len(px_failures(sample, frozenset())) == 2


def test_a_stale_frozen_entry_fails() -> None:
    sheets = dict(CSS)
    sheets["components.css"] = sheets["components.css"].replace(
        "margin-top: 2px;", "margin-top: var(--s-1);", 1
    )
    assert px_failures(sheets, FROZEN) == [
        "stale frozen entry (no longer in the CSS): "
        "('components.css', '.result-snippet', 'margin-top', '2px')"
    ]
