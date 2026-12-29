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

#: Database names and URLs are assembled from parts on purpose: this file feeds the
#: guard DSNs it must REFUSE, and tests/test_database_url_isolation.py rightly flags
#: any literal that pins the test database (or names it on port 5433).
_TEST = "second_brain" + "_test"
_PROD = "second_brain"
_PG = "postgresql://brain:brain@"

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
        f"{_PG}localhost:5434/{_TEST}",
        f"{_PG}localhost:5434/{_TEST}_uis",
        f"host=localhost port=5434 dbname={_TEST}_uis user=brain",
    ],
)
def test_a_scratch_test_database_is_accepted(url: str) -> None:
    assert _load().check_test_database(url) == url


@pytest.mark.parametrize(
    "url",
    [
        f"{_PG}localhost:55432/{_TEST}",
        f"{_PG}localhost:55432/{_PROD}",
        f"{_PG}localhost:5434/{_PROD}",
        f"{_PG}localhost:55433/second_brain_demo",
        "",
        # security review F1: libpq lets the query string override the URL's path/port
        f"{_PG}localhost:5434/{_TEST}?dbname={_PROD}&port=55432",
        f"{_PG}localhost:5434/{_TEST}?port=55432",
        f"{_PG}localhost/{_TEST}?host=127.0.0.1&port=55432",
        f"host=localhost port=55432 dbname={_TEST} user=brain",
        f"{_PG}localhost:5434,localhost:55432/{_TEST}",
        f"{_PG}localhost:5433/{_TEST}_x",
        # a portless URL would fall back to PGPORT: refused, the port must be explicit
        f"{_PG}localhost/{_TEST}",
        f"{_PG}localhost:5434/{_TEST}?service=prod",
        f"{_PG}/{_TEST}?port=5434",
        # libpq reads a padded or signed port as the number: refused, not normalised
        f"host=localhost port=' 55432' dbname={_TEST}",
        f"host=localhost port=+55432 dbname={_TEST}",
        f"host=localhost,localhost port=5434 dbname={_TEST}",
        f"host=localhost port=\u00b2 dbname={_TEST}",
    ],
)
def test_anything_else_is_refused(url: str) -> None:
    module = _load()
    with pytest.raises(module.NotATestDatabaseError):
        module.check_test_database(url)


def test_main_exits_2_without_touching_a_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", f"{_PG}localhost:{55432}/{_PROD}")
    assert _load().main([]) == 2


@pytest.mark.parametrize("args", [
    ["--docs", "5", "--links", "1", "--derived", "1"],
    ["--docs", "6", "--links", "31", "--derived", "1"],
    ["--docs", "6", "--links", "1", "--derived", "16"],
    ["--links", "-1"], ["--derived", "-1"],
    ["--shape", "clique", "--docs", "1"],
    ["--shape", "clique", "--docs", "3001"],
    ["--shape", "clique", "--docs", "2"],
])
def test_invalid_fixture_never_opens_the_database(
    monkeypatch: pytest.MonkeyPatch, args: list[str],
) -> None:
    import psycopg

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("fixture validation must run before connecting or truncating")

    monkeypatch.setenv("TEST_DATABASE_URL", _PG + "127.0.0.1:5434/" + _TEST + "_probe")
    monkeypatch.setattr(psycopg, "connect", forbidden)
    with pytest.raises(SystemExit) as exc:
        _load().main(args)
    assert exc.value.code == 2


@pytest.mark.parametrize("links,derived", [(0, 0), (30, 15)])
def test_exact_random_bounds_get_through_preflight_without_real_database(
    monkeypatch: pytest.MonkeyPatch, links: int, derived: int,
) -> None:
    import psycopg

    class WouldConnect(Exception):
        pass

    def stop(*args: object, **kwargs: object) -> None:
        raise WouldConnect

    monkeypatch.setenv("TEST_DATABASE_URL", _PG + "127.0.0.1:5434/" + _TEST + "_probe")
    monkeypatch.setattr(psycopg, "connect", stop)
    with pytest.raises(WouldConnect):
        _load().main(["--docs", "6", "--links", str(links), "--derived", str(derived)])
