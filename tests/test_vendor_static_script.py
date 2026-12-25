"""``scripts/vendor_static.py``: the maintainer tool that writes ``static/vendor/`` (spec §2.9).

The script lives outside ``src/brain``, so it is loaded with :mod:`importlib.util`.
Every test here feeds it synthetic tarballs through an injected ``fetch``; nothing
touches the network. The shipped output is pinned separately by
``tests/test_ui_vendor.py``.
"""
from __future__ import annotations

import importlib.util
import io
import sys
import tarfile
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.nodb

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "vendor_static.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vendor_static", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # A dataclass resolves its annotations through sys.modules[cls.__module__].
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


vendor = _load()

FORCE = (
    "// synthetic d3-force\n"
    "import { quadtree } from 'd3-quadtree';\n"
    "import { dispatch } from 'd3-dispatch';\n"
    "import { timer } from 'd3-timer';\n"
    "export const force = 1;\n"
)
SVG = (
    '<!-- @license synthetic -->\n<svg class="lucide lucide-{name}" '
    'xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
    'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round">\n  {body}\n</svg>\n'
)
ICONS = ("alpha", "bravo")
BODIES = {
    "alpha": '<path d="M4 5h16" /><circle cx="7.5" cy="7.5" r=".5" fill="currentColor" />',
    "bravo": (
        '<rect width="18" height="18" x="3" y="3" rx="2" />'
        '<line x1="1" y1="2" x2="3" y2="4" />'
    ),
}


