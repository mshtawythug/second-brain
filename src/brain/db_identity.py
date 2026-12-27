"""Which database a DSN names, resolved as libpq will, and whether it is prod or scratch.

Moved out of :mod:`brain.demo` (GWS-T1) so the demo's prod guard and the krisp
directory-refresh skip (:func:`brain.gws.krisp_refresh_runner`) share one prod
detector, :func:`is_prod_target`. The DSN helpers are the demo's, moved with their
bodies unchanged and made public; their messages name ``--database-url`` because
the demo guard is the caller that surfaces them.
:func:`is_scratch_db` never surfaces them: any doubt reads as "not scratch".

``tests/conftest.py`` keeps its own copy of the prod values on purpose: the test
suite's guard must not depend on the code under test.
"""
from __future__ import annotations

import getpass
import os

import psycopg

from brain.demo_identity import DEMO_DB_NAME
from brain.errors import BrainError

#: The prod database's ports (55432 current, 5433 historical) and name.
PROD_PORTS = frozenset({5433, 55432})
PROD_DB_NAME = "second_brain"
#: libpq's port when neither the DSN nor ``PGPORT`` names one.
_LIBPQ_DEFAULT_PORT = 5432


def dsn_params(database_url: str) -> dict[str, str]:
    """Parse ``database_url`` exactly as libpq will, or raise :class:`BrainError`.

    The message never quotes the DSN, which can carry a password.
    """
    try:
        params = psycopg.conninfo.conninfo_to_dict(database_url)
    except psycopg.ProgrammingError as exc:
        raise BrainError(
            "--database-url is not a valid PostgreSQL connection string "
            "(URL or key=value form)."
        ) from exc
    return {key: str(value) for key, value in params.items() if value is not None}


def effective_ports(params: dict[str, str]) -> list[int]:
    """Every port libpq may connect to: one per entry of a multi-host list.

    An absent or empty entry falls back to ``PGPORT``, then libpq's 5432.
    """
    fallback = os.environ.get("PGPORT") or str(_LIBPQ_DEFAULT_PORT)
    entries = params.get("port", "").split(",")
    ports: list[int] = []
    for entry in entries:
        text = entry.strip() or fallback
        try:
            ports.append(int(text))
        except ValueError as exc:
            raise BrainError(
                "--database-url (or PGPORT) names a port that is not a number."
            ) from exc
    return ports


def effective_dbname(params: dict[str, str]) -> str:
    """The database libpq will open: dbname, then PGDATABASE, then the user name."""
    explicit = params.get("dbname") or os.environ.get("PGDATABASE")
    if explicit:
        return explicit
    user = params.get("user") or os.environ.get("PGUSER")
    if user:
        return user
    try:
        return getpass.getuser()
    except (OSError, KeyError):  # no login name resolvable: libpq would fail too
        return ""


#: The names a scratch database carries: the test instances' ``*_test``, the
#: per-worktree suite databases' ``second_brain_test_<suffix>`` (below), and the
#: ``brain demo`` sandbox's database (:data:`brain.demo_identity.DEMO_DB_NAME`, read
#: from that import-free leaf because ``brain.demo`` itself imports this module).
_SCRATCH_DB_SUFFIX = "_test"
#: The per-worktree suite databases are named ``second_brain_test_<suffix>``, which
#: does not end in ``_test``. Matched exactly as this name or this name plus ``_``,
#: never as a bare prefix, so ``second_brain_testing`` is not scratch.
_SCRATCH_DB_PREFIX = "second_brain_test"


def is_prod_target(ports: list[int], dbname: str) -> bool:
    """The one prod rule: ANY port is a prod port, on any host, or the database is prod's.

    The host is deliberately not consulted: ``127.1``, ``localhost.`` and
    ``host.docker.internal`` all reach this machine's 55432.
    """
    return dbname == PROD_DB_NAME or any(port in PROD_PORTS for port in ports)


def is_scratch_db(database_url: str) -> bool:
    """True only for a database that positively reads as scratch and cannot be prod.

    Every condition must hold: the DSN parses; no ``service`` (in the DSN or
    ``PGSERVICE``) can fill in fields this check cannot see; :func:`is_prod_target`
    is False; and the effective database name ends in ``_test``, is
    ``second_brain_test`` or starts with ``second_brain_test_``, or is the demo's.
    Any doubt returns False, so a caller that skips work for scratch databases can
    only ever skip it for one.
    """
    try:
        params = dsn_params(database_url)
        if params.get("service") or os.environ.get("PGSERVICE"):
            return False
        ports = effective_ports(params)
        dbname = effective_dbname(params)
    except BrainError:
        return False
    # Prod is checked first and wins whatever the name says.
    if is_prod_target(ports, dbname):
        return False
    return _is_scratch_name(dbname)


def _is_scratch_name(dbname: str) -> bool:
    """Whether ``dbname`` is a scratch name; :func:`is_scratch_db` checks prod first."""
    return (
        dbname in (_SCRATCH_DB_PREFIX, DEMO_DB_NAME)
        or dbname.endswith(_SCRATCH_DB_SUFFIX)
        or dbname.startswith(f"{_SCRATCH_DB_PREFIX}_")
    )
