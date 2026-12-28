"""``scripts/vendor_static.py``: the maintainer tool that writes ``static/vendor/`` (spec §2.9).

The script lives outside ``src/brain``, so it is loaded with :mod:`importlib.util`.
Every test here feeds it synthetic tarballs through an injected ``fetch``, or
serves ``fetch_url`` from a loopback fake registry; nothing touches the network.
The shipped output is pinned separately by ``tests/test_ui_vendor.py``.
"""
from __future__ import annotations

import contextlib
import email.message
import http.server
import importlib.util
import inspect
import io
import re
import socket
import sys
import tarfile
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType, TracebackType
from typing import Any, ClassVar

import pytest
from pytest_mock import MockerFixture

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


# The pins are Any, not object: ``vendor`` is loaded at run time, so its ``Pin``
# has no static type here, and ``object`` hid every attribute from mypy.
def _fixture(
    *, force: str = FORCE, bodies: dict[str, str] | None = None
) -> tuple[tuple[Any, ...], Callable[[str], bytes]]:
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


_PROXY_VARS = ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy", "no_proxy")


@pytest.fixture(autouse=True)
def _no_proxies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Loopback traffic goes straight to the fake registry, whatever this machine's proxy.

    Every ``*_proxy`` variable is cleared, in both cases, and ``no_proxy=*`` is set:
    with any proxy variable present urllib reads ONLY the environment, so macOS's
    system proxy settings are not consulted either. ``fetch_url`` itself keeps
    honouring proxies (its docstring says why); only the tests opt out.
    """
    for name in _PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("no_proxy", "*")


def test_the_tests_see_no_proxy() -> None:
    proxies = urllib.request.getproxies()
    assert not {"http", "https", "all"} & proxies.keys(), proxies


HOSTILE_REASON = "Bad\x1b[31m\rRed"
MALFORMED_TARGET = "http://["  # urllib's parse raises ValueError("Invalid IPv6 URL")
# ESC, a C1 CSI, and U+202E's UTF-8 bytes (read back as Latin-1, so \x80 is C1).
HOSTILE_TARGET = "/x\x1b[2J\x9b31m\xe2\x80\xae"


class _FakeRegistry(http.server.BaseHTTPRequestHandler):
    """A local stand-in for the registry, recording every request path it answers.

    ``/ok`` is a direct 200. ``/hop/<code>`` answers that status with a Location of
    ``/ok`` (or of ``?to=`` when given); ``/uri/<code>`` with only a ``URI`` header
    of ``/ok``; ``/malformed/<code>?to=<header>`` and ``/hostile/<code>?to=<header>``
    send ``MALFORMED_TARGET`` or ``HOSTILE_TARGET`` in that header;
    ``/empty/<code>`` has an empty Location beside that URI header;
    ``/bare/<code>`` has neither. ``/short`` promises more bytes than
    it sends, then hangs up; ``/hostile`` is a 500 whose reason phrase is
    ``HOSTILE_REASON``; ``/stall`` sends part of its body, then goes quiet
    until the server shuts down.
    """

    hits: ClassVar[list[str]]
    released: ClassVar[threading.Event]

    def do_GET(self) -> None:  # noqa: N802 -- BaseHTTPRequestHandler's name
        self.hits.append(self.path)
        if self.path == "/ok":
            body = TARBALL_BYTES
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/hostile":
            # A reason phrase carrying an ANSI sequence and a bare carriage return.
            self.send_response(500, HOSTILE_REASON)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/stall":
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"part")
            self.wfile.flush()
            self.released.wait(timeout=10)
            return
        if self.path == "/short":
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"cut")
            self.close_connection = True
            return
        kind, _, rest = self.path.lstrip("/").partition("/")
        code, _, target = rest.partition("?to=")
        self.send_response(int(code))
        if kind == "hop":
            self.send_header("Location", target or "/ok")
        elif kind == "uri":
            self.send_header("URI", "/ok")
        elif kind == "empty":
            self.send_header("Location", "")
            self.send_header("URI", "/ok")
        elif kind in ("malformed", "hostile"):
            # ?to= names the header: Location or URI.
            value = MALFORMED_TARGET if kind == "malformed" else HOSTILE_TARGET
            self.send_header(target, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """Silent: the test output stays readable."""


TARBALL_BYTES = b"synthetic tarball bytes"


@contextlib.contextmanager
def _fake_registry() -> Iterator[tuple[str, list[str]]]:
    """Serve :class:`_FakeRegistry` on loopback; yields (base URL, hits)."""
    hits: list[str] = []
    released = threading.Event()
    handler = type("Handler", (_FakeRegistry,), {"hits": hits, "released": released})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/", hits
    finally:
        released.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_the_default_prefix_is_the_npm_registry_over_https() -> None:
    default = inspect.signature(vendor.fetch_url).parameters["allowed_prefix"].default
    assert default == vendor.REGISTRY_PREFIX == "https://registry.npmjs.org/"


def test_fetch_url_refuses_anything_but_the_npm_registry() -> None:
    """Every refused URL points at a loopback fake registry, so a broken guard
    dials only that server (and the test sees it) and never the internet."""
    with _fake_registry() as (base, hits):
        port = base.rsplit(":", 1)[1].rstrip("/")
        for url in (
            f"{base}x.tgz",
            f"https://127.0.0.1:{port}/x.tgz",
            f"https://registry.npmjs.org@127.0.0.1:{port}/x.tgz",
        ):
            with pytest.raises(vendor.VendorError, match=r"^refusing .* only https://registry"):
                vendor.fetch_url(url)

    assert hits == [], "a refused URL was fetched"


def test_fetch_url_returns_a_direct_200_unchanged() -> None:
    with _fake_registry() as (base, hits):
        data = vendor.fetch_url(f"{base}ok", allowed_prefix=base)

    assert data == TARBALL_BYTES
    assert hits == ["/ok"]


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_fetch_url_refuses_a_redirect_and_never_follows_it(code: int) -> None:
    with _fake_registry() as (base, hits), pytest.raises(
        vendor.VendorError,
        match=rf"^refusing redirect {code} from '{re.escape(base)}hop/{code}' "
        rf"to '{re.escape(base)}ok': .* never through a redirect",
    ):
        vendor.fetch_url(f"{base}hop/{code}", allowed_prefix=base)

    assert hits == [f"/hop/{code}"], "the redirect's target was requested"


@pytest.mark.parametrize(
    ("path", "code", "target"),
    [
        ("hop/300", 300, "'/ok'"),
        ("hop/304", 304, "'/ok'"),
        ("hop/305", 305, "'/ok'"),
        ("uri/300", 300, "'/ok' (URI header)"),
        ("bare/301", 301, "no Location/URI"),
        ("bare/302", 302, "no Location/URI"),
        # Present but empty, beside a URI header: still the Location (by presence).
        ("empty/300", 300, "''"),
        ("empty/304", 304, "''"),
    ],
)
def test_a_3xx_urllib_does_not_follow_gets_the_same_clean_refusal(
    path: str, code: int, target: str
) -> None:
    """urllib turns these into an ``HTTPError``; ``main`` catches only
    ``VendorError``, so without the translation they ended in a traceback."""
    with _fake_registry() as (base, hits), pytest.raises(
        vendor.VendorError,
        match=rf"^refusing redirect {code} from .* to {re.escape(target)}: .* never through",
    ) as caught:
        vendor.fetch_url(f"{base}{path}", allowed_prefix=base)

    assert hits == [f"/{path}"]
    # The HTTPError owns the response; the refusal closes it rather than leave
    # the socket to the garbage collector.
    assert caught.value.__cause__.fp.closed


@pytest.mark.parametrize("code", [404, 500])
def test_an_http_error_status_is_a_clean_fetch_failure_not_a_redirect(code: int) -> None:
    with _fake_registry() as (base, _hits), pytest.raises(
        vendor.VendorError, match=rf"^fetch of '{re.escape(base)}hop/{code}' failed: HTTP {code} "
    ) as caught:
        vendor.fetch_url(f"{base}hop/{code}", allowed_prefix=base)

    assert "redirect" not in str(caught.value)
    assert caught.value.__cause__.fp.closed  # the HTTPError owned the response


@contextlib.contextmanager
def _dead_base() -> Iterator[str]:
    """A loopback base URL nobody answers, its port held for the whole block.

    The socket is bound but never listens (a listening one, even with backlog 0,
    would complete the handshake). It stays bound until the block ends, so no
    other process can take the port between choosing it and connecting to it.
    Linux refuses the connect at once; macOS leaves it unanswered until the
    connect times out, so callers shorten ``FETCH_TIMEOUT_S``."""
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        yield f"http://127.0.0.1:{holder.getsockname()[1]}/"


def test_the_dead_port_stays_reserved_while_in_use() -> None:
    with _dead_base() as base, socket.socket() as rival:
        port = int(base.rsplit(":", 1)[1].rstrip("/"))
        with pytest.raises(OSError):
            rival.bind(("127.0.0.1", port))


# A failed connect's URLError reason: refused (Linux) or timed out (macOS).
UNREACHABLE = r"(\[Errno \d+\] Connection refused|timed out)"


def test_an_unreachable_port_is_a_clean_fetch_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vendor, "FETCH_TIMEOUT_S", 1.0)
    # The URL error's own reason, not urllib's "<urlopen error ...>" wrapping.
    with _dead_base() as base, pytest.raises(
        vendor.VendorError,
        match=rf"^fetch of '{re.escape(base)}ok' failed: {UNREACHABLE}$",
    ):
        vendor.fetch_url(f"{base}ok", allowed_prefix=base)


def test_a_response_cut_short_is_a_clean_fetch_failure() -> None:
    with _fake_registry() as (base, _hits), pytest.raises(
        vendor.VendorError, match=r"^fetch of .*/short' failed: IncompleteRead"
    ):
        vendor.fetch_url(f"{base}short", allowed_prefix=base)


def test_a_read_that_times_out_mid_body_is_a_clean_fetch_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A timeout (an OSError) raised by the READ, after the 200 arrived: the
    ``OSError`` half of the last except clause, which IncompleteRead never reaches."""
    # Long enough for headers on a loaded machine; the stall outlasts it anyway.
    monkeypatch.setattr(vendor, "FETCH_TIMEOUT_S", 1.5)
    with _fake_registry() as (base, _hits), pytest.raises(
        vendor.VendorError, match=r"^fetch of .*/stall' failed: TimeoutError: "
    ):
        vendor.fetch_url(f"{base}stall", allowed_prefix=base)


