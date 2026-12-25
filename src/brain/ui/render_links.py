"""Pure: link classification and the two link render rules for ``render.py``.

Moved out of ``render.py`` (U2-07, PR-R), which sat at the 800-line ceiling:
``classify_link_kind``, ``LINK_KIND_ATTR``, the scheme allowlist, the prefix
constants and the ``link_open`` / ``wikilink`` render rules. ``render`` imports
from here and this module imports nothing from ``render``, so there is no cycle.

What is new here is :func:`internal_href`: a folder link (a target ending in
``/``), the tag index (``tags/``) and a tag (``tags/<t>``) get an in-app href
(``?folder=…``, ``?view=tags``, ``?tag=…``) that ``js/links.js`` answers without
a page load. Three rules keep that safe:

1. Only a plain relative target qualifies: no scheme, not protocol-relative
   (``//host``), accepted by :func:`scheme_is_allowed`, and no ``.``/``..``
   segment. Anything else keeps its old rendering.
2. The value is percent-encoded with ``quote(value, safe="")`` and the whole
   href is then HTML-escaped, so no character of the target reaches the markup
   as syntax.
3. Folders are **never resolved server-side**. An existence check against
   ``documents`` would tell the reader that a folder holding only confidential
   or draft notes exists; the client's folder view is built from the already
   gated tree and says "No notes in this folder" when it is empty.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import quote, unquote

from markdown_it.common.utils import escapeHtml
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict

#: URL schemes a rendered link may use. Everything else — ``javascript:``,
#: ``data:``, ``vbscript:``, ``file:`` — is stripped, so the link text survives
#: but the navigation does not.
ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https", "mailto"})

#: Wiki links that resolve to a real document get this class; the rest get
#: ``--unresolved`` so the stylesheet can show them as a dangling reference
#: rather than silently rendering them as ordinary text.
LINK_CLASS = "wikilink"
UNRESOLVED_CLASS = "wikilink wikilink--unresolved"

#: A resolver maps a wiki-link target to an opaque document id, or ``None``
#: when nothing in the corpus matches.
Resolver = Callable[[str], str | None]

#: The attribute the link-kind stylesheet keys off. Same ``data-brain-`` prefix
#: the retired Quartz overlay used (its ``linkKindMark.ts``, deleted at R3), so
#: the port reused that stylesheet's selectors verbatim.
LINK_KIND_ATTR = "data-brain-link-kind"

#: Prefixes, ported from the retired ``linkKindMark.ts``. Both the relative and the
#: leading-slash forms appear in real bodies depending on how the link was
#: written, so between them the prefix list and :data:`_TAG_INFIX` cover every
#: shape.
#:
#: ``_TAG_PREFIXES`` deliberately omits the leading-slash ``/tags/`` that
#: ``linkKindMark.ts``'s ``TAG_PREFIXES`` carries: :data:`_TAG_INFIX` is exactly
#: that string, and a leading-slash URL matches it at offset 0. Listing it in
#: both places would be a branch no input can reach on its own.
_TAG_PREFIXES: tuple[str, ...] = ("tags/", "./tags/")
#: A host-qualified tag URL carries the tag segment mid-string, so the prefix
#: test alone would miss it — see :func:`_is_tag_url`. Doubles as the
#: leading-slash case, per the note above.
_TAG_INFIX = "/tags/"
_EXTERNAL_PREFIXES: tuple[str, ...] = ("http://", "https://", "mailto:")
_INGESTED_PREFIXES: tuple[str, ...] = ("_ingested/", "/_ingested/", "./_ingested/")
#: A protocol-relative target (``//host/…``) leaves the app however it is
#: spelled, so it is external before anything else is considered.
_PROTOCOL_RELATIVE = "//"
#: The tag-index path, after a leading ``./`` or ``/`` is removed.
_TAG_ROOT = "tags"
_FOLDER_SEP = "/"
#: Path segments that would walk out of (or nowhere inside) the vault.
_DOT_SEGMENTS = frozenset({".", ".."})


def _starts_with_any(url: str, prefixes: tuple[str, ...]) -> bool:
    """Case-insensitive prefix test — hand-edited bodies carry ``HTTPS://``."""
    lowered = url.lower()
    return any(lowered.startswith(prefix) for prefix in prefixes)


