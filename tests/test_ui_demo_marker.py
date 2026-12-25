"""PRM-D1: the `/api/health` `demo` marker is true only for the `brain demo` sandbox.

Pure DSN parsing, and the production app's ``/api/health`` (which touches no
database), so the whole file runs without one.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.demo import DEFAULT_DEMO_PORT, DEMO_DB_NAME, demo_database_url
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.ui.demo_marker import is_demo_database
from tests.conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.nodb

ORIGIN = "http://127.0.0.1:8799"


def test_the_demo_sandbox_url_is_the_demo() -> None:
    assert is_demo_database(demo_database_url(DEFAULT_DEMO_PORT))


@pytest.mark.parametrize("url", [
    f"host=localhost port={DEFAULT_DEMO_PORT} dbname={DEMO_DB_NAME} user=brain",
    f"postgresql://brain@127.0.0.1:{DEFAULT_DEMO_PORT},localhost:{DEFAULT_DEMO_PORT}"
    f"/{DEMO_DB_NAME}",
])
def test_other_spellings_of_the_sandbox_are_the_demo(url: str) -> None:
    assert is_demo_database(url)


@pytest.mark.parametrize("url", [
    "postgresql://brain:brain@localhost:55432/second_brain",       # prod
    f"postgresql://brain:brain@localhost:55432/{DEMO_DB_NAME}",     # demo name, prod port
    "postgresql://brain:brain@localhost:55433/second_brain",       # demo port, prod name
    f"postgresql://brain:brain@localhost/{DEMO_DB_NAME}",           # port left to PGPORT
    f"postgresql://brain:brain@localhost:{DEFAULT_DEMO_PORT}",      # dbname left implicit
    f"postgresql://h1:{DEFAULT_DEMO_PORT},h2:55432/{DEMO_DB_NAME}",  # one host is prod
    f"service=demo port={DEFAULT_DEMO_PORT} dbname={DEMO_DB_NAME}",  # a service file
    TEST_DATABASE_URL,                                              # the test database
    "not a dsn ===",
    "",
])
def test_anything_else_is_not_the_demo(url: str) -> None:
    assert not is_demo_database(url)


# ------------------------------------------------------- the route half --


def _health(database_url: str, tmp_path: Path) -> dict[str, object]:
    """``GET /api/health`` from the production app; health touches no database."""
    def no_database() -> Any:
        raise AssertionError("/api/health opened a database connection")

    context = UiContext(
        cfg=Config(database_url=database_url, vault_path=tmp_path, embedder="none"),
        conn_factory=no_database,
        embedder=None,  # type: ignore[arg-type] - health never embeds
        search_fn=lambda *a, **k: [],
        allowed_origin=ORIGIN,
    )
    payload = TestClient(create_app(context), base_url=ORIGIN).get("/api/health").json()
    assert isinstance(payload, dict)
    return payload


def test_health_reports_demo_true_on_the_sandbox(tmp_path: Path) -> None:
    payload = _health(demo_database_url(DEFAULT_DEMO_PORT), tmp_path)
    assert payload["demo"] is True
    assert DEMO_DB_NAME not in json.dumps(payload), "the health payload carries the DSN"


def test_health_reports_demo_false_on_any_other_database(tmp_path: Path) -> None:
    payload = _health("postgresql://brain:brain@localhost:55432/second_brain", tmp_path)
    assert payload["demo"] is False
