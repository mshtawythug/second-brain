"""PR-N, static half: the rail's card order and the keyboard-shortcut table.

* ``INSPECTOR_BLOCKS`` in ``js/dom.js`` is the rail order U2-12 rules — Graph
  view, Table of contents, Related, Linked from — and the browser suites'
  ``CANONICAL_BLOCKS`` (``tests/ui_graph_harness.py``) states the same order.
* The ⌘/Ctrl shortcuts the app binds (``js/keys.js``, ``js/palette.js``) never
  bind one key twice, and none is a key the browsers keep for themselves.

The browser halves are ``tests/test_ui_browser_layout.py`` and
``tests/test_ui_browser_shell.py``.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.ui_graph_harness import CANONICAL_BLOCKS

pytestmark = pytest.mark.nodb

JS = Path(__file__).resolve().parents[1] / "src" / "brain" / "ui" / "static" / "js"

#: U2-12's rail order, by block class.
RAIL_ORDER = ["local-graph", "marginalia", "related-rail", "backlinks-rail"]

#: ⌘/Ctrl keys Chrome, Firefox and Safari keep (new tab/window, close, quit,
#: reload, address bar, bookmark, find, history, downloads, open, view source,
#: zoom): a page cannot or must not take them.
BROWSER_RESERVED = set("tnwqrldfhjou") | {"+", "-", "=", "0"}

_BLOCKS = re.compile(r"const INSPECTOR_BLOCKS = \[([^\]]*)\]")
#: A modifier test and a key test on one line, in either polarity.
_MOD_KEY = re.compile(
    r"""(?:event\.metaKey\s*\|\|\s*event\.ctrlKey).*?event\.key\s*[!=]==\s*"((?:\\\\|[^"\\])+)\"""")


def inspector_blocks(source: str) -> list[str]:
    match = _BLOCKS.search(source)
    assert match, "dom.js no longer declares INSPECTOR_BLOCKS"
    return re.findall(r'"([^"]+)"', match.group(1))


def test_the_rail_order_is_graph_contents_related_linked_from() -> None:
    assert inspector_blocks((JS / "dom.js").read_text(encoding="utf-8")) == RAIL_ORDER
    assert CANONICAL_BLOCKS == RAIL_ORDER


def test_the_order_guard_sees_a_swap() -> None:
    swapped = 'const INSPECTOR_BLOCKS = ["marginalia", "local-graph", "related-rail", ' \
              '"backlinks-rail"];'
    assert inspector_blocks(swapped) != RAIL_ORDER


def shortcut_table(sources: dict[str, str]) -> list[tuple[str, str]]:
    """``(key, "file:line")`` for every ⌘/Ctrl binding in ``sources``."""
    table = []
    for name, text in sorted(sources.items()):
        for n, line in enumerate(text.split("\n"), start=1):
            for key in _MOD_KEY.findall(line):
                table.append((key.replace("\\\\", "\\").lower(), f"{name}:{n}"))
    return table


def clashes(table: list[tuple[str, str]]) -> list[str]:
    seen: dict[str, str] = {}
    out = []
    for key, where in table:
        if key in BROWSER_RESERVED:
            out.append(f"{where}: ⌘{key} is the browser's")
        if key in seen:
            out.append(f"{where}: ⌘{key} is already bound at {seen[key]}")
        seen.setdefault(key, where)
    return out


def _shipped() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(JS.glob("*.js"))}


def test_the_shortcut_table_has_no_clash() -> None:
    table = shortcut_table(_shipped())
    assert {key for key, _ in table} == {"k", "s", "e", "b", "\\", "p"}, table
    assert clashes(table) == []


def test_the_clash_guard_sees_a_second_binding_and_a_reserved_key() -> None:
    sources = _shipped()
    sources["x.js"] = ('if ((event.metaKey || event.ctrlKey) && event.key === "b") {}\n'
                       'if ((event.metaKey || event.ctrlKey) && event.key === "w") {}')
    found = clashes(shortcut_table(sources))
    assert len(found) == 2 and "already bound" in found[0] and "browser" in found[1], found
