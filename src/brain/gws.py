"""Production ``gws`` subprocess runner conforming to the GwsRunner Protocol.

Every ``gws`` read in the package runs here: Calendar and Contacts refreshes,
``ingest-calendar``, receipt attachments, and ``ingest-gmail``'s ``messages list`` / ``get``
(``brain.ingest.gmail._run``, BL-39). The one ``gws`` call that does not is a write:
``brain.brief_delivery.run_gws`` sends the brief with ``gws gmail +send`` under its own timeout,
because its argv holds the message body. It lived in ``brain.vault.derived_links.gws``, which
still re-exports it; it moved to this neutral leaf so an ``ingest`` module can use it without
importing ``vault``. All expected
subprocess failures (missing binary, non-zero exit, timeout, unexpected ``OSError``) are routed
through :class:`brain.errors.DirectoryRefreshError`, a timeout as its subclass
:class:`brain.errors.GwsTimeoutError`, so the refresh helpers in
``vault/derived_links/directory.py`` can downgrade them to soft warnings (``refresh_calendar`` /
``refresh_contacts`` already catch ``DirectoryRefreshError`` from the runner).

**Kill switch (GWS-T1).** ``BRAIN_GWS_DISABLED`` (:mod:`brain.settings.gws`) makes
:func:`real_gws_runner` raise :class:`DirectoryRefreshError` before anything is spawned, so
every caller degrades exactly as it does for a missing ``gws``. :func:`krisp_refresh_runner`
picks the runner for a krisp ingest's implicit directory refresh: none on a scratch database.

CLAUDE.md security rules: explicit timeout (30s by default), narrow
exception catch, no ``shell=True``. ``gws``'s stderr is never quoted in an error (FT-01): it
can echo account data, and an exception's message reaches terminals and tracebacks. A failed
``gws`` is reported by its command words, exit code and a fixed hint, the same on the capped
and uncapped paths (:func:`_failed`); both discard stderr unread, and a timeout does not chain
the ``TimeoutExpired`` (whose text is the full argv).

A caller whose read is large (``brain ingest-calendar``'s ``--page-all`` over up
to 92 days, RM-30) passes its own ``timeout`` and a ``max_stdout_bytes`` cap.
With a cap, the read goes through ``capped_process.run_capped`` (sec-117 F6): stdout is
read in chunks and the process group is killed as soon as the cap is passed, at the
timeout, or on an interrupt, so an oversized answer is refused instead of held in
memory; stdin is ``/dev/null`` and stderr is discarded.
"""
from __future__ import annotations

import itertools
import logging
import os
import shutil
import subprocess
from typing import TYPE_CHECKING

from brain.db_identity import is_scratch_db
from brain.errors import DirectoryRefreshError, GwsTimeoutError
from brain.settings.gws import GWS_DISABLED_ENV, gws_disabled

if TYPE_CHECKING:  # the Protocol's module imports this one at load time (vault init)
    from brain.vault.derived_links.directory import GwsRunner

_logger = logging.getLogger(__name__)

#: What to do about a failed ``gws``; fixed text, so no account data can ride along.
_FAILED_HINT = "run it by hand to see why; bin/gws-reauth fixes an expired login"

# Default subprocess timeout. ``gws`` calendar / people calls are I/O bound
# against Google APIs; 30s is generous for a single page.
_DEFAULT_TIMEOUT_SECONDS = 30


def call_label(args: list[str]) -> str:
    """``args``' words before the first flag, in backticks: ``gws calendar events list``.

    What a message may name of a ``gws`` call. Everything after the first flag (the
    ``--params`` JSON: a Gmail query, an address, a message id) stays out (BL-39, sec-126 I3).
    """
    return f"`{' '.join(itertools.takewhile(lambda word: not word.startswith('--'), args))}`"


def real_gws_runner(
    args: list[str],
    *,
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
    max_stdout_bytes: int | None = None,
) -> str:
    """Shell out to the ``gws`` CLI; return stdout, translate failures.

    Reports a missing ``gws``, a non-zero exit (its command words, exit code and a
    hint, never its stderr, which is discarded unread), a timeout (as
    ``GwsTimeoutError``) and any other ``OSError`` as :class:`DirectoryRefreshError`,
    so the refresh helpers in ``directory.py`` log them as warnings and return 0. A
    timeout is raised with no ``__cause__`` or ``__context__``: a ``TimeoutExpired``
    holds the full argv and the output so far (FT-01).

    Conforms to the :class:`brain.vault.derived_links.directory.GwsRunner`
    Protocol so it can be passed straight into
    ``refresh_calendar`` / ``refresh_contacts``. ``timeout`` and
    ``max_stdout_bytes`` are for callers with larger reads (module docstring);
    the defaults keep the original behaviour.

    Refuses first, before any lookup or spawn, when ``BRAIN_GWS_DISABLED`` is set.
    """
    refuse_if_gws_disabled()
    if not args:
        raise DirectoryRefreshError("gws runner invoked with empty args", log_detail="empty args")
    if not shutil.which(args[0]):
        raise DirectoryRefreshError(
            f"`{args[0]}` CLI not found on PATH", log_detail="gws CLI not found on PATH"
        )
    if max_stdout_bytes is not None:
        return _run_capped(args, timeout=timeout, max_stdout_bytes=max_stdout_bytes)
    proc = _run_uncapped(args, timeout=timeout)
    if proc is None:
        # Raised outside any ``except``, so the TimeoutExpired (the argv, the output so far)
        # is neither its cause nor its context (FT-01).
        raise GwsTimeoutError(
            f"{call_label(args)} timed out after {timeout:g}s",
            log_detail=f"timed out after {timeout:g}s",
        )
    if proc.returncode != 0:
        raise _failed(args, proc.returncode)
    return proc.stdout


