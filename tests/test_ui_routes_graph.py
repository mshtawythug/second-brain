"""`GET /api/notes/{id}/graph` — the neighbourhood graph of one note.

Documents and edges are seeded with direct SQL, the pattern
``tests/test_ui_routes_links.py`` established: the route is a projection of
:func:`brain.vault.graph.graph_data` through
:func:`brain.ui.graph_payload.build_payload`. This module holds the request
without ``depth`` (depth 1 since PR-U retired the ring's shape), the gates and
the fail-closed paths; ``tests/test_ui_routes_graph_depth.py`` holds ``?depth=``
and ``GET /api/graph``.

All ids and titles are synthetic.
"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.sensitivity import CONFIDENTIAL, DEFAULT_SENSITIVITY
from brain.ui import (
    graph_communities,
    graph_payload,
    queries,
    queries_graph,
    routes_graph,
    routes_related,
    workbench,
)
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.vault.graph import GraphData, GraphNode
from tests.import_rules import absolute_imports, forbidden_imports

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

ORIGIN = "http://127.0.0.1:8765"

DOC_A = "aaaaaaaa-0000-4000-8000-00000000000a"
DOC_B = "bbbbbbbb-0000-4000-8000-00000000000b"
DOC_C = "cccccccc-0000-4000-8000-00000000000c"
DOC_D = "dddddddd-0000-4000-8000-00000000000d"
DOC_S = "5ea1ed00-0000-4000-8000-00000000000e"

SEALED_TITLE = "Severance Terms"


def _neighbour_id(n: int) -> str:
    return f"eeeeeeee-0000-4000-8000-{n:012d}"


def _make_doc(
    conn: psycopg.Connection[Any], *, doc_id: str, title: str, kind: str = "vault"
) -> str:
    conn.execute(
        """
        INSERT INTO documents
          (id, title, content, content_hash, content_type, kind, vault_path)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            doc_id,
            title,
            f"body of {title}",
            f"hash-{doc_id}",
            "note",
            kind,
            f"notes/{doc_id}.md",
        ),
    )
    return doc_id


