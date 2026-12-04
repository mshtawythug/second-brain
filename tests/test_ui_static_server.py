"""PR-G: the browser suites' shared static server survives a page boot's connection burst.

A page boot asks for about fifty modules, sheets and fonts at once. Every browser
suite used to build its own ``ThreadingHTTPServer``, whose listen backlog is the
stdlib's 5. On a loaded machine the server thread is slow to ``accept()``, the
kernel resets the overflow (``net::ERR_CONNECTION_RESET``), a module never loads,
``boot()`` never runs, and the test times out in setup.

These tests need no browser, so they run in the default suite. They are
deterministic: every connection is opened BEFORE the server accepts anything, so
the listen backlog alone has to hold the burst. No load is generated.
"""

import errno
import select
import socket
import time
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler
from pathlib import Path

import pytest

from tests.ui_static_server import (
    LISTEN_BACKLOG,
    StaticServer,
    serve_static_tree,
    serving,
    static_server,
)

#: Well over the stdlib's backlog of 5, and under macOS's ``kern.ipc.somaxconn``
#: default of 128, which clamps any larger backlog.
BURST = 64
#: Only spent when a connection is neither established nor refused: on Linux an
#: overflowing SYN is dropped and retried, not reset.
CONNECT_DEADLINE_S = 5.0
READ_TIMEOUT_S = 10.0
PROBE = b"probe\n"


@pytest.fixture(name="tree")
def _tree_fixture(tmp_path: Path) -> Path:
    (tmp_path / "probe.txt").write_bytes(PROBE)
    return tmp_path


def _connect_burst(address: tuple[str, int]) -> Iterator[socket.socket]:
    """Start ``BURST`` non-blocking connects to ``address``; nothing accepts them yet."""
    for _ in range(BURST):
        sock = socket.socket()
        sock.setblocking(False)
        sock.connect_ex(address)
        yield sock


def _settle(socks: list[socket.socket]) -> dict[str, int]:
    """How each connect ended: ``"ok"``, an errno name, or ``"pending"`` at the deadline."""
    outcomes: dict[str, int] = {}
    pending = list(socks)
    deadline = time.monotonic() + CONNECT_DEADLINE_S
    while pending and time.monotonic() < deadline:
        _, writable, _ = select.select([], pending, [], 0.05)
        for sock in writable:
            pending.remove(sock)
            err = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            key = "ok" if err == 0 else errno.errorcode.get(err, str(err))
            outcomes[key] = outcomes.get(key, 0) + 1
    if pending:
        outcomes["pending"] = len(pending)
    return outcomes


def _fetch(sock: socket.socket) -> bytes:
    sock.setblocking(True)
    sock.settimeout(READ_TIMEOUT_S)
    sock.sendall(b"GET /probe.txt HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
    chunks = []
    while chunk := sock.recv(65536):
        chunks.append(chunk)
    return b"".join(chunks)


def test_the_backlog_is_a_named_constant_well_over_the_stdlib_default() -> None:
    assert StaticServer.request_queue_size == LISTEN_BACKLOG
    assert LISTEN_BACKLOG >= 2 * BURST


def test_a_burst_queued_before_the_first_accept_is_held_then_served(tree: Path) -> None:
    server = static_server(tree)
    socks = list(_connect_burst(("127.0.0.1", server.server_port)))
    try:
        outcomes = _settle(socks)
        assert outcomes == {"ok": BURST}, f"the backlog dropped part of the burst: {outcomes}"

        with serving(server):
            replies = [_fetch(sock) for sock in socks]
    finally:
        for sock in socks:
            sock.close()

    assert all(reply.startswith(b"HTTP/1.0 200") for reply in replies)
    assert all(reply.endswith(PROBE) for reply in replies)


def test_binding_does_no_reverse_dns_lookup(
    tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stdlib ``HTTPServer`` resolves its own address with ``getfqdn`` on bind.

    On a loaded macOS host that reverse lookup of 127.0.0.1 was measured to hang
    for 20 s and more, inside a fixture's setup.
    """
    def _no_lookup(*_args: object) -> str:
        raise AssertionError("the static server asked DNS for its own name")

    monkeypatch.setattr(socket, "getfqdn", _no_lookup)
    server = static_server(tree)
    server.server_close()

    assert server.server_name == "127.0.0.1"


def test_serve_static_tree_serves_the_directory_and_stops(tree: Path) -> None:
    with serve_static_tree(tree) as origin:
        port = int(origin.rsplit(":", 1)[1])
        assert origin == f"http://127.0.0.1:{port}"
        with socket.create_connection(("127.0.0.1", port), timeout=READ_TIMEOUT_S) as sock:
            reply = _fetch(sock)

    assert reply.startswith(b"HTTP/1.0 200") and reply.endswith(PROBE)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=READ_TIMEOUT_S).close()


def test_the_handler_is_the_stdlib_one_rooted_at_the_directory(tree: Path) -> None:
    server = static_server(tree)
    server.server_close()

    handler = server.RequestHandlerClass
    assert isinstance(handler, partial)
    assert handler.func is SimpleHTTPRequestHandler
    assert handler.keywords == {"directory": str(tree)}
