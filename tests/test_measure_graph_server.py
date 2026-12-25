"""``scripts/measure_graph_server.py`` refuses anything but a scratch test database.

It TRUNCATEs ``documents``, so its guard is the whole safety story. All URLs are synthetic.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.nodb

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_graph_server.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("measure_graph_server", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("measure_graph_server", module)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://brain:brain@localhost:5434/second_brain_test",
        "postgresql://brain:brain@localhost:5434/second_brain_test_uis",
        "host=localhost port=5434 dbname=second_brain_test_uis user=brain",
    ],
)
def test_a_scratch_test_database_is_accepted(url: str) -> None:
    assert _load().check_test_database(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://brain:brain@localhost:55432/second_brain_test",
        "postgresql://brain:brain@localhost:55432/second_brain",
        "postgresql://brain:brain@localhost:5434/second_brain",
        "postgresql://brain:brain@localhost:55433/second_brain_demo",
        "",
        # security review F1: libpq lets the query string override the URL's path/port
        "postgresql://brain:brain@localhost:5434/second_brain_test?dbname=second_brain&port=55432",
        "postgresql://brain:brain@localhost:5434/second_brain_test?port=55432",
        "postgresql://brain:brain@localhost/second_brain_test?host=127.0.0.1&port=55432",
        "host=localhost port=55432 dbname=second_brain_test user=brain",
        "postgresql://brain:brain@localhost:5434,localhost:55432/second_brain_test",
        "postgresql://brain:brain@localhost:5433/second_brain_test_x",
        # a portless URL would fall back to PGPORT: refused, the port must be explicit
        "postgresql://brain:brain@localhost/second_brain_test",
        "postgresql://brain:brain@localhost:5434/second_brain_test?service=prod",
        "postgresql://brain:brain@/second_brain_test?port=5434",
    ],
)
def test_anything_else_is_refused(url: str) -> None:
    module = _load()
    with pytest.raises(module.NotATestDatabaseError):
        module.check_test_database(url)


def test_main_exits_2_without_touching_a_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://brain:brain@localhost:55432/second_brain")
    assert _load().main([]) == 2
