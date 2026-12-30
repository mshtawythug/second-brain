"""Reader HTML, navigation and source contracts on both storage tiers."""

from __future__ import annotations

import re
from contextlib import nullcontext
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.ingest import ingest_document
from brain.ingest.stdin import make_doc
from brain.search import hybrid_search
from brain.ui import notes_service
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.vault.note_builder import create_vault_note

from . import test_ui_routes as routes
from .ui_reader_fixture import SOURCE

client = routes.client
read_only_client = routes.read_only_client
ui_cfg = routes.ui_cfg
ui_vault = routes.ui_vault
DB = psycopg.Connection[Any]


def _import(conn: DB, embedder: Any, body: str, kind: str) -> str:
    result = ingest_document(
        conn,
        embedder=embedder,
        doc=make_doc(content=body, title="Reader", content_type=kind),
        source_kind="manual",
        source_external_id="reader-example",
        enrich=False,
    )
    assert result.document_id
    return str(result.document_id)


def test_thread_outline(test_db: DB, fake_embedder: Any, client: TestClient) -> None:
    text = (
        "<details>\n<summary>First</summary>\n\nSee [^x]\n\n[^x]: ## Within\n\n"
        "</details>\n\n## Section"
    )
    url = "/api/notes/" + _import(test_db, fake_embedder, text, "email_thread")
    note = client.get(url).json()
    assert "thread-message" in note["html"]
    assert [h["id"] for h in note["headings"]] == re.findall(r'<h\d id="([^"]+)"', note["html"])


@pytest.fixture(params=["vault", "ingested"])
def reader_url(
    request: pytest.FixtureRequest, test_db: DB, ui_cfg: Config, fake_embedder: Any
) -> str:
    if request.param == "vault":
        key = create_vault_note(
            test_db,
            cfg=ui_cfg,
            vault_path=ui_cfg.vault_path,
            title="Reader",
            body=SOURCE,
            tags=[],
            template="note",
            folder="projects",
            embedder=fake_embedder,
        )
    else:
        key = _import(test_db, fake_embedder, SOURCE, "note")
    return "/api/notes/" + key


def test_reader_round_trip(
    reader_url: str, client: TestClient, read_only_client: TestClient
) -> None:
    first = client.get(reader_url).json()
    assert first["body"].strip() == SOURCE.strip()
    assert [h["id"] for h in first["headings"]] == ["alpha", "alpha-1"]
    for content in ("footnote-ref", "callout-note", 'math display="block"', "math-fallback"):
        assert content in first["html"]
    read = read_only_client.get(reader_url).json()
    assert read["html"] == first["html"] and read["headings"] == first["headings"]
    assert "body" not in read and "metadata_hash" not in read
    patch = {key: first[key] for key in ("body_hash", "metadata_hash")}
    assert (
        client.put(
            reader_url, headers=routes.WRITE_HEADERS, json={**patch, "tags": ["updated"]}
        ).status_code
        == 200
    )
    assert client.get(reader_url).json()["body"] == first["body"]
    update = {
        "body_hash": first["body_hash"],
        "body": SOURCE.replace("Compass point", "North point"),
    }
    assert client.put(reader_url, headers=routes.WRITE_HEADERS, json=update).status_code == 200
    assert client.put(reader_url, headers=routes.WRITE_HEADERS, json=update).status_code == 409
    reopened = client.get(reader_url).json()
    assert reopened["body"].strip() == update["body"].strip()
    assert "North point" in reopened["html"] and "footnote-ref" in reopened["html"]


@pytest.mark.parametrize("readonly", [True, False])
def test_reader_blocks_withheld_derivatives(
    reader_url: str,
    test_db: DB,
    ui_cfg: Config,
    fake_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
    readonly: bool,
) -> None:
    test_db.execute(
        "UPDATE documents SET sensitivity='confidential' WHERE id=%s", (reader_url.split("/")[-1],)
    )

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("entered renderer for a withheld document")

    for name in ("render_markdown", "extract_headings", "_wikilink_targets"):
        monkeypatch.setattr(notes_service, name, forbidden)
    context = UiContext(
        cfg=ui_cfg,
        conn_factory=lambda: nullcontext(test_db),
        embedder=fake_embedder,
        search_fn=hybrid_search,
        allowed_origin=routes.ORIGIN,
        logging_enabled=False,
        read_only=readonly,
        serve_confidential_bodies=False,
    )
    with TestClient(create_app(context), base_url=routes.ORIGIN) as restricted:
        result = restricted.get(reader_url)
        assert result.status_code == 200
        note = result.json()
        assert note["withheld"] and not note["html"] and not note.get("body")
        assert not (
            {"headings", "summary", "metadata_hash", "body_hash", "mirror_token"} & note.keys()
        )
        assert all(key not in result.text for key in ("Compass", "Needle", "Alpha", "_fnref"))


def test_remote_markdown_image_restricted_by_document_policy(
    client: TestClient,
    reader_url: str,
) -> None:
    first = client.get(reader_url).json()
    body = "> [!NOTE]\n> ![external](https://synthetic.invalid/pixel.jpg)"
    reply = client.put(
        reader_url,
        headers=routes.WRITE_HEADERS,
        json={"body_hash": first["body_hash"], "body": body},
    )
    assert reply.status_code == 200
    assert '<img src="https://synthetic.invalid/' in client.get(reader_url).json()["html"]
    policy = client.get("/").headers["content-security-policy"]
    assert "img-src 'self' data:;" in policy
