"""U2-05(d) / U2-10: ``static/display_name.js`` — display-only title and folder names, executed.

Strips a trailing ``?query``; strips a known document extension; and when the
title has no spaces, contains ``-`` or ``_`` and equals the path's file stem,
reads the slug as words, unless it is all digits and separators (a date such
as ``2026-12-09`` keeps its hyphens). Stored titles are never rewritten (U2-18), so this is
pure and DOM-free, kept outside ``js/`` like ``tree_nav.js`` and run under node.

``folderLabel`` drops one leading ``_`` from a folder name (the tree's rows and the
breadcrumb); ``folderPathLabel`` names a whole path that way (the folder view's heading),
so every surface names a folder alike.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.ui_node import run_harness

pytestmark = pytest.mark.nodb

HARNESS = """
import { displayTitle, folderLabel, folderPathLabel } from "/static/display_name.js";

eq(displayTitle("10300?size=medium", "x/10300.md"), "10300", "a trailing ?query goes");
eq(displayTitle("Kickoff (1).docx", "inbox/kickoff.md"), "Kickoff (1)", "extension goes");
for (const ext of [".md", ".txt", ".pdf", ".docx", ".doc", ".pptx", ".xlsx", ".csv",
                   ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic"]) {
  eq(displayTitle(`Synthetic Report${ext}`, null), "Synthetic Report", `strips ${ext}`);
}
eq(displayTitle("Synthetic Report.PDF", null), "Synthetic Report", "case-insensitive");
eq(displayTitle("archive.tar.gz", null), "archive.tar.gz", "an unknown extension stays");
eq(displayTitle("Version 1.2", null), "Version 1.2", "a dot that is no extension stays");
eq(displayTitle("photo.jpg?w=300", null), "photo", "query then extension");

eq(displayTitle("q3-planning-notes", "projects/q3-planning-notes.md"), "q3 planning notes",
   "a slug equal to its file stem reads as words");
eq(displayTitle("team_sync_notes", "team_sync_notes.md"), "team sync notes",
   "underscores too");
eq(displayTitle("q3-planning-notes.md", "projects/q3-planning-notes.md"),
   "q3 planning notes", "extension first, then the slug rule");
eq(displayTitle("q3-planning-notes", "projects/other.md"), "q3-planning-notes",
   "a slug that is NOT the file stem stays as written");
eq(displayTitle("q3-planning-notes", null), "q3-planning-notes", "no path, no slug rule");
eq(displayTitle("2026-12-09", "daily/2026/2026-12-09.md"), "2026-12-09",
   "an ISO-date stem is a date, not a slug: its hyphens stay");
eq(displayTitle("2026_12_09", "daily/2026_12_09.md"), "2026_12_09",
   "any digits-and-separators stem stays");
eq(displayTitle("2026-12-09-brief", "daily/2026/2026-12-09-brief.md"), "2026 12 09 brief",
   "a stem with words in it is still a slug");
eq(displayTitle("Re: q3-planning", "q3-planning.md"), "Re: q3-planning",
   "a title with spaces is a real title");
eq(displayTitle("Synthetic", "Synthetic.md"), "Synthetic", "no separator, nothing to do");

eq(displayTitle(".md", null), ".md", "stripping never leaves an empty title");
eq(displayTitle("?x=1", null), "?x=1", "nor does the query strip");
eq(displayTitle("", "a.md"), "", "empty stays empty");
eq(displayTitle(null, "a.md"), "", "a non-string title is empty");
eq(displayTitle(undefined), "", "undefined is empty");
eq(displayTitle("  Padded Title.md  ", null), "Padded Title", "outer whitespace trimmed");

// U2-10: a folder name loses ONE leading "_", nothing else.
eq(folderLabel("_ingested"), "ingested", "one leading underscore goes");
eq(folderLabel("__drafts"), "_drafts", "only one");
eq(folderLabel("_"), "_", "a lone underscore stays");
eq(folderLabel("Projects_2026"), "Projects_2026", "an inner underscore stays, case kept");
eq(folderLabel(""), "", "empty stays empty");
eq(folderLabel(null), "", "a non-string name is empty");

// The folder view's heading: every segment named as the tree names it.
eq(folderPathLabel("_ingested/gmail"), "ingested / gmail", "each segment, joined");
eq(folderPathLabel("daily"), "daily", "one segment");
eq(folderPathLabel("projects/_archive/q3"), "projects / archive / q3", "a middle segment too");
eq(folderPathLabel("/_ingested//krisp/"), "ingested / krisp", "empty segments dropped");
eq(folderPathLabel(""), "", "the root is empty");
eq(folderPathLabel(undefined), "", "a non-string path is empty");

finish();
"""


def test_display_title_behaves(tmp_path: Path) -> None:
    result = run_harness(tmp_path, HARNESS)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok"
