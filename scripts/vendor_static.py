"""Vendor d3-force (and the three d3 modules it imports) and a Lucide icon subset.

Maintainer tool, standard library only, run by hand (spec U2-02 §2.9)::

    python scripts/vendor_static.py           # download, verify, write static/vendor/
    python scripts/vendor_static.py --verify  # download again and compare bytes

Every tarball is pinned by version and npm ``sha512`` integrity. From the d3 packages
it takes ``dist/<name>.mjs`` and ``LICENSE``. It ships each module as ``<name>.js``
(served as ``text/javascript``) and changes one thing: the three bare specifiers in
``d3-force.mjs`` become ``/static/vendor/<name>.js``. From ``lucide-static`` it reads
the listed icon SVGs and writes their geometry into ``lucide-icons.js`` as frozen
data. A listed icon that is missing, or one that uses any element, attribute or
value outside a small allowlist, stops the run. ``SOURCE.txt`` records the versions,
integrities, upstream and shipped SHA-256s, the rewrite, the licences and how to
update. ``tests/test_ui_vendor.py`` pins the result.

To update: edit ``PINS`` (version and integrity from the registry's
``dist.integrity``) or ``ICONS``, run the script, update the literals in
``tests/test_ui_vendor.py``, and review the diff.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import io
import json
import re
import sys
import tarfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from typing import IO, Any

REGISTRY_HOST = "registry.npmjs.org"
REGISTRY_PREFIX = f"https://{REGISTRY_HOST}/"
FETCH_TIMEOUT_S = 60
VENDOR_DIR = Path(__file__).resolve().parent.parent / "src" / "brain" / "ui" / "static" / "vendor"


class VendorError(Exception):
    """A pinned input failed a check; nothing was written."""


@dataclass(frozen=True)
class Pin:
    """One npm tarball, pinned by version and integrity."""

    name: str
    version: str
    integrity: str

    @property
    def tarball(self) -> str:
        """The registry path, without a scheme (``SOURCE.txt`` stays URL-free)."""
        return f"{REGISTRY_HOST}/{self.name}/-/{self.name}-{self.version}.tgz"

    @property
    def url(self) -> str:
        return f"https://{self.tarball}"


D3_NAMES = ("d3-force", "d3-quadtree", "d3-dispatch", "d3-timer")
LUCIDE = "lucide-static"

PINS = (
    Pin("d3-force", "3.0.1", "sha512-kAaaHLFebBYwgi5cYBXAI8vKrQFMCD2MEswj2QuPKKbdU1wYLc8WXtS7O8F/b6POCIe3gJjY6hkDstHi1yMETQ=="),  # noqa: E501
    Pin("d3-quadtree", "3.0.2", "sha512-9Lu9mqJKRbIk0d6mKDjpvPURaPdwHVK5CYbcdd0/4vBgz4ldz/7TIOse3kNERsByGNfld58KEco507AztJWyTQ=="),  # noqa: E501
    Pin("d3-dispatch", "3.0.2", "sha512-sAzH4Y4nsLo8eSqw5jKiZt+LU2wZmL/qS+OkxQGjhwazB/D7TY34R/QK1eshfGr7cZEKymKZ/Haem7m+lu98Sg=="),  # noqa: E501
    Pin("d3-timer", "3.0.2", "sha512-1Il1aliroVSErrv5aulRBxAY+7+DnaoLIWGd1C6SsBTWDeobWiP/V69vwb8vT6abR1kKwaNe1196pmaQ1fK90A=="),  # noqa: E501
    Pin(LUCIDE, "1.89.0", "sha512-bYYyGCTr49WMpv920sv8hs1YyQquQBi5gnNMfozJXJaSl4N2K7Qa0VYgOYXgar2rqZuIVy3vwB+JY7hXSOXmqw=="),  # noqa: E501
)

#: Spec §2.9's complete list for this round, sorted. A wave PR that needs another
#: icon stops and tells the coordinator: this list and the test's literals are PR-L's.
ICONS = tuple(sorted({
    # chrome
    "menu", "sun", "moon", "search", "x", "plus", "chevron-left", "chevron-right",
    "chevron-down", "circle-dot", "panel-left", "panel-right", "copy", "arrow-left",
    "arrow-up-right", "folder", "folder-open", "folder-input", "trash-2", "tag", "tags",
    "calendar-range", "info", "circle-alert", "circle-check", "loader-circle",
    # content types
    "file-text", "calendar-days", "mic", "user",
    # sources (mic covers krisp and voice)
    "message-square", "mail", "calendar", "pen-line", "sprout", "ticket",
    "git-pull-request", "sticky-note", "notebook", "camera", "code", "globe", "bookmark",
    "file",
    # rail cards
    "waypoints", "list-tree", "link", "arrow-down-left",
    # graph
    "zoom-in", "zoom-out", "maximize", "list", "refresh-cw", "maximize-2", "scan-search",
    "grid-3x3",
    # ingest and agent
    "upload", "inbox", "history", "send",
}))

#: The only change to upstream code. Each original must occur exactly once.
REWRITES = (
    ("from 'd3-quadtree';", "from '/static/vendor/d3-quadtree.js';"),
    ("from 'd3-dispatch';", "from '/static/vendor/d3-dispatch.js';"),
    ("from 'd3-timer';", "from '/static/vendor/d3-timer.js';"),
)
_BARE_IMPORT = re.compile(r"""from\s+['"](?!/static/vendor/)[^'"]+['"]""")

_SVG_NS = "{http://www.w3.org/2000/svg}"
#: Lucide's root attributes. Every icon must carry exactly these; icons.js applies them.
ICON_ROOT = {
    "viewBox": "0 0 24 24", "fill": "none", "stroke": "currentColor",
    "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round",
}
#: Root attributes that are dropped: presentation only, set by icons.js.
_ROOT_DROPPED = {"class", "width", "height"}
#: The only elements and attributes an icon may draw with. Nothing runs, links or loads.
ICON_ATTRS = {
    "path": frozenset({"d"}),
    "circle": frozenset({"cx", "cy", "r", "fill"}),
    "rect": frozenset({"x", "y", "width", "height", "rx", "ry"}),
    "line": frozenset({"x1", "y1", "x2", "y2"}),
    "polyline": frozenset({"points"}),
    "polygon": frozenset({"points"}),
    "ellipse": frozenset({"cx", "cy", "rx", "ry"}),
}
_GEOMETRY = re.compile(r"[-+0-9.,eE \tMmLlHhVvCcSsQqTtAaZz]+")

Element = tuple[str, dict[str, str]]
Fetch = Callable[[str], bytes]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def integrity_of(data: bytes) -> str:
    """npm's Subresource-Integrity string for ``data``."""
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode("ascii")


