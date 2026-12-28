"""Long-running watcher for ``brain vault sync --watch``.

A watcher daemon that reconciles vault edits into the DB without the user
having to run ``brain vault sync`` after every save. The lifecycle is:

1. Run a one-shot ``sync_vault`` on startup so any edits made while the
   watcher was off get caught up.
2. Start a watchdog ``Observer`` that emits filesystem events from the OS
   (FSEvents on macOS, inotify on Linux). The Observer runs on its own
   thread and pushes raw events through ``_Handler.on_any_event``.
3. ``_Handler.on_any_event`` filters out non-``.md`` paths, hidden
   directories, templates, and attachments, then debounces per absolute
   path with a timer from ``state.timer_factory``. When a path's debounce
   fires it enqueues a ``_Job`` onto the worker queue.
4. A single worker thread consumes the queue serially. It owns the only
   DB connection used by the watcher (we never share a psycopg connection
   across threads). Each job runs ``sync_one_file`` (created/modified) or
   removes the row + relinks (deleted) for the affected path. Errors from
   one job never kill the worker — they're logged and the loop continues.
5. SIGINT / SIGTERM flip a ``threading.Event``; the main thread stops the
   Observer, cancels pending debounce timers and enqueues each one's job
   (``_drain_pending_timers``), then joins the worker.

Concurrency invariants worth restating:

- Exactly one psycopg connection lives in the worker thread. The Observer
  thread never touches the DB. The main thread never touches the DB
  after the startup sync returns. (Sharing connections across threads
  triggers psycopg ``InterfaceError: another command is already in
  progress`` under load.)
- ``state.pending_timers`` is only touched while holding ``state.lock``, a
  short mutex. ``state.jobs`` is a thread-safe ``Queue`` the worker reads
  without that lock; the worker never takes ``state.lock``.
- A debounce timer's ``_fire`` acts only on its OWN ``pending_timers`` entry
  and enqueues under ``state.lock``; the drain and the overflow flush keep each
  entry's delete/move job; a timer that cannot start delivers its job directly,
  and a scheduling error never escapes into the observer thread. A superseded
  move is delivered first, and a drained (closed) watcher accepts no event. A
  rename onto a different document deletes the old row (``move_identity``).
  Graph syncs run on one background lane (``graph_lane``), so a slow startup
  reconcile never delays observing the vault. The worker and the lane reconnect
  after a Postgres restart (``db_reconnect``), which split the worker's job body
  out into ``_run_job`` (bound per job by ``_job_runner``, so a re-run always
  syncs); ``WATCHER_CONNECT_TIMEOUT_S`` keeps a shutdown-time connect inside the
  shutdown windows. A delete (or a move's source) dropped after close or left
  unapplied at shutdown, a delete's id lost with its connection, and a graph
  remove the lane could not apply are journaled and replayed at the next start
  (``owed_work``, RM-26), as are the lane's removes after a setup failure and a
  worker past its join's queue and in-flight job (it then starts no job); every
  job settles its captured ids (``settle_capture``). docs/ceiling-table.md records that wiring.
  Every sync's ``report.errors`` is counted in ``state.sync_errors`` and the shutdown
  summary (FT-03; sync logs each one); docs/ceiling-table.md records that growth.
  These are the 2026-10-22 race fixes, reasoned at ``_fire``,
  ``_supersede_pending`` and the drain; docs/ceiling-table.md records them.
- The debounce buffer is capped (``_MAX_PENDING``) so a runaway editor
  spamming events can't OOM the process; on overflow we trigger an
  immediate full sync and clear the buffer.

Fence-only writes (Phase D, Task D.5):

The metadata-aware linker rewrites a fenced ``BRAIN_DERIVED_*`` section
inside every affected ``_ingested/`` body whenever derived edges are
rebuilt (`docs/specs/2026-04-30-derived-edges-in-bodies-design.md`).
Decision Q4=(b) means the renderer rewrites the fence even when its
content is byte-identical, which guarantees a filesystem mtime bump and
therefore another watch event. Without dedup, that event would re-enter
``sync_one_file`` → ``rebuild_derived_for`` → ``rewrite_derived_fences``
and we'd loop forever.

The dedup lives in the worker: every successful sync caches
``strip_fence(file_contents)`` keyed by absolute path. When a later
event fires for that path, the worker reads the file, strips the fence,
and compares to the cache. Fence-only changes (or no change at all) skip
``sync_one_file``. Cold start (first sight of a path), cache miss after a
delete, or any genuine body change all fall through to the normal sync
path, so we never silently drop a real edit.
"""
from __future__ import annotations

import contextlib
import logging
import os
import queue
import signal
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import psycopg
from watchdog.events import (
    FileSystemEvent,
    FileSystemEventHandler,
)
from watchdog.observers.api import BaseObserver
from watchdog.observers.polling import PollingObserver as Observer

# brain (2026-05-08): use PollingObserver instead of watchdog's default
# Observer (which on macOS dispatches via FSEventsObserver). On Python 3.13
# the FSEvents backend silently stops delivering events: the Observer
# starts cleanly and stays alive, but `on_any_event` is never called.
# No error, no log. Both this watcher and `brain.wiki.build_watcher` were
# affected — every edit to a vault `.md` was invisible until manual sync.
# PollingObserver scans the tree on a timer (default 1s) and synthesizes
# events from mtime/size diffs. CPU cost is a stat() per file per second
# (negligible for ~1100 docs); latency is the polling interval.
from ..errors import describe_failure
from ..ingest import Embedder
from ..log_rotation import default_log_dir, start_background_rotator
from .db_reconnect import ReconnectAbandoned, ReconnectingConnection
from .debounce_timer import DebounceTimer, TimerFactory, daemon_timer
from .derived_links.fence import strip_fence
from .graph_lane import LOST_REMOVES_REPAIR, GraphLane
from .move_identity import is_another_document
from .owed_work import (
    DeleteCapture,
    OwedJournal,
    delete_vault_rows,
    replay_owed,
    settle_capture,
)
from .owed_work import vault_relative_posix as _vault_relative_posix
from .sync import SyncReport, sync_one_file, sync_vault

if TYPE_CHECKING:
    from .graph_lane import GraphSyncTarget

logger = logging.getLogger(__name__)


# Per-file actions the worker can run. A within-vault markdown rename is a
# single ``move`` job (carrying both src + dst) so the worker can UPDATE the
# row's ``vault_path`` in place — preserving the document id and, with it,
# every incoming backlink (``links.dst_document_id``). Moves whose
# destination leaves the vault (or stops being a ``.md`` file) still
# decompose into ``delete(src)`` + ``upsert(dst)`` in ``_classify_event``.
_Action = Literal["upsert", "delete", "move"]

# Hard cap on the debounce buffer. If the user (or an editor's autosave
# loop) outpaces this, we fall back to a full vault sync to recover —
# conceptually an admission-control valve, not a normal code path.
_MAX_PENDING = 1000

# How long shutdown waits for the graph lane's in-flight request to finish.
_LANE_CLOSE_TIMEOUT_S = 10.0
# How long shutdown waits for the worker thread.
_WORKER_JOIN_TIMEOUT_S = 10.0
# libpq connect_timeout for every watcher connection (the CLI's factory passes
# it). A connect attempt that starts after shutdown must fit inside both
# windows above, and libpq applies it per resolved address (localhost: two).
WATCHER_CONNECT_TIMEOUT_S = 2


