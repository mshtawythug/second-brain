"""UI-07: ``GET /api/notes/{id}`` names a vault note's source as ``vault``.

An authored vault note has no ``sources`` row, so the stored ``source_kind`` is
NULL and the inspector's meta line drew it as "—". The payload now reports
``"vault"`` for a vault-tier note whose stored kind is NULL. ``vault`` rather
than ``manual``: ``manual`` is a real source kind, and claiming these notes as
``manual`` is the CLI's BL-76 defect, which the UI must not repeat.

An ingested note keeps its stored kind, and an ingested row with no source
keeps ``null``: the substitution is for the vault tier only.

Real Postgres (``test_db``), a ``tmp_path`` vault, the fake embedder. All data
is synthetic.
"""
from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.ingest import ingest_document
from brain.ingest.stdin import make_doc
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.vault import init_vault
from brain.vault.note_builder import create_vault_note

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

ORIGIN = "http://127.0.0.1:8765"


@pytest.fixture
def ui_cfg(tmp_path: Path) -> Config:
    vault = tmp_path / "vault"
    vault.mkdir()
    init_vault(vault)
    return Config(
        database_url="postgresql://unused/in/these/tests",
        vault_path=vault,
        embedder="none",
    )


@pytest.fixture
def client(
    test_db: psycopg.Connection[Any], ui_cfg: Config, fake_embedder: Any
) -> TestClient:
    @contextlib.contextmanager
    def conn_factory() -> Any:
        yield test_db

    context = UiContext(
        cfg=ui_cfg,
        conn_factory=conn_factory,
        embedder=fake_embedder,
        search_fn=lambda *a, **k: [],
        allowed_origin=ORIGIN,
        logging_enabled=False,
    )
    return TestClient(create_app(context), base_url=ORIGIN)


def _note(client: TestClient, document_id: str) -> dict[str, Any]:
    response = client.get(f"/api/notes/{document_id}")
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _stored_source_kind(conn: psycopg.Connection[Any], document_id: str) -> Any:
    row = conn.execute(
        "SELECT s.kind FROM documents d LEFT JOIN sources s ON s.id = d.source_id "
        "WHERE d.id = %s",
        (document_id,),
    ).fetchone()
    assert row is not None
    return row[0]


def test_a_vault_note_reports_vault_as_its_source(
    client: TestClient,
    test_db: psycopg.Connection[Any],
    ui_cfg: Config,
    fake_embedder: Any,
) -> None:
    """The QA case: an authored note's source was ``null`` and drawn as "—"."""
    doc_id = create_vault_note(
        test_db,
        cfg=ui_cfg,
        vault_path=ui_cfg.vault_path,
        title="Synthetic Planning Note",
        body="Three open threads.\n",
        tags=["planning"],
        template="note",
        folder="projects",
        embedder=fake_embedder,
    )
    # The premise: the note really has no source, so the payload's value is
    # the route's substitution and not a stored kind.
    assert _stored_source_kind(test_db, doc_id) is None

    payload = _note(client, doc_id)

    assert payload["tier"] == "vault"
    assert payload["source_kind"] == "vault"


def test_an_ingested_note_keeps_its_stored_source_kind(
    client: TestClient, test_db: psycopg.Connection[Any], fake_embedder: Any
) -> None:
    doc_id = ingest_document(
        test_db,
        embedder=fake_embedder,
        doc=make_doc(
            content="Synthetic transcript of a planning call.",
            title="Synthetic Planning Call",
            content_type="transcript",
        ),
        source_kind="krisp",
        source_external_id="meeting-ui07-1",
        enrich=False,
    ).document_id

    payload = _note(client, str(doc_id))

    assert payload["tier"] == "ingested"
    assert payload["source_kind"] == "krisp"


def test_an_ingested_note_with_no_source_stays_null(
    client: TestClient, test_db: psycopg.Connection[Any]
) -> None:
    """The substitution is for the vault tier only, not for every NULL.

    The ingest pipeline refuses to write a row with neither a source kind nor a
    source path, so the row is inserted directly: it stands for whatever older
    or hand-made ingested row has no ``sources`` link, if any exists.
    """
    doc_id = "c7070707-0000-4000-8000-000000000001"
    test_db.execute(
        "INSERT INTO documents (id, title, content, content_hash, content_type, kind) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (doc_id, "Synthetic Unsourced Row", "Synthetic text with no source.",
         f"hash-{doc_id}", "note", "ingested"),
    )
    assert _stored_source_kind(test_db, doc_id) is None

    payload = _note(client, doc_id)

    assert payload["tier"] == "ingested"
    assert payload["source_kind"] is None
