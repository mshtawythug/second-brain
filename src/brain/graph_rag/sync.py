"""Post-write / post-delete graph reconcile hook (wave G1-c, GraphRAG, spec §7/§10).

Bridges the document write/delete paths to the people-aspect reconcile in
:mod:`brain.graph_rag.reconcile`. One :class:`GraphSyncer` is built per CLI / MCP
/ watcher invocation from the resolved :class:`brain.config.Config` and threaded
into ``ingest_document`` / ``update_document`` / ``sync_vault`` and the explicit
delete sites, so a single immutable
:class:`brain.graph_rag.reconcile.ReconcileConfig` is shared across *every*
write and delete in that process. That shared object is the divergence-safety
guarantee G1-b flagged: a build and a later delete can never recompute the
tenant aggregate with a different ``generic_df_ratio`` (which would corrupt the
generic-suppression weights).

**Discipline (mirrors the Q1-D enrich hook).** Graph sync is best-effort and
MUST NOT block or crash an ingest / edit / delete:

* it runs only when graph sync is enabled (``BRAIN_GRAPH_ENABLED``) AND the
  database actually ships Apache AGE (``age_extension_available`` is a safe
  ``False`` on a stock pgvector DB -- e.g. the prod DB before the AGE cut-over),
* it provisions the graph labels/indexes lazily on first use (idempotent;
  guarded by the connection being in autocommit mode, since AGE catalog DDL
  needs it), and
* any failure is logged at WARNING with the document id and swallowed -- the
  relational write already committed and the graph is a recomputable mirror
  (``brain graphrag build`` rebuilds it). This is the *intended* degradation:
  distinct from a swallowed bug, a graph-sync hiccup must never surface as an
  ingest failure.

**Connection contract.** The caller's connection is reused (no per-document
connection churn). The hook is invoked at a point where the caller's write has
already committed and no transaction is open, so ``reconcile_document`` /
``remove_document`` open their own top-level transaction (real on an autocommit
connection, a true top-level one on an idle ``autocommit=False`` connection --
see the reconcile module's "Connection contract"). The connection must have AGE
loadable; :meth:`GraphSyncer._age_ready` runs ``LOAD 'age'`` itself, so callers
do not need :func:`brain.db.connect_age`.

**Batches (GP-02).** :meth:`GraphSyncer.reconcile_many` is the batch form for a
caller that touches many documents at once (``brain vault relink-derived``
Step 5.5). It reuses :func:`brain.graph_rag.build.build_graph`, so the
tenant-wide refresh runs once per batch instead of once per document, and it
keeps the same never-raises contract: one document's failure is logged and
counted, and the rest go on.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache, partial
from typing import Any

import psycopg

from ..config import Config
from ..db import age_extension_available, load_age
from ..errors import GraphReconcileError, describe_failure
from .backends.age import AgeBackend
from .backends.base import GraphBackend
from .build import BuildResult, build_graph
from .extract import EntityExtractor
from .reconcile import (
    ReconcileConfig,
    ReconcileResult,
    reconcile_document,
    remove_document,
)

_logger = logging.getLogger(__name__)

__all__ = [
    "PROGRESS_EVERY",
    "REFRESH_LINE",
    "GraphSyncer",
    "ReconcileManyResult",
    "build_reconcile_config",
    "make_graph_syncer",
]

#: :meth:`GraphSyncer.reconcile_many` reports progress after every this-many
#: documents, and after the last one (spec GP-02, open question 3).
PROGRESS_EVERY = 25

#: Announced before the one tenant-wide refresh, the batch's single slow step.
REFRESH_LINE = "  - Graph: refreshing tenant aggregates..."


@dataclass(frozen=True)
class ReconcileManyResult:
    """Tally of one :meth:`GraphSyncer.reconcile_many` batch.

    ``ran`` is ``False`` when graph sync is disabled or AGE is absent (nothing
    was attempted). ``skipped`` folds in documents deleted mid-batch. ``error``
    is the class-only description of a batch-level failure (the directory index,
    a dead connection, the single tenant refresh, the concept collapse). The
    counts survive it: they are ``build_graph``'s own when it returned (a
    collapse failure), else the per-document tallies taken as the loop ran (a
    refresh failure, a dead connection, the directory index), which stop at
    ``processed``. Either way the derived layers may be stale until
    ``brain graphrag refresh`` runs.
    """

    total: int
    ran: bool = False
    processed: int = 0
    reconciled: int = 0
    skipped: int = 0
    failed: int = 0
    elapsed_s: float = 0.0
    error: str | None = None

    def summary_line(self) -> str:
        """The one-line final report a CLI step prints."""
        if not self.ran:
            return "  - Graph: skipped (graph sync disabled or Apache AGE unavailable)"
        if self.error is not None:
            return (
                f"  - Graph: aborted after {self.processed}/{self.total} docs "
                f"({self.error}; {self.reconciled} reconciled, {self.skipped} skipped, "
                f"{self.failed} failed); "
                "repair with `brain graphrag refresh`"
            )
        return (
            f"  - Graph docs: {self.reconciled} reconciled, {self.skipped} skipped, "
            f"{self.failed} failed of {self.total} in {self.elapsed_s:.1f}s"
        )


@cache
def build_reconcile_config(cfg: Config) -> ReconcileConfig:
    """Resolve the ONE :class:`ReconcileConfig` for a Config (cached -> shared).

    ``functools.cache`` keyed on the frozen, hashable :class:`brain.config.Config`
    returns the *same* :class:`ReconcileConfig` instance for repeated calls in a
    process, so a build and a later delete provably reconcile the tenant
    aggregate with the identical ``generic_df_ratio`` / ``tenant_id`` (spec §7
    divergence-safety). ``owner_keys`` reuses ``cfg.owner_participants`` -- the
    corpus owner is stripped from the graph's person roster exactly as from the
    People Hub.
    """
    return ReconcileConfig(
        tenant_id=cfg.graph_tenant_id,
        cooccur_window=cfg.graph_cooccur_window,
        max_entities_per_doc=cfg.graph_max_entities,
        generic_df_ratio=cfg.graph_generic_df_ratio,
        owner_keys=cfg.owner_participants,
        sender_denylist=cfg.graph_sender_denylist,
        concepts_enabled=cfg.graph_concepts,
        graph_extract_stopwords=cfg.graph_extract_stopwords,
    )


class GraphSyncer:
    """Best-effort people-aspect graph sync for one process invocation.

    Holds the single shared :class:`ReconcileConfig` + the graph backend, and
    exposes :meth:`reconcile` / :meth:`reconcile_many` / :meth:`remove` -- all
    gated, all never-raise.
    Construct via :func:`make_graph_syncer` (production) or directly (tests).
    """

    def __init__(
        self,
        config: ReconcileConfig,
        *,
        enabled: bool,
        backend: GraphBackend | None = None,
        extractor: EntityExtractor | None = None,
    ) -> None:
        self._config = config
        self._enabled = enabled
        self._backend: GraphBackend = (
            backend if backend is not None else AgeBackend()
        )
        # Concept-aspect DI seam (wave G2-c). Threaded into reconcile only; when
        # ``config.concepts_enabled`` is True this MUST be set (``make_graph_syncer``
        # builds it from the config). ``None`` keeps the syncer person-only.
        self._extractor = extractor
        # Lazy one-time label/index provisioning per syncer (per invocation).
        self._bootstrapped = False

    @property
    def config(self) -> ReconcileConfig:
        """The single shared reconcile config (used by reconcile AND remove)."""
        return self._config

    @property
    def enabled(self) -> bool:
        """True iff ``BRAIN_GRAPH_ENABLED`` resolved truthy for this process."""
        return self._enabled

    def reconcile(self, conn: psycopg.Connection[Any], document_id: str) -> None:
        """Reconcile one document into the people graph after a write.

        Never raises -- a graph-sync failure is logged and swallowed so the
        (already-committed) relational write is never undone.
        """
        if not self._enabled:
            return
        try:
            if not self._age_ready(conn):
                return
            reconcile_document(
                conn,
                document_id,
                backend=self._backend,
                config=self._config,
                extractor=self._extractor,
            )
            self._collapse_concepts(conn)
        except Exception as exc:  # noqa: BLE001 -- best-effort: never block a write
            _log_reconcile_skip(document_id, exc)

    def reconcile_many(
        self,
        conn: psycopg.Connection[Any],
        document_ids: Iterable[str],
        *,
        progress: Callable[[str], None] | None = None,
    ) -> ReconcileManyResult:
        """Reconcile a batch of documents, paying the tenant-wide refresh once.

        The batch form of :meth:`reconcile` (GP-02). It delegates to
        :func:`brain.graph_rag.build.build_graph`, which reconciles each id with
        ``defer_tenant_refresh=True`` and a prebuilt directory resolver, then runs
        ONE ``refresh_aggregates`` only if a document did work. When concepts are
        on, the cross-type collapse runs once after the batch, not per document.

        Never raises an ``Exception``, like :meth:`reconcile`. A document whose
        reconcile fails is logged (class only) and counted as ``failed``, and the
        rest go on -- unless the connection itself is dead, which would fail every
        remaining document: the batch then stops as a batch-level failure. A
        batch-level failure is logged and returned in ``error``, keeping the
        counts of a loop that had finished. ``progress`` (when given) receives a
        ready-to-print line every :data:`PROGRESS_EVERY` documents, after the
        last one, and :data:`REFRESH_LINE` before the one tenant refresh; this
        module owns the wording, the caller owns the output stream.

        **Crash window.** Each document commits its watermark as it goes, and the
        tenant refresh runs once at the end. An interrupt (Ctrl-C, SIGTERM) in
        between leaves ``graph_relationships`` and the AGE ``CO_OCCURS`` mirror
        stale, and a rerun cannot see it: every document then skips, so no
        refresh runs. A ``BaseException`` is therefore logged and announced
        through ``progress`` with the repair (``brain graphrag refresh``), then
        re-raised.
        """
        ids = list(document_ids)
        if not self._enabled:
            return ReconcileManyResult(total=len(ids))
        batch = _Batch(len(ids), progress)
        built: BuildResult | None = None
        try:
            if not self._age_ready(conn):
                return ReconcileManyResult(total=batch.total)
            built = build_graph(
                conn,
                ids,
                backend=self._backend,
                config=self._config,
                progress=batch.on_document,
                extractor=self._extractor,
                on_error=partial(_on_document_error, conn, batch),
                before_refresh=partial(batch.say, REFRESH_LINE),
            )
            self._collapse_concepts(conn)
        except Exception as exc:  # noqa: BLE001 -- best-effort: never block the caller
            failure = describe_failure(exc)  # class only, as in reconcile
            _logger.warning(
                "graph sync (reconcile_many) aborted after %d of %d docs: %s; "
                "repair with `brain graphrag refresh`",
                batch.processed,
                batch.total,
                failure,
            )
            return batch.result(built, error=failure)
        except BaseException:
            # The crash window (docstring): tell the operator, then let it go.
            _logger.warning(
                "graph sync (reconcile_many) interrupted after %d of %d docs; "
                "repair with `brain graphrag refresh`",
                batch.processed,
                batch.total,
            )
            batch.say(batch.interrupted_line())
            raise
        return batch.result(built)

    def _collapse_concepts(self, conn: psycopg.Connection[Any]) -> None:
        """Run the cross-document concept type-collapse (Bug A) when concepts are on.

        Runs AFTER the reconcile has written + committed the mentions and
        contributions (its own top-level transaction), so a zero-mention source
        GC inside the collapse can never orphan an id the pending mention-insert
        still references. Only meaningful when concepts are active (the catalog
        is otherwise person-only, which this never touches); idempotent + a cheap
        catalog scan no-op when nothing is fragmented, so a batch runs it once at
        the end. Late import keeps the person-only path from pulling the
        extractor transport at module load.
        """
        if not (self._config.concepts_enabled and self._extractor is not None):
            return
        from .cross_type import collapse_cross_type_concepts

        collapse_cross_type_concepts(
            conn,
            self._config.tenant_id,
            self._backend,
            config=self._config,
        )

    def remove(self, conn: psycopg.Connection[Any], document_id: str) -> None:
        """Remove one document from the people graph after a delete.

        Never raises -- same best-effort discipline as :meth:`reconcile`.
        """
        if not self._enabled:
            return
        try:
            if not self._age_ready(conn):
                return
            remove_document(
                conn, document_id, backend=self._backend, config=self._config
            )
        except Exception as exc:  # noqa: BLE001 -- best-effort: never block a delete
            _logger.warning(
                "graph sync (remove) skipped for doc %s: %s; "
                "the graph is recomputable via `brain graphrag build`",
                document_id,
                describe_failure(exc),  # class only, as in reconcile
            )

    def _age_ready(self, conn: psycopg.Connection[Any]) -> bool:
        """Gate + lazily provision: True iff AGE is usable on ``conn``.

        Returns ``False`` (caller skips) when the database does not ship AGE
        (stock pgvector) or the extension is not yet installed/loadable. When
        AGE is ready, lazily bootstraps the backend's labels + property indexes
        once per syncer -- idempotent, and only attempted on an autocommit
        connection (AGE catalog DDL needs it; the CLI / MCP write paths run
        autocommit). On a non-autocommit connection the bootstrap is skipped and
        reconcile relies on `brain init` having provisioned the graph; if it
        hasn't, the reconcile attempt fails and is caught by the caller.
        """
        if not age_extension_available(conn):
            return False
        if not load_age(conn):
            return False
        if not self._bootstrapped and conn.autocommit:
            self._backend.bootstrap(conn)
            self._bootstrapped = True
        return True


def _log_reconcile_skip(document_id: str, exc: Exception) -> None:
    """Log one document's swallowed reconcile failure (single + batch paths)."""
    _logger.warning(
        "graph sync (reconcile) skipped for doc %s: %s; "
        "the graph is recomputable via `brain graphrag build`",
        document_id,
        # Class only: a psycopg DETAIL can quote row values (entity names).
        describe_failure(exc),
    )