@dataclass
class WatchConfig:
    """User-facing knobs for the watcher.

    ``debounce_ms`` is the per-path quiet period: rapid bursts (e.g. an
    editor's "save → reformat → save again" cycle) collapse into one sync
    after the path has been quiet for this long. The production default
    (500 ms) is comfortable on macOS FSEvents which itself coalesces;
    tests use a much smaller value (10 ms) to stay snappy without
    sleeping.

    ``prune`` is plumbed through to the startup ``sync_vault`` call only —
    we don't auto-prune in response to single-file delete events because
    we don't want a race between "file moved to a temp dir while editor
    saves" and "row gone from DB" to cause data loss. A delete event
    triggers a row-removal for that single document, which is precise.

    ``on_event`` is a test-only hook called once per debounced job *just
    before* it's enqueued. Production passes ``None``; tests pass a
    closure to assert which paths actually made it through filtering.
    """

    vault_path: Path
    debounce_ms: int = 500
    prune: bool = False
    on_event: Callable[[_Action, Path], None] | None = None
    # Plumbed from ``brain vault sync --no-link-rewrite``: when False, neither
    # the startup full sync nor the per-file sync will rewrite vault-tier
    # ``[[…]]`` markers to vault-root-relative path form. The rewrite is on
    # by default — ``False`` is opt-out for users who want to preserve the
    # exact authored shape of their wiki-links.
    link_rewrite: bool = True
    # Plumbed from ``Config.owner_participants`` (env: BRAIN_OWNER_PARTICIPANTS):
    # identifiers (emails / display names, lowercased + trimmed at config-load
    # time) stripped from each ``DocSnapshot.participant_keys`` before R2/R3
    # rule evaluation in the linker pass. Empty frozenset (default) disables
    # the filter — used by every existing test.
    owner_participants: frozenset[str] = frozenset()


@dataclass
class _Job:
    """One unit of work for the worker thread.

    ``dest_path`` is only set for ``move`` jobs — it carries the rename
    destination so the worker can UPDATE ``documents.vault_path`` from
    ``abs_path`` (the source) to ``dest_path`` in place, preserving the
    document id and every incoming backlink. It stays ``None`` for every
    other action.
    """

    action: _Action
    abs_path: Path
    dest_path: Path | None = None
    # A delete's row id, read before deleting, kept across a reconnect re-run (RM-26).
    capture: DeleteCapture = field(default_factory=DeleteCapture, compare=False, repr=False)


@dataclass
class _WatcherState:
    """Mutable state shared across threads — guarded by ``lock``."""

    # Path -> (its armed debounce timer, the job it will enqueue). Keeping the
    # job lets the shutdown drain enqueue it as-is instead of an ``upsert``.
    pending_timers: dict[Path, tuple[DebounceTimer, _Job]] = field(default_factory=dict)
    # Builds each per-path debounce timer. Tests inject a manual timer (see
    # ``brain.vault.debounce_timer``) so timer races replay without sleeps.
    timer_factory: TimerFactory = daemon_timer
    lock: threading.Lock = field(default_factory=threading.Lock)
    stop_event: threading.Event = field(default_factory=threading.Event)
    jobs: queue.Queue[_Job | None] = field(default_factory=queue.Queue)
    # Set by the shutdown drain under ``lock``: a closed watcher arms no timer
    # and enqueues nothing, so no job can land behind the sentinel.
    closed: bool = False
    dropped_after_close: int = 0
    owed: OwedJournal | None = None  # RM-26: work a shutdown would lose
    # The job the worker is running, and whether shutdown stopped waiting for it
    # (RM-26): past its join, a finished job's graph removes meet a closed lane.
    current_job: _Job | None = None
    worker_abandoned: bool = False
    # The graph lane run_watcher built, if any (tests barrier on it).
    graph_lane: GraphLane | None = None
    # ``processed`` and ``errors`` accumulate over the watcher's lifetime
    # so the final shutdown report can summarize "watched 14 files; 1
    # error". Only the worker thread touches them, so no lock is needed.
    processed: int = 0
    errors: int = 0
    # FT-03: files a sync recorded in ``report.errors`` (sync logs each one). Kept apart
    # from ``errors``, which counts jobs that raised.
    sync_errors: int = 0
    skipped_fence_only: int = 0
    # Cache of the fence-stripped body last observed AFTER a successful
    # sync, keyed by absolute path. Lets the worker detect fence-only
    # rewrites (the linker's `BRAIN_DERIVED_*` section regen) and skip a
    # redundant ``sync_one_file`` that would just re-trigger the same
    # rewrite, looping forever. Only the worker thread touches this dict
    # — no lock is needed for the same reason ``processed`` doesn't
    # take one.
    body_cache: dict[Path, str] = field(default_factory=dict)


