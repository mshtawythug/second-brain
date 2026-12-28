"""M6 (spec §0.3 gate 3): no default-browser controls, checked statically.

Every shipped ``.html`` and ``.js`` under ``static/`` (the vendored code aside) is
read line by line and fails on:

* ``select``: a ``<select`` without ``data-upgrade="picker"``, or a select made in
  JS (``createElement("select")`` / ``el("select"``) that is not upgraded on the
  same or the next line (``upgradeSelect(`` / ``data-upgrade``);
* ``date``: a native date input: ``type="date"`` (and ``datetime-local``,
  ``month``, ``week``) in markup, or set from JS (``.type = "date"``, ``type =
  'date'``, ``setAttribute("type", "date")``);
* ``dialog``: any call of ``prompt(``, ``confirm(`` or ``alert(``, bare or
  ``window.`` / ``globalThis.`` / ``self.``-qualified (a method of another object,
  ``dialog.confirm(``, and a longer name, ``confirmDiscardDraft(``, are not calls
  of the browser's dialogs). Comments are NOT exempt: the guard reads source
  lines, so prose names the function without its call parentheses;
* ``checkbox`` / ``radio``: a checkbox without the designed-control class
  ``ui-switch`` (and, in markup, ``role="switch"``), a radio without ``ui-radio``.
  In JS, setting ``type`` to one needs the class on the same or the previous line,
  which is what ``switchInput()`` / ``radioInput()`` in ``js/dom.js`` do; every
  other module calls those. (The task-list boxes are server-rendered; the browser
  sweep, ``tests/test_ui_browser_controls.py``, checks them drawn.)

THE MARKERS. A violation is allowed only by a marker comment on its own source
line, in either comment form: ``<!-- u2-native-ok: U2-09 -->`` (markup) or
``// u2-native-ok: U2-11`` (JS). Each ticket allows one kind only (U2-09 the date
inputs PR-P replaces, U2-11 the Move prompt PR-R replaces). A marker on a line
with nothing of its kind to allow is stale and fails too, so the ticket that
replaces a control must delete its marker, and an unknown ticket fails.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from brain.ui.app import static_dir

pytestmark = pytest.mark.nodb

STATIC = Path(str(static_dir()))

#: What each ticket's marker may allow, and nothing else.
MARKER_KINDS = {"U2-09": "date", "U2-11": "dialog"}

#: The sites the shipped source allows by marker. Asserted exactly, so a marker
#: that stopped being seen (the scan broke) fails rather than passing quietly.
# PR-P replaced the two date inputs with js/date_range.js (U2-09) and PR-R
# replaced the Move prompt with js/move_dialog.js (U2-11); both deleted their
# markers, so no shipped site is allowed any more.
EXPECTED_ALLOWED: set[tuple[str, str, str, str]] = set()

_MARKER = re.compile(r"<!--\s*u2-native-ok:\s*([\w-]+)\s*-->|//\s*u2-native-ok:\s*([\w-]+)")
_DATE_TYPES = r"(?:date|datetime-local|month|week)"
_HTML_TAG = re.compile(r"<(select|input)\b([^>]*)>", re.I | re.S)
_HTML_TYPE = re.compile(r"""\btype\s*=\s*["']?([\w-]+)""", re.I)
_HTML_CLASS = re.compile(r"""\bclass\s*=\s*["']([^"']*)["']""", re.I)
_CALL = re.compile(r"(?<![\w$.])(?:(?:window|globalThis|self)\s*\.\s*)?(prompt|confirm|alert)\s*\(")
_JS_DATE = re.compile(
    rf"""(?:\btype\s*=\s*["']{_DATE_TYPES}["']"""
    rf"""|setAttribute\(\s*["']type["']\s*,\s*["']{_DATE_TYPES}["'])""")
_JS_SELECT = re.compile(r"""(?:createElement|\bel)\(\s*["']select["']""")
_JS_CHOICE = re.compile(
    r"""(?:\.type\s*=\s*["'](checkbox|radio)["']"""
    r"""|setAttribute\(\s*["']type["']\s*,\s*["'](checkbox|radio)["'])""")
_CLASS_FOR = {"checkbox": "ui-switch", "radio": "ui-radio"}


def shipped_sources() -> dict[str, str]:
    """Every ``.html`` / ``.js`` under ``static/`` except ``vendor/``, by relative path."""
    out = {}
    for path in sorted(STATIC.rglob("*")):
        rel = path.relative_to(STATIC).as_posix()
        if path.suffix in {".html", ".js"} and not rel.startswith("vendor/"):
            out[rel] = path.read_text(encoding="utf-8")
    return out


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index)


