"""M5 (spec §0.3 gate 3, U2-08): ``js/picker_core.js``, the picker's pure logic, executed.

The decisions ``js/picker.js`` draws, run under node with no DOM:

* filtering: every word of the query, case-folded, against label and value;
* grouping: a pinned "clear" option (value ``""``), named sections in first
  appearance or ``sectionOrder`` order, counts sorted highest first, each
  section's ``minor`` options folded behind one "more" row until expanded, the
  fold dropped while a query searches every option;
* the keyboard state machine (APG combobox + listbox): what each key does closed
  and open, with and without the filter field;
* active-row movement over navigable rows only (no wrap), and type-ahead;
* the filter field's name from the picker's own name, never "Filter filter by …".

Synthetic options only.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.ui_node import run_harness

pytestmark = pytest.mark.nodb

_IMPORT = """
import {
  buildRows, filterOptions, filterPlaceholder, indexOfValue, isPrintable, keyAction,
  matches, moveActive, navigableIndices, typeahead,
} from "/static/js/picker_core.js";

const opt = (value, label, extra = {}) => ({ value, label, count: null, section: "",
  minor: false, disabled: false, ...extra });
const shape = (rows) => rows.map((r) => r.type === "option" ? r.option.value
  : r.type === "section" ? `#${r.label}` : `+${r.section}:${r.count}`);
"""

FILTERING = _IMPORT + """
const options = [opt("alpha-notes", "Alpha notes"), opt("beta", "Beta Report"),
                 opt("gamma", "Gamma")];
eq(filterOptions(options, "").map((o) => o.value), ["alpha-notes", "beta", "gamma"],
   "an empty query keeps every option");
eq(filterOptions(options, "  REPORT ").map((o) => o.value), ["beta"], "case-folded, trimmed");
eq(filterOptions(options, "notes alpha").map((o) => o.value), ["alpha-notes"],
   "every word must match, in any order");
eq(filterOptions(options, "alpha report"), [], "one matching word is not enough");
eq(filterOptions(options, "alpha-n").map((o) => o.value), ["alpha-notes"],
   "the value is searched too");
eq(filterOptions(options, "zzz"), [], "no match is an empty list");
eq(matches(opt("x", "X"), undefined), true, "no query matches");
finish();
"""

GROUPING = _IMPORT + """
const options = [
  opt("", "Tag"),
  opt("rare", "rare", { count: 1, minor: true }),
  opt("work", "work", { count: 4 }),
  opt("home", "home", { count: 9 }),
  opt("odd", "odd", { count: 1, minor: true }),
];
eq(shape(buildRows(options)), ["", "work", "home", "+:2"],
   "clear pinned first, minor options folded behind one more row, given order kept");
eq(shape(buildRows(options, { sort: "count" })), ["", "home", "work", "+:2"],
   "sort by count, highest first");
eq(shape(buildRows(options, { sort: "count", expanded: [""] })),
   ["", "home", "work", "odd", "rare"], "an expanded fold shows its options in place");
eq(shape(buildRows(options, { query: "r" })), ["", "rare", "work"],
   "a query searches minor options too and drops the fold; clear stays");
eq(shape(buildRows(options, { query: "nothing" })), [""],
   "no match leaves only the clear option");

const sectioned = [
  opt("a", "A", { section: "Later" }), opt("b", "B", { section: "First" }),
  opt("c", "C", { section: "Later", minor: true }), opt("d", "D"),
];
eq(shape(buildRows(sectioned)), ["#Later", "a", "+Later:1", "#First", "b", "d"],
   "named sections in first-appearance order; an unnamed one has no label row");
eq(shape(buildRows(sectioned, { sectionOrder: ["First", "Later"] })),
   ["#First", "b", "#Later", "a", "+Later:1", "d"], "sectionOrder ranks the named ones");
eq(shape(buildRows([opt("x", "x", { count: 2 }), opt("y", "y", { count: 2 })],
   { sort: "count" })), ["x", "y"], "count ties break by label");
eq(shape(buildRows(options, { sort: (p, q) => q.value.localeCompare(p.value) })),
   ["", "work", "home", "+:2"], "a sort function is used as given");
