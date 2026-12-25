"""`brain demo` — zero-Ollama taste test over a synthetic Larkspur corpus.

Orchestration core for the demo experience: load the packaged synthetic
corpus, provision an isolated throwaway Postgres (stock ``pgvector`` image, a
Docker named volume, NEVER the prod container), seed it deterministically with
:class:`~brain.demo.embedder.DemoEmbedder` (no Ollama), run FTS-only hybrid
search, and tear the whole thing down.

The isolation contract is binding (see the module constants): a dedicated
compose project / container / database / named volume, and a hard guard
(:func:`_assert_not_demo_prod_db`) that refuses to operate against a prod
port (55432, or the historical 5433) on any host, or db ``second_brain``. The
Typer surface lives in
:mod:`brain.cli_demo`; this module owns the provision / seed / query / status /
teardown primitives it calls.
"""
from __future__ import annotations

import getpass
import importlib.resources
import json
import os
import socket
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg

from brain.db import connect, ensure_relational_embedding_columns, run_migrations

# Re-exported: defined in a light leaf so `brain ui` can recognise the sandbox
# without importing this package (brain/ui/demo_marker.py).
from brain.demo_identity import DEFAULT_DEMO_PORT as DEFAULT_DEMO_PORT
from brain.demo_identity import DEMO_DB_NAME as DEMO_DB_NAME
from brain.errors import BrainError, DemoError
from brain.ingest import ExtractedDoc, ingest_document
from brain.queries import finalize_embedding_index
from brain.search import SearchResult, hybrid_search

from .embedder import DemoEmbedder

# --- Isolation contract (binding) ------------------------------------------
# A dedicated compose project + container + database + Docker NAMED VOLUME, on
# the stock pgvector image (NOT the custom AGE prod image). Nothing here may
# ever resolve to the prod container (port 55432, db ``second_brain``,
# ./data/postgres bind-mount) — the demo is a throwaway sandbox.
COMPOSE_PROJECT = "brain-demo"
CONTAINER_NAME = "second-brain-demo-postgres"
DEMO_IMAGE = "pgvector/pgvector:pg16"
DEMO_VOLUME = "brain-demo-pgdata"
DEMO_DB_USER = "brain"
DEMO_DB_PASSWORD = "brain"  # noqa: S105 — throwaway local sandbox credential

# Where the generated compose file is materialized (a throwaway dir under the
# user's home — never the repo, never $BRAIN_HOME prod state).
DEMO_HOME = Path.home() / ".brain-demo"
COMPOSE_FILENAME = "docker-compose.yml"

# Prod-safety guard values. ``tests/conftest.py`` keeps its own copy on purpose:
# the test suite's guard must not depend on the code under test.
_PROD_PORTS = frozenset({5433, 55432})
_PROD_DB_NAME = "second_brain"
#: libpq's port when neither the DSN nor ``PGPORT`` names one.
_LIBPQ_DEFAULT_PORT = 5432

# How long to wait for the freshly-provisioned container to accept connections.
_PROVISION_READY_TIMEOUT_S = 30.0
_PROVISION_POLL_INTERVAL_S = 0.5
_SUBPROCESS_TIMEOUT_S = 120


@dataclass(frozen=True)
class SeedReport:
    """Outcome of :func:`seed_demo`.

    ``ingested`` counts newly-created documents, ``skipped`` counts content-hash
    /source dedup no-ops (a re-seed reports every doc skipped). ``total`` is the
    corpus size — ``ingested + skipped`` on a clean seed.
    """

    ingested: int
    skipped: int
    total: int


@dataclass(frozen=True)
class DemoStatus:
    """Snapshot of the demo sandbox for ``brain demo status``."""

    running: bool
    container: str
    database_url: str | None
    doc_count: int | None


def load_corpus() -> list[dict[str, Any]]:
    """Load the packaged synthetic corpus manifest (22 docs).

    Resolved via :func:`importlib.resources.files` so it works in both editable
    checkouts and pipx/wheel installs. Returns the raw record list exactly as
    authored in ``corpus/manifest.json``.
    """
    resource = importlib.resources.files("brain.demo") / "corpus" / "manifest.json"
    text = resource.read_text(encoding="utf-8")
    data = json.loads(text)
    if not isinstance(data, list):
        raise BrainError("demo corpus manifest must be a JSON list of records")
    return data


