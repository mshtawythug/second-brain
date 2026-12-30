"""Tests for ``scripts/ui_screens.py``'s pure parts (gate 2): arguments, the loopback check, names.

The script lives outside ``src/brain``, so it is loaded with :mod:`importlib.util` and
registered in ``sys.modules`` before ``exec_module`` (its dataclasses resolve their module
through it). The capture itself needs a running ``brain ui`` and a browser; it is exercised
by hand against the ``brain demo`` sandbox, not here.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

pytestmark = pytest.mark.nodb

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "ui_screens.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ui_screens", SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["ui_screens"] = module
    spec.loader.exec_module(module)
    return module


screens = _load()


@pytest.mark.parametrize("origin", [
    "http://127.0.0.1:8799",
    "http://127.0.0.1:8799/",
    "http://localhost:8799",
    "https://localhost",
    "http://[::1]:8799",
])
def test_loopback_origins_are_accepted_and_normalised(origin: str) -> None:
    assert screens.check_loopback(origin) == origin.rstrip("/")


@pytest.mark.parametrize("origin", [
    "http://192.168.1.20:8799",
    "http://example.com",
    "http://127.0.0.1.example.com:8799",
    "http://localhost.example.com",
    "http://localhost@example.com:8799",
    "http://user:pw@127.0.0.1:8799",
    "http://0.0.0.0:8799",
    "file:///tmp/index.html",
    "ftp://127.0.0.1",
    "127.0.0.1:8799",
    "http://127.0.0.1:8799/notes",
    "http://127.0.0.1:8799/?q=x",
])
def test_non_loopback_origins_are_refused(origin: str) -> None:
    with pytest.raises(screens.ScreensError):
        screens.check_loopback(origin)


def test_main_exits_2_on_a_remote_origin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    code = screens.main(["--origin", "http://example.com:8799", "--out", str(tmp_path / "o")])

    assert code == 2
    assert "origin host" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_defaults_are_gate_two(tmp_path: Path) -> None:
    config = screens.parse_args(["--origin", "http://127.0.0.1:8799", "--out", str(tmp_path)])

    assert config.widths == (375, 1024, 1440, 1920)
    assert config.themes == ("light", "dark")
    assert config.surfaces == tuple(screens.SURFACES)
    assert {"home", "note", "search", "picker-source", "picker-type", "picker-tag", "tag",
            "ingest", "agent", "tree-drawer", "aside-drawer", "rail-hidden"} <= set(
                config.surfaces)
    assert config.origin == "http://127.0.0.1:8799"


def test_lists_are_parsed_and_deduplicated_in_order(tmp_path: Path) -> None:
    config = screens.parse_args([
        "--origin", "http://localhost:9000/", "--out", str(tmp_path),
        "--widths", "320", "375", "768", "1024", "1280", "1440", "1920", "2560", "375",
        "--themes", "dark", "os-dark", "--surfaces", "note", "home", "note",
        "--note-id", "abc123", "--query", "synthetic",
    ])

    assert config.widths == (320, 375, 768, 1024, 1280, 1440, 1920, 2560)
    assert config.themes == ("dark", "os-dark")
    assert config.surfaces == ("note", "home")
    assert (config.note_id, config.query) == ("abc123", "synthetic")


@pytest.mark.parametrize("argv", [
    ["--widths", "wide"],
    ["--widths", "10"],
    ["--themes", "sepia"],
    ["--surfaces", "nowhere"],
])
def test_bad_values_exit_2(tmp_path: Path, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        screens.parse_args(["--origin", "http://127.0.0.1:1", "--out", str(tmp_path), *argv])

    assert exc.value.code == 2


def test_shot_name_is_surface_width_theme() -> None:
    assert screens.shot_name("picker-tag", 1440, "dark") == "picker-tag-1440-dark.png"
    assert screens.shot_name("home", 375, "os-dark") == "home-375-os-dark.png"


@pytest.mark.parametrize(("surface", "theme"), [("nowhere", "dark"), ("home", "sepia")])
def test_shot_name_refuses_unknown_parts(surface: str, theme: str) -> None:
    with pytest.raises(screens.ScreensError):
        screens.shot_name(surface, 1440, theme)


def test_theme_script_forces_or_clears_the_apps_key() -> None:
    assert screens._theme_script("dark") == "localStorage.setItem('brain-ui-theme', 'dark')"
    assert screens._theme_script("os-dark") == "localStorage.removeItem('brain-ui-theme')"
    assert screens._context_options(375, 900, "os-dark")["color_scheme"] == "dark"
    assert screens._context_options(375, 900, "light")["color_scheme"] == "light"


def test_metrics_document_is_keyed_by_file_name() -> None:
    result = screens.ShotResult("home-375-light.png", {"page": 0}, ["boom"])

    assert screens.metrics_document([result]) == {"home-375-light.png": {
        "metrics": {"page": 0}, "console_errors": ["boom"], "error": None, "skipped": None,
    }}


# ------------------------------------------------ PRM-D1: demo data only --


@pytest.mark.parametrize("origin", [
    "http://127.0.0.1:8765", "http://localhost:8765/", "https://[::1]:8765",
    "http://127.0.0.1:8766", "http://localhost:8766",
])
def test_the_owners_ports_are_refused(origin: str) -> None:
    """8765 (the owner's brain ui) and 8766 (the preview) serve real data."""
    with pytest.raises(screens.ScreensError, match="refusing port"):
        screens.check_loopback(origin)


def test_a_malformed_port_is_refused_not_crashed() -> None:
    with pytest.raises(screens.ScreensError, match="invalid port"):
        screens.check_loopback("http://127.0.0.1:99999")


def test_main_exits_2_on_the_owners_port(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    code = screens.main(["--origin", "http://127.0.0.1:8765", "--out", str(tmp_path / "o")])

    assert code == 2
    assert "refusing port 8765" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_a_server_reporting_the_demo_database_passes() -> None:
    screens.check_demo("http://127.0.0.1:1", fetch=lambda _origin: {"demo": True})


@pytest.mark.parametrize("payload", [
    {}, {"demo": False}, {"demo": "true"}, {"demo": 1}, {"demo": None}, [], "demo",
])
def test_anything_but_demo_true_is_refused(payload: Any) -> None:
    with pytest.raises(screens.ScreensError, match="does not report the brain demo"):
        screens.check_demo("http://127.0.0.1:1", fetch=lambda _origin: payload)


@contextmanager
def _health_server(
    body: bytes, *, redirect_to: str = "", status: int = 200,
) -> Iterator[str]:
    """A loopback HTTP server answering every GET with ``body`` (or a 302), on a free port."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the stdlib's name
            if redirect_to:
                self.send_response(302)
                self.send_header("Location", redirect_to)
                self.end_headers()
                return
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_fetch_health_reads_the_servers_marker() -> None:
    with _health_server(json.dumps({"status": "ok", "demo": True}).encode()) as origin:
        screens.check_demo(origin)


def test_main_exits_2_before_capturing_from_a_real_data_server(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """The check runs BEFORE any browser or output directory: nothing is captured."""
    with _health_server(json.dumps({"status": "ok"}).encode()) as origin:
        code = screens.main(["--origin", origin, "--out", str(tmp_path / "o")])

    assert code == 2
    assert "does not report the brain demo database" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_a_non_json_health_answer_is_refused() -> None:
    with _health_server(b"not json") as origin, pytest.raises(
            screens.ScreensError, match="could not read"):
        screens.check_demo(origin)


def test_a_closed_port_is_refused() -> None:
    """Nothing listening: refused with a clear error, never a traceback."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # The socket is closed; nothing listens on `port` now.
    with pytest.raises(screens.ScreensError, match="could not read"):
        screens.check_demo(f"http://127.0.0.1:{port}")


@contextmanager
def _garbage_server(reply: bytes) -> Iterator[str]:
    """A raw socket that answers any request with ``reply`` and closes: not HTTP."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def answer() -> None:
        try:
            conn, _ = listener.accept()
        except OSError:
            return
        with conn:
            conn.recv(4096)
            conn.sendall(reply)

    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        listener.close()
        thread.join(timeout=5)


def test_a_server_that_does_not_speak_http_is_refused() -> None:
    """A status line that is not HTTP raises http.client.BadStatusLine, which is an
    HTTPException and NOT an OSError: urllib lets it through, so fetch_health must
    catch it itself (sec L4)."""
    with _garbage_server(b"GARBAGE\r\n\r\n") as origin, pytest.raises(
            screens.ScreensError, match="could not read"):
        screens.check_demo(origin)


def test_a_redirect_is_not_followed_to_a_demo_answer() -> None:
    """The health answer must come from the server that is captured."""
    demo = json.dumps({"status": "ok", "demo": True}).encode()
    with _health_server(demo) as demo_origin, _health_server(
            b"", redirect_to=f"{demo_origin}/api/health") as origin, pytest.raises(
            screens.ScreensError, match="redirected") as refused:
        screens.check_demo(origin)
    assert "could not read" not in str(refused.value), "the refusal was re-wrapped"


@pytest.mark.parametrize("status", [302, 503])
def test_refused_health_response_is_closed(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the actual response alive to distinguish explicit closure from finalization."""
    seen: list[HTTPResponse] = []

    class ObservedResponse(HTTPResponse):
        def begin(self) -> None:
            super().begin()
            seen.append(self)

    monkeypatch.setattr(HTTPConnection, "response_class", ObservedResponse)
    redirect = "http://127.0.0.1:1/api/health" if status == 302 else ""
    expected = "redirected" if status == 302 else "could not read"
    with _health_server(b"{}", redirect_to=redirect, status=status) as origin:
        try:
            with pytest.raises(screens.ScreensError, match=expected) as refusal:
                screens.check_demo(origin)
            assert origin in str(refusal.value)
            assert [response.status for response in seen] == [status]
            assert seen[0].closed
        finally:
            for response in seen:
                response.close()


def test_an_oversized_health_answer_is_refused() -> None:
    big = json.dumps({"demo": True, "pad": "x" * screens.HEALTH_MAX_BYTES}).encode()
    with _health_server(big) as origin, pytest.raises(
            screens.ScreensError, match="more than") as refused:
        screens.check_demo(origin)
    assert "could not read" not in str(refused.value), "the refusal was re-wrapped"


def test_a_deeply_nested_answer_is_refused_not_crashed() -> None:
    nested = b"[" * 30_000 + b"]" * 30_000  # under the size cap, past the recursion limit
    with _health_server(nested) as origin, pytest.raises(screens.ScreensError):
        screens.check_demo(origin)


def test_capture_checks_the_demo_marker_itself(tmp_path: Path) -> None:
    """Calling capture() directly cannot skip PRM-D1: it refuses before any browser."""
    with _health_server(json.dumps({"status": "ok"}).encode()) as origin:
        config = screens.parse_args(["--origin", origin, "--out", str(tmp_path / "o")])
        with pytest.raises(screens.ScreensError, match="does not report the brain demo"):
            screens.capture(config)
    assert not (tmp_path / "o").exists()