def refuse_if_gws_disabled() -> None:
    """Raise :class:`DirectoryRefreshError` when ``BRAIN_GWS_DISABLED`` is set (GWS-T1)."""
    if gws_disabled(os.environ):
        raise DirectoryRefreshError(
            f"gws is disabled ({GWS_DISABLED_ENV})",
            log_detail=f"gws disabled by {GWS_DISABLED_ENV}",
        )


def krisp_refresh_runner(database_url: str) -> GwsRunner | None:
    """The runner for a krisp ingest's implicit Calendar / Contacts refresh, or ``None``.

    ``None`` on a scratch database (:func:`brain.db_identity.is_scratch_db`: a ``*_test``,
    ``second_brain_test_<suffix>`` or demo database that cannot be prod), so a test or demo
    ingest never reads the operator's Google account; the ingest hook then logs that it
    skipped the refresh. Every other database gets :func:`real_gws_runner`, as before.
    The explicit commands (``ingest-gmail``, ``ingest-calendar``, ``directory refresh``)
    do not come through here.
    """
    if is_scratch_db(database_url):
        _logger.info("krisp directory refresh not run: the database is a scratch database")
        return None
    return real_gws_runner


def _run_capped(args: list[str], *, timeout: float, max_stdout_bytes: int) -> str:
    """:func:`real_gws_runner` with stdout read in chunks and refused past the cap.

    Runs through :func:`brain.ingest.capped_process.run_capped` (sec-117 F6): ``gws`` gets
    its own process group, which is killed at ``timeout``, when the cap is passed and on
    any exception in this process (Ctrl-C, or SIGTERM under ``sigterm_as_system_exit``),
    so a helper ``gws`` started cannot keep the read open past the timeout. stdin is
    ``/dev/null`` (an auth prompt cannot wait for input) and stderr is discarded unread,
    so no account text it might quote is ever kept.
    """
    # Imported here, not at module level: ``brain.ingest/__init__`` imports
    # ``brain.vault.export``, and this module loads during ``brain.vault``'s own
    # initialization (vault -> link_rewrite -> frontmatter -> derived_links, whose
    # ``gws`` re-exports this one), so a module-level import made a cold
    # ``import brain.vault`` circular (rev-117, CI).
    from brain.ingest.capped_process import run_capped

    binary = shutil.which(args[0])
    if binary is None:  # pragma: no cover - real_gws_runner checked it just before
        raise DirectoryRefreshError(
            f"`{args[0]}` CLI not found on PATH", log_detail="gws CLI not found on PATH"
        )
    try:
        run = run_capped(
            [binary, *args[1:]],
            timeout=timeout,
            max_stdout_bytes=max_stdout_bytes,
            env=os.environ,
        )
    except OSError as exc:
        raise DirectoryRefreshError(
            f"gws command failed: {exc}", log_detail="could not run gws"
        ) from exc
    if run.timed_out:
        raise GwsTimeoutError(
            f"{call_label(args)} timed out after {timeout:g}s",
            log_detail=f"timed out after {timeout:g}s",
        )
    if run.oversized:
        raise DirectoryRefreshError(
            f"gws output exceeded {max_stdout_bytes} bytes; "
            "narrow the --since/--until window",
            log_detail=f"stdout over {max_stdout_bytes} bytes",
        )
    if run.returncode != 0:
        raise _failed(args, run.returncode)
    return run.stdout.decode("utf-8", errors="replace")


def _run_uncapped(args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str] | None:
    """Run ``args`` with stderr discarded unread (FT-01); ``None`` when it timed out."""
    try:
        return subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError as exc:
        raise DirectoryRefreshError(
            f"gws command failed: {exc}", log_detail="could not run gws"
        ) from exc


def _failed(args: list[str], returncode: int) -> DirectoryRefreshError:
    """The error for a ``gws`` that exited non-zero: its command words, exit code and a hint.

    Never its stderr (never read) nor its ``--params`` (:func:`call_label` stops before them).
    """
    return DirectoryRefreshError(
        f"{call_label(args)} failed (exit {returncode}); {_FAILED_HINT}",
        log_detail=f"exit {returncode}",
    )
