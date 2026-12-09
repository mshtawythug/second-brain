"""One connection, and a graph backend when the mode needs one, for an ask (UI-05).

``brain ask``, MCP ``brain_ask`` and the ``brain ui`` Agent tab open their ask
connection here, so the graph-mode bootstrap (``LOAD 'age'``, autocommit, the AGE
probe and :meth:`AgeBackend.bootstrap`, which requires autocommit) has one copy.

Two openers, because callers differ by mode: MCP serves a hybrid ask on its
persistent connection (DB-08), which must never have ``LOAD 'age'`` run on it,
and opens a fresh one for a graph mode. The CLI and the UI pass one opener twice.

Light on purpose: ``brain.ui.ask_service`` imports this module, and ``brain.ui.app``
must not load ``httpx`` (``tests/test_import_cycles.py``), so ``brain.ask`` is not
imported here and the graph backend is imported only when a graph mode runs.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import TYPE_CHECKING, Any

import psycopg

from .db import age_extension_available, load_age
from .errors import GraphModeUnavailable

if TYPE_CHECKING:  # pragma: no cover — typing only
    from .graph_rag.backends.base import GraphBackend

# ``GraphModeUnavailable`` is re-exported: this seam raises it, and its callers (CLI, MCP,
# the UI) import it from here. It is ``brain.errors``' class, the only one of that name (PR-H).
__all__ = ["HYBRID_MODE", "GraphModeUnavailable", "Opener", "ask_connection"]

#: The one mode that needs no graph; equal to ``brain.ask.HYBRID_MODE`` (a test pins it).
HYBRID_MODE = "hybrid"

Opener = Callable[[], AbstractContextManager[psycopg.Connection[Any]]]


@contextmanager
def ask_connection(
    mode: str, *, open_hybrid: Opener, open_graph: Opener
) -> Iterator[tuple[psycopg.Connection[Any], GraphBackend | None]]:
    """Yield an autocommit connection for ``mode`` and its graph backend, or ``None``.

    ``hybrid`` uses ``open_hybrid`` and touches nothing AGE. Any other mode uses
    ``open_graph``, loads AGE on that session, and raises
    :class:`~brain.errors.GraphModeUnavailable` when the image cannot provide it; otherwise it
    bootstraps an :class:`~brain.graph_rag.backends.AgeBackend` (idempotent).
    ``load_age`` rolls back its probe, so autocommit can be set after it.
    """
    if mode == HYBRID_MODE:
        with open_hybrid() as conn:
            conn.autocommit = True
            yield conn, None
        return
    from .graph_rag.backends import AgeBackend

    with open_graph() as conn:
        load_age(conn)
        conn.autocommit = True
        if not age_extension_available(conn):
            raise GraphModeUnavailable("Apache AGE is not available in this database image")
        backend = AgeBackend()
        backend.bootstrap(conn)
        yield conn, backend
