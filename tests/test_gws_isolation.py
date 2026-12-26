"""The suite can never reach the operator's real ``gws`` (GWS-T1, ``tests/conftest.py``).

Two layers, each proven here: the session sets ``BRAIN_GWS_DISABLED=1``, and a stand-in
``gws`` that records its argv and exits 1 sits first on ``PATH``. The regression is
``vault relink-derived``, which always calls the real runner for Calendar and Contacts: before
this, a test that ran it without a fake started the installed ``gws``. Only the stand-in is
ever executed here; all data is synthetic.
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

import psycopg
import pytest
from typer.testing import CliRunner

from brain.brief_delivery import DeliveryError, run_gws
from brain.cli import app
from brain.errors import DirectoryRefreshError
from brain.gws import real_gws_runner
from tests.conftest import GWS_STAND_IN_LOG, GWS_STAND_IN_MARKER


def _stand_in() -> Path:
    found = shutil.which("gws")
    assert found is not None, "the session stand-in gws is not on PATH"
    return Path(found)


def _calls() -> list[str]:
    log = _stand_in().parent / GWS_STAND_IN_LOG
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_a_bare_gws_resolves_to_the_session_stand_in() -> None:
    assert GWS_STAND_IN_MARKER in _stand_in().read_text(encoding="utf-8")


def test_the_switch_is_on_for_the_session() -> None:
    assert os.environ.get("BRAIN_GWS_DISABLED") == "1"


def test_by_default_the_runner_and_delivery_refuse_before_reaching_any_gws() -> None:
    before = _calls()

    with pytest.raises(DirectoryRefreshError, match="gws is disabled"):
        real_gws_runner(["gws", "calendar", "events", "list"])
    with pytest.raises(DeliveryError, match="gws is disabled"):
        run_gws(["gws", "gmail", "+send"])

    assert _calls() == before


@pytest.mark.usefixtures("gws_switch_off")
def test_with_the_switch_off_a_missed_fake_reaches_only_the_stand_in() -> None:
    before = _calls()

    with pytest.raises(DirectoryRefreshError, match="exit 1"):
        real_gws_runner(["gws", "people", "otherContacts", "list"])

    assert _calls() == [*before, "people otherContacts list"]


def test_relink_derived_starts_no_gws_under_the_suite(
    test_db: psycopg.Connection,  # noqa: ARG001 — schema reset
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The regression: an unfaked ``vault relink-derived`` used to start the installed gws."""
    before = _calls()

    with caplog.at_level(logging.WARNING, logger="brain"):
        result = CliRunner().invoke(app, ["vault", "relink-derived"])

    assert result.exception is None or isinstance(result.exception, SystemExit), result.output
    assert "gws disabled by BRAIN_GWS_DISABLED" in caplog.text  # the switch refused it
    assert _calls() == before
