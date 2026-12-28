"""PR-S's graph routes (U2-02 §2.3): ``GET /api/graph`` and the rooted ``?depth=`` shape.

Split from ``tests/test_ui_routes_graph.py`` so that file stays under the 800-line
ceiling; it reuses that module's seeding helpers and its ``client`` fixture rather
than copying them. A request without ``depth`` is depth 1 (PR-U retired the
ring's shape), so the cases parametrized over a bare URL pin that default.

Covers: depth-3 traversal never crossing a confidential or draft bridge (with
and without ``depth``), typed 400 ``invalid_depth``, the draft-root 403
``graph_draft`` (with and without ``depth``), ``corpus_linked`` from the gated
``corpus_flags``, the withheld-bridge reachability recompute, the global graph,
the one REPEATABLE READ snapshot, no ``sensitivity`` anywhere, and the G14
evidence allowlist under both lenses.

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

from brain.sensitivity import CONFIDENTIAL, DEFAULT_SENSITIVITY
from brain.ui import queries_graph
from brain.ui.app import create_app
from tests.test_ui_routes_graph import (
    DOC_A,
    DOC_B,
    DOC_C,
    DOC_S,
    ORIGIN,
    SEALED_TITLE,
    _client,
    _context,
    _link,
    _make_doc,
    _seal,
)

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture(name="client")
def _client_fixture(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any
) -> TestClient:
    return _client(test_db, tmp_path, fake_embedder)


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
def test_a_draft_root_is_a_typed_403_with_or_without_depth(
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


def test_the_global_graph_gates_confidential_notes_in_graph_data_on_its_own(
    client: TestClient, test_db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review, deferred 1: each gate proven separately. With the node
    attribute read made permissive, ``graph_data(exclude_confidential=strict)``
    alone must still keep the confidential note and its edge out."""
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _link(test_db, src=DOC_A, dst=DOC_S)
    real = queries_graph.graph_node_attributes
    asked: list[bool] = []

    def permissive(conn: Any, ids: list[str], *, exclude_confidential: bool) -> Any:
        asked.append(exclude_confidential)
        return real(conn, ids, exclude_confidential=False)

    monkeypatch.setattr(queries_graph, "graph_node_attributes", permissive)

    payload = _get(client, "/api/graph")

    assert asked == [True], "anti-vacuity: the strict session reached the stub"
    assert _ids(payload) == {DOC_A}
    assert payload["edges"] == []
    for leaked in (SEALED_TITLE, DOC_S):
        assert leaked not in json.dumps(payload)


@pytest.mark.parametrize("url", ["/api/graph", f"/api/notes/{DOC_A}/graph?depth=2",
                                 f"/api/notes/{DOC_A}/graph"])
def test_a_snapshot_on_a_busy_connection_is_the_typed_503(
    client: TestClient, test_db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch,
    url: str,
) -> None:
    """Security review, deferred 2: ``GraphSnapshotError`` is not a psycopg.Error,
    so it is mapped explicitly — the typed 503, naming nothing."""
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")

    @contextlib.contextmanager
    def busy(conn: Any) -> Any:
        raise queries_graph.GraphSnapshotError("inside a transaction on 10.0.0.1")
        yield conn  # pragma: no cover

    monkeypatch.setattr(queries_graph, "graph_snapshot", busy)

    response = client.get(url)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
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
