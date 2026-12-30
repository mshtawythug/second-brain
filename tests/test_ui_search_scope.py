"""The whole Notes search response must describe only the authorized corpus."""

from __future__ import annotations

from typing import Any

import psycopg
import pytest

from brain.config import Config
from brain.search import SearchDiagnostics, hybrid_search
from brain.ui import routes_search, telemetry
from brain.ui.queries import stored_sensitivity
from brain.vault.note_builder import create_vault_note

from . import test_ui_confidential as base

ui_cfg = base.ui_cfg
confidential_id = base.confidential_id
DB = psycopg.Connection[Any]
QUERY = "severance"


@pytest.mark.parametrize("visible", [0, 3])
@pytest.mark.parametrize(("titles", "bodies"), [(True, False), (False, False), (False, True)])
def test_hidden_matches_do_not_change_any_page(
    test_db: DB,
    ui_cfg: Config,
    fake_embedder: Any,
    confidential_id: str,
    visible: int,
    titles: bool,
    bodies: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even a hidden match after a public first page used to inflate its totals."""
    for i in range(visible):
        create_vault_note(
            test_db,
            cfg=ui_cfg,
            vault_path=ui_cfg.vault_path,
            title=f"Severance guide {i}",
            body=f"Severance guide {i} for severance\n",
            tags=["guide"],
            template="note",
            folder="projects",
            embedder=fake_embedder,
        )
    raw = SearchDiagnostics()
    hits = base._bypassing_search(
        test_db,
        embedder=fake_embedder,
        query=QUERY,
        fts_only=True,
        sensitivity="normal",
        limit=1,
        total_count=True,
        diagnostics=raw,
    )
    assert raw.total_documents == raw.fts_count == visible + 1
    assert (hits[0].document_id == confidential_id) == (visible == 0)
    logged: list[int] = []
    monkeypatch.setattr(
        telemetry,
        "record_ui_search",
        lambda conn, **kw: logged.append(kw["fts_count"]),
    )
    client = base._client(
        test_db,
        ui_cfg,
        fake_embedder,
        serve_confidential=bodies,
        serve_titles=titles,
        search_fn=base._bypassing_search,
    )

    def pages() -> list[dict[str, Any]]:
        responses = []
        for offset in (0, 1, 3):
            reply = client.get(
                "/api/search", params={"q": QUERY, "limit": 1, "offset": offset, "fts_only": 1}
            )
            assert reply.status_code == 200
            data = reply.json()
            assert data.pop("session_id")
            responses.append(data)
        return responses

    actual = pages()
    test_db.execute("DELETE FROM documents WHERE id=%s", (confidential_id,))
    expected = pages()
    assert actual == expected
    assert logged == [visible] * 6
    for page in actual:
        assert page["total_documents"] == page["fts_count"] == visible
        for hidden in (
            confidential_id,
            base.SUMMARY_TEXT,
            base.SECRET_PHRASE,
            "Compensation Review",
        ):
            assert hidden not in str(page)


@pytest.mark.parametrize("race", ["withdrawn", "missing", "unknown"])
def test_recheck_and_log_only_trusted_result(
    test_db: DB,
    ui_cfg: Config,
    fake_embedder: Any,
    confidential_id: str,
    race: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_db.execute("UPDATE documents SET sensitivity='normal' WHERE id=%s", (confidential_id,))
    client = base._client(test_db, ui_cfg, fake_embedder, serve_confidential=False)
    original = stored_sensitivity
    checks: list[list[str]] = []
    logged: list[int] = []

    def verify(conn: DB, ids: list[str]) -> dict[str, str]:
        checks.append(ids)
        if race == "withdrawn":
            test_db.execute(
                "UPDATE documents SET sensitivity='confidential' WHERE id=%s", (confidential_id,)
            )
            return original(conn, ids)
        return {} if race == "missing" else {confidential_id: "unknown"}

    monkeypatch.setattr(routes_search, "stored_sensitivity", verify)
    monkeypatch.setattr(
        telemetry,
        "record_ui_search",
        lambda conn, **kw: logged.append(kw["fts_count"]),
    )
    reply = client.get("/api/search?q=severance&fts_only=true")
    assert confidential_id not in reply.text
    if race == "withdrawn":
        assert reply.status_code == 200
        assert reply.json()["results"] == [] and logged == [0]
        assert reply.json()["fts_count"] == reply.json()["total_documents"] == 0
        assert "hr" not in str(reply.json()["facets"])
        assert checks == [[confidential_id], []]
    else:
        assert reply.status_code == 503 and reply.json()["error"]["code"] == "search_unavailable"
        assert "severance" not in reply.text and not logged
        assert checks == [[confidential_id], [confidential_id]]


def test_original_scope_reaches_every_leg(
    test_db: DB,
    ui_cfg: Config,
    fake_embedder: Any,
    confidential_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str | None] = []

    def observe(conn: DB, **kwargs: Any) -> Any:
        seen.append(kwargs["sensitivity"])
        return hybrid_search(conn, **kwargs)

    monkeypatch.setattr(routes_search, "hybrid_search", observe, raising=False)
    for bodies, titles in ((False, False), (False, True), (True, False), (True, True)):
        client = base._client(
            test_db,
            ui_cfg,
            fake_embedder,
            serve_confidential=bodies,
            serve_titles=titles,
        )
        r = client.get("/api/search?q=severance")
        assert (confidential_id in r.text) == (bodies and titles)
    assert seen == ["normal", "normal", "normal", None]
