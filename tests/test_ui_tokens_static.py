"""Gate 3 semantic tokens and U2-23 control borders and flag inks, checked statically.

Spec §0.3 gate 3 adds the semantic colour tokens in all three theme scopes;
U2-23 adds ``--rule-strong`` (control borders only; dividers keep the quiet
``--rule`` through ``--hair``) and a text ink per flag colour. The contrast of
every token is measured in a browser by ``tests/test_ui_browser_contrast.py``;
this module checks where the tokens are defined and where they are used.

Each check is a function over parsed declarations (or raw text), so the fixtures
below can prove it fails on the defect it names, as well as passing on the
shipped stylesheets. The parser is ``tests/test_ui_static_behaviour.py``'s.
"""
from __future__ import annotations

import re

import pytest

from tests.test_ui_static_behaviour import (
    _CSS_COMMENT,
    CSS,
    CSS_ORDER,
    _block,
    _Decl,
    _parse_css,
)

pytestmark = pytest.mark.nodb

#: Every semantic token spec §0.3 gate 3 and U2-23 add.
SEMANTIC_TOKENS = (
    "--tier-vault", "--tier-ingested",
    "--graph-edge", "--graph-edge-derived", "--graph-dim",
    *(f"--source-{n}" for n in range(1, 9)), "--source-other",
    "--rule-strong", "--flag-draft-ink", "--flag-ok-ink", "--flag-danger-ink",
)

#: The controls whose border must clear 3:1 (U2-23: the search box, the filters,
#: the ghost/accent/danger buttons and the icon button, modal inputs, the editor
#: and the token-notice draft, the Ingest and Agent fields, the tag buttons).
#: ``(sheet, selector)``: the selector exactly as the parser normalises it.
CONTROL_BORDERS = frozenset({
    ("components.css", ".icon-btn"),
    ("ledger.css", ".search-box"),
    ("ledger.css", ".filters select"),
    ("ledger.css", ".filters input"),
    ("note.css", ".editor"),
    ("note.css", ".detail-fields input"),
    ("note.css", ".detail-fields textarea"),
    ("components.css", ".ghost-btn"),
    ("components.css", ".accent-btn"),
    # PR-V polish: the disabled primary button's dashed edge, a step quieter.
    ("components.css", ".accent-btn:disabled"),
    ("components.css", ".danger-btn"),
    ("components.css", ".field input"),
    ("components.css", ".token-notice-draft"),
    ("ingest.css", ".ingest-pane .ingest-field input"),
    ("ingest.css", ".ingest-pane .ingest-field select"),
    ("ingest.css", ".ingest-pane .ingest-field textarea"),
    ("ask.css", ".agent-pane .agent-field textarea"),
    ("ask.css", ".agent-pane .agent-mode select"),
    ("discovery.css", ".disc-tag"),
    ("controls.css", ".picker-trigger"),
    ("controls.css", ".picker-filter"),
    ("controls.css", ".ui-switch"),
    ("controls.css", ".ui-radio"),
    ("controls.css", ".note-body .task-list-item-checkbox"),
    ("ingest.css", ".ingest-pane .ingest-segmented > .ingest-radio"),
    ("ingest.css", ".ingest-pane .ingest-inbox-file"),
    # PR-P (U2-09, U2-31): the Date button and its popover's controls, and the
    # full-size back button of the tag and folder views.
    ("ledger.css", ".date-trigger"),
    ("ledger.css", ".date-preset"),
    ("ledger.css", ".date-popover .date-field .date-input"),
    ("ledger.css", ".date-step"),
    ("discovery.css", ".disc-back"),
})

#: Non-text glyphs allowed to take a bare flag colour as ``color`` (U2-23).
FLAG_COLOR_ALLOWLIST = frozenset({".dot-draft"})

_FLAG_BARE = re.compile(r"var\(--flag-(?:draft|ok|danger)\)")
_THREE_SCOPES = {
    ":root": (":root {", "\n}"),
    "prefers-color-scheme dark": (
        "@media (prefers-color-scheme: dark) {", ':root[data-theme="dark"] {'
    ),
    '[data-theme="dark"]': (':root[data-theme="dark"] {', "\n}"),
}


def _all_decls(sheets: dict[str, str]) -> list[_Decl]:
    out: list[_Decl] = []
    for name, text in sheets.items():
        out.extend(_parse_css(name, text, len(out)))
    return out


def missing_scope_tokens(tokens_css: str) -> list[str]:
    """``scope: token`` for every semantic token a theme scope does not define."""
    missing: list[str] = []
    for scope, (opening, closing) in _THREE_SCOPES.items():
        block = _block(tokens_css, opening, closing)
        missing.extend(f"{scope}: {t}" for t in SEMANTIC_TOKENS if f"{t}:" not in block)
    return missing


