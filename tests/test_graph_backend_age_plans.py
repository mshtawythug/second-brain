"""EXPLAIN-plan tests: AgeBackend's vertex lookups use the AGE label indexes (GP-01).

Spec ``docs/specs/2026-12-10-graph-refresh-perf-design.md`` (GP-01). AGE compiles an
inline property map (``MATCH (a:Entity {entity_uuid: row.s, ...})``) to a
``properties @> {...}`` containment filter that the btree property indexes cannot
serve. Inside ``refresh_cooccur_edges``'s ``UNWIND`` that became a nested loop that
evaluated ``@>`` for every row against every vertex, about 15 minutes per refresh at
11.5k entities and 8.5k relationships.

These tests ``EXPLAIN`` the exact statement text the backend sends. They use the
templates in :mod:`brain.graph_rag.backends._age_cypher`, wrapped by the same
:func:`~brain.graph_rag.backends._age_cypher.cypher_statement` that
``AgeBackend._cypher`` runs, against a seeded synthetic graph on the AGE test
instance. A plan fails when any of these holds:

1. a ``Seq Scan`` on ``Entity``/``Document`` filters on an identity property or on
   ``@>``, so a vertex lookup is not index-served;
2. a ``Join Filter`` evaluates ``@>``, so containment is checked once per joined row
   pair;
3. a ``Seq Scan`` on ``Entity``/``Document`` sits on the inner side of a ``Nested
   Loop``, so it is rescanned once per outer row.

A single pass over the label table that feeds a ``Hash Join`` passes. That is how
the planner runs a batched ``UNWIND`` lookup in the ``WHERE`` form: one scan
builds the hash, and each row probes it. ``test_plan_check_flags_the_pre_gp01_text``
keeps the proof that the check can fail. It runs the pre-GP-01 property-map text on
a graph without the GP-01 indexes and asserts that every statement is flagged.
The GIN index also serves a property-map ``MATCH``, so a plan cannot show that
regression. ``test_matches_locate_vertices_with_where_not_property_maps`` checks the
statement text for it instead.

All ids are synthetic UUID5s from the benchmark generator. There is no PII.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import psycopg
import pytest
from psycopg import sql

from brain.db import DEFAULT_GRAPH_NAME
from brain.errors import GraphBackendError
from brain.graph_rag.backends import AgeBackend
from brain.graph_rag.backends import _age_cypher as cq
from brain.graph_rag.backends._age_helpers import _inline_set_map
from brain.graph_rag.reconcile import remove_document
from tests.graphrag.benchmark_fixture import BenchmarkSpec, generate_benchmark_graph

_TENANT = "default"
_VERTEX_TABLES = frozenset({"Entity", "Document"})
_IDENTITY_KEYS = ('"entity_uuid"', '"document_uuid"')

#: ``(x:Entity {entity_uuid: ...``: a vertex node carrying an identity key in a property map.
_IDENTITY_MAP_NODE = re.compile(
    r"\(\w*:(?:Entity|Document) \{[^}]*\b(?:entity_uuid|document_uuid):"
)
#: One ``MATCH`` clause: from the keyword up to the next clause keyword.
_MATCH_CLAUSE = re.compile(
    r"\bMATCH\b(.*?)(?=\b(?:MATCH|MERGE|WHERE|CREATE|SET|DELETE|DETACH|RETURN|UNWIND)\b|$)"
)


def _locates_by_property_map(query: str) -> bool:
    """True when any ``MATCH`` clause names an identity key in a property map.

    Checks every node of every ``MATCH`` pattern, not just the first, so
    ``MATCH (:Entity)-[r]->(d:Document {document_uuid: $d})`` is caught too.
    ``MERGE`` clauses are exempt: they cannot take a ``WHERE``.
    """
    return any(_IDENTITY_MAP_NODE.search(m.group(1)) for m in _MATCH_CLAUSE.finditer(query))

#: Indexes GP-01 adds to bootstrap: the Document btree pair + the two GIN indexes.
_GP01_INDEXES = frozenset(
    {
        "idx_document_document_uuid",
        "idx_document_tenant_id",
        "idx_entity_properties_gin",
        "idx_document_properties_gin",
    }
)

#: The GP-01 measurement graph, sized like the owner's corpus (11.5k entities,
#: 8.5k relationships), so the plans asserted are the plans measured. Plans are
#: cost-based: at 1k Documents the planner rightly seq-scans the table for a
#: MERGE instead of using GIN. The bulk COPY loader seeds this in about 2 s.
_SEED_SPEC = BenchmarkSpec(
    entities=11500, cooccur_edges=8500, mentions=30000, tenants=1, documents=3000
)

_ROW_COLUMNS = "s ag_catalog.agtype, d ag_catalog.agtype"
_COUNT_COLUMNS = "c ag_catalog.agtype"
_VOID_COLUMNS = "v ag_catalog.agtype"


@dataclass(frozen=True)
class _Case:
    """One statement the backend sends, with the indexes its plan must use."""

    name: str
    query: str
    columns: str
    expected_indexes: frozenset[str]


@dataclass(frozen=True)
class _Ids:
    """Real ids from the seeded graph, used as the EXPLAIN params."""

    src: str
    dst: str
    document: str


def _cases() -> list[_Case]:
    """Every vertex-locating statement ``upsert_*`` / ``refresh_cooccur_edges`` / GC send."""
    set_clause, _ = _inline_set_map(
        {"content_type": "note"}, reserved=frozenset(), context="plan test"
    )
    entity_gin = frozenset({"idx_entity_properties_gin"})
    document_gin = frozenset({"idx_document_properties_gin"})
    entity_uuid = frozenset({"idx_entity_entity_uuid"})
    document_uuid = frozenset({"idx_document_document_uuid"})
    return [
        # Cost-based (a small label table plans as a seq scan); re-measure after a PG/AGE upgrade.
        _Case("upsert_entities MERGE", cq.UPSERT_ENTITIES_MERGE, _VOID_COLUMNS, entity_gin),
        _Case("upsert_entities SET", cq.UPSERT_ENTITIES_SET, _VOID_COLUMNS, frozenset()),
        # Cost-based (a small label table plans as a seq scan); re-measure after a PG/AGE upgrade.
        _Case("Document MERGE", cq.DOCUMENT_MERGE, _VOID_COLUMNS, document_gin),
        _Case(
            "Document SET",
            cq.document_set_query(set_clause),
            _VOID_COLUMNS,
            document_uuid,
        ),
        # Cost-based (a small label table plans as a seq scan); re-measure after a PG/AGE upgrade.
        _Case("Entity MERGE", cq.ENTITY_MERGE, _VOID_COLUMNS, entity_gin),
        _Case(
            "MENTIONED_IN delete", cq.MENTION_EDGES_DELETE, _VOID_COLUMNS, document_uuid
        ),
        _Case(
            "MENTIONED_IN create",
            cq.MENTION_EDGE_CREATE,
            _VOID_COLUMNS,
            entity_uuid | document_uuid,
        ),
        _Case(
            "CO_OCCURS create", cq.COOCCUR_EDGES_CREATE, _ROW_COLUMNS, frozenset()
        ),
        _Case(
            "Entity GC count",
            cq.vertex_count_query("Entity"),
            _COUNT_COLUMNS,
            entity_uuid,
        ),
        _Case(
            "Entity GC delete",
            cq.vertex_detach_delete_query("Entity"),
            _VOID_COLUMNS,
            entity_uuid,
        ),
        _Case(
            "Document GC count",
            cq.vertex_count_query("Document"),
            _COUNT_COLUMNS,
            document_uuid,
        ),
        _Case(
            "Document GC delete",
            cq.vertex_detach_delete_query("Document"),
            _VOID_COLUMNS,
            document_uuid,
        ),
    ]


def _legacy_cases() -> list[_Case]:
    """The pre-GP-01 property-map text of every vertex lookup (the proof-of-teeth input)."""
    return [
        _Case(
            "legacy upsert_entities MERGE",
            "UNWIND $rows AS row MERGE (e:Entity {entity_uuid: row.u, tenant_id: $t})",
            _VOID_COLUMNS,
            frozenset(),
        ),
        _Case(
            "legacy upsert_entities SET",
            "UNWIND $rows AS row "
            "MATCH (e:Entity {entity_uuid: row.u, tenant_id: $t}) SET e.name = row.name",
            _VOID_COLUMNS,
            frozenset(),
        ),
        _Case(
            "legacy Document MERGE",
            "MERGE (d:Document {document_uuid: $d, tenant_id: $t})",
            _VOID_COLUMNS,
            frozenset(),
        ),
        _Case(
            "legacy MENTIONED_IN create",
            "MATCH (e:Entity {entity_uuid: $e, tenant_id: $t}) "
            "MATCH (d:Document {document_uuid: $d, tenant_id: $t}) "
            "CREATE (e)-[:MENTIONED_IN {tenant_id: $t}]->(d)",
            _VOID_COLUMNS,
            frozenset(),
        ),
        _Case(
            "legacy CO_OCCURS create",
            "UNWIND $rows AS row "
            "MATCH (a:Entity {entity_uuid: row.s, tenant_id: $t}) "
            "MATCH (b:Entity {entity_uuid: row.d, tenant_id: $t}) "
            "CREATE (a)-[:CO_OCCURS {tenant_id: $t, weight: row.w}]->(b) "
            "RETURN row.s, row.d",
            _ROW_COLUMNS,
            frozenset(),
        ),
        _Case(
            "legacy Document SET",
            "MATCH (d:Document {document_uuid: $d, tenant_id: $t}) SET d += {content_type: $p0}",
            _VOID_COLUMNS,
            frozenset(),
        ),
        _Case(
            "legacy MENTIONED_IN delete",
            "MATCH (:Entity)-[r:MENTIONED_IN {tenant_id: $t}]->"
            "(d:Document {document_uuid: $d, tenant_id: $t}) DELETE r",
            _VOID_COLUMNS,
            frozenset(),
        ),
        *(
            _Case(
                f"legacy {label} GC {verb}",
                f"MATCH (v:{label} {{{prop}: $u, tenant_id: $t}}) {tail}",
                columns,
                frozenset(),
            )
            for label, prop in (("Entity", "entity_uuid"), ("Document", "document_uuid"))
            for verb, tail, columns in (
                ("count", "RETURN count(v)", _COUNT_COLUMNS),
                ("delete", "DETACH DELETE v", _VOID_COLUMNS),
            )
        ),
    ]


# --------------------------------------------------------------------------- #
# Seeding + EXPLAIN plumbing
# --------------------------------------------------------------------------- #
@pytest.fixture
def seeded(test_db: psycopg.Connection) -> Iterator[tuple[psycopg.Connection, _Ids]]:
    """Bootstrap + bulk-seed a synthetic single-tenant graph; yield real ids from it."""
    generate_benchmark_graph(
        test_db,
        _SEED_SPEC,
        backend=AgeBackend(),
        materialize_age=True,
        age_bulk=True,
        tenant_names=[_TENANT],
    )
    pair = test_db.execute(
        "SELECT src_id::text, dst_id::text FROM graph_relationships "
        "WHERE tenant_id = %s ORDER BY src_id, dst_id LIMIT 1",
        (_TENANT,),
    ).fetchone()
    doc = test_db.execute("SELECT id::text FROM documents ORDER BY id LIMIT 1").fetchone()
    assert pair is not None and doc is not None
    yield test_db, _Ids(src=pair[0], dst=pair[1], document=doc[0])


def _params(ids: _Ids) -> dict[str, Any]:
    """One param map that satisfies every template (each reads only its own keys)."""
    row = {"u": ids.src, "s": ids.src, "d": ids.dst, "w": 0.5, "co": 1, "dc": 1,
           "rt": "co_occurs", "name": "Synthetic", "entity_type": "person",
           "canonical_key": "synthetic"}
    return {
        "t": _TENANT,
        "rows": [row, {**row, "u": ids.dst, "s": ids.dst, "d": ids.src}],
        "d": ids.document,
        "e": ids.src,
        "u": ids.src,
        "c": 1,
        "s": "people",
        "p0": "note",
    }


def _explain(conn: psycopg.Connection, case: _Case, ids: _Ids) -> dict[str, Any]:
    """EXPLAIN (FORMAT JSON) the exact statement ``AgeBackend._cypher`` would send."""
    statement, args = cq.cypher_statement(
        DEFAULT_GRAPH_NAME, case.query, _params(ids), case.columns
    )
    conn.execute('SET search_path = ag_catalog, "$user", public')
    try:
        row = conn.execute(f"EXPLAIN (FORMAT JSON) {statement}", args).fetchone()
    finally:
        conn.execute("RESET search_path")
    assert row is not None
    plan: dict[str, Any] = row[0][0]["Plan"]
    return plan


def _plan_violations(plan: dict[str, Any]) -> list[str]:
    """Return every per-row or unindexed vertex scan in ``plan`` (rules 1-3 above)."""
    found: list[str] = []

    def walk(node: dict[str, Any], inner_of_loop: bool) -> None:
        node_type = str(node["Node Type"])
        relation = node.get("Relation Name")
        if "@>" in str(node.get("Join Filter", "")):
            found.append(f"{node_type}: Join Filter evaluates @> per joined row")
        if relation in _VERTEX_TABLES and node_type == "Seq Scan":
            filt = str(node.get("Filter", ""))
            if "@>" in filt or any(key in filt for key in _IDENTITY_KEYS):
                found.append(f'Seq Scan on "{relation}" locates a vertex: {filt}')
            if inner_of_loop:
                found.append(f'Seq Scan on "{relation}" rescanned per nested-loop row')
        for child in node.get("Plans", []):
            child_inner = inner_of_loop or (
                node_type == "Nested Loop" and child.get("Parent Relationship") == "Inner"
            )
            walk(child, child_inner)

    walk(plan, False)
    return found


def _indexes_used(plan: dict[str, Any]) -> set[str]:
    """Every index name any node of ``plan`` scans."""
    used = {str(plan["Index Name"])} if "Index Name" in plan else set()
    for child in plan.get("Plans", []):
        used |= _indexes_used(child)
    return used


def _gp01_index_names(conn: psycopg.Connection) -> set[str]:
    """The GP-01 indexes currently present in the graph's schema."""
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = %s",
        (DEFAULT_GRAPH_NAME,),
    ).fetchall()
    return {str(r[0]) for r in rows} & _GP01_INDEXES