def _is_tag_url(url: str) -> bool:
    """True for ``tags/x``, ``./tags/x``, ``/tags/x`` and ``https://h/tags/x``.

    Mirrors ``linkKindMark.ts``'s ``isTagUrl`` — prefix OR infix — so one
    classifier has one meaning on both sides of the port. The accepted cost is
    that a genuinely external ``https://elsewhere/tags/x`` is labelled ``tag``
    (its href is left alone, so it still leaves the app as an external link).
    """
    lowered = url.lower()
    return lowered.startswith(_TAG_PREFIXES) or _TAG_INFIX in lowered


def scheme_is_allowed(href: str) -> bool:
    """True when ``href`` is relative, or carries an allowlisted scheme.

    A relative path has no ``:`` before its first ``/``, ``?`` or ``#``. Testing
    it that way (rather than with a naive ``":" in href``) keeps
    ``notes/2026-07-26.md`` and ``#heading`` working while still catching
    ``javascript:alert(1)``.
    """
    for i, ch in enumerate(href):
        if ch == ":":
            return href[:i].lower() in ALLOWED_SCHEMES
        if ch in "/?#":
            return True
    return True


def _has_scheme(target: str) -> bool:
    """True when a ``:`` comes before the first ``/``, ``?`` or ``#``."""
    for ch in target:
        if ch == ":":
            return True
        if ch in "/?#":
            return False
    return False


def _plain_path(target: str) -> str | None:
    """``target`` without its leading ``./`` or ``/``, if it is a plain relative path.

    ``None`` for anything with a scheme (allowlisted or blocked: ``_has_scheme``
    sees both), a protocol-relative ``//``, or a ``.``/``..`` segment: those keep
    their old rendering.
    """
    if not target or target.startswith(_PROTOCOL_RELATIVE) or _has_scheme(target):
        return None
    path = target[2:] if target.startswith("./") else target.removeprefix(_FOLDER_SEP)
    if any(segment in _DOT_SEGMENTS for segment in path.split(_FOLDER_SEP)):
        return None
    return path


def _internal_target(target: str) -> tuple[str, str] | None:
    """``(param, value)`` for a folder, tag-index or tag target, else ``None``."""
    path = _plain_path(target)
    if path is None:
        return None
    tag_prefix = f"{_TAG_ROOT}{_FOLDER_SEP}"
    if path.lower().startswith(tag_prefix):
        tag = path[len(tag_prefix):].strip(_FOLDER_SEP)
        return ("tag", tag) if tag else ("view", "tags")
    if path.endswith(_FOLDER_SEP):
        folder = path.strip(_FOLDER_SEP)
        return ("folder", folder) if folder else None
    return None


def internal_href(target: str) -> str | None:
    """The in-app href for a folder / tag-index / tag target, or ``None``.

    The value is percent-encoded with ``safe=""`` (``/`` included), so it is one
    opaque query value; the caller HTML-escapes the whole attribute.
    """
    found = _internal_target(target)
    if found is None:
        return None
    param, value = found
    return f"?{param}={quote(value, safe='')}"


def classify_link_kind(url: str) -> str:
    """Bucket a link target for the stylesheet. Port of ``classifyLink``.

    **The order is the contract**, not the buckets. A protocol-relative
    ``//host/…`` is external first, whatever it contains (U2-07). An absolute
    ``https://…/tags/x`` is both a tag URL and an external URL, and the overlay
    resolves that by testing ``tag`` first — flip the two and every absolute tag
    link loses its tag treatment. Before both, an in-app target (U2-07) takes
    the kind of where it opens: ``folder`` for a plain relative target ending in
    ``/`` (``projects/tags/`` included), ``tag`` for ``tags/…``. ``folder`` comes
    before ``ingested`` so that ``_ingested/`` itself opens the
    folder view; ``ingested`` is a refinement of ``wiki`` and precedes the
    fallback.

    The overlay has a fifth kind, ``derived``: a link inside a Phase D evidence
    fence. It is **absent here, not forgotten**. ``vault.sync`` strips the fence
    out of ``documents.content`` before anything reaches this module, so no
    derived link exists on this path to classify.
    """
    if url.startswith(_PROTOCOL_RELATIVE):
        return "external"
    # An in-app target is styled by where it goes: `projects/tags/` opens a
    # folder, so it is a folder link even though it contains `tags/`.
    found = _internal_target(url)
    if found is not None:
        return "folder" if found[0] == "folder" else "tag"
    if _is_tag_url(url):
        return "tag"
    if _starts_with_any(url, _EXTERNAL_PREFIXES):
        return "external"
    if _starts_with_any(url, _INGESTED_PREFIXES):
        return "ingested"
    return "wiki"


