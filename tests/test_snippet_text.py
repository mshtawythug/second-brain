"""``brain.snippet_text.plain_snippet``: markdown in, one line of plain text out (U2-05(a)).

Pure, so no database. All text is synthetic (CLAUDE.md r15).
"""
from __future__ import annotations

import pytest

from brain.snippet_text import ELLIPSIS, plain_snippet

pytestmark = pytest.mark.nodb

WIDE = 500


def _plain(markdown: str) -> str:
    text, cut = plain_snippet(markdown, WIDE)
    assert cut is False
    return text


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        ("## Agenda", "Agenda"),
        ("# One\n\n## Two", "One Two"),
        ("**bold** and *em* and _under_", "bold and em and under"),
        ("_Source:_ synthetic export", "Source: synthetic export"),
        ("~~gone~~ kept", "gone kept"),
        ("- first\n- second", "first second"),
        ("1. first\n2. second", "first second"),
        ("> quoted line", "quoted line"),
        ("- [ ] open task\n- [x] done task", "open task done task"),
        ("call `run()` now", "call run() now"),
        ("```\nfenced code\n```", "fenced code"),
        ("    indented code", "indented code"),
        ("[label](https://example.com/page)", "label"),
        ("![a diagram](diagram.png) after", "a diagram after"),
        ("| a | b |\n|---|---|\n| 1 | 2 |", "a b 1 2"),
        ("line one\nline two", "line one line two"),
        ("hard  \nbreak", "hard break"),
        ("---\n\nafter rule", "after rule"),
        ("a\n\n\n   b\t\tc", "a b c"),
        ("<b>tag</b> text", "<b>tag</b> text"),
    ],
)
def test_markdown_constructs_become_plain_text(markdown: str, expected: str) -> None:
    assert _plain(markdown) == expected


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        ("see [[_ingested/manual/synthetic-call|the call]] today", "see the call today"),
        ("see [[people/Synthetic Person]]", "see Synthetic Person"),
        ("see [[Synthetic Note]]", "see Synthetic Note"),
        ("see [[notes/synthetic-note.md]]", "see synthetic-note"),
        ("see [[Synthetic Note#Decisions]]", "see Synthetic Note"),
        ("see [[#Decisions]]", "see Decisions"),
        ("embed ![[diagrams/flow.png]] here", "embed flow.png here"),
        ("alias wins [[a/b|  spaced alias  ]]", "alias wins spaced alias"),
        ("empty alias [[a/b|]]", "empty alias b"),
        ("**[[x/Bold Target]]**", "Bold Target"),
        ("path_with_underscores [[_a/_b_c_|alias_x]] tail_", "path_with_underscores alias_x tail_"),
    ],
)
def test_wikilinks_become_their_alias_else_the_last_segment(
    markdown: str, expected: str
) -> None:
    assert _plain(markdown) == expected


def test_no_cut_means_no_ellipsis() -> None:
    text, cut = plain_snippet("short synthetic text", 20)

    assert (text, cut) == ("short synthetic text", False)


def test_a_cut_lands_on_a_word_boundary_and_ends_in_an_ellipsis() -> None:
    text, cut = plain_snippet("alpha beta gamma delta", 14)

    assert cut is True
    assert text == f"alpha beta{ELLIPSIS}"
    assert len(text) <= 14


def test_a_cut_exactly_at_a_space_keeps_the_whole_word() -> None:
    text, cut = plain_snippet("alpha beta gamma", 11)

    assert (text, cut) == (f"alpha beta{ELLIPSIS}", True)


def test_a_cut_drops_trailing_punctuation_before_the_ellipsis() -> None:
    text, cut = plain_snippet("alpha, beta gamma", 9)

    assert (text, cut) == (f"alpha{ELLIPSIS}", True)


def test_a_single_long_token_is_hard_cut() -> None:
    text, cut = plain_snippet("x" * 30, 10)

    assert cut is True
    assert text == "x" * 9 + ELLIPSIS


def test_markdown_markers_do_not_count_toward_the_budget() -> None:
    text, cut = plain_snippet("## **Synthetic heading**", 17)

    assert (text, cut) == ("Synthetic heading", False)


def test_empty_and_marker_only_input_is_empty() -> None:
    assert plain_snippet("", 10) == ("", False)
    assert plain_snippet("## \n\n- \n", 10) == ("", False)


def test_a_budget_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="max_chars"):
        plain_snippet("text", 0)


def test_a_budget_of_one_is_just_the_ellipsis_when_it_cuts() -> None:
    assert plain_snippet("ab", 1) == (ELLIPSIS, True)
    assert plain_snippet("a", 1) == ("a", False)
