"""`brain ingest-calendar` measures ``--until`` from its injectable clock.

Regression for a suite that froze its own "today" at import while the command
read the wall clock at run time: across midnight UTC the two disagreed, a window
the suite meant to be refused was accepted, and the ingest went on to the
embedder. ``calendar_today`` is now the command's one clock; these tests set it
to a day far from the real one, so each case gets the opposite answer from the
wall clock and fails if the command stops reading ``calendar_today``.

``--dry-run`` and the synthetic ``FakeGws`` keep an accepted window from
reaching the database, the embedder or a real calendar.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from typer.testing import CliRunner

from brain.cli import app
from tests import calendar_fixtures as fx

pytestmark = pytest.mark.nodb

_REAL_TODAY = datetime.now(UTC).date()
_LONG_AGO = date(2000, 1, 1)
_FAR_AHEAD = date(2099, 1, 1)


@pytest.fixture
def gws(monkeypatch: pytest.MonkeyPatch) -> fx.FakeGws:
    fake = fx.FakeGws([])
    monkeypatch.setattr("brain.cli_ingest_calendar.calendar_gws_runner", fake)
    return fake


def _invoke(monkeypatch: pytest.MonkeyPatch, today: date, since: date, until: date) -> int:
    monkeypatch.setattr("brain.cli_ingest_calendar.calendar_today", lambda: today)
    result = CliRunner().invoke(
        app, ["ingest-calendar", "--since", str(since), "--until", str(until), "--dry-run"]
    )
    return result.exit_code


def test_a_window_ahead_of_the_injected_day_is_refused(
    monkeypatch: pytest.MonkeyPatch, gws: fx.FakeGws
) -> None:
    """Ends tomorrow by the wall clock, but decades past the injected day."""
    since, until = _REAL_TODAY - timedelta(days=10), _REAL_TODAY + timedelta(days=1)

    exit_code = _invoke(monkeypatch, _LONG_AGO, since, until)

    assert exit_code == 2
    assert gws.calls == []


def test_a_window_inside_the_injected_limit_is_accepted(
    monkeypatch: pytest.MonkeyPatch, gws: fx.FakeGws
) -> None:
    """Decades ahead of the wall clock, but within 14 days of the injected day."""
    since, until = _FAR_AHEAD - timedelta(days=10), _FAR_AHEAD + timedelta(days=1)

    exit_code = _invoke(monkeypatch, _FAR_AHEAD, since, until)

    assert exit_code == 0
    assert len(gws.calls) == 1