def _drop_gp01_indexes(conn: psycopg.Connection) -> None:
    """Return the graph to its pre-GP-01 index set (what an older bootstrap left)."""
    for name in sorted(_GP01_INDEXES):
        conn.execute(
            sql.SQL("DROP INDEX IF EXISTS {}").format(
                sql.Identifier(DEFAULT_GRAPH_NAME, name)
            )
        )


# --------------------------------------------------------------------------- #
# Plans
# --------------------------------------------------------------------------- #
def test_backend_statements_use_the_label_indexes(
    seeded: tuple[psycopg.Connection, _Ids],
) -> None:
    """No statement the backend sends locates a vertex by a per-row or sequential scan."""
    conn, ids = seeded
    failures: dict[str, list[str]] = {}
    for case in _cases():
        plan = _explain(conn, case, ids)
        problems = _plan_violations(plan)
        missing = case.expected_indexes - _indexes_used(plan)
        if missing:
            problems.append(f"expected index scan(s) not in plan: {sorted(missing)}")
        if problems:
            failures[case.name] = problems
    assert failures == {}


def test_plan_check_flags_the_pre_gp01_text(
    seeded: tuple[psycopg.Connection, _Ids],
) -> None:
    """The check has teeth: the pre-GP-01 text on a pre-GP-01 graph fails every case."""
    conn, ids = seeded
    _drop_gp01_indexes(conn)
    unflagged = [
        case.name
        for case in _legacy_cases()
        if not _plan_violations(_explain(conn, case, ids))
    ]
    assert unflagged == []


