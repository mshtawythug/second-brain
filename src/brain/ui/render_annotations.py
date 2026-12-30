"""Reader-only annotations. Work on tokens before cards and task-list decoration."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.common.utils import escapeHtml
from markdown_it.rules_block import reference
from markdown_it.token import Token

_MAX_NOTES = 256
_MAX_REFS = 1024
_MAX_DEPTH = 8
_LABEL = re.compile(r"\[\^([^\[\]\s]{1,128})\]")
_CALLOUT = re.compile(r"\[!(note|tip|important|warning|caution)\](?:[ \t]+(.*))?", re.I | re.A)


def _definition(state: Any, start: int, end: int, silent: bool) -> bool:
    """Reserve caret definitions before Markdown can turn them into link targets."""
    if state.is_code_block(start):
        return False
    pos = state.bMarks[start] + state.tShift[start]
    if not state.src.startswith("[^", pos):
        return False
    line = state.src[pos : state.eMarks[start]]
    if not line.partition("]")[2].startswith(":"):
        return False
    if silent:
        return True
    # A continuation needs four spaces, including after a paragraph break.
    stop = start + 1
    while stop < end:
        next_line = state.skipEmptyLines(stop)
        if next_line >= end or state.sCount[next_line] < state.blkIndent + 4:
            break
        stop = next_line + 1
    literal = state.push("code_block", "code", 0)
    literal.map = [start, stop]
    literal.content = state.getLines(start, stop, state.blkIndent, True)
    state.line = stop
    match = _LABEL.match(line)
    if (
        not match
        or not match[1].isprintable()
        or state.level
        or state.env.get("inside_note")
        or line[match.end() : match.end() + 1] != ":"
    ):
        return True
    first = line[match.end() + 1 :]
    if first and not first.startswith((" ", "\t")):
        return True
    body = (first.lstrip() + "\n" + state.getLines(start + 1, stop, 4, True)).strip("\n")
    if body.strip():
        literal.type = "note_definition"
        literal.meta = {"label": match[1], "body": body}
    return True


def _reference(state: Any, silent: bool) -> bool:
    match = _LABEL.match(state.src, state.pos, state.posMax)
    if silent or not match or state.linkLevel:
        return False
    end = match.end()
    # Keep explicit Markdown link syntax and adjacent note references distinct.
    if state.src.startswith("(", end) or (
        state.src.startswith("[", end) and not state.src.startswith("[^", end)
    ):
        return False
    token = state.push("note_ref", "", 0)
    token.content = match[0]
    token.meta["label"] = match[1]
    state.pos = end
    return True


def _markup(html: str) -> Token:
    """Only fixed markup, escaped text and counters may enter this helper."""
    token = Token("html_inline", "", 0)
    token.content = html
    return token


def _callouts(tokens: list[Token]) -> list[Token]:
    out: list[Token] = []
    stack: list[bool] = []
    depth = 0
    for i, token in enumerate(tokens):
        out.append(token)
        if token.type == "blockquote_close":
            depth -= stack.pop()
        if token.type != "blockquote_open":
            continue
        stack.append(False)
        if depth >= _MAX_DEPTH or i + 3 >= len(tokens) or tokens[i + 1].type != "paragraph_open":
            continue
        inline = tokens[i + 2]
        header, _, body = inline.content.partition("\n")
        marker = _CALLOUT.fullmatch(header)
        if not marker:
            continue
        stack[-1] = True
        depth += 1
        kind = marker[1].lower()
        token.attrSet("class", f"callout callout-{kind}")
        title = kind.title() + (": " + escapeHtml(marker[2]) if marker[2] else "")
        out.append(_markup(f'<p class="callout-title">{title}</p>\n'))
        inline.content = body
        if not body:
            tokens[i + 1].hidden = tokens[i + 3].hidden = True
    return out


def _prepare(state: Any) -> None:
    labels: set[str] = set()
    duplicates: set[str] = set()
    for token in state.tokens:
        if token.type == "note_definition":
            key = token.meta["label"]
            if len(labels) >= _MAX_NOTES and key not in labels:
                token.type = "code_block"
            elif key in labels:
                duplicates.add(key)
            else:
                labels.add(key)
    expanded: list[Token] = []
    for token in state.tokens:
        expanded.append(token)
        if token.type != "note_definition":
            continue
        if token.meta["label"] in duplicates:
            token.type = "code_block"
            continue
        # Parse just one level. Isolate reference definitions from the main document.
        inner: list[Token] = []
        state.md.block.parse(token.meta["body"], state.md, {"inside_note": True}, inner)
        for child in inner:
            child.level += 1
        expanded.extend(inner)
        expanded.append(Token("note_end", "", 0))
    state.tokens = _callouts(expanded)


@dataclass
class _Note:
    literal: Token
    tokens: list[Token] = field(default_factory=list)
    number: int = 0
    uses: int = 0


def _finish(state: Any) -> None:
    """Move reachable definitions once, including cycles. Leave all others visible."""
    notes: dict[str, _Note] = {}
    main: list[Token] = []
    current = main
    for token in state.tokens:
        if token.type == "note_definition":
            note = _Note(token)
            notes[token.meta["label"]] = note
            token.type = "code_block"
            main.append(token)
            current = note.tokens
        elif token.type == "note_end":
            current = main
        else:
            current.append(token)

    ordered: list[_Note] = []
    streams = [main]
    used = 0
    for stream in streams:
        for token in stream:
            if token.type != "inline":
                continue
            for child in token.children or ():
                if child.type == "image":
                    # Image descriptions have their own nested token list.
                    # Preserve the literal label in alt text without a link.
                    pending = list(child.children or ())
                    while pending:
                        item = pending.pop()
                        if item.type == "note_ref":
                            item.type = "text"
                        pending.extend(item.children or ())
                if child.type != "note_ref":
                    continue
                child.type = "text"
                found = notes.get(child.meta["label"])
                if not found or used >= _MAX_REFS:
                    continue
                used += 1
                if not found.number:
                    ordered.append(found)
                    streams.append(found.tokens)
                    found.number = len(ordered)
                    found.literal.type = "note_moved"
                found.uses += 1
                n, k = found.number, found.uses
                child.type = "html_inline"
                child.content = (
                    f'<sup><a class="footnote-ref" id="_fnref-{n}-{k}" '
                    f'href="#_fn-{n}" aria-label="Footnote {n}, reference {k}">'
                    f"{n}</a></sup>"
                )
    state.tokens = [t for t in main if t.type != "note_moved"]
    if not ordered:
        return
    out = state.tokens
    out.append(_markup('<section class="footnotes" aria-label="Footnotes"><ol>\n'))
    for note in ordered:
        n = note.number
        out.append(_markup(f'<li id="_fn-{n}" tabindex="-1">'))
        out.extend(note.tokens)
        for k in range(1, note.uses + 1):
            out.append(
                _markup(
                    f'<a class="footnote-backref" href="#_fnref-{n}-{k}" '
                    f'aria-label="Return to reference {k} for footnote {n}">↩{k}</a> '
                )
            )
        out.append(_markup("</li>\n"))
    out.append(_markup("</ol></section>\n"))


def _ordinary_reference(state: Any, start: int, end: int, silent: bool) -> bool:
    # CommonMark also recognizes escaped or multiline labels that our stricter
    # grammar rejects. Reserve those caret prefixes too, or a malformed note
    # could disappear and become an ordinary link destination elsewhere.
    pos = state.bMarks[start] + state.tShift[start]
    if state.env.get("inside_note") or state.src.startswith("[^", pos):
        return False
    return reference(state, start, end, silent)


def reader_annotations(md: MarkdownIt) -> None:
    md.block.ruler.at("reference", _ordinary_reference)
    md.block.ruler.before("reference", "note_definition", _definition, {"alt": ["paragraph"]})
    md.inline.ruler.before("link", "note_ref", _reference)
    md.core.ruler.before("inline", "prepare_annotations", _prepare)
    md.core.ruler.after("inline", "finish_annotations", _finish)
