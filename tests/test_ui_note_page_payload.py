"""PR-R: what ``GET /api/notes/{id}`` adds for the note page (U2-07, U2-11).

* ``date`` (U2-11): ``coalesce(doc_date, ingested_at)`` (``doc_date`` is itself
  generated as ``coalesce(sent_at, ingested_at)``), the same date every
  listing row shows. ``ingested_at`` alone is reset by vault sync on each update.
* Card lists (U2-07): ``notes_service`` passes ``cards=True`` to the renderer for
  the home note (``index.md``) and a vault-tier note whose frontmatter
  ``cssclasses`` contains ``cards``; never for ingested content, whatever its
  body says.

Real Postgres (``test_db``), a ``tmp_path`` vault, the fake embedder. All data
is synthetic.
"""
from __future__ import annotations

import contextlib
from datetime import UTC, datetime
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
from brain.vault.note_builder import index_vault_note, write_vault_note

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

ORIGIN = "http://127.0.0.1:8765"
LIST_BODY = "- 🧠 **Doors** — the ways in\n- 📅 **Daily** — one page a day\n"
CARDS = 'class="cards"'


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


def _vault_note(
    conn: psycopg.Connection[Any], cfg: Config, embedder: Any, *, title: str,
    rename_to: str | None = None, extra: dict[str, str] | None = None,
) -> str:
    """Write and index a vault note; ``rename_to`` moves it before the sync."""
    vault = cfg.vault_path
    assert vault is not None
    path, doc_id = write_vault_note(
        vault_path=vault, title=title, body=LIST_BODY, folder="projects" if not rename_to
        else "", extra_frontmatter=extra,
    )
    if rename_to is not None:
        target = vault / rename_to
        path.rename(target)
        path = target
    index_vault_note(conn, cfg=cfg, vault_path=vault, target=path, embedder=embedder)
    return doc_id


# ------------------------------------------------------------------ cards --


def test_the_home_note_renders_its_lists_as_cards(
    client: TestClient, test_db: psycopg.Connection[Any], ui_cfg: Config,
    fake_embedder: Any,
) -> None:
    doc_id = _vault_note(test_db, ui_cfg, fake_embedder, title="Home", rename_to="index.md")

    payload = _note(client, doc_id)

    assert payload["vault_path"] == "index.md"
    assert CARDS in payload["html"]
    assert 'class="card-icon">🧠<' in payload["html"]


def test_a_vault_note_opts_in_through_cssclasses(
    client: TestClient, test_db: psycopg.Connection[Any], ui_cfg: Config,
    fake_embedder: Any,
) -> None:
    doc_id = _vault_note(test_db, ui_cfg, fake_embedder, title="Hub Page",
                         extra={"cssclasses": "cards"})

    assert CARDS in _note(client, doc_id)["html"]


def test_an_ordinary_vault_note_keeps_its_lists(
    client: TestClient, test_db: psycopg.Connection[Any], ui_cfg: Config,
    fake_embedder: Any,
) -> None:
    doc_id = _vault_note(test_db, ui_cfg, fake_embedder, title="Planning Note")

    html = _note(client, doc_id)["html"]

    assert CARDS not in html
    assert "card--" not in html
    assert "<strong>Doors</strong> — the ways in" in html


def test_ingested_content_never_opts_in(
    client: TestClient, test_db: psycopg.Connection[Any], fake_embedder: Any
) -> None:
    """An ingested body that LOOKS like an opt-in is still a plain list."""
    doc_id = ingest_document(
        test_db,
        embedder=fake_embedder,
        doc=make_doc(
            content=f"---\ncssclasses: [cards]\n---\n\n{LIST_BODY}",
            title="Synthetic Ingested Page",
            content_type="note",
            metadata={"cssclasses": ["cards"]},
        ),
        source_kind="slack",
        source_external_id="prr-cards-1",
        enrich=False,
    ).document_id

    html = _note(client, str(doc_id))["html"]

    assert CARDS not in html
    assert "card--" not in html


# ------------------------------------------------------------------- date --


def test_date_is_the_document_date_when_it_has_one(
    client: TestClient, test_db: psycopg.Connection[Any], fake_embedder: Any
) -> None:
    doc_id = str(ingest_document(
        test_db,
        embedder=fake_embedder,
        doc=make_doc(content="Synthetic call notes.", title="Synthetic Call",
                     content_type="transcript"),
        source_kind="slack",
        source_external_id="prr-date-1",
        enrich=False,
    ).document_id)
    when = datetime(2026, 3, 4, 9, 30, tzinfo=UTC)
    # `doc_date` is generated: COALESCE(sent_at, ingested_at) (migration 021).
    test_db.execute("UPDATE documents SET sent_at = %s WHERE id = %s", (when, doc_id))

    payload = _note(client, doc_id)

    assert payload["date"] is not None
    assert datetime.fromisoformat(payload["date"]) == when


def test_date_falls_back_to_ingested_at(
    client: TestClient, test_db: psycopg.Connection[Any], fake_embedder: Any
) -> None:
    doc_id = str(ingest_document(
        test_db,
        embedder=fake_embedder,
        doc=make_doc(content="Synthetic undated notes.", title="Synthetic Undated",
                     content_type="note"),
        source_kind="slack",
        source_external_id="prr-date-2",
        enrich=False,
    ).document_id)
    test_db.execute("UPDATE documents SET sent_at = NULL WHERE id = %s", (doc_id,))

    payload = _note(client, doc_id)

    assert payload["date"] == payload["ingested_at"]
    assert payload["date"] is not None