def test_matches_locate_vertices_with_where_not_property_maps() -> None:
    """No ``MATCH`` names an identity key in a property map (only ``MERGE`` may).

    A plan check alone would not catch this regression: the GIN index serves a
    property-map ``MATCH`` too, so its plan has no sequential scan. The spec still
    requires the ``WHERE`` form, which the btree indexes serve and which plans the
    batched ``UNWIND`` lookups as one hash join. The legacy cases show the check
    flags the old text.
    """
    offenders = [c.name for c in _cases() if _locates_by_property_map(c.query)]
    legacy_missed = [
        c.name
        for c in _legacy_cases()
        if "MATCH" in c.query and not _locates_by_property_map(c.query)
    ]
    assert offenders == []
    assert legacy_missed == []


@pytest.mark.parametrize(
    "build", [cq.vertex_count_query, cq.vertex_detach_delete_query]
)
def test_vertex_gc_template_rejects_unknown_label(build: Any) -> None:
    """An unknown label raises GraphBackendError naming the allowlist, not a KeyError."""
    with pytest.raises(GraphBackendError, match=r"'Synthetic'.*\['Document', 'Entity'\]"):
        build("Synthetic")


# --------------------------------------------------------------------------- #
# The `brain rm` graph step, end to end
# --------------------------------------------------------------------------- #
def _sent_statements(spy: Any) -> list[_Case]:
    """Every ``_cypher`` call the spy saw, as an EXPLAIN-able case (query + columns)."""
    sent: list[_Case] = []
    for call in spy.call_args_list:
        query = str(call.args[1])
        columns = str(call.kwargs.get("columns", _VOID_COLUMNS))
        sent.append(_Case(query, query, columns, frozenset()))
    return sent


