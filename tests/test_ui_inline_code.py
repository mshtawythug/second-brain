"""U2-30: ``js/inline_code.js`` ``codeParts`` — backticked spans become code, executed.

A server sentence such as ``ask_errors.OLLAMA_UNAVAILABLE`` marks a command with
backticks. The page shows the command as a ``<code>`` node and never a literal
backtick, so the split is pure and runs under node here, no DOM: each part is
``{code, text}``. An unpaired backtick is dropped, its text kept as text.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.ui_node import run_harness

pytestmark = pytest.mark.nodb

HARNESS = """
import { codeParts, firstCode } from "/static/js/inline_code.js";

const parts = (s) => codeParts(s).map((p) => [p.code, p.text]);

eq(parts("Start it (for example `brew services start ollama`) and retry."),
   [[false, "Start it (for example "], [true, "brew services start ollama"],
    [false, ") and retry."]], "one span");
eq(parts("plain"), [[false, "plain"]], "no span");
eq(parts("`a` and `b`"), [[true, "a"], [false, " and "], [true, "b"]], "two spans, edges");
eq(parts("lower `--limit and retry"), [[false, "lower --limit and retry"]],
   "an unpaired backtick is dropped, its text stays text");
eq(parts("a `b` c `d"), [[false, "a "], [true, "b"], [false, " c d"]],
   "a trailing unpaired backtick after a span");
eq(parts("empty `` span"), [[false, "empty  span"]], "an empty span is no node");
eq(parts(""), [], "empty string");
eq(parts(null), [], "not a string");
eq(parts(42), [], "a number is not a message");
eq(parts("<img src=x>`<b>`"), [[false, "<img src=x>"], [true, "<b>"]],
   "markup stays characters");
eq(firstCode("x `one` y `two`"), "one", "firstCode: the first span");
eq(firstCode("none here"), "", "firstCode: none");
eq(firstCode(undefined), "", "firstCode: not a string");

finish();
"""


def test_code_parts_behaves(tmp_path: Path) -> None:
    result = run_harness(tmp_path, HARNESS)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok"
