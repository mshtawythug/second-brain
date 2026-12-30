"""`GET /api/search` never quotes an ambiguous person's candidate names in its 400.

``PersonAmbiguous`` carries up to five names from the WHOLE people directory, read with no
titles or bodies lens, and the UI shows a 400's message to the user. The route maps it to a
fixed message (PR-P security review). The search function is a double that raises, because
the UI filter row carries no person today: the mapping is defence in depth. All names are
synthetic.
"""
from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.errors import PersonAmbiguous, PersonNotFound
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.ui.routes_search import PERSON_AMBIGUOUS_MESSAGE
from brain.vault import init_vault
from tests.conftest import FakeEmbedder

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

ORIGIN = "http://127.0.0.1:8765"
SECRET_NAMES = ["Person Secret One", "Person Public Two"]


class RaisingSearch:
    """A search function that raises the given person error."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def __call__(self, conn: psycopg.Connection[Any], **kwargs: Any) -> Any:
        raise self.error


@pytest.fixture
def ui_cfg(tmp_path: Path) -> Config:
    vault = tmp_path / "vault"
    vault.mkdir()
    init_vault(vault)
    return Config(
        database_url="postgresql://unused/in/these/tests", vault_path=vault, embedder="none"
    )


def _client(
    conn: psycopg.Connection[Any], cfg: Config, error: Exception, monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    search = RaisingSearch(error)
    monkeypatch.setattr("brain.ui.routes_search.hybrid_search", search)

    @contextlib.contextmanager
    def conn_factory() -> Any:
        yield conn

    context = UiContext(
        cfg=cfg,
        conn_factory=conn_factory,
        embedder=FakeEmbedder(),
        search_fn=search,
        allowed_origin=ORIGIN,
        serve_confidential_bodies=False,
        serve_confidential_titles=False,
    )
    return TestClient(create_app(context), base_url=ORIGIN)


def test_an_ambiguous_person_400_names_no_candidate(
    test_db: psycopg.Connection[Any], ui_cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(test_db, ui_cfg, PersonAmbiguous("person", SECRET_NAMES), monkeypatch)

    response = client.get("/api/search", params={"q": "glacier"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "person_unresolved"
    assert response.json()["error"]["message"] == PERSON_AMBIGUOUS_MESSAGE
    assert "Secret" not in response.text and "Two" not in response.text


def test_an_unknown_person_400_hides_the_input(
    test_db: psycopg.Connection[Any], ui_cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(test_db, ui_cfg, PersonNotFound("person-nobody"), monkeypatch)

    response = client.get("/api/search", params={"q": "glacier"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "person_unresolved"
    assert "person-nobody" not in response.text
