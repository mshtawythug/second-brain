"""``brain.db_identity``: prod is never read as scratch (GWS-T1).

:func:`is_scratch_db` decides whether a krisp ingest skips its Google directory refresh. A
wrong True on prod would only skip a refresh, but the rule is still that prod can never read
as scratch: every prod spelling below is False, and every doubt is False. Synthetic DSNs only.
"""
from __future__ import annotations

import pytest

from brain.db_identity import (
    dsn_params,
    effective_dbname,
    effective_ports,
    is_prod_target,
    is_scratch_db,
)
from tests.conftest import TEST_DATABASE_URL


@pytest.fixture(autouse=True)
def _no_libpq_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PGPORT", "PGDATABASE", "PGUSER", "PGSERVICE"):
        monkeypatch.delenv(name, raising=False)


NOT_SCRATCH = [
    # Prod, every way libpq can be told about it.
    "postgresql://brain:brain@localhost:55432/second_brain",
    "postgresql://brain:brain@127.1:55432/second_brain",
    "host=host.docker.internal port=55432 dbname=second_brain user=brain",
    "host=localhost port=55432 dbname=second_brain user=brain",
    "postgresql://brain:brain@localhost/second_brain?port=55432",
    "postgresql://brain:brain@localhost:5433/second_brain",
    # The prod NAME on a test port, and a test NAME on a prod port: prod wins both ways.
    "postgresql://brain:brain@localhost:5434/second_brain",
    "postgresql://localhost:55432/second_brain",
    "host=localhost port=55432 dbname=second_brain_test user=brain",
    # A per-worktree suite name on either prod port: prod still wins. Test-DB names are
    # spelled in libpq key=value form, as above: a ``postgresql://`` literal naming one
    # trips tests/test_database_url_isolation.py's pinned-DSN sweep.
    "host=localhost port=55432 dbname=second_brain_test_abc",
    "host=localhost port=5433 dbname=second_brain_test_abc",
    # The suite prefix is the name plus ``_``, not a bare prefix.
    "host=localhost port=5434 dbname=second_brain_testing",
    "postgresql://brain:brain@localhost:55432/second_brain_demo",
    # A multi-host list with one prod port.
    "postgresql://brain:brain@h1:5434,h2:55432/scratch_test",
    # A port alone is not a scratch signal: the name must say so.
    "postgresql://brain:brain@localhost:5434/notes",
    "postgresql://brain:brain@localhost:55433/notes",
    # A service may fill in fields this check cannot see.
    "service=synthetic dbname=scratch_test port=5434",
    # Unparseable, and a port that is not a number.
    "not a dsn ===",
    "postgresql://brain:brain@localhost:notaport/scratch_test",
]

SCRATCH = [
    TEST_DATABASE_URL,  # whatever the suite's own test database resolves to
    "postgresql://brain:brain@localhost:5434/feature_branch_test",
    "host=localhost port=5434 dbname=feature_branch_test user=brain",
    "postgresql://brain:brain@localhost:55433/second_brain_demo",
    # The per-worktree suite databases: ``second_brain_test_<suffix>``, and the bare name
    # (scratch through the ``_test`` suffix). key=value form, as in NOT_SCRATCH.
    "host=localhost port=5434 dbname=second_brain_test_abc",
    "host=localhost port=5434 dbname=second_brain_test",
    "postgresql://localhost:5434/foo_test",
]


@pytest.mark.parametrize("dsn", NOT_SCRATCH)
def test_prod_and_every_doubt_are_not_scratch(dsn: str) -> None:
    assert is_scratch_db(dsn) is False


@pytest.mark.parametrize("dsn", SCRATCH)
def test_a_named_scratch_database_off_the_prod_ports_is_scratch(dsn: str) -> None:
    assert is_scratch_db(dsn) is True


def test_a_prod_port_from_pgport_is_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGPORT", "55432")

    assert is_scratch_db("postgresql://brain:brain@localhost/scratch_test") is False


def test_the_prod_name_from_pgdatabase_is_prod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGDATABASE", "second_brain")

    assert is_scratch_db("postgresql://brain:brain@localhost:5434") is False


def test_a_suite_name_from_pgdatabase_off_the_prod_ports_is_scratch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PGDATABASE", "second_brain_test_abc")
    monkeypatch.setenv("PGPORT", "5434")

    assert is_scratch_db("postgresql://localhost") is True


def test_a_suite_name_from_pgdatabase_on_a_prod_pgport_is_prod(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PGDATABASE", "second_brain_test_abc")
    monkeypatch.setenv("PGPORT", "55432")

    assert is_scratch_db("postgresql://localhost") is False


def test_a_service_from_the_environment_is_not_scratch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGSERVICE", "synthetic")

    assert is_scratch_db("postgresql://brain:brain@localhost:5434/scratch_test") is False


@pytest.mark.parametrize(
    ("dsn", "expected"),
    [
        ("postgresql://brain:brain@localhost:55432/anything", True),
        ("postgresql://brain:brain@localhost:5434/second_brain", True),
        ("postgresql://brain:brain@localhost:5434/scratch_test", False),
    ],
)
def test_is_prod_target_is_the_demo_guard_rule(dsn: str, expected: bool) -> None:
    params = dsn_params(dsn)

    assert is_prod_target(effective_ports(params), effective_dbname(params)) is expected


def test_the_demo_database_name_reads_as_scratch_off_the_prod_ports() -> None:
    """The sandbox's own name, from the leaf, is scratch off prod's ports, never on them."""
    from brain import demo_identity

    demo = demo_identity.DEMO_DB_NAME

    assert is_scratch_db(f"postgresql://brain:brain@localhost:55433/{demo}") is True
    assert is_scratch_db(f"postgresql://brain:brain@localhost:55432/{demo}") is False


def test_db_identity_reads_the_demo_name_from_the_leaf_not_a_copy() -> None:
    """``db_identity`` holds no copy of the demo's database name: it uses the leaf's object.

    A restated literal could drift from ``brain.demo_identity`` unnoticed; the source scan
    catches one even when it happens to be spelled the same today.
    """
    import inspect

    from brain import db_identity, demo_identity

    source = inspect.getsource(db_identity)

    assert db_identity.DEMO_DB_NAME is demo_identity.DEMO_DB_NAME
    assert repr(demo_identity.DEMO_DB_NAME) not in source
    assert f'"{demo_identity.DEMO_DB_NAME}"' not in source


def test_the_demo_identity_leaf_imports_nothing() -> None:
    """``brain.demo_identity`` stays import-free, so ``db_identity`` importing it cannot cycle."""
    import ast
    import inspect

    from brain import demo_identity

    tree = ast.parse(inspect.getsource(demo_identity))

    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Import | ast.ImportFrom)]
