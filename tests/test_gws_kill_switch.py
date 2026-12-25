"""``BRAIN_GWS_DISABLED`` and the krisp refresh's scratch-database skip (GWS-T1).

A krisp ingest refreshes the Calendar / Contacts directory through ``gws``, which reads the
operator's real Google account. Under ``BRAIN_GWS_DISABLED`` nothing is spawned anywhere; on a
scratch database the krisp ingest's implicit refresh is not run at all, while explicit commands
keep their runner.

Every process boundary is a recorder that FAILS LOUDLY when reached: ``brain.gws``'s
``subprocess.run`` and ``shutil.which``, ``capped_process.run_capped`` and the delivery
``subprocess.run``. They are installed with ``monkeypatch`` only. All data is synthetic; no test
reaches a real ``gws``.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import psycopg
import pytest
from typer.testing import CliRunner

from brain.brief_delivery import DeliveryError, run_gws
from brain.cli import app
from brain.errors import DirectoryRefreshError
from brain.gws import krisp_refresh_runner, real_gws_runner
from brain.settings.gws import GWS_DISABLED_ENV, gws_disabled

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://brain:brain@localhost:5434/second_brain_test",
)
PROD_LIKE_URL = "postgresql://brain:brain@localhost:55432/second_brain"
KRISP_BODY = "Speaker 1: Synthetic opening line.\nSpeaker 2: Synthetic reply.\n"


class _Boundary:
    """Records every call; raises so an unexpected spawn fails the test loudly."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, *args: object, **_kwargs: object) -> object:
        self.calls.append(args)
        raise AssertionError(f"{self.name} reached: a gws process would have been started")


@pytest.fixture
def boundaries(monkeypatch: pytest.MonkeyPatch) -> dict[str, _Boundary]:
    """Replace every place a ``gws`` process could start with a loud recorder."""
    spies = {
        "which": _Boundary("brain.gws.shutil.which"),
        "run": _Boundary("brain.gws.subprocess.run"),
        "run_capped": _Boundary("brain.ingest.capped_process.run_capped"),
        "delivery_run": _Boundary("brain.brief_delivery.subprocess.run"),
    }
    monkeypatch.setattr("brain.gws.shutil.which", spies["which"])
    monkeypatch.setattr("brain.gws.subprocess.run", spies["run"])
    monkeypatch.setattr("brain.ingest.capped_process.run_capped", spies["run_capped"])
    monkeypatch.setattr("brain.brief_delivery.subprocess.run", spies["delivery_run"])
    return spies


def _spawned(spies: dict[str, _Boundary]) -> list[str]:
    return [name for name, spy in spies.items() if spy.calls]


# ---------------------------------------------------------------------------
# The switch's value
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False), ("", False), ("0", False), ("off", False), ("FALSE", False),
        ("1", True), ("true", True), (" Yes ", True), ("on", True),
        ("maybe", True),  # not a boolean: fails closed
    ],
)
def test_gws_disabled_reads_the_switch_and_fails_closed(
    value: str | None, expected: bool
) -> None:
    env = {} if value is None else {GWS_DISABLED_ENV: value}

    assert gws_disabled(env) is expected


# ---------------------------------------------------------------------------
# real_gws_runner refuses before anything is spawned
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["1", "true", "not-a-boolean"])
@pytest.mark.parametrize("capped", [False, True], ids=["uncapped", "capped"])
def test_the_runner_refuses_and_spawns_nothing_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
    boundaries: dict[str, _Boundary],
    value: str,
    capped: bool,
) -> None:
    monkeypatch.setenv(GWS_DISABLED_ENV, value)
    cap = {"max_stdout_bytes": 1024} if capped else {}

    with pytest.raises(DirectoryRefreshError) as caught:
        real_gws_runner(["gws", "calendar", "events", "list"], **cap)  # type: ignore[arg-type]

    assert caught.value.log_detail == f"gws disabled by {GWS_DISABLED_ENV}"
    assert "not-a-boolean" not in str(caught.value)  # the value is never quoted
    assert _spawned(boundaries) == []


def test_with_the_switch_off_the_runner_reaches_the_process_boundary(
    monkeypatch: pytest.MonkeyPatch, boundaries: dict[str, _Boundary]
) -> None:
    """The switch is a gate, not a break: unset, the runner goes on to look ``gws`` up."""
    monkeypatch.delenv(GWS_DISABLED_ENV, raising=False)

    with pytest.raises(AssertionError, match="shutil.which reached"):
        real_gws_runner(["gws", "people", "list"])

    assert _spawned(boundaries) == ["which"]


