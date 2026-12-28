"""U2-29 designed interaction states and U2-32 reduced motion, checked statically.

U2-29: every button family has a hover, a ``:focus-visible`` and an ``:active``
rule, and the search field no longer switches its focus ring off
(``#q { outline: none }`` is gone; the ring is drawn by ``.search-box:focus-within``,
measured in ``tests/test_ui_browser_states.py``).

A *button family* is the first class of every ``<button>`` the app makes: in
``index.html``'s markup and in every ``el("button", "…")`` call under ``js/``.
Later classes on the same button (``rail-toggle``, ``turn-cancel``) are
modifiers of the family, which carries the states. Discovered, not listed, so a
new kind of button fails here until its three states are designed.

A disabled control is matched by ``:disabled``, never by the ``[disabled]``
attribute: a button or switch inside a ``<fieldset disabled>`` (the Ingest and
Agent forms, read-only or before their config loads) carries no attribute of its
own, so an attribute selector drew it enabled and gave it hover and press states.

U2-32: every ``transition``/``animation`` declaration whose value is not ``none``
sits inside a ``@media (prefers-reduced-motion: no-preference)`` block, and no
``reduce`` block carries an override that only undoes one (they had nothing left
to undo once every motion is opt-in).

Each check is a function over parsed declarations so the fixtures can prove it
fails on the defect it names. The parser is ``tests/test_ui_static_behaviour.py``'s.
"""
from __future__ import annotations

import re

import pytest

from tests.test_ui_static_behaviour import CSS, INDEX_HTML, JS, _Decl, _parse_css

pytestmark = pytest.mark.nodb

STATES = ("hover", "focus-visible", "active")

_HTML_BUTTON = re.compile(r"<button\b[^>]*?\bclass=\"([^\"]+)\"", re.DOTALL)
_JS_BUTTON = re.compile(r"""\bel\(\s*["']button["']\s*,\s*["']([^"']+)["']""")
_COMBINATOR = re.compile(r"\s*[ >+~]\s*")
_NO_PREFERENCE = "prefers-reduced-motion: no-preference"
_REDUCE = "prefers-reduced-motion: reduce"


def button_families(html: str, scripts: dict[str, str]) -> set[str]:
    """The first class of every button in the markup and in ``el("button", …)`` calls."""
    classes = _HTML_BUTTON.findall(html)
    for text in scripts.values():
        classes.extend(_JS_BUTTON.findall(text))
    return {c.split()[0] for c in classes if c.split()}


def _all_decls(sheets: dict[str, str]) -> list[_Decl]:
    out: list[_Decl] = []
    for name, text in sheets.items():
        out.extend(_parse_css(name, text, len(out)))
    return out


def missing_states(families: set[str], decls: list[_Decl]) -> list[str]:
    """``.family:state`` for every family/state pair no rule's subject carries."""
    subjects = {_COMBINATOR.split(d.selector.strip())[-1] for d in decls}
    missing = []
    for family in sorted(families):
        for state in STATES:
            pattern = re.compile(
                rf"\.{re.escape(family)}(?![\w-])[^\s>+~]*:{state}(?![\w-])"
            )
            if not any(pattern.search(s) for s in subjects):
                missing.append(f".{family}:{state}")
    return missing


def focus_ring_switched_off(decls: list[_Decl]) -> list[str]:
    """Any rule on the search input that sets its outline to nothing."""
    return [f"{d.sheet} {d.selector} {{ {d.prop}: {d.value} }}"
            for d in decls
            if "#q" in d.selector and d.prop in {"outline", "outline-style", "outline-width"}
            and d.value.split()[0] in {"none", "0", "0px"}]


def attribute_disabled_selectors(decls: list[_Decl]) -> list[str]:
    """Every rule whose selector tests the ``[disabled]`` attribute instead of ``:disabled``."""
    return sorted({f"{d.sheet} {d.selector}" for d in decls if "[disabled]" in d.selector})


def _is_motion(d: _Decl) -> bool:
    return d.prop in {"transition", "animation"} or d.prop.startswith(
        ("transition-", "animation-")
    )


def motion_outside_opt_in(decls: list[_Decl]) -> list[str]:
    """Every non-``none`` motion declaration outside a ``no-preference`` block."""
    return [f"{d.sheet} {d.selector} {{ {d.prop}: {d.value} }}"
            for d in decls
            if _is_motion(d) and d.value != "none"
            and not any(_NO_PREFERENCE in c for c in d.context)]


