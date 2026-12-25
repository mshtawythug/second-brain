"""U2-07 (c): card lists — the home note's sections as cards, and an opt-in.

``brain.ui.render_cards`` is a markdown-it core rule that turns every top-level
bullet list into a card grid, only when ``render_markdown(..., cards=True)``.
Who gets ``cards=True`` is decided in ``notes_service`` through
:func:`brain.ui.render_cards.cards_enabled`: the home note (``index.md``) and a
**vault-tier** note whose frontmatter ``cssclasses`` contains ``cards``. Ingested
content is untrusted and never opts in.

Each item: an optional leading emoji (``card-icon``), a lead (a link, **bold**,
``code``, else the text before the first separator) as ``card-title``, then the
rest as ``card-desc``. A link lead makes a link card (``card--link``); anything
else a static card (``card--static``). Built from tokens, so every title and
description stays escaped text. All content here is synthetic.
"""
from __future__ import annotations

import re

import pytest

from brain.ui.render import render_markdown
from brain.ui.render_cards import cards_enabled, split_leading_emoji

pytestmark = pytest.mark.nodb


def _cards(source: str, **kwargs: object) -> str:
    return render_markdown(source, cards=True, **kwargs)  # type: ignore[arg-type]


def _items(html: str) -> list[str]:
    return re.findall(r"<li\b[^>]*>.*?</li>", html, re.S)


def _span(item: str, name: str) -> str | None:
    match = re.search(rf'<span class="{name}">(.*?)</span>(?=<span|\s*</li>|\s*</p>|\n)',
                      item, re.S)
    return match.group(1) if match else None


# ------------------------------------------------------------------- scope --


@pytest.mark.parametrize(
    ("path", "tier", "frontmatter", "expected"),
    [
        ("index.md", "vault", {}, True),
        ("projects/index.md", "vault", {}, False),
        ("projects/hub.md", "vault", {"cssclasses": ["cards"]}, True),
        ("projects/hub.md", "vault", {"cssclasses": ["wide", "cards"]}, True),
        ("projects/hub.md", "vault", {"cssclasses": "cards"}, True),
        ("projects/hub.md", "vault", {"cssclasses": "wide cards"}, True),
        ("projects/hub.md", "vault", {"cssclasses": "wide, cards"}, True),
        ("projects/hub.md", "vault", {"cssclass": "cards"}, True),
        ("projects/hub.md", "vault", {"cssclasses": ["cardsx"]}, False),
        ("projects/hub.md", "vault", {"cssclasses": None}, False),
        ("projects/hub.md", "vault", {"cssclasses": [1, None]}, False),
        ("projects/hub.md", "vault", {}, False),
        ("_ingested/gmail/x.md", "ingested", {"cssclasses": ["cards"]}, False),
        ("index.md", "ingested", {}, False),
        (None, "vault", {"cssclasses": ["cards"]}, True),
        (None, "vault", {}, False),
    ],
)
def test_cards_enabled_scope(
    path: str | None, tier: str, frontmatter: dict[str, object], expected: bool
) -> None:
    assert cards_enabled(path, tier, frontmatter) is expected


def test_an_ordinary_note_keeps_its_list() -> None:
    """Without ``cards`` a "**Decision** — text" list stays a plain list."""
    html = render_markdown("- **Decision** — ship it\n- **Owner** — someone\n")
    assert "card" not in html
    assert "<strong>Decision</strong> — ship it" in html


def test_only_top_level_bullet_lists_become_cards() -> None:
    html = _cards("- 🧠 One — first\n  - nested item\n\n1. ordered\n")
    assert html.count('class="cards"') == 1
    nested = re.search(r'<li class="card[^"]*">.*?<ul>\s*<li>nested item</li>', html, re.S)
    assert nested is not None, html
    assert "<ol>\n<li>ordered</li>" in html


# -------------------------------------------------------------- the anatomy --