def run_watcher(
    conn_factory: Callable[[], psycopg.Connection[Any]],
    *,
    embedder: Embedder,
    config: WatchConfig,
    observer_factory: Callable[[], BaseObserver] | None = None,
    install_signal_handlers: bool = True,
    graph_syncer: GraphSyncTarget | None = None,
    enable_log_rotation: bool = False,
    owed_journal: Path | None = None,
) -> SyncReport:
    """Block until SIGINT/SIGTERM, watching ``config.vault_path``.

    On entry, performs a one-shot full sync so any edits made while the
    watcher was off are picked up. Then starts a watchdog ``Observer``
    plus a worker thread, and parks the main thread on
    ``state.stop_event`` until a signal fires.

    Returns the startup ``SyncReport`` so the CLI can print "watching
    after initial sync: created 3, updated 0…" before parking.

    ``conn_factory`` MUST return a fresh psycopg connection each call;
    the watcher takes ownership of exactly one connection (lives in the
    worker thread for the duration of the watcher) and closes it on
    shutdown. Production passes ``lambda: psycopg.connect(database_url)``
    via the CLI; tests pass a closure that opens the test DB.

    ``observer_factory`` defaults to watchdog's real ``Observer``; tests
    inject a fake to avoid actually touching the OS watcher subsystem.

    ``install_signal_handlers`` defaults to True. Tests set this to False
    so they can drive shutdown via ``state.stop_event`` directly without
    interfering with pytest's own signal handling.

    ``enable_log_rotation`` defaults to False so library callers and tests
    never spawn a background rotator thread. The CLI passes True for the real
    ``brain vault sync --watch`` daemon, which keeps its launchd stderr log
    size-capped for as long as it stays up.

    ``owed_journal`` (RM-26) is the owed-work journal (``brain.vault.owed_work``):
    replayed after the startup sync, appended to at shutdown. ``None``, the
    default, disables it so library callers and tests never share one.
    """
    state = _WatcherState()
    if owed_journal is not None:
        state.owed = OwedJournal(owed_journal, config.vault_path)

    # Keep this daemon's launchd logs bounded while it is UP. The shim wrapper
    # rotates once before exec, which caps the crash-loop shape (process dies,
    # launchd respawns, repeat — this is what produced a 496 MB err.log); this
    # covers the complementary case where the process stays alive for weeks and
    # writes errors from its internal loop.
    #
    # Off by default so library callers and the test suite never get a stray
    # rotator thread; only the real `brain vault sync --watch` daemon opts in.
    if enable_log_rotation:
        start_background_rotator(default_log_dir())

    # brain (2026-10-22, startup blind): every graph sync goes through ONE lane
    # thread (``graph_lane``), so the startup sync's graph pass only enqueues
    # and the watcher goes live once the file reconcile is done.
    lane = GraphLane(graph_syncer, conn_factory) if graph_syncer is not None else None
    state.graph_lane = lane

    # 1. Startup sync. Use a short-lived connection scoped to this call —
    #    we don't want to hold a connection while parked on the stop event.
    startup_conn = conn_factory()
    try:
        startup_conn.autocommit = True
        report = sync_vault(
            startup_conn,
            embedder=embedder,
            vault_path=config.vault_path,
            prune=config.prune,
            dry_run=False,
            link_rewrite=config.link_rewrite,
            owner_participants=config.owner_participants,
            graph_syncer=lane,
        )
        _count_sync_errors(state, report)
        # WARNING when nonzero: the daemon configures no logging, so only WARNING and
        # above reach its launchd err.log (``logging.lastResort``).
        logger.log(
            logging.WARNING if report.errors else logging.INFO,
            "vault watcher: startup sync done (%d sync error%s)",
            len(report.errors),
            "" if len(report.errors) == 1 else "s",
        )
        if owed_journal is not None:  # after the sync, so a rename keeps its row
            replay_owed(startup_conn, config.vault_path, lane, journal=owed_journal)
    finally:
        startup_conn.close()

    # RM-26: the replay may have queued graph removes on the unstarted lane and
    # rotated the journal; a setup failure from here to lane.start() re-owes them.
    try:
        # 2. Worker thread. Owns the long-lived DB connection and consumes
        #    jobs from the queue. ``daemon=True`` so a crashing worker
        #    doesn't prevent process exit; we still join below for clean
        #    shutdown.
        worker_conn = conn_factory()
        worker_conn.autocommit = True
        # brain (2026-10-22, DB reconnect): re-opened after a Postgres restart. The
        # first connect stays here, so a DB that is down at startup still fails fast;
        # the backoff sleep is the stop event, so shutdown wakes it.
        worker_link = ReconnectingConnection(
            conn_factory,
            label="worker",
            sleep=state.stop_event.wait,
            stopping=state.stop_event.is_set,
            conn=worker_conn,
        )
        worker_thread = threading.Thread(
            target=_worker_loop,
            args=(worker_link, embedder, config, state, lane),
            name="brain-vault-watcher-worker",
            daemon=True,
        )
        worker_thread.start()

        # 3. Observer + handler. The handler is a thin shim that turns
        #    watchdog events into ``_Job``s via the debounce path. The
        #    Observer runs on its own thread (managed by watchdog).
        factory = observer_factory or Observer
        observer = factory()
        # ``scheduled_dirs`` (shared by reference with the handler) tracks every
        # top-level directory that already has a recursive watch, so the handler
        # can schedule one for a NEW top-level dir created after startup without
        # double-scheduling the ones we set up here.
        scheduled_dirs: set[Path] = set()
        handler = _Handler(
            config=config,
            state=state,
            observer=observer,
            scheduled_dirs=scheduled_dirs,
        )
        # brain (2026-05-08): schedule per non-hidden top-level subdir + root
        # non-recursively, instead of `recursive=True` on the vault root.
        # PollingObserver snapshots every file in the watched tree on every
        # poll cycle; with `recursive=True` on a vault that contains
        # `<vault>/.quartz/node_modules` (~60k+ files) the snapshot work
        # starves the polling thread and edits stop being detected. The
        # event filter (_filter_path) already drops paths under hidden dirs,
        # so excluding them from the WATCHED tree is correct + cheap.
        #
        # brain (2026-07-12, Task 3.1): a NEW top-level dir created after this
        # loop runs is scheduled on the fly by the handler (see
        # _Handler._maybe_watch_new_directory), so files inside it are no longer
        # invisible until restart.
        scheduled_names: list[str] = []
        observer.schedule(handler, str(config.vault_path), recursive=False)
        for child in config.vault_path.iterdir():
            if child.is_dir() and not child.name.startswith("."):
                observer.schedule(handler, str(child), recursive=True)
                # A subdir that vanished between iterdir and resolve leaves the
                # watch above standing; just skip the dedup bookkeeping for it.
                with contextlib.suppress(OSError):
                    scheduled_dirs.add(child.resolve())
                scheduled_names.append(child.name)
        logger.info(
            "vault watcher: scoped polling on top-level dirs: %s",
            ", ".join(scheduled_names) or "(none)",
        )
        observer.start()

        # 4. Signal handlers. SIGINT for Ctrl-C, SIGTERM for systemd /
        #    process managers. We can only install these from the main
        #    thread — Python enforces this — and the CLI calls run_watcher
        #    from the main thread, so this is fine. Tests set
        #    ``install_signal_handlers=False`` to skip this.
        previous_handlers: dict[signal.Signals, Any] = {}
        if install_signal_handlers:
            def _signal_handler(signum: int, _frame: Any) -> None:
                logger.info("vault watcher: received signal %s, shutting down", signum)
                state.stop_event.set()

            for sig in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[sig] = signal.signal(sig, _signal_handler)

        # Start the lane LAST, right before the stop-wait whose finally closes it,
        # so no setup failure can leak its thread; requests just queue until now.
        if lane is not None:
            lane.start()
    except BaseException:
        if state.owed is not None and lane is not None:
            state.owed.owe_graph_removes(lane.undrained_removes())
        raise
    try:
        # Block until a signal (or test) flips the stop_event.
        state.stop_event.wait()
    finally:
        # Restore previous signal handlers so a follow-up CliRunner /
        # KeyboardInterrupt still behaves as the test runner expects.
        for sig, prev in previous_handlers.items():
            signal.signal(sig, prev)

        # 5. Shutdown.
        observer.stop()
        observer.join(timeout=5.0)

        _drain_pending_timers(state, config)
        # Sentinel tells the worker its queue is now closed.
        state.jobs.put(None)
        worker_thread.join(timeout=_WORKER_JOIN_TIMEOUT_S)
        if worker_thread.is_alive():
            # The worker is mid-statement (a sync_vault call, an embed
            # request, etc.) or reconnecting, past our patience. Closing the
            # connection from the main thread now would race against the
            # worker and raise from its thread while we're trying to return
            # cleanly. The thread is a daemon — it carries the orphaned
            # connection on its back, and Postgres reaps the backend after
            # its idle timeout.
            logger.warning(
                "vault watcher: worker thread did not exit within %ss (still running a job, "
                "or reconnecting to the DB); leaving its connection to it, not racing a close",
                _WORKER_JOIN_TIMEOUT_S,
            )
            # RM-26: it may never reach the queue, nor finish (or hand on) its job.
            state.worker_abandoned = True  # set BEFORE reading current_job
            _owe(state, _take_queued(state))  # first, so the worker can dequeue less
            if (in_flight := state.current_job) is not None:
                _owe_in_flight(state, in_flight)
        else:
            try:
                # The CURRENT connection: a reconnect may have replaced worker_conn.
                worker_link.close()
            except psycopg.Error:
                # Connection may already be closed (e.g. server-side timeout) —
                # nothing to recover, just don't crash on shutdown.
                logger.debug(
                    "vault watcher: worker connection already closed"
                )
        # After the worker, so every live graph request is in: drops pending
        # reconciles (redone by the next startup), drains removes.
        lane_exited = lane is None or lane.close(timeout=_LANE_CLOSE_TIMEOUT_S)
        undrained = lane.undrained_removes() if lane is not None else []
        if state.owed is not None:
            state.owed.owe_graph_removes(undrained)  # RM-26: replayed at the next start
        if not lane_exited:
            logger.warning(
                "vault watcher: graph lane still finishing a request or reconnecting; %d "
                "graph remove(s) may not be applied (%s): %s",
                len(undrained),
                ", ".join(undrained) or "none",
                LOST_REMOVES_REPAIR,
            )

    logger.log(
        logging.WARNING if state.sync_errors or state.errors else logging.INFO,
        "vault watcher: stopped after %d events (%d errors, %d sync error%s)",
        state.processed,
        state.errors,
        state.sync_errors,
        "" if state.sync_errors == 1 else "s",
    )
    return report


