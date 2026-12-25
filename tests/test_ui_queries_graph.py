"""`brain.ui.queries_graph` and `graph_data(exclude_drafts=)` — the Graph tab's reads.

Rows are seeded with direct SQL (the ``test_ui_routes_graph.py`` pattern), so a
row's draft flag and sensitivity are stated where the assertion reads them.
All ids, titles, paths and tags are synthetic.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from brain.sensitivity import CONFIDENTIAL
from brain.ui import queries_graph
from brain.ui.queries_graph import GraphSnapshotError
from brain.vault.graph import graph_data

OPEN = "a1000000-0000-4000-8000-000000000001"
NEAR = "a1000000-0000-4000-8000-000000000002"
FAR = "a1000000-0000-4000-8000-000000000003"
DRAFT = "a1000000-0000-4000-8000-000000000004"
SEALED = "a1000000-0000-4000-8000-000000000005"
LONE = "a1000000-0000-4000-8000-000000000006"
INGESTED = "a1000000-0000-4000-8000-000000000007"


def _doc(
    conn: psycopg.Connection[Any],
    doc_id: str,
    title: str,
    *,
    kind: str = "vault",
    vault_path: str | None = None,
    draft: bool = False,
    sensitivity: str = "normal",
    tags: list[str] | None = None,
    content_type: str = "note",
) -> str:
    conn.execute(
        """
        INSERT INTO documents
          (id, title, content, content_hash, content_type, kind, vault_path,
           draft, sensitivity, tags)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            doc_id,
            title,
            f"body of {title}",
            f"hash-{doc_id}",
            content_type,
            kind,
            vault_path if vault_path is not None else f"notes/{doc_id}.md",
            draft,
            sensitivity,
            tags or [],
        ),
    )
    return doc_id


def _link(conn: psycopg.Connection[Any], src: str, dst: str) -> None:
    conn.execute(
        "INSERT INTO links (src_document_id, dst_document_id, link_text, link_kind,"
        " display_text) VALUES (%s, %s, %s, 'wiki', NULL)",
        (src, dst, "[[x]]"),
    )


def _derived(conn: psycopg.Connection[Any], a: str, b: str) -> None:
    lo, hi = sorted((a, b))
    conn.execute(
        "INSERT INTO derived_links (src_document_id, dst_document_id, rule, evidence,"
        " weight) VALUES (%s, %s, 'shared_participant', %s::jsonb, 0.4)",
        (lo, hi, json.dumps({"shared_count": 2})),
    )


# ------------------------------------------------- graph_data(exclude_drafts) --


def test_rooted_bfs_never_crosses_a_draft(test_db: psycopg.Connection[Any]) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, DRAFT, "Unpublished Draft", draft=True)
    _doc(test_db, FAR, "Budget Review")
    _link(test_db, OPEN, DRAFT)
    _link(test_db, DRAFT, FAR)

    gated = graph_data(
        test_db, root=OPEN, depth=3, include_ingested=True, exclude_drafts=True
    )
    ungated = graph_data(test_db, root=OPEN, depth=3, include_ingested=True)

    assert {n.document_id for n in gated.nodes} == {OPEN}
    assert gated.edges == []
    # Anti-vacuity: without the flag the draft is the bridge to FAR.
    assert {n.document_id for n in ungated.nodes} == {OPEN, DRAFT, FAR}


def test_whole_graph_drops_drafts_and_their_edges(test_db: psycopg.Connection[Any]) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, DRAFT, "Unpublished Draft", draft=True)
    _doc(test_db, LONE, "Lone Note")
    _link(test_db, OPEN, DRAFT)
    _derived(test_db, OPEN, DRAFT)

    graph = graph_data(test_db, include_ingested=True, exclude_drafts=True)

    assert {n.document_id for n in graph.nodes} == {OPEN, LONE}
    assert graph.edges == []


def test_exclude_drafts_composes_with_the_confidential_gate(
    test_db: psycopg.Connection[Any],
) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, DRAFT, "Unpublished Draft", draft=True)
    _doc(test_db, SEALED, "Sealed Memo", sensitivity=CONFIDENTIAL)

    graph = graph_data(
        test_db, include_ingested=True, exclude_drafts=True, exclude_confidential=True
    )

    assert {n.document_id for n in graph.nodes} == {OPEN}


# ---------------------------------------------------- graph_node_attributes --


def test_node_attributes_carry_the_wire_fields(test_db: psycopg.Connection[Any]) -> None:
    source_id = test_db.execute(
        "INSERT INTO sources (kind, external_id) VALUES ('slack', 'synthetic-1') RETURNING id"
    ).fetchone()
    assert source_id is not None
    _doc(
        test_db,
        INGESTED,
        "Channel Digest",
        kind="ingested",
        vault_path="",
        tags=["planning", "ops"],
        content_type="thread",
    )
    test_db.execute(
        "UPDATE documents SET vault_path = NULL, source_id = %s,"
        " ingested_at = %s WHERE id = %s",
        (source_id[0], datetime(2026, 11, 2, 12, tzinfo=UTC), INGESTED),
    )

    attrs = queries_graph.graph_node_attributes(
        test_db, [INGESTED], exclude_confidential=True
    )

    row = attrs[INGESTED]
    assert row.vault_path is None
    assert row.source == "slack"
    assert row.tags == ("planning", "ops")
    assert row.content_type == "thread"
    assert row.date is not None and row.date.date().isoformat() == "2026-11-02"
    assert row.sensitivity == "normal"


