"""The vendored static files under ``static/vendor/`` are exactly upstream's (U2-02, spec §2.9).

``scripts/vendor_static.py`` writes four d3 modules (``d3-force`` and the three it
imports), a generated Lucide icon module, their licences and ``SOURCE.txt``. These
tests pin what shipped:

* The upstream SHA-256s and npm integrities are **literals in this file**, not read
  from ``SOURCE.txt``. Editing a vendored file and ``SOURCE.txt`` together still fails.
* ``d3-force.js`` differs from upstream by the three recorded specifier rewrites and
  nothing else: undoing them gives upstream's bytes back.
* No vendored file names a network or code-evaluation API, imports anything outside
  ``/static/vendor/``, or needs the offline scan's ``www.w3.org`` exemption.
* The icon module holds only a fixed set of SVG elements and attributes.
* Under node, a seeded four-node simulation gives the same positions twice.

``scripts/vendor_static.py --verify`` re-downloads everything and compares bytes;
that needs the network, so it is a maintainer step, not a test.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from brain.ui.app import static_dir
from tests.test_ui_security import _client, _context
from tests.test_ui_static_assets import _import_specifiers

pytestmark = pytest.mark.nodb

VENDOR = Path(str(static_dir())) / "vendor"
SOURCE = VENDOR / "SOURCE.txt"

#: npm's ``dist.integrity`` for each pinned tarball.
INTEGRITY = {
    "d3-force@3.0.1": (
        "sha512-kAaaHLFebBYwgi5cYBXAI8vKrQFMCD2MEswj2QuPKKbdU1wYLc8WXtS7O8F/b6POCIe3gJjY6hkDstHi1yMETQ=="
    ),
    "d3-quadtree@3.0.2": (
        "sha512-9Lu9mqJKRbIk0d6mKDjpvPURaPdwHVK5CYbcdd0/4vBgz4ldz/7TIOse3kNERsByGNfld58KEco507AztJWyTQ=="
    ),
    "d3-dispatch@3.0.2": (
        "sha512-sAzH4Y4nsLo8eSqw5jKiZt+LU2wZmL/qS+OkxQGjhwazB/D7TY34R/QK1eshfGr7cZEKymKZ/Haem7m+lu98Sg=="
    ),
    "d3-timer@3.0.2": (
        "sha512-1Il1aliroVSErrv5aulRBxAY+7+DnaoLIWGd1C6SsBTWDeobWiP/V69vwb8vT6abR1kKwaNe1196pmaQ1fK90A=="
    ),
    "lucide-static@1.89.0": (
        "sha512-bYYyGCTr49WMpv920sv8hs1YyQquQBi5gnNMfozJXJaSl4N2K7Qa0VYgOYXgar2rqZuIVy3vwB+JY7hXSOXmqw=="
    ),
}

#: SHA-256 of upstream's ``dist/<name>.mjs`` in each tarball.
UPSTREAM_MJS = {
    "d3-force": "0e7bcd5a4af8c75bc5c8f9f463d1f5323641ceb06c7c47baf5956b246c606595",
    "d3-quadtree": "cf27b601d872f5765a7a3666d4f2ffeb3046eb5cd424b5caae2efbaa1c567cfd",
    "d3-dispatch": "054adf3317a28a0e66aedac190b309a6f9d1bb99a862c08f8ae0b64363fc3162",
    "d3-timer": "efd5b699010e3b6ebd8e18c063945c79fdca1b2dfce288f234dd8842eedf5f50",
}

#: SHA-256 of each upstream ``LICENSE``, shipped byte for byte as ``<name>.LICENSE.txt``.
#: The four d3 licences are the same file.
D3_LICENSE = "2a6d2d5f32ba0b755ddbc1c833f766e30cdbe6ebe9a6d4e3e24427721f0b63d3"
UPSTREAM_LICENSE = {
    "d3-force.LICENSE.txt": D3_LICENSE,
    "d3-quadtree.LICENSE.txt": D3_LICENSE,
    "d3-dispatch.LICENSE.txt": D3_LICENSE,
    "d3-timer.LICENSE.txt": D3_LICENSE,
    "lucide-static.LICENSE.txt": (
        "b495047bd93a9b06913511076f504daba17d5bbeb3e0650f3bb53a4220329c57"
    ),
}

#: The generated icon module. Regenerate with the script; a change here is a review.
LUCIDE_ICONS_SHA256 = "775b7dd330c9455fbcdd648b12b4f8604b8740b0e06fce6985eeeb9f789bf1d5"

#: The only change made to upstream code: ``d3-force.mjs``'s three bare specifiers.
REWRITES = (
    ("from 'd3-quadtree';", "from '/static/vendor/d3-quadtree.js';"),
    ("from 'd3-dispatch';", "from '/static/vendor/d3-dispatch.js';"),
    ("from 'd3-timer';", "from '/static/vendor/d3-timer.js';"),
)

SHIPPED = {
    "SOURCE.txt",
    "d3-force.js", "d3-quadtree.js", "d3-dispatch.js", "d3-timer.js",
    "lucide-icons.js",
    *UPSTREAM_LICENSE,
}

#: Spec §2.9's complete icon list for this round (``mic`` is listed twice there).
ICON_NAMES = frozenset({
    "menu", "sun", "moon", "search", "x", "plus", "chevron-left", "chevron-right",
    "chevron-down", "circle-dot", "panel-left", "panel-right", "copy", "arrow-left",
    "arrow-up-right", "folder", "folder-open", "folder-input", "trash-2", "tag", "tags",
    "calendar-range", "info", "circle-alert", "circle-check", "loader-circle",
    "file-text", "calendar-days", "mic", "user",
    "message-square", "mail", "calendar", "pen-line", "sprout", "ticket",
    "git-pull-request", "sticky-note", "notebook", "camera", "code", "globe", "bookmark",
    "file",
    "waypoints", "list-tree", "link", "arrow-down-left",
    "zoom-in", "zoom-out", "maximize", "list", "refresh-cw", "maximize-2", "scan-search",
    "grid-3x3",
    "upload", "inbox", "history", "send",
})

#: Every element and attribute an icon may carry. Nothing that can run, link or load.
ICON_ATTRS = {
    "path": {"d"},
    "circle": {"cx", "cy", "r", "fill"},
    "rect": {"x", "y", "width", "height", "rx", "ry"},
    "line": {"x1", "y1", "x2", "y2"},
    "polyline": {"points"},
    "polygon": {"points"},
    "ellipse": {"cx", "cy", "rx", "ry"},
}
ICON_ROOT = {
    "viewBox": "0 0 24 24", "fill": "none", "stroke": "currentColor",
    "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round",
}
_GEOMETRY = re.compile(r"[-+0-9.,eE \tMmLlHhVvCcSsQqTtAaZz]+")

BANNED = (
    "fetch", "XMLHttpRequest", "WebSocket", "eval", "Function(", "importScripts",
    "sendBeacon",
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(name: str) -> bytes:
    return (VENDOR / name).read_bytes()


def _source_hashes(section: str) -> dict[str, str]:
    """``{name: sha256}`` from the ``SOURCE.txt`` section headed ``section``."""
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    start = lines.index(section) + 1
    found: dict[str, str] = {}
    for line in lines[start:]:
        match = re.fullmatch(r"  ([0-9a-f]{64})  (\S+)", line)
        if match is None:
            break
        found[match.group(2)] = match.group(1)
    return found


def test_the_vendor_directory_ships_exactly_the_recorded_files() -> None:
    present = {path.name for path in VENDOR.iterdir() if path.is_file()}
    assert present == SHIPPED, (
        f"static/vendor/ holds {sorted(present - SHIPPED)} unrecorded and lacks "
        f"{sorted(SHIPPED - present)}. Every vendored file is pinned here."
    )


def test_unmodified_modules_and_licences_are_upstream_bytes() -> None:
    for name in ("d3-quadtree", "d3-dispatch", "d3-timer"):
        assert _sha256(_read(f"{name}.js")) == UPSTREAM_MJS[name], name
    for name, digest in UPSTREAM_LICENSE.items():
        assert _sha256(_read(name)) == digest, name


def test_undoing_the_recorded_rewrite_reproduces_upstream_d3_force() -> None:
    shipped = _read("d3-force.js").decode("utf-8")
    restored = shipped
    for original, rewritten in REWRITES:
        assert shipped.count(rewritten) == 1, f"{rewritten!r} is not in d3-force.js once"
        restored = restored.replace(rewritten, original)
    assert _sha256(restored.encode("utf-8")) == UPSTREAM_MJS["d3-force"], (
        "d3-force.js differs from upstream by more than the three recorded rewrites"
    )


def test_the_icon_module_is_the_reviewed_generation() -> None:
    assert _sha256(_read("lucide-icons.js")) == LUCIDE_ICONS_SHA256, (
        "lucide-icons.js changed. Regenerate it with scripts/vendor_static.py and "
        "update LUCIDE_ICONS_SHA256 in the same reviewed change."
    )


def test_source_txt_records_every_shipped_hash() -> None:
    recorded = _source_hashes("Shipped files, SHA-256:")
    actual = {name: _sha256(_read(name)) for name in SHIPPED - {"SOURCE.txt"}}
    assert recorded == actual


def test_source_txt_records_the_pinned_integrities_and_upstream_hashes() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    for package, integrity in INTEGRITY.items():
        assert f"{package}  {integrity}" in text, package
    upstream = _source_hashes("Upstream inputs, SHA-256:")
    for name, digest in UPSTREAM_MJS.items():
        version = next(key for key in INTEGRITY if key.startswith(f"{name}@"))
        assert upstream[f"{version}/package/dist/{name}.mjs"] == digest, name


def test_the_script_pins_the_same_integrities() -> None:
    from tests.test_vendor_static_script import vendor

    pinned = {f"{pin.name}@{pin.version}": pin.integrity for pin in vendor.PINS}
    assert pinned == INTEGRITY
    assert frozenset(vendor.ICONS) == ICON_NAMES
    assert vendor.REWRITES == REWRITES


@pytest.mark.parametrize("name", sorted(n for n in SHIPPED if n.endswith(".js")))
def test_vendored_code_names_no_network_or_eval_api(name: str) -> None:
    text = _read(name).decode("utf-8")
    found = [token for token in BANNED if token in text]
    assert not found, f"{name} contains {found}"


@pytest.mark.parametrize("name", sorted(SHIPPED))
def test_vendored_files_do_not_lean_on_the_w3_exemption(name: str) -> None:
    assert "www.w3.org" not in _read(name).decode("utf-8"), name


@pytest.mark.parametrize("name", sorted(n for n in SHIPPED if n.endswith(".js")))
def test_vendored_imports_stay_inside_the_vendor_directory(name: str) -> None:
    for specifier in _import_specifiers(_read(name).decode("utf-8")):
        assert specifier.startswith("/static/vendor/"), f"{name} imports {specifier!r}"
        assert ".." not in specifier, f"{name} imports {specifier!r}"


def test_the_licences_name_their_terms() -> None:
    for name in UPSTREAM_LICENSE:
        text = _read(name).decode("utf-8")
        assert "Permission to use, copy, modify, and/or distribute" in text, name
    lucide = _read("lucide-static.LICENSE.txt").decode("utf-8")
    assert "ISC License" in lucide
    # The Feather-derived icons (x, plus, search, ...) carry MIT terms too.
    assert "The MIT License (MIT)" in lucide


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
@pytest.mark.parametrize("name", sorted(n for n in SHIPPED if n.endswith(".js")))
def test_the_app_serves_vendored_modules_as_javascript(name: str, tmp_path: Path) -> None:
    """A module script with any other MIME type is refused by the browser."""
    response = _client(_context(tmp_path)).get(f"/static/vendor/{name}")
    assert response.status_code == 200, name
    assert response.headers["content-type"].startswith("text/javascript"), (
        response.headers["content-type"]
    )
    assert response.content == _read(name)


# ------------------------------------------------------------------ node runtime --

_HOOKS = """
const ROOT = %s;
export async function resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("/static/")) {
    return { url: new URL(specifier.slice("/static/".length), ROOT).href,
             format: "module", shortCircuit: true };
  }
  return nextResolve(specifier, context);
}
"""
_REGISTER = """
import { register } from "node:module";
register(%s);
"""
_HARNESS = """
import { forceSimulation, forceManyBody, forceLink, forceCenter, forceCollide }
  from "/static/vendor/d3-force.js";