def _explain_sent(conn: psycopg.Connection, call: Any, case: _Case) -> dict[str, Any]:
    """EXPLAIN one recorded call with the params it was actually sent with."""
    params = call.args[2] if len(call.args) > 2 else call.kwargs.get("params")
    statement, args = cq.cypher_statement(DEFAULT_GRAPH_NAME, case.query, params, case.columns)
    conn.execute('SET search_path = ag_catalog, "$user", public')
    try:
        row = conn.execute(f"EXPLAIN (FORMAT JSON) {statement}", args).fetchone()
    finally:
        conn.execute("RESET search_path")
    assert row is not None
    plan: dict[str, Any] = row[0][0]["Plan"]
    return plan


def test_rm_graph_step_sends_only_index_served_vertex_lookups(
    seeded: tuple[psycopg.Connection, _Ids], mocker: Any
) -> None:
    """``brain rm``'s graph step locates every vertex through an index.

    ``brain rm`` -> ``delete_document`` -> ``GraphSyncer.remove`` ->
    ``remove_document``. Before GP-01 its ``refresh_cooccur_edges`` ran the
    property-map ``UNWIND ... MATCH (a:Entity {entity_uuid: row.s, ...})``, which
    took minutes per deleted document. This records every Cypher statement the real
    remove path sends against the seeded graph and checks each one, with the params
    it was sent with, against the same text and plan rules as the template cases.
    A new statement on this path is covered without anyone adding it to ``_cases``.
    """
    conn, _ = seeded
    row = conn.execute(
        "SELECT document_id::text FROM graph_entity_mentions WHERE tenant_id = %s "
        "ORDER BY document_id LIMIT 1",
        (_TENANT,),
    ).fetchone()
    assert row is not None
    backend = AgeBackend()
    spy = mocker.spy(backend, "_cypher")

    result = remove_document(conn, row[0], backend=backend)

    sent = _sent_statements(spy)
    assert result.relationship_count > 0  # the CO_OCCURS rebuild ran with real rows
    assert any("CO_OCCURS" in c.query and "UNWIND" in c.query for c in sent)
    assert any(c.query == cq.vertex_detach_delete_query("Document") for c in sent)
    assert [c.name for c in sent if _locates_by_property_map(c.query)] == []
    failures = {
        case.name: problems
        for call, case in zip(spy.call_args_list, sent, strict=True)
        if (problems := _plan_violations(_explain_sent(conn, call, case)))
    }
    assert failures == {}


