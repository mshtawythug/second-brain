"""The browser suites' one static-UI server: a backlog a page boot's burst fits in (PR-G).

Every browser suite and harness serves the REAL ``brain.ui`` package directory over
loopback http with ``serve_static_tree()``. It replaces about sixteen copies of
``ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, ...))``
and changes two things about them, both setup timeouts seen under load:

* the listen backlog (``LISTEN_BACKLOG``, see there);
* no reverse DNS on bind (``StaticServer.server_bind``, see there).

Regression tests: ``tests/test_ui_static_server.py``.
"""

import socketserver
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from brain.ui.app import static_dir

#: The listen backlog. A page boot asks for about fifty modules, sheets and fonts
#: at once; the stdlib's backlog is 5. On a loaded machine the server thread is
#: slow to ``accept()``, the kernel resets the overflow
#: (``net::ERR_CONNECTION_RESET``), a module never loads, ``boot()`` never runs,
#: and the test times out in setup. macOS clamps this to ``kern.ipc.somaxconn``
#: (128 by default), so asking for more buys nothing there.
LISTEN_BACKLOG = 128

LOOPBACK = "127.0.0.1"


class StaticServer(ThreadingHTTPServer):
    """``ThreadingHTTPServer`` (daemon threads) with ``LISTEN_BACKLOG`` and no DNS on bind."""

    request_queue_size = LISTEN_BACKLOG

    def server_bind(self) -> None:
        """Bind without ``HTTPServer``'s ``socket.getfqdn()`` of its own address.

        That reverse lookup of 127.0.0.1 was measured hanging 20 s and more on a
        loaded macOS host, inside a fixture's setup. ``server_name`` is only read
        by CGI handlers, which these servers never use.
        """
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


def static_server(directory: Path | None = None) -> StaticServer:
    """A bound, listening, NOT yet serving server for ``directory``.

    The default is the PACKAGE dir, not the static dir: ``index.html`` references
    its assets as absolute ``/static/...`` paths (what the real server mounts), so
    serving ``static/`` at the root 404s every one of them and the page boots blank.
    """
    root = static_dir().parent if directory is None else directory
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    return StaticServer((LOOPBACK, 0), handler)


@contextmanager
def serving(server: StaticServer) -> Iterator[str]:
    """Serve ``server`` on a daemon thread; yield its origin; shut it down and close it."""
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://{LOOPBACK}:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@contextmanager
def serve_static_tree(directory: Path | None = None) -> Iterator[str]:
    """Serve ``directory`` (default: the ``brain.ui`` package dir); yield the origin."""
    with serving(static_server(directory)) as origin:
        yield origin

