"""U2-04: ``js/dates.js`` ``formatDay`` — one date formatter for the whole app, executed.

The tree's format (``Dec 9``), plus the year when it is not the current year
(``Dec 9, 2025``). Accepts a date-only string or a full ISO timestamp with an
offset (the discovery payload carried one until PR-M's server half), and reads
the calendar day off the STRING: handing ``2026-03-01`` to ``new Date()`` would
parse it as UTC midnight and show Feb 28 to anyone west of Greenwich.
Invalid input formats to the empty string. Run under node, no DOM.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.ui_node import run_harness

pytestmark = pytest.mark.nodb

HARNESS = """
import { formatDay, dayIso, formatMonth } from "/static/js/dates.js";

const NOW = new Date(2026, 11, 24, 12, 0, 0);  // local 2026-12-24

eq(formatDay("2026-12-09", NOW), "Dec 9", "same year: month and day only");
eq(formatDay("2025-12-09", NOW), "Dec 9, 2025", "another year carries the year");
eq(formatDay("2027-01-02", NOW), "Jan 2, 2027", "a future year carries the year");
eq(formatDay("2026-03-01", NOW), "Mar 1", "no UTC shift onto the previous month");
eq(formatDay("2026-03-09T14:05:33.123456+00:00", NOW), "Mar 9",
   "a full timestamp with an offset shows its day only");
eq(formatDay("2026-03-09T23:30:00-08:00", NOW), "Mar 9",
   "the day is the one written, never re-zoned");
eq(formatDay("2024-02-29", NOW), "Feb 29, 2024", "a leap day is valid");

for (const bad of [null, undefined, "", "yesterday", "2026-13-01", "2026-00-10",
                   "2026-02-30", "2025-02-29", "26-01-01", 20260101, {}]) {
  eq(formatDay(bad, NOW), "", `invalid ${JSON.stringify(bad)} -> empty`);
}

eq(dayIso("2026-03-09T14:05:33+00:00"), "2026-03-09", "dayIso: the calendar day");
eq(dayIso("2026-02-30"), "", "dayIso: invalid -> empty");
eq(formatMonth("2025-07"), "Jul 2025", "formatMonth: Mon YYYY");
eq(formatMonth("2025-13"), "", "formatMonth: invalid -> empty");

/* The default `now` is the real clock: a date in the current year has no year. */
const today = new Date();
const iso = `${today.getFullYear()}-01-15`;
eq(formatDay(iso), "Jan 15", "default now is the current year");

finish();
"""


def test_format_day_behaves(tmp_path: Path) -> None:
    result = run_harness(tmp_path, HARNESS)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok"
