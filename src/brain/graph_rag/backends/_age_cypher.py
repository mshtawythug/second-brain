"""Cypher statement templates for :class:`AgeBackend`, written to use the AGE label indexes.

Extracted from :mod:`brain.graph_rag.backends.age` (GP-01, spec
``docs/specs/2026-12-10-graph-refresh-perf-design.md``) for two reasons: ``age.py``
stays under the 800-line ceiling, and the plan test
(``tests/test_graph_backend_age_plans.py``) can ``EXPLAIN`` the exact text the
backend sends, built by the same :func:`cypher_statement` the backend runs.

**Why the lookups are written with ``WHERE``.** AGE compiles an inline property map,
``MATCH (a:Entity {entity_uuid: row.s, tenant_id: $t})``, to an agtype containment
filter, ``properties @> {...}``. The btree expression indexes that
:data:`brain.graph_rag.backends._age_helpers._PROPERTY_INDEXES` provisions are on
``agtype_access_operator(properties, '"entity_uuid"')``, and a containment filter
cannot use them. The ``WHERE`` form compiles to that same access-operator
expression. Measured on a synthetic 11.5k-Entity / 8.5k-relationship graph:

* a single lookup (``$e`` / ``$d`` bound once) becomes an ``Index Scan using
  idx_entity_entity_uuid`` / ``idx_document_document_uuid``;
* inside ``UNWIND $rows`` the planner builds one hash table over a single pass of
  the label table and probes it once per row (a ``Hash Join``), in place of the
  property-map form's nested loop, which evaluated ``@>`` for every row against every
  vertex.

**Why the MERGEs keep their property maps.** ``MERGE`` cannot take a ``WHERE``.
Its containment filter is served by the GIN indexes on ``properties``
(``_GIN_INDEXES`` in ``_age_helpers``; that is where the measurement behind the
choice is recorded), so the ``MERGE`` semantics stay as they were.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from ...errors import GraphBackendError

# --------------------------------------------------------------------------- #
# Statement builder (the only place a ``cypher()`` call is assembled)
# --------------------------------------------------------------------------- #


def cypher_statement(
    graph_name: str,
    query: str,
    params: Mapping[str, Any] | None,
    columns: str,
) -> tuple[str, tuple[Any, ...]]:
    """Wrap one Cypher ``query`` in ``ag_catalog.cypher(...)`` and return ``(sql, args)``.

    ``graph_name`` must already be validated (it is embedded as a literal; AGE
    cannot bind it). ``params`` is the only bound input: one JSON string cast to
    agtype, which Cypher reads as ``$key``. ``columns`` is the ``AS (...)`` list.
    """
    if params is None:
        statement = (
            f"SELECT * FROM ag_catalog.cypher('{graph_name}', $$ {query} $$) "
            f"AS ({columns})"
        )
        return statement, ()
    statement = (
        f"SELECT * FROM ag_catalog.cypher('{graph_name}', $$ {query} $$, "
        f"%s::ag_catalog.agtype) AS ({columns})"
    )
    return statement, (json.dumps(params),)


# --------------------------------------------------------------------------- #
# upsert_entities — two UNWIND passes (MERGE, then MATCH + SET; see age.py)
# --------------------------------------------------------------------------- #
#: Pass 1: get-or-create every Entity vertex. The property map is served by the
#: GIN index on ``Entity.properties``.
UPSERT_ENTITIES_MERGE = (
    "UNWIND $rows AS row "
    "MERGE (e:Entity {entity_uuid: row.u, tenant_id: $t})"
)

#: Pass 2: set each vertex's mutable properties. This is a separate statement because a SET
#: in the same statement as a creating MERGE does not persist.
UPSERT_ENTITIES_SET = (
    "UNWIND $rows AS row "
    "MATCH (e:Entity) WHERE e.entity_uuid = row.u AND e.tenant_id = $t "
    "SET e.name = row.name, "
    "e.entity_type = row.entity_type, "
    "e.canonical_key = row.canonical_key"
)

# --------------------------------------------------------------------------- #
# upsert_mention_edges
# --------------------------------------------------------------------------- #
#: Get-or-create the Document vertex (GIN-served property map).
DOCUMENT_MERGE = "MERGE (d:Document {document_uuid: $d, tenant_id: $t})"

#: Get-or-create one Entity vertex (GIN-served property map).
ENTITY_MERGE = "MERGE (e:Entity {entity_uuid: $e, tenant_id: $t})"

#: Drop the document's MENTIONED_IN edges before they are recreated.
MENTION_EDGES_DELETE = (
    "MATCH (:Entity)-[r:MENTIONED_IN {tenant_id: $t}]->(d:Document) "
    "WHERE d.document_uuid = $d AND d.tenant_id = $t DELETE r"
)

#: Recreate one MENTIONED_IN edge, with its properties inline (CREATE persists them).
MENTION_EDGE_CREATE = (
    "MATCH (e:Entity) WHERE e.entity_uuid = $e AND e.tenant_id = $t "
    "MATCH (d:Document) WHERE d.document_uuid = $d AND d.tenant_id = $t "
    "CREATE (e)-[:MENTIONED_IN "
    "{tenant_id: $t, mention_count: $c, source: $s}]->(d)"
)


def document_set_query(map_clause: str) -> str:
    """``SET d += <map>`` on one Document; ``map_clause`` comes from ``_inline_set_map``."""
    return (
        "MATCH (d:Document) WHERE d.document_uuid = $d AND d.tenant_id = $t "
        f"SET d += {map_clause}"
    )


# --------------------------------------------------------------------------- #
# refresh_cooccur_edges
# --------------------------------------------------------------------------- #
#: Drop the tenant's CO_OCCURS edges: one pass over the edge table, left as it was
#: (spec GP-01 step 4).
COOCCUR_EDGES_DELETE = "MATCH ()-[r:CO_OCCURS {tenant_id: $t}]->() DELETE r"

#: Recreate every CO_OCCURS edge in one round-trip. ``RETURN row.s, row.d`` emits
#: one result row for each edge it created, which the caller checks for a miss.
COOCCUR_EDGES_CREATE = (
    "UNWIND $rows AS row "
    "MATCH (a:Entity) WHERE a.entity_uuid = row.s AND a.tenant_id = $t "
    "MATCH (b:Entity) WHERE b.entity_uuid = row.d AND b.tenant_id = $t "
    "CREATE (a)-[:CO_OCCURS {tenant_id: $t, weight: row.w, "
    "co_count: row.co, doc_count: row.dc, rel_type: row.rt}]->(b) "
    "RETURN row.s, row.d"
)

# --------------------------------------------------------------------------- #
# Targeted vertex GC (detach_delete_entities / detach_delete_documents)
# --------------------------------------------------------------------------- #
#: The vertex labels the GC templates may name, with their identity property.
#: These are backend constants, not input; the allowlist keeps it that way.
_VERTEX_ID_PROPS = {"Entity": "entity_uuid", "Document": "document_uuid"}


def _vertex_match(label: str) -> str:
    """``MATCH (v:<label>) WHERE v.<id> = $u AND v.tenant_id = $t`` for a known label.

    An unknown ``label`` is a caller bug and raises :class:`GraphBackendError`
    before anything is interpolated into Cypher.
    """
    id_prop = _VERTEX_ID_PROPS.get(label)
    if id_prop is None:
        raise GraphBackendError(
            f"unknown vertex label {label!r}: expected one of "
            f"{sorted(_VERTEX_ID_PROPS)}"
        )
    return f"MATCH (v:{label}) WHERE v.{id_prop} = $u AND v.tenant_id = $t "


def vertex_count_query(label: str) -> str:
    """Count the vertex of ``label`` with uuid ``$u`` in tenant ``$t`` (0 or 1)."""
    return f"{_vertex_match(label)}RETURN count(v)"


def vertex_detach_delete_query(label: str) -> str:
    """``DETACH DELETE`` the vertex of ``label`` with uuid ``$u`` in tenant ``$t``."""
    return f"{_vertex_match(label)}DETACH DELETE v"