def _html_violations(text: str) -> list[tuple[int, int, str, str]]:
    """``(first line, last line, kind, tag)`` for each offending tag (0-based lines)."""
    found = []
    for match in _HTML_TAG.finditer(text):
        name, attrs = match.group(1).lower(), match.group(2)
        span = (_line_of(text, match.start()), _line_of(text, match.end()))
        tag = " ".join(match.group(0).split())
        if name == "select":
            if 'data-upgrade="picker"' not in attrs:
                found.append((*span, "select", tag))
            continue
        typed = _HTML_TYPE.search(attrs)
        kind = typed.group(1).lower() if typed else "text"
        class_attr = _HTML_CLASS.search(attrs)
        classes = class_attr.group(1).split() if class_attr else []
        if re.fullmatch(_DATE_TYPES, kind):
            found.append((*span, "date", tag))
        elif kind == "checkbox" and ("ui-switch" not in classes
                                     or 'role="switch"' not in attrs):
            found.append((*span, "checkbox", tag))
        elif kind == "radio" and "ui-radio" not in classes:
            found.append((*span, "radio", tag))
    return found


def _js_violations(lines: list[str]) -> list[tuple[int, int, str, str]]:
    found = []
    for n, line in enumerate(lines):
        if _JS_DATE.search(line):
            found.append((n, n, "date", line.strip()))
        if _JS_SELECT.search(line):
            near = line + (lines[n + 1] if n + 1 < len(lines) else "")
            if "upgradeSelect(" not in near and "upgrade" not in near:
                found.append((n, n, "select", line.strip()))
        for choice in _JS_CHOICE.finditer(line):
            kind = choice.group(1) or choice.group(2)
            near = (lines[n - 1] if n else "") + line
            if _CLASS_FOR[kind] not in near:
                found.append((n, n, kind, line.strip()))
    return found


def scan(sources: dict[str, str]) -> tuple[list[str], set[tuple[str, str, str, str]]]:
    """``(failures, allowed)``: every unmarked violation and bad marker; the marked sites."""
    failures: list[str] = []
    allowed: set[tuple[str, str, str, str]] = set()
    for path, text in sorted(sources.items()):
        lines = text.split("\n")
        found = _html_violations(text) if path.endswith(".html") else _js_violations(lines)
        for n, line in enumerate(lines):
            found.extend((n, n, "dialog", line.strip()) for _ in _CALL.finditer(line))
        markers: dict[int, str] = {}
        for n, line in enumerate(lines):
            for match in _MARKER.finditer(line):
                markers[n] = match.group(1) or match.group(2)
        used: set[int] = set()
        for first, last, kind, where in found:
            hit = next((n for n in range(first, last + 1)
                        if MARKER_KINDS.get(markers.get(n, "")) == kind), None)
            if hit is None:
                failures.append(f"{path}:{first + 1}: native {kind}: {where}")
                continue
            used.add(hit)
            allowed.add((path, kind, markers[hit], _anchor(kind, where)))
        for n, ticket in sorted(markers.items()):
            if ticket not in MARKER_KINDS:
                failures.append(f"{path}:{n + 1}: unknown marker ticket {ticket}")
            elif n not in used:
                failures.append(f"{path}:{n + 1}: stale u2-native-ok marker ({ticket})")
    return failures, allowed


def _anchor(kind: str, where: str) -> str:
    if kind == "dialog":
        return "prompt(" if "prompt(" in where else where
    found = re.search(r'id="[^"]+"', where)
    return found.group(0) if found else where


# ------------------------------------------------------------ shipped code --


def test_the_shipped_source_has_no_unmarked_native_control() -> None:
    failures, _ = scan(shipped_sources())
    assert failures == []


def test_no_shipped_site_is_marked() -> None:
    _, allowed = scan(shipped_sources())
    assert allowed == EXPECTED_ALLOWED


def test_the_scan_reads_every_shipped_module() -> None:
    sources = shipped_sources()
    assert {"index.html", "js/picker.js", "js/inspector.js", "js/dom.js", "theme.js"} <= set(
        sources)
    assert not any(path.startswith("vendor/") for path in sources)


# ---------------------------------------------- the guard can fail (fixtures) --


def _failures_with(path: str, old: str, new: str) -> list[str]:
    sources = shipped_sources()
    assert sources[path].count(old) == 1, f"fixture anchor not unique in {path}: {old!r}"
    sources[path] = sources[path].replace(old, new)
    return scan(sources)[0]


