"""`?derived=backbone|strong|all` on both graph routes (GS-00).

The routes parse ``derived`` against an exact allowlist (typed 400
``invalid_derived`` otherwise, with or without ``depth``), default to the R2 backbone, keep
every root edge in a rooted payload, and count ``hidden_derived`` after the
confidential gate. No ``sensitivity`` key or value appears in any mode.
All ids, titles and evidence values are synthetic.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.sensitivity import CONFIDENTIAL
from tests.test_ui_routes_graph import DOC_A, DOC_S, _client, _make_doc, _seal
from tests.test_ui_routes_graph_depth import _derived_with, _get

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


def _k(i: int) -> str:
    return f"0c000000-0000-4000-8000-{i:012d}"


def _k6(conn: psycopg.Connection) -> list[str]:
    """K6 of R2 edges with ``shared_count(i, j) = i + j``: the backbone drops 1-2, 1-3, 2-3."""
    ids = [_make_doc(conn, doc_id=_k(i), title=f"Clique Note {i}") for i in range(1, 7)]
    for i in range(1, 7):
        for j in range(i + 1, 7):
            _derived_with(
                conn, a=_k(i), b=_k(j), rule="shared_participant", weight=0.4,
                evidence={"shared_count": i + j},
            )
    return ids


@pytest.fixture(name="client")
def _client_fixture(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any
) -> TestClient:
    return _client(test_db, tmp_path, fake_embedder)


@pytest.mark.parametrize(
    "value", ["", "ALL", "STRONG", "strong ", "backbone ", "all,backbone", "1"]
)
@pytest.mark.parametrize(
    "url", ["/api/graph", f"/api/notes/{DOC_A}/graph?depth=1", f"/api/notes/{DOC_A}/graph"]
)
def test_an_invalid_derived_is_a_typed_400(
    client: TestClient, test_db: psycopg.Connection, value: str, url: str
) -> None:
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")

    response = client.get(url, params={"derived": value})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_derived"
    assert "Planning Sync" not in response.text


@pytest.mark.parametrize(
    "url", ["/api/graph", f"/api/notes/{DOC_A}/graph?depth=1", f"/api/notes/{DOC_A}/graph"]
)
def test_a_repeated_derived_is_a_typed_400(
    client: TestClient, test_db: psycopg.Connection, url: str
) -> None:
    """Security LOW-1: not Starlette's last-value-wins, even when every value is allowed."""
    _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")

    response = client.get(url, params=[("derived", "backbone"), ("derived", "all")])

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_derived"


def test_the_global_graph_defaults_to_the_backbone(
    client: TestClient, test_db: psycopg.Connection
) -> None:
    _k6(test_db)

    default = _get(client, "/api/graph")
    backbone = _get(client, "/api/graph?derived=backbone")
    every = _get(client, "/api/graph?derived=all")

    assert default == backbone
    assert (len(default["edges"]), default["derived_mode"], default["hidden_derived"]) == (
        12, "backbone", 3,
    )
    assert (len(every["edges"]), every["derived_mode"], every["hidden_derived"]) == (15, "all", 0)
    assert {frozenset((e["src"], e["dst"])) for e in default["edges"]}.isdisjoint(
        {frozenset((_k(1), _k(2))), frozenset((_k(1), _k(3))), frozenset((_k(2), _k(3)))}
    )


@pytest.mark.parametrize("depth", [1, 2, 3])
def test_a_rooted_graph_keeps_every_root_edge(
    client: TestClient, test_db: psycopg.Connection, depth: int
) -> None:
    _k6(test_db)

    payload = _get(client, f"/api/notes/{_k(1)}/graph?depth={depth}")

    root_edges = [e for e in payload["edges"] if _k(1) in (e["src"], e["dst"])]
    assert len(root_edges) == 5, "1-2 and 1-3 survive only through the star rule"
    assert payload["derived_mode"] == "backbone"


def test_hidden_derived_is_counted_after_the_confidential_gate(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any
) -> None:
    _k6(test_db)
    _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title="Severance Terms"))
    for i in range(1, 7):
        _derived_with(
            test_db, a=DOC_S, b=_k(i), rule="shared_participant", weight=0.4,
            evidence={"shared_count": 99},
        )
    strict = _client(test_db, tmp_path, fake_embedder)
    opted_in = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True)

    withheld = _get(strict, "/api/graph")
    shown = _get(opted_in, "/api/graph")

    assert DOC_S not in {n["id"] for n in withheld["nodes"]}
    assert (len(withheld["edges"]), withheld["hidden_derived"]) == (12, 3)
    assert DOC_S in {n["id"] for n in shown["nodes"]}, "anti-vacuity: the gate mattered"
    assert shown["hidden_derived"] != withheld["hidden_derived"]


@pytest.mark.parametrize("derived", ["backbone", "strong", "all"])
@pytest.mark.parametrize("url", ["/api/graph", f"/api/notes/{_k(1)}/graph?depth=2"])
def test_no_sensitivity_in_any_mode(
    test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any, derived: str, url: str
) -> None:
    _k6(test_db)
    client = _client(test_db, tmp_path, fake_embedder)

    response = client.get(url, params={"derived": derived})

    assert response.status_code == 200
    assert "sensitivity" not in response.text and CONFIDENTIAL not in response.text


@pytest.mark.parametrize("depth", [1, 2, 3])
def test_strong_keeps_only_direct_shared_participants_on_a_rooted_clique(
    client: TestClient, test_db: psycopg.Connection[Any], depth: int,
) -> None:
    _k6(test_db)
    graph = _get(client, f"/api/notes/{_k(1)}/graph?depth={depth}&derived=strong")
    assert (graph["derived_mode"], graph["hidden_derived"], graph["truncated_edges"]) == (
        "strong", 10, 0,
    )
    assert len(graph["edges"]) == 5
    assert all(_k(1) in (e["src"], e["dst"]) for e in graph["edges"])


def test_strong_never_counts_inaccessible_pairs(
    client: TestClient, test_db: psycopg.Connection[Any],
) -> None:
    _k6(test_db)
    all_visible = _get(client, "/api/graph?derived=strong")
    assert all_visible["edges"] == [] and all_visible["hidden_derived"] == 15
    _seal(test_db, _k(6))
    test_db.execute("UPDATE documents SET draft = TRUE WHERE id = %s", (_k(5),))
    strict = _get(client, "/api/graph?derived=strong")
    assert (len(strict["nodes"]), strict["hidden_derived"], strict["truncated_edges"]) == (4, 6, 0)
    assert {n["id"] for n in strict["nodes"]} == {_k(i) for i in range(1, 5)}