def demo_database_url(port: int) -> str:
    """Return the Postgres URL for the demo container at ``port``."""
    return (
        f"postgresql://{DEMO_DB_USER}:{DEMO_DB_PASSWORD}"
        f"@localhost:{port}/{DEMO_DB_NAME}"
    )


def _dsn_params(database_url: str) -> dict[str, str]:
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


def _effective_ports(params: dict[str, str]) -> list[int]:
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


def _effective_dbname(params: dict[str, str]) -> str:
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


def _assert_service_leaves_nothing_hidden(params: dict[str, str]) -> None:
    """Refuse a service unless the DSN gives every port and the dbname explicitly."""
    ports = params.get("port", "").split(",")
    if params.get("dbname") and all(entry.strip() for entry in ports):
        return
    raise BrainError(
        "REFUSING to run `brain demo` through a pg_service.conf service that "
        "supplies the port or database: the prod guard cannot see those. Give "
        "--database-url an explicit port and dbname (they override the service)."
    )


def _assert_not_demo_prod_db(database_url: str) -> None:
    """Refuse to operate against the prod database.

    Resolves the DSN the way libpq will — :func:`psycopg.conninfo.conninfo_to_dict`
    for URL, query-string, percent-encoded and key=value forms, then the
    ``PGPORT`` / ``PGDATABASE`` / user-name defaults for what the DSN leaves
    out — and refuses when ANY port it may connect to is a prod port (55432
    current, 5433 historical), whatever the host, or the database is
    ``second_brain``. The host is deliberately not consulted: ``127.1``,
    ``localhost.``, ``[::ffff:127.0.0.1]`` and ``host.docker.internal`` all
    reach this machine's 55432, and no list of local spellings is complete.

    A ``service=`` (or ``PGSERVICE``) fills whatever the DSN leaves out from
    ``pg_service.conf``, where this check cannot see it, so it is refused
    unless the DSN itself names every port and the dbname — explicit DSN values
    override the service file, so those are the values libpq will use, and they
    are checked like any other. Every demo primitive that opens a connection
    calls this first, so a mis-pointed ``--database-url`` can never seed /
    query / drop prod data.
    """
    params = _dsn_params(database_url)
    if params.get("service") or os.environ.get("PGSERVICE"):
        _assert_service_leaves_nothing_hidden(params)
    ports = _effective_ports(params)
    dbname = _effective_dbname(params)
    if dbname == _PROD_DB_NAME or any(port in _PROD_PORTS for port in ports):
        raise BrainError(
            "REFUSING to run `brain demo` against what looks like the PROD "
            f"database (port(s) {ports} db={dbname!r}). The demo must only ever "
            f"touch its own throwaway container (db {DEMO_DB_NAME!r}, named "
            f"volume {DEMO_VOLUME!r}). Fix --database-url so it does not point "
            "at prod."
        )


def _record_to_doc(record: dict[str, Any]) -> ExtractedDoc:
    """Project a manifest record onto an :class:`ExtractedDoc` for ingest.

    Promotable metadata (``date`` → ``sent_at``, ``participants``,
    ``duration_min``, ``thread_id``) rides in ``metadata`` and is picked up by
    the ingest pipeline's column-promotion. ``None`` / empty values are omitted
    so promotion skips them cleanly. Demo docs are never file-backed, so
    ``source_path`` stays ``None`` (dedup is by ``(source, external_id)``).
    """
    metadata: dict[str, Any] = {"date": record["date"]}
    participants = record.get("participants") or []
    if participants:
        metadata["participants"] = list(participants)
    duration = record.get("duration_min")
    if duration is not None:
        metadata["duration_min"] = duration
    thread_id = record.get("thread_id")
    if thread_id:
        metadata["thread_id"] = thread_id
    return ExtractedDoc(
        title=record["title"],
        content=record["body"],
        content_type=record["content_type"],
        source_path=None,
        metadata=metadata,
    )


