"""GP-02: ``GraphSyncer.reconcile_many`` pays the tenant-wide refresh once per batch.

``relink-derived`` Step 5.5 used to call :meth:`GraphSyncer.reconcile` once per
linkable document, and every call rematerialized the tenant's whole
``CO_OCCURS`` mirror. ``reconcile_many`` defers that refresh per document and
runs it once at the end (only when a document did work), counts a per-document
failure instead of stopping, reports progress through a caller-owned sink, and
keeps ``reconcile``'s never-raises contract.

Runs against the AGE test DB (``test_db``, port 5434) with a counting
:class:`tests.graph_fakes.NullBackend`, so only the relational reconcile is
real and the AGE calls are tallied. All documents are synthetic notes; no PII.
"""
from __future__ import annotations

import os
from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from brain.errors import GraphBackendError
from brain.graph_rag import build as build_module
from brain.graph_rag.reconcile import ReconcileConfig
from brain.graph_rag.sync import PROGRESS_EVERY, GraphSyncer
from tests.graph_fakes import NullBackend, seed_note_doc

# The operator-facing wording is the contract, so it is pinned here, not imported.
REFRESH_LINE = "  - Graph: refreshing tenant aggregates..."

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://brain:brain@localhost:5434/second_brain_test",
)

_SENTINEL = "SENTINEL-ENTITY-NAME-9021"


class CountingBackend(NullBackend):
    """A :class:`NullBackend` that tallies the tenant-wide ``CO_OCCURS`` rebuilds."""

    def __init__(self) -> None:
        self.cooccur_calls = 0

    def refresh_cooccur_edges(self, conn: Any, tenant_id: str) -> int:
        self.cooccur_calls += 1
        return 0


def _syncer(backend: CountingBackend, *, enabled: bool = True) -> GraphSyncer:
    return GraphSyncer(ReconcileConfig(), enabled=enabled, backend=backend)


def _seed_notes(conn: psycopg.Connection[Any], count: int) -> list[str]:
    return sorted(seed_note_doc(conn, f"synthetic note {i:03d}") for i in range(count))


def test_reconcile_many_refreshes_tenant_once(test_db: psycopg.Connection[Any]) -> None:
    # Arrange
    ids = _seed_notes(test_db, 3)
    backend = CountingBackend()

    # Act
    result = _syncer(backend).reconcile_many(test_db, ids)

    # Assert: three documents did work, ONE tenant refresh (not three).
    assert result.ran is True
    assert (result.reconciled, result.skipped, result.failed) == (3, 0, 0)
    assert backend.cooccur_calls == 1


def test_reconcile_many_all_unchanged_runs_no_tenant_refresh(
    test_db: psycopg.Connection[Any],
) -> None:
    # Arrange: a first pass writes every watermark.
    ids = _seed_notes(test_db, 3)
    backend = CountingBackend()
    syncer = _syncer(backend)
    syncer.reconcile_many(test_db, ids)
    backend.cooccur_calls = 0

    # Act: nothing changed since.
    result = syncer.reconcile_many(test_db, ids)

    # Assert
    assert (result.reconciled, result.skipped, result.failed) == (0, 3, 0)
    assert backend.cooccur_calls == 0