def test_a_followable_redirect_with_only_a_uri_header_names_it() -> None:
    """urllib follows URI as it does Location, resolving it against the request;
    the refusal says which header it came from."""
    with _fake_registry() as (base, _hits), pytest.raises(
        vendor.VendorError,
        match=rf"^refusing redirect 302 from .* to '{re.escape(base)}ok' \(URI header\): ",
    ):
        vendor.fetch_url(f"{base}uri/302", allowed_prefix=base)


def test_an_empty_location_is_still_the_location_urllib_follows() -> None:
    """urllib picks Location by presence, so an empty one beats a URI header and
    resolves to the request itself; the refusal must not name the URI header."""
    with _fake_registry() as (base, _hits), pytest.raises(
        vendor.VendorError,
        match=rf"^refusing redirect 302 from '{re.escape(base)}empty/302' "
        rf"to '{re.escape(base)}empty/302': ",
    ):
        vendor.fetch_url(f"{base}empty/302", allowed_prefix=base)


@pytest.mark.parametrize("header", ["Location", "URI"])
@pytest.mark.parametrize("code", [301, 302, 303, 307, 308, 300])
def test_a_malformed_redirect_target_gets_the_clean_refusal(code: int, header: str) -> None:
    """A 302's target is parsed by urllib before redirect_request; a malformed
    one raised a bare ValueError (a traceback). A 300's is never parsed."""
    label = " (URI header)" if header == "URI" else ""
    with _fake_registry() as (base, hits), pytest.raises(
        vendor.VendorError,
        match=rf"^refusing redirect {code} from '{re.escape(base)}malformed/{code}\?to={header}' "
        rf"to {re.escape(repr(MALFORMED_TARGET) + label)}: ",
    ) as caught:
        vendor.fetch_url(f"{base}malformed/{code}?to={header}", allowed_prefix=base)

    assert hits == [f"/malformed/{code}?to={header}"]
    # The dropped response is closed: the HTTPError's (300), or the one urllib
    # handed http_error_302 before its parse raised (302).
    cause = caught.value.__cause__
    if isinstance(cause, urllib.error.HTTPError):
        assert cause.fp.closed
    else:
        assert isinstance(cause, ValueError)
        assert _frame_local(caught.tb, "http_error_302", "fp").closed


