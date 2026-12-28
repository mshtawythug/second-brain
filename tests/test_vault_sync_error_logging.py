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
from watchdog.events import FileDeletedEvent, FileModifiedEvent, FileMovedEvent

from brain.vault.frontmatter import dump_frontmatter
from brain.vault.sync import sync_one_file, sync_vault
from brain.vault.watch import WatchConfig, _Job, _WatcherState, run_watcher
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
    # No frontmatter id: the id sync would mint is not a document, so none is named.
    assert "'keys.md' (id none, title 'Synthetic keys note')" in line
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
        "vault sync: could not sync 'gone.md': file does not exist"
    ]


def test_a_missing_vault_is_logged_by_its_full_path(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    vault = tmp_path / "no-such-vault"
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_vault(test_db, embedder=fake_embedder, vault_path=vault)

    assert len(report.errors) == 1
    # The vault itself is named in full, not as ".".
    assert _warnings(caplog, _SYNC_LOGGER) == [
        f"vault sync: could not sync {str(vault)!r}: "
        "vault path does not exist or is not a directory"
    ]


def test_a_non_utf8_note_is_logged_and_the_walk_goes_on(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    (tmp_path / "latin1.md").write_bytes(b"---\ntitle: caf\xe9\n---\nbody\n")
    (tmp_path / "fine.md").write_text(dump_frontmatter({"title": "Fine"}, "fine body\n"))
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_vault(test_db, embedder=fake_embedder, vault_path=tmp_path)

    assert [path.name for path, _ in report.errors] == ["latin1.md"]
    assert report.created == 1
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "'latin1.md' (id none, title None)" in line
    assert "_SyncError[unreadable] from UnicodeDecodeError" in line


def test_an_id_that_is_not_a_uuid_is_logged_as_invalid(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    forged = "x\n2026-01-01 WARNING forged line " + _SECRET
    (tmp_path / "odd.md").write_text(dump_frontmatter({"id": forged}, "body\n"))
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    sync_vault(test_db, embedder=fake_embedder, vault_path=tmp_path)

    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "'odd.md' (id invalid, title None)" in line
    assert "\n" not in line and _SECRET not in _all_logged(caplog)


def test_a_path_outside_the_vault_is_logged_in_full(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    stray = tmp_path / "elsewhere" / "stray.md"
    stray.parent.mkdir()
    stray.write_text(dump_frontmatter({"title": "Stray"}, f"{_SECRET}\n"))
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_one_file(test_db, embedder=fake_embedder, vault_path=vault, file_path=stray)

    assert report.errors == [(stray.resolve(), "file is not under the vault path")]
    assert _warnings(caplog, _SYNC_LOGGER) == [
        f"vault sync: could not sync {str(stray.resolve())!r}: file is not under the vault path"
    ]
    assert _SECRET not in _all_logged(caplog)


def test_a_newline_in_a_file_name_cannot_split_the_log_line(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    note_id = str(uuid.uuid4())
    _untitled(tmp_path / "two\nlines.md", note_id)
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_vault(test_db, embedder=fake_embedder, vault_path=tmp_path)

    assert len(report.errors) == 1
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "\n" not in line
    assert line.startswith("vault sync: could not sync 'two\\nlines.md' (id ")


def test_mirror_drift_on_update_is_logged_by_reason_only(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first_id, second_id = str(uuid.uuid4()), str(uuid.uuid4())
    (tmp_path / "first.md").write_text(dump_frontmatter({"id": first_id, "title": "First"}, "a\n"))
    second = tmp_path / "second.md"
    second.write_text(dump_frontmatter({"id": second_id, "title": "Second"}, "b\n"))
    assert sync_vault(test_db, embedder=fake_embedder, vault_path=tmp_path).errors == []
    # second.md now claims first.md's id: updating that row onto second.md's
    # vault_path collides with the row that already holds it.
    second.write_text(dump_frontmatter({"id": first_id, "title": "Second"}, f"{_SECRET}\n"))
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_one_file(test_db, embedder=fake_embedder, vault_path=tmp_path, file_path=second)

    ((_, reason),) = report.errors
    assert reason.startswith("unique constraint violation (mirror drift): ")
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert line == (
        f"vault sync: could not sync 'second.md' (id {first_id}, title 'Second'): "
        "_SyncError[mirror drift] from UniqueViolation"
    )
    assert _SECRET not in _all_logged(caplog)


def test_mirror_drift_on_create_is_logged_by_reason_only(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    old_id, new_id = str(uuid.uuid4()), str(uuid.uuid4())
    note = tmp_path / "note.md"
    note.write_text(dump_frontmatter({"id": old_id, "title": "Note"}, "a\n"))
    assert sync_vault(test_db, embedder=fake_embedder, vault_path=tmp_path).errors == []
    # A fresh id on the same file: inserting a new row at note.md's vault_path
    # collides with the row that already holds it.
    note.write_text(dump_frontmatter({"id": new_id, "title": "Note"}, f"{_SECRET}\n"))
    caplog.set_level(logging.WARNING, logger=_SYNC_LOGGER)

    report = sync_one_file(test_db, embedder=fake_embedder, vault_path=tmp_path, file_path=note)

    ((_, reason),) = report.errors
    assert reason.startswith("unique constraint violation (mirror drift): ")
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert line == (
        f"vault sync: could not sync 'note.md' (id {new_id}, title 'Note'): "
        "_SyncError[mirror drift] from UniqueViolation"
    )
    assert _SECRET not in _all_logged(caplog)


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


class _Running:
    """A ``run_watcher`` on a thread with a fake observer, stopped by :meth:`stop`."""

    def __init__(self, vault: Path, embedder: FakeEmbedder) -> None:
        self._done: queue.Queue[str] = queue.Queue()
        config = WatchConfig(vault_path=vault, debounce_ms=10)

        def _run() -> None:
            try:
                run_watcher(
                    _conn_factory, embedder=embedder, config=config,
                    observer_factory=_FakeObserver, install_signal_handlers=False,
                )
                self._done.put("ok")
            except Exception as exc:  # pragma: no cover - surfaced by stop()
                self._done.put(f"err {type(exc).__name__}")

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()
        wait_for(lambda: bool(_FakeObserver.instances) and _FakeObserver.instances[0].started)
        self.handler = _FakeObserver.instances[0].handler
        self.state: _WatcherState = self.handler._state

    def stop(self) -> None:
        self.state.stop_event.set()
        self._thread.join(timeout=WAIT_FOR_BACKSTOP_S)
        assert not self._thread.is_alive() and self._done.get_nowait() == "ok"


def _summary(caplog: pytest.LogCaptureFixture, prefix: str) -> list[tuple[int, str]]:
    return [
        (r.levelno, r.getMessage())
        for r in caplog.records
        if r.name == _WATCH_LOGGER and r.getMessage().startswith(prefix)
    ]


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
    # One call: each set_level also sets the capture handler's level, so a second call
    # at WARNING would hide the watcher's INFO lines.
    caplog.set_level(logging.INFO, logger="brain.vault")
    watcher = _Running(vault, fake_embedder)
    _untitled(page, note_id)  # after the startup sync, so only the live path sees it

    watcher.handler.on_any_event(FileModifiedEvent(str(page)))
    wait_for(lambda: watcher.state.sync_errors == 1)
    watcher.stop()

    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "reviews/2026-W23.md" in line and note_id in line
    assert "_SyncError[missing title]" in line
    assert watcher.state.errors == 0 and watcher.state.processed == 1
    assert _summary(caplog, "vault watcher: startup") == [
        (logging.INFO, "vault watcher: startup sync done (0 sync errors)")
    ]
    assert _summary(caplog, "vault watcher: stopped") == [
        (logging.WARNING, "vault watcher: stopped after 1 events (0 errors, 1 sync error)")
    ]
    assert _SECRET not in _all_logged(caplog)


def test_the_watcher_counts_the_startup_syncs_errors(
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    vault = tmp_path / "vault"
    _untitled(vault / "reviews" / "2026-W23.md", str(uuid.uuid4()))
    _untitled(vault / "reviews" / "2026-W24.md", str(uuid.uuid4()))
    caplog.set_level(logging.INFO, logger="brain.vault")

    watcher = _Running(vault, fake_embedder)
    watcher.stop()

    assert watcher.state.sync_errors == 2
    assert _summary(caplog, "vault watcher: startup") == [
        (logging.WARNING, "vault watcher: startup sync done (2 sync errors)")
    ]
    assert _summary(caplog, "vault watcher: stopped") == [
        (logging.WARNING, "vault watcher: stopped after 0 events (0 errors, 2 sync errors)")
    ]


@pytest.mark.parametrize("route", ["overflow", "stale-delete", "move"])
def test_every_live_sync_path_counts_its_errors(
    route: str,
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    page = vault / "reviews" / "2026-W23.md"
    watcher = _Running(vault, fake_embedder)
    _untitled(page, str(uuid.uuid4()))

    if route == "overflow":  # what the debounce cap enqueues: a full sync of the vault
        watcher.state.jobs.put(_Job(action="upsert", abs_path=vault))
    elif route == "stale-delete":  # a delete event for a file that is still there
        watcher.handler.on_any_event(FileDeletedEvent(str(page)))
    else:  # a rename onto the untitled page
        watcher.handler.on_any_event(FileMovedEvent(str(vault / "old.md"), str(page)))
    wait_for(lambda: watcher.state.sync_errors == 1)
    watcher.stop()

    assert watcher.state.sync_errors == 1 and watcher.state.errors == 0


@pytest.mark.parametrize("route", ["upsert", "move"])
def test_live_invalid_utf8_counts_once_and_recovers(
    route: str,
    test_db: psycopg.Connection[Any],
    fake_embedder: FakeEmbedder,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    page = tmp_path / "note.md"
    fields = {"id": str(uuid.uuid4()), "title": "Note"}
    caplog.set_level(logging.WARNING, logger="brain.vault")
    watcher = _Running(tmp_path, fake_embedder)
    state = watcher.state
    emit = watcher.handler.on_any_event
    try:
        page.write_text(dump_frontmatter(fields, "original\n"))
        emit(FileModifiedEvent(str(page)))
        wait_for(lambda: state.processed == 1)
        assert page in state.body_cache

        page.write_bytes(_SECRET.encode() + b"\xff")
        if route == "move":
            emit(FileMovedEvent(str(tmp_path / "old.md"), str(page)))
        else:
            emit(FileModifiedEvent(str(page)))
        wait_for(lambda: state.processed + state.errors == 2)
        assert state.errors == 0 and state.sync_errors == 1
        assert page not in state.body_cache

        page.write_text(dump_frontmatter(fields, "recovered\n"))
        emit(FileModifiedEvent(str(page)))
        wait_for(lambda: state.processed + state.errors == 3)
    finally:
        watcher.stop()

    assert state.processed == 3 and state.errors == 0 and state.sync_errors == 1
    row = test_db.execute("SELECT content FROM documents WHERE id = %s", (fields["id"],)).fetchone()
    assert row is not None and row[0].strip() == "recovered"
    (line,) = _warnings(caplog, _SYNC_LOGGER)
    assert "_SyncError[unreadable] from UnicodeDecodeError" in line
    assert _SECRET not in _all_logged(caplog)
