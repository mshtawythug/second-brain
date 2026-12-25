"""Gate 3 "One icon set" (spec §0.3, §2.9): ``js/icons.js``, its maps, and the glyph guard.

Three things, all without a browser:

* ``js/icons.js`` executed under node with a minimal fake ``document``: it builds
  inline SVG from the vendored ``lucide-icons.js`` with ``createElementNS``,
  enforces the element/attribute allowlist on the way in (the spec says the
  allowlist is enforced "by the generator and by icons.js"), marks decorative
  icons ``aria-hidden`` and labelled ones ``role="img"``, and owns the one
  ``SOURCE_ICONS`` map (replacing the two emoji tables) and ``CONTENT_TYPE_ICONS``.
* Every ``<svg data-icon>`` in ``index.html`` names a vendored icon and is hidden
  from assistive tech; its children are filled at boot by ``hydrateIcons``.
* The static glyph guard: none of the gate-3 inventory's chrome glyphs, nor the
  retired source emoji, appears in chrome (``index.html``, ``css/*.css``,
  ``js/*.js``, the top-level ``static/*.js``). The owner's emoji inside note
  bodies are content and never pass through these files. The guard is proven
  to fire on a synthetic chrome file.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from brain.source_kinds import VALID_SOURCE_KINDS
from brain.ui.app import static_dir
from tests.ui_node import run_harness

pytestmark = pytest.mark.nodb

STATIC = Path(str(static_dir()))
INDEX = STATIC / "index.html"

#: The chrome glyphs gate 3 inventories (☰ ☾ ⌕ ‹ › ▾ ▸ ● and inspector's ← ○ ⋯ ⌫ ⟳,
#: discovery's ←, reading.css's ↗), the sun the theme toggle pairs with ☾, and the
#: retired source emoji (base code points: a variation selector is optional).
CHROME_GLYPHS = frozenset(
    "☰☾☀⌕‹›▾▸●○⋯⌫⟳←↗"
    "\N{STUDIO MICROPHONE}\N{SPEECH BALLOON}\N{E-MAIL SYMBOL}\N{CALENDAR}"
    "\N{WRITING HAND}\N{SEEDLING}\N{TICKET}"
    "\N{TWISTED RIGHTWARDS ARROWS}\N{SPIRAL NOTE PAD}\N{NOTEBOOK}"
    "\N{CAMERA WITH FLASH}\N{PERSONAL COMPUTER}\N{GLOBE WITH MERIDIANS}\N{BOOKMARK}"
)

#: Every kind the two retired emoji tables (results.js, discovery.js) carried.
OLD_TABLE_KINDS = frozenset({
    "krisp", "slack", "gmail", "calendar", "manual", "vault", "jira", "github",
    "applenotes", "notion", "screenshot", "voice", "code", "web", "social",
})


def chrome_files(static: Path) -> list[Path]:
    """The files that draw chrome: never ``vendor/`` (data) nor fonts or images."""
    files = [static / "index.html", *sorted((static / "css").glob("*.css")),
             *sorted((static / "js").glob("*.js")), *sorted(static.glob("*.js"))]
    return [path for path in files if path.is_file()]


def glyph_hits(files: list[Path]) -> list[str]:
    """``path:line: glyph`` for every listed glyph in ``files``."""
    hits: list[str] = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            hits += [f"{path.name}:{number}: {ch}" for ch in line if ch in CHROME_GLYPHS]
    return hits


def test_no_listed_glyph_appears_in_chrome() -> None:
    files = chrome_files(STATIC)
    assert any(path.name == "index.html" for path in files)
    assert any(path.suffix == ".css" for path in files)
    assert sum(path.parent.name == "js" for path in files) > 20, "the scan lost js/"
    hits = glyph_hits(files)
    assert not hits, (
        "UI chrome draws with js/icons.js (spec gate 3, one icon set), not with "
        "glyphs or emoji: " + "; ".join(hits)
    )


@pytest.mark.parametrize("glyph", ["☰", "▸", "\N{SEEDLING}\N{VARIATION SELECTOR-16}", "↗"])
def test_the_glyph_guard_fires_on_a_synthetic_chrome_file(tmp_path: Path, glyph: str) -> None:
    """Guard the guard: a chrome file carrying a listed glyph is reported."""
    (tmp_path / "js").mkdir()
    (tmp_path / "css").mkdir()
    (tmp_path / "index.html").write_text("<button>Menu</button>\n", encoding="utf-8")
    (tmp_path / "js" / "sample.js").write_text(
        f'const label = el("span", "twisty", "{glyph}");\n', encoding="utf-8")
    hits = glyph_hits(chrome_files(tmp_path))
    assert hits and hits[0].startswith("sample.js:1:"), hits


def test_index_html_icons_name_vendored_icons_and_are_hidden() -> None:
    from tests.test_ui_vendor import ICON_NAMES

    markup = re.sub(r"<!--.*?-->", "", INDEX.read_text(encoding="utf-8"), flags=re.DOTALL)
    svgs = re.findall(r"<svg\b[^>]*>", markup)
    assert svgs, "index.html draws no static chrome icon"
    for tag in svgs:
        name = re.search(r'data-icon="([^"]+)"', tag)
        assert name and name.group(1) in ICON_NAMES, tag
        assert 'aria-hidden="true"' in tag and 'focusable="false"' in tag, tag
        assert re.search(r'class="[^"]*\bicon\b', tag), tag


def test_every_source_kind_has_an_icon_entry() -> None:
    """A new kind needs an icon, or its rows fall back to the generic ``file``."""
    text = (STATIC / "js" / "icons.js").read_text(encoding="utf-8")
    block = re.search(r"const SOURCE_ICONS = \{(?P<body>.*?)\};", text, re.DOTALL)
    assert block, "icons.js has no SOURCE_ICONS table"
    keys = set(re.findall(r"\b([a-z]+):\s*\"[a-z0-9-]+\"", block.group("body")))
    assert keys >= VALID_SOURCE_KINDS, sorted(VALID_SOURCE_KINDS - keys)
    assert keys == OLD_TABLE_KINDS, sorted(keys ^ OLD_TABLE_KINDS)


HARNESS = """
import { ICONS, ICON_ROOT } from "/static/vendor/lucide-icons.js";