def test_reconcile_many_counts_a_failure_and_continues(
    test_db: psycopg.Connection[Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange: the middle document's reconcile raises, quoting a "row value".
    ids = _seed_notes(test_db, 3)
    backend = CountingBackend()
    real = build_module.reconcile_document

    def _fail_middle(conn: Any, document_id: str, **kwargs: Any) -> Any:
        if document_id == ids[1]:
            raise GraphBackendError(_SENTINEL)
        return real(conn, document_id, **kwargs)

    # Act
    with patch(
        "brain.graph_rag.build.reconcile_document", side_effect=_fail_middle
    ), caplog.at_level("WARNING", logger="brain.graph_rag.sync"):
        result = _syncer(backend).reconcile_many(test_db, ids)

    # Assert: counted, the other two still reconciled, one refresh, class-only log.
    assert (result.processed, result.reconciled, result.failed) == (3, 2, 1)
    assert backend.cooccur_calls == 1
    assert f"graph sync (reconcile) skipped for doc {ids[1]}: GraphBackendError;" in (
        caplog.text
    )
    assert _SENTINEL not in caplog.text
    assert "1 failed" in result.summary_line()


def test_reconcile_many_reports_progress_every_interval(
    test_db: psycopg.Connection[Any],
) -> None:
    # Arrange: one more than the interval, so exactly one mid-run line + the last.
    total = PROGRESS_EVERY + 1
    ids = _seed_notes(test_db, total)
    lines: list[str] = []

    # Act
    _syncer(CountingBackend()).reconcile_many(test_db, ids, progress=lines.append)

    # Assert: the per-document lines only (the refresh announcement follows them).
    assert [line.split(" docs")[0] for line in lines if " docs (" in line] == [
        f"  - Graph: {PROGRESS_EVERY}/{total}",
        f"  - Graph: {total}/{total}",
    ]


def test_reconcile_many_disabled_is_noop(test_db: psycopg.Connection[Any]) -> None:
    ids = _seed_notes(test_db, 2)
    backend = CountingBackend()
    with patch("brain.graph_rag.sync.build_graph") as build:
        result = _syncer(backend, enabled=False).reconcile_many(test_db, ids)
    build.assert_not_called()
    assert result.ran is False
    assert "skipped" in result.summary_line()


def test_reconcile_many_age_absent_is_noop(test_db: psycopg.Connection[Any]) -> None:
    ids = _seed_notes(test_db, 2)
    with patch(
        "brain.graph_rag.sync.age_extension_available", return_value=False
    ), patch("brain.graph_rag.sync.build_graph") as build:
        result = _syncer(CountingBackend()).reconcile_many(test_db, ids)
    build.assert_not_called()
    assert result.ran is False


def test_reconcile_many_never_raises_on_a_batch_failure(
    test_db: psycopg.Connection[Any], caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange: the single post-loop refresh fails (not a per-document failure).
    ids = _seed_notes(test_db, 2)

    # Act
    with patch(
        "brain.graph_rag.build.refresh_aggregates",
        side_effect=GraphBackendError(_SENTINEL),
    ), caplog.at_level("WARNING", logger="brain.graph_rag.sync"):
        result = _syncer(CountingBackend()).reconcile_many(test_db, ids)

    # Assert: swallowed, reported with its class only, the repair is named, and
    # the loop's counts survive although build_graph never returned.
    assert result.error == "GraphBackendError"
    assert result.processed == 2
    assert (result.reconciled, result.failed) == (2, 0)
    assert "2 reconciled" in result.summary_line()
    assert "brain graphrag refresh" in result.summary_line()
    assert "graph sync (reconcile_many) aborted" in caplog.text
    assert _SENTINEL not in caplog.text


def test_reconcile_many_refresh_failure_keeps_a_per_doc_failure_count(
    test_db: psycopg.Connection[Any],
) -> None:
    # Arrange: the middle document fails, then the single refresh fails too.
    ids = _seed_notes(test_db, 3)
    real = build_module.reconcile_document

    def _fail_middle(conn: Any, document_id: str, **kwargs: Any) -> Any:
        if document_id == ids[1]:
            raise GraphBackendError(_SENTINEL)
        return real(conn, document_id, **kwargs)

    # Act
    with patch(
        "brain.graph_rag.build.reconcile_document", side_effect=_fail_middle
    ), patch(
        "brain.graph_rag.build.refresh_aggregates",
        side_effect=GraphBackendError(_SENTINEL),
    ):
        result = _syncer(CountingBackend()).reconcile_many(test_db, ids)

    # Assert: a failed document is neither reconciled nor skipped.
    assert (result.reconciled, result.skipped, result.failed) == (2, 0, 1)
    assert result.error == "GraphBackendError"


def test_reconcile_many_refresh_failure_keeps_the_skipped_count(
    test_db: psycopg.Connection[Any],
) -> None:
    # Arrange: the first document's watermark is already current, the second
    # fails, the third does work, and then the single refresh fails.
    ids = _seed_notes(test_db, 3)
    syncer = _syncer(CountingBackend())
    syncer.reconcile_many(test_db, ids[:1])
    real = build_module.reconcile_document

    def _fail_second(conn: Any, document_id: str, **kwargs: Any) -> Any:
        if document_id == ids[1]:
            raise GraphBackendError(_SENTINEL)
        return real(conn, document_id, **kwargs)

    # Act
    with patch(
        "brain.graph_rag.build.reconcile_document", side_effect=_fail_second
    ), patch(
        "brain.graph_rag.build.refresh_aggregates",
        side_effect=GraphBackendError(_SENTINEL),
    ):
        result = syncer.reconcile_many(test_db, ids)

    # Assert: one of each, and the operator sees all three on the abort line.
    assert (result.reconciled, result.skipped, result.failed) == (1, 1, 1)
    assert "1 reconciled, 1 skipped, 1 failed" in result.summary_line()


def test_reconcile_many_collapses_concepts_once(test_db: psycopg.Connection[Any]) -> None:
    # Arrange: concepts on, with a (never-called) extractor so the collapse gate opens.
    ids = _seed_notes(test_db, 3)
    syncer = GraphSyncer(
        ReconcileConfig(concepts_enabled=True),
        enabled=True,
        backend=CountingBackend(),
        extractor=object(),  # type: ignore[arg-type]
    )

    # Act
    with patch("brain.graph_rag.sync.build_graph") as build, patch(
        "brain.graph_rag.cross_type.collapse_cross_type_concepts"
    ) as collapse:
        build.return_value = build_module.BuildResult(processed=3, reconciled=3)
        syncer.reconcile_many(test_db, ids)

    # Assert: one collapse for the batch, not one per document.
    assert collapse.call_count == 1


# --------------------------------------------------------------------------- #
# Review round 1: interrupt hint, broken connection, refresh line, collapse
# --------------------------------------------------------------------------- #
def test_reconcile_many_interrupt_emits_repair_hint_and_propagates(
    test_db: psycopg.Connection[Any], caplog: pytest.LogCaptureFixture
) -> None:
    """Ctrl-C mid-batch leaves watermarks written and the derived layers stale.

    A rerun all-skips and never refreshes, so the operator must be told the
    repair before the interrupt propagates.
    """
    # Arrange: the second document is interrupted.
    ids = _seed_notes(test_db, 3)
    real = build_module.reconcile_document
    lines: list[str] = []

    def _interrupt_second(conn: Any, document_id: str, **kwargs: Any) -> Any:
        if document_id == ids[1]:
            raise KeyboardInterrupt
        return real(conn, document_id, **kwargs)

    # Act
    with patch(
        "brain.graph_rag.build.reconcile_document", side_effect=_interrupt_second
    ), caplog.at_level("WARNING", logger="brain.graph_rag.sync"), pytest.raises(
        KeyboardInterrupt
    ):
        _syncer(CountingBackend()).reconcile_many(test_db, ids, progress=lines.append)

    # Assert: the hint went to the operator AND the log, then the interrupt escaped.
    assert any("brain graphrag refresh" in line for line in lines)
    assert "graph sync (reconcile_many) interrupted" in caplog.text


def test_reconcile_many_stops_on_a_broken_connection(
    test_db: psycopg.Connection[Any], caplog: pytest.LogCaptureFixture
) -> None:
    """A dead connection fails every remaining doc: stop, don't log each one."""
    # Arrange: a private connection that dies inside the first reconcile.
    ids = _seed_notes(test_db, 3)
    conn = psycopg.connect(TEST_DATABASE_URL, autocommit=True, connect_timeout=5)

    def _die(dead: Any, document_id: str, **kwargs: Any) -> Any:
        dead.close()
        raise psycopg.OperationalError("synthetic connection loss")

    # Act
    try:
        with patch(
            "brain.graph_rag.build.reconcile_document", side_effect=_die
        ) as recon, caplog.at_level("WARNING", logger="brain.graph_rag.sync"):
            result = _syncer(CountingBackend()).reconcile_many(conn, ids)
    finally:
        conn.close()

    # Assert: one attempt, one per-doc line, reported as a batch-level error,
    # and the failed document is counted as processed too.
    assert recon.call_count == 1
    assert (result.processed, result.failed) == (1, 1)
    assert "after 1/3 docs" in result.summary_line()
    assert caplog.text.count("graph sync (reconcile) skipped for doc") == 1
    assert result.error is not None
    assert result.error.startswith("GraphReconcileError")


def test_reconcile_many_announces_the_tenant_refresh(
    test_db: psycopg.Connection[Any],
) -> None:
    # Arrange
    ids = _seed_notes(test_db, 3)
    syncer = _syncer(CountingBackend())
    first: list[str] = []

    # Act: a run that does work, then an all-unchanged rerun.
    syncer.reconcile_many(test_db, ids, progress=first.append)
    second: list[str] = []
    syncer.reconcile_many(test_db, ids, progress=second.append)

    # Assert: announced after the last doc, only when the refresh actually runs.
    assert first[-2:] == [first[-2], REFRESH_LINE]
    assert first[-2].startswith("  - Graph: 3/3 docs")
    assert REFRESH_LINE not in second


def test_reconcile_many_collapse_failure_keeps_the_batch_counts(
    test_db: psycopg.Connection[Any],
) -> None:
    # Arrange: the batch succeeded; only the one-off concept collapse fails.
    ids = _seed_notes(test_db, 3)
    syncer = GraphSyncer(
        ReconcileConfig(concepts_enabled=True),
        enabled=True,
        backend=CountingBackend(),
        extractor=object(),  # type: ignore[arg-type]
    )

    # Act
    with patch("brain.graph_rag.sync.build_graph") as build, patch(
        "brain.graph_rag.cross_type.collapse_cross_type_concepts",
        side_effect=GraphBackendError(_SENTINEL),
    ):
        build.return_value = build_module.BuildResult(
            processed=3, reconciled=2, skipped=1
        )
        result = syncer.reconcile_many(test_db, ids)

    # Assert
    assert (result.processed, result.reconciled, result.skipped) == (3, 2, 1)
    assert result.error == "GraphBackendError"
    assert "2 reconciled" in result.summary_line()