# ---------------------------------------------------------------------------
# Internal helpers — event classification, debouncing, worker loop.
# ---------------------------------------------------------------------------


class _Handler(FileSystemEventHandler):
    """Watchdog handler that funnels events into our debounce path.

    Kept deliberately small: classification + filtering live in
    ``_classify_event``, debouncing lives in ``_schedule_debounced``,
    job execution lives in ``_worker_loop``. The handler just glues
    them together.
    """

    def __init__(
        self,
        *,
        config: WatchConfig,
        state: _WatcherState,
        observer: BaseObserver | None = None,
        scheduled_dirs: set[Path] | None = None,
    ) -> None:
        self._config = config
        self._state = state
        # ``observer`` + ``scheduled_dirs`` let the handler schedule a
        # recursive watch on a NEW top-level directory created after startup
        # (see :meth:`_maybe_watch_new_directory`). Both are optional so a
        # handler can be constructed standalone in tests; production always
        # passes them from :func:`run_watcher`.
        self._observer = observer
        self._scheduled_dirs = (
            scheduled_dirs if scheduled_dirs is not None else set()
        )

    def on_any_event(self, event: FileSystemEvent) -> None:
        # ``on_any_event`` fires for every event type — we route
        # everything through one classifier rather than per-type
        # handlers so the filtering logic lives in one place.
        try:
            # A brand-new top-level directory (and every file under it) is
            # invisible to the startup-enumerated recursive watches; schedule
            # one on the fly before classifying the (directory) event, which
            # itself has no per-file action.
            self._maybe_watch_new_directory(event)
            classified = _classify_event(event, self._config.vault_path)
        except Exception:
            # Defensive: a misbehaving event must never kill the
            # observer thread. Log and move on.
            logger.exception("vault watcher: classify failed for %r", event)
            return
        if classified is None:
            return
        for action, path, dest in classified:
            try:
                _schedule_debounced(self._config, self._state, action, path, dest)
            except Exception:
                # Same guard as classify (2026-10-22): e.g. "can't start new
                # thread" must not kill the observer thread and all later events.
                logger.exception("vault watcher: schedule failed for %s %s", action, path)

    def _maybe_watch_new_directory(self, event: FileSystemEvent) -> None:
        """Schedule a recursive watch for a NEW top-level directory.

        The vault root is watched non-recursively and per-subdir recursive
        watches are enumerated only once, at startup, so a top-level directory
        created afterwards — and every ``.md`` file under it — would be
        invisible until the watcher restarted. When such a directory is
        created we schedule a recursive watch on it (so future edits inside it
        are seen) and enqueue any ``.md`` files that already exist in it (they
        predate the watch, so the polling observer treats them as baseline and
        never emits a create event for them).

        Only NEW directories DIRECTLY under the vault root are handled: a
        nested directory is already covered by its top-level ancestor's
        recursive watch, and scheduling a second watch would double-deliver
        every event. Hidden directories (``.git/`` etc.) are skipped, matching
        the startup schedule filter.
        """
        if self._observer is None:
            return
        if not event.is_directory or event.event_type != "created":
            return
        new_dir = _to_path(event.src_path)
        vault_path = self._config.vault_path
        try:
            resolved = new_dir.resolve()
            relative = resolved.relative_to(vault_path.resolve())
        except (ValueError, OSError):
            return
        # Top-level == exactly one path component directly under the root.
        if len(relative.parts) != 1 or relative.parts[0].startswith("."):
            return
        if resolved in self._scheduled_dirs:
            return
        self._observer.schedule(self, str(new_dir), recursive=True)
        self._scheduled_dirs.add(resolved)
        logger.info(
            "vault watcher: scheduled recursive watch on new top-level dir %s",
            relative.parts[0],
        )
        # Enqueue notes that already exist inside the new dir — they predate
        # the watch and would otherwise never generate a create event.
        try:
            existing = sorted(new_dir.rglob("*.md"))
        except OSError:
            return
        for md in existing:
            filtered = _filter_path(md, vault_path)
            if filtered is not None:
                _schedule_debounced(
                    self._config, self._state, "upsert", filtered, None
                )


def _classify_event(
    event: FileSystemEvent, vault_path: Path
) -> list[tuple[_Action, Path, Path | None]] | None:
    """Decide what to do with a watchdog event.

    Returns a list of ``(action, absolute_path, dest_path)`` tuples — usually
    one entry with ``dest_path=None``. A within-vault ``.md`` rename becomes a
    single ``("move", src, dst)`` so the worker can UPDATE the row's
    ``vault_path`` in place, preserving the document id and every incoming
    backlink. A move whose destination leaves the vault (or stops being a
    ``.md`` file) still decomposes into ``("delete", src, None)`` +
    ``("upsert", dst, None)``. Returns ``None`` to skip the event entirely.

    Note: editors that emulate a rename as an atomic delete+create (and
    cross-device moves) emit no ``FileMovedEvent`` — those arrive as separate
    ``deleted`` / ``created`` events and keep the delete+upsert behavior, so a
    heavily-linked note renamed that way still relies on a full
    ``brain vault sync`` to restore its incoming backlinks.

    Filtering rules (kept conservative — the worker can always re-derive
    state from the DB if a real edit slipped past, but we do NOT want to
    waste cycles on every byte-level FSEvent):

    - directory events are skipped (we sync per-file)
    - non-``.md`` paths are skipped (editor temp files, ``.DS_Store``,
      attachments, etc.)
    - paths with any hidden component (starts with ``.``) are skipped —
      catches ``.git/``, ``.obsidian/``, VSCode's ``.vscode/`` etc.
    - paths under ``_templates/`` or ``_attachments/`` are skipped —
      the sync engine itself ignores these so syncing them is wasted work
    """
    if event.is_directory:
        return None

    event_type = event.event_type  # 'created' | 'modified' | 'deleted' | 'moved'
    if event_type == "moved":
        # Watchdog's FileMovedEvent exposes both src and dest. Path values
        # are typed as ``bytes | str`` upstream — decode bytes paths via
        # ``os.fsdecode`` so Path() accepts them on every platform.
        src = _filter_path(_to_path(event.src_path), vault_path)
        dest_attr = getattr(event, "dest_path", None)
        dst = _filter_path(_to_path(dest_attr), vault_path) if dest_attr else None
        if src is not None and dst is not None:
            # Within-vault markdown rename: thread it as a single ``move`` so
            # the worker UPDATEs ``vault_path`` in place instead of
            # delete-cascading (then re-inserting) the row, which would wipe
            # every incoming backlink pointing at the moved doc.
            return [("move", src, dst)]
        results: list[tuple[_Action, Path, Path | None]] = []
        if src is not None:
            results.append(("delete", src, None))
        if dst is not None:
            results.append(("upsert", dst, None))
        return results or None

    path = _filter_path(_to_path(event.src_path), vault_path)
    if path is None:
        return None
    action: _Action = "delete" if event_type == "deleted" else "upsert"
    return [(action, path, None)]