def _frame_local(tb: TracebackType | None, function: str, name: str) -> Any:
    """``name`` as ``function`` held it, read from a traceback's frames."""
    while tb is not None:
        frame = tb.tb_frame
        if frame.f_code.co_name == function and name in frame.f_locals:
            return frame.f_locals[name]
        tb = tb.tb_next
    raise AssertionError(f"no {function} frame holding {name!r}")


@pytest.mark.parametrize("header", ["Location", "URI"])
@pytest.mark.parametrize("code", [302, 300])
def test_a_hostile_redirect_target_reaches_the_message_inert(code: int, header: str) -> None:
    with _fake_registry() as (base, _hits), pytest.raises(vendor.VendorError) as caught:
        vendor.fetch_url(f"{base}hostile/{code}?to={header}", allowed_prefix=base)

    message = str(caught.value)
    assert message.startswith(f"refusing redirect {code} "), message
    assert message.isprintable(), message
    assert ("(URI header)" in message) == (header == "URI"), message


def test_a_literal_backslash_escape_is_not_mistaken_for_an_escaped_character() -> None:
    real_esc = vendor._fetch_failed("https://x/y.tgz", "a\x1bb")
    literal = vendor._fetch_failed("https://x/y.tgz", "a\\x1bb")

    assert str(real_esc).endswith(r"failed: a\x1bb")
    assert str(literal).endswith(r"failed: a\\x1bb")
    assert str(real_esc) != str(literal)


