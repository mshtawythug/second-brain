"""Pure: card lists — a markdown-it core rule that draws top-level bullets as cards.

U2-07 (c). The old home page rendered its sections ("Doors", "Topic clusters",
…) as card grids; ``brain ui`` rendered plain bullets. One generic mechanism,
called from ``render.build_renderer`` with one line:

* **Where it applies** is decided by the caller (``notes_service``) through
  :func:`cards_enabled` and passed as ``render_markdown(..., cards=True)``: the
  home note (``index.md``) and any **vault-tier** note whose frontmatter
  ``cssclasses`` contains ``cards`` (Obsidian's own per-note class property).
  Ingested content is untrusted and never opts in. The ``cssclasses`` value is
  only compared, never written into markup.
* **Item anatomy**, from the item's first paragraph: an optional leading emoji
  (``card-icon``), then a lead — a link, **bold**, ``code``, else the text before
  the first separator — (``card-title``), then the rest (``card-desc``), with the
  separator (``—``, ``–``, `` - ``, ``:``) dropped. Nested lists and further
  paragraphs stay below as card content.
* **Link vs static.** A lead that is a navigable link makes ``card--link`` (the
  stylesheet stretches that link over the card); anything else ``card--static``.

Built only from markdown-it ``Token`` objects, so ``html=False`` still holds and
every title and description is escaped text rendered through the one sink.
"""
from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Any

from markdown_it.token import Token

from .render_links import internal_href, scheme_is_allowed

#: The ``env`` key ``render_markdown`` sets when the caller asked for cards.
CARDS_ENV = "cards_enabled"
#: The home note: always carded (the old site's scope, ``body[data-slug="index"]``).
HOME_PATH = "index.md"
#: The opt-in class, in frontmatter ``cssclasses`` (or Obsidian's older ``cssclass``).
CARDS_CLASS = "cards"
_CLASS_KEYS = ("cssclasses", "cssclass")

_ZWJ = "\u200d"
_VS16 = "\ufe0f"
#: ``So`` is every pictograph; ``Sk`` only outside ASCII (skin-tone modifiers),
#: since ASCII ``^`` and `````` are ``Sk`` too and are not emoji.
_EMOJI_CATEGORIES = frozenset({"So", "Sk"})
_ASCII_LIMIT = 0x80

#: Separators between a text title and its description, in no priority: the
#: earliest one in the text wins. The hyphen needs its spaces (``well-known``).
_TEXT_SEPARATORS = ("—", "–", " - ", ":")
#: The same, as the first character of the text after a non-text lead.
_LEADING_SEPARATORS = ("—", "–", "-", ":")

_LIST_LEVEL = 0
_ITEM_LEVEL = 1


def _class_values(raw: object) -> set[str]:
    """The class names in a frontmatter value: a list, or a space/comma string."""
    if isinstance(raw, str):
        return set(raw.replace(",", " ").split())
    if isinstance(raw, list):
        return {item.strip() for item in raw if isinstance(item, str)}
    return set()


def cards_enabled(
    vault_path: str | None, tier: str, frontmatter: Mapping[str, Any]
) -> bool:
    """True for the home note, or a vault-tier note that opts in with ``cssclasses``."""
    if tier != "vault":
        return False
    if vault_path == HOME_PATH:
        return True
    return any(CARDS_CLASS in _class_values(frontmatter.get(key)) for key in _CLASS_KEYS)


def _is_emoji_char(ch: str) -> bool:
    return unicodedata.category(ch) in _EMOJI_CATEGORIES and ord(ch) >= _ASCII_LIMIT


def split_leading_emoji(text: str) -> tuple[str, str]:
    """``(emoji, rest)``: the leading run of pictographs, joined by ZWJ or VS16."""
    end = 0
    while end < len(text):
        ch = text[end]
        if _is_emoji_char(ch) or (end > 0 and ch in (_ZWJ, _VS16)):
            end += 1
            continue
        break
    return text[:end], text[end:]


def _span(name: str, inner: list[Token]) -> list[Token]:
    opening = Token("card_part_open", "span", 1)
    opening.attrSet("class", name)
    return [opening, *inner, Token("card_part_close", "span", -1)]


def _text(content: str) -> Token:
    token = Token("text", "", 0)
    token.content = content
    return token


