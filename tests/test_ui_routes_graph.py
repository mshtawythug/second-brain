"""`GET /api/notes/{id}/graph` — the one-ring neighbourhood graph of one note.

Documents and edges are seeded with direct SQL, the pattern
``tests/test_ui_routes_links.py`` established: the route is a projection of
:func:`brain.vault.graph.graph_data` through :func:`brain.ui.graph_layout.layout`,
and a hand-seeded row states its expected position unambiguously.

All ids and titles are synthetic.
"""
from __future__ import annotations

import contextlib
import json
import math
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.sensitivity import CONFIDENTIAL, DEFAULT_SENSITIVITY
from brain.ui import (
    graph_layout,
    graph_payload,
    queries,
    queries_graph,
    routes_graph,
    routes_related,
)
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.ui.graph_layout import RING_RADIUS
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


def _graph_of(client: TestClient, doc_id: str) -> dict[str, Any]:
    response = client.get(f"/api/notes/{doc_id}/graph")
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


# ------------------------------------------------------------------ shape --


def test_a_lone_note_in_a_linked_corpus_is_one_node(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _make_doc(test_db, doc_id=DOC_C, title="Budget Review")
    _link(test_db, src=DOC_B, dst=DOC_C)

    payload = _graph_of(client, DOC_A)

    assert payload == {
        "id": DOC_A,
        "width": 320,
        "height": 320,
        "nodes": [
            {
                "id": DOC_A,
                "title": "Planning Sync",
                "kind": "vault",
                "x": 160.0,
                "y": 160.0,
                "r": 9,
                "root": True,
            }
        ],
        "edges": [],
        "truncated": 0,
        "corpus_linked": True,
    }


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


def test_three_neighbours_sit_on_the_ring_in_title_order_clockwise_from_twelve(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    # Inserted, and id-ordered, deliberately NOT in title order.
    _make_doc(test_db, doc_id=DOC_B, title="charlie")
    _make_doc(test_db, doc_id=DOC_C, title="Alpha")
    _make_doc(test_db, doc_id=DOC_D, title="bravo")
    for dst in (DOC_B, DOC_C, DOC_D):
        _link(test_db, src=DOC_A, dst=dst)

    payload = _graph_of(client, DOC_A)
    ring = payload["nodes"][1:]

    assert [n["title"] for n in ring] == ["Alpha", "bravo", "charlie"]
    for i, node in enumerate(ring):
        theta = 2 * math.pi * i / 3
        assert node["x"] == pytest.approx(160 + RING_RADIUS * math.sin(theta), abs=1e-6)
        assert node["y"] == pytest.approx(160 - RING_RADIUS * math.cos(theta), abs=1e-6)
        assert node["r"] == 6 and node["root"] is False


def test_twenty_five_neighbours_draw_twenty_four_and_drop_the_last(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    for i in range(25):
        _make_doc(test_db, doc_id=_neighbour_id(i), title=f"Topic {i:02d}")
        _link(test_db, src=DOC_A, dst=_neighbour_id(i))

    payload = _graph_of(client, DOC_A)
    drawn = [n["title"] for n in payload["nodes"][1:]]

    assert payload["truncated"] == 1
    assert drawn == [f"Topic {i:02d}" for i in range(24)]
    last = _neighbour_id(24)
    assert last not in {n["id"] for n in payload["nodes"]}
    assert all(last not in (e["src"], e["dst"]) for e in payload["edges"]), (
        "an edge to the truncated neighbour shipped without its node"
    )
    assert len(payload["edges"]) == 24


def test_a_derived_link_is_an_edge_of_kind_derived(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _derived(test_db, a=DOC_A, b=DOC_B)

    payload = _graph_of(client, DOC_A)

    assert payload["edges"] == [{"src": DOC_A, "dst": DOC_B, "kind": "derived"}]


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
    assert payload["truncated"] == 0, "the gate must not surface as a count"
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
    # 500s (layout's ValueError), and that must fail HERE, on the status code.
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
    404 naming nothing, not ``layout``'s ValueError as a bare 500.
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
    (graph_layout, "brain.vault.graph"),
    (graph_payload, "brain.vault.graph"),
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
    "module", [routes_graph, graph_payload, queries_graph], ids=lambda m: m.__name__
)
def test_no_graph_module_imports_connect_or_a_sync(module: Any) -> None:
    """Spec §2.3: no graph route reaches ``brain.connect`` or any link/derived sync."""
    banned = ("brain.connect", "brain.vault.sync", "brain.vault.derived_links")
    offenders = sorted(
        name for name in absolute_imports(module) if name.startswith(banned)
    )
    assert offenders == [], f"{module.__name__} imports a build path: {offenders}"


# ===================================================== PR-S: the new graph shape --

FAR = "fa000000-0000-4000-8000-00000000000f"
DRAFT_ID = "d4af7000-0000-4000-8000-000000000010"
INGESTED_ID = "1a9e5700-0000-4000-8000-000000000011"
LONE_ID = "10e00000-0000-4000-8000-000000000012"


def _set_draft(conn: psycopg.Connection, doc_id: str) -> str:
    conn.execute("UPDATE documents SET draft = TRUE WHERE id = %s", (doc_id,))
    return doc_id


def _derived_with(
    conn: psycopg.Connection, *, a: str, b: str, rule: str, weight: float,
    evidence: dict[str, Any],
) -> None:
    src, dst = (a, b) if a < b else (b, a)
    conn.execute(
        "INSERT INTO derived_links (src_document_id, dst_document_id, rule, evidence,"
        " weight) VALUES (%s, %s, %s, %s::jsonb, %s)",
        (src, dst, rule, json.dumps(evidence), weight),
    )


def _get(client: TestClient, url: str) -> dict[str, Any]:
    response = client.get(url)
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _ids(payload: dict[str, Any]) -> set[str]:
    return {n["id"] for n in payload["nodes"]}


@pytest.fixture
def bridged(test_db: psycopg.Connection) -> None:
    """open → confidential → far, and open → draft → far (the depth-3 pin)."""
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _set_draft(test_db, _make_doc(test_db, doc_id=DRAFT_ID, title="Unpublished Draft"))
    _make_doc(test_db, doc_id=FAR, title="Far Away Note")
    _link(test_db, src=DOC_A, dst=DOC_S)
    _link(test_db, src=DOC_S, dst=FAR)
    _link(test_db, src=DOC_A, dst=DRAFT_ID)
    _link(test_db, src=DRAFT_ID, dst=FAR)


@pytest.mark.parametrize("url", [f"/api/notes/{DOC_A}/graph?depth=3", f"/api/notes/{DOC_A}/graph"])
def test_depth_3_never_traverses_a_confidential_or_draft_bridge(
    client: TestClient, bridged: None, url: str
) -> None:
    payload = _get(client, url)

    assert _ids(payload) == {DOC_A}
    for leaked in (FAR, "Far Away Note", DRAFT_ID, "Unpublished Draft", SEALED_TITLE):
        assert leaked not in json.dumps(payload)


def test_an_opted_in_session_reaches_far_only_through_the_confidential_bridge(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any, bridged: None
) -> None:
    client = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True)

    payload = _get(client, f"/api/notes/{DOC_A}/graph?depth=3")

    assert _ids(payload) == {DOC_A, DOC_S, FAR}
    assert {n["id"]: n["distance"] for n in payload["nodes"]} == {DOC_A: 0, DOC_S: 1, FAR: 2}


def test_the_rooted_new_shape(client: TestClient, test_db: psycopg.Connection) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _make_doc(test_db, doc_id=DOC_C, title="Budget Review")
    _link(test_db, src=DOC_A, dst=DOC_B)
    _link(test_db, src=DOC_B, dst=DOC_C)

    one = _get(client, f"/api/notes/{DOC_A[:8]}/graph?depth=1")
    two = _get(client, f"/api/notes/{DOC_A}/graph?depth=2")

    assert (one["scope"], one["root"], one["depth"]) == ("note", DOC_A, 1)
    assert _ids(one) == {DOC_A, DOC_B}
    assert _ids(two) == {DOC_A, DOC_B, DOC_C}
    assert one["nodes"][0] == {
        "id": DOC_A, "title": "Planning Sync", "tier": "vault", "source": None,
        "content_type": "note", "folder": "notes", "tags": [],
        "date": one["nodes"][0]["date"], "distance": 0,
    }
    assert len(one["nodes"][0]["date"]) == 10
    assert one["edges"] == [{"src": DOC_A, "dst": DOC_B, "kind": "wiki"}]
    assert one["corpus_linked"] is True and one["derived_built"] is False


@pytest.mark.parametrize("depth", ["0", "4", "-1", "abc", "", "1.5", "２"])
def test_an_invalid_depth_is_a_typed_400(
    client: TestClient, test_db: psycopg.Connection, depth: str
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")

    response = client.get(f"/api/notes/{DOC_A}/graph", params={"depth": depth})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_depth"
    assert "Planning Sync" not in response.text


@pytest.mark.parametrize("url_suffix", ["/graph?depth=1", "/graph"])
def test_a_draft_root_is_a_typed_403_on_both_shapes(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any, url_suffix: str
) -> None:
    _set_draft(test_db, _make_doc(test_db, doc_id=DRAFT_ID, title="Unpublished Draft"))
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _link(test_db, src=DRAFT_ID, dst=DOC_B)
    client = _client(
        test_db, tmp_path, fake_embedder,
        serve_confidential_titles=True, raise_server_exceptions=False,
    )

    response = client.get(f"/api/notes/{DRAFT_ID}{url_suffix}")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "graph_draft"
    for leaked in ("Unpublished Draft", "Vendor Evaluation", DOC_B):
        assert leaked not in response.text


def test_a_confidential_root_is_a_typed_403_on_the_new_shape(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any
) -> None:
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))

    response = _client(test_db, tmp_path, fake_embedder).get(
        f"/api/notes/{DOC_S}/graph?depth=2"
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "graph_withheld"
    assert SEALED_TITLE not in response.text


@pytest.mark.parametrize("url_suffix", ["/graph?depth=1", "/graph"])
def test_links_only_among_withheld_documents_are_not_corpus_links(
    client: TestClient, test_db: psycopg.Connection, url_suffix: str
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _set_draft(test_db, _make_doc(test_db, doc_id=DRAFT_ID, title="Unpublished Draft"))
    _link(test_db, src=DOC_S, dst=DRAFT_ID)
    _link(test_db, src=DOC_A, dst=DRAFT_ID)

    assert _get(client, f"/api/notes/{DOC_A}{url_suffix}")["corpus_linked"] is False


def test_an_isolated_note_knows_the_vault_has_links(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=LONE_ID, title="Lone Note")
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _link(test_db, src=DOC_A, dst=DOC_B)

    payload = _get(client, f"/api/notes/{LONE_ID}/graph?depth=1")

    assert _ids(payload) == {LONE_ID}
    assert payload["corpus_linked"] is True


def test_a_bridge_missing_from_the_attribute_read_drops_the_node_behind_it(
    client: TestClient, test_db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _make_doc(test_db, doc_id=DOC_C, title="Budget Review")
    _link(test_db, src=DOC_A, dst=DOC_B)
    _link(test_db, src=DOC_B, dst=DOC_C)
    real = queries_graph.graph_node_attributes

    def without_bridge(conn: Any, ids: Any, *, exclude_confidential: bool) -> Any:
        rows = real(conn, ids, exclude_confidential=exclude_confidential)
        return {k: v for k, v in rows.items() if k != DOC_B}

    monkeypatch.setattr(queries_graph, "graph_node_attributes", without_bridge)

    payload = _get(client, f"/api/notes/{DOC_A}/graph?depth=2")

    assert _ids(payload) == {DOC_A}
    assert "Budget Review" not in json.dumps(payload)


# ------------------------------------------------------------- GET /api/graph --


def test_the_global_graph_lists_every_published_gated_document(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _make_doc(test_db, doc_id=LONE_ID, title="Lone Note")
    _make_doc(test_db, doc_id=INGESTED_ID, title="Ingested Orphan", kind="ingested")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _set_draft(test_db, _make_doc(test_db, doc_id=DRAFT_ID, title="Unpublished Draft"))
    _link(test_db, src=DOC_A, dst=DOC_B)
    _link(test_db, src=DOC_A, dst=DOC_S)
    _link(test_db, src=DOC_A, dst=DRAFT_ID)

    payload = _get(client, "/api/graph")

    assert (payload["scope"], payload["root"], payload["depth"]) == ("all", None, None)
    assert _ids(payload) == {DOC_A, DOC_B, LONE_ID, INGESTED_ID}
    assert {n["id"]: n["tier"] for n in payload["nodes"]}[INGESTED_ID] == "ingested"
    assert all(n["distance"] is None for n in payload["nodes"])
    assert payload["edges"] == [{"src": DOC_A, "dst": DOC_B, "kind": "wiki"}]
    assert payload["total_nodes"] == 4
    for leaked in (SEALED_TITLE, DOC_S, "Unpublished Draft", DRAFT_ID):
        assert leaked not in json.dumps(payload)


def test_the_global_graph_names_confidential_notes_only_when_titles_are_served(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))

    payload = _get(
        _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True),
        "/api/graph",
    )

    assert _ids(payload) == {DOC_A, DOC_S}


def test_the_global_graph_on_an_empty_corpus(client: TestClient) -> None:
    payload = _get(client, "/api/graph")

    assert payload["nodes"] == [] and payload["edges"] == []
    assert payload["total_nodes"] == 0
    assert payload["corpus_linked"] is False and payload["derived_built"] is False


def test_the_global_graph_database_failure_is_a_leak_free_503(
    tmp_path: Path, fake_embedder: Any
) -> None:
    @contextlib.contextmanager
    def broken_factory() -> Any:
        raise psycopg.OperationalError("connection refused to 10.0.0.1:5432")
        yield  # pragma: no cover

    app = create_app(_context(broken_factory, tmp_path, fake_embedder))
    response = TestClient(app, base_url=ORIGIN).get("/api/graph")

    assert response.status_code == 503
    assert "10.0.0.1" not in response.text


@pytest.mark.parametrize("url", ["/api/graph", f"/api/notes/{DOC_A}/graph?depth=2"])
def test_every_graph_read_runs_in_one_repeatable_read_snapshot(
    client: TestClient, test_db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch,
    url: str,
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    seen: list[tuple[Any, ...] | None] = []
    real = queries_graph.corpus_flags

    def recording(conn: Any, *, exclude_confidential: bool) -> tuple[bool, bool]:
        seen.append(
            conn.execute("SELECT current_setting('transaction_isolation')").fetchone()
        )
        return real(conn, exclude_confidential=exclude_confidential)

    monkeypatch.setattr(queries_graph, "corpus_flags", recording)

    _get(client, url)

    assert seen == [("repeatable read",)]
    assert test_db.autocommit is True


# ------------------------------------------------ no sensitivity, G14 evidence --


@pytest.mark.parametrize("titles", [False, True])
@pytest.mark.parametrize(
    "url",
    ["/api/graph"] + [f"/api/notes/{DOC_A}/graph?depth={d}" for d in (1, 2, 3)],
)
def test_no_sensitivity_key_or_value_in_any_graph_response(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any,
    titles: bool, url: str,
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _make_doc(test_db, doc_id=FAR, title="Far Away Note")
    _link(test_db, src=DOC_A, dst=DOC_B)
    _link(test_db, src=DOC_A, dst=DOC_S)
    _link(test_db, src=DOC_S, dst=FAR)
    client = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=titles)

    text = client.get(url).text

    assert "sensitivity" not in text
    assert CONFIDENTIAL not in text and f'"{DEFAULT_SENSITIVITY}"' not in text
    assert (SEALED_TITLE in text) is titles, "anti-vacuity: the lens was applied"


_HOSTILE_EVIDENCE = {
    "participant": "synthetic.person@example.invalid",
    "thread_id": "thread-SYNTH-0001",
    "krisp_date": "2026-11-01",
    "gmail_date": "2026-11-02",
    "subject": "SYNTH-SECRET",
    "shared_count": 3,
    "day_delta": 1,
}


@pytest.mark.parametrize("titles", [False, True])
@pytest.mark.parametrize("url", ["/api/graph", f"/api/notes/{DOC_A}/graph?depth=1"])
def test_derived_evidence_ships_only_the_allowlisted_summary(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any,
    titles: bool, url: str,
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    _derived_with(
        test_db, a=DOC_A, b=DOC_B, rule="same_day_participant", weight=0.7,
        evidence=_HOSTILE_EVIDENCE,
    )
    client = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=titles)

    payload = _get(client, url)
    text = json.dumps(payload)

    assert payload["edges"] == [
        {"src": DOC_A, "dst": DOC_B, "kind": "derived", "rule": "same_day_participant",
         "weight": 0.7, "evidence": {"shared_count": 3, "day_delta": 1}},
    ]
    assert payload["derived_built"] is True
    # As JSON keys: the rule name ``same_day_participant`` legitimately ships.
    for key in ("participant", "thread_id", "krisp_date", "gmail_date", "subject"):
        assert f'"{key}":' not in text
    for value in ("synthetic.person@example.invalid", "thread-SYNTH-0001", "SYNTH-SECRET"):
        assert value not in text


@pytest.mark.parametrize(("bodies", "has_evidence"), [(False, False), (True, True)])
def test_a_confidential_endpoint_ships_evidence_only_when_bodies_are_served(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any,
    bodies: bool, has_evidence: bool,
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _derived_with(
        test_db, a=DOC_A, b=DOC_S, rule="shared_participant", weight=0.4,
        evidence={"shared_count": 3, "participant": "synthetic.person@example.invalid"},
    )
    client = _client(
        test_db, tmp_path, fake_embedder,
        serve_confidential_titles=True, serve_confidential_bodies=bodies,
    )

    for url in ("/api/graph", f"/api/notes/{DOC_A}/graph?depth=1"):
        (edge,) = _get(client, url)["edges"]
        assert edge["rule"] == "shared_participant" and edge["weight"] == 0.4
        assert ("evidence" in edge) is has_evidence
        if has_evidence:
            assert edge["evidence"] == {"shared_count": 3}