def _on_document_error(
    conn: psycopg.Connection[Any], batch: _Batch, document_id: str, exc: Exception
) -> None:
    """``build_graph``'s ``on_error`` for a batch: count + log the doc, stop on a dead link.

    A broken or closed connection fails every remaining document fast, which
    would log one line per document and report hundreds of ``failed``. Raising
    here stops the batch instead; :meth:`GraphSyncer.reconcile_many` reports it
    once, as a batch-level error.
    """
    batch.record_failure(document_id)
    _log_reconcile_skip(document_id, exc)
    if conn.broken or conn.closed:
        # Raising skips build_graph's progress call for this document, so count
        # it as processed here, or the abort line would read "after 0/N docs".
        batch.stop_after_failure(document_id)
        raise GraphReconcileError(
            "graph sync connection lost; the batch stopped"
        ) from exc


class _Batch:
    """Progress lines and counts for one :meth:`GraphSyncer.reconcile_many` call.

    The counts are tallied per document as the loop runs, not read back from
    ``build_graph``'s return value, because a failure in the single post-loop
    refresh means ``build_graph`` never returns.
    """

    def __init__(self, total: int, sink: Callable[[str], None] | None) -> None:
        self.total = total
        self.processed = 0
        self.reconciled = 0
        self.skipped = 0
        self.failed = 0
        self._failed_ids: set[str] = set()
        self._sink = sink
        self._started = time.perf_counter()

    def say(self, line: str) -> None:
        """Send one ready-to-print line to the caller's sink, if any."""
        if self._sink is not None:
            self._sink(line)

    def record_failure(self, document_id: str) -> None:
        """Count one failed document (``on_error`` runs before its ``progress`` call)."""
        self.failed += 1
        self._failed_ids.add(document_id)

    def stop_after_failure(self, document_id: str) -> None:
        """Count a failed document as processed when no ``progress`` call will follow."""
        self.processed += 1
        self._failed_ids.discard(document_id)

    def on_document(self, count: int, document_id: str, result: ReconcileResult) -> None:
        """``build_graph``'s ``progress``: tally, then a line every PROGRESS_EVERY docs + the last.

        A failed document reports a placeholder ``skipped`` result; it was
        already counted by :meth:`record_failure`, so it is not counted again.
        """
        self.processed = count
        if document_id in self._failed_ids:
            self._failed_ids.discard(document_id)
        elif result.skipped:
            self.skipped += 1
        else:
            self.reconciled += 1
        if count % PROGRESS_EVERY == 0 or count == self.total:
            self.say(f"  - Graph: {count}/{self.total} docs ({self._elapsed():.0f}s)")

    def interrupted_line(self) -> str:
        """The repair hint printed when the batch is interrupted (crash window)."""
        return (
            f"  - Graph: interrupted after {self.processed}/{self.total} docs; the "
            "derived layers may be stale -- repair with `brain graphrag refresh`"
        )

    def result(
        self, built: BuildResult | None, *, error: str | None = None
    ) -> ReconcileManyResult:
        """The batch tally: ``built``'s counts when it returned, else the per-doc tallies."""
        if built is None:
            return ReconcileManyResult(
                total=self.total,
                ran=True,
                processed=self.processed,
                reconciled=self.reconciled,
                skipped=self.skipped,
                failed=self.failed,
                elapsed_s=self._elapsed(),
                error=error,
            )
        return ReconcileManyResult(
            total=self.total,
            ran=True,
            processed=built.processed,
            reconciled=built.reconciled,
            skipped=built.skipped + built.skipped_deleted,
            failed=built.failed,
            elapsed_s=self._elapsed(),
            error=error,
        )

    def _elapsed(self) -> float:
        return time.perf_counter() - self._started


