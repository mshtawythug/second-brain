"""Metadata writes use an independent precondition on the authoritative visible fields."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import psycopg
import pytest
from pytest_mock import MockerFixture
from starlette.testclient import TestClient

from brain import ingest
from brain.ui import notes_service
from brain.vault import sync
from brain.vault.frontmatter import dump_frontmatter, parse_frontmatter

from . import test_ui_routes as routes
from .test_sensitivity_egress import RecordingHostedEmbedder

client = routes.client
ingested = routes.ingested
seeded = routes.seeded
ui_cfg = routes.ui_cfg
ui_vault = routes.ui_vault
read_only_client = routes.read_only_client
DB = psycopg.Connection[Any]
HEADERS = routes.WRITE_HEADERS


@pytest.fixture(params=["vault", "ingested"])
def url(request: pytest.FixtureRequest, seeded: dict[str, str], ingested: dict[str, str]) -> str:
    key = seeded["Q3 Planning Sync"] if request.param == "vault" else ingested["id"]
    return "/api/notes/" + key


def _base(note: dict[str, Any]) -> dict[str, Any]:
    return {"body_hash": note["body_hash"], "metadata_hash": note.get("metadata_hash", "a" * 64)}


@pytest.mark.parametrize("where", ["missing", "malformed", "stale", "mixed", "race"])
def test_edit_requires_reviewed_fields(
    url: str,
    client: TestClient,
    test_db: DB,
    ui_vault: Path,
    where: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    note = client.get(url).json()
    request = {"title": "Local replacement", **_base(note)}
    error = "stale_write"
    if where == "missing":
        request.pop("metadata_hash")
        error = "missing_metadata_hash"
    elif where == "malformed":
        request["metadata_hash"] = "M" * 64
        error = "invalid_metadata_hash"
    else:

        def external() -> None:
            if note["tier"] == "vault":
                path = ui_vault / note["vault_path"]
                fields, body = parse_frontmatter(path.read_text())
                path.write_text(dump_frontmatter(dict(fields, title="Other title"), body))
            else:
                test_db.execute(
                    "UPDATE documents SET title='Other title' WHERE id=%s", (note["id"],)
                )

        if where == "race":
            read = notes_service.read_note

            def racing(*args: Any, **kwargs: Any) -> dict[str, Any]:
                original = read(*args, **kwargs)
                monkeypatch.setattr(notes_service, "read_note", read)
                external()
                return original

            monkeypatch.setattr(notes_service, "read_note", racing)
        else:
            external()
        if where == "mixed":
            request["body"] = "Stale mixed change"
    response = client.put(url, headers=HEADERS, json=request)
    assert response.status_code == (409 if error == "stale_write" else 400), response.text
    assert response.json()["error"]["code"] == error
    assert "Other title" not in response.text
    current = client.get(url).json()
    assert current["body_hash"] == note["body_hash"]
    if error == "stale_write":
        assert current["title"] == "Other title"


def test_metadata_and_legacy_body_only(
    url: str,
    client: TestClient,
    read_only_client: TestClient,
) -> None:
    old = client.get(url).json()
    assert re.fullmatch("[0-9a-f]{64}", old["metadata_hash"])
    assert "metadata_hash" not in read_only_client.get(url).json()
    if old["tier"] == "ingested":
        assert not old["editable"]
    reply = client.put(
        url, headers=HEADERS, json={**_base(old), "tags": ["New_Tag", "new tag", "a,b"]}
    )
    assert reply.status_code == 200, reply.text
    fresh = client.get(url).json()
    assert fresh["metadata_hash"] == reply.json()["metadata_hash"] != old["metadata_hash"]
    assert fresh["body_hash"] == old["body_hash"]
    keep = old["tags"] if old["tier"] == "ingested" else []
    assert fresh["tags"] == [*keep, "new-tag", "a,b"]
    body = {"body_hash": old["body_hash"], "body": "Review-only text", "tags": None}
    result = client.put(url, headers=HEADERS, json=body)
    assert result.status_code == 200, result.text
    assert client.get(url).json()["tags"] == fresh["tags"]
    assert result.json()["metadata_hash"] == fresh["metadata_hash"]
    after = client.get(url).json()
    empty = client.put(url, headers=HEADERS, json={**_base(after), "tags": []})
    assert empty.status_code == 200
    assert client.get(url).json()["tags"] == (fresh["tags"] if keep else [])


def test_edited_frontmatter_and_dry_run(
    client: TestClient,
    seeded: dict[str, str],
    ui_vault: Path,
    test_db: DB,
    fake_embedder: Any,
) -> None:
    url = "/api/notes/" + seeded["Q3 Planning Sync"]
    old = client.get(url).json()
    path = ui_vault / old["vault_path"]
    fields, body = parse_frontmatter(path.read_text())
    path.write_text(dump_frontmatter(dict(fields, content_type="code"), body))
    dry = sync.sync_vault(test_db, embedder=fake_embedder, vault_path=ui_vault, dry_run=True)
    assert dry.updated == 1
    assert test_db.execute(
        "SELECT content_type FROM documents WHERE id=%s", (old["id"],)
    ).fetchone() == ("note",)
    body = "\n\nSynthetic whitespace.\n\n\n"
    fields.update(
        type="legacy", custom="keep", title="New title", tags="Tag_Case", content_type="memo"
    )
    path.write_text(dump_frontmatter(fields, body))
    fresh = client.get(url).json()
    assert (fresh["title"], fresh["tags"], fresh["content_type"]) == (
        "New title",
        ["tag-case"],
        "memo",
    )
    assert fresh["body"] == body
    reply = client.put(url, headers=HEADERS, json={**_base(fresh), "content_type": "note"})
    assert reply.status_code == 200, reply.text
    saved, unchanged = parse_frontmatter(path.read_text())
    assert unchanged == body
    assert (saved["type"], saved["content_type"], saved["custom"]) == ("legacy", "note", "keep")
    assert client.get(url).json()["content_type"] == "note"


@pytest.mark.parametrize("mixed", [False, True])
def test_rebuild_only_when_chunk_policy_changes(
    client: TestClient,
    url: str,
    test_db: DB,
    mocker: MockerFixture,
    mixed: bool,
    fake_embedder: Any,
) -> None:
    first = client.get(url).json()
    if first["tier"] == "ingested":
        ingest.update_document(
            test_db,
            document_id=first["id"],
            embedder=fake_embedder,
            new_content="[[Vendor Evaluation Notes]]",
        )
    spy = mocker.spy(ingest if first["tier"] == "ingested" else sync, "chunk_for")
    for kind, rebuild in (("code", True), ("note", True), ("memo", False)):
        note = client.get(url).json()
        data = {**_base(note), "content_type": kind}
        if mixed and kind == "code":
            data["body"] = "Changed body [[Vendor Evaluation Notes]]"
        spy.reset_mock()
        response = client.put(url, headers=HEADERS, json=data)
        assert response.status_code == 200, response.text
        assert response.json()["rechunked"] == rebuild
        assert spy.call_count == int(rebuild)
        if rebuild:
            assert spy.call_args.args[0] == kind
        assert client.get(url).json()["content_type"] == kind
        assert test_db.execute(
            "SELECT count(*) FROM links WHERE src_document_id=%s", (note["id"],)
        ).fetchone() == (int(kind != "code"),)


@pytest.mark.parametrize("case", ["new", "changed", "unknown", "removed", "normal", "type"])
def test_vault_hosted_guard(
    test_db: DB,
    ui_vault: Path,
    fake_embedder: Any,
    case: str,
) -> None:
    path = ui_vault / "synthetic.md"
    fields = {"title": "Offline", "sensitivity": "confidential"}

    def save(embedder: Any, body: str) -> None:
        path.write_text(dump_frontmatter(fields, body))
        report = sync.sync_one_file(test_db, embedder=embedder, vault_path=ui_vault, file_path=path)
        assert not report.errors
        fields.update(parse_frontmatter(path.read_text())[0])

    if case in ("changed", "removed", "type"):
        save(fake_embedder, "Original")
    if case == "removed":
        fields.pop("sensitivity")
    if case in ("unknown", "normal"):
        fields["sensitivity"] = case
    if case == "type":
        fields["content_type"] = "code"
    hosted = RecordingHostedEmbedder()
    save(hosted, "Original" if case == "type" else "Synthetic text")
    assert bool(hosted.embed_calls) == (case == "normal")
    assert test_db.execute(
        "SELECT embedding IS NULL FROM chunks WHERE document_id=%s", (fields["id"],)
    ).fetchone() == (case != "normal",)


@pytest.mark.parametrize("title", [None, ["Invalid private value"], "   ", "Folded\ntitle\n"])
def test_title_validity(
    client: TestClient, seeded: dict[str, str], ui_vault: Path, title: Any
) -> None:
    url = "/api/notes/" + seeded["Q3 Planning Sync"]
    old = client.get(url).json()
    path = ui_vault / old["vault_path"]
    fields, body = parse_frontmatter(path.read_text())
    if title is None:
        fields.pop("title")
    else:
        fields["title"] = title
    path.write_text(dump_frontmatter(fields, body))
    before = path.read_bytes()
    response = client.get(url)
    assert response.status_code == 200
    note = response.json()
    assert note["body"] == body
    if isinstance(title, str) and title.strip():
        assert note["title"] == title
        assert note["editable"] and note["metadata_hash"] != old["metadata_hash"]
        return
    assert note["title"] == "Invalid note title"
    assert not note["editable"] and not note["movable"]
    assert "metadata_hash" not in note and "Invalid private value" not in response.text
    for edit in ({"body": "change"}, {"title": "replace"}):
        denied = client.put(url, headers=HEADERS, json={**_base(old), **edit})
        assert denied.status_code == 409 and denied.json()["error"]["code"] == "stale_write"
        assert "Invalid private value" not in denied.text
        assert path.read_bytes() == before


@pytest.mark.parametrize("field", ["title", "tags", "content_type"])
def test_repeated_metadata_is_unchanged(client: TestClient, url: str, field: str) -> None:
    old = client.get(url).json()
    result = client.put(url, headers=HEADERS, json={**_base(old), field: old[field]})
    assert result.status_code == 200
    assert result.json()["fields_changed"] == []
    assert not result.json()["rechunked"]
    assert result.json()["metadata_hash"] == old["metadata_hash"]


def test_additions_preserve_tag_order(
    client: TestClient, ingested: dict[str, str], test_db: DB
) -> None:
    url = "/api/notes/" + ingested["id"]
    before = ["zeta", "beta", "term,one", "alpha", "gamma"]
    test_db.execute("UPDATE documents SET tags=%s WHERE id=%s", (before, ingested["id"]))
    old = client.get(url).json()
    tags = ["Alpha", "delta", "new_one", "gamma", "Epsilon", "new one", ""]
    reply = client.put(url, headers=HEADERS, json={**_base(old), "tags": tags})
    assert reply.status_code == 200
    fresh = client.get(url).json()
    assert fresh["tags"] == [*before, "delta", "new-one", "epsilon"]
    assert reply.json()["fields_changed"] == ["tags"]
    for repeat in ([], tags):
        r = client.put(url, headers=HEADERS, json={**_base(fresh), "tags": repeat})
        assert r.status_code == 200 and r.json()["fields_changed"] == []
        assert r.json()["metadata_hash"] == fresh["metadata_hash"]