def _redirect_header(headers: Message) -> str | None:
    """The header urllib takes a redirect target from: ``Location`` when present,
    even empty, else ``URI``; ``None`` with neither. Presence, not value, as urllib
    decides it, for every 3xx whether urllib follows it or not."""
    for name in ("Location", "URI"):
        if name in headers:
            return name
    return None


def _redirect_refused(
    code: int, source: str, target: str | None, header: str | None
) -> VendorError:
    """The one message every refused 3xx carries, followed or not by urllib.

    ``header`` names where ``target`` came from (see :func:`_redirect_header`): a
    ``URI`` target is labelled as such; with neither header it says so.
    """
    if header is None:
        where = "no Location/URI"
    elif header == "URI":
        where = f"{target!r} (URI header)"
    else:
        where = repr(target)
    return VendorError(
        f"refusing redirect {code} from {source!r} to {where}: "
        "pinned tarballs are fetched directly, never through a redirect"
    )


def _printable(text: str) -> str:
    """``text`` with every non-printable character escaped (``\\x1b``, ``\\r``,
    ``\\u202e``): server-supplied text reaches the terminal as one inert line,
    never as an ANSI sequence, a carriage return or a bidi override. A backslash
    is doubled, so a literal ``\\x1b`` in the text never reads as an escaped ESC."""
    return "".join(
        "\\\\" if ch == "\\" else ch if ch.isprintable() else ascii(ch)[1:-1] for ch in text
    )


