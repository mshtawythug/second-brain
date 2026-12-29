"""The Graph tab's reads (spec U2-02 §2.3): attributes, corpus flags, root state, snapshot.

A sibling of :mod:`brain.ui.queries`, so that module stays under the 800-line
ceiling and no wave-2 PR edits it. The layering rule in :mod:`brain.ui` names both.

Every read here applies the draft gate as the literal ``d.draft = FALSE`` (the F6
grep pattern, ``docs/audits/f6-residue-audit.md``) and, under the strict lens, the
sensitivity predicate in the same statement. The strict/permissive pairs are
frozen strings, the :mod:`brain.vault.graph` idiom, so no ``%s`` sits inside a
shared fragment.

The three reads plus :func:`brain.vault.graph.graph_data` run inside
:func:`graph_snapshot`, one REPEATABLE READ transaction, so the graph, its
attributes and its flags describe one moment of the corpus.

NO GRAPH SURFACE MAY TRIGGER A BUILD (spec §6.5): plain SELECTs only.
"""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg

from ..errors import BrainError
from ..sensitivity import not_confidential_sql
from .graph_payload import NodeAttributes


class GraphSnapshotError(BrainError):
    """``graph_snapshot`` was entered on a connection already inside a transaction.

    There ``conn.transaction()`` would open a SAVEPOINT, and ``SET TRANSACTION``
    would fail or do nothing, so the reads would not share one snapshot.
    """


_NODE_ATTRS_SELECT = """
        SELECT d.id::text, d.vault_path, s.kind, d.tags,
               COALESCE(d.doc_date, d.ingested_at), d.content_type, d.sensitivity
        FROM documents d
        LEFT JOIN sources s ON s.id = d.source_id
        WHERE d.id = ANY(%s::uuid[])
          AND d.draft = FALSE
"""
#: Permissive half: chosen only when the route passes ``exclude_confidential=False``,
#: i.e. ``serve_confidential_titles`` is on (the titles lens: the owner chose to
#: list confidential titles). It still never returns a draft.
_NODE_ATTRS_SQL_ANY = _NODE_ATTRS_SELECT
_NODE_ATTRS_SQL = f"{_NODE_ATTRS_SELECT}          AND {not_confidential_sql('d')}\n"


def _pair_gate(alias: str, *, exclude_confidential: bool) -> str:
    gate = f"{alias}.draft = FALSE"
    if exclude_confidential:
        gate += f" AND {not_confidential_sql(alias)}"
    return gate


def _edge_exists(table: str, *, exclude_confidential: bool) -> str:
    """EXISTS over one link table whose BOTH endpoints pass the gates."""
    return (
        f"EXISTS (SELECT 1 FROM {table} e"
        " JOIN documents a ON a.id = e.src_document_id"
        " JOIN documents b ON b.id = e.dst_document_id"
        f" WHERE {_pair_gate('a', exclude_confidential=exclude_confidential)}"
        f" AND {_pair_gate('b', exclude_confidential=exclude_confidential)})"
    )


#: Frozen at import, one per lens. ``links`` or ``derived_links`` → linked;
#: ``derived_links`` alone → derived built.
_CORPUS_FLAGS_SQL = (
    f"SELECT {_edge_exists('links', exclude_confidential=True)}"
    f" OR {_edge_exists('derived_links', exclude_confidential=True)},"
    f" {_edge_exists('derived_links', exclude_confidential=True)}"
)
_CORPUS_FLAGS_SQL_ANY = (
    f"SELECT {_edge_exists('links', exclude_confidential=False)}"
    f" OR {_edge_exists('derived_links', exclude_confidential=False)},"
    f" {_edge_exists('derived_links', exclude_confidential=False)}"
)

_ROOT_STATE_SQL = "SELECT sensitivity, draft FROM documents WHERE id = %s"


def graph_node_attributes(
    conn: psycopg.Connection[Any],
    ids: Sequence[str],
    *,
    exclude_confidential: bool,
) -> dict[str, NodeAttributes]:
    """Listing attributes for ``ids``, keyed by id; a gated id has no entry.

    A missing entry is how the payload fails closed: the node and its edges are
    dropped (``graph_payload.build_payload``).
    """
    if not ids:
        return {}
    rows = conn.execute(
        _NODE_ATTRS_SQL if exclude_confidential else _NODE_ATTRS_SQL_ANY, (list(ids),)
    ).fetchall()
    return {
        str(r[0]): NodeAttributes(
            vault_path=r[1],
            source=r[2],
            tags=tuple(r[3] or ()),
            date=r[4],
            content_type=str(r[5]),
            sensitivity=str(r[6]),
        )
        for r in rows
    }


def corpus_flags(
    conn: psycopg.Connection[Any], *, exclude_confidential: bool
) -> tuple[bool, bool]:
    """``(corpus_linked, derived_built)`` over edges between browseable documents.

    Both endpoints are gated, so the flags cannot say that links exist only among
    withheld documents; corpus-level, so an isolated note still learns that the
    vault has links. Replaces the ungated ``queries.corpus_has_links`` on every
    graph route.
    """
    row = conn.execute(
        _CORPUS_FLAGS_SQL if exclude_confidential else _CORPUS_FLAGS_SQL_ANY
    ).fetchone()
    return (bool(row[0]), bool(row[1])) if row else (False, False)


def root_state(conn: psycopg.Connection[Any], document_id: str) -> tuple[str, bool] | None:
    """``(sensitivity, draft)`` of one document in one statement; ``None`` if absent."""
    row = conn.execute(_ROOT_STATE_SQL, (document_id,)).fetchone()
    return None if row is None else (str(row[0]), bool(row[1]))


@contextmanager
def graph_snapshot(conn: psycopg.Connection[Any]) -> Iterator[psycopg.Connection[Any]]:
    """One REPEATABLE READ, READ ONLY transaction on an idle connection.

    The UI connection is autocommit, so ``conn.transaction()`` issues an explicit
    ``BEGIN``; ``SET TRANSACTION`` must be its first statement (Postgres refuses
    it after any query). ``autocommit`` and ``isolation_level`` are never touched,
    so the connection is exactly as it was afterwards.
    """
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise GraphSnapshotError(
            "graph_snapshot needs an idle connection; it was inside a transaction"
        )
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield conn


def limit_workbench_read(conn: psycopg.Connection[Any]) -> None:
    """Bound reads to five seconds per statement inside the snapshot only."""
    conn.execute("SET LOCAL statement_timeout = '5s'")