def control_border_failures(decls: list[_Decl]) -> list[str]:
    """Controls without a ``--rule-strong`` border, and ``--rule-strong`` anywhere else."""
    bad = []
    for sheet, selector in sorted(CONTROL_BORDERS):
        borders = [d for d in decls if d.sheet == sheet and d.selector == selector
                   and d.prop.startswith("border")]
        if not any("var(--rule-strong)" in d.value for d in borders):
            bad.append(f"{sheet} {selector}: no border uses --rule-strong")
        bad.extend(f"{sheet} {selector}: control border still {d.prop}: {d.value}"
                   for d in borders if "var(--hair)" in d.value or "var(--rule)" in d.value)
    for d in decls:
        if "--rule-strong" not in d.value:
            continue
        if not d.prop.startswith("border") or (d.sheet, d.selector) not in CONTROL_BORDERS:
            bad.append(f"{d.sheet} {d.selector} {{ {d.prop}: {d.value} }} takes --rule-strong "
                       "but is not a control border (dividers keep --rule)")
    return bad


def hair_failures(sheets: dict[str, str]) -> list[str]:
    """``--hair`` is declared exactly once, in tokens.css, as ``1px solid var(--rule)``."""
    found = [(name, m.group(1).strip())
             for name, text in sheets.items()
             for m in re.finditer(r"--hair\s*:\s*([^;]+);", _CSS_COMMENT.sub("", text))]
    if found == [("tokens.css", "1px solid var(--rule)")]:
        return []
    return [f"--hair declarations: {found}"]


def flag_color_failures(decls: list[_Decl]) -> list[str]:
    """Every ``color:`` that takes a bare flag colour, outside the glyph allowlist."""
    return [f"{d.sheet} {d.selector} {{ color: {d.value} }}: use the -ink token"
            for d in decls
            if d.prop == "color" and _FLAG_BARE.search(d.value)
            and d.selector not in FLAG_COLOR_ALLOWLIST]


# ------------------------------------------------------------ shipped CSS --


def test_every_semantic_token_is_defined_in_all_three_theme_scopes() -> None:
    assert missing_scope_tokens(CSS["tokens.css"]) == []


def test_every_control_border_uses_rule_strong_and_nothing_else_does() -> None:
    assert control_border_failures(_all_decls(CSS)) == []


def test_hair_is_declared_once_as_the_quiet_rule() -> None:
    assert hair_failures(CSS) == []


def test_no_flag_text_takes_a_bare_flag_colour() -> None:
    assert flag_color_failures(_all_decls(CSS)) == []


def test_every_sheet_is_read() -> None:
    """The checks above are only as wide as the roster they are handed."""
    assert set(CSS) == set(CSS_ORDER)


# ---------------------------------------------- the checks can fail (fixtures) --


def test_a_scope_missing_a_token_is_reported() -> None:
    broken = CSS["tokens.css"].replace("--source-8:", "--source-eight:", 1)
    assert missing_scope_tokens(broken) == [":root: --source-8"]


def test_a_divider_using_rule_strong_fails() -> None:
    sample = dict(CSS, **{"sample.css": ".rail-card { border: 1px solid var(--rule-strong); }"})
    failures = control_border_failures(_all_decls(sample))
    assert failures == [
        "sample.css .rail-card { border: 1px solid var(--rule-strong) } takes --rule-strong "
        "but is not a control border (dividers keep --rule)"
    ]


def test_a_control_back_on_hair_fails() -> None:
    sheets = dict(CSS)
    sheets["ledger.css"] += "\n.search-box { border: var(--hair); }\n"
    assert ("ledger.css .search-box: control border still border: var(--hair)"
            in control_border_failures(_all_decls(sheets)))


def test_a_second_hair_declaration_fails() -> None:
    sheets = dict(CSS, **{"sample.css": ":root { --hair: 1px solid var(--rule-strong); }"})
    assert hair_failures(sheets)


def test_a_bare_flag_colour_as_text_fails_and_a_border_colour_passes() -> None:
    sample = {"sample.css": (
        ".a { color: var(--flag-ok); }\n"
        ".b { border-color: var(--flag-ok); background: var(--flag-danger); }\n"
        ".c { color: var(--flag-ok-ink); }\n"
        ".dot-draft { color: var(--flag-draft); }\n"
    )}
    assert flag_color_failures(_all_decls(sample)) == [
        "sample.css .a { color: var(--flag-ok) }: use the -ink token"
    ]


@pytest.mark.parametrize("selector", [".detail-fields input", ".detail-fields textarea"])
def test_note_details_cannot_fall_back_to_a_divider_border(selector: str) -> None:
    sheets = dict(CSS)
    sheets["note.css"] += f"\n{selector} {{ border: var(--hair); }}\n"
    assert (f"note.css {selector}: control border still border: var(--hair)"
            in control_border_failures(_all_decls(sheets)))