@pytest.mark.parametrize("strict", [True, False])
def test_node_attributes_never_return_a_draft(
    test_db: psycopg.Connection[Any], strict: bool
) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, DRAFT, "Unpublished Draft", draft=True)

    attrs = queries_graph.graph_node_attributes(
        test_db, [OPEN, DRAFT], exclude_confidential=strict
    )

    assert set(attrs) == {OPEN}


def test_node_attributes_gate_confidential_only_under_the_strict_lens(
    test_db: psycopg.Connection[Any],
) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, SEALED, "Sealed Memo", sensitivity=CONFIDENTIAL)

    strict = queries_graph.graph_node_attributes(
        test_db, [OPEN, SEALED], exclude_confidential=True
    )
    permissive = queries_graph.graph_node_attributes(
        test_db, [OPEN, SEALED], exclude_confidential=False
    )

    assert set(strict) == {OPEN}
    assert set(permissive) == {OPEN, SEALED}
    assert permissive[SEALED].sensitivity == CONFIDENTIAL


def test_node_attributes_of_no_ids_is_empty(test_db: psycopg.Connection[Any]) -> None:
    assert queries_graph.graph_node_attributes(test_db, [], exclude_confidential=True) == {}


# ------------------------------------------------------------- corpus_flags --


def test_an_isolated_note_still_sees_that_the_vault_has_links(
    test_db: psycopg.Connection[Any],
) -> None:
    _doc(test_db, LONE, "Lone Note")
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, NEAR, "Vendor Evaluation")
    _link(test_db, OPEN, NEAR)

    assert queries_graph.corpus_flags(test_db, exclude_confidential=True) == (True, False)


def test_links_only_between_withheld_documents_do_not_count(
    test_db: psycopg.Connection[Any],
) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, SEALED, "Sealed Memo", sensitivity=CONFIDENTIAL)
    _doc(test_db, DRAFT, "Unpublished Draft", draft=True)
    _link(test_db, SEALED, DRAFT)
    _link(test_db, OPEN, DRAFT)
    _derived(test_db, SEALED, DRAFT)
    _derived(test_db, OPEN, DRAFT)

    assert queries_graph.corpus_flags(test_db, exclude_confidential=True) == (False, False)


def test_a_confidential_endpoint_counts_under_the_permissive_lens_only(
    test_db: psycopg.Connection[Any],
) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, SEALED, "Sealed Memo", sensitivity=CONFIDENTIAL)
    _derived(test_db, OPEN, SEALED)

    assert queries_graph.corpus_flags(test_db, exclude_confidential=True) == (False, False)
    assert queries_graph.corpus_flags(test_db, exclude_confidential=False) == (True, True)


def test_a_derived_edge_alone_sets_both_flags(test_db: psycopg.Connection[Any]) -> None:
    _doc(test_db, OPEN, "Planning Sync")
    _doc(test_db, NEAR, "Vendor Evaluation")
    _derived(test_db, OPEN, NEAR)

    assert queries_graph.corpus_flags(test_db, exclude_confidential=True) == (True, True)


# --------------------------------------------------------------- root_state --


def test_root_state_reads_sensitivity_and_draft(test_db: psycopg.Connection[Any]) -> None:
    _doc(test_db, DRAFT, "Unpublished Draft", draft=True)
    _doc(test_db, SEALED, "Sealed Memo", sensitivity=CONFIDENTIAL)

    assert queries_graph.root_state(test_db, DRAFT) == ("normal", True)
    assert queries_graph.root_state(test_db, SEALED) == (CONFIDENTIAL, False)
    assert queries_graph.root_state(test_db, FAR) is None


# ----------------------------------------------------------- graph_snapshot --


def test_graph_snapshot_is_repeatable_read_and_restores_autocommit(
    test_db: psycopg.Connection[Any],
) -> None:
    assert test_db.autocommit is True

    with queries_graph.graph_snapshot(test_db):
        level = test_db.execute("SELECT current_setting('transaction_isolation')").fetchone()
        read_only = test_db.execute(
            "SELECT current_setting('transaction_read_only')"
        ).fetchone()

    assert level == ("repeatable read",)
    assert read_only == ("on",)
    assert test_db.autocommit is True
    assert test_db.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


def test_graph_snapshot_inside_an_open_transaction_raises_and_runs_nothing(
    test_db: psycopg.Connection[Any],
) -> None:
    ran: list[str] = []
    with test_db.transaction():
        test_db.execute("SELECT 1")
        with pytest.raises(GraphSnapshotError), queries_graph.graph_snapshot(test_db):
            ran.append("body")
        level = test_db.execute("SELECT current_setting('transaction_isolation')").fetchone()

    assert ran == []
    assert level == ("read committed",), "the open transaction was left untouched"
