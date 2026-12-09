"""The shared ask seam (UI-05): a connection and a graph backend for one ask's mode.

``brain.ask_connection.ask_connection`` is what ``brain ask``, MCP ``brain_ask``
and the UI's ask runner open their connection through. Run on the 5434 test
database, which is the Apache AGE image (as the CLI and MCP ``--mode local`` tests
rely on). The AGE-unavailable case is a ``monkeypatch`` on the seam's own probe,
since the test database has AGE. No data is written but the AGE graph's
bootstrap; nothing here names a real person or document.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest

from brain import ask_connection as seam
from brain.db import DEFAULT_GRAPH_NAME, connect
from brain.errors import BrainError, GraphModeUnavailable
from brain.graph_rag.backends import AgeBackend

from .conftest import TEST_DATABASE_URL

GRAPH_MODES = ("auto", "fuse", "local")


class _Opener:
    """A connection opener that records each call and hands out a fresh connection."""

    def __init__(self) -> None:
        self.calls = 0
        self.opened: list[psycopg.Connection[Any]] = []

    @contextmanager
    def __call__(self) -> Iterator[psycopg.Connection[Any]]:
        self.calls += 1
        with connect(TEST_DATABASE_URL) as conn:
            self.opened.append(conn)
            yield conn


def _graph_exists(conn: psycopg.Connection[Any]) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ag_catalog.ag_graph WHERE name = %s", (DEFAULT_GRAPH_NAME,)
    ).fetchone()
    return row is not None


def test_hybrid_yields_an_autocommit_connection_and_no_backend(
    test_db: psycopg.Connection[Any],  # noqa: ARG001 — keeps the schema fresh
) -> None:
    # Arrange
    hybrid, graph = _Opener(), _Opener()

    # Act
    with seam.ask_connection("hybrid", open_hybrid=hybrid, open_graph=graph) as (conn, backend):
        autocommit = conn.autocommit
        same = conn is hybrid.opened[0]

    # Assert
    assert backend is None
    assert autocommit is True
    assert same
    assert (hybrid.calls, graph.calls) == (1, 0)
    assert hybrid.opened[0].closed  # the opener's own block closed it


@pytest.mark.parametrize("mode", GRAPH_MODES)
def test_a_graph_mode_yields_a_bootstrapped_backend_on_its_own_opener(
    test_db: psycopg.Connection[Any],  # noqa: ARG001 — keeps the schema fresh
    mode: str,
) -> None:
    # Arrange
    hybrid, graph = _Opener(), _Opener()

    # Act
    with seam.ask_connection(mode, open_hybrid=hybrid, open_graph=graph) as (conn, backend):
        autocommit = conn.autocommit
        same = conn is graph.opened[0]
        bootstrapped = _graph_exists(conn)
        # LOAD 'age' ran on this session: a cypher call needs it.
        # (A constant identifier: cypher() takes the graph name as a literal.)
        conn.execute(
            f"SELECT * FROM ag_catalog.cypher('{DEFAULT_GRAPH_NAME}', $$ RETURN 1 $$)"
            " AS (n ag_catalog.agtype)"
        ).fetchall()

    # Assert
    assert isinstance(backend, AgeBackend)
    assert autocommit is True
    assert same
    assert bootstrapped
    assert (hybrid.calls, graph.calls) == (0, 1)
    assert graph.opened[0].closed


def test_a_graph_mode_without_age_raises_graph_mode_unavailable(
    test_db: psycopg.Connection[Any],  # noqa: ARG001 — keeps the schema fresh
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr(seam, "age_extension_available", lambda conn: False)
    hybrid, graph = _Opener(), _Opener()
    entered = False

    # Act
    with (
        pytest.raises(GraphModeUnavailable) as excinfo,
        seam.ask_connection("fuse", open_hybrid=hybrid, open_graph=graph),
    ):
        entered = True

    # Assert
    assert not entered
    assert isinstance(excinfo.value, BrainError)
    assert graph.opened[0].closed
    assert hybrid.calls == 0


def test_the_seam_raises_brain_errors_graph_mode_unavailable() -> None:
    """PR-H: the seam re-exports ``brain.errors``' class; it defines no namesake of its own."""
    assert seam.GraphModeUnavailable is GraphModeUnavailable
    assert "GraphModeUnavailable" in seam.__all__


def test_hybrid_never_probes_age(
    test_db: psycopg.Connection[Any],  # noqa: ARG001 — keeps the schema fresh
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MCP's persistent connection serves hybrid asks: no ``LOAD 'age'``, no probe."""
    # Arrange
    def _no_probe(conn: Any) -> bool:
        raise AssertionError("a hybrid ask probed AGE")

    monkeypatch.setattr(seam, "age_extension_available", _no_probe)
    monkeypatch.setattr(seam, "load_age", _no_probe)

    # Act
    with seam.ask_connection("hybrid", open_hybrid=_Opener(), open_graph=_Opener()) as pair:
        backend = pair[1]

    # Assert
    assert backend is None


def test_the_hybrid_mode_is_asks_own() -> None:
    from brain.ask import HYBRID_MODE

    assert seam.HYBRID_MODE == HYBRID_MODE