@pytest.mark.parametrize("encoding", ["utf-7", "nonesuch", "rot13", "idna"])
def test_an_svg_declaring_an_unsupported_encoding_is_a_clean_error(encoding: str) -> None:
    declaration = f'<?xml version="1.0" encoding="{encoding}"?>'
    body = SVG.replace("{name}", "alpha").replace("{body}", BODIES["alpha"])
    svg = (declaration + body).encode()

    with pytest.raises(vendor.VendorError, match=r"^alpha: not well-formed SVG \(") as caught:
        vendor.parse_icon("alpha", svg)

    assert str(caught.value).isprintable()


@pytest.mark.parametrize(
    ("child", "shown"),
    [
        # A foreign namespace carries CR, LF and U+202E into the element name...
        ('<path xmlns="urn:x&#13;&#10;&#x202e;" d="M0"/>', r"<{urn:x\r\n\u202e}path>"),
        # ...or into an attribute name.
        ('<path xmlns:e="urn:&#x202e;&#13;" e:d="M0"/>', r"<path {urn:\u202e\r}d>"),
    ],
)
def test_hostile_svg_names_reach_the_icon_error_escaped(child: str, shown: str) -> None:
    svg = SVG.replace("{name}", "alpha").replace("{body}", child).encode()

    with pytest.raises(vendor.VendorError) as caught:
        vendor.parse_icon("alpha", svg)

    assert shown in str(caught.value)
    assert str(caught.value).isprintable()


def test_a_hostile_reason_phrase_reaches_the_message_escaped() -> None:
    with _fake_registry() as (base, _hits), pytest.raises(vendor.VendorError) as caught:
        vendor.fetch_url(f"{base}hostile", allowed_prefix=base)

    message = str(caught.value)
    assert message.endswith(r"failed: HTTP 500 Bad\x1b[31m\rRed"), message
    assert "\x1b" not in message and "\r" not in message