import { ICONS, ICON_ROOT } from "/static/vendor/lucide-icons.js";

function lcg(seed) {
  let s = seed >>> 0;
  return () => ((s = (1664525 * s + 1013904223) >>> 0) / 4294967296);
}

function run() {
  // Two nodes start coincident so the engine's jiggle (its random source) is used.
  const nodes = [{ id: "a", x: 0, y: 0 }, { id: "b", x: 0, y: 0 }, { id: "c" }, { id: "d" }];
  const links = [{ source: "a", target: "b" }, { source: "b", target: "c" },
                 { source: "c", target: "d" }];
  const sim = forceSimulation(nodes).randomSource(lcg(42)).stop()
    .force("charge", forceManyBody())
    .force("link", forceLink(links).id((n) => n.id))
    .force("collide", forceCollide(8))
    .force("center", forceCenter(0, 0));
  sim.tick(300);
  return nodes.map((n) => [n.id, n.x, n.y]);
}

function deepFrozen(value) {
  if (value === null || typeof value !== "object") return true;
  return Object.isFrozen(value) && Object.values(value).every(deepFrozen);
}

console.log(JSON.stringify({
  first: run(), second: run(),
  icons: ICONS, root: ICON_ROOT, frozen: deepFrozen(ICONS) && deepFrozen(ICON_ROOT),
}));
"""


def _node() -> str:
    node = shutil.which("node")
    if node is None:  # pragma: no cover — environment-dependent
        pytest.skip("node is required for the vendored-module runtime harness")
    return node


@pytest.fixture(scope="module")
def runtime(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Import the shipped modules under node, resolving ``/static/`` to the package tree."""
    work = tmp_path_factory.mktemp("vendor-node")
    root = Path(str(static_dir())).as_uri() + "/"
    (work / "hooks.mjs").write_text(_HOOKS % json.dumps(root), encoding="utf-8")
    hooks_url = (work / "hooks.mjs").as_uri()
    (work / "register.mjs").write_text(_REGISTER % json.dumps(hooks_url), encoding="utf-8")
    (work / "harness.mjs").write_text(_HARNESS, encoding="utf-8")
    result = subprocess.run(
        [_node(), "--import", (work / "register.mjs").as_uri(), str(work / "harness.mjs")],
        capture_output=True, text=True, check=False, timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    loaded: dict[str, Any] = json.loads(result.stdout)
    return loaded


def test_a_seeded_simulation_is_repeatable(runtime: dict[str, Any]) -> None:
    first, second = runtime["first"], runtime["second"]
    assert first == second, "the same seed gave different positions"
    a, b = first[0], first[1]
    assert (a[1], a[2]) != (b[1], b[2]), "coincident nodes were never separated"
    for _, x, y in first:
        assert isinstance(x, float) and isinstance(y, float)


def test_the_icon_module_holds_every_listed_icon_and_nothing_else(
    runtime: dict[str, Any],
) -> None:
    assert set(runtime["icons"]) == ICON_NAMES
    assert runtime["root"] == ICON_ROOT
    assert runtime["frozen"], "ICONS or ICON_ROOT can be mutated at run time"


def test_icons_use_only_the_allowed_elements_and_attributes(
    runtime: dict[str, Any],
) -> None:
    for name, elements in runtime["icons"].items():
        assert elements, f"{name} draws nothing"
        for tag, attrs in elements:
            assert tag in ICON_ATTRS, f"{name}: <{tag}> is not allowed"
            assert set(attrs) <= ICON_ATTRS[tag], f"{name}: <{tag}> {sorted(attrs)}"
            for key, value in attrs.items():
                if key == "fill":
                    assert value == "currentColor", f"{name}: fill={value!r}"
                else:
                    assert _GEOMETRY.fullmatch(value), f"{name}: {key}={value!r}"
