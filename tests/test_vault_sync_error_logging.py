"""FT-03: a per-file sync failure is logged at WARNING and the watcher counts it.

``_sync_one`` recorded a failed file in ``report.errors`` and nothing else, and the watcher
never read ``report.errors`` after a per-file sync. So under the launchd watcher (whose
stderr is the only record) a note that failed to sync left no trace: a weekly review page
with no ``title`` failed on every start, silently. Now every failure is logged once, where
it is recorded, naming the file by its vault path, id and title, plus a content-free reason
(``describe_failure``: class names, a reason code, a YAML line:col). Never the file's text.
The watcher adds each per-file sync's errors to ``sync_errors`` and its shutdown summary.
All data is synthetic.
"""
from __future__ import annotations

import logging
import queue
import threading
import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest
from watchdog.events import FileModifiedEvent

from brain.vault.frontmatter import dump_frontmatter
from brain.vault.sync import sync_one_file, sync_vault
from brain.vault.watch import WatchConfig, _WatcherState, run_watcher
from tests.conftest import FakeEmbedder
from tests.thread_wait import WAIT_FOR_BACKSTOP_S, wait_for

_SECRET = "synthetic-body-sentinel-77"
_SYNC_LOGGER = "brain.vault.sync"
_WATCH_LOGGER = "brain.vault.watch"


def _warnings(caplog: pytest.LogCaptureFixture, name: str) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == name and r.levelno == logging.WARNING
    ]


def _all_logged(caplog: pytest.LogCaptureFixture) -> str:
    return " ".join(r.getMessage() for r in caplog.records)


def _untitled(path: Path, note_id: str) -> None:
    """A note with an id but no title: the shape the weekly review page had before #205."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_frontmatter({"id": note_id, "kind": "review"}, f"{_SECRET}\n"))


# --- sync: each failure is logged once, where it is recorded ----------------------------------


def test_a_missing_title_is_logged_with_its_path_and_id_not_its_body(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    note_id = str(uuid.uuid4())
    _untitled(tmp_path / "reviews" / "2026-W23.md", note_id)
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_vault(test_db, embedder=fake_embedder, vault_path=tmp_path)

    assert len(report.errors) == 1
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "reviews/2026-W23.md" in line and note_id in line
    assert "_SyncError[missing title]" in line
    assert _SECRET not in _all_logged(caplog)


def test_malformed_frontmatter_is_logged_by_class_and_line_only(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    note = tmp_path / "note.md"
    note.write_text(f"---\ntitle: a: {_SECRET}\n---\nbody\n")
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_one_file(test_db, embedder=fake_embedder, vault_path=tmp_path, file_path=note)

    assert len(report.errors) == 1
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "note.md" in line and "_SyncError[malformed frontmatter] from ScannerError[2:9]" in line
    assert _SECRET not in _all_logged(caplog)


def test_a_secret_guard_refusal_is_logged_without_the_secret(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_key = "AKIA" + "Q" * 16
    note = tmp_path / "keys.md"
    note.write_text(dump_frontmatter({"title": "Synthetic keys note"}, f"key {fake_key}\n"))
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_one_file(
        test_db,
        embedder=fake_embedder,
        vault_path=tmp_path,
        file_path=note,
        secret_guard="reject",
    )

    assert report.secrets_refused == 1
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "keys.md" in line and "'Synthetic keys note'" in line
    assert "_SyncError[secret guard]" in line
    assert fake_key not in _all_logged(caplog)


def test_a_rejected_path_is_logged_once(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_one_file(
        test_db, embedder=fake_embedder, vault_path=tmp_path, file_path=tmp_path / "gone.md"
    )

    assert report.errors == [((tmp_path / "gone.md").resolve(), "file does not exist")]
    assert _warnings(caplog, _SYNC_LOGGER) == [
        f"vault sync: could not sync {(tmp_path / 'gone.md').resolve()}: file does not exist"
    ]


def test_a_clean_sync_logs_no_warning(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    note = tmp_path / "fine.md"
    note.write_text(dump_frontmatter({"title": "Fine"}, "fine body\n"))
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_one_file(test_db, embedder=fake_embedder, vault_path=tmp_path, file_path=note)

    assert report.errors == []
    assert _warnings(caplog, _SYNC_LOGGER) == []


# --- the watcher: a failed per-file sync is counted and summarised ----------------------------


class _FakeObserver:
    """Captures the handler so the test can inject events; does no OS work."""

    instances: list[_FakeObserver] = []

    def __init__(self) -> None:
        self.handler: Any = None
        self.started = False
        _FakeObserver.instances.append(self)

    def schedule(self, handler: Any, path: str, recursive: bool = False) -> None:
        self.handler = handler

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        return None

    def join(self, timeout: float | None = None) -> None:
        return None


@pytest.fixture(autouse=True)
def _fresh_observers() -> None:
    _FakeObserver.instances.clear()


def _conn_factory() -> psycopg.Connection[Any]:
    from brain.db import connect_raw
    from tests.conftest import TEST_DATABASE_URL

    return connect_raw(TEST_DATABASE_URL)


def test_the_watcher_logs_and_counts_a_failed_per_file_sync(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    page = vault / "reviews" / "2026-W23.md"
    note_id = str(uuid.uuid4())
    config = WatchConfig(vault_path=vault, debounce_ms=10)
    # One call: each set_level also sets the capture handler's level, so a second call
    # at WARNING would hide the watcher's INFO summary.
    caplog.set_level(logging.INFO, logger="brain.vault")
    done: queue.Queue[tuple[str, object]] = queue.Queue()

    def _run() -> None:
        try:
            done.put(("ok", run_watcher(
                _conn_factory, embedder=fake_embedder, config=config,
                observer_factory=_FakeObserver, install_signal_handlers=False,
            )))
        except Exception as exc:  # pragma: no cover - surfaced below
            done.put(("err", exc))

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    wait_for(lambda: bool(_FakeObserver.instances) and _FakeObserver.instances[0].started)
    observer = _FakeObserver.instances[0]
    state: _WatcherState = observer.handler._state
    _untitled(page, note_id)  # after the startup sync, so only the live path sees it

    observer.handler.on_any_event(FileModifiedEvent(str(page)))
    wait_for(lambda: state.sync_errors == 1)
    state.stop_event.set()
    thread.join(timeout=WAIT_FOR_BACKSTOP_S)

    assert not thread.is_alive() and done.get_nowait()[0] == "ok"
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "reviews/2026-W23.md" in line and note_id in line
    assert "_SyncError[missing title]" in line
    assert state.errors == 0 and state.processed == 1
    summary = [
        r.getMessage()
        for r in caplog.records
        if r.name == _WATCH_LOGGER and r.getMessage().startswith("vault watcher: stopped")
    ]
    assert summary == ["vault watcher: stopped after 1 events (0 errors, 1 sync error)"]
    assert _SECRET not in _all_logged(caplog)
