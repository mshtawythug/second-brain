"""``js/fallback_copy.js``: the one home of the text-only fallback wording (U2-24).

The Notes ledger (``ledger_status.js``) and the Agent turn (``ask_view.js``) word
a ``fallback_code`` from the tables here, through one lookup. Executed under node
for the lookup; read as source to prove neither surface keeps its own copy.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from brain.ui.app import static_dir
from tests.ui_node import run_harness

pytestmark = pytest.mark.nodb

HARNESS = """
import { ASK_FALLBACK, SEARCH_FALLBACK, fallbackCopy } from "/static/js/fallback_copy.js";
import { fallbackNotice } from "/static/js/ledger_status.js";

for (const [name, table] of [["search", SEARCH_FALLBACK], ["ask", ASK_FALLBACK]]) {
  eq(Object.keys(table).sort(), ["permanent", "transient"], `${name}: two codes`);
  eq(Object.isFrozen(table), true, `${name}: frozen`);
  eq(fallbackCopy(table, "transient"), table.transient, `${name}: transient`);
  eq(fallbackCopy(table, "permanent"), table.permanent, `${name}: permanent`);
  for (const odd of ["toString", "__proto__", "constructor", null, undefined, "<b>x</b>"]) {
    eq(fallbackCopy(table, odd), table.transient, `${name}: ${String(odd)} reads as transient`);
  }
  for (const text of Object.values(table)) {
    eq(/Error|fallback_|fts_only/.test(text), false, `${name}: no internals in ${text}`);
  }
}
eq(ASK_FALLBACK.permanent.includes("`brain doctor`"), true, "the ask copy marks the command");
eq(fallbackNotice("permanent"), SEARCH_FALLBACK.permanent, "the ledger reads it");
eq(fallbackNotice("transient"), SEARCH_FALLBACK.transient, "both codes");

finish();
"""


def test_the_lookup_and_both_tables_behave(tmp_path: Path) -> None:
    result = run_harness(tmp_path, HARNESS)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok"


#: Phrases RESERVED for ``fallback_copy.js``: any other JS file holding one, a
#: comment included, fails the guard below. Word other features (and comments
#: about this one) without them, or narrow the guard if a real need arises.
_COPY_MARKERS = ("keyword matches", "meaning-based")


def test_no_other_module_keeps_its_own_fallback_copy() -> None:
    js = static_dir() / "js"
    owners = sorted(
        path.name for path in js.glob("*.js")
        if any(marker in path.read_text(encoding="utf-8") for marker in _COPY_MARKERS)
    )
    assert owners == ["fallback_copy.js"]


@pytest.mark.parametrize(("module", "table"), [
    ("ledger_status.js", "SEARCH_FALLBACK"), ("ask_view.js", "ASK_FALLBACK"),
])
def test_both_surfaces_word_the_code_through_the_shared_lookup(module: str, table: str) -> None:
    source = (static_dir() / "js" / module).read_text(encoding="utf-8")
    assert re.search(
        r'^import \{[^}]*\b' + table + r'\b[^}]*\bfallbackCopy\b[^}]*\} from '
        r'"/static/js/fallback_copy\.js";$', source, re.MULTILINE), module
    assert f"fallbackCopy({table}, " in source, module
