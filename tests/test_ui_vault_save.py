"""Real temporary vault and Postgres checks for inspector concurrency and authorization."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import psycopg
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from brain.ui import notes_service
from brain.ui.app import create_app
from brain.vault import sync
from brain.vault.frontmatter import body_hash, dump_frontmatter, parse_frontmatter

from . import test_ui_routes as routes

ORIGIN = routes.ORIGIN
WRITE_HEADERS = routes.WRITE_HEADERS
ui_cfg = routes.ui_cfg
ui_vault = routes.ui_vault
seeded = routes.seeded
client = routes.client
ingested = routes.ingested

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture
def opened(client: TestClient, seeded: dict[str, str], ui_vault: Path) -> tuple[str, Path, str]:
    url = "/api/notes/" + seeded["Q3 Planning Sync"]
    note = client.get(url).json()
    return url, ui_vault / note["vault_path"], note["body_hash"]


def _save(client: TestClient, url: str, base: str, body: str = "New editor text\n") -> Any:
    return client.put(url, headers=WRITE_HEADERS, json={"body_hash": base, "body": body})


@pytest.mark.parametrize("target", ["read_note", "_merge_frontmatter"])
def test_edit_during_save(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
    test_db: psycopg.Connection[Any], target: str,
) -> None:
    url, path, base = opened
    original = getattr(notes_service, target)
    fields, _ = parse_frontmatter(path.read_text())
    external = dump_frontmatter(fields, "External body\n")
    calls = 0

    def race(*a: Any, **kwargs: Any) -> Any:
        nonlocal calls
        value = original(*a, **kwargs)
        calls += 1
        if calls == 1:
            path.write_text(external)
        return value

    monkeypatch.setattr(notes_service, target, race)
    reply = _save(client, url, base)
    assert calls and reply.status_code == 409 and reply.json()["error"]["code"] == "stale_write"
    assert path.read_text() == external
    row = test_db.execute("SELECT content FROM documents WHERE id=%s", (fields["id"],)).fetchone()
    assert row and "New editor text" not in row[0]


def test_pre_sync_classification(
    client: TestClient, opened: tuple[str, Path, str],
) -> None:
    url, path, base = opened
    ctx = cast(Starlette, client.app).state.ui
    restricted = TestClient(create_app(replace(ctx, serve_confidential_bodies=False)),
                            base_url=ORIGIN)
    fm, _ = parse_frontmatter(path.read_text())
    private = dump_frontmatter(dict(fm, sensitivity="confidential"), "Restricted source")
    path.write_text(private)
    reply = restricted.get(url)
    assert "Restricted source" not in reply.text
    assert reply.json()["withheld"] and "body_hash" not in reply.json()
    assert _save(restricted, url, base).status_code == 403
    assert path.read_text() == private


def test_sync_cannot_acknowledge_someone_elses_save(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    url, path, base = opened
    original = sync.sync_one_file

    def race(*args: Any, **kwargs: Any) -> Any:
        report = original(*args, **kwargs)
        fm, _ = parse_frontmatter(path.read_text())
        path.write_text(dump_frontmatter(fm, "Unexpected other content"))
        return report

    monkeypatch.setattr(sync, "sync_one_file", race)
    reply = _save(client, url, base)
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "sync_failed"
    assert "Unexpected other content" not in reply.text and str(path) not in reply.text


def test_removed_managed_file(
    client: TestClient, opened: tuple[str, Path, str],
) -> None:
    url, path, base = opened
    path.unlink()
    assert client.get(url).status_code == 404
    assert _save(client, url, base).status_code == 404
    assert not path.exists()


def test_fixed_tmp_is_never_touched(
    client: TestClient, opened: tuple[str, Path, str],
) -> None:
    url, path, base = opened
    neighbor = path.with_name(path.name + ".tmp")
    neighbor.write_text("independent")
    path.chmod(0o600)
    assert _save(client, url, base).status_code == 200
    assert neighbor.read_text() == "independent"
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("case", [
    "malformed", "bad_bytes", "wrong_id", "no_id", "unknown_level", "wrong_kind",
    "symlink", "duplicate",
])
def test_untrusted_file_does_not_fall_back_to_row(
    client: TestClient, opened: tuple[str, Path, str], case: str,
) -> None:
    url, path, base = opened
    fm, _ = parse_frontmatter(path.read_text())
    hidden = "private-sentinel"
    if case == "malformed":
        path.write_text("---\ntitle: [\n---\n" + hidden)
    elif case == "bad_bytes":
        path.write_bytes(hidden.encode() + b"\xff")
    elif case == "symlink":
        external = path.parents[2] / "outside.md"
        external.write_text(dump_frontmatter(fm, hidden))
        path.unlink()
        path.symlink_to(external)
    elif case == "duplicate":
        path.write_text(dump_frontmatter(fm, hidden).replace(
            "---\n", "---\nsensitivity: confidential\nsensitivity: normal\n", 1,
        ))
    else:
        if case == "wrong_id":
            fm["id"] = "11111111-1111-1111-1111-111111111111"
        elif case == "no_id":
            del fm["id"]
        elif case == "wrong_kind":
            fm["kind"] = "ingested"
        else:
            fm["sensitivity"] = "unknown"
        path.write_text(dump_frontmatter(fm, hidden))
    before = path.read_bytes()
    for response in [client.get(url), _save(client, url, base)]:
        assert response.status_code == (400 if case == "symlink" else 409)
        code = "folder_escapes_vault" if case == "symlink" else "stale_write"
        assert response.json()["error"]["code"] == code
        assert hidden not in response.text and str(path) not in response.text
    assert path.read_bytes() == before


def test_metadata_only_edit_and_normalization(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
    test_db: psycopg.Connection[Any],
) -> None:
    url, path, base = opened
    fm, body = parse_frontmatter(path.read_text())
    first_read = notes_service.read_note
    metadata = dict(fm, extra="external property", tags=["Mixed_Case", "Mixed_Case"])
    reads = 0

    def update_metadata(*args: Any, **kwargs: Any) -> dict[str, Any]:
        nonlocal reads
        payload = first_read(*args, **kwargs)
        reads += 1
        if reads == 1:
            path.write_text(dump_frontmatter(metadata, body))
        return payload

    monkeypatch.setattr(notes_service, "read_note", update_metadata)
    reply = _save(client, url, base, "Visit [[Vendor Evaluation Notes]]\r\n")
    assert reply.status_code == 200, reply.text
    saved = reply.json()
    new, text = parse_frontmatter(path.read_text())
    assert new["extra"] == metadata["extra"] and new["id"] == fm["id"]
    assert new["tags"] == ["mixed-case"]
    assert "projects/vendor-evaluation-notes" in text
    fresh = client.get(url).json()
    assert fresh["body"] == saved["body"] == text
    assert fresh["body_hash"] == saved["body_hash"] != base
    assert fresh["html"] == saved["html"]
    assert test_db.execute(
        "SELECT content FROM documents WHERE id=%s", (fm["id"],),
    ).fetchone() == (text.strip(),)
    assert _save(client, url, base).status_code == 409
    assert _save(client, url, fresh["body_hash"]).status_code == 200


@pytest.mark.parametrize("change", ["body", "move", "delete", "permission", "new_inode", "row"])
def test_during_staging(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
    test_db: psycopg.Connection[Any], change: str,
) -> None:
    import os

    url, path, base = opened
    fm, _ = parse_frontmatter(path.read_text())
    before = path.read_bytes()
    external = dump_frontmatter(fm, "Unrelated author").encode()
    moved = path.with_name("elsewhere.md")
    flush = os.fsync

    def interrupt(fd: int) -> None:
        flush(fd)
        if change == "body":
            path.write_bytes(external)
        elif change == "move":
            path.rename(moved)
        elif change == "delete":
            path.unlink()
        elif change == "permission":
            path.chmod(0o400)
        elif change == "new_inode":
            moved.write_bytes(before)
            moved.replace(path)
        else:
            test_db.execute(
                "UPDATE documents SET sensitivity='confidential' WHERE id=%s", (fm["id"],),
            )

    monkeypatch.setattr(os, "fsync", interrupt)
    response = _save(client, url, base)
    assert response.status_code in {403, 409}
    assert not list(path.parent.glob(".brain-edit-*.tmp"))
    if change in ("delete", "move"):
        assert not path.exists()
        if change == "move":
            assert moved.read_bytes() == before
    else:
        assert path.read_bytes() == (external if change == "body" else before)


@pytest.mark.parametrize("change", ["error", "second_write", "row_removed"])
def test_post_replace_failure(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
    test_db: psycopg.Connection[Any], change: str,
) -> None:
    url, path, base = opened
    original = sync.sync_one_file
    hidden = "private-sync-sentinel"
    fm, _ = parse_frontmatter(path.read_text())
    external = "---\ntitle: moved\ntags: [RAW_TAG]\n---\n" + hidden

    def intercept(*args: Any, **kwargs: Any) -> Any:
        if change == "error":
            raise RuntimeError(str(path) + hidden)
        if change == "second_write":
            path.write_text(external)
        else:
            test_db.execute("DELETE FROM documents WHERE id=%s", (fm["id"],))
        return original(*args, **kwargs)

    monkeypatch.setattr(sync, "sync_one_file", intercept)
    response = _save(client, url, base)
    assert response.status_code == 409 and response.json()["error"]["code"] == "sync_failed"
    assert str(path) not in response.text and hidden not in response.text
    if change == "row_removed":
        assert client.get(url).status_code == 404
    if change == "second_write":
        assert path.read_text() == external
    else:
        assert "New editor text" in path.read_text()


def test_competing_save_rejected_and_lock_released(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import contextmanager

    from brain.db import connect
    from tests.conftest import TEST_DATABASE_URL

    url, path, base = opened
    ctx = cast(Starlette, client.app).state.ui

    @contextmanager
    def separate_connection() -> Any:
        with connect(TEST_DATABASE_URL) as other:
            other.autocommit = True
            yield other

    other = TestClient(create_app(replace(ctx, conn_factory=separate_connection)), base_url=ORIGIN)
    original = notes_service._merge_frontmatter
    inner: list[int] = []

    def simultaneous(*args: Any, **kwargs: Any) -> dict[str, Any]:
        if not inner:
            inner.append(-1)
            inner[0] = _save(other, url, base, "Competing edit").status_code
        return original(*args, **kwargs)

    monkeypatch.setattr(notes_service, "_merge_frontmatter", simultaneous)
    first = _save(client, url, base, "First writer")
    assert inner == [409] and first.status_code == 200
    assert parse_frontmatter(path.read_text())[1] == "First writer"
    second = _save(other, url, first.json()["body_hash"], "Next writer")
    assert second.status_code == 200
    assert parse_frontmatter(path.read_text())[1] == "Next writer"


@pytest.mark.parametrize(("first", "next_body"), [
    ("Same\n", "Same"),
    ("Same", " Same "),
    ("---\nsubtitle: First\n---\n\nSame", "---\nsubtitle: Second\n---\n\nSame"),
    ("Same\n<!-- BRAIN_DERIVED_START -->\nAuto\n<!-- BRAIN_DERIVED_END -->", "Same"),
])
def test_exact_editor_token(
    client: TestClient, opened: tuple[str, Path, str], first: str, next_body: str,
) -> None:
    url, path, _ = opened
    fields, _ = parse_frontmatter(path.read_text())
    path.write_text(dump_frontmatter(fields, first))
    before = client.get(url).json()
    changed = dump_frontmatter(fields, next_body)
    path.write_text(changed)
    after = client.get(url).json()
    assert body_hash(first) == body_hash(next_body)
    assert before["body_hash"] != after["body_hash"]
    for stale in (before["body_hash"], body_hash(first), "bad-hash"):
        denied = _save(client, url, stale)
        assert denied.status_code == 409 and denied.json()["error"]["code"] == "stale_write"
        assert path.read_text() == changed
    assert _save(client, url, after["body_hash"]).status_code == 200


def test_markdown_is_not_parsed_as_a_second_header(
    client: TestClient, opened: tuple[str, Path, str],
) -> None:
    url, path, _ = opened
    fields, _ = parse_frontmatter(path.read_text())
    body = "---\ntitle: [\n---\n\nAn ordinary Markdown body.\n"
    note = dump_frontmatter(fields, body)
    path.write_text(note)
    first = client.get(url).json()
    assert first["body"] == body
    app = create_app(replace(cast(Starlette, client.app).state.ui, read_only=True))
    read_only = TestClient(app, base_url=ORIGIN).get(url)
    assert read_only.status_code == 200 and "body" not in read_only.json()
    path.write_bytes(note.replace("\n", "\r\n").encode())
    second = client.get(url).json()
    assert second["body_hash"] == first["body_hash"]
    assert _save(client, url, first["body_hash"], body + "Saved.\n").status_code == 200


def test_row_permission_change_during_get(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
    test_db: psycopg.Connection[Any],
) -> None:
    from brain.ui import vault_edits

    url, path, _ = opened
    ctx = cast(Starlette, client.app).state.ui
    restricted = TestClient(create_app(replace(ctx, serve_confidential_bodies=False)),
                            base_url=ORIGIN)
    fm, _ = parse_frontmatter(path.read_text())
    original = vault_edits.snapshot

    def change_row(*args: Any, **kwargs: Any) -> vault_edits.Snapshot:
        observed = original(*args, **kwargs)
        test_db.execute("UPDATE documents SET sensitivity='confidential' WHERE id=%s", (fm["id"],))
        return observed

    monkeypatch.setattr(vault_edits, "snapshot", change_row)
    response = restricted.get(url)
    assert "Three unresolved threads" not in response.text
    assert "body_hash" not in response.json()
    assert response.json().get("withheld")


def test_disappeared_during_sync_is_not_logged(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    url, path, base = opened
    real_sync = sync.sync_one_file

    def disappeared(*args: Any, **kwargs: Any) -> Any:
        path.unlink()
        return real_sync(*args, **kwargs)

    monkeypatch.setattr(sync, "sync_one_file", disappeared)
    response = _save(client, url, base)
    assert response.status_code == 409 and response.json()["error"]["code"] == "sync_failed"
    assert path.name not in caplog.text and path.name not in response.text
    assert not path.exists()


def test_competing_temporary_survives(
    client: TestClient, opened: tuple[str, Path, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os

    url, path, base = opened
    before = path.read_bytes()
    flush = os.fsync

    def swap(fd: int) -> None:
        flush(fd)
        temp, = path.parent.glob(".brain-edit-*.tmp")
        temp.unlink()
        temp.write_bytes(b"Independent")

    monkeypatch.setattr(os, "fsync", swap)
    response = _save(client, url, base)
    assert response.status_code == 409
    assert path.read_bytes() == before
    remaining, = path.parent.glob(".brain-edit-*.tmp")
    assert remaining.read_bytes() == b"Independent"


def test_synced_move_is_resolved_by_document_id(
    client: TestClient, opened: tuple[str, Path, str], test_db: psycopg.Connection[Any],
) -> None:
    url, path, base = opened
    moved = path.with_name("renamed.md")
    path.rename(moved)
    assert _save(client, url, base).status_code == 404
    assert not path.exists()
    relative = "projects/" + moved.name
    test_db.execute("UPDATE documents SET vault_path=%s WHERE id=%s",
                    (relative, parse_frontmatter(moved.read_text())[0]["id"]))
    assert client.get(url).json()["vault_path"] == relative
    assert _save(client, url, base).status_code == 200
    assert not path.exists()
    assert parse_frontmatter(moved.read_text())[1] == "New editor text\n"


@pytest.mark.parametrize("content", [" A note.\n", "---\nkey: val\n---\n\nDetails.\n"])
def test_valid_non_editor_hashes_unchanged(
    client: TestClient, opened: tuple[str, Path, str], test_db: psycopg.Connection[Any],
    ingested: dict[str, str], content: str,
) -> None:
    url, path, _ = opened
    fields, _ = parse_frontmatter(path.read_text())
    path.write_text(dump_frontmatter(fields, content))
    app = create_app(replace(cast(Starlette, client.app).state.ui, read_only=True))
    read_only = TestClient(app, base_url=ORIGIN)
    assert read_only.get(url).json()["body_hash"] == body_hash(content)

    for doc_id in [ingested["id"], fields["id"]]:
        test_db.execute(
            "UPDATE documents SET vault_path=NULL,content=%s WHERE id=%s", (content, doc_id),
        )
        response = client.get("/api/notes/" + doc_id)
        assert response.status_code == 200 and response.json()["body"] == content
        assert response.json()["body_hash"] == body_hash(content)


def test_ingested_prose_between_rules_has_a_token(
    client: TestClient, test_db: psycopg.Connection[Any], ingested: dict[str, str],
) -> None:
    import yaml

    content = "---\nfield: [\n---\n\nBody"
    with pytest.raises(yaml.YAMLError):
        body_hash(content)
    test_db.execute("UPDATE documents SET content=%s WHERE id=%s", (content, ingested["id"]))
    url = "/api/notes/" + ingested["id"]
    response = client.get(url)
    assert response.status_code == 200 and response.json()["body"] == content
    assert len(response.json()["body_hash"]) == 64
    assert response.json()["body_hash"] == client.get(url).json()["body_hash"]