/* A minimal DOM: just what icons.js may touch. */
class FakeNode {
  constructor(ns, tag) { this.ns = ns; this.tag = tag; this.attrs = {}; this.children = []; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { this.children.push(c); return c; }
  replaceChildren(...cs) { this.children = cs; }
}
const created = [];
globalThis.document = {
  createElementNS(ns, tag) { const n = new FakeNode(ns, tag); created.push(n); return n; },
  createElement() { throw new Error("icons.js must use createElementNS"); },
};

const {
  icon, checkIconParts, hydrateIcons, SOURCE_ICONS, CONTENT_TYPE_ICONS,
  sourceIconName, rowIconName, FALLBACK_ICON,
} = await import("/static/js/icons.js");

const SVG = "http://www.w3.org/2000/svg";

/* --- a decorative icon ------------------------------------------------- */
const menu = icon("menu");
eq(menu.ns, SVG, "svg in the SVG namespace");
eq(menu.tag, "svg", "root is <svg>");
for (const [k, v] of Object.entries(ICON_ROOT)) eq(menu.attrs[k], v, `root ${k}`);
eq(menu.attrs["aria-hidden"], "true", "decorative -> aria-hidden");
eq(menu.attrs.focusable, "false", "never a tab stop");
eq(menu.attrs["data-icon"], "menu", "names itself");
eq(menu.attrs.class, "icon", "the icon class");
eq("role" in menu.attrs, false, "decorative has no role");
eq(menu.children.map((c) => [c.tag, c.attrs]), ICONS.menu.map(([t, a]) => [t, a]),
   "children are the vendored parts, verbatim");
eq(menu.children.every((c) => c.ns === SVG), true, "children in the SVG namespace");

/* --- a labelled icon (icon-only control) -------------------------------- */
const close = icon("x", { label: "Close", className: "extra" });
eq(close.attrs.role, "img", "labelled -> role=img");
eq(close.attrs["aria-label"], "Close", "labelled -> its name");
eq("aria-hidden" in close.attrs, false, "labelled is not hidden");
eq(close.attrs.class, "icon extra", "extra class appended");

/* --- unknown names fail loudly ----------------------------------------- */
let threw = false;
try { icon("no-such-icon"); } catch (e) { threw = true; }
eq(threw, true, "an unknown icon name throws");

/* --- the allowlist, enforced on the way in ------------------------------ */
for (const name of Object.keys(ICONS)) {
  let ok = true;
  try { checkIconParts(ICONS[name]); } catch (e) { ok = false; }
  eq(ok, true, `vendored ${name} passes the allowlist`);
}
const BAD = [
  [["script", {}]],
  [["image", { href: "x.png" }]],
  [["path", { d: "M0 0", onload: "alert(1)" }]],
  [["path", { style: "fill:red" }]],
  [["path", { d: "url(javascript:alert(1))" }]],
  [["circle", { cx: "1", cy: "1", r: "1", fill: "red" }]],
  [["rect", { href: "#x" }]],
  [["path", { d: "M0 0" }, [["path", { d: "M1 1" }]]]],
  [],
  "not-a-list",
];
for (const parts of BAD) {
  let rejected = false;
  try { checkIconParts(parts); } catch (e) { rejected = true; }
  eq(rejected, true, `rejects ${JSON.stringify(parts)}`);
}

/* --- the maps ----------------------------------------------------------- */
eq(SOURCE_ICONS, {
  krisp: "mic", voice: "mic", slack: "message-square", gmail: "mail",
  calendar: "calendar", manual: "pen-line", vault: "sprout", jira: "ticket",
  github: "git-pull-request", applenotes: "sticky-note", notion: "notebook",
  screenshot: "camera", code: "code", web: "globe", social: "bookmark",
}, "SOURCE_ICONS is spec §2.9's Sources list");
eq(CONTENT_TYPE_ICONS, {
  note: "file-text", daily: "calendar-days", meeting: "mic", person: "user",
}, "CONTENT_TYPE_ICONS is spec §2.9's Content types list");
eq(Object.isFrozen(SOURCE_ICONS) && Object.isFrozen(CONTENT_TYPE_ICONS), true, "frozen");
for (const name of [...Object.values(SOURCE_ICONS), ...Object.values(CONTENT_TYPE_ICONS),
                    FALLBACK_ICON]) {
  eq(name in ICONS, true, `${name} is vendored`);
}
eq(FALLBACK_ICON, "file", "the fallback is file");

eq(sourceIconName("krisp"), "mic", "known kind");
eq(sourceIconName("carrier-pigeon"), "file", "unknown kind -> file");
eq(sourceIconName(null), "file", "no kind -> file");
eq(sourceIconName("toString"), "file", "no prototype keys");

eq(rowIconName({ source_kind: "gmail", content_type: "note" }), "mail", "a source wins");
eq(rowIconName({ source_kind: null, content_type: "daily" }), "calendar-days",
   "a vault note shows its content type");
eq(rowIconName({ source_kind: "vault", content_type: "meeting" }), "mic",
   "the substituted vault kind shows its content type too");
eq(rowIconName({ source_kind: null }), "sprout", "a vault note of no known type: sprout");
eq(rowIconName({ source_kind: "vault", content_type: "odd" }), "sprout", "same for vault");
eq(rowIconName({ source_kind: "carrier-pigeon" }), "file", "unknown source -> file");
eq(rowIconName(null), "sprout", "no row at all reads as a vault note");

/* --- hydrateIcons fills static placeholders ------------------------------ */
const slot = new FakeNode(SVG, "svg");
slot.setAttribute("data-icon", "search");
slot.setAttribute("class", "icon search-glyph");
slot.setAttribute("aria-hidden", "true");
const unknown = new FakeNode(SVG, "svg");
unknown.setAttribute("data-icon", "nope");
const root = { querySelectorAll: (sel) => (sel === "svg[data-icon]" ? [slot, unknown] : []) };
let hydrateThrew = false;
try { hydrateIcons(root); } catch (e) { hydrateThrew = true; }
eq(hydrateThrew, true, "an unknown placeholder name throws");
eq(slot.children.map((c) => c.tag), ICONS.search.map(([t]) => t), "placeholder filled");
eq(slot.attrs.viewBox, ICON_ROOT.viewBox, "root attrs applied");
eq(slot.attrs.class, "icon search-glyph", "its own class kept");
hydrateIcons({ querySelectorAll: () => [slot] });
eq(slot.children.length, ICONS.search.length, "hydrating twice does not duplicate");

finish();
"""


def test_icons_module_behaves(tmp_path: Path) -> None:
    result = run_harness(tmp_path, HARNESS)
    assert result.returncode == 0, result.stderr or result.stdout
    assert result.stdout.strip() == "ok"
