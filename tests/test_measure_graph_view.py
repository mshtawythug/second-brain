"""Regression checks for the GS-08 synthetic graph measurement scripts."""
from __future__ import annotations

from typing import Any

import pytest

from scripts import measure_graph_server as server
from scripts import measure_graph_view as view
from tests import ui_graph_tab_harness as harness
from tests.graph_clique_fixture import DEFAULT_DOCS, DEFAULT_SEED, clique_corpus

pytestmark = pytest.mark.nodb


def test_legacy_random_sizes_are_still_the_default() -> None:
    assert view._options([]).sizes == [(1500, 6000), (3000, 15000)]
    assert view._options(["--sizes", "8x13", "12x23"]).sizes == [(8, 13), (12, 23)]


@pytest.mark.parametrize("args", [
    ["--shape", "clique", "--sizes", "2200x30000"],
    ["--docs", "2200"], ["--mode", "plain"],
    ["--shape", "clique", "--docs", "0"],
    ["--shape", "clique", "--docs", "3001"],
])
def test_clique_flags_cannot_mislabel_a_random_graph(args: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        view._options(args)
    assert exit_info.value.code == 2


def test_clique_defaults_match_the_documented_baseline() -> None:
    args = view._options(["--shape", "clique"])
    assert args.docs == DEFAULT_DOCS == 2200
    assert args.mode == "both"
    assert server.SEED == DEFAULT_SEED == 7


def test_same_corpus_backs_both_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_random(*args: Any, **kwargs: Any) -> None:
        pytest.fail("clique measurements must not use big_graph")

    monkeypatch.setattr(harness, "big_graph", no_random)
    docs = 400
    api = view._clique_api(docs)
    corpus = clique_corpus(n_docs=docs)
    backbone = api.stubs["/api/graph"]
    full = api.stubs["/api/graph?derived=all"]
    assert {node["id"] for node in full["nodes"]} == set(corpus.ids)
    assert len(full["edges"]) == len(corpus.wiki) + len(corpus.r2)
    assert len(full["edges"]) > len(backbone["edges"])
    assert len(backbone["edges"]) + backbone["hidden_derived"] == len(full["edges"])
    assert full["derived_mode"] == "all"
    strong = api.stubs["/api/graph?derived=strong"]
    assert strong["derived_mode"] == "strong"
    assert len(strong["edges"]) == len(corpus.wiki)
    assert strong["hidden_derived"] == len(corpus.r2)


def test_server_reports_response_bytes_outside_the_timing_loop(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    class Response:
        status_code = 200
        content = b'{ "nodes": [], "edges": [] }'

        @staticmethod
        def json() -> dict[str, Any]:
            return {"nodes": [], "edges": []}

    class Client:
        def get(self, path: str) -> Response:
            return Response()

    monkeypatch.setattr(server, "RUNS", 3)
    sample = server._time(Client(), "/api/graph")
    server._report("sample", *sample)
    output = capsys.readouterr().out
    assert f"{len(Response.content)} bytes" in output
    assert "median" in output and "max" in output


@pytest.mark.parametrize("size", ["1x0", "4x13", "3x-1", "0x1"])
def test_impossible_random_sizes_fail_before_sampling(size: str) -> None:
    # big_graph keeps sampling until it has enough distinct ordered pairs.
    with pytest.raises(SystemExit) as exit_info:
        view._options(["--sizes", size])
    assert exit_info.value.code == 2


def test_both_modes_share_one_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[tuple[harness.Api, str]] = []

    def record(
        browser: Any, origin: str, api: harness.Api, mode: str, connected: set[str],
    ) -> None:
        corpus = clique_corpus(n_docs=400)
        expected = {doc for pair in corpus.wiki for doc in pair}
        expected.update(doc for a, b, _ in corpus.r2 for doc in (a, b))
        assert connected == expected
        runs.append((api, mode))

    overview: list[harness.Api] = []
    monkeypatch.setattr(view, "_overview", lambda browser, origin, api: overview.append(api))
    monkeypatch.setattr(view, "_measure_clique", record)
    view._clique(None, "unused", 400, "both")
    assert [mode for _, mode in runs] == ["global", "plain"]
    assert runs[0][0] is runs[1][0]
    assert overview == [runs[0][0]]


def test_participant_shape_reaches_the_payload() -> None:
    for share in (0.0, 0.9):
        corpus = clique_corpus(n_docs=120, seed=9, n_participants=12, owner_share=share)
        payload = harness.clique_graph(
            120, seed=9, n_participants=12, owner_share=share, derived="all",
        )
        assert len(payload["edges"]) == len(corpus.r2) + len(corpus.wiki)


def test_server_reports_unrooted_community_sizes(capsys: pytest.CaptureFixture[str]) -> None:
    payload = harness.clique_graph(120)
    sizes = [group["size"] for group in payload["communities"]]
    server._report("clique", [0.02], payload, 100)
    line = capsys.readouterr().out
    assert f"{len(sizes)} communities, largest {max(sizes)} of {sum(sizes)}" in line
    server._report("empty", [0.01], {"nodes": [], "edges": [], "communities": []}, 0)
    assert "0 communities, largest 0 of 0" in capsys.readouterr().out


def test_overview_fit_uses_all_groups_and_checks_halo_and_legibility() -> None:
    nodes = [{"id": f"group:{i}"} for i in range(6)] + [{"id": "note"}]
    sample = {"x0": 2, "x1": 98, "y0": 2, "y1": 18, "alpha": 1, "size": 12, "haloWidth": 4}
    labels = [
        dict(sample, id="group:0"), dict(sample, id="group:0"),
        dict(sample, id="group:1", x1=99), dict(sample, id="group:2", y0=1),
        dict(sample, id="group:3", alpha=0.2), dict(sample, id="group:4", size=6),
        dict(sample, id="note"),
    ]
    info = {"nodes": nodes, "labels": labels, "w": 100, "h": 20}
    assert view.overview_fit_count(info) == (1, 6)