def test_brief_delivery_refuses_and_spawns_nothing_when_disabled(
    monkeypatch: pytest.MonkeyPatch, boundaries: dict[str, _Boundary]
) -> None:
    monkeypatch.setenv(GWS_DISABLED_ENV, "1")
    which = _Boundary("run_gws which")

    with pytest.raises(DeliveryError) as caught:
        run_gws(["gws", "gmail", "+send"], which=which)

    assert caught.value.log_detail == f"gws disabled by {GWS_DISABLED_ENV}"
    assert which.calls == []
    assert _spawned(boundaries) == []


# ---------------------------------------------------------------------------
# krisp_refresh_runner: no runner on a scratch database
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://brain:brain@localhost:5434/second_brain_test",
        "postgresql://brain:brain@localhost:55433/second_brain_demo",
    ],
)
def test_a_scratch_database_gets_no_krisp_refresh_runner(url: str) -> None:
    assert krisp_refresh_runner(url) is None


def test_a_prod_database_keeps_the_real_runner() -> None:
    assert krisp_refresh_runner(PROD_LIKE_URL) is real_gws_runner


# ---------------------------------------------------------------------------
# The CLI: brain ingest-stdin --source krisp
# ---------------------------------------------------------------------------


def _krisp_ingest(monkeypatch: pytest.MonkeyPatch, fake_embedder: object, vault: Path,
                  external_id: str) -> object:
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("BRAIN_VAULT_PATH", str(vault))
    monkeypatch.setattr("brain.cli._build_embedder", lambda _cfg: fake_embedder)
    return CliRunner().invoke(
        app,
        [
            "ingest-stdin", "--source", "krisp", "--external-id", external_id,
            "--title", "Synthetic Krisp", "--content-type", "transcript", "--no-enrich",
        ],
        input=KRISP_BODY,
    )


def _ingested(external_id: str) -> bool:
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        row = conn.execute(
            "SELECT 1 FROM documents d JOIN sources s ON s.id = d.source_id "
            "WHERE s.kind = 'krisp' AND s.external_id = %s",
            (external_id,),
        ).fetchone()
    return row is not None


def _refresh_rows() -> int:
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        row = conn.execute("SELECT count(*) FROM directory_refresh_state").fetchone()
    assert row is not None
    return int(row[0])


def test_krisp_ingest_spawns_no_gws_under_the_switch(
    test_db: psycopg.Connection,  # noqa: ARG001 — schema reset
    fake_embedder: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundaries: dict[str, _Boundary],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The MUST regression. The scratch skip is turned off so the real runner is reached."""
    monkeypatch.setattr("brain.gws.is_scratch_db", lambda _url: False)
    monkeypatch.setenv(GWS_DISABLED_ENV, "1")

    with caplog.at_level(logging.WARNING, logger="brain"):
        result = _krisp_ingest(monkeypatch, fake_embedder, tmp_path, "synthetic-switch-1")

    assert result.exit_code == 0, result.output  # type: ignore[attr-defined]
    assert _ingested("synthetic-switch-1")
    assert _spawned(boundaries) == []
    assert f"gws disabled by {GWS_DISABLED_ENV}" in caplog.text
    assert _refresh_rows() == 0


def test_krisp_ingest_on_a_scratch_database_skips_the_refresh(
    test_db: psycopg.Connection,  # noqa: ARG001 — schema reset
    fake_embedder: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    boundaries: dict[str, _Boundary],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The SHOULD: with the switch OFF, a *_test database still starts no gws."""
    monkeypatch.delenv(GWS_DISABLED_ENV, raising=False)

    with caplog.at_level(logging.INFO, logger="brain"):
        result = _krisp_ingest(monkeypatch, fake_embedder, tmp_path, "synthetic-scratch-1")

    assert result.exit_code == 0, result.output  # type: ignore[attr-defined]
    assert _ingested("synthetic-scratch-1")
    assert _spawned(boundaries) == []
    assert "skipping calendar/contacts refresh" in caplog.text
    assert "scratch database" in caplog.text
    assert _refresh_rows() == 0


def test_an_explicit_gws_command_on_a_scratch_database_still_reaches_its_runner(
    test_db: psycopg.Connection,  # noqa: ARG001 — schema reset
    monkeypatch: pytest.MonkeyPatch,
    boundaries: dict[str, _Boundary],
) -> None:
    """The skip is the krisp hook's alone: ``brain vault directory refresh`` asked for gws."""
    monkeypatch.delenv(GWS_DISABLED_ENV, raising=False)
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    assert krisp_refresh_runner(TEST_DATABASE_URL) is None  # the DB is scratch

    result = CliRunner().invoke(app, ["vault", "directory", "refresh"])

    assert "which" in _spawned(boundaries), result.output