def _fetch_failed(source: str, why: str) -> VendorError:
    """The one message every other failed fetch carries: an HTTP error status, a
    network or TLS failure, a timeout, or a response cut short. ``main`` prints it
    as one line and exits 1; nothing has been written by then. ``why`` can carry
    server text (an HTTP reason phrase), so it is escaped."""
    return VendorError(f"fetch of {source!r} failed: {_printable(why)}")


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Fail on a followable 3xx (301/302/303/307/308) instead of following it.

    The registry serves pinned tarballs directly (200). A redirect would move the
    fetch to a host the prefix check never saw, so it stops the run; the sha512
    integrity check stays the backstop for the bytes themselves. Every other 3xx
    (300/304/305/306 and the rest, one with no Location, or one whose target
    urllib will not open) surfaces as an ``HTTPError``, which :func:`fetch_url`
    turns into the same refusal. A followable one whose target urllib cannot even
    parse (``http://[``) is refused the same way by :meth:`http_error_302`.
    """

    def http_error_302(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
    ) -> Any:  # typeshed: _UrlopenRet (Any) | None
        """urllib parses the target before :meth:`redirect_request` runs; a
        malformed one (``http://[``) raises ``ValueError`` there. Refuse it with the
        same message, naming the raw header value. Otherwise urllib's own handling
        stands: :meth:`redirect_request` refuses, or (no Location/URI) it returns
        ``None`` and the 3xx surfaces as the ``HTTPError`` :func:`fetch_url` refuses."""
        try:
            return super().http_error_302(req, fp, code, msg, headers)
        except ValueError as error:
            fp.close()
            header = _redirect_header(headers)
            target = headers.get(header) if header else None
            raise _redirect_refused(code, req.full_url, target, header) from error

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> None:
        # Raising skips urllib's own close of the response; close it here.
        fp.close()
        # ``newurl`` is urllib's resolution of the header _redirect_header names.
        raise _redirect_refused(code, req.full_url, newurl, _redirect_header(headers))


def fetch_url(url: str, *, allowed_prefix: str = REGISTRY_PREFIX) -> bytes:
    """Download ``url``: only from ``allowed_prefix`` (the npm registry over HTTPS),
    and never through a redirect.

    ``allowed_prefix`` exists for the tests, which serve from a local fake server.
    Proxies are deliberately left as urllib finds them (``*_proxy`` environment
    variables, or the system settings): a maintainer behind a proxy can still run
    the tool, and the prefix check, the HTTPS certificate check and the sha512 pins
    hold whichever way the bytes travel.
    """
    if not url.startswith(allowed_prefix):
        raise VendorError(f"refusing {url!r}: only {allowed_prefix} is fetched")
    opener = urllib.request.build_opener(_RefuseRedirects())
    try:
        with opener.open(url, timeout=FETCH_TIMEOUT_S) as response:
            data: bytes = response.read()
    except urllib.error.HTTPError as error:
        # Caught before URLError, its base class. The error owns the response.
        error.close()
        if 300 <= error.code < 400:
            header = _redirect_header(error.headers)
            target = error.headers.get(header) if header else None
            raise _redirect_refused(error.code, url, target, header) from error
        raise _fetch_failed(url, f"HTTP {error.code} {error.reason}") from error
    except urllib.error.URLError as error:
        raise _fetch_failed(url, str(error.reason)) from error
    except (OSError, http.client.HTTPException) as error:
        # OSError: a timeout or reset during the read. HTTPException: a response
        # cut short (IncompleteRead) or malformed.
        raise _fetch_failed(url, f"{type(error).__name__}: {error}") from error
    return data


def _download(pin: Pin, fetch: Fetch) -> tarfile.TarFile:
    data = fetch(pin.url)
    if integrity_of(data) != pin.integrity:
        raise VendorError(f"{pin.name}@{pin.version}: integrity mismatch")
    return tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")


def _member(archive: tarfile.TarFile, pin: Pin, path: str) -> bytes:
    try:
        handle = archive.extractfile(f"package/{path}")
    except KeyError:
        handle = None
    if handle is None:
        raise VendorError(f"{pin.name}@{pin.version}: package/{path} is missing")
    return handle.read()


def rewrite_d3_force(text: str) -> str:
    """Point d3-force's three bare imports at the vendored files; nothing else changes."""
    for original, rewritten in REWRITES:
        if text.count(original) != 1:
            raise VendorError(f"d3-force: {original!r} occurs {text.count(original)} times")
        text = text.replace(original, rewritten)
    leftover = _BARE_IMPORT.findall(text)
    if leftover:
        raise VendorError(f"d3-force: unrewritten imports {leftover}")
    return text


def parse_icon(name: str, svg: bytes) -> list[Element]:
    """The icon's child elements, each checked against the allowlist."""
    try:
        root = ET.fromstring(svg)  # noqa: S314 -- integrity-pinned input
    except (ET.ParseError, ValueError, LookupError) as exc:
        # Expat can reject a multibyte encoding (ValueError), while an unknown
        # or non-text codec fails during Python codec lookup (LookupError).
        raise VendorError(f"{name}: not well-formed SVG ({_printable(str(exc))})") from exc
    if root.tag != f"{_SVG_NS}svg":
        raise VendorError(f"{name}: root is {root.tag!r}")
    kept = {k: v for k, v in root.attrib.items() if k not in _ROOT_DROPPED}
    if kept != ICON_ROOT:
        raise VendorError(f"{name}: unexpected root attributes {kept}")
    elements: list[Element] = []
    for child in root:
        tag = child.tag.removeprefix(_SVG_NS)
        # Names are escaped: a foreign namespace URI can carry CR, LF or U+202E.
        # (Past these two checks tag and key are allowlisted plain names.)
        if tag not in ICON_ATTRS or len(child):
            raise VendorError(f"{name}: <{_printable(tag)}> is not an allowed leaf element")
        for key, value in child.attrib.items():
            if key not in ICON_ATTRS[tag]:
                raise VendorError(f"{name}: <{tag} {_printable(key)}> is not allowed")
            allowed = value == "currentColor" if key == "fill" else _GEOMETRY.fullmatch(value)
            if not allowed:
                raise VendorError(f"{name}: <{tag} {key}={value!r}> is not allowed")
        elements.append((tag, dict(child.attrib)))
    if not elements:
        raise VendorError(f"{name}: draws nothing")
    return elements


def render_icons(pin: Pin, icons: dict[str, list[Element]]) -> str:
    """``lucide-icons.js``: one frozen entry per icon, keys sorted."""
    lines = [
        f"// Generated by scripts/vendor_static.py from {pin.name} {pin.version}. Do not edit.",
        f"// Licence: see {pin.name}.LICENSE.txt (ISC; MIT for the Feather-derived icons).",
        "// Each icon is a list of [element, attributes] pairs drawn inside an <svg>",
        "// carrying ICON_ROOT. Data only: no element or attribute outside the allowlist.",
        "const icon = (parts) =>",
        "  Object.freeze(parts.map(([tag, attrs]) => Object.freeze([tag, Object.freeze(attrs)])));",
        "",
        f"export const ICON_ROOT = Object.freeze({json.dumps(ICON_ROOT)});",
        "",
        "export const ICONS = Object.freeze({",
    ]
    for name in sorted(icons):
        parts = json.dumps([[tag, attrs] for tag, attrs in icons[name]])
        lines.append(f"  {json.dumps(name)}: icon({parts}),")
    lines += ["});", ""]
    return "\n".join(lines)


def _render_source(
    pins: Sequence[Pin], upstream: dict[str, bytes], shipped: dict[str, bytes]
) -> str:
    lines = [
        "Vendored static files for brain ui (spec U2-02 section 2.9). Written by",
        "scripts/vendor_static.py; pinned by tests/test_ui_vendor.py. Do not edit by hand.",
        "",
        "Packages, npm integrity (tarballs fetched over HTTPS from the paths below):",
    ]
    lines += [f"  {pin.name}@{pin.version}  {pin.integrity}" for pin in pins]
    lines += [f"  {pin.tarball}" for pin in pins]
    lines += ["", "Upstream inputs, SHA-256:"]
    lines += [f"  {sha256(data)}  {name}" for name, data in sorted(upstream.items())]
    lines += ["", "Shipped files, SHA-256:"]
    lines += [f"  {sha256(data)}  {name}" for name, data in sorted(shipped.items())]
    lines += [
        "",
        "Changes from upstream:",
        "  d3-*.mjs ship as d3-*.js (served as text/javascript). d3-quadtree, d3-dispatch",
        "  and d3-timer are byte for byte. d3-force has exactly these replacements:",
    ]
    lines += [f"    {old}  ->  {new}" for old, new in REWRITES]
    lines += [
        "  lucide-icons.js is generated: the child elements of each listed icon's SVG,",
        "  checked against a fixed element and attribute allowlist. The root attributes",
        "  are checked to equal ICON_ROOT and are applied by the page, not stored per icon.",
        "  LICENSE files ship byte for byte as <package>.LICENSE.txt.",
        "",
        "Licences:",
        "  d3-force, d3-quadtree, d3-dispatch, d3-timer: ISC (Copyright 2010-2026 Mike Bostock).",
        "  lucide-static: ISC (Lucide Icons and Contributors); the icons it lists as",
        "  derived from Feather are also under MIT (Copyright 2013-present Cole Bemis).",
        "  ISC and MIT are permissive and compatible with this project's MIT licence. Both",
        "  require the copyright and permission notice to accompany copies: the",
        "  LICENSE.txt files above are shipped in the wheel beside the code they cover.",
        "",
        "Updating:",
        "  1. Edit PINS (version and the registry's dist.integrity) or ICONS in the script.",
        "  2. python scripts/vendor_static.py",
        "  3. Update the literals in tests/test_ui_vendor.py; run it and review the diff.",
        "  4. python scripts/vendor_static.py --verify",
        "",
    ]
    return "\n".join(lines)


def build(
    fetch: Fetch, *, pins: Sequence[Pin] = PINS, icons: Sequence[str] = ICONS
) -> dict[str, bytes]:
    """Every file ``static/vendor/`` should hold, by name. Writes nothing."""
    upstream: dict[str, bytes] = {}
    shipped: dict[str, bytes] = {}
    by_name = {pin.name: pin for pin in pins}
    for name in D3_NAMES:
        pin = by_name[name]
        with _download(pin, fetch) as archive:
            mjs = _member(archive, pin, f"dist/{name}.mjs")
            licence = _member(archive, pin, "LICENSE")
        upstream[f"{name}@{pin.version}/package/dist/{name}.mjs"] = mjs
        upstream[f"{name}@{pin.version}/package/LICENSE"] = licence
        if name == "d3-force":
            mjs = rewrite_d3_force(mjs.decode("utf-8")).encode("utf-8")
        shipped[f"{name}.js"] = mjs
        shipped[f"{name}.LICENSE.txt"] = licence
    pin = by_name[LUCIDE]
    parsed: dict[str, list[Element]] = {}
    with _download(pin, fetch) as archive:
        for name in icons:
            svg = _member(archive, pin, f"icons/{name}.svg")
            upstream[f"{LUCIDE}@{pin.version}/package/icons/{name}.svg"] = svg
            parsed[name] = parse_icon(name, svg)
        licence = _member(archive, pin, "LICENSE")
    upstream[f"{LUCIDE}@{pin.version}/package/LICENSE"] = licence
    shipped["lucide-icons.js"] = render_icons(pin, parsed).encode("utf-8")
    shipped[f"{LUCIDE}.LICENSE.txt"] = licence
    source = _render_source(pins, upstream, shipped)
    return {**shipped, "SOURCE.txt": source.encode("utf-8")}


def _differences(outputs: dict[str, bytes], dest: Path) -> list[str]:
    on_disk = {p.name for p in dest.iterdir() if p.is_file()} if dest.is_dir() else set()
    problems = [f"{name}: not expected" for name in sorted(on_disk - set(outputs))]
    for name, data in sorted(outputs.items()):
        path = dest / name
        if not path.is_file():
            problems.append(f"{name}: missing")
        elif path.read_bytes() != data:
            problems.append(f"{name}: differs from a fresh build")
    return problems


def main(
    argv: Sequence[str] | None = None,
    *,
    fetch: Fetch = fetch_url,
    dest: Path = VENDOR_DIR,
    pins: Sequence[Pin] = PINS,
    icons: Sequence[str] = ICONS,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verify", action="store_true",
                        help="download again and compare with static/vendor/; write nothing")
    args = parser.parse_args(argv)
    try:
        outputs = build(fetch, pins=pins, icons=icons)
    except VendorError as exc:
        print(f"vendor_static: {exc}", file=sys.stderr)
        return 1
    if args.verify:
        problems = _differences(outputs, dest)
        for problem in problems:
            print(f"vendor_static: {problem}", file=sys.stderr)
        return 1 if problems else 0
    dest.mkdir(parents=True, exist_ok=True)
    for path in dest.iterdir():
        if path.is_file() and path.name not in outputs:
            path.unlink()
    for name, data in outputs.items():
        (dest / name).write_bytes(data)
    print(f"vendor_static: wrote {len(outputs)} files to {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
