"""Turn a slice of markdown into a short, plain-text snippet (U2-05(a)).

Pure: no database, no I/O. The Related rail (PR-O) and the search ledger (PR-P)
both show a body excerpt, and the stored bodies are markdown, so a raw slice
showed ``##``, ``**``, list dashes and wikilink paths. :func:`plain_snippet`
walks markdown-it's token stream instead of guessing with regexes: only text
and code content survive, every structural marker is dropped.

The output is TEXT, to be rendered with ``textContent``. Raw HTML in the input
is not interpreted (``html: False``), so a ``<b>`` survives as the four
characters it is rather than becoming markup.
"""
from __future__ import annotations

import re

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.tasklists import tasklists_plugin

ELLIPSIS = "…"

#: ``[[target#heading|alias]]`` and its embed form ``![[…]]``. The same inner
#: grammar as ``brain.vault.links._WIKI_LINK_RE`` (no brackets inside).
_WIKILINK_RE = re.compile(r"!?\[\[(?P<inner>[^\[\]]*?)\]\]")

#: Private-use characters that stand in for a wikilink while markdown-it parses.
#: A wikilink's path is full of characters markdown reads as syntax (``_`` opens
#: emphasis, ``|`` splits a table cell), so it is swapped out before parsing and
#: its display text swapped back in afterwards. Stripped from the input first,
#: so a body can never forge one.
_PH_OPEN, _PH_CLOSE = "\ue000", "\ue001"
_PLACEHOLDER_RE = re.compile(f"{_PH_OPEN}(\\d+){_PH_CLOSE}")

#: Inline tokens whose ``content`` is reader-visible text. ``image`` carries its
#: alt text there. Everything else inline is a marker (emphasis, links, the
#: task-list checkbox's ``html_inline``) and contributes nothing.
_INLINE_TEXT = frozenset({"text", "code_inline", "image"})
_INLINE_SPACE = frozenset({"softbreak", "hardbreak"})
#: Block tokens that carry their text directly rather than through ``inline``.
_BLOCK_TEXT = frozenset({"fence", "code_block"})

#: Trimmed from the end of a cut before the ellipsis, so a cut never reads
#: ``word,…``.
_TRAILING_PUNCTUATION = " ,;:.-–—"


def _parser() -> MarkdownIt:
    """The grammar ``brain ui`` renders with, minus the HTML it emits."""
    md = MarkdownIt("commonmark", {"html": False})
    md.enable("table")
    md.enable("strikethrough")
    md.use(tasklists_plugin)
    return md


def wikilink_display(inner: str) -> str:
    """The text a reader sees for ``[[inner]]``: the alias, else the last segment.

    ``people/Synthetic Person`` reads ``Synthetic Person``; a ``.md`` extension
    is dropped; ``#Heading`` alone reads as the heading.
    """
    target, _bar, alias = inner.partition("|")
    if alias.strip():
        return alias.strip()
    path, _hash, heading = target.partition("#")
    segment = path.strip().rstrip("/").rsplit("/", 1)[-1]
    segment = segment.removesuffix(".md")
    return segment or heading.strip()


def _protect_wikilinks(markdown: str) -> tuple[str, list[str]]:
    """Swap every wikilink for a placeholder; return the text and the displays."""
    displays: list[str] = []

    def _swap(match: re.Match[str]) -> str:
        displays.append(wikilink_display(match.group("inner")))
        return f"{_PH_OPEN}{len(displays) - 1}{_PH_CLOSE}"

    clean = markdown.replace(_PH_OPEN, "").replace(_PH_CLOSE, "")
    return _WIKILINK_RE.sub(_swap, clean), displays


def _flatten(tokens: list[Token]) -> str:
    """Every text-bearing token's content, blocks separated by a space."""
    parts: list[str] = []
    for token in tokens:
        if token.type == "inline":
            for child in token.children or []:
                if child.type in _INLINE_TEXT:
                    parts.append(child.content)
                elif child.type in _INLINE_SPACE:
                    parts.append(" ")
            parts.append(" ")
        elif token.type in _BLOCK_TEXT:
            parts.append(token.content)
            parts.append(" ")
    return "".join(parts)


def _cut(text: str, max_chars: int) -> str:
    """Cut ``text`` to at most ``max_chars`` including the ellipsis.

    Backs up to the last space unless the cut already falls on one; a single
    token longer than the budget is cut mid-token, there being no boundary.
    """
    head = text[: max_chars - 1]
    if text[len(head)] != " " and " " in head:
        head = head[: head.rindex(" ")]
    return head.rstrip(_TRAILING_PUNCTUATION) + ELLIPSIS


def plain_snippet(markdown: str, max_chars: int) -> tuple[str, bool]:
    """``markdown`` as one line of plain text, at most ``max_chars`` long.

    Returns ``(text, cut)``. ``cut`` is true when the text was shortened, and
    then ``text`` ends in :data:`ELLIPSIS` at a word boundary. Markers do not
    count toward the budget: it is measured on the plain text.
    """
    if max_chars < 1:
        raise ValueError(f"max_chars must be >= 1, got {max_chars}")
    protected, displays = _protect_wikilinks(markdown)
    flat = _flatten(_parser().parse(protected))
    flat = _PLACEHOLDER_RE.sub(lambda m: displays[int(m.group(1))], flat)
    text = " ".join(flat.split())
    if len(text) <= max_chars:
        return text, False
    return _cut(text, max_chars), True
