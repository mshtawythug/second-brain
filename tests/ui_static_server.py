"""The browser suites' one static-UI server: a backlog a page boot's burst fits in (PR-G).

Every browser suite and harness serves the REAL ``brain.ui`` package directory over
loopback http with ``serve_static_tree()``. It replaces each suite's own copy of
``ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, ...))``
and changes one thing about them: the listen backlog (``LISTEN_BACKLOG``, see there).

Regression tests: ``tests/test_ui_static_server.py``.
"""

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
#: (``net::ERR_CONNECTION_RESET``, now and then ``ERR_SOCKET_NOT_CONNECTED``), a
#: module never loads, ``boot()`` never runs,
#: and the test times out in setup. macOS clamps this to ``kern.ipc.somaxconn``
#: (128 by default), so asking for more buys nothing there.
LISTEN_BACKLOG = 128

LOOPBACK = "127.0.0.1"


class StaticServer(ThreadingHTTPServer):
    """``ThreadingHTTPServer`` (daemon threads) with a listen backlog of ``LISTEN_BACKLOG``."""

    request_queue_size = LISTEN_BACKLOG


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

