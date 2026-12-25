"""The Source, Type and Tag pickers are each searchable (owner request, 2026-12-24).

The owner: every filter picker narrows as you type, Tags above all, since it holds
far too many values to scroll. So the filter field is always there on these three,
whatever the list length (it is not the generic picker's "long list" rule), with a
placeholder naming what it filters and an empty state when nothing matches. The
markup declares it (``data-filter-noun`` on each ``<select>``), so the rule moves
with the markup when PR-N moves the filter row, and a later ``upgradeSelect``
configuration cannot switch it off.

Stubbed facets shaped like the ``brain demo`` corpus's (a handful of sources, a
couple of types, a long tag list); synthetic values only.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_controls_support import Loaded, browser_fixture, load  # noqa: F401
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

#: (select id, noun, a query, the options it must leave, an option it must drop).
CASES = (
    ("f-source", "sources", "kri", ["krisp"], "manual"),
    ("f-type", "types", "trans", ["transcript"], "note"),
    ("f-tag", "tags", "ech", ["synthetic-echo"], "synthetic-alpha"),
)


@pytest.fixture(scope="module", name="origin")
def origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture(name="loaded")
def loaded_fixture(browser: Any, origin: str) -> Iterator[Loaded]:
    loaded = load(browser, origin)
    try:
        yield loaded
    finally:
        loaded.page.context.close()


def _open(page: Any, select_id: str) -> Any:
    picker = page.locator(f"#{select_id} + .picker")
    picker.locator(".picker-trigger").click()
    return picker


def _visible_options(picker: Any) -> list[str]:
    texts: list[str] = picker.locator('[role="option"]:visible').all_inner_texts()
    return [" ".join(text.split()) for text in texts]


@pytest.mark.parametrize(("select_id", "noun", "query", "kept", "dropped"), CASES)
def test_typing_narrows_each_filter_picker(
    loaded: Loaded, select_id: str, noun: str, query: str, kept: list[str], dropped: str
) -> None:
    page = loaded.page
    picker = _open(page, select_id)
    field = picker.locator(".picker-filter")
    assert field.is_visible(), f"{select_id}: no filter field to type into"
    assert field.get_attribute("placeholder") == f"Filter {noun}…"
    assert any(dropped in text for text in _visible_options(picker))
    field.press_sequentially(query)
    shown = _visible_options(picker)
    for want in kept:
        assert any(want in text for text in shown), (select_id, shown)
    assert not any(dropped in text for text in shown), (select_id, shown)


#: The reset row each picker keeps while searching (its empty-value option).
RESET = {"f-source": "Source", "f-type": "Type", "f-tag": "Tag"}


@pytest.mark.parametrize(("select_id", "noun"), [(c[0], c[1]) for c in CASES])
def test_a_query_with_no_match_says_so(loaded: Loaded, select_id: str, noun: str) -> None:
    page = loaded.page
    picker = _open(page, select_id)
    picker.locator(".picker-filter").press_sequentially("zzqx")
    # Only the reset row is left, and it does not count as a match.
    assert _visible_options(picker) == [RESET[select_id]]
    empty = picker.locator(".picker-empty")
    assert empty.is_visible()
    assert empty.inner_text().strip() == f"No {noun} match"


@pytest.mark.parametrize(("select_id", "query", "value"), [
    ("f-source", "kri", "krisp"), ("f-source", "k", "krisp"),
    ("f-type", "trans", "transcript"),
    ("f-tag", "ech", "synthetic-echo")])
def test_typing_then_enter_chooses_the_first_match(
    loaded: Loaded, select_id: str, query: str, value: str
) -> None:
    # Design review HIGH: Enter chose the pinned reset row, so it cleared the filter.
    # One key ("k") is the opening keystroke alone; more keys are the field's input.
    page = loaded.page
    page.focus(f"#{select_id}-picker")
    page.keyboard.type(query)
    page.keyboard.press("Enter")
    assert page.input_value(f"#{select_id}") == value


def test_the_placeholder_is_not_cut_off_on_a_phone(browser: Any, origin: str) -> None:
    # Design review: at 375 "Filter sources…" was clipped. The field must fill the
    # popover, and leave at least one character of room past its placeholder.
    loaded = load(browser, origin, width=375, height=812)
    try:
        page = loaded.page
        for select_id, *_ in CASES:
            picker = _open(page, select_id)
            room, need, spare, fills = page.evaluate(
                """(field) => {
                     const style = getComputedStyle(field);
                     const pop = field.parentElement;
                     const popStyle = getComputedStyle(pop);
                     const ctx = document.createElement("canvas").getContext("2d");
                     ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
                     const edge = (s, a, b) => parseFloat(s[a]) + parseFloat(s[b]);
                     const inner = pop.getBoundingClientRect().width
                       - edge(popStyle, "paddingLeft", "paddingRight")
                       - edge(popStyle, "borderLeftWidth", "borderRightWidth");
                     const box = field.getBoundingClientRect().width;
                     return [box - edge(style, "paddingLeft", "paddingRight")
                               - edge(style, "borderLeftWidth", "borderRightWidth"),
                             ctx.measureText(field.placeholder).width,
                             ctx.measureText("M").width,
                             Math.abs(box - inner) <= 1]; }""",
                picker.locator(".picker-filter").element_handle())
            assert fills, f"{select_id}: the filter field does not fill its popover"
            assert room >= need + spare, (
                f"{select_id}: placeholder needs {need:.0f}px + {spare:.0f}, field has {room:.0f}")
            page.keyboard.press("Escape")
    finally:
        loaded.page.context.close()


def test_a_later_configuration_cannot_turn_the_filter_off(loaded: Loaded) -> None:
    page = loaded.page
    page.evaluate(
        "async () => { const m = await import('/static/js/picker.js');"
        " m.upgradeSelect(document.getElementById('f-source'), {filter: false}); }"
    )
    picker = _open(page, "f-source")
    assert picker.locator(".picker-filter").is_visible()