def _to_path(raw: str | bytes) -> Path:
    """Coerce a watchdog event path (``bytes | str``) into a ``Path``.

    Watchdog declares event paths as ``bytes | str`` because some
    backends (e.g. inotify on Linux) can surface raw bytes. We decode
    eagerly via ``os.fsdecode`` so the rest of the watcher uses
    ``pathlib.Path`` exclusively.
    """
    if isinstance(raw, bytes):
        return Path(os.fsdecode(raw))
    return Path(raw)


def _filter_path(path: Path, vault_path: Path) -> Path | None:
    """Return the absolute path if it's a syncable ``.md`` file, else None.

    The full filter ladder lives here so ``_classify_event`` (which
    handles move events with two paths) can reuse it without
    duplication.
    """
    abs_path = path if path.is_absolute() else (vault_path / path)
    try:
        relative = abs_path.resolve().relative_to(vault_path.resolve())
    except ValueError:
        # Outside the vault — should not happen since the Observer
        # watches inside the vault, but defensive.
        return None
    except OSError:
        # ``resolve()`` can fail on a vanished file (deleted events).
        # Fall back to lexical comparison: strip the vault prefix
        # without touching the FS.
        try:
            relative = abs_path.relative_to(vault_path)
        except ValueError:
            return None
    if abs_path.suffix.lower() != ".md":
        return None
    parts = relative.parts
    if not parts:
        return None
    # Hidden directories anywhere in the path — covers .git, .obsidian,
    # editor scratch dirs, etc.
    if any(part.startswith(".") for part in parts):
        return None
    first = parts[0]
    if first in {"_templates", "_attachments"}:
        return None
    return abs_path


def _schedule_debounced(
    config: WatchConfig,
    state: _WatcherState,
    action: _Action,
    path: Path,
    dest: Path | None = None,
) -> None:
    """Cancel any pending timer for ``path`` and start a new one.

    Each new event for the same path resets the debounce timer to
    ``config.debounce_ms`` from now. Once the path goes ``debounce_ms``
    without a new event, the timer fires and enqueues a job. ``dest`` is the
    rename destination for a ``move`` action (``None`` otherwise), keyed on
    ``path`` (the source). Repeated reports of the same move coalesce; a
    pending move superseded by a different job is delivered first
    (``_supersede_pending``); a closed watcher schedules nothing.

    If the pending-timer dict overflows (a misbehaving editor or a
    bulk-replace operation), we fall back to "trigger an immediate full
    sync, then clear the buffer" — bounded resource usage trumps
    incremental optimization here.
    """
    delay = max(config.debounce_ms, 0) / 1000.0

    def _fire() -> None:
        # brain (2026-10-22, _fire race): ``cancel()`` cannot stop a callback
        # that has already started, so this may run after ``timer`` was
        # superseded, flushed by overflow, or drained at shutdown. Act only if
        # the entry is still OUR timer: popping by path stole a successor's
        # entry, producing two jobs and an orphan the drain never saw. Whoever
        # removed our entry covers it: a successor (enqueuing a superseded move
        # first), the drain (this very job), or the overflow flush (full sync
        # for upserts, each delete/move job itself). So returning loses nothing.
        # Check, pop and enqueue under one lock so a shutdown drain can never
        # slip between the pop and the put, which leaves the job behind the
        # sentinel. ``jobs`` is unbounded, so ``put`` never blocks.
        with state.lock:
            entry = state.pending_timers.get(path)
            if entry is None or entry[0] is not timer:
                return
            del state.pending_timers[path]
            _enqueue(state, job, config=config)

    job = _Job(action=action, abs_path=path, dest_path=dest)
    with state.lock:
        if state.closed:
            # brain (2026-10-22): an observer that outlived observer.join(5.0)
            # delivered this after the drain. Drop it, logged once; the next
            # startup sync_vault reconciles an upsert, and a delete is owed.
            state.dropped_after_close += 1
            if state.dropped_after_close == 1:
                logger.warning("vault watcher: dropping events after shutdown")
            _owe(state, [job])  # RM-26 (H-2): the startup sync never prunes a delete
            return
        overflowing = len(state.pending_timers) - (path in state.pending_timers) >= _MAX_PENDING
        if not overflowing:
            # Build AND start the timer BEFORE touching the existing entry, so a
            # raising factory leaves that entry, and its job, pending and armed.
            # Starting before the store is safe: _fire blocks on this lock, then
            # finds its own entry.
            timer = state.timer_factory(delay, _fire)
            try:
                timer.start()
            except RuntimeError:
                # "can't start new thread": no timer, so no debounce. The newest
                # event wins at once, as debounce would have let it: supersede
                # the pending entry and deliver this job now (2026-10-22, PR #49).
                _supersede_pending(state, path, job, config)
                logger.exception("vault watcher: debounce timer failed to start; enqueued directly")
                _enqueue(state, job, config=config)
                return
        _supersede_pending(state, path, job, config)
        if overflowing:
            # Buffer overflow → drop everything, queue a full-vault sync.
            # That sync (prune=False) covers upserts only: it cannot remove a
            # deleted row or move one in place. So enqueue every flushed
            # delete/move job, and this call's, BEFORE it (2026-10-22, PR #49).
            flushed = [entry_job for _t, entry_job in state.pending_timers.values()] + [job]
            for pending, _pending_job in state.pending_timers.values():
                pending.cancel()
            state.pending_timers.clear()
            logger.warning(
                "vault watcher: debounce buffer overflow (%d pending) — "
                "scheduling full sync",
                _MAX_PENDING,
            )
            for kept in flushed:
                if kept.action != "upsert":
                    _enqueue(state, kept, config=config)
            _enqueue(
                state,
                _Job(action="upsert", abs_path=config.vault_path),
                config=config,
            )
            return
        state.pending_timers[path] = (timer, job)


