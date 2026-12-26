"""U2-09: ``js/date_range.js``'s pure half, executed under node.

The Date filter is a designed range picker with no native date input. What it
DECIDES is exported and run here with no DOM: typed-field parsing and range
validation (valid, invalid, reversed, leap day), the presets, the button's
label, the month grid and the APG grid keys (arrows by day, PageUp/PageDown by
month, Home/End to the week's ends), and how two picks make a range.
Synthetic dates only.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.ui_node import run_harness

pytestmark = pytest.mark.nodb

_IMPORT = """
import {
  PRESETS, addDays, addMonths, gridMove, isDay, monthWeeks, parseTyped, pick, rangeLabel,
  rangeShort,
  today, validateRange,
} from "/static/js/date_range.js";
"""

PARSING = _IMPORT + """
eq(parseTyped("2026-03-04"), { ok: true, value: "2026-03-04", error: "" }, "a valid day");
eq(parseTyped("  2026-03-04 "), { ok: true, value: "2026-03-04", error: "" }, "trimmed");
eq(parseTyped(""), { ok: true, value: "", error: "" }, "blank is no bound");
eq(parseTyped("2026-3-4").ok, false, "not zero-padded");
eq(parseTyped("03/04/2026").error, "Use the form YYYY-MM-DD.", "the wrong form says so");
eq(parseTyped("2026-02-30").ok, false, "not a real day");
eq(parseTyped("2026-13-01").ok, false, "no month 13");
eq(parseTyped("2024-02-29").ok, true, "a leap day");
eq(parseTyped("2023-02-29").ok, false, "not a leap year");
eq(parseTyped("1900-02-29").ok, false, "a century is not a leap year");
eq(parseTyped("2000-02-29").ok, true, "a 400th year is");
eq(isDay(null), false, "null is not a day");

eq(validateRange("2026-03-01", "2026-03-09"),
   { ok: true, after: "2026-03-01", before: "2026-03-09", error: "" }, "a valid range");
eq(validateRange("2026-03-09", "2026-03-01").error, "From is after To.", "reversed");
eq(validateRange("2026-03-09", "2026-03-09").ok, true, "one day is a range");
eq(validateRange("", "2026-03-01"), { ok: true, after: "", before: "2026-03-01", error: "" },
   "an open start");
eq(validateRange("2026-02-30", "").error.startsWith("From:"), true, "an invalid From names it");
eq(validateRange("", "nope").error.startsWith("To:"), true, "an invalid To names it");
finish();
"""

ARITHMETIC = _IMPORT + """
eq(addDays("2026-03-01", -1), "2026-02-28", "back over a month end");
eq(addDays("2024-02-28", 1), "2024-02-29", "into a leap day");
eq(addDays("2026-12-31", 1), "2027-01-01", "over a year end");
eq(addMonths("2026-01-31", 1), "2026-02-28", "clamped to the shorter month");
eq(addMonths("2024-01-31", 1), "2024-02-29", "clamped to a leap February");
eq(addMonths("2026-03-15", -12), "2025-03-15", "a year back");
eq(today(new Date(2026, 2, 4, 23, 30)), "2026-03-04", "today is the local calendar day");

const t = "2026-03-15";
eq(PRESETS.map((p) => p.label),
   ["Past week", "Past month", "Past 3 months", "Past year", "Any time"], "presets in order");
eq(PRESETS.map((p) => p.range(t)), [
  { after: "2026-03-08", before: "" }, { after: "2026-02-15", before: "" },
  { after: "2025-12-15", before: "" }, { after: "2025-03-15", before: "" },
  { after: "", before: "" }], "each preset's range");

const now = new Date(2026, 5, 1);
eq(rangeLabel("", "", now), "Date", "nothing set");
eq(rangeLabel("2026-11-01", "", now), "Since Nov 1", "an open end");
eq(rangeLabel("", "2026-12-09", now), "Until Dec 9", "an open start");
eq(rangeLabel("2026-11-01", "2026-12-09", now), "Nov 1 – Dec 9", "both");
eq(rangeLabel("2025-11-01", "", now), "Since Nov 1, 2025", "another year names it");
eq(rangeLabel("garbage", "", now), "Date", "an invalid value is not shown");
eq(rangeShort("", "", now), "Date", "short: nothing set");
eq(rangeShort("2026-11-01", "", now), "Nov 1–", "short: an open end");
eq(rangeShort("", "2026-12-09", now), "–Dec 9", "short: an open start");
eq(rangeShort("2026-11-01", "2026-12-09", now), "Nov 1–Dec 9", "short: both");
eq(rangeShort("garbage", "x", now), "Date", "short: invalid values are not shown");
finish();
"""

GRID = _IMPORT + """
const weeks = monthWeeks("2026-02-10");
eq(weeks.length, 4, "February 2026 starts on a Sunday: four full weeks");
eq(weeks[0][0], "2026-02-01", "Sunday first");
eq(weeks.every((w) => w.length === 7), true, "seven columns");
const march = monthWeeks("2026-03-01");
eq(march[0][0], "2026-03-01", "March 1 2026 is a Sunday");
eq(march.flat().filter(Boolean).length, 31, "every day once");
const april = monthWeeks("2026-04-01");
eq(april[0].slice(0, 3), [null, null, null], "padding before April 1 (a Wednesday)");

const d = "2026-03-11"; // a Wednesday
eq(gridMove(d, "ArrowLeft"), "2026-03-10", "left a day");
eq(gridMove(d, "ArrowRight"), "2026-03-12", "right a day");
eq(gridMove(d, "ArrowUp"), "2026-03-04", "up a week");
eq(gridMove(d, "ArrowDown"), "2026-03-18", "down a week");
eq(gridMove(d, "PageUp"), "2026-02-11", "back a month");
eq(gridMove(d, "PageDown"), "2026-04-11", "on a month");
eq(gridMove(d, "Home"), "2026-03-08", "to Sunday");
eq(gridMove(d, "End"), "2026-03-14", "to Saturday");
eq(gridMove(d, "a"), null, "any other key: no move");

eq(pick({ after: "", before: "" }, "2026-03-04"), { after: "2026-03-04", before: "" },
   "the first pick sets From");
eq(pick({ after: "2026-03-04", before: "" }, "2026-03-09"),
   { after: "2026-03-04", before: "2026-03-09" }, "the second sets To");
eq(pick({ after: "2026-03-04", before: "" }, "2026-03-01"),
   { after: "2026-03-01", before: "2026-03-04" }, "an earlier second pick swaps");
eq(pick({ after: "2026-03-04", before: "2026-03-09" }, "2026-03-20"),
   { after: "2026-03-20", before: "" }, "a pick after a full range starts again");
finish();
"""


@pytest.mark.parametrize("harness", [PARSING, ARITHMETIC, GRID], ids=["parse", "arith", "grid"])
def test_date_range_core(tmp_path: Path, harness: str) -> None:
    result = run_harness(tmp_path, harness)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok"