def test_a_failed_fetch_message_is_one_inert_line_whatever_it_carries() -> None:
    error = vendor._fetch_failed("https://x/y.tgz", "a\x1b[2J\r\nb\u202ec")

    assert str(error) == r"fetch of 'https://x/y.tgz' failed: a\x1b[2J\r\nb\u202ec"
    assert str(error).isprintable()


def test_main_reports_a_failed_fetch_in_one_line_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vendor, "FETCH_TIMEOUT_S", 1.0)
    pins, _fetch = _fixture()
    (tmp_path / "kept.js").write_bytes(b"kept\n")

    with _dead_base() as base:
        status = vendor.main(
            [], fetch=lambda _url: vendor.fetch_url(f"{base}ok", allowed_prefix=base),
            dest=tmp_path, pins=pins, icons=ICONS,
        )

    err = capsys.readouterr().err
    assert status == 1
    assert err.startswith("vendor_static: fetch of ") and err.count("\n") == 1, err
    assert "Traceback" not in err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["kept.js"]


def test_no_proxy_star_keeps_a_system_proxy_out_of_the_tests(
    mocker: MockerFixture,
) -> None:
    """With no proxy variable set, macOS urllib falls back to the system proxy
    settings (Windows to the registry); ``no_proxy=*`` is what stops that. That
    fallback is reproduced here on every platform, pointed at a second fake
    server, and that server must see nothing.

    Both halves are faked, so the host's own settings never decide the result:
    the system proxies, and the system bypass list, which here bypasses nothing
    (a real one that bypasses 127.0.0.1 would otherwise hide a missing
    ``no_proxy=*``)."""
    with _fake_registry() as (base, hits), _fake_registry() as (proxy, proxy_hits):
        system = {"http": proxy, "https": proxy}
        # macOS's getproxies, on every platform: the environment if it names any
        # proxy variable, else the (faked) system settings.
        mocker.patch.object(
            urllib.request, "getproxies",
            lambda: urllib.request.getproxies_environment() or dict(system),
        )
        # And its proxy_bypass: the environment's no_proxy if any proxy variable
        # is set, else the (faked) system list, which bypasses nothing.
        mocker.patch.object(
            urllib.request, "proxy_bypass",
            lambda host: bool(
                urllib.request.getproxies_environment()
                # Real urllib (macOS, Linux, Windows); typeshed omits it.
                and urllib.request.proxy_bypass_environment(host)  # type: ignore[attr-defined]
            ),
        )

        data = vendor.fetch_url(f"{base}ok", allowed_prefix=base)

    assert data == TARBALL_BYTES
    assert hits == ["/ok"]
    assert proxy_hits == []


def _headers(**fields: str) -> email.message.Message:
    message = email.message.Message()
    for name, value in fields.items():
        message[name] = value
    return message


def test_the_refusing_handler_closes_the_response_it_drops() -> None:
    """Raising skips urllib's own close; an unclosed response holds its socket."""
    response = io.BytesIO(b"redirect body")
    request = urllib.request.Request("http://127.0.0.1:9/x.tgz")

    with pytest.raises(vendor.VendorError, match="refusing redirect 302"):
        vendor._RefuseRedirects().redirect_request(
            request, response, 302, "Found", _headers(Location="/y"), "http://127.0.0.1:9/y"
        )

    assert response.closed


def test_a_redirect_to_another_host_is_refused_before_that_host_is_reached() -> None:
    with (
        _fake_registry() as (base, hits),
        _fake_registry() as (elsewhere, elsewhere_hits),
        pytest.raises(vendor.VendorError, match="refusing redirect 302"),
    ):
        vendor.fetch_url(f"{base}hop/302?to={elsewhere}ok", allowed_prefix=base)

    assert elsewhere_hits == []
    assert len(hits) == 1


def test_the_pins_and_the_spec_list_agree() -> None:
    assert [pin.name for pin in vendor.PINS] == [*vendor.D3_NAMES, "lucide-static"]
    assert len(vendor.ICONS) == len(set(vendor.ICONS)) == 60
    assert tuple(sorted(vendor.ICONS)) == vendor.ICONS