def _closing_index(children: list[Token], start: int) -> int:
    """Index of the token closing the one opened at ``start``."""
    depth = 0
    for index in range(start, len(children)):
        depth += children[index].nesting
        if depth == 0:
            return index
    return len(children) - 1


def _link_navigable(token: Token, env: Mapping[str, Any]) -> bool:
    """True when a lead link will render with a real target."""
    if token.type == "wikilink":
        target = str(token.meta.get("target", ""))
        resolver = env.get("wikilink_resolver")
        return internal_href(target) is not None or (
            resolver is not None and resolver(target) is not None
        )
    href = str(token.attrGet("href") or "")
    return bool(href) and scheme_is_allowed(href)


def _strip_separator(rest: list[Token]) -> list[Token]:
    """Drop the separator (and the space around it) that opens the description."""
    if not rest or rest[0].type != "text":
        return rest
    content = rest[0].content.lstrip()
    for sep in _LEADING_SEPARATORS:
        if content.startswith(sep):
            content = content[len(sep):].lstrip()
            break
    return ([_text(content)] if content else []) + rest[1:]


def _split_text_lead(children: list[Token]) -> tuple[list[Token], list[Token]]:
    """A plain-text lead: the text before the earliest separator, else everything."""
    first = children[0]
    found = [(first.content.find(sep), sep) for sep in _TEXT_SEPARATORS]
    hits = [(index, sep) for index, sep in found if index > 0]
    if not hits:
        return children, []
    index, sep = min(hits)
    title = first.content[:index].strip()
    after = first.content[index + len(sep):].lstrip()
    rest = ([_text(after)] if after else []) + children[1:]
    return [_text(title)], rest


def _decorate(inline: Token, env: Mapping[str, Any]) -> bool:
    """Rewrite one item's first paragraph into icon / title / desc; True for a link card."""
    # Emphasis parsing leaves an empty text token where the `**` delimiter was.
    children = [c for c in inline.children or [] if not (c.type == "text" and not c.content)]
    icon: list[Token] = []
    if children and children[0].type == "text":
        emoji, rest_text = split_leading_emoji(children[0].content)
        if emoji:
            icon = _span("card-icon", [_text(emoji)])
            rest_text = rest_text.lstrip()
            children = ([_text(rest_text)] if rest_text else []) + children[1:]
    if not children:
        inline.children = icon
        return False
    lead_token = children[0]
    is_link = False
    if lead_token.type in ("link_open", "strong_open"):
        end = _closing_index(children, 0)
        title, rest = children[: end + 1], _strip_separator(children[end + 1:])
        is_link = lead_token.type == "link_open" and _link_navigable(lead_token, env)
    elif lead_token.type in ("wikilink", "code_inline"):
        title, rest = children[:1], _strip_separator(children[1:])
        is_link = lead_token.type == "wikilink" and _link_navigable(lead_token, env)
    elif lead_token.type == "text":
        title, rest = _split_text_lead(children)
    else:
        title, rest = children, []
    parts = icon + _span("card-title", title)
    if rest:
        parts += _span("card-desc", rest)
    inline.children = parts
    return is_link


def _item_inline(tokens: list[Token], start: int) -> Token | None:
    """The inline token of the item's first paragraph, if the item opens with one."""
    if start + 2 >= len(tokens):
        return None
    paragraph, inline = tokens[start + 1], tokens[start + 2]
    if paragraph.type != "paragraph_open" or inline.type != "inline":
        return None
    return inline


def cards_rule(state: Any) -> None:
    """Core rule: when ``env[CARDS_ENV]``, every top-level bullet list becomes cards."""
    if not state.env.get(CARDS_ENV):
        return
    tokens: list[Token] = state.tokens
    in_cards = False
    for index, token in enumerate(tokens):
        if token.level == _LIST_LEVEL and token.type == "bullet_list_open":
            in_cards = "contains-task-list" not in str(token.attrGet("class") or "")
            if in_cards:
                token.attrJoin("class", "cards")
        elif token.level == _LIST_LEVEL and token.type == "bullet_list_close":
            in_cards = False
        elif in_cards and token.level == _ITEM_LEVEL and token.type == "list_item_open":
            inline = _item_inline(tokens, index)
            is_link = inline is not None and _decorate(inline, state.env)
            token.attrJoin("class", "card card--link" if is_link else "card card--static")