finish();
"""

MOVEMENT = _IMPORT + """
const rows = buildRows([
  opt("a", "Apple"), opt("b", "Banana", { disabled: true }), opt("c", "Cherry"),
  opt("d", "Avocado", { section: "More" }), opt("e", "Elder", { section: "More", minor: true }),
]);
eq(shape(rows), ["a", "b", "c", "#More", "d", "+More:1"], "fixture rows");
eq(navigableIndices(rows), [0, 2, 4, 5], "disabled options and section labels are skipped");
eq(moveActive(rows, -1, "next"), 0, "next from nothing: the first");
eq(moveActive(rows, -1, "prev"), 5, "prev from nothing: the last");
eq(moveActive(rows, 0, "next"), 2, "next skips the disabled option");
eq(moveActive(rows, 2, "next"), 4, "next skips the section label");
eq(moveActive(rows, 5, "next"), 5, "no wrap at the end");
eq(moveActive(rows, 0, "prev"), 0, "no wrap at the start");
eq(moveActive(rows, 4, "first"), 0, "Home");
eq(moveActive(rows, 0, "last"), 5, "End reaches the more row");
eq(moveActive([], -1, "next"), -1, "nothing to move to");
eq(indexOfValue(rows, "c"), 2, "indexOfValue finds the row");
eq(indexOfValue(rows, "zz"), -1, "indexOfValue: absent");

eq(typeahead(rows, "c", -1), 2, "type-ahead finds the initial");
eq(typeahead(rows, "a", 0), 4, "a repeated initial cycles to the next match");
eq(typeahead(rows, "a", 4), 0, "and wraps round");
eq(typeahead(rows, "av", 0), 4, "a word matches the prefix from the current row");
eq(typeahead(rows, "b", -1), -1, "a disabled option is never a type-ahead target");
eq(typeahead(rows, "s", -1), -1, "the more row is not a type-ahead target");
eq(typeahead(rows, "", 0), -1, "empty buffer: nothing");
finish();
"""

KEYS = _IMPORT + """
const closed = { open: false };
eq(["ArrowDown", "Enter", " ", "ArrowUp", "Home", "End", "x", "Tab", "Escape"]
   .map((k) => keyAction(k, closed)),
   ["open", "open", "open", "open-last", "open-first", "open-last", "open-type", null, null],
   "closed: open keys, type-ahead opens, Tab and Escape are not ours");
eq(keyAction("x", closed, { metaKey: true }), null, "a shortcut is never type-ahead");

const list = { open: true, filter: false };
eq(["ArrowDown", "ArrowUp", "Home", "End", "Enter", " ", "Escape", "Tab", "q", "ArrowLeft"]
   .map((k) => keyAction(k, list)),
   ["next", "prev", "first", "last", "choose", "choose", "close", "tab", "type", null],
   "open without a filter: listbox keys, Space chooses, letters type ahead");
eq(keyAction("ArrowUp", list, { altKey: true }), "choose", "Alt+Up chooses and closes");

const field = { open: true, filter: true, filterEmpty: true };
eq(["ArrowDown", "Home", "End", "Enter", " ", "q", "Escape", "Tab"]
   .map((k) => keyAction(k, field)),
   ["next", "first", "last", "choose", null, null, "close", "tab"],
   "open with an empty filter: Home/End move, letters and Space go into the field");
const typed = { open: true, filter: true, filterEmpty: false };
eq(["Home", "End", "ArrowDown"].map((k) => keyAction(k, typed)), [null, null, "next"],
   "with text in the filter, Home/End move the caret");
eq([isPrintable("a"), isPrintable(" "), isPrintable("Enter"), isPrintable("a", { ctrlKey: true })],
   [true, false, false, false], "printable keys");
finish();
"""

NAMING = _IMPORT + """
eq(filterPlaceholder("Filter by source"), "Filter source…",
   "an aria-label that already says 'Filter by' is not doubled");
eq(filterPlaceholder("filter tags"), "Filter tags…", "a bare 'filter' prefix, any case");
eq(filterPlaceholder("Type"), "Filter type…", "a plain label");
eq(filterPlaceholder("Search mode"), "Filter search mode…", "lower-cased");
eq(filterPlaceholder("  "), "Filter…", "no name");
eq(filterPlaceholder("Filtered view"), "Filter filtered view…", "only a whole word is a prefix");
finish();
"""


@pytest.mark.parametrize("harness", [FILTERING, GROUPING, MOVEMENT, KEYS, NAMING],
                         ids=["filtering", "grouping", "movement", "keys", "naming"])
def test_picker_core_behaves(tmp_path: Path, harness: str) -> None:
    result = run_harness(tmp_path, harness)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok"