def make_graph_syncer(
    cfg: Config,
    *,
    backend: GraphBackend | None = None,
    extractor: EntityExtractor | None = None,
) -> GraphSyncer:
    """Build the per-invocation :class:`GraphSyncer` from a resolved Config.

    The single source of truth for wiring the graph sync hook. CLI / MCP /
    watcher entry points call this once and thread the returned syncer through
    every write/delete path so they all share one :class:`ReconcileConfig`.

    When ``BRAIN_GRAPH_CONCEPTS`` is on (``cfg.graph_concepts``) and no
    ``extractor`` is injected, the concept-aspect extractor is built from the
    config (:func:`brain.graph_rag.extract.make_extractor`, using
    ``BRAIN_GRAPH_EXTRACT_MODEL``); tests inject a fake instead. With concepts
    off the extractor stays ``None`` and the syncer is person-only.
    """
    syncer_extractor = extractor
    if syncer_extractor is None and cfg.graph_concepts:
        # Late import keeps this module import-cheap (extract pulls in the
        # enrichment transport) for the common concepts-disabled path.
        from .extract import make_extractor

        syncer_extractor = make_extractor(cfg)
    return GraphSyncer(
        build_reconcile_config(cfg),
        enabled=cfg.graph_enabled,
        backend=backend,
        extractor=syncer_extractor,
    )