def seed_demo(database_url: str, *, with_embeddings: bool = False) -> SeedReport:
    """Ingest the full synthetic corpus into ``database_url``.

    Reconciles ``chunks.embedding`` to :class:`DemoEmbedder`'s dim first (so the
    demo runs regardless of the schema's shipped default dim), then ingests all
    22 docs with the deterministic embedder — no Ollama, no enrichment, no graph
    sync, no vault mirror. Idempotent: a re-seed dedups on ``(source,
    external_id)`` and reports every doc skipped.

    ``with_embeddings=True`` additionally finalizes the embedding column (NOT
    NULL + HNSW cosine index) so the vector leg of hybrid search is exercised;
    the default leaves the column unindexed since the demo query path is
    FTS-only.
    """
    _assert_not_demo_prod_db(database_url)
    embedder = DemoEmbedder()
    corpus = load_corpus()
    ingested = 0
    skipped = 0
    with connect(database_url) as conn:
        conn.autocommit = True
        ensure_relational_embedding_columns(conn, embedder)
        for record in corpus:
            result = ingest_document(
                conn,
                embedder=embedder,
                doc=_record_to_doc(record),
                source_kind=record["source"],
                source_external_id=record["external_id"],
                tags=list(record.get("tags") or []),
                enrich=False,
                enricher=None,
                vault_root=None,
                graph_syncer=None,
            )
            if result.created:
                ingested += 1
            else:
                skipped += 1
        if with_embeddings:
            finalize_embedding_index(conn, embedder)
    return SeedReport(ingested=ingested, skipped=skipped, total=len(corpus))


def query_demo(
    database_url: str,
    query: str,
    *,
    limit: int = 5,
    source: str | None = None,
    tag: str | None = None,
    person: str | None = None,
    after: datetime | None = None,
    with_embeddings: bool = False,
) -> list[SearchResult]:
    """Run hybrid search over the seeded demo corpus.

    FTS-only by default (``with_embeddings=False`` → ``fts_only=True``): no
    query embedding, fully deterministic, zero Ollama. ``person`` is resolved
    directly to a lowercased participant key (the demo has no directory layer),
    matching the case-insensitive participant overlap the search SQL applies.
    """
    _assert_not_demo_prod_db(database_url)
    embedder = DemoEmbedder()
    person_keys = [person.strip().lower()] if person else None
    with connect(database_url) as conn:
        conn.autocommit = True
        return hybrid_search(
            conn,
            embedder=embedder,
            query=query,
            limit=limit,
            source_kind=source,
            tag=tag,
            fts_only=not with_embeddings,
            person_keys=person_keys,
            person_display_name=person,
            after=after,
        )


# --- Docker / provisioning primitives --------------------------------------
# All Docker access funnels through :func:`_run` so tests can mock the single
# subprocess boundary (CLAUDE.md rule 13: subprocess-boundary mocks are fine).