def undo_only_reduce_overrides(decls: list[_Decl]) -> list[str]:
    """A ``reduce`` block's ``transition: none`` / ``animation: none``: undoing nothing."""
    return [f"{d.sheet} {d.selector} {{ {d.prop}: {d.value} }}"
            for d in decls
            if _is_motion(d) and d.value == "none" and any(_REDUCE in c for c in d.context)]


# ------------------------------------------------------------ shipped code --


def test_the_button_families_are_discovered() -> None:
    """A discovery that found nothing would make the state check vacuous."""
    families = button_families(INDEX_HTML, JS)
    assert {"tab", "icon-btn", "ghost-btn", "accent-btn", "danger-btn",
            "ingest-drop", "disc-tag", "disc-back"} <= families


def test_every_button_family_has_hover_focus_visible_and_active() -> None:
    assert missing_states(button_families(INDEX_HTML, JS), _all_decls(CSS)) == []


def test_the_search_field_no_longer_switches_its_focus_ring_off() -> None:
    assert focus_ring_switched_off(_all_decls(CSS)) == []


def test_disabled_controls_are_matched_by_the_pseudo_class() -> None:
    assert attribute_disabled_selectors(_all_decls(CSS)) == []


def test_every_motion_is_opt_in_under_no_preference() -> None:
    assert motion_outside_opt_in(_all_decls(CSS)) == []


def test_no_reduce_block_only_undoes_a_motion() -> None:
    assert undo_only_reduce_overrides(_all_decls(CSS)) == []


# ---------------------------------------------- the checks can fail (fixtures) --


def test_a_new_button_family_without_states_fails() -> None:
    scripts = dict(JS, **{"sample.js": 'const b = el("button", "pill-btn extra", "Go");'})
    families = button_families(INDEX_HTML, scripts)
    assert "pill-btn" in families and "extra" not in families
    sample = dict(CSS, **{"sample.css": ".pill-btn:hover { color: red; }"})
    assert missing_states({"pill-btn"}, _all_decls(sample)) == [
        ".pill-btn:focus-visible", ".pill-btn:active"
    ]


def test_a_state_on_a_descendant_does_not_count_for_the_family() -> None:
    sample = {"sample.css": ".pill-btn .label:hover { color: red; }\n"
                            ".pill-btn:not([disabled]):focus-visible { outline: 0; }\n"
                            ".pane .pill-btn:active { color: red; }"}
    assert missing_states({"pill-btn"}, _all_decls(sample)) == [".pill-btn:hover"]


def test_an_attribute_disabled_selector_fails() -> None:
    sample = {"sample.css": ".pill-btn:not([disabled]):hover { color: red; }\n"
                            ".pill-btn:disabled { opacity: 0.5; }\n"
                            ".pill-btn:enabled:active { color: red; }"}
    assert attribute_disabled_selectors(_all_decls(sample)) == [
        "sample.css .pill-btn:not([disabled]):hover"
    ]


def test_outline_none_on_the_search_field_fails() -> None:
    sample = {"sample.css": "#q { flex: 1; outline: none; }\n"
                            ".search-box #q:focus-visible { outline: 2px solid transparent; }"}
    assert focus_ring_switched_off(_all_decls(sample)) == ["sample.css #q { outline: none }"]


def test_a_moved_out_transition_fails_and_none_is_allowed_anywhere() -> None:
    sample = {"sample.css": (
        ".a { transition: color 1s; }\n"
        ".b { transition: none; }\n"
        "@media (prefers-reduced-motion: no-preference) { .c { animation: fade 1s; } }\n"
        "@media (max-width: 780px) { .d { transition-duration: 1s; } }\n"
    )}
    assert motion_outside_opt_in(_all_decls(sample)) == [
        "sample.css .a { transition: color 1s }",
        "sample.css .d { transition-duration: 1s }",
    ]


def test_an_undo_only_reduce_override_fails() -> None:
    sample = {"sample.css": (
        "@media (prefers-reduced-motion: reduce) {\n"
        "  .a { transition: none; }\n"
        "  .b:indeterminate { appearance: none; }\n"
        "}\n"
    )}
    assert undo_only_reduce_overrides(_all_decls(sample)) == [
        "sample.css .a { transition: none }"
    ]