def _supersede_pending(state: _WatcherState, path: Path, job: _Job, config: WatchConfig) -> None:
    """Pop and cancel ``path``'s pending entry; the caller holds ``state.lock``.

    A pending ``move`` superseded by a DIFFERENT job is enqueued first, so
    last-wins never loses an in-place rename (2026-10-22). Every other pair
    coalesces; docs/plans/2026-10-22-vault-watcher-shutdown-mixed-actions.md.
    """
    existing = state.pending_timers.pop(path, None)
    if existing is None:
        return
    existing[0].cancel()
    if existing[1].action == "move" and existing[1] != job:
        _enqueue(state, existing[1], config=config)


def _drain_pending_timers(state: _WatcherState, config: WatchConfig) -> None:
    """Cancel every pending debounce timer and enqueue its pending job.

    Runs at shutdown, before the sentinel, so the worker still picks up the
    user's last edit instead of dropping it: the REAL job, so a pending
    ``delete`` stays a delete and a ``move`` keeps its destination (until
    2026-10-22 every path was drained as an ``upsert``). Extracted from
    ``run_watcher``'s ``finally`` that day so the race tests drive it.
    """
    with state.lock:
        entries = list(state.pending_timers.values())
        for pending, _job in entries:
            pending.cancel()
        state.pending_timers.clear()
        state.closed = True  # nothing may be armed or enqueued after this drain
    for _timer, job in entries:
        _enqueue(state, job, config=config)


def _enqueue(
    state: _WatcherState,
    job: _Job,
    *,
    config: WatchConfig,
) -> None:
    """Push a job onto the worker queue, after the optional test hook.

    Called under ``state.lock`` by ``_fire``, the overflow flush,
    ``_supersede_pending`` and the start() fallback, so the hook must never
    take that lock. The drain calls it after releasing the lock.
    """
    if config.on_event is not None:
        try:
            config.on_event(job.action, job.abs_path)
        except Exception:
            logger.exception("vault watcher: on_event hook raised")
    state.jobs.put(job)


def _worker_loop(
    link: ReconnectingConnection,
    embedder: Embedder,
    config: WatchConfig,
    state: _WatcherState,
    graph_syncer: GraphSyncTarget | None = None,
) -> None:
    """Consume jobs serially. Owns the DB connection.

    Four classes of work, distinguished by ``job.action`` / ``job.abs_path``:

    1. ``upsert`` of a regular file → ``sync_one_file`` (preceded by a
       fence-only-write check; see :func:`_is_fence_only_write`)
    2. ``delete`` of a regular file → DB row removal + link cleanup
       (we don't touch disk; the file is already gone) plus body-cache
       eviction so a re-creation event hits the cold-start path
    3. ``move`` of a regular file → ``_handle_move``: UPDATE the row's
       ``vault_path`` in place (preserving the document id and every
       incoming backlink) then upsert the destination
    4. ``upsert`` of the vault root path → full ``sync_vault`` (the
       overflow-recovery path) plus full body-cache flush so subsequent
       per-file events re-prime the cache from the post-sync state

    Each call is wrapped in try/except so a single-file failure logs
    but doesn't kill the worker — the watcher should be self-healing.

    brain (2026-10-22, DB reconnect): ``link`` re-opens the connection after a
    Postgres restart and re-runs the job that met the dead one, once
    (``brain.vault.db_reconnect``; every job here is idempotent). If shutdown
    comes while the DB is unreachable, the rest of the queue is reported, not
    applied (:func:`_report_unapplied`).
    """
    while True:
        job = state.jobs.get()
        if job is None:
            return
        state.current_job = job
        # RM-26: shutdown stopped waiting; owe the job, never start it. The slot is
        # written BEFORE the flag is read (shutdown: flag, then slot), so a job
        # shutdown's slot read missed is caught here; a double owe is harmless.
        if state.worker_abandoned:
            _owe_in_flight(state, job)
            state.current_job = None
            continue
        try:
            counted = link.call(_job_runner(job, embedder, config, state, graph_syncer))
        except ReconnectAbandoned as exc:
            _report_unapplied(state, job, exc)
            return
        except Exception:
            state.errors += 1
            logger.exception(
                "vault watcher: worker failed on %s %s",
                job.action,
                job.abs_path,
            )
            continue
        finally:
            state.current_job = None  # cleared BEFORE reading worker_abandoned
            if state.worker_abandoned and state.owed is not None:
                state.owed.owe_graph_removes(job.capture.ids)  # the lane is closed
        if counted:
            state.processed += 1


def _report_unapplied(state: _WatcherState, job: _Job, exc: ReconnectAbandoned) -> None:
    """Shutdown came while the DB was unreachable: report the queue, apply none of it.

    Reads to the sentinel (which shutdown always enqueues) so the drained timer
    jobs are counted too. Edits and renames are redone by the next startup
    sync; a delete is not, since the watcher never prunes, so it is owed (RM-26).
    """
    unapplied = [job]
    while (rest := state.jobs.get()) is not None:
        unapplied.append(rest)
    _owe(state, unapplied)
    logger.warning(
        "vault watcher: worker has no DB connection at shutdown (%s); %d job(s) not "
        "applied (%d delete(s)): the next startup sync redoes edits and renames; a "
        "delete is redone at the next start if journaled, else by `brain vault sync --prune`",
        describe_failure(exc),
        len(unapplied),
        sum(1 for j in unapplied if j.action == "delete"),
    )


def _take_queued(state: _WatcherState) -> list[_Job]:
    """Take every job still queued, without blocking; put the sentinel back."""
    taken: list[_Job] = []
    with contextlib.suppress(queue.Empty):
        while True:
            if (job := state.jobs.get_nowait()) is not None:
                taken.append(job)
    state.jobs.put(None)
    return taken


def _owe_in_flight(state: _WatcherState, job: _Job) -> None:
    """The job a worker past its join is running: owe its path and EVERY captured id.

    A handed id is owed too: a remove the worker hands on after ``lane.close``
    is dropped by the lane, and the path alone replays to no row once the
    delete has committed.
    """
    if state.owed is not None:
        if job.action != "upsert":
            state.owed.owe_deletes([job.abs_path])
        state.owed.owe_graph_removes(job.capture.ids)


def _owe(state: _WatcherState, jobs: list[_Job]) -> None:
    """Journal each dropped or unapplied delete (a move by its source) and lost id."""
    if state.owed is not None:
        state.owed.owe_deletes(j.abs_path for j in jobs if j.action != "upsert")
        state.owed.owe_graph_removes(i for j in jobs for i in j.capture.unhanded())


def _job_runner(
    job: _Job,
    embedder: Embedder,
    config: WatchConfig,
    state: _WatcherState,
    graph_syncer: GraphSyncTarget | None,
) -> Callable[[psycopg.Connection[Any]], bool]:
    """``_run_job`` bound to one job, and told whether ``link.call`` is re-running it.

    A re-run always syncs, never taking the fence-only shortcut. The first run
    may have RETURNED after losing its connection inside a step that swallows
    ``psycopg.Error`` (``rewrite_vault_links``, a best-effort polish step), and
    it primed the body cache anyway, so that cache proves nothing.
    ``sync_one_file`` is idempotent by content hash (PR #56 review of
    ``155e61d``; the earlier fix only stopped counting the skip).
    """
    runs = 0

    def run(conn: psycopg.Connection[Any]) -> bool:
        nonlocal runs
        runs += 1
        counted = _run_job(
            conn,
            job=job,
            embedder=embedder,
            config=config,
            state=state,
            graph_syncer=graph_syncer,
            rerun=runs > 1,
        )
        if graph_syncer is not None:  # RM-26 (H-4a): whichever branch the re-run took
            settle_capture(conn, job.capture, graph_syncer)
        return counted

    return run