def test_an_unmarked_date_input_fails() -> None:
    # The shipped date inputs are gone (PR-P, U2-09), so the case is a synthetic
    # JS-built date input added to a shipped module, as PR-N's was.
    sources = shipped_sources()
    sources["js/filters.js"] += '\nconst probe = el("input"); probe.type = "date";\n'
    failures = scan(sources)[0]
    assert len(failures) == 1 and "native date" in failures[0], failures


def test_an_unmarked_prompt_fails() -> None:
    """The Move prompt is gone (PR-R), so the case is a prompt added to a shipped module."""
    sources = shipped_sources()
    sources["js/inspector.js"] += '\nconst folder = prompt("Move to folder:", "");\n'
    failures = scan(sources)[0]
    assert len(failures) == 1 and "native dialog" in failures[0], failures


def test_the_move_prompt_marker_is_gone() -> None:
    """U2-11 replaced the control, so its marker must not linger anywhere."""
    assert not any("u2-native-ok: U2-11" in text for text in shipped_sources().values())


@pytest.mark.parametrize(("path", "text", "kind"), [
    ("x.html", '<select id="s"></select>', "select"),
    ("x.html", '<input id="d" type="date">', "date"),
    ("x.html", "<input id='d'\n  type='datetime-local'>", "date"),
    ("x.html", '<input type="checkbox" id="c">', "checkbox"),
    ("x.html", '<input type="checkbox" class="ui-switch" id="c">', "checkbox"),
    ("x.html", '<input type="radio" class="other" id="r">', "radio"),
    ("x.html", '<button onclick="alert(1)">x</button>', "dialog"),
    ("x.js", 'input.type = "date";', "date"),
    ("x.js", "input.type = 'date';", "date"),
    ("x.js", 'input.setAttribute("type", "date");', "date"),
    ("x.js", 'const answer = prompt("Folder?");', "dialog"),
    ("x.js", "if (window.confirm('Sure?')) go();", "dialog"),
    ("x.js", "globalThis.alert ('x');", "dialog"),
    ("x.js", "alert(message);", "dialog"),
    ("x.js", 'const s = document.createElement("select");', "select"),
    ("x.js", 'const s = el("select", "x");', "select"),
    ("x.js", 'const box = el("input");\nbox.type = "checkbox";', "checkbox"),
    ("x.js", 'const r = document.createElement("input");\nr.type = "radio";', "radio"),
    ("x.js", 'r.setAttribute("type", "radio");', "radio"),
])
def test_each_rule_fails_on_its_defect(path: str, text: str, kind: str) -> None:
    failures, _ = scan({path: text})
    assert len(failures) == 1 and f"native {kind}" in failures[0], failures


@pytest.mark.parametrize("text", [
    "const ok = await confirmDiscardDraft();",
    "dialog.confirm(); modal.alert ();",
    "configureConfirm(dialog);",
    'const box = el("input", "ui-switch");\n  box.type = "checkbox";',
    'const s = el("select");\nupgradeSelect(s);',
    'input.type = "text";',
])
def test_lookalikes_pass(text: str) -> None:
    assert scan({"x.js": text})[0] == []


@pytest.mark.parametrize(("path", "text", "expect"), [
    ("x.html", '<input type="date" id="d"> <!-- u2-native-ok: U2-11 -->',
     ["native date", "stale"]),
    ("x.js", "const a = prompt('x'); // u2-native-ok: U2-09", ["native dialog", "stale"]),
    ("x.js", "const a = 1; // u2-native-ok: U2-11", ["stale"]),
    ("x.js", "const a = prompt('x'); // u2-native-ok: U2-99", ["native dialog", "unknown"]),
    ("x.js", "// u2-native-ok: U2-11\nconst a = prompt('x');", ["native dialog", "stale"]),
])
def test_a_marker_allows_only_its_kind_on_its_own_line(path: str, text: str,
                                                        expect: list[str]) -> None:
    failures, _ = scan({path: text})
    assert len(failures) == len(expect), failures
    for failure, word in zip(sorted(failures, key=lambda f: "native" not in f),
                             expect, strict=True):
        assert word in failure, failures


def test_a_marked_site_in_either_comment_form_passes() -> None:
    failures, allowed = scan({
        "x.html": '<input type="date" id="d"> <!-- u2-native-ok: U2-09 -->',
        "x.js": "const a = prompt('x'); // u2-native-ok: U2-11",
    })
    assert failures == []
    assert allowed == {("x.html", "date", "U2-09", 'id="d"'),
                       ("x.js", "dialog", "U2-11", "prompt(")}
