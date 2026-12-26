"""`GET /api/notes/{id}/links` — backlinks, outgoing links, derived edges.

Documents are seeded with direct SQL (the pattern
``tests/test_graph_queries.py`` established) rather than through the sync
engine: this route is a projection of :mod:`brain.vault.graph`, and the
assertions here are about *direction* — which side of an edge a document sits
on — which a hand-seeded row states unambiguously.

The route table (``brain.ui.app``) is owned by the phase-2 integrator, so this
module mounts the routes onto the real app itself rather than editing
``create_app``. Everything else — middleware, error envelope, ``no-store`` — is
the production stack.
"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.routing import Route
from starlette.testclient import TestClient

from brain.config import Config
from brain.sensitivity import CONFIDENTIAL
from brain.ui import routes_links
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.vault.graph import BacklinkRow

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

ORIGIN = "http://127.0.0.1:8765"

#: Synthetic ids. No PII in this corpus, and the fixed UUIDs make a failure
#: message readable ("aaaaaaaa…" is A).
DOC_A = "aaaaaaaa-0000-4000-8000-00000000000a"
DOC_B = "bbbbbbbb-0000-4000-8000-00000000000b"
DOC_C = "cccccccc-0000-4000-8000-00000000000c"


def _make_doc(
    conn: psycopg.Connection[Any], *, doc_id: str, title: str, kind: str = "vault"
) -> str:
    conn.execute(
        """
        INSERT INTO documents
          (id, title, content, content_hash, content_type, kind, vault_path)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            doc_id,
            title,
            f"body of {title}",
            f"hash-{doc_id}",
            "note",
            kind,
            f"notes/{title.lower().replace(' ', '-')}.md",
        ),
    )
    return doc_id