def test_a_wikilink_lead_with_emoji_and_description() -> None:
    html = _cards("- 🧠 [[Hub Page|Hub]] — where things start\n",
                  resolver=lambda t: "0123abcd" if t == "Hub Page" else None)
    (item,) = _items(html)
    assert 'class="card card--link"' in item
    assert _span(item, "card-icon") == "🧠"
    title = _span(item, "card-title")
    assert title is not None and 'href="?id=0123abcd"' in title and ">Hub</a>" in title
    assert _span(item, "card-desc") == "where things start"


def test_a_markdown_link_lead_is_a_link_card() -> None:
    (item,) = _items(_cards("- [Daily](daily/): every day\n"))
    assert "card--link" in item
    assert 'href="?folder=daily"' in (_span(item, "card-title") or "")
    assert _span(item, "card-desc") == "every day"


def test_an_unresolved_wikilink_lead_is_static() -> None:
    """A link with no target is not something to stretch over a card."""
    (item,) = _items(_cards("- [[Nowhere]] — dangling\n"))
    assert "card--static" in item


@pytest.mark.parametrize(
    ("source", "title", "desc"),
    [
        ("- **Search** — find things\n", "<strong>Search</strong>", "find things"),
        ("- `brain ui` - opens the app\n", "<code>brain ui</code>", "opens the app"),
        ("- Plain title — and the rest\n", "Plain title", "and the rest"),
        ("- Plain title – en dash\n", "Plain title", "en dash"),
        ("- Plain title - hyphen\n", "Plain title", "hyphen"),
        ("- Plain title: colon\n", "Plain title", "colon"),
        ("- Just a title\n", "Just a title", None),
        ("- well-known - spaced hyphen only\n", "well-known", "spaced hyphen only"),
    ],
)
def test_static_card_leads_and_separators(source: str, title: str, desc: str | None) -> None:
    (item,) = _items(_cards(source))
    assert "card--static" in item
    assert _span(item, "card-icon") is None
    assert _span(item, "card-title") == title
    assert _span(item, "card-desc") == desc


def test_the_emoji_is_optional_and_a_zwj_sequence_is_one_icon() -> None:
    family = "\U0001F468\u200D\U0001F469\u200D\U0001F467"
    (item,) = _items(_cards(f"- {family} **Family** — a ZWJ sequence\n"))
    assert _span(item, "card-icon") == family
    (item,) = _items(_cards("- \u2764\ufe0f **Heart** — with VS16\n"))
    assert _span(item, "card-icon") == "\u2764\ufe0f"


@pytest.mark.parametrize(
    ("text", "emoji", "rest"),
    [
        ("🧠 Brain", "🧠", " Brain"),
        ("\U0001F44D\U0001F3FD ok", "\U0001F44D\U0001F3FD", " ok"),
        ("^caret", "", "^caret"),
        ("plain", "", "plain"),
        ("", "", ""),
        ("\u200d🧠", "", "\u200d🧠"),
    ],
)
def test_split_leading_emoji(text: str, emoji: str, rest: str) -> None:
    assert split_leading_emoji(text) == (emoji, rest)


def test_nested_content_renders_below_the_card_head() -> None:
    html = _cards("- **Topic** — summary\n\n  More words.\n\n  - child one\n")
    (item,) = re.findall(r'<li class="card[^"]*">.*?</li>\s*</ul>\s*</li>', html, re.S)
    assert "<p>More words.</p>" in item
    assert "<li>child one</li>" in item


def test_a_task_list_is_never_carded() -> None:
    html = _cards("- [ ] a task\n- [x] done\n")
    assert "card" not in html


@pytest.mark.parametrize(
    "source",
    [
        '- <script>alert(1)</script> — x\n',
        '- **<img src=x onerror=alert(1)>** — <b>bold</b>\n',
        '- 🧠 [<svg onload=alert(1)>](daily/) — "quoted" & <i>\n',
    ],
)
def test_xss_strings_in_titles_and_descriptions_stay_text(source: str) -> None:
    html = _cards(source)
    for raw in ("<script", "<img", "<svg", "<b>", "<i>"):
        assert raw not in html
    assert "&lt;" in html