def _link(conn: psycopg.Connection[Any], *, src: str, dst: str, text: str = "[[x]]") -> None:
    conn.execute(
        """
        INSERT INTO links
          (src_document_id, dst_document_id, link_text, link_kind, display_text)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (src, dst, text, "wiki", None),
    )


def _derived(conn: psycopg.Connection[Any], *, a: str, b: str) -> None:
    """One ``derived_links`` row in canonical ``(LEAST, GREATEST)`` order."""
    src, dst = (a, b) if a < b else (b, a)
    conn.execute(
        """
        INSERT INTO derived_links
          (src_document_id, dst_document_id, rule, evidence, weight)
        VALUES (%s, %s, %s, %s::jsonb, %s)
        """,
        (src, dst, "shared_thread", json.dumps({"thread": "t-1"}), 0.5),
    )


def _seal(conn: psycopg.Connection[Any], doc_id: str) -> str:
    conn.execute(
        "UPDATE documents SET sensitivity = %s WHERE id = %s", (CONFIDENTIAL, doc_id)
    )
    return doc_id


def _context(
    conn_factory: Any,
    tmp_path: Path,
    fake_embedder: Any,
    *,
    serve_confidential_titles: bool = False,
    serve_confidential_bodies: bool = True,
) -> UiContext:
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    return UiContext(
        cfg=Config(
            database_url="postgresql://unused/in/these/tests",
            vault_path=vault,
            embedder="none",
        ),
        conn_factory=conn_factory,
        embedder=fake_embedder,
        search_fn=lambda *a, **k: [],
        allowed_origin=ORIGIN,
        logging_enabled=False,
        serve_confidential_titles=serve_confidential_titles,
        serve_confidential_bodies=serve_confidential_bodies,
    )


def _client(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    *,
    serve_confidential_titles: bool = False,
    serve_confidential_bodies: bool = True,
    raise_server_exceptions: bool = True,
) -> TestClient:
    @contextlib.contextmanager
    def conn_factory() -> Any:
        yield test_db

    context = _context(
        conn_factory,
        tmp_path,
        fake_embedder,
        serve_confidential_titles=serve_confidential_titles,
        serve_confidential_bodies=serve_confidential_bodies,
    )
    return TestClient(
        create_app(context),
        base_url=ORIGIN,
        raise_server_exceptions=raise_server_exceptions,
    )


@pytest.fixture
def client(test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any) -> TestClient:
    return _client(test_db, tmp_path, fake_embedder)


def _graph_of(client: TestClient, doc_id: str, query: str = "") -> dict[str, Any]:
    response = client.get(f"/api/notes/{doc_id}/graph{query}")
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


# ------------------------------------------------------------------ shape --


def test_a_request_without_depth_is_the_new_shape_at_depth_1(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    """PR-U: absent ``depth`` is depth 1 of the wire shape, not the ring's ``x/y/r``."""
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _make_doc(test_db, doc_id=DOC_C, title="Budget Review")
    _link(test_db, src=DOC_A, dst=DOC_B)
    _link(test_db, src=DOC_B, dst=DOC_C)

    bare = _graph_of(client, DOC_A)

    assert bare == _graph_of(client, DOC_A, query="?depth=1")
    assert (bare["scope"], bare["root"], bare["depth"]) == ("note", DOC_A, 1)
    assert [(n["id"], n["distance"]) for n in bare["nodes"]] == [(DOC_A, 0), (DOC_B, 1)]
    assert not {"x", "y", "r", "root"} & set(bare["nodes"][0]), "the ring's geometry"
    assert "truncated" not in bare and bare["truncated_nodes"] == 0


def test_a_lone_note_in_a_linked_corpus_is_one_node(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _make_doc(test_db, doc_id=DOC_C, title="Budget Review")
    _link(test_db, src=DOC_B, dst=DOC_C)

    payload = _graph_of(client, DOC_A)

    assert [(n["id"], n["title"], n["distance"]) for n in payload["nodes"]] == [
        (DOC_A, "Planning Sync", 0)
    ]
    assert payload["edges"] == []
    assert (payload["truncated_nodes"], payload["truncated_edges"]) == (0, 0)
    assert payload["corpus_linked"] is True


def test_an_isolated_note_in_an_unlinked_corpus_says_so(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")

    payload = _graph_of(client, DOC_A)

    assert [n["id"] for n in payload["nodes"]] == [DOC_A]
    assert payload["corpus_linked"] is False


def test_a_derived_edge_alone_makes_the_corpus_linked(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _make_doc(test_db, doc_id=DOC_C, title="Budget Review")
    _derived(test_db, a=DOC_B, b=DOC_C)

    assert _graph_of(client, DOC_A)["corpus_linked"] is True


@pytest.mark.parametrize(("titles", "total"), [(False, 5), (True, 7)])
def test_truncation_is_counted_after_the_confidential_gate(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
    titles: bool,
    total: int,
) -> None:
    """Over the cap, ``truncated_nodes`` counts only what the lens lets through.

    A strict session must not learn from the count how many confidential
    neighbours were withheld; the opted-in run is the anti-vacuity check that
    the sealed neighbours would have counted had they been served.
    """
    monkeypatch.setattr(graph_payload, "ROOTED_NODE_CAP", 3)
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    for i in range(4):
        _make_doc(test_db, doc_id=_neighbour_id(i), title=f"Topic {i:02d}")
        _link(test_db, src=DOC_A, dst=_neighbour_id(i))
    for i in (8, 9):
        _seal(test_db, _make_doc(test_db, doc_id=_neighbour_id(i), title=f"Zeta Sealed {i}"))
        _link(test_db, src=DOC_A, dst=_neighbour_id(i))
    client = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=titles)

    payload = _graph_of(client, DOC_A)
    drawn = {n["id"] for n in payload["nodes"]}

    assert [n["title"] for n in payload["nodes"]] == ["Planning Sync", "Topic 00", "Topic 01"]
    assert payload["total_nodes"] == total
    assert payload["truncated_nodes"] == total - 3
    assert all({e["src"], e["dst"]} <= drawn for e in payload["edges"]), (
        "an edge to a truncated neighbour shipped without its node"
    )


def test_a_derived_link_is_an_edge_of_kind_derived(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _derived(test_db, a=DOC_A, b=DOC_B)

    payload = _graph_of(client, DOC_A)

    (edge,) = payload["edges"]
    assert (edge["src"], edge["dst"], edge["kind"]) == (DOC_A, DOC_B, "derived")


def test_repeated_refs_to_one_target_are_one_edge(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _link(test_db, src=DOC_A, dst=DOC_B, text="[[Vendor Evaluation]]")
    _link(test_db, src=DOC_A, dst=DOC_B, text="[[Vendor Evaluation|vendors]]")

    assert _graph_of(client, DOC_A)["edges"] == [
        {"src": DOC_A, "dst": DOC_B, "kind": "wiki"}
    ]


def test_the_payload_carries_no_bodies(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _link(test_db, src=DOC_A, dst=DOC_B)

    assert "body of" not in client.get(f"/api/notes/{DOC_A}/graph").text


# ------------------------------------------------ the confidentiality gate --


@pytest.fixture
def sealed_neighbourhood(test_db: psycopg.Connection) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _link(test_db, src=DOC_A, dst=DOC_B)
    _link(test_db, src=DOC_A, dst=DOC_S)


def test_a_confidential_neighbour_and_its_edge_are_withheld(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    sealed_neighbourhood: None,
) -> None:
    payload = _graph_of(_client(test_db, tmp_path, fake_embedder), DOC_A)

    assert DOC_S not in {n["id"] for n in payload["nodes"]}
    assert SEALED_TITLE not in {n["title"] for n in payload["nodes"]}
    assert all(DOC_S not in (e["src"], e["dst"]) for e in payload["edges"])
    assert (payload["truncated_nodes"], payload["truncated_edges"]) == (0, 0), (
        "the gate must not surface as a count"
    )
    assert {n["id"] for n in payload["nodes"]} == {DOC_A, DOC_B}, (
        "anti-vacuity: the ordinary neighbour must still be drawn"
    )


def test_an_opted_in_session_draws_the_confidential_neighbour(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    sealed_neighbourhood: None,
) -> None:
    payload = _graph_of(
        _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True),
        DOC_A,
    )

    assert DOC_S in {n["id"] for n in payload["nodes"]}
    assert {"src": DOC_A, "dst": DOC_S, "kind": "wiki"} in payload["edges"]


def test_a_confidential_root_in_a_strict_session_is_a_typed_403(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any
) -> None:
    """graph_data withholds the root itself; the route must not 500 or leak."""
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _link(test_db, src=DOC_S, dst=DOC_B)

    # Server exceptions are rendered, not raised: without the check the route
    # would 500 or serve a root-less payload, and that must fail HERE, on the
    # status code.
    client = _client(test_db, tmp_path, fake_embedder, raise_server_exceptions=False)
    response = client.get(f"/api/notes/{DOC_S}/graph")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "graph_withheld"
    body = response.text
    for leaked in (SEALED_TITLE, "Vendor Evaluation", DOC_B):
        assert leaked not in body, f"the 403 envelope named {leaked!r}"


# ------------------------------------------------------- the query helpers --


def test_corpus_has_links_reads_both_tables(test_db: psycopg.Connection) -> None:
    assert queries.corpus_has_links(test_db) is False
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _link(test_db, src=DOC_A, dst=DOC_B)
    assert queries.corpus_has_links(test_db) is True


def test_document_sensitivity_reads_the_tier_and_none_for_no_match(
    test_db: psycopg.Connection,
) -> None:
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")

    assert queries.document_sensitivity(test_db, DOC_S) == CONFIDENTIAL
    assert queries.document_sensitivity(test_db, DOC_A) == DEFAULT_SENSITIVITY == "normal"
    assert queries.document_sensitivity(test_db, DOC_D) is None, "unknown id is None"


# ------------------------------------------------------------ fails closed --


def test_a_root_gone_by_the_time_graph_data_reads_is_a_typed_404(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Race: the root is deleted, or sealed under a strict lens, after resolve_id.

    ``graph_data`` then returns a graph without the root; that must be a typed
    404 naming nothing, not a root-less payload or a bare 500.
    """
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")

    def rootless_graph(*args: Any, **kwargs: Any) -> GraphData:
        return GraphData(
            nodes=[GraphNode(document_id=DOC_B, title="Vendor Evaluation", kind="vault")],
            edges=[],
        )

    monkeypatch.setattr(routes_graph, "graph_data", rootless_graph)
    client = _client(test_db, tmp_path, fake_embedder, raise_server_exceptions=False)
    response = client.get(f"/api/notes/{DOC_A}/graph")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "note_not_found"
    for leaked in ("Planning Sync", "Vendor Evaluation", DOC_B):
        assert leaked not in response.text, f"the 404 envelope named {leaked!r}"


def test_unknown_id_is_a_typed_404(client: TestClient, test_db: psycopg.Connection) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    response = client.get("/api/notes/deadbeefdead/graph")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "note_not_found"


def test_ambiguous_prefix_is_a_typed_400(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id="abcdef00-0000-4000-8000-000000000001", title="One")
    _make_doc(test_db, doc_id="abcdef00-0000-4000-8000-000000000002", title="Two")
    response = client.get("/api/notes/abcdef00/graph")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "id_prefix_ambiguous"


def test_a_database_failure_is_a_leak_free_503(tmp_path: Path, fake_embedder: Any) -> None:
    @contextlib.contextmanager
    def broken_factory() -> Any:
        raise psycopg.OperationalError(
            "connection refused to 10.0.0.1:5432 as brain: SELECT 1 FROM links"
        )
        yield  # pragma: no cover — unreachable, keeps this a generator

    app = create_app(_context(broken_factory, tmp_path, fake_embedder))
    response = TestClient(app, base_url=ORIGIN).get(f"/api/notes/{DOC_A}/graph")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    body = response.text
    assert "10.0.0.1" not in body and "brain" not in body
    assert "SELECT" not in body and "links" not in body


# ------------------------------------- spec §6.5: no build path, any surface --

#: Every phase-5 surface, each with one import it is KNOWN to make. The known
#: import is the anti-vacuity check: if the resolver stopped seeing relative
#: imports, ``forbidden_imports`` would find nothing and pass for the wrong
#: reason, so each case first proves the resolver saw a real one.
_SECTION_6_5_SURFACES = [
    (routes_graph, "brain.vault.graph"),
    (graph_communities, "networkx"),
    (graph_payload, "brain.vault.graph"),
    (workbench, "brain.vault.graph"),
    (queries_graph, "brain.sensitivity"),
    (routes_related, "brain.related"),
]


@pytest.mark.nodb
@pytest.mark.parametrize(
    ("module", "known_import"),
    _SECTION_6_5_SURFACES,
    ids=[module.__name__ for module, _ in _SECTION_6_5_SURFACES],
)
def test_a_phase5_surface_cannot_reach_a_build_path(module: Any, known_import: str) -> None:
    assert known_import in absolute_imports(module), (
        f"anti-vacuity: the resolver did not see {module.__name__}'s import of "
        f"{known_import}, so an empty offender list below would prove nothing"
    )
    offenders = forbidden_imports(module)
    assert offenders == [], f"{module.__name__} imports a build path: {offenders}"


@pytest.mark.nodb
@pytest.mark.parametrize(
    "module", [routes_graph, graph_payload, queries_graph, workbench], ids=lambda m: m.__name__
)
def test_no_graph_module_imports_connect_or_a_sync(module: Any) -> None:
    """Spec §2.3: no graph route reaches ``brain.connect`` or any link/derived sync."""
    banned = ("brain.connect", "brain.vault.sync", "brain.vault.derived_links")
    offenders = sorted(
        name for name in absolute_imports(module) if name.startswith(banned)
    )
    assert offenders == [], f"{module.__name__} imports a build path: {offenders}"