def _link(conn: psycopg.Connection[Any], *, src: str, dst: str, text: str) -> None:
    conn.execute(
        """
        INSERT INTO links
          (src_document_id, dst_document_id, link_text, link_kind, display_text)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (src, dst, text, "wiki", None),
    )


def _derived(conn: psycopg.Connection[Any], *, a: str, b: str) -> None:
    """One ``derived_links`` row in canonical ``(LEAST, GREATEST)`` order."""
    src, dst = (a, b) if a < b else (b, a)
    conn.execute(
        """
        INSERT INTO derived_links
          (src_document_id, dst_document_id, rule, evidence, weight)
        VALUES (%s, %s, %s, %s::jsonb, %s)
        """,
        (src, dst, "shared_thread", json.dumps({"thread": "t-1"}), 0.5),
    )


@pytest.fixture
def linked_corpus(test_db: psycopg.Connection) -> dict[str, str]:
    """A → B by wiki link; A ~ C by a derived edge. C links to nothing."""
    a = _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    b = _make_doc(test_db, doc_id=DOC_B, title="Vendor Evaluation")
    c = _make_doc(test_db, doc_id=DOC_C, title="Budget Review")
    _link(test_db, src=a, dst=b, text="[[Vendor Evaluation]]")
    _derived(test_db, a=a, b=c)
    return {"A": a, "B": b, "C": c}


@pytest.fixture
def client(test_db: psycopg.Connection, tmp_path: Path, fake_embedder: Any) -> TestClient:
    vault = tmp_path / "vault"
    vault.mkdir()

    @contextlib.contextmanager
    def conn_factory() -> Any:
        yield test_db

    context = UiContext(
        cfg=Config(
            database_url="postgresql://unused/in/these/tests",
            vault_path=vault,
            embedder="none",
        ),
        conn_factory=conn_factory,
        embedder=fake_embedder,
        search_fn=lambda *a, **k: [],
        allowed_origin=ORIGIN,
        logging_enabled=False,
    )
    app = create_app(context)
    # app.py is the integrator's file for the whole phase; the registration diff
    # lands there once. Appending here exercises the same router the integrator
    # will write into.
    app.routes.append(
        Route("/api/notes/{id_prefix}/links", routes_links.note_links, methods=["GET"])
    )
    return TestClient(app, base_url=ORIGIN)


def _links_of(client: TestClient, doc_id: str) -> dict[str, Any]:
    response = client.get(f"/api/notes/{doc_id}/links")
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def test_backlinks_name_the_document_that_links_in(
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    payload = _links_of(client, linked_corpus["B"])

    wiki = [row for row in payload["backlinks"] if row["link_kind"] == "wiki"]
    assert [(row["id"], row["title"]) for row in wiki] == [
        (linked_corpus["A"], "Planning Sync")
    ]
    assert wiki[0]["link_text"] == "[[Vendor Evaluation]]"
    assert wiki[0]["kind"] == "vault"


def test_a_document_is_never_its_own_backlink(
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    """The direction assertion. Swapping ``src``/``dst`` fails exactly here.

    A links to B, so A has no *wiki* backlink at all — and above all not
    itself. Asserting "200 with a backlinks key" would survive the swap; this
    names the ids.
    """
    payload = _links_of(client, linked_corpus["A"])

    wiki_ids = [row["id"] for row in payload["backlinks"] if row["link_kind"] == "wiki"]
    assert linked_corpus["A"] not in wiki_ids
    assert wiki_ids == []


def test_outgoing_names_the_target_and_not_the_source(
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    outgoing = [
        row
        for row in _links_of(client, linked_corpus["A"])["outgoing"]
        if row["link_kind"] == "wiki"
    ]
    assert [(row["id"], row["title"]) for row in outgoing] == [
        (linked_corpus["B"], "Vendor Evaluation")
    ]
    assert outgoing[0]["resolved"] is True

    # ...and B, the target, has no outgoing wiki link of its own.
    b_outgoing = [
        row
        for row in _links_of(client, linked_corpus["B"])["outgoing"]
        if row["link_kind"] == "wiki"
    ]
    assert b_outgoing == []


def test_derived_edges_appear_under_link_kind_derived(
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    payload = _links_of(client, linked_corpus["A"])

    derived = [row for row in payload["backlinks"] if row["link_kind"] == "derived"]
    assert [row["id"] for row in derived] == [linked_corpus["C"]]
    assert derived[0]["rule"] == "shared_thread"
    assert derived[0]["weight"] == pytest.approx(0.5)

    # Derived storage is undirected, so C sees A from the other side.
    partner = [
        row
        for row in _links_of(client, linked_corpus["C"])["backlinks"]
        if row["link_kind"] == "derived"
    ]
    assert [row["id"] for row in partner] == [linked_corpus["A"]]


def test_counts_match_the_rows(
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    payload = _links_of(client, linked_corpus["A"])
    assert payload["counts"]["backlinks"] == len(payload["backlinks"])
    assert payload["counts"]["outgoing"] == len(payload["outgoing"])
    assert payload["id"] == linked_corpus["A"]


def test_the_payload_carries_no_document_bodies(
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    """Lazy means lazy: this route must never grow into a second note fetch."""
    raw = client.get(f"/api/notes/{linked_corpus['A']}/links").text
    assert "body of" not in raw
    for row in _links_of(client, linked_corpus["A"])["backlinks"]:
        assert set(row) == {
            "id", "title", "kind", "vault_path", "draft", "link_text", "link_texts",
            "link_kind", "rule", "weight",
        }


# ------------------------------------------------------------ fails closed --


def test_unknown_id_is_a_typed_404(client: TestClient, linked_corpus: dict[str, str]) -> None:
    response = client.get("/api/notes/deadbeefdead/links")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "note_not_found"


def test_short_prefix_is_a_typed_400(client: TestClient, linked_corpus: dict[str, str]) -> None:
    response = client.get("/api/notes/abc/links")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "id_prefix_too_short"


def test_a_database_failure_is_a_leak_free_503(
    tmp_path: Path, fake_embedder: Any
) -> None:
    """No connection is available at all — the route must 503, not 500."""

    @contextlib.contextmanager
    def broken_factory() -> Any:
        raise psycopg.OperationalError("connection refused to 10.0.0.1:5432 as brain")
        yield  # pragma: no cover — unreachable, keeps this a generator

    vault = tmp_path / "vault"
    vault.mkdir()
    context = UiContext(
        cfg=Config(
            database_url="postgresql://unused/in/these/tests",
            vault_path=vault,
            embedder="none",
        ),
        conn_factory=broken_factory,
        embedder=fake_embedder,
        search_fn=lambda *a, **k: [],
        allowed_origin=ORIGIN,
        logging_enabled=False,
    )
    app = create_app(context)
    app.routes.append(
        Route("/api/notes/{id_prefix}/links", routes_links.note_links, methods=["GET"])
    )
    response = TestClient(app, base_url=ORIGIN).get(f"/api/notes/{DOC_A}/links")

    assert response.status_code == 503
    body = response.text
    assert response.json()["error"]["code"] == "database_unavailable"
    assert "10.0.0.1" not in body and "brain" not in body


# ------------------------------------------------ the confidentiality gate --

#: TWO confidential documents, one either side of ``DOC_A`` in sort order, and
#: that is the whole reason there are two. ``derived_links`` rows are stored
#: canonically as ``(LEAST, GREATEST)`` and read back with
#: ``WHERE (src = %(doc)s OR dst = %(doc)s)``. Drop those parentheses and the
#: sensitivity clause binds to the second disjunct alone — ``src = doc OR (dst =
#: doc AND partner not confidential)`` — which still hides a partner reached via
#: the ``dst`` side and leaks one reached via ``src``. With a single fixture
#: edge the bug is a coin flip: MEASURED, ``DOC_S`` alone sits *below* ``DOC_A``,
#: so ``A`` is the ``dst``, so removing the parentheses reddened NOTHING in this
#: module. ``DOC_S_HIGH`` sorts above ``DOC_A`` and closes that side.
DOC_S = "5ea1ed00-0000-4000-8000-00000000000e"
DOC_S_HIGH = "ffffffff-0000-4000-8000-00000000000f"

SEALED_TITLE = "Severance Terms"
SEALED_HIGH_TITLE = "Sealed Settlement"
OPEN_NEIGHBOUR_TITLE = "Vendor Evaluation"


def _seal(conn: psycopg.Connection[Any], doc_id: str) -> str:
    conn.execute(
        "UPDATE documents SET sensitivity = %s WHERE id = %s", (CONFIDENTIAL, doc_id)
    )
    return doc_id


@pytest.fixture
def sealed_neighbourhood(test_db: psycopg.Connection) -> dict[str, str]:
    """``A`` sits between an ordinary neighbour and a confidential one.

    The confidential document is reachable from ``A`` in all three ways the
    route projects — as a backlink, as an outgoing target, and as a derived
    partner — so a gate applied to only one of the three queries is visible.
    """
    a = _make_doc(test_db, doc_id=DOC_A, title="Planning Sync")
    b = _make_doc(test_db, doc_id=DOC_B, title=OPEN_NEIGHBOUR_TITLE)
    s = _seal(test_db, _make_doc(test_db, doc_id=DOC_S, title=SEALED_TITLE))
    _link(test_db, src=a, dst=b, text=f"[[{OPEN_NEIGHBOUR_TITLE}]]")
    _link(test_db, src=b, dst=a, text="[[Planning Sync]]")
    _link(test_db, src=a, dst=s, text=f"[[{SEALED_TITLE}]]")
    _link(test_db, src=s, dst=a, text="[[Planning Sync]]")
    high = _seal(
        test_db, _make_doc(test_db, doc_id=DOC_S_HIGH, title=SEALED_HIGH_TITLE)
    )
    _derived(test_db, a=a, b=s)
    _derived(test_db, a=a, b=high)
    return {"A": a, "B": b, "S": s, "S_HIGH": high}


def _links_client(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    *,
    serve_confidential_titles: bool,
) -> TestClient:
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)

    @contextlib.contextmanager
    def conn_factory() -> Any:
        yield test_db

    return TestClient(
        create_app(
            UiContext(
                cfg=Config(
                    database_url="postgresql://unused/in/these/tests",
                    vault_path=vault,
                    embedder="none",
                ),
                conn_factory=conn_factory,
                embedder=fake_embedder,
                search_fn=lambda *a, **k: [],
                allowed_origin=ORIGIN,
                logging_enabled=False,
                serve_confidential_titles=serve_confidential_titles,
            )
        ),
        base_url=ORIGIN,
    )


def _named_titles(payload: dict[str, Any]) -> set[str]:
    """Every document title the rail puts on screen, both directions."""
    return {row["title"] for row in payload["backlinks"] if row["title"]} | {
        row["title"] for row in payload["outgoing"] if row["title"]
    }


def test_the_links_rail_does_not_name_a_confidential_neighbour(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    sealed_neighbourhood: dict[str, str],
) -> None:
    client = _links_client(
        test_db, tmp_path, fake_embedder, serve_confidential_titles=False
    )
    named = _named_titles(_links_of(client, sealed_neighbourhood["A"]))

    leaked = {SEALED_TITLE, SEALED_HIGH_TITLE} & named
    assert not leaked, (
        f"/api/notes/{{id}}/links named a confidential document: {sorted(leaked)}"
    )
    assert OPEN_NEIGHBOUR_TITLE in named, (
        "anti-vacuity: the rail must still render its ordinary neighbours — a "
        f"rail returning nothing at all would pass the assertion above: {named}"
    )


def test_an_opted_in_session_still_gets_the_confidential_neighbour(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    sealed_neighbourhood: dict[str, str],
) -> None:
    client = _links_client(
        test_db, tmp_path, fake_embedder, serve_confidential_titles=True
    )
    named = _named_titles(_links_of(client, sealed_neighbourhood["A"]))

    assert {SEALED_TITLE, SEALED_HIGH_TITLE} <= named, (
        "an opted-in session lost a neighbour it is entitled to see; a route "
        f"that hard-coded 'always hide' would pass the strict test alone: {named}"
    )


def test_every_projection_of_the_confidential_neighbour_is_gated(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    sealed_neighbourhood: dict[str, str],
) -> None:
    """Backlink, outgoing AND derived — three queries, three gates.

    Gating the two ``links`` reads and forgetting ``_derived_partners`` leaves
    the title on screen under ``link_kind='derived'``; the union assertion above
    would catch that, but not tell you which query leaked.
    """
    strict = _links_of(
        _links_client(
            test_db, tmp_path, fake_embedder, serve_confidential_titles=False
        ),
        sealed_neighbourhood["A"],
    )
    permissive = _links_of(
        _links_client(
            test_db, tmp_path, fake_embedder, serve_confidential_titles=True
        ),
        sealed_neighbourhood["A"],
    )

    def by_kind(payload: dict[str, Any], side: str) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {"wiki": set(), "derived": set()}
        for row in payload[side]:
            if row["title"]:
                out[row["link_kind"]].add(row["title"])
        return out

    assert by_kind(strict, "backlinks") == {
        "wiki": {OPEN_NEIGHBOUR_TITLE}, "derived": set()
    }
    assert by_kind(strict, "outgoing") == {
        "wiki": {OPEN_NEIGHBOUR_TITLE}, "derived": set()
    }
    both_sealed = {SEALED_TITLE, SEALED_HIGH_TITLE}
    # Backlinks are one row per document (U2-03): the sealed note links here AND
    # is a derived partner, so its one row keeps the authored kind. The derived
    # gate is still seen through the high-tier partner, which only derives.
    assert by_kind(permissive, "backlinks") == {
        "wiki": {OPEN_NEIGHBOUR_TITLE, SEALED_TITLE}, "derived": {SEALED_HIGH_TITLE}
    }
    assert by_kind(permissive, "outgoing") == {
        "wiki": {OPEN_NEIGHBOUR_TITLE, SEALED_TITLE}, "derived": both_sealed
    }


def test_the_counts_follow_the_gate(
    test_db: psycopg.Connection,
    tmp_path: Path,
    fake_embedder: Any,
    sealed_neighbourhood: dict[str, str],
) -> None:
    """``counts`` is derived from the filtered lists, not from an unfiltered read.

    A count computed before the gate would tell the reader exactly how many
    neighbours were withheld — the volume disclosure the gate exists to stop.
    """
    strict = _links_of(
        _links_client(
            test_db, tmp_path, fake_embedder, serve_confidential_titles=False
        ),
        sealed_neighbourhood["A"],
    )

    assert strict["counts"] == {"backlinks": 1, "outgoing": 1}, strict["counts"]
    assert strict["counts"]["backlinks"] == len(strict["backlinks"])
    assert strict["counts"]["outgoing"] == len(strict["outgoing"])


# ------------------------------------------------- U2-03: one row per document --

DOC_D = "dddddddd-0000-4000-8000-00000000000d"
DOC_E = "eeeeeeee-0000-4000-8000-00000000000e"


def _doc_at(
    conn: psycopg.Connection[Any], *, doc_id: str, title: str, vault_path: str, draft: bool
) -> str:
    """A document with an explicit path and draft flag (``_make_doc`` derives both)."""
    conn.execute(
        """
        INSERT INTO documents
          (id, title, content, content_hash, content_type, kind, vault_path, draft)
        VALUES (%s, %s, %s, %s, 'note', 'vault', %s, %s)
        """,
        (doc_id, title, f"body of {title}", f"hash-{doc_id}", vault_path, draft),
    )
    return doc_id


def _link_kind(
    conn: psycopg.Connection[Any], *, src: str, dst: str, text: str, kind: str
) -> None:
    conn.execute(
        """
        INSERT INTO links
          (src_document_id, dst_document_id, link_text, link_kind, display_text)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (src, dst, text, kind, None),
    )


