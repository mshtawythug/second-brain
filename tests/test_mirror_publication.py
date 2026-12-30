"""Exercises the journal with real, disposable rows and independent connections."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.ingest import apply_tags, ingest_document, update_document
from brain.ingest.stdin import make_doc
from brain.queries import set_document_sensitivity
from brain.ui.ingest_service import ingest_failure
from brain.vault import mirror_files, mirrors
from brain.vault import mirror_journal as journal
from brain.vault.delete import delete_document
from brain.vault.export import export_vault, regenerate_vault_file
from brain.vault.frontmatter import dump_frontmatter, parse_frontmatter
from brain.vault.sync import sync_one_file, sync_vault

from . import test_ui_mirror_journal as suite
from . import test_ui_routes as routes
from .conftest import TEST_DATABASE_URL

ui_cfg = suite.ui_cfg
ui_vault = suite.ui_vault
ingested = suite.ingested
client = suite.client
managed = suite.managed
DB = psycopg.Connection[Any]
Fixture = tuple[str, Path, dict[str, Any]]


def interrupt(*args: Any, **kwargs: Any) -> None:
    raise OSError("device unavailable")


@pytest.mark.parametrize("where", ["install", "acknowledge"])
def test_restart_and_stale_retry(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    fake_embedder: Any,
    where: str,
) -> None:
    doc_id = ingested["id"]
    _, path, _ = managed
    with monkeypatch.context() as patch, pytest.raises(journal.Pending):
        patch.setattr(mirror_files if where == "install" else journal, where, interrupt)
        apply_tags(test_db, doc_id, add=["saved"], vault_root=ui_vault)
    token = journal.token(test_db, doc_id)
    assert token and "saved" in routes._stored(test_db, doc_id)[2]
    expected = path.read_bytes()
    assert (b"saved" in expected) == (where == "acknowledge")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as observer:
        assert sync_vault(observer, vault_path=ui_vault, embedder=fake_embedder).errors
        assert journal.token(observer, doc_id) == token
        assert path.read_bytes() == expected
        path.write_bytes(expected + b"unreviewed")
        with pytest.raises(journal.MirrorError):
            mirrors.retry(observer, ui_vault, doc_id, token, allow_private=True)
        assert path.read_bytes() == expected + b"unreviewed"
        path.write_bytes(expected)
        mirrors.retry(observer, ui_vault, doc_id, token, allow_private=True)
        assert "saved" in parse_frontmatter(path.read_text())[0]["tags"]
        assert journal.token(observer, doc_id) is None


@pytest.mark.parametrize(
    "destination", ["_ingested/README.md", "recovered.md", "_ingested/other.md"]
)
def test_interrupted_deletion_is_never_reimported(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    fake_embedder: Any,
    destination: str,
) -> None:
    doc_id = ingested["id"]
    _, path, _ = managed
    with monkeypatch.context() as patch, pytest.raises(journal.Pending):
        patch.setattr(mirror_files, "install", interrupt)
        delete_document(test_db, document_id=doc_id, vault_root=ui_vault, graph_syncer=None)
    assert journal.pending(test_db, doc_id) and not journal.token(test_db, doc_id)
    target = ui_vault / destination
    path.replace(target)
    report = sync_one_file(test_db, embedder=fake_embedder, vault_path=ui_vault, file_path=target)
    assert report.errors
    assert not test_db.execute("SELECT 1 FROM documents WHERE id=%s", (doc_id,)).fetchone()


@pytest.mark.parametrize("key", ["id", "source", "external_id", "kind"])
def test_sync_rejects_lost_or_disputed_identity(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
    fake_embedder: Any,
    key: str,
) -> None:
    doc_id = ingested["id"]
    _, path, _ = managed
    fields, body = parse_frontmatter(path.read_text())
    if key == "id":
        fields.pop(key)
    else:
        fields[key] = "vault"
    before = routes._stored(test_db, doc_id)
    path.write_text(dump_frontmatter(fields, body + "competing edit"))
    assert sync_vault(test_db, vault_path=ui_vault, embedder=fake_embedder).errors
    assert routes._stored(test_db, doc_id) == before


@pytest.mark.parametrize("key", ["title", "tags"])
def test_late_metadata_change_is_not_recorded_as_clean(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
    fake_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
) -> None:
    _, path, _ = managed
    real = mirrors.imported

    def late(*args: Any, **kwargs: Any) -> None:
        fields, body = parse_frontmatter(path.read_text())
        fields[key] = ["other"] if key == "tags" else "Other title"
        path.write_text(dump_frontmatter(fields, body))
        real(*args, **kwargs)

    monkeypatch.setattr(mirrors, "imported", late)
    assert sync_vault(test_db, vault_path=ui_vault, embedder=fake_embedder).errors
    with pytest.raises(journal.MirrorError):
        update_document(test_db, document_id=ingested["id"], new_title="Title", vault_root=ui_vault)


def test_contended_identity_blocks_only_the_managed_write(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
) -> None:
    doc_id = ingested["id"]
    with (
        psycopg.connect(TEST_DATABASE_URL, autocommit=True) as owner,
        journal.guard(owner, doc_id),
    ):
        with pytest.raises(journal.MirrorError):
            apply_tags(test_db, doc_id, add=["blocked"], vault_root=ui_vault)
        assert "blocked" not in routes._stored(test_db, doc_id)[2]
    assert "released" in apply_tags(test_db, doc_id, add=["released"], vault_root=ui_vault)


@pytest.mark.fresh_schema
@pytest.mark.parametrize("defect", ["primary", "unique", "missing", "wrong_type", "baseline"])
def test_schema_drift_fails_closed(
    test_db: DB,
    managed: Fixture,
    ingested: dict[str, str],
    client: TestClient,
    defect: str,
) -> None:
    url, path, token = managed
    before = path.read_bytes(), routes._stored(test_db, ingested["id"])
    if defect == "primary":
        test_db.execute("ALTER TABLE mirror_publications DROP CONSTRAINT mirror_publications_pkey")
    if defect == "unique":
        test_db.execute(
            "ALTER TABLE mirror_publications DROP CONSTRAINT mirror_publications_path_hash_key"
        )
    if defect == "missing":
        test_db.execute("DROP TABLE mirror_publications")
    if defect == "wrong_type":
        test_db.execute("ALTER TABLE mirror_publications ALTER protocol TYPE integer")
    if defect == "baseline":
        test_db.execute("ALTER TABLE mirror_baselines DROP CONSTRAINT mirror_baselines_pkey")
    reply = client.put(url, headers=suite.HEADERS, json=suite._payload(token))
    assert reply.status_code == 503 and reply.json()["error"]["code"] == "mirror_unavailable"
    assert "mirror_token" not in client.get(url).json()
    assert before == (path.read_bytes(), routes._stored(test_db, ingested["id"]))


@pytest.mark.parametrize("changed", ["body", "metadata", "missing"])
def test_force_never_discards_external_work(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
    fake_embedder: Any,
    changed: str,
) -> None:
    doc_id = ingested["id"]
    _, path, _ = managed
    fields, body = parse_frontmatter(path.read_text())
    if changed == "metadata":
        path.write_text(dump_frontmatter(dict(fields, extra="independent"), body))
    if changed == "body":
        path.write_text(dump_frontmatter(fields, body + "late"))
    if changed == "missing":
        path.unlink()
    prior = path.read_bytes() if path.exists() else None
    before = routes._stored(test_db, doc_id)
    with pytest.raises(journal.MirrorError):
        regenerate_vault_file(test_db, doc_id, vault_path=ui_vault, force=True)
    with pytest.raises(journal.MirrorError):
        ingest_document(
            test_db,
            embedder=fake_embedder,
            vault_root=ui_vault,
            force=True,
            doc=make_doc(content=before[1], title=before[0], content_type="transcript"),
            source_kind="krisp",
            source_external_id="meeting-atomicity-1",
            tags=["new"],
        )
    assert export_vault(test_db, vault_path=ui_vault, force=True).written == 0
    assert (path.read_bytes() if path.exists() else None) == prior
    assert routes._stored(test_db, doc_id) == before


def test_upgrade_invalidates_prior_claim_without_lowering_tier(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id = ingested["id"]
    with monkeypatch.context() as patch, pytest.raises(journal.Pending):
        patch.setattr(mirror_files, "install", interrupt)
        apply_tags(test_db, doc_id, add=["saved"], vault_root=ui_vault)
    token = journal.token(test_db, doc_id)
    assert token
    with pytest.raises(journal.ProtectionPending):
        set_document_sensitivity(
            test_db, document_id=doc_id, level="confidential", vault_root=ui_vault
        )
    with pytest.raises(journal.MirrorError):
        mirrors.retry(test_db, ui_vault, doc_id, token, allow_private=True)
    with pytest.raises(journal.MirrorError):
        set_document_sensitivity(test_db, document_id=doc_id, level="normal", vault_root=ui_vault)
    assert test_db.execute(
        "SELECT sensitivity FROM documents WHERE id=%s",
        (doc_id,),
    ).fetchone() == ("confidential",)


@pytest.mark.parametrize("error", [journal.Pending, journal.Unavailable, journal.MirrorError])
def test_ingest_job_uses_fixed_error(error: type[journal.MirrorError]) -> None:
    result = ingest_failure(error())
    assert result.code == error.code and result.message == error.message
    assert "re-submit" not in result.message


def test_conflicted_protection_scrubs_unaffected_host(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
) -> None:
    from brain.vault.derived_links.fence import rewrite_derived_fences

    from .derived_links.test_fence_confidential import _doc, _link
    from .mirror_fixture import write_snapshot

    _, path, _ = managed
    doc_id = ingested["id"]
    host = _doc(test_db, title="Synthetic host", vault_path="_ingested/host.md")
    other_path = write_snapshot(test_db, host, ui_vault)
    a, b = sorted((host, doc_id))
    _link(test_db, a, b)
    assert rewrite_derived_fences(test_db, {doc_id, host}, vault_path=ui_vault) == 2
    assert "Original Title" in other_path.read_text()
    external = path.read_bytes() + b"guarded edit"
    path.write_bytes(external)
    with pytest.raises(journal.ProtectionPending):
        set_document_sensitivity(
            test_db, document_id=doc_id, level="confidential", vault_root=ui_vault
        )
    assert path.read_bytes() == external
    assert "Original Title" not in other_path.read_text()


@pytest.mark.parametrize("action", ["delete", "replace", "edit"])
def test_pending_publication_does_not_skip_graph_or_replay_it(
    test_db: DB,
    ui_vault: Path,
    fake_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    from unittest.mock import Mock

    doc = make_doc(content="Synthetic evidence.", title="Test case", content_type="transcript")
    initial = ingest_document(
        test_db,
        embedder=fake_embedder,
        vault_root=ui_vault,
        source_kind="manual",
        source_external_id="first",
        doc=doc,
    )
    old = initial.document_id
    assert old
    calls: list[tuple[str, str]] = []

    def record(conn: DB, doc_id: str) -> None:
        assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        calls.append(("reconcile", doc_id))
        raise RuntimeError("synthetic graph failure")

    def remove(conn: DB, doc_id: str) -> None:
        assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        calls.append(("remove", doc_id))
        raise RuntimeError("synthetic graph failure")

    graph = Mock()
    graph.reconcile.side_effect = record
    graph.remove.side_effect = remove
    with monkeypatch.context() as patch, pytest.raises(journal.Pending):
        patch.setattr(mirror_files, "install", interrupt)
        if action == "delete":
            delete_document(test_db, document_id=old, vault_root=ui_vault, graph_syncer=graph)
        elif action == "edit":
            update_document(
                test_db,
                document_id=old,
                vault_root=ui_vault,
                new_title="Edited",
                graph_syncer=graph,
            )
        else:
            ingest_document(
                test_db,
                embedder=fake_embedder,
                vault_root=ui_vault,
                source_kind="manual",
                source_external_id="second",
                doc=doc,
                force=True,
                graph_syncer=graph,
            )
    if action == "delete":
        assert calls == [("remove", old)]
        return
    claim = journal.pending(test_db, old)
    assert claim
    current = str(claim.document_id)
    expected = [("reconcile", current)]
    if action == "replace":
        assert current != old and str(claim.previous_id) == old
        expected.append(("remove", old))
    assert calls == expected
    mirrors.retry(test_db, ui_vault, current, claim.operation_id.hex, allow_private=True)
    assert calls == expected


def test_precommit_rollback_never_notifies_graph(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import Mock

    _, path, _ = managed
    before = path.read_bytes()
    previous = routes._stored(test_db, ingested["id"])
    graph = Mock()
    monkeypatch.setattr(journal, "reserve", interrupt)
    with pytest.raises(OSError):
        update_document(
            test_db,
            document_id=ingested["id"],
            vault_root=ui_vault,
            new_title="Edited",
            graph_syncer=graph,
        )
    assert graph.mock_calls == []
    assert path.read_bytes() == before
    assert routes._stored(test_db, ingested["id"]) == previous


@pytest.mark.parametrize("fenced", [False, True])
def test_connect_replay_validates_exact_insert_and_refuses_any_write(
    test_db: DB,
    managed: Fixture,
    ingested: dict[str, str],
    ui_vault: Path,
    fenced: bool,
) -> None:
    from brain.vault.derived_links.fence import FENCE_END_MARKER, FENCE_START_MARKER, replace_fence

    doc_id = ingested["id"]
    _, path, _ = managed
    relative = path.relative_to(ui_vault).as_posix()
    metadata, body = parse_frontmatter(path.read_text())
    if fenced:
        section = f"{FENCE_START_MARKER}\nGenerated section\n{FENCE_END_MARKER}"
        body = replace_fence(body, section)
        path.write_text(dump_frontmatter(metadata, body))

    def append(source: str) -> str:
        if "[[Target]]" in source:
            return source
        return source.rstrip("\n") + "\n\n## See Also\n\n- [[Target]]\n"

    with mirrors.secondary(test_db, ui_vault, relative, expected_id=doc_id) as write:
        write(path, append(path.read_text()))
    before = path.read_bytes()
    with (
        mirrors.secondary(
            test_db, ui_vault, relative, expected_id=doc_id, expected_append=append
        ) as write,
        pytest.raises(journal.MirrorError),
    ):
        write(path, "must never be written")
    assert before == path.read_bytes()
    path.write_bytes(before + b"extra edit")
    with (
        pytest.raises(journal.MirrorError),
        mirrors.secondary(test_db, ui_vault, relative, expected_id=doc_id, expected_append=append),
    ):
        pytest.fail("A modified file cannot be a successful no-op.")


def test_missing_legacy_root_cannot_prove_a_safe_single_file_repair(
    test_db: DB,
    managed: Fixture,
    ui_vault: Path,
    ingested: dict[str, str],
) -> None:
    _, path, _ = managed
    old = path.read_bytes()
    relative = path.relative_to(ui_vault)
    # Simulate a pre-journal row with no baseline and a relocated vault.
    test_db.execute("DELETE FROM mirror_baselines WHERE document_id=%s", (ingested["id"],))
    moved = ui_vault.with_name("relocated")
    ui_vault.rename(moved)
    with pytest.raises(journal.MirrorError):
        regenerate_vault_file(test_db, ingested["id"], vault_path=ui_vault, force=True)
    assert not ui_vault.exists()
    assert (moved / relative).read_bytes() == old
    fresh = ui_vault.with_name("requested-snapshot")
    assert export_vault(test_db, vault_path=fresh).written == 1
    assert (fresh / relative).is_file() and not ui_vault.exists()