def _run(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a subprocess, capturing output. The single mocked Docker boundary."""
    return subprocess.run(
        args,
        check=check,
        capture_output=True,
        text=True,
        timeout=_SUBPROCESS_TIMEOUT_S,
    )


def _run_docker(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a docker command (check=True), translating failures into ``DemoError``.

    Mirrors the boundary translation in :class:`brain.audio.TtsCommandRunner`: a
    missing binary, a dead daemon, or a timeout surfaces as a single actionable
    :class:`DemoError` carrying Docker's own stderr — never a raw traceback that
    escapes the CLI's ``except BrainError`` catch.
    """
    try:
        return _run(args)
    except FileNotFoundError as exc:
        raise DemoError(
            "Docker CLI not found while starting the demo container — install "
            "Docker, or pass --database-url <postgres-url> to seed an existing "
            "empty database."
        ) from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip() or "<no stderr captured>"
        raise DemoError(
            f"Docker failed to start the demo container (exit {exc.returncode}). "
            f"Is the Docker daemon running?\n{detail}"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise DemoError(
            f"Docker timed out after {exc.timeout:.0f}s while starting the demo "
            "container. Check that the Docker daemon is responsive."
        ) from exc


def _compose_file_text(port: int) -> str:
    """Render the minimal demo compose file (stock image, named volume)."""
    return (
        "services:\n"
        "  postgres:\n"
        f"    image: {DEMO_IMAGE}\n"
        f"    container_name: {CONTAINER_NAME}\n"
        "    environment:\n"
        f"      POSTGRES_USER: {DEMO_DB_USER}\n"
        f"      POSTGRES_PASSWORD: {DEMO_DB_PASSWORD}\n"
        f"      POSTGRES_DB: {DEMO_DB_NAME}\n"
        "    ports:\n"
        f'      - "{port}:5432"\n'
        "    volumes:\n"
        f"      - {DEMO_VOLUME}:/var/lib/postgresql/data\n"
        "volumes:\n"
        f"  {DEMO_VOLUME}:\n"
    )


def _write_compose_file(port: int) -> Path:
    """Materialize the compose file under :data:`DEMO_HOME`; return its path."""
    DEMO_HOME.mkdir(parents=True, exist_ok=True)
    path = DEMO_HOME / COMPOSE_FILENAME
    path.write_text(_compose_file_text(port), encoding="utf-8")
    return path


def _port_is_free(port: int) -> bool:
    """True iff ``port`` can be bound on localhost (nothing else listening)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def resolve_port(start: int, *, attempts: int = 20) -> int:
    """Return ``start`` or the next free port above it (auto-bump on collision)."""
    for candidate in range(start, start + attempts):
        if _port_is_free(candidate):
            return candidate
    raise BrainError(
        f"no free port found in [{start}, {start + attempts}) for the demo container"
    )


def _wait_until_ready(database_url: str) -> None:
    """Poll the provisioned container until it accepts connections (≤30s)."""
    deadline = time.monotonic() + _PROVISION_READY_TIMEOUT_S
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with connect(database_url) as conn:
                conn.execute("SELECT 1")
            return
        except Exception as exc:  # noqa: BLE001 — retry any connection failure
            last_error = exc
            time.sleep(_PROVISION_POLL_INTERVAL_S)
    raise BrainError(
        f"demo Postgres did not become ready within "
        f"{_PROVISION_READY_TIMEOUT_S:.0f}s: {last_error}"
    )


def provision(port: int) -> str:
    """Bring up the isolated demo Postgres and migrate it; return its URL.

    Writes the minimal compose file, ``docker compose -p brain-demo up -d`` on
    the stock pgvector image + named volume, waits for readiness, then applies
    the relational migrations and reconciles ``chunks.embedding`` to the demo
    embedder's dim. Graph/AGE is never bootstrapped — the stock image has no
    AGE, and the demo query path never needs it.
    """
    database_url = demo_database_url(port)
    _assert_not_demo_prod_db(database_url)
    _write_compose_file(port)
    _run_docker(
        [
            "docker", "compose",
            "-p", COMPOSE_PROJECT,
            "-f", str(DEMO_HOME / COMPOSE_FILENAME),
            "up", "-d",
        ]
    )
    _wait_until_ready(database_url)
    with connect(database_url) as conn:
        conn.autocommit = True
        run_migrations(conn)
        ensure_relational_embedding_columns(conn, DemoEmbedder())
    return database_url


def _container_running() -> bool:
    """True iff the demo container is up (``docker ps`` names it)."""
    try:
        result = _run(
            [
                "docker", "ps",
                "--filter", f"name={CONTAINER_NAME}",
                "--format", "{{.Names}}",
            ],
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return CONTAINER_NAME in result.stdout.split()


def _count_documents(database_url: str) -> int | None:
    """Return the demo corpus doc count, or ``None`` if the DB is unreachable."""
    try:
        with connect(database_url) as conn:
            row = conn.execute("SELECT count(*) FROM documents").fetchone()
        return int(row[0]) if row is not None else None
    except Exception:  # noqa: BLE001 — status is best-effort; unreachable → None
        return None


def status(port: int = DEFAULT_DEMO_PORT) -> DemoStatus:
    """Report whether the demo sandbox is running + its doc count."""
    running = _container_running()
    url = demo_database_url(port) if running else None
    doc_count = _count_documents(url) if url is not None else None
    return DemoStatus(
        running=running,
        container=CONTAINER_NAME,
        database_url=url,
        doc_count=doc_count,
    )


def teardown() -> None:
    """Destroy the demo sandbox: ``docker compose -p brain-demo down -v``.

    ``down -v`` removes the named volume too, so nothing of the demo survives.
    Only ever targets the ``brain-demo`` compose project — never prod (a
    separate project on a bind-mount that ``down -v`` cannot reach anyway).

    ``check=False`` already tolerates a non-zero ``down`` (nothing to remove),
    but a missing Docker binary (``FileNotFoundError``) or a hung daemon
    (``TimeoutExpired``) would still escape — translate those into a clean
    :class:`DemoError` so the CLI reports gracefully instead of tracebacking.
    """
    compose_file = DEMO_HOME / COMPOSE_FILENAME
    args = ["docker", "compose", "-p", COMPOSE_PROJECT]
    if compose_file.is_file():
        args += ["-f", str(compose_file)]
    args += ["down", "-v"]
    try:
        _run(args, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise DemoError(
            f"Docker was unavailable while tearing down the demo sandbox: {exc}. "
            "If Docker isn't installed there is nothing to tear down."
        ) from exc
