"""Tests for the production ``gws`` subprocess runner.

Covers the GwsRunner-Protocol contract: stdout pass-through on success,
``DirectoryRefreshError`` translation on every documented subprocess
failure (missing binary, non-zero exit, timeout, generic OSError), and
arg pass-through to ``subprocess.run``.

Uses ``mocker.patch`` (pytest-mock) for ``shutil.which`` /
``subprocess.run`` — these are standard test doubles with auto-cleanup,
not banned monkey-patching of production internals.
"""
import subprocess

import pytest
from pytest_mock import MockerFixture

from brain import gws
from brain.errors import DirectoryRefreshError, GwsTimeoutError
from brain.vault.derived_links import gws as derived_links_gws
from brain.vault.derived_links.gws import real_gws_runner

# These tests drive gws against their own doubles; the session turns the GWS-T1 switch
# on (tests/conftest.py), so they opt out of it.
pytestmark = pytest.mark.usefixtures("gws_switch_off")


def _completed(
    stdout: str = "", stderr: str | None = None, returncode: int = 0
) -> subprocess.CompletedProcess[str]:
    """Build a ``CompletedProcess`` with the given stdout/stderr/exit code."""
    return subprocess.CompletedProcess(
        args=["gws"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def test_real_gws_runner_returns_stdout(mocker: MockerFixture) -> None:
    """Happy path: ``subprocess.run`` succeeds → stdout returned verbatim."""
    mocker.patch(
        "brain.gws.shutil.which", return_value="/usr/bin/gws"
    )
    mocker.patch(
        "brain.gws.subprocess.run",
        return_value=_completed(stdout='[{"id": "evt1"}]'),
    )
    out = real_gws_runner(["gws", "calendar", "list-events"])
    assert out == '[{"id": "evt1"}]'


def test_real_gws_runner_raises_on_missing_binary(mocker: MockerFixture) -> None:
    """``shutil.which`` returning ``None`` → ``DirectoryRefreshError``."""
    mocker.patch(
        "brain.gws.shutil.which", return_value=None
    )
    with pytest.raises(DirectoryRefreshError, match="not found on PATH"):
        real_gws_runner(["gws", "calendar", "list-events"])


def test_real_gws_runner_raises_on_empty_args() -> None:
    """Defensive: empty args list raises before any subprocess call."""
    with pytest.raises(DirectoryRefreshError, match="empty args"):
        real_gws_runner([])


def test_real_gws_runner_translates_a_non_zero_exit(
    mocker: MockerFixture,
) -> None:
    """Non-zero exit → ``DirectoryRefreshError``: command words, exit code, a fixed hint (FT-01)."""
    mocker.patch(
        "brain.gws.shutil.which", return_value="/usr/bin/gws"
    )
    mocker.patch(
        "brain.gws.subprocess.run",
        return_value=_completed(returncode=42),
    )
    with pytest.raises(DirectoryRefreshError) as exc:
        real_gws_runner(["gws", "calendar", "list-events", "--params", '{"q": "x"}'])
    assert str(exc.value) == (
        "`gws calendar list-events` failed (exit 42); run it by hand to see why; "
        "bin/gws-reauth fixes an expired login"
    )
    assert exc.value.log_detail == "exit 42"


def test_real_gws_runner_translates_timeout(mocker: MockerFixture) -> None:
    """Timeout → ``DirectoryRefreshError`` mentioning the timeout duration."""
    mocker.patch(
        "brain.gws.shutil.which", return_value="/usr/bin/gws"
    )
    mocker.patch(
        "brain.gws.subprocess.run",
        side_effect=subprocess.TimeoutExpired(
            cmd=["gws", "calendar", "list-events"], timeout=30
        ),
    )
    with pytest.raises(GwsTimeoutError) as exc:
        real_gws_runner(["gws", "calendar", "list-events"])
    assert isinstance(exc.value, DirectoryRefreshError)  # every existing catch still holds
    assert "timed out" in str(exc.value)
    assert "30s" in str(exc.value)
    # FT-01: not chained; a TimeoutExpired's text is the full argv.
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


def test_the_old_import_path_re_exports_the_moved_runner() -> None:
    """BL-39 moved the runner to the neutral leaf ``brain.gws``; the old path still works."""
    assert derived_links_gws.real_gws_runner is gws.real_gws_runner


def test_real_gws_runner_translates_oserror(mocker: MockerFixture) -> None:
    """Generic ``OSError`` (e.g. EMFILE) → ``DirectoryRefreshError``."""
    mocker.patch(
        "brain.gws.shutil.which", return_value="/usr/bin/gws"
    )
    mocker.patch(
        "brain.gws.subprocess.run",
        side_effect=OSError("Too many open files"),
    )
    with pytest.raises(DirectoryRefreshError, match="Too many open files"):
        real_gws_runner(["gws", "calendar", "list-events"])


def test_real_gws_runner_never_quotes_stderr(mocker: MockerFixture) -> None:
    """FT-01: stderr is never read, and a failure's message, repr and detail hold none of it."""
    mocker.patch(
        "brain.gws.shutil.which", return_value="/usr/bin/gws"
    )
    marker = "SYNTH-ACCOUNT-TEXT person-a@example.com"
    run_mock = mocker.patch(
        "brain.gws.subprocess.run",
        return_value=_completed(stderr=marker * 50, returncode=1),
    )
    with pytest.raises(DirectoryRefreshError) as exc:
        real_gws_runner(["gws", "calendar", "list-events"])

    assert run_mock.call_args.kwargs["stderr"] is subprocess.DEVNULL
    for text in (str(exc.value), repr(exc.value), exc.value.log_detail):
        assert "SYNTH-ACCOUNT-TEXT" not in text and "person-a@" not in text
    assert exc.value.log_detail == "exit 1"


def test_real_gws_runner_passes_args_through(mocker: MockerFixture) -> None:
    """Args list is forwarded to ``subprocess.run`` exactly as supplied."""
    mocker.patch(
        "brain.gws.shutil.which", return_value="/usr/bin/gws"
    )
    run_mock = mocker.patch(
        "brain.gws.subprocess.run",
        return_value=_completed(stdout="[]"),
    )
    args = [
        "gws",
        "calendar",
        "list-events",
        "--time-min",
        "2026-01-01T00:00:00+00:00",
        "--time-max",
        "2026-04-29T12:00:00+00:00",
        "--format",
        "json",
    ]
    real_gws_runner(args)
    assert run_mock.call_count == 1
    # First positional arg to subprocess.run is the cmd list.
    called_args = run_mock.call_args
    assert called_args.args[0] == args
    # Required safety knobs from CLAUDE.md: explicit timeout; stdout captured as text,
    # stderr discarded unread (FT-01); the exit code checked here, not by a raise.
    assert called_args.kwargs["stdout"] is subprocess.PIPE
    assert called_args.kwargs["stderr"] is subprocess.DEVNULL
    assert called_args.kwargs["text"] is True
    assert called_args.kwargs["check"] is False
    assert called_args.kwargs["timeout"] == 30


def test_real_gws_runner_handles_empty_stderr_on_failure(
    mocker: MockerFixture,
) -> None:
    """A failed run with no stdout or stderr produces a clean message (no ``None``)."""
    mocker.patch(
        "brain.gws.shutil.which", return_value="/usr/bin/gws"
    )
    mocker.patch(
        "brain.gws.subprocess.run",
        return_value=subprocess.CompletedProcess(
            args=["gws"], returncode=2, stdout=None, stderr=None
        ),
    )
    with pytest.raises(DirectoryRefreshError) as exc:
        real_gws_runner(["gws", "calendar", "list-events"])
    # Doesn't contain the literal word "None" — empty stderr collapses cleanly.
    assert "None" not in str(exc.value)
    assert "exit 2" in str(exc.value)