def _run_job(
    conn: psycopg.Connection[Any],
    *,
    job: _Job,
    embedder: Embedder,
    config: WatchConfig,
    state: _WatcherState,
    graph_syncer: GraphSyncTarget | None,
    rerun: bool,
) -> bool:
    """Run one job on ``conn``; False when it was a no-op that must not be counted."""
    if job.abs_path == config.vault_path and job.action == "upsert":
        # Overflow-recovery: do a full sync.
        overflow_report = sync_vault(
            conn,
            embedder=embedder,
            vault_path=config.vault_path,
            prune=False,  # never auto-prune in watch mode
            dry_run=False,
            link_rewrite=config.link_rewrite,
            owner_participants=config.owner_participants,
            graph_syncer=graph_syncer,
        )
        _count_sync_errors(state, overflow_report)
        # The full sync may have rewritten any number of fences;
        # the cache entries from before the overflow window are
        # now stale. Clearing forces the next per-file event to
        # take the cold-start path (one extra sync per file,
        # then dedup resumes) — safer than a half-stale map.
        state.body_cache.clear()
    elif job.action == "move" and job.dest_path is not None:
        # Within-vault rename: UPDATE vault_path in place so the
        # document id (and every incoming backlink) survives, then
        # refresh the destination. See :func:`_handle_move`.
        _handle_move(
            conn,
            embedder=embedder,
            config=config,
            state=state,
            src_abs=job.abs_path,
            dst_abs=job.dest_path,
            graph_syncer=graph_syncer,
            capture=job.capture,
        )
    elif job.action == "delete":
        # Defensive re-stat: a "deleted" fsevent can fire spuriously
        # when a file is atomically replaced. ``_atomic.atomic_write_text``
        # does ``os.replace(tmp, path)`` (used by ``rewrite_tags`` for
        # ``brain tag`` and by the sync engine itself), and on macOS
        # APFS the rename can surface as a ``deleted`` on the original
        # path with the follow-up ``created`` dropped or coalesced by
        # watchdog. If we trust the action label blindly we'd
        # ``DELETE FROM documents`` for a perfectly intact file —
        # discovered live on 2026-05-01 by ``brain tag`` round-trip.
        # The on-disk file is the source of truth here: re-stat
        # before deletion. If the file is still there, treat as a
        # plain upsert (which will reconcile any frontmatter changes
        # the producer just made).
        if job.abs_path.exists():
            logger.debug(
                "vault watcher: ignoring stale delete for %s "
                "(file still exists — likely an atomic-replace event)",
                job.abs_path,
            )
            if not rerun and _is_fence_only_write(state, job.abs_path):  # see _job_runner
                state.skipped_fence_only += 1
            else:
                report = sync_one_file(
                    conn,
                    embedder=embedder,
                    vault_path=config.vault_path,
                    file_path=job.abs_path,
                    link_rewrite=config.link_rewrite,
                    owner_participants=config.owner_participants,
                    graph_syncer=graph_syncer,
                )
                _count_sync_errors(state, report)
                _cache_after_sync(state, job.abs_path, report)
        else:
            _handle_delete(
                conn,
                job.abs_path,
                config.vault_path,
                graph_syncer=graph_syncer,
                capture=job.capture,
            )
            # Drop the cache entry so a future creation event for
            # the same path is treated as cold-start, not a
            # spurious fence-only no-op.
            state.body_cache.pop(job.abs_path, None)
    else:
        if not job.abs_path.exists():
            # Symmetric to the stale-delete guard above: an
            # ``upsert`` event can survive past the file's
            # actual existence, e.g. a transient editor temp
            # file, a ``brain note new`` followed immediately
            # by ``brain rm``, or any tool that creates +
            # removes within the debounce window. Without this
            # guard ``sync_one_file`` would record "file does not
            # exist" in its report and return (it does not raise),
            # and the worker would count the phantom as processed
            # work (measured 2026-10-22, PR #48). Skip the
            # job entirely (``return False``) so neither
            # ``processed`` nor ``errors`` advances — there
            # was no real work to count.
            logger.debug(
                "vault watcher: ignoring stale upsert for %s "
                "(file no longer exists — likely a transient "
                "create+delete)",
                job.abs_path,
            )
            return False  # no real work: neither processed nor errors advances
        if not rerun and _is_fence_only_write(state, job.abs_path):  # see _job_runner
            state.skipped_fence_only += 1
            logger.debug(
                "vault watcher: skipping fence-only write for %s",
                job.abs_path,
            )
        else:
            report = sync_one_file(
                conn,
                embedder=embedder,
                vault_path=config.vault_path,
                file_path=job.abs_path,
                link_rewrite=config.link_rewrite,
                owner_participants=config.owner_participants,
                graph_syncer=graph_syncer,
            )
            # Prime the cache from the baseline sync indexed rather
            # than a fresh disk read: the fence the linker rewrote is
            # excluded by strip_fence, and a user edit that raced
            # sync's write must NOT be baselined in (which would mask
            # its follow-up event as fence-only). See _cache_after_sync.
            _count_sync_errors(state, report)
            _cache_after_sync(state, job.abs_path, report)
    return True


def _is_fence_only_write(state: _WatcherState, abs_path: Path) -> bool:
    """Return True iff ``abs_path`` differs from cache only inside the fence.

    Reads the file at ``abs_path``, strips its ``BRAIN_DERIVED_*`` fence
    region, and compares the result to the cached fence-stripped body
    recorded after the most recent successful sync. Equal means the
    write was a fence regeneration (`docs/specs/2026-04-30-derived-edges-in-bodies-design.md`)
    and re-running ``sync_one_file`` would just produce the same rewrite,
    looping forever — caller should skip.

    Returns ``False`` (i.e. don't skip; run sync) when:

    - There's no cache entry for ``abs_path`` (cold start — spec
      requires first-sight syncs to run).
    - The file can't be read (vanished between debounce and worker
      pickup, permissions error, etc.) — let ``sync_one_file`` see the
      same problem and report it through the existing error path.
    - The fence-stripped body genuinely changed.
    """
    try:
        current = abs_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    cached = state.body_cache.get(abs_path)
    if cached is None:
        return False
    return cached == strip_fence(current)


def _refresh_body_cache(state: _WatcherState, abs_path: Path) -> None:
    """Update the body cache for ``abs_path`` from its current on-disk content.

    Called after every successful ``sync_one_file`` so the cached
    fence-stripped body reflects whatever the linker just rendered. The
    next watch event for the same path can then detect a fence-only
    rewrite and short-circuit.

    If the file vanished or became unreadable since sync, the stale entry is
    evicted rather than left out of sync with disk.
    """
    try:
        current = abs_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        state.body_cache.pop(abs_path, None)
        return
    state.body_cache[abs_path] = strip_fence(current)