def test_two_link_rows_from_one_document_are_one_backlink(
    test_db: psycopg.Connection[Any],
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    """U2-03: a page that links here in two forms is listed once, with both texts."""
    a, b = linked_corpus["A"], linked_corpus["B"]
    _link(test_db, src=a, dst=b, text="[[notes/vendor-evaluation|the vendor doc]]")
    _link_kind(test_db, src=a, dst=b, text="![[Vendor Evaluation]]", kind="embed")

    payload = _links_of(client, b)

    assert [row["id"] for row in payload["backlinks"]] == [a]
    row = payload["backlinks"][0]
    assert row["link_kind"] == "wiki"
    assert sorted(row["link_texts"]) == sorted([
        "[[Vendor Evaluation]]",
        "[[notes/vendor-evaluation|the vendor doc]]",
        "![[Vendor Evaluation]]",
    ])
    assert payload["counts"]["backlinks"] == 1


def test_an_authored_and_a_derived_edge_from_one_document_keep_the_authored_kind(
    test_db: psycopg.Connection[Any],
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    a, c = linked_corpus["A"], linked_corpus["C"]
    _link(test_db, src=c, dst=a, text="[[Planning Sync]]")  # C ~ A is derived too

    backlinks = _links_of(client, a)["backlinks"]

    assert [(row["id"], row["link_kind"]) for row in backlinks] == [(c, "wiki")]
    assert backlinks[0]["rule"] is None
    assert backlinks[0]["weight"] is None


def test_two_documents_with_one_title_stay_two_rows_told_apart_by_path(
    test_db: psycopg.Connection[Any],
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    b = linked_corpus["B"]
    db = test_db
    d = _doc_at(db, doc_id=DOC_D, title="Sam Sample", vault_path="people/Sam Sample.md",
                draft=False)
    e = _doc_at(db, doc_id=DOC_E, title="Sam Sample", vault_path="archive/Sam Sample.md",
                draft=True)
    _link(db, src=d, dst=b, text="[[Vendor Evaluation]]")
    _link(db, src=e, dst=b, text="[[Vendor Evaluation]]")

    payload = _links_of(client, b)
    same = {row["id"]: row for row in payload["backlinks"] if row["title"] == "Sam Sample"}

    assert set(same) == {d, e}
    assert same[d]["vault_path"] == "people/Sam Sample.md"
    assert same[e]["vault_path"] == "archive/Sam Sample.md"
    assert (same[d]["draft"], same[e]["draft"]) == (False, True)
    assert payload["counts"]["backlinks"] == len(payload["backlinks"]) == 3


def test_no_shipped_backlink_has_an_unfilled_draft_or_path(
    client: TestClient, linked_corpus: dict[str, str]
) -> None:
    """``None`` means "not filled", never "published" (spec U2-03): every row the
    route ships, authored and derived alike, has both fields filled."""
    rows = [
        row
        for key in ("A", "B", "C")
        for row in _links_of(client, linked_corpus[key])["backlinks"]
    ]

    assert {row["link_kind"] for row in rows} == {"wiki", "derived"}
    assert all(isinstance(row["draft"], bool) for row in rows), rows
    assert all(isinstance(row["vault_path"], str) and row["vault_path"] for row in rows), rows


def test_the_authored_row_wins_even_when_a_derived_row_comes_first() -> None:
    """``backlinks_for`` happens to list authored rows first; the dedupe must not
    depend on that order (a pure check of ``_dedupe_backlinks``)."""
    derived = BacklinkRow(
        src_document_id=DOC_A, src_title="Planning Sync", src_kind="vault", link_text="",
        link_kind="derived", rule="shared_thread", weight=0.5,
        vault_path="notes/planning-sync.md", draft=False,
    )
    authored = BacklinkRow(
        src_document_id=DOC_A, src_title="Planning Sync", src_kind="vault",
        link_text="[[Vendor Evaluation]]", link_kind="wiki",
        vault_path="notes/planning-sync.md", draft=False,
    )

    rows = routes_links._dedupe_backlinks([derived, authored])

    assert len(rows) == 1
    assert (rows[0]["link_kind"], rows[0]["rule"], rows[0]["weight"]) == ("wiki", None, None)
    assert rows[0]["link_texts"] == ["[[Vendor Evaluation]]"]
