"""PR-M (U2-03): ``vault_path`` and ``draft`` on ``BacklinkRow`` and ``GraphNode``.

The UI rail (PR-O) dedupes backlinks by document and labels folders and drafts,
so both blocks of :func:`brain.vault.graph.backlinks_for` (authored links and
derived partners) fill the two fields. ``None`` means "not filled", so a row
with ``draft`` ``None`` is a construction site that forgot them. Neither field
may reach ``brain graph --format json``.

A separate module because ``tests/test_graph_queries.py`` is over 800 lines;
its seeding helpers are reused. All fixtures are synthetic (CLAUDE.md r15).
"""
from __future__ import annotations

import json
from typing import Any

import psycopg
import pytest

from brain.vault.graph import GraphData, GraphNode, backlinks_for
from brain.vault.graph_format import to_json
from tests.test_graph_queries import _derived, _link, _make_doc

TARGET = "00000000-0000-0000-0000-0000000000a0"
AUTHOR_PUBLISHED = "00000000-0000-0000-0000-0000000000a1"
AUTHOR_DRAFT = "00000000-0000-0000-0000-0000000000a2"
PARTNER_PUBLISHED = "00000000-0000-0000-0000-0000000000a3"
PARTNER_DRAFT = "00000000-0000-0000-0000-0000000000a4"
INGESTED_PARTNER = "00000000-0000-0000-0000-0000000000a5"

PATHS = {
    TARGET: "notes/synthetic-target.md",
    AUTHOR_PUBLISHED: "notes/synthetic-author.md",
    AUTHOR_DRAFT: "drafts/synthetic-draft-author.md",
    PARTNER_PUBLISHED: "meetings/synthetic-partner.md",
    PARTNER_DRAFT: "meetings/synthetic-draft-partner.md",
}
DRAFTS = {AUTHOR_DRAFT, PARTNER_DRAFT}


@pytest.fixture
def linked(test_db: psycopg.Connection[Any]) -> psycopg.Connection[Any]:
    """A target with two authored backlinks and three derived partners.

    One authored and one derived source are drafts; one derived partner is an
    un-exported ingested row (no vault path), whose ``vault_path`` is a real
    ``None`` while its ``draft`` is still filled.
    """
    for doc_id, path in PATHS.items():
        _make_doc(test_db, doc_id=doc_id, title=f"Synthetic {doc_id[-2:]}", vault_path=path)
    _make_doc(test_db, doc_id=INGESTED_PARTNER, title="Synthetic Ingested", kind="ingested")
    test_db.execute(
        "UPDATE documents SET draft = TRUE WHERE id = ANY(%s::uuid[])", (sorted(DRAFTS),)
    )
    _link(test_db, src=AUTHOR_PUBLISHED, dst=TARGET, text="[[Synthetic a0]]")
    _link(test_db, src=AUTHOR_DRAFT, dst=TARGET, text="[[Synthetic a0]]")
    _derived(test_db, a=TARGET, b=PARTNER_PUBLISHED)
    _derived(test_db, a=PARTNER_DRAFT, b=TARGET, rule="shared_participant", weight=0.5)
    _derived(test_db, a=TARGET, b=INGESTED_PARTNER, rule="same_day_participant", weight=0.4)
    return test_db


@pytest.mark.parametrize("exclude_confidential", [False, True])
def test_no_backlink_row_has_an_unfilled_draft(
    linked: psycopg.Connection[Any], exclude_confidential: bool
) -> None:
    rows = backlinks_for(linked, TARGET, exclude_confidential=exclude_confidential)

    assert {r.link_kind for r in rows} == {"wiki", "derived"}
    assert len(rows) == 5
    assert all(r.draft is not None for r in rows)


def test_authored_and_derived_rows_carry_path_and_draft(
    linked: psycopg.Connection[Any],
) -> None:
    rows = backlinks_for(linked, TARGET)

    got = {r.src_document_id: (r.vault_path, r.draft) for r in rows}
    for doc_id, path in PATHS.items():
        if doc_id == TARGET:
            continue
        assert got[doc_id] == (path, doc_id in DRAFTS), doc_id
    assert got[INGESTED_PARTNER] == (None, False)


def test_a_bounded_fetch_fills_the_fields_too(linked: psycopg.Connection[Any]) -> None:
    """The ``fetch_limit`` path crosses the authored/derived boundary."""
    rows = backlinks_for(linked, TARGET, fetch_limit=3)

    assert [r.link_kind for r in rows] == ["wiki", "wiki", "derived"]
    assert all(r.draft is not None for r in rows)
    # The first derived row (rule order) is the un-exported ingested partner.
    assert rows[2].src_document_id == INGESTED_PARTNER
    assert [r.vault_path for r in rows[:2]] == [
        PATHS[AUTHOR_PUBLISHED], PATHS[AUTHOR_DRAFT]]


@pytest.mark.nodb
def test_the_new_fields_default_to_unfilled_not_published() -> None:
    node = GraphNode(document_id="n1", title="Synthetic", kind="vault")

    assert node.vault_path is None
    assert node.draft is None


@pytest.mark.nodb
def test_to_json_node_keys_stay_id_title_kind() -> None:
    """A filled ``vault_path`` / ``draft`` never reaches ``brain graph`` JSON."""
    graph = GraphData(
        nodes=[
            GraphNode(
                document_id="n1", title="Synthetic", kind="vault",
                vault_path="drafts/synthetic.md", draft=True,
            ),
            GraphNode(document_id="n2", title="Unfilled", kind="ingested"),
        ],
        edges=[],
    )

    nodes = json.loads(to_json(graph))["nodes"]

    assert [set(node) for node in nodes] == [{"id", "title", "kind"}] * 2
