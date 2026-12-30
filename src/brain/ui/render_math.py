"""Bounded display math. Input is never passed to TeX, a browser parser or Markdown."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from markdown_it import MarkdownIt
from markdown_it.common.utils import escapeHtml

_SOURCE_LIMIT = 4096
_LINE_LIMIT = 64
_TOKEN_LIMIT = 512
_ELEMENT_LIMIT = 256
_DEPTH_LIMIT = 12
_OUTPUT_LIMIT = 16 * 1024

_LEXEME = re.compile(r"[ \n]+|[0-9]+(?:\.[0-9]+)?|\\[a-zA-Z]+|.", re.S)
_HEADING = re.compile(r"(?:#{1,6}(?:[ \t]|$)|=+$|-+$)")
_VARIABLES = {
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\theta": "θ",
    r"\pi": "π",
    r"\sigma": "σ",
}
_OPERATORS = {
    "+": "+",
    "-": "−",
    "=": "=",
    "<": "<",
    ">": ">",
    "/": "/",
    ",": ",",
    r"\times": "×",
    r"\cdot": "⋅",
    r"\pm": "±",
    r"\le": "≤",
    r"\ge": "≥",
    r"\ne": "≠",
}
_SIGNS = ("+", "-", r"\pm")

_Tag = Literal["mrow", "mo", "mi", "mn", "mfrac", "msqrt", "msub", "msup", "msubsup"]


class _UnsupportedMathError(Exception):
    """Render the entire input literally."""


@dataclass(frozen=True, slots=True)
class _Node:
    tag: _Tag
    text: str = ""
    children: tuple[_Node, ...] = ()

    def emit(self, parts: list[str]) -> None:
        parts.append(f"<{self.tag}>")
        if self.text:
            parts.append(escapeHtml(self.text))
        for child in self.children:
            child.emit(parts)
        parts.append(f"</{self.tag}>")


class _Parser:
    def __init__(self, expression: str) -> None:
        self.tokens: list[str] = []
        for match in _LEXEME.finditer(expression):
            word = match[0]
            if word.startswith((" ", "\n")):
                continue
            if len(self.tokens) >= _TOKEN_LIMIT:
                raise _UnsupportedMathError
            self.tokens.append(word)
        self.tokens.append("")
        self.cursor = 0
        self.elements = 1  # The outer math element.

    def node(self, tag: _Tag, text: str = "", *children: _Node) -> _Node:
        self.elements += 1
        if self.elements > _ELEMENT_LIMIT:
            raise _UnsupportedMathError
        return _Node(tag, text, children)

    @property
    def current(self) -> str:
        return self.tokens[self.cursor]

    def take(self, expected: str | None = None) -> str:
        result = self.current
        if not result or (expected is not None and result != expected):
            raise _UnsupportedMathError
        self.cursor += 1
        return result

    def group(self, depth: int) -> _Node:
        self.take("{")
        result = self.row(depth + 1)
        self.take("}")
        return result

    def scalar(self, word: str, *, script: bool = False) -> _Node:
        if word in _VARIABLES:
            return self.node("mi", _VARIABLES[word])
        if len(word) == 1 and word.isascii() and word.isalpha():
            return self.node("mi", word)
        if "0" <= word[0] <= "9" and (not script or len(word) == 1):
            return self.node("mn", word)
        raise _UnsupportedMathError

    def atom(self, depth: int) -> _Node:
        if self.current == "{":
            return self.group(depth)
        word = self.take()
        if word == "(":
            inner = self.row(depth + 1)
            self.take(")")
            return self.node("mrow", "", self.node("mo", "("), inner, self.node("mo", ")"))
        if word == r"\frac":
            return self.node("mfrac", "", self.group(depth), self.group(depth))
        if word == r"\sqrt":
            return self.node("msqrt", "", self.group(depth))
        return self.scalar(word)

    def scripted(self, base: _Node, depth: int) -> _Node:
        scripts: dict[str, _Node] = {}
        while self.current in ("_", "^"):
            key = self.take()
            if key in scripts or depth >= _DEPTH_LIMIT:
                raise _UnsupportedMathError
            scripts[key] = (
                self.group(depth) if self.current == "{" else self.scalar(self.take(), script=True)
            )
        if len(scripts) == 2:
            return self.node("msubsup", "", base, scripts["_"], scripts["^"])
        if "_" in scripts:
            return self.node("msub", "", base, scripts["_"])
        if "^" in scripts:
            return self.node("msup", "", base, scripts["^"])
        return base

    def row(self, depth: int = 0) -> _Node:
        if depth > _DEPTH_LIMIT:
            raise _UnsupportedMathError
        children: list[_Node] = []
        need_value = True
        while self.current and self.current not in ("}", ")"):
            if self.current in _OPERATORS:
                if need_value and self.current not in _SIGNS:
                    raise _UnsupportedMathError
                children.append(self.node("mo", _OPERATORS[self.take()]))
                if not need_value:
                    need_value = True
                    continue
            children.append(self.scripted(self.atom(depth), depth))
            need_value = False
        if need_value or (not depth and self.current):
            raise _UnsupportedMathError
        return self.node("mrow", "", *children)


@dataclass
class _Budget:
    blocks: int = 32
    source: int = 32 * 1024
    output: int = 128 * 1024

    def formula(self, expression: str | None) -> str:
        self.blocks -= 1
        if self.blocks < 0 or expression is None:
            raise _UnsupportedMathError
        size = len(expression.encode("utf-8", "replace"))
        self.source -= size
        if self.source < 0 or size > _SOURCE_LIMIT or expression.count("\n") >= _LINE_LIMIT:
            raise _UnsupportedMathError
        pieces = ['<math display="block">']
        _Parser(expression).row().emit(pieces)
        pieces.append("</math>")
        markup = "".join(pieces)
        size = len(markup.encode())
        self.output -= size
        if self.output < 0 or size > _OUTPUT_LIMIT:
            raise _UnsupportedMathError
        return markup


def _begin(state: Any) -> None:
    state.env["math_budget"] = _Budget()


def _display(state: Any, start: int, end: int, silent: bool) -> bool:
    if state.level or state.env.get("inside_note") or state.is_code_block(start):
        return False
    src = state.src
    pos = state.bMarks[start] + state.tShift[start]
    if not src.startswith("$$", pos):
        return False
    first = src[pos : state.eMarks[start]].rstrip(" \t")
    if first != "$$" and not first.endswith("$$"):
        return False
    if silent:
        return True
    stop = start + 1
    expression: str | None = first[2:-2] if first != "$$" else None
    if expression is None:
        while stop < end:
            line = src[state.bMarks[stop] : state.eMarks[stop]].strip(" \t")
            if not line or line.startswith(("```", "~~~")):
                break
            if _HEADING.match(line):
                # A Setext underline also reserves the preceding title line.
                if line[0] != "#" and stop > start + 1:
                    stop -= 1
                break
            if line == "$$" and not state.is_code_block(stop):
                begin = state.bMarks[start + 1]
                expression = src[begin : max(begin, state.bMarks[stop] - 1)]
                stop += 1
                break
            if line.startswith("$$"):
                break
            stop += 1
    original = escapeHtml(src[state.bMarks[start] : state.eMarks[stop - 1]])
    token = state.push("html_block", "", 0)
    token.map = [start, stop]
    state.line = stop
    budget: _Budget = state.env["math_budget"]
    try:
        markup = budget.formula(expression)
    except _UnsupportedMathError:
        token.content = f'<pre class="math-fallback"><code>{original}</code></pre>\n'
    else:
        token.content = (
            '<div class="math-display" role="region" aria-label="Display math" tabindex="0">'
            f'{markup}</div>\n<details class="math-source"><summary>Show math source</summary>'
            f"<pre><code>{original}</code></pre></details>\n"
        )
    return True


def display_math(md: MarkdownIt) -> None:
    md.core.ruler.before("block", "math_budget", _begin)
    md.block.ruler.before("table", "display_math", _display, {"alt": ["paragraph"]})