# --------------------------------------------------------------------------- #
# Provisioning
# --------------------------------------------------------------------------- #
def _all_index_names(conn: psycopg.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = %s ORDER BY indexname",
        (DEFAULT_GRAPH_NAME,),
    ).fetchall()
    return [str(r[0]) for r in rows]


def test_bootstrap_provisions_gp01_indexes_idempotently(
    test_db: psycopg.Connection,
) -> None:
    """A second bootstrap on a graph that has every index is a no-op."""
    backend = AgeBackend()
    backend.bootstrap(test_db)
    first = _all_index_names(test_db)
    backend.bootstrap(test_db)
    assert _all_index_names(test_db) == first
    assert set(first) >= _GP01_INDEXES


def test_bootstrap_adds_gp01_indexes_to_an_existing_graph(
    test_db: psycopg.Connection,
) -> None:
    """A graph bootstrapped before GP-01 gains the new indexes and keeps its data."""
    backend = AgeBackend()
    backend.bootstrap(test_db)
    generate_benchmark_graph(
        test_db,
        BenchmarkSpec(entities=20, cooccur_edges=10, mentions=40, tenants=1, documents=5),
        backend=backend,
        materialize_age=True,
        age_bulk=True,
        tenant_names=[_TENANT],
    )
    _drop_gp01_indexes(test_db)
    assert _gp01_index_names(test_db) == set()

    backend.bootstrap(test_db)

    assert _gp01_index_names(test_db) == set(_GP01_INDEXES)
    assert backend.count_entities(test_db, _TENANT) == 20
    assert backend.count_cooccur_edges(test_db, _TENANT) == 10
