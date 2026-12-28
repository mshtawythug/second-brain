"""FT-01: a failed ``gws`` is reported by exit code and a fixed hint, never by its stderr.

``gws``'s stderr can echo account data. Before FT-01, the uncapped path of
:func:`brain.gws.real_gws_runner` put up to 200 characters of it in the exception message,
and chained the ``CalledProcessError`` (which holds stderr and the full argv) as the cause, so
a terminal or a traceback could show it. Every ``gws`` here is a synthetic ``/bin/sh`` stub on
a PATH of its own (:func:`tests.gws_stub_fixtures.gws_on_path`); the real CLI is unreachable.
"""
from __future__ import annotations

import logging
import traceback
from pathlib import Path

import psycopg
import pytest
from typer.testing import CliRunner

from brain.cli import app
from brain.errors import DirectoryRefreshError, GwsTimeoutError, describe_failure
from brain.gws import real_gws_runner
from tests.gws_stub_fixtures import FAILING, SYNTH_STDERR, gws_on_path

ARGV = ["gws", "people", "otherContacts", "list", "--params", '{"q": "person-a@example.com"}']


@pytest.mark.parametrize("capped", [False, True], ids=["uncapped", "capped"])
def test_a_failing_gws_error_carries_its_exit_code_and_hint_and_no_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capped: bool
) -> None:
    gws_on_path(tmp_path, monkeypatch, FAILING)
    cap = {"max_stdout_bytes": 4096} if capped else {}

    with pytest.raises(DirectoryRefreshError) as caught:
        real_gws_runner(ARGV, **cap)

    error = caught.value
    assert str(error) == (
        "`gws people otherContacts list` failed (exit 3); run it by hand to see why; "
        "bin/gws-reauth fixes an expired login"
    )
    assert describe_failure(error) == "DirectoryRefreshError[exit 3]"
    shown = "".join(traceback.format_exception(error))
    assert SYNTH_STDERR not in shown and "person-a@" not in shown, shown
    assert error.__cause__ is None


def test_a_timed_out_gws_error_does_not_chain_the_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FT-01: a ``TimeoutExpired``'s text is the full argv; it is not the cause."""
    gws_on_path(tmp_path, monkeypatch, "exec /bin/sleep 5")

    with pytest.raises(GwsTimeoutError) as caught:
        real_gws_runner(ARGV, timeout=0.2)

    shown = "".join(traceback.format_exception(caught.value))
    assert "person-a@" not in shown and "--params" not in shown, shown
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_the_directory_refresh_cli_never_shows_gws_stderr(
    test_db: psycopg.Connection,  # noqa: ARG001 — schema reset
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The CLI surface: neither the output nor the log of a refresh quotes a failing gws."""
    gws_on_path(tmp_path, monkeypatch, FAILING)

    with caplog.at_level(logging.DEBUG, logger="brain"):
        result = CliRunner().invoke(app, ["vault", "directory", "refresh"])

    assert result.exit_code == 0, result.output
    assert "exit 3" in caplog.text  # the failure was reached and reported
    assert SYNTH_STDERR not in result.output
    assert SYNTH_STDERR not in caplog.text