def _count_sync_errors(state: _WatcherState, report: SyncReport) -> None:
    """Add a sync's per-file failures to ``state.sync_errors`` (FT-03).

    The watcher used to drop ``report.errors``, so a file that failed to sync left no
    trace. Sync logs each failure at WARNING; this counts them for the summary. Growth
    in an over-ceiling file, recorded in the module docstring and docs/ceiling-table.md.
    """
    state.sync_errors += len(report.errors)


def _cache_after_sync(
    state: _WatcherState,
    abs_path: Path,
    report: SyncReport | None,
) -> None:
    """Prime the fence-only-write cache after a per-file sync (Task 3.2).

    Prefers the fence-stripped baseline sync reported (``report.body_baseline``
    — the content it actually INDEXED) over a fresh disk read. A disk read here
    would baseline a racing user edit that landed between sync's write and this
    call, so the follow-up event for that edit would be misclassified as
    fence-only and skipped — the DB would never catch up until a full sync.

    Falls back to re-reading disk when sync did not report a baseline (a
    skipped documentation file, or a test double that returns no report), which
    preserves the pre-fix behavior for those cases.
    """
    if report is not None and report.body_baseline is not None:
        state.body_cache[abs_path] = report.body_baseline
    else:
        _refresh_body_cache(state, abs_path)


def _handle_delete(
    conn: psycopg.Connection[Any],
    abs_path: Path,
    vault_path: Path,
    *,
    graph_syncer: GraphSyncTarget | None = None,
    capture: DeleteCapture | None = None,
) -> None:
    """Remove the vault-tier ``documents`` row for ``abs_path``.

    Why not call ``sync_vault(prune=True)``? Two reasons: (1) we'd be
    doing a full walk for a single deletion, which is wasteful, and (2)
    auto-prune in ``sync_vault`` only fires when *every* file's been
    walked — for a focused delete event we want to act on just this
    path. So instead we look up the row by ``vault_path`` and delete
    it; ``ON DELETE CASCADE`` handles chunks + outgoing links.

    Ingested-tier rows are intentionally never auto-deleted in watch
    mode — those mirror an upstream system (Krisp, Slack, Gmail), and a
    transient ``.md`` removal under ``_ingested/`` shouldn't blow away
    the canonical DB record. The user can always re-export.

    Idempotent: a delete event for a path with no DB row is a no-op.

    Schema-drift defense: the migration ``003_vault_model.sql`` declares
    a unique partial index ``documents_vault_path_idx`` on
    ``vault_path`` WHERE ``vault_path IS NOT NULL``, so this DELETE
    matches at most one row in normal operation. We still run the SQL
    with ``RETURNING id`` and log a loud ``logger.error`` if the result
    set has more than one row — observability for a future schema bug
    (manual ``ALTER``, dropped index, migration regression). The
    surplus rows are still deleted (we don't raise) so the user isn't
    left with a half-finished delete and orphaned chunks; the error log
    is what surfaces the invariant break. The SQL lives in
    ``owed_work.delete_vault_rows``, which reads the row's id first (``capture``)
    so a reconnect re-run of a committed delete still removes its graph vertex.
    """
    relative = _vault_relative_posix(abs_path, vault_path)
    if relative is None:
        logger.debug(
            "vault watcher: delete event for %s outside vault — skipping",
            abs_path,
        )
        return
    delete_vault_rows(conn, relative, graph_syncer=graph_syncer, capture=capture)


def _handle_move(
    conn: psycopg.Connection[Any],
    *,
    embedder: Embedder,
    config: WatchConfig,
    state: _WatcherState,
    src_abs: Path,
    dst_abs: Path,
    graph_syncer: GraphSyncTarget | None = None,
    capture: DeleteCapture | None = None,
) -> None:
    """Handle a within-vault markdown rename WITHOUT destroying incoming links.

    The old classifier decomposed a move into ``delete(src) + upsert(dst)``.
    The delete ran ``DELETE FROM documents WHERE vault_path=src`` whose
    ``ON DELETE CASCADE`` wiped every ``links`` row pointing AT the moved doc
    (its incoming backlinks); the follow-up upsert only restored the doc's
    OUTGOING links. Renaming a heavily-linked note therefore silently
    orphaned every backlink until the next full ``brain vault sync``.

    The fix mirrors the full-sync rename semantics: UPDATE the row's
    ``vault_path`` in place so the document id — and thus every incoming
    ``links`` row — survives, then run the normal per-file upsert on the
    destination to refresh content / tags / chunks / outgoing links / mirror
    bookkeeping (it matches the row by frontmatter id and updates it in
    place). The UPDATE is a single statement, so this keeps the DB write
    window no larger than the old DELETE — it does not widen the historically
    deadlock-prone lock footprint.

    A move whose destination has vanished by the time the worker runs
    (a move-then-delete inside the debounce window) can't be applied in
    place — there's no file to sync, and pointing ``vault_path`` at a missing
    file would strand the row. In that case we fall back to a plain delete of
    the source row, symmetric to the stale-upsert existence guard in the
    worker loop.
    """
    if not dst_abs.exists():
        _handle_delete(
            conn, src_abs, config.vault_path, graph_syncer=graph_syncer, capture=capture
        )
        state.body_cache.pop(src_abs, None)
        state.body_cache.pop(dst_abs, None)
        return

    src_rel = _vault_relative_posix(src_abs, config.vault_path)
    dst_rel = _vault_relative_posix(dst_abs, config.vault_path)
    if src_rel is not None and dst_rel is not None and src_rel != dst_rel:
        if is_another_document(conn, src_rel, dst_abs):
            # brain (2026-10-22): src was re-populated by a DIFFERENT document
            # before the rename (a coalesced delete/upsert + move). Renaming the
            # old row onto dst would give dst the wrong identity and collide on
            # documents_vault_path_idx: delete it instead; dst syncs by its own id.
            _handle_delete(
                conn, src_abs, config.vault_path, graph_syncer=graph_syncer, capture=capture
            )
        else:
            # Preserve the document id (and every incoming ``links`` row) by
            # moving ``vault_path`` in place instead of delete + re-insert. The
            # worker connection is autocommit, so this commits immediately —
            # the same single-statement footprint as ``_handle_delete``'s DELETE.
            conn.execute(
                "UPDATE documents SET vault_path = %s WHERE kind = 'vault' AND vault_path = %s",
                (dst_rel, src_rel),
            )

    # Refresh content / mirror bookkeeping on the destination. This matches
    # the row by frontmatter id and updates it in place (full-sync
    # semantics), re-materializing the moved doc's OUTGOING links and retrying
    # any previously-unresolved refs scoped to it.
    report = sync_one_file(
        conn,
        embedder=embedder,
        vault_path=config.vault_path,
        file_path=dst_abs,
        link_rewrite=config.link_rewrite,
        owner_participants=config.owner_participants,
        graph_syncer=graph_syncer,
    )

    # The source path's cached fence-stripped body is now stale (file gone);
    # prime the destination from the baseline sync indexed (not a fresh disk
    # read) so a racing edit isn't masked while the follow-up event from
    # sync's own write is still recognized as fence-only.
    state.body_cache.pop(src_abs, None)
    _count_sync_errors(state, report)
    _cache_after_sync(state, dst_abs, report)
