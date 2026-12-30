"""Full-scope Workbench analysis must never infer a complete graph from a drawing."""

from __future__ import annotations

import contextlib
import itertools
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.ui import graph_payload
from brain.ui.app import create_app
from brain.vault.graph import GraphData, GraphEdge, GraphNode, graph_data
from tests.test_ui_routes_graph import ORIGIN, _client, _context, _link, _seal
from tests.test_ui_routes_graph_depth import _get
from tests.test_ui_routes_graph_derived import _k, _k6

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")
ALL = "/api/graph?derived=all"
SCORE = "/api/graph/workbench"


def _query(payload: dict[str, Any], **values: str) -> dict[str, str]:
    return {"revision": payload["revision"], "lens": "evidence", "show_unconnected": "0", **values}


@pytest.fixture
def capped(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    _k6(test_db)
    monkeypatch.setattr(graph_payload, "GLOBAL_EDGE_CAP", 1)
    return _client(test_db, tmp_path, fake_embedder)


def test_capped_only_and_off_canvas_diagnostics(
    capped: TestClient,
    test_db: psycopg.Connection[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert "revision" not in _get(capped, "/api/graph")
    assert "revision" not in _get(capped, f"/api/notes/{_k(1)}/graph?depth=1&derived=all")
    payload = _get(capped, ALL)
    assert re.fullmatch("[0-9a-f]{64}", payload["revision"])
    assert payload["truncated_edges"] == 14
    query = _query(payload, selected="0")
    response = capped.get(SCORE, params=query)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["revision"] == query["revision"] and result["lens"] == "evidence"
    assert result["visible_nodes"] == result["matches"] == 6
    assert result["lit_nodes"] == list(range(6))
    assert result["visible_edges"] == result["ranked_count"] == len(result["ranked"]) == 15
    assert result["selected"] == 0
    diag = result["diagnostics"]
    assert diag["derived"] == 5 and diag["low"] and diag["more"] == 0
    assert diag["incoming"] == diag["outgoing"] == 0
    assert [r["id"] for r in diag["relations"]] == [_k(i) for i in range(2, 7)]
    assert result["ranked"][0]["src_title"] == "Clique Note 1"
    assert all(e["src"] == _k(1) for e in result["ranked"][:5])
    assert all(e["src"] != _k(1) for e in payload["edges"])
    monkeypatch.setattr(graph_payload, "GLOBAL_EDGE_CAP", 15)
    assert "revision" not in _get(capped, ALL)
    assert capped.get(SCORE, params=query).status_code == 409


def test_drafts_and_strictly_hidden_rows_never_change_revision_or_response(
    capped: TestClient,
    test_db: psycopg.Connection[Any],
) -> None:
    _seal(test_db, _k(5))
    test_db.execute("UPDATE documents SET draft = TRUE WHERE id = %s", (_k(6),))
    first = _get(capped, ALL)
    query = _query(first, selected="1")
    result = capped.get(SCORE, params=query)
    assert result.status_code == 200 and result.json()["ranked_count"] == 6
    test_db.execute("UPDATE documents SET title = 'Hidden' WHERE id IN (%s, %s)", (_k(5), _k(6)))
    _link(test_db, src=_k(1), dst=_k(5))
    assert _get(capped, ALL) == first
    assert capped.get(SCORE, params=query).content == result.content
    assert _k(5) not in result.text and _k(6) not in result.text
    _seal(test_db, _k(1))
    stale = capped.get(SCORE, params=query)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_graph"
    assert "Clique" not in stale.text and first["revision"] not in stale.text


def test_withheld_evidence_is_absent_even_from_revision(
    capped: TestClient,
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
) -> None:
    _seal(test_db, _k(1))
    titles = _client(
        test_db,
        tmp_path,
        fake_embedder,
        serve_confidential_titles=True,
        serve_confidential_bodies=False,
    )
    bodies = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True)
    query = _query(_get(titles, ALL), selected="0")
    assert bodies.get(SCORE, params=query).status_code == 409
    result = titles.get(SCORE, params=query).json()
    assert all("evidence" not in r for r in result["diagnostics"]["relations"])
    assert "evidence" not in result["ranked"][0]
    assert "evidence" in result["ranked"][-1]
    before = _get(bodies, ALL)
    test_db.execute(
        """UPDATE derived_links SET evidence = '{"shared_count":988,"extra":"Withheld"}'
           WHERE src_document_id = %s""",
        (_k(1),),
    )
    assert titles.get(SCORE, params=query).json() == result
    assert bodies.get(SCORE, params=_query(before)).status_code == 409
    visible = bodies.get(SCORE, params=_query(_get(bodies, ALL), selected="0"))
    assert visible.json()["ranked"][0]["evidence"] == {"shared_count": 988}
    assert "Withheld" not in visible.text and "sensitivity" not in visible.text


def test_index_resolution_is_after_stale_check_and_before_filters(capped: TestClient) -> None:
    query = _query(_get(capped, ALL))
    for key, value in [
        ("lens", "unknown"),
        ("revision", "BAD"),
        ("selected", "-1"),
        ("selected", "6"),
        ("selected", "01"),
        ("selected", "２"),
        ("source", "0"),
        ("source", "3000"),
        ("show_unconnected", "yes"),
        ("tier", "draft"),
        ("unknown", "Withheld"),
    ]:
        response = capped.get(SCORE, params={**query, key: value})
        assert (
            response.status_code == 400 and response.json()["error"]["code"] == "invalid_workbench"
        )
        assert "Withheld" not in response.text
    for key, value in [*query.items(), ("source", "missing"), ("tier", "vault"), ("selected", "1")]:
        response = capped.get(SCORE, params=[*{**query, key: value}.items(), (key, value)])
        assert response.status_code == 400
    assert (
        capped.get(SCORE, params={**query, "revision": "0" * 64, "selected": "6"}).status_code
        == 409
    )
    empty = capped.get(SCORE, params={**query, "selected": "0", "tier": "ingested"}).json()
    assert empty["matches"] == empty["visible_nodes"] == empty["visible_edges"] == 0
    assert empty["selected"] is None and empty["diagnostics"] is None and empty["lit_nodes"] == []


def test_token_and_readonly(
    capped: TestClient,
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
) -> None:
    ctx = _context(lambda: contextlib.nullcontext(test_db), tmp_path, fake_embedder)
    client = TestClient(
        create_app(replace(ctx, token="synthetic", read_only=True)), base_url=ORIGIN
    )
    query = _query(_get(capped, ALL))
    assert client.get(SCORE, params=query).status_code == 403
    headers = {"X-Brain-UI-Token": "synthetic"}
    assert client.get(SCORE, params=query, headers=headers).status_code == 200
    assert client.post(SCORE, params=query, headers=headers).status_code == 403


@pytest.mark.nodb
@pytest.mark.parametrize("count", [14999, 15000, 15001])
def test_exact_boundaries_and_late_strong_evidence(count: int) -> None:
    ids = [_k(i) for i in range(175)]
    links = [
        GraphEdge(a, b, "derived", "", None, "shared_participant", 0.4, {})
        for a, b in itertools.islice(itertools.combinations(ids, 2), count)
    ]
    links[-1] = replace(links[-1], rule="shared_thread", weight=1.0)
    graph = GraphData([GraphNode(i, i, "vault") for i in ids], links)
    attrs = {i: graph_payload.NodeAttributes(None, None, (), None, "note", "normal") for i in ids}

    def build(**kwargs: Any) -> dict[str, Any]:
        return graph_payload.build_payload(
            graph,
            attrs,
            root=None,
            depth=None,
            corpus_linked=True,
            derived_built=True,
            serve_confidential_bodies=True,
            derived="all",
            **kwargs,
        )

    payload = build()
    assert ("revision" in payload) is (count > 15000)
    if count <= 15000:
        return
    from starlette.datastructures import QueryParams

    from brain.ui.workbench import parse_query

    response = build(workbench_query=parse_query(QueryParams(_query(payload))))
    assert response["ranked_count"] == count and len(response["ranked"]) == 40
    assert response["ranked"][0]["rule"] == "shared_thread"
    assert response["ranked"][0]["src"] == links[-1].src_document_id


def test_lenses_and_partner_order(
    capped: TestClient,
    test_db: psycopg.Connection[Any],
) -> None:
    _link(test_db, src=_k(1), dst=_k(3))
    _link(test_db, src=_k(3), dst=_k(1))
    _link(test_db, src=_k(2), dst=_k(1))
    # Precomposed and decomposed equivalents tie by ID. Supplementary
    # scalars sort after the BMP, where native JS string comparison differs.
    for i, value in enumerate(["A", "B", "C", "é", "e\u0301", "\U00010000"], 1):
        test_db.execute("UPDATE documents SET title = %s WHERE id = %s", (value, _k(i)))
    query = _query(_get(capped, ALL), selected="0")
    for lens, count in {
        "overview": 5,
        "incoming": 2,
        "outgoing": 1,
        "missing": 4,
        "evidence": 6,
        "suspicious": 6,
    }.items():
        data = capped.get(SCORE, params={**query, "lens": lens}).json()
        assert data["matches"] == count
        assert data["ranked_count"] == (15 if lens in ("evidence", "suspicious") else None)
        diag = data["diagnostics"]
        assert (diag["incoming"], diag["outgoing"], diag["derived"]) == (2, 1, 5)
        assert [r["id"] for r in diag["relations"]] == [_k(i) for i in [3, 2, 4, 5, 6]]
        assert [r["mutual"] for r in diag["relations"][:2]] == [True, False]
    test_db.execute("UPDATE documents SET title = %s WHERE id = %s", ("\ue000", _k(5)))
    payload = _get(capped, ALL)
    result = capped.get(SCORE, params=_query(payload, selected="0")).json()
    assert [r["id"] for r in result["diagnostics"]["relations"]][-2:] == [_k(5), _k(6)]
    none = capped.get(SCORE, params=_query(payload, lens="overview")).json()
    assert none["matches"] is None and none["lit_nodes"] is None
    missing = capped.get(SCORE, params=_query(payload, lens="missing")).json()
    assert missing["ranked_count"] == 6


def test_source_rows_and_node_cap(
    capped: TestClient,
    test_db: psycopg.Connection[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for i, source in enumerate(["slack", "slack", "gmail"], 1):
        test_db.execute(
            """WITH src AS (
                INSERT INTO sources (kind, external_id) VALUES (%s, %s) RETURNING id
            ) UPDATE documents SET source_id = (SELECT id FROM src) WHERE id = %s""",
            (source, f"synthetic-{i}", _k(i)),
        )
    monkeypatch.setattr(graph_payload, "GLOBAL_NODE_CAP", 3)
    monkeypatch.setattr(graph_payload, "GLOBAL_EDGE_CAP", 15_000)
    payload = _get(capped, ALL)
    assert payload["truncated_nodes"] == 3
    query = _query(payload, source="0", selected="2")
    view = capped.get(SCORE, params=query).json()
    assert view["visible_nodes"] == 5 and view["visible_edges"] == 10
    assert view["lit_nodes"] == [0, 1] and view["diagnostics"] is None
    assert capped.get(SCORE, params={**query, "source": ["0", "1"]}).status_code == 400
    absent = capped.get(SCORE, params={**query, "source": "missing"}).json()
    assert absent["visible_nodes"] == 3 and absent["lit_nodes"] == []
    assert absent["ranked_count"] == 3
    test_db.execute("UPDATE documents SET title = 'Revised' WHERE id = %s", (_k(6),))
    assert capped.get(SCORE, params=query).status_code == 409


def test_flag_or_policy_change_invalidates_positions(
    capped: TestClient,
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain.ui import queries_graph

    before = _get(capped, ALL)
    other = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True)
    assert other.get(SCORE, params=_query(before)).status_code == 409
    monkeypatch.setattr(queries_graph, "corpus_flags", lambda *a, **kw: (True, False))
    assert capped.get(SCORE, params=_query(before)).status_code == 409


def test_already_cancelled_request_never_enters_a_snapshot(
    capped: TestClient,
    tmp_path: Path,
    fake_embedder: Any,
) -> None:
    from threading import Event

    from starlette.datastructures import QueryParams

    from brain.ui import routes_graph
    from brain.ui.errors import UiUnavailable
    from brain.ui.workbench import parse_query

    query = parse_query(QueryParams(_query(_get(capped, ALL))))
    ctx = _context(lambda: pytest.fail("cancelled work queried the DB"), tmp_path, fake_embedder)
    stop = Event()
    stop.set()
    with pytest.raises(UiUnavailable, match="cancelled"):
        routes_graph._read_global(ctx, "all", query, stop)


def test_disconnect_stops_in_flight_work(
    capped: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from threading import Event

    from starlette.requests import Request

    from brain.ui import routes_graph

    params = _query(_get(capped, ALL))
    started = Event()
    cancelled = Event()
    original = graph_data

    async def disconnected(request: Request) -> bool:
        return started.is_set()

    def delayed(*args: Any, **kwargs: Any) -> GraphData:
        started.set()
        assert cancelled.wait(2)
        return original(*args, **kwargs)

    def stop_factory() -> Event:
        return cancelled

    monkeypatch.setattr(Request, "is_disconnected", disconnected)
    monkeypatch.setattr(routes_graph, "graph_data", delayed)
    monkeypatch.setattr(routes_graph, "Event", stop_factory)
    response = capped.get(SCORE, params=params)
    assert response.status_code == 503 and cancelled.is_set()
    assert response.json()["error"]["code"] == "workbench_cancelled"


def test_workbench_read_boundary(
    capped: TestClient, test_db: psycopg.Connection[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from brain.ui import routes_graph

    query = _query(_get(capped, ALL))
    original = graph_data
    before = test_db.execute("SHOW statement_timeout").fetchone()
    checks = []

    def checked(conn: psycopg.Connection[Any], **kwargs: Any) -> GraphData:
        checks.append(conn.execute("SHOW statement_timeout").fetchone())
        assert conn.execute("SHOW transaction_read_only").fetchone() == ("on",)
        assert conn.execute("SHOW transaction_isolation").fetchone() == ("repeatable read",)
        return original(conn, **kwargs)

    monkeypatch.setattr(routes_graph, "graph_data", checked)
    assert capped.get(SCORE, params=query).status_code == 200
    assert checks == [("5s",)]
    assert test_db.execute("SHOW statement_timeout").fetchone() == before


def test_only_unrooted_drawings_need_communities(
    capped: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain.ui import graph_communities

    payload = _get(capped, ALL)
    assert payload["communities"]

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("a rooted request or a Workbench score ran community detection")

    monkeypatch.setattr(graph_communities, "communities", forbidden)
    assert "communities" not in _get(capped, f"/api/notes/{_k(1)}/graph?depth=1&derived=all")
    response = capped.get(SCORE, params=_query(payload))
    assert response.status_code == 200 and "communities" not in response.json()


@pytest.mark.parametrize("mode", ["backbone", "all", "strong"])
def test_communities_disregard_drafts_and_withheld_evidence(
    capped: TestClient, test_db: psycopg.Connection[Any], tmp_path: Path,
    fake_embedder: Any, mode: str,
) -> None:
    _seal(test_db, _k(1))
    test_db.execute("UPDATE documents SET draft = TRUE WHERE id = %s", (_k(6),))
    titles = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True,
                     serve_confidential_bodies=False)
    bodies = _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True)
    path = f"/api/graph?derived={mode}"
    strict = _get(capped, path)
    partial = _get(titles, path)
    complete = _get(bodies, path)
    assert _k(1) not in str(strict)
    assert _k(6) not in str((strict, partial, complete))
    assert any(g["hub_ids"] == [_k(1)] for g in partial["communities"])
    assert all(g["hub_ids"] != [_k(1)] for g in complete["communities"])
    test_db.execute(
        """UPDATE derived_links SET evidence = '{"shared_count":0}'
           WHERE src_document_id = %s""", (_k(1),),
    )
    assert _get(capped, path) == strict
    assert _get(titles, path) == partial
    assert _get(bodies, path)["communities"] != complete["communities"]
