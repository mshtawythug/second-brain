"""Whether a `brain ui` serves the `brain demo` sandbox: the `/api/health` `demo` marker.

PRM-D1. `scripts/ui_screens.py` takes screenshots only from a server reporting
`"demo": true`, so a loopback `brain ui` on the owner's real database can never be
captured by mistake. The marker FAILS CLOSED: it is true only when the database URL
itself names the demo database and the demo port, on every host it lists. Anything
libpq would fill in from elsewhere (``PGPORT``, ``PGDATABASE``, a service file) leaves
it false, because a value this check cannot see is a value it cannot vouch for.

A boolean, never the URL or any part of it: the health payload must not carry a DSN,
which can hold a password.
"""
from __future__ import annotations

from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict

from ..demo_identity import DEFAULT_DEMO_PORT, DEMO_DB_NAME


def is_demo_database(database_url: str) -> bool:
    """True only for an explicit `brain demo` sandbox URL (its dbname and its port)."""
    try:
        params = conninfo_to_dict(database_url)
    except ProgrammingError:
        return False
    if params.get("service"):
        return False
    if params.get("dbname") != DEMO_DB_NAME:
        return False
    ports = str(params.get("port") or "").split(",")
    return all(port.strip() == str(DEFAULT_DEMO_PORT) for port in ports)
