"""Time ``GET /api/graph`` on a generated 3,000-document test database (U2-02 §2.13, PR-S S9).

The server-time leg of the §2.13 budget (≤ 500 ms), beside ``measure_graph_view.py``'s
layout and pan legs. It seeds synthetic documents, wiki links and derived links into a
TEST database, times the real route through Starlette's test client (the same app the
UI serves, ``create_app``), prints the numbers for the PR body, and TRUNCATEs what it
seeded. No real data, no Ollama.

It refuses any database that is not a scratch test database: the name must start with
``second_brain_test``, the host and port must be explicit, and the port must not be
5433 or 55432. It TRUNCATEs
``documents`` and ``sources`` before and after, so never point it at anything you keep.

Usage::

    TEST_DATABASE_URL=postgresql://brain:brain@localhost:5434/second_brain_test_x \\
        python scripts/measure_graph_server.py [--docs 3000 --links 15000 --derived 1500]

GS-00: ``--shape clique`` seeds the synthetic clique+tag corpus instead
(``tests/graph_clique_fixture.py``: R2 cliques around one prolific participant,
half the corpus isolated, long-tailed tags) and times the global and rooted
routes in Backbone, Strong and All. Pass ``--shape clique --docs 2200``
to both scripts for the GS-08 baseline. Bytes refer to the actual JSON response
body, excluding HTTP headers. Timings exclude JSON decoding by the test client.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import random
import statistics
import sys
import tempfile
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

if TYPE_CHECKING:
    from tests.graph_clique_fixture import CliqueCorpus

TEST_DB_PREFIX = "second_brain_test"
#: The owner's database (55432) and the old production port (5433, still refused by
#: ``tests/conftest.py``).
PROD_PORTS = frozenset({5433, 55432})
RUNS = 7
SEED = 7


class NotATestDatabaseError(ValueError):
    """The URL does not name a scratch test database."""


def check_test_database(url: str) -> str:
    """Return ``url`` if it names a scratch test database, else raise.

    Parsed the way libpq parses it (``conninfo_to_dict``), so a ``?dbname=`` or
    ``?port=`` in the query string, a key=value DSN or a multi-host list cannot
    show one database to this check and connect to another (the bypass
    ``tests/conftest.py``'s ``_assert_dsn_not_prod`` closed for the suite). Every
    connection parameter the check relies on must be explicit, so ``PGHOST`` /
    ``PGPORT`` / ``PGDATABASE`` / a service file can never fill one in: exactly one
    host, one explicit port outside {5433, 55432}, and a ``second_brain_test*`` name.
    """
    from psycopg.conninfo import conninfo_to_dict

    if not url:
        raise NotATestDatabaseError("TEST_DATABASE_URL is not set")
    try:
        params = conninfo_to_dict(url)
    except Exception as exc:  # noqa: BLE001 - any parse failure refuses
        raise NotATestDatabaseError(f"unparseable database URL ({type(exc).__name__})") from exc
    if "service" in params:
        raise NotATestDatabaseError("refusing a service= DSN")
    host, port, name = (str(params.get(key) or "") for key in ("host", "port", "dbname"))
    if not host or "," in host or not port or "," in port:
        raise NotATestDatabaseError("needs exactly one explicit host and one explicit port")
    if not (port.isascii() and port.isdigit()) or int(port) in PROD_PORTS:
        raise NotATestDatabaseError(f"refusing port {port!r} (a production port)")
    if not name.startswith(TEST_DB_PREFIX):
        raise NotATestDatabaseError(f"refusing database {name!r}: not a {TEST_DB_PREFIX}* name")
    return url


def _seed(conn: Any, docs: int, links: int, derived: int) -> list[str]:
    rng = random.Random(SEED)
    ids = [str(uuid.UUID(int=rng.getrandbits(128), version=4)) for _ in range(docs)]
    conn.execute("TRUNCATE documents, sources CASCADE")
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO documents (id, title, content, content_hash, content_type, kind,"
            " vault_path, tags) VALUES (%s, %s, %s, %s, 'note', %s, %s, %s)",
            [(doc_id, f"Synthetic note {n}", "body", f"h-{doc_id}",
              "vault" if n % 4 else "ingested", f"folder{n % 12}/note-{n}.md", [f"tag{n % 30}"])
             for n, doc_id in enumerate(ids)],
        )
        wiki: set[tuple[str, str]] = set()
        while len(wiki) < links:
            a, b = rng.sample(ids, 2)
            wiki.add((a, b))
        cur.executemany(
            "INSERT INTO links (src_document_id, dst_document_id, link_text, link_kind,"
            " display_text) VALUES (%s, %s, '[[x]]', 'wiki', NULL)", sorted(wiki))
        pairs: set[tuple[str, str]] = set()
        while len(pairs) < derived:
            low, high = sorted(rng.sample(ids, 2))
            pairs.add((low, high))
        cur.executemany(
            "INSERT INTO derived_links (src_document_id, dst_document_id, rule, evidence, weight)"
            " VALUES (%s, %s, 'shared_participant', %s::jsonb, 0.4)",
            [(low, high, json.dumps({"shared_count": 2})) for low, high in sorted(pairs)])
    return ids


def _seed_clique(conn: Any, corpus: CliqueCorpus) -> str:
    """Seed the GS-00 clique+tag corpus; return its most-connected document (the rooted probe)."""
    conn.execute("TRUNCATE documents, sources CASCADE")
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO documents (id, title, content, content_hash, content_type, kind,"
            " vault_path, tags) VALUES (%s, %s, 'body', %s, 'note', 'vault', %s, %s)",
            [(doc_id, title, f"h-{doc_id}", f"meetings/note-{n}.md", list(tags))
             for n, (doc_id, title, tags)
             in enumerate(zip(corpus.ids, corpus.titles, corpus.tags, strict=True))],
        )
        cur.executemany(
            "INSERT INTO links (src_document_id, dst_document_id, link_text, link_kind,"
            " display_text) VALUES (%s, %s, '[[x]]', 'wiki', NULL)", corpus.wiki)
        cur.executemany(
            "INSERT INTO derived_links (src_document_id, dst_document_id, rule, evidence, weight)"
            " VALUES (%s, %s, 'shared_participant', %s::jsonb, 0.4)",
            [(low, high, json.dumps({"shared_count": count})) for low, high, count in corpus.r2])
    degree: Counter[str] = Counter()
    for low, high, _ in corpus.r2:
        degree.update((low, high))
    return min(degree, key=lambda doc_id: (-degree[doc_id], doc_id))


def _report(label: str, times: list[float], body: dict[str, Any], size: int) -> None:
    groups = ""
    if "communities" in body:
        sizes = [group["size"] for group in body["communities"]]
        groups = f"{len(sizes)} communities, largest {max(sizes, default=0)} of {sum(sizes)}; "
    print(f"{label}: {len(body['nodes'])} nodes, {len(body['edges'])} edges shipped, {size} bytes, "
          f"hidden_derived {body.get('hidden_derived', 'n/a')}, "
          f"truncated_edges {body.get('truncated_edges', 'n/a')}; "
          f"{groups}median {statistics.median(times) * 1000:.0f} ms (min {min(times) * 1000:.0f}, "
          f"max {max(times) * 1000:.0f})")


def _measure_clique(url: str, corpus: CliqueCorpus) -> None:
    import psycopg

    with psycopg.connect(url, autocommit=True, connect_timeout=5) as conn:
        docs = len(corpus.ids)
        try:
            hub = _seed_clique(conn, corpus)
            with tempfile.TemporaryDirectory() as vault:
                client = _client(url, Path(vault))
                for path in ("/api/graph", "/api/graph?derived=strong", "/api/graph?derived=all"):
                    _report(f"{path}, clique corpus of {docs} docs", *_time(client, path))
                for query in ("depth=3", "depth=3&derived=strong", "depth=3&derived=all"):
                    rooted = f"/api/notes/{hub}/graph?{query}"
                    _report(f"/api/notes/{{hub}}/graph?{query}", *_time(client, rooted))
        finally:
            conn.execute("TRUNCATE documents, sources CASCADE")


def _client(url: str, vault: Path) -> Any:
    import psycopg
    from starlette.testclient import TestClient

    from brain.config import Config
    from brain.ui.app import create_app
    from brain.ui.context import UiContext

    @contextlib.contextmanager
    def factory() -> Iterator[Any]:
        with psycopg.connect(url, autocommit=True, connect_timeout=5) as conn:
            yield conn

    ctx = UiContext(
        cfg=Config(database_url="postgresql://unused", vault_path=vault, embedder="none"),
        conn_factory=factory,
        embedder=cast(Any, None),  # the graph routes never embed
        search_fn=lambda *a, **k: [],
        allowed_origin="http://127.0.0.1:8765", logging_enabled=False,
    )
    return TestClient(create_app(ctx), base_url="http://127.0.0.1:8765")


def _time(client: Any, path: str) -> tuple[list[float], dict[str, Any], int]:
    times: list[float] = []
    body: dict[str, Any] = {}
    size = 0
    for _ in range(RUNS):
        started = time.perf_counter()
        response = client.get(path)
        times.append(time.perf_counter() - started)
        if response.status_code != 200:
            raise RuntimeError(f"{path} answered {response.status_code}")
        body = response.json()
        size = len(response.content)
    return times, body, size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--docs", type=int, default=3000)
    parser.add_argument("--links", type=int, default=15000)
    parser.add_argument("--derived", type=int, default=1500)
    parser.add_argument("--shape", choices=("random", "clique"), default="random")
    args = parser.parse_args(argv)
    try:
        url = check_test_database(os.environ.get("TEST_DATABASE_URL", ""))
    except NotATestDatabaseError as exc:
        print(f"measure_graph_server: {exc}", file=sys.stderr)
        return 2
    if args.shape == "clique":
        from tests.graph_clique_fixture import clique_corpus

        if not 2 <= args.docs <= 3000:
            parser.error("clique --docs must be between 2 and 3000")
        corpus = clique_corpus(n_docs=args.docs, seed=SEED)
        if not corpus.r2:
            parser.error("no shared-participant hub in this fixture; increase --docs")
        _measure_clique(url, corpus)
        return 0

    # The root probe uses ids[5]. Written pairs are directed, derived pairs
    # are undirected. Impossible requests would spin after truncating tables.
    if args.docs < 6:
        parser.error("random --docs must be at least 6")
    directed = args.docs * (args.docs - 1)
    if not 0 <= args.links <= directed:
        parser.error(f"--links must be between 0 and {directed}")
    if not 0 <= args.derived <= directed // 2:
        parser.error(f"--derived must be between 0 and {directed // 2}")
    import psycopg

    with psycopg.connect(url, autocommit=True, connect_timeout=5) as conn:
        ids = _seed(conn, args.docs, args.links, args.derived)
        try:
            with tempfile.TemporaryDirectory() as vault:
                client = _client(url, Path(vault))
                times, body, size = _time(client, "/api/graph")
                rooted, rbody, _ = _time(client, f"/api/notes/{ids[5]}/graph?depth=3")
        finally:
            conn.execute("TRUNCATE documents, sources CASCADE")
    print(f"/api/graph, {args.docs} docs / {args.links} links / {args.derived} derived: "
          f"{len(body['nodes'])} nodes, {len(body['edges'])} edges shipped; {size} bytes; "
          f"median {statistics.median(times) * 1000:.0f} ms (min {min(times) * 1000:.0f})")
    print(f"/api/notes/{{id}}/graph?depth=3: {len(rbody['nodes'])} nodes; "
          f"median {statistics.median(rooted) * 1000:.0f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