def _tarball(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(f"package/{name}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _fixture(
    *, force: str = FORCE, bodies: dict[str, str] | None = None
) -> tuple[tuple[object, ...], Callable[[str], bytes]]:
    """Synthetic pins plus a ``fetch`` that serves their tarballs by URL."""
    bodies = BODIES if bodies is None else bodies
    tarballs: dict[str, bytes] = {}
    pins = []
    for name in vendor.D3_NAMES:
        mjs = force if name == "d3-force" else f"export const {name.replace('-', '_')} = 1;\n"
        data = _tarball({f"dist/{name}.mjs": mjs.encode(), "LICENSE": b"ISC synthetic\n"})
        pin = vendor.Pin(name, "9.9.9", vendor.integrity_of(data))
        tarballs[pin.url] = data
        pins.append(pin)
    icons = {f"icons/{n}.svg": SVG.replace("{name}", n).replace("{body}", b).encode()
             for n, b in bodies.items()}
    data = _tarball({**icons, "LICENSE": b"ISC License synthetic\n"})
    pin = vendor.Pin("lucide-static", "9.9.9", vendor.integrity_of(data))
    tarballs[pin.url] = data
    pins.append(pin)
    return tuple(pins), tarballs.__getitem__


def test_build_writes_every_output() -> None:
    pins, fetch = _fixture()
    outputs = vendor.build(fetch, pins=pins, icons=ICONS)
    assert set(outputs) == {
        "d3-force.js", "d3-quadtree.js", "d3-dispatch.js", "d3-timer.js",
        "d3-force.LICENSE.txt", "d3-quadtree.LICENSE.txt", "d3-dispatch.LICENSE.txt",
        "d3-timer.LICENSE.txt", "lucide-icons.js", "lucide-static.LICENSE.txt", "SOURCE.txt",
    }
    force = outputs["d3-force.js"].decode()
    assert "from '/static/vendor/d3-quadtree.js';" in force
    assert "from 'd3-" not in force
    assert outputs["d3-timer.js"] == b"export const d3_timer = 1;\n"


def test_build_is_deterministic() -> None:
    pins, fetch = _fixture()
    assert vendor.build(fetch, pins=pins, icons=ICONS) == vendor.build(
        fetch, pins=pins, icons=ICONS
    )


def test_a_tampered_tarball_is_refused() -> None:
    pins, fetch = _fixture()

    def tampered(url: str) -> bytes:
        return fetch(url) + b"x"

    with pytest.raises(vendor.VendorError, match="integrity"):
        vendor.build(tampered, pins=pins, icons=ICONS)


def test_a_missing_icon_is_refused() -> None:
    pins, fetch = _fixture()
    with pytest.raises(vendor.VendorError, match="charlie"):
        vendor.build(fetch, pins=pins, icons=(*ICONS, "charlie"))


@pytest.mark.parametrize(
    "body",
    [
        '<script>alert(1)</script>',
        '<path d="M4 5h16" onclick="x()" />',
        '<a href="x"><path d="M1 1" /></a>',
        '<path d="url(#x)" />',
        '<circle cx="1" cy="1" r="1" fill="red" />',
        # Geometry-shaped value, so only the attribute allowlist can refuse it.
        '<path d="M4 5h16" opacity="0.5" />',
    ],
)
def test_icons_outside_the_allowlist_are_refused(body: str) -> None:
    pins, fetch = _fixture(bodies={"alpha": body, "bravo": BODIES["bravo"]})
    with pytest.raises(vendor.VendorError, match="alpha"):
        vendor.build(fetch, pins=pins, icons=ICONS)


def test_an_unexpected_svg_root_is_refused() -> None:
    pins, fetch = _fixture()
    original = fetch

    def odd_root(url: str) -> bytes:
        data = original(url)
        if "lucide" not in url:
            return data
        return _tarball({
            "icons/alpha.svg": SVG.replace('stroke-width="2"', 'stroke-width="3"')
            .replace("{name}", "alpha").replace("{body}", BODIES["alpha"]).encode(),
            "icons/bravo.svg": SVG.replace("{name}", "bravo")
            .replace("{body}", BODIES["bravo"]).encode(),
            "LICENSE": b"ISC License synthetic\n",
        })

    patched = tuple(
        vendor.Pin(p.name, p.version, vendor.integrity_of(odd_root(p.url))) for p in pins
    )
    by_url = {p.url: odd_root(p.url) for p in pins}
    with pytest.raises(vendor.VendorError, match="alpha"):
        vendor.build(by_url.__getitem__, pins=patched, icons=ICONS)


@pytest.mark.parametrize(
    "force",
    [
        FORCE.replace("import { timer } from 'd3-timer';\n", ""),
        FORCE + "import { other } from 'd3-quadtree';\n",
        FORCE + "import { x } from 'd3-color';\n",
    ],
)
def test_the_rewrite_requires_exactly_the_three_specifiers(force: str) -> None:
    pins, fetch = _fixture(force=force)
    with pytest.raises(vendor.VendorError, match="d3-force"):
        vendor.build(fetch, pins=pins, icons=ICONS)


def test_the_icon_module_is_frozen_data_in_one_line_per_icon() -> None:
    pins, fetch = _fixture()
    module = vendor.build(fetch, pins=pins, icons=ICONS)["lucide-icons.js"].decode()
    assert 'export const ICONS = Object.freeze({' in module
    assert '  "alpha": icon([["path", {"d": "M4 5h16"}], ["circle", ' in module
    assert "www.w3.org" not in module
    assert "http" not in module


def test_source_txt_records_hashes_and_carries_no_url_scheme() -> None:
    pins, fetch = _fixture()
    outputs = vendor.build(fetch, pins=pins, icons=ICONS)
    source = outputs["SOURCE.txt"].decode()
    for name, data in outputs.items():
        if name != "SOURCE.txt":
            assert f"  {vendor.sha256(data)}  {name}\n" in source, name
    for pin in pins:
        assert f"{pin.name}@{pin.version}  {pin.integrity}" in source
    assert "://" not in source


def test_main_writes_then_verifies(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pins, fetch = _fixture()
    assert vendor.main([], fetch=fetch, dest=tmp_path, pins=pins, icons=ICONS) == 0
    assert vendor.main(["--verify"], fetch=fetch, dest=tmp_path, pins=pins, icons=ICONS) == 0

    (tmp_path / "d3-timer.js").write_bytes(b"edited\n")
    (tmp_path / "stray.js").write_bytes(b"\n")
    assert vendor.main(["--verify"], fetch=fetch, dest=tmp_path, pins=pins, icons=ICONS) == 1
    err = capsys.readouterr().err
    assert "d3-timer.js" in err
    assert "stray.js" in err


def test_main_write_removes_stale_files(tmp_path: Path) -> None:
    pins, fetch = _fixture()
    (tmp_path / "stale.js").write_bytes(b"\n")
    assert vendor.main([], fetch=fetch, dest=tmp_path, pins=pins, icons=ICONS) == 0
    assert not (tmp_path / "stale.js").exists()


def test_fetch_url_refuses_anything_but_the_npm_registry() -> None:
    with pytest.raises(vendor.VendorError, match="registry"):
        vendor.fetch_url("http://registry.npmjs.org/x.tgz")
    with pytest.raises(vendor.VendorError, match="registry"):
        vendor.fetch_url("https://example.org/x.tgz")


def test_the_pins_and_the_spec_list_agree() -> None:
    assert [pin.name for pin in vendor.PINS] == [*vendor.D3_NAMES, "lucide-static"]
    assert len(vendor.ICONS) == len(set(vendor.ICONS)) == 60
    assert tuple(sorted(vendor.ICONS)) == vendor.ICONS
