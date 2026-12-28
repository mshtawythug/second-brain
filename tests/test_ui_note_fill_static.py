"""U2-34, static half: nothing in the note view is capped at a measure.

The owner (2026-12-24): "I want the document view to fill the whole window no matter
the screen size." ``.note-body``, ``.withheld`` and ``.lede`` each carried
``max-width: var(--measure)`` (48ch); this guard reads EVERY stylesheet in
``CSS_ORDER``, so moving a rule to another sheet (PR-N splits ``components.css``)
cannot hide a cap. The browser half, which measures the rendered widths at the eight
gate-1 widths, is ``tests/test_ui_browser_note_fill.py``.
"""
from __future__ import annotations

import re

import pytest

from tests.test_ui_static_behaviour import CSS, CSS_ORDER, _parse_css

pytestmark = pytest.mark.nodb

#: The note-view blocks that must fill the note column (spec U2-34, Design).
NOTE_VIEW_CLASSES = (
    "note-body", "note-head", "lede", "withheld", "frontmatter", "thread-filter",
)

#: The only ``max-width`` values that do not cap a block below its column.
_UNCAPPED = {"100%", "none"}

_NOTE_VIEW_SELECTOR = re.compile(
    r"\.(?:" + "|".join(re.escape(name) for name in NOTE_VIEW_CLASSES) + r")(?![\w-])"
)


def _note_view_caps(sheets: dict[str, str]) -> list[str]:
    """``sheet: selector { max-width: value }`` for every cap on a note-view block."""
    found: list[str] = []
    for name, css in sheets.items():
        for decl in _parse_css(name, css, 0):
            if (
                decl.prop == "max-width"
                and decl.value not in _UNCAPPED
                and _NOTE_VIEW_SELECTOR.search(decl.selector)
            ):
                found.append(f"{name}: {decl.selector} {{ max-width: {decl.value} }}")
    return found


def test_no_stylesheet_caps_a_note_view_block() -> None:
    """Every sheet in CSS_ORDER, every at-rule context, every listed class."""
    assert len(CSS) == len(CSS_ORDER)
    assert _note_view_caps(CSS) == []


@pytest.mark.parametrize(
    "rule",
    [
        # Today's three caps, as they stood before U2-34 (components.css:266 and
        # :430, reading.css:72).
        ".note-body { font-size: 1rem; max-width: var(--measure); }",
        ".withheld { color: red; max-width: var(--measure); }",
        ".lede { max-width: var(--measure); }",
        # Inside a media query, in a compound list, and on the three others.
        "@media (min-width: 1600px) { .rail, .note-head { max-width: 60ch; } }",
        ".inspector .frontmatter { max-width: 40rem; }",
        ".thread-filter { max-width: 30ch !important; }",
    ],
)
def test_the_guard_catches_a_cap(rule: str) -> None:
    """Shown a synthetic cap in any shape it can take, the guard names it."""
    assert len(_note_view_caps({"synthetic.css": rule})) == 1


@pytest.mark.parametrize(
    "rule",
    [
        ".note-body table { max-width: 100%; }",
        ".note-body img { max-width: none; }",
        ".turn-withheld { max-width: 20rem; }",
        ".lede-like { max-width: 20rem; }",
        "/* .note-body { max-width: 48ch } */ .x { color: red; }",
    ],
)
def test_the_guard_passes_what_is_not_a_cap(rule: str) -> None:
    """``100%``/``none``, look-alike class names and prose are not caps."""
    assert _note_view_caps({"synthetic.css": rule}) == []


def test_the_measure_stays_for_ingest_agent_and_the_discovery_caption() -> None:
    """U2-34 ruling: only the note view changes; --measure keeps its other users."""
    assert re.search(r"--measure:\s*48ch", CSS["tokens.css"])
    for sheet in ("ingest.css", "ask.css", "discovery.css"):
        assert "max-width: var(--measure)" in CSS[sheet], sheet


#: The blocks whose text must wrap inside the column (design review @ 3b55ddd4): a
#: long URL or path otherwise runs past the pane. ``.note-head`` carries it for the
#: title, the metadata and the lede, which inherit it. The folder breadcrumb is
#: in the header since PR-R (U2-11): one line, and a segment wider than the
#: header wraps inside itself (``.crumb-link``).
WRAPPING_BLOCKS = (".note-head", ".note-body", ".withheld", ".crumb-link",
                   # PR-N (U2-12): every card in the note's rail.
                   ".note-aside > .rail-card")


def _wrap_rules(sheets: dict[str, str]) -> set[str]:
    """The WRAPPING_BLOCKS selectors given ``overflow-wrap: anywhere`` at top level."""
    return {
        decl.selector
        for name, css in sheets.items()
        for decl in _parse_css(name, css, 0)
        if decl.prop == "overflow-wrap" and decl.value == "anywhere" and not decl.context
        and decl.selector in WRAPPING_BLOCKS
    }


def test_every_note_view_block_wraps_a_long_token() -> None:
    assert _wrap_rules(CSS) == set(WRAPPING_BLOCKS)


def test_the_wrap_guard_sees_a_missing_rule() -> None:
    sheets = {"synthetic.css": ".note-head, .note-body { overflow-wrap: anywhere; }"
              " @media (max-width: 1px) { .withheld { overflow-wrap: anywhere; } }"
              " .marginalia .breadcrumbs li { overflow-wrap: normal; }"}
    assert _wrap_rules(sheets) == {".note-head", ".note-body"}


# --------------------------------------- a table keeps whole words (N3b) --


def _table_wrap_values(sheets: dict[str, str]) -> list[str]:
    """Every top-level ``overflow-wrap`` declared on ``.note-body table``."""
    return [
        decl.value
        for name, css in sheets.items()
        for decl in _parse_css(name, css, 0)
        if decl.prop == "overflow-wrap" and not decl.context
        and decl.selector == ".note-body table"
    ]


def test_a_note_table_does_not_inherit_the_long_token_wrap() -> None:
    """``.note-body``'s ``overflow-wrap: anywhere`` would squeeze a table's cells to
    one character and split words mid-letter (design re-review @ b73c6624): the
    table declares ``normal`` and scrolls in its own box instead. The browser half
    is test_a_short_header_table_scrolls_in_its_box_with_whole_words."""
    assert _table_wrap_values(CSS) == ["normal"]


def test_the_table_guard_sees_the_declaration_removed() -> None:
    sheets = {name: css.replace("overflow-wrap: normal", "") for name, css in CSS.items()}
    assert _table_wrap_values(sheets) == []
    assert _table_wrap_values(
        {"x.css": ".note-body table { overflow-wrap: anywhere; }"}) == ["anywhere"]