def _without_suffix(target: str) -> str:
    """``target`` without its ``?query`` or ``#fragment``.

    Neither is part of a folder or tag name: ``tags/x#top`` opens the tag ``x``
    and ``projects/#plans`` the folder ``projects``. Applied to the RAW target,
    before any percent-decoding, so a ``%23`` written into a tag name stays in it.
    """
    return target.split("#", 1)[0].split("?", 1)[0]


def render_wikilink(
    self: Any, tokens: list[Token], idx: int, options: OptionsDict, env: EnvType
) -> str:
    """Render one ``wikilink`` token, escaping both the label and the href.

    A folder / tag-index / tag target gets its in-app href first and the
    resolver is never asked about it (folders are not resolved server-side).
    """
    token = tokens[idx]
    target = str(token.meta.get("target", ""))
    # ``escapeHtml`` is a module-level function in markdown-it-py 4.x, NOT a
    # method on the renderer (verified: RendererHTML has no such attribute).
    label = escapeHtml(token.content)
    # A wiki link has no href to classify, so the TARGET is what gets bucketed —
    # `[[tags/retro]]` is a tag link however it was aliased. The value is one of
    # five literals, never caller text, so the attribute cannot be broken out of.
    in_app = internal_href(_without_suffix(target))
    if in_app is not None:
        kind = f'{LINK_KIND_ATTR}="{classify_link_kind(_without_suffix(target))}"'
        return f'<a class="{LINK_CLASS}" {kind} href="{escapeHtml(in_app)}">{label}</a>'
    kind = f'{LINK_KIND_ATTR}="{classify_link_kind(target)}"'
    resolver = env.get("wikilink_resolver")
    doc_id = resolver(target) if resolver is not None else None
    if doc_id is None:
        return (
            f'<a class="{UNRESOLVED_CLASS}" {kind} '
            f'title="no note matches this link">{label}</a>'
        )
    href = escapeHtml(f"?id={doc_id}")
    return f'<a class="{LINK_CLASS}" {kind} href="{href}">{label}</a>'


def render_link_open(
    self: Any, tokens: list[Token], idx: int, options: OptionsDict, env: EnvType
) -> str:
    """Drop any href whose scheme is not allowlisted, then render normally.

    A blocked link is deliberately left **unstamped**: its href has just been
    emptied, so classifying it would bucket every rejected scheme as ``wiki`` —
    dressing up the one link on the page that is not navigable as the most
    ordinary kind there is. ``link--blocked`` already says what it is.

    A folder / tag-index / tag href is rewritten to its in-app form. markdown-it
    has already percent-encoded the href (``normalizeLink``), so it is decoded
    once before :func:`internal_href` encodes it; ``renderToken`` escapes the
    attribute.
    """
    token = tokens[idx]
    href = str(token.attrGet("href") or "")
    if href and not scheme_is_allowed(href):
        token.attrSet("href", "")
        token.attrSet("class", "link--blocked")
        return str(self.renderToken(tokens, idx, options, env))
    decoded = unquote(href)
    bare = unquote(_without_suffix(href))
    in_app = internal_href(bare)
    if in_app is not None:
        token.attrSet("href", in_app)
        decoded = bare
    token.attrSet(LINK_KIND_ATTR, classify_link_kind(decoded))
    return str(self.renderToken(tokens, idx, options, env))
