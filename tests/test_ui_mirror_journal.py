"""End-to-end ingested mirror edits, recovery and startup import fences."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import psycopg
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from brain.ui.app import create_app
from brain.vault.export import export_vault
from brain.vault.frontmatter import dump_frontmatter, parse_frontmatter
from brain.vault.sync import sync_one_file, sync_vault

from . import test_ui_routes as routes

ui_cfg = routes.ui_cfg
ui_vault = routes.ui_vault
ingested = routes.ingested
client = routes.client
HEADERS = routes.WRITE_HEADERS


@pytest.fixture
def managed(
    test_db: psycopg.Connection[Any],
    ui_vault: Path,
    fake_embedder: Any,
    ingested: dict[str, str],
    client: TestClient,
) -> tuple[str, Path, dict[str, Any]]:
    export_vault(test_db, vault_path=ui_vault)
    report = sync_vault(test_db, embedder=fake_embedder, vault_path=ui_vault)
    assert not report.errors
    (path,) = routes._mirror_files(ui_vault)
    url = "/api/notes/" + ingested["id"]
    return url, path, client.get(url).json()


def _payload(token: dict[str, Any], kind: str = "mixed") -> dict[str, Any]:
    result = {key: token[key] for key in ("body_hash", "metadata_hash")}
    if kind in {"body", "mixed"}:
        result["body"] = "Synthetic browser revision"
    if kind in {"tags", "mixed"}:
        result["tags"] = ["browser-tag"]
    if kind in {"title", "mixed"}:
        result["title"] = "Synthetic revised title"
    return result


@pytest.mark.parametrize("kind", ["body", "tags", "title", "mixed"])
@pytest.mark.parametrize("change", ["external", "metadata", "delete"])
def test_precommit_conflict(
    client: TestClient,
    managed: tuple[str, Path, dict[str, Any]],
    change: str,
    kind: str,
    test_db: psycopg.Connection[Any],
    ingested: dict[str, str],
) -> None:
    url, path, token = managed
    fm, body = parse_frontmatter(path.read_text())
    if change == "delete":
        path.unlink()
    else:
        if change == "metadata":
            fm["tags"] = ["unimported"]
        else:
            body += "\nUnexpected external edit."
        path.write_text(dump_frontmatter(fm, body))
    expected = path.read_bytes() if path.exists() else None
    before = routes._stored(test_db, ingested["id"])
    reply = client.put(url, headers=HEADERS, json=_payload(token, kind))
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "mirror_conflict"
    assert routes._stored(test_db, ingested["id"]) == before
    assert (path.read_bytes() if path.exists() else None) == expected
    assert str(path) not in reply.text and "Unexpected external edit" not in reply.text


def test_hand_edit_import_is_intentional(
    client: TestClient,
    managed: tuple[str, Path, dict[str, Any]],
    fake_embedder: Any,
    ui_vault: Path,
    test_db: psycopg.Connection[Any],
) -> None:
    url, path, token = managed
    fm, _ = parse_frontmatter(path.read_text())
    path.write_text(dump_frontmatter(dict(fm, extra="manual"), "Import this revision."))
    result = sync_one_file(test_db, embedder=fake_embedder, vault_path=ui_vault, file_path=path)
    assert not result.errors
    assert client.put(url, headers=HEADERS, json=_payload(token)).status_code == 409
    fresh = client.get(url).json()
    assert fresh["body"] == "Import this revision."
    saved = client.put(url, headers=HEADERS, json=_payload(fresh))
    assert saved.status_code == 200, saved.text
    assert parse_frontmatter(path.read_text())[0]["extra"] == "manual"


@pytest.mark.parametrize("kind", ["body", "tags", "mixed"])
def test_failed_publication_blocks_restart_and_allows_reviewed_retry(
    client: TestClient,
    managed: tuple[str, Path, dict[str, Any]],
    fake_embedder: Any,
    ui_vault: Path,
    test_db: psycopg.Connection[Any],
    ingested: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    import os

    url, path, token = managed
    before = routes._stored(test_db, ingested["id"])
    old_bytes = path.read_bytes()

    def fail(*args: Any, **kwargs: Any) -> None:
        raise OSError("Synthetic private device error")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        response = client.put(url, headers=HEADERS, json=_payload(token, kind))
    assert response.status_code == 409 and response.json()["error"]["code"] == "mirror_pending"
    assert "Synthetic private" not in response.text and str(path) not in response.text
    committed = routes._stored(test_db, ingested["id"])
    assert committed != before and path.read_bytes() == old_bytes

    report = sync_vault(test_db, vault_path=ui_vault, embedder=fake_embedder)
    assert report.errors and routes._stored(test_db, ingested["id"]) == committed
    assert path.read_bytes() == old_bytes
    pending = client.get(url).json()
    assert pending["mirror_pending"] is True
    operation = pending["mirror_token"]
    assert len(operation) == 32 and int(operation, 16)
    assert operation not in response.text
    recovery = url + "/mirror/retry"
    rejected = client.post(recovery, headers=HEADERS, json={"mirror_token": "0" * 32})
    assert rejected.status_code == 409 and path.read_bytes() == old_bytes
    read_only = replace(cast(Starlette, client.app).state.ui, read_only=True)
    restricted = TestClient(create_app(read_only), base_url=routes.ORIGIN)
    assert "mirror_token" not in restricted.get(url).text
    assert (
        restricted.post(
            recovery,
            headers=HEADERS,
            json={"mirror_token": operation},
        ).status_code
        == 403
    )
    retry = client.post(recovery, headers=HEADERS, json={"mirror_token": operation})
    assert retry.status_code == 200 and "mirror_token" not in retry.json()
    assert retry.json()["body"] == pending["body"]
    assert path.read_bytes() != old_bytes
    assert not sync_vault(test_db, vault_path=ui_vault, embedder=fake_embedder).errors
    assert routes._stored(test_db, ingested["id"]) == committed
    replay = client.post(recovery, headers=HEADERS, json={"mirror_token": operation})
    assert replay.status_code == 409
