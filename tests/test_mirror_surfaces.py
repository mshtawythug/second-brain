"""Unreviewed managed files must survive command and in-process MCP actions."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from mcp.types import INTERNAL_ERROR
from typer.testing import CliRunner

from brain import cli, mcp_server
from brain.cli import app
from brain.config import Config
from brain.enrichment import SummaryResult
from brain.ingest import ExtractedDoc, ingest_document
from brain.mcp_compat import MCPError
from brain.vault import mirrors
from brain.vault.mirror_journal import MirrorError, Pending, Unavailable, Withheld

PRIVATE = "unpublished-copy"


@pytest.fixture
def mirror(
    test_db: psycopg.Connection[Any], fake_embedder: Any, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, patch_embedder: Any,
) -> tuple[str, Path]:
    dsn = os.environ.get(
        "TEST_DATABASE_URL", "postgresql://brain:brain@localhost:5434/second_brain_test",
    )
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("BRAIN_VAULT_PATH", str(tmp_path))
    patch_embedder(fake_embedder)
    state = mcp_server._State(
        cfg=Config(database_url=dsn, vault_path=tmp_path), embedder=fake_embedder,
    )
    monkeypatch.setattr(mcp_server, "_state", state)
    doc = ingest_document(
        test_db, embedder=fake_embedder, source_kind="manual", tags=["one"],
        doc=ExtractedDoc(
            title="Stored copy", content="Synthetic document. " * 40,
            content_type="note", source_path=None, metadata={},
        ), vault_root=tmp_path, enrich=False,
    )
    assert doc.document_id
    row = test_db.execute(
        "SELECT vault_path FROM documents WHERE id=%s", (doc.document_id,)
    ).fetchone()
    assert row and row[0]
    return doc.document_id, tmp_path / row[0]


def _projection(db: psycopg.Connection[Any], doc_id: str) -> Any:
    return db.execute(
        "SELECT title,draft,tags,summary,summary_model,summary_at,updated_at FROM documents "
        "WHERE id=%s",
        (doc_id,),
    ).fetchone()


def _link(test_db: psycopg.Connection[Any], doc_id: str) -> tuple[str, str]:
    target = test_db.execute(
        "INSERT INTO documents(title,content,content_hash,content_type,kind,vault_path) "
        "VALUES ('Target','synthetic','target-hash','note','vault','notes/target.md') "
        "RETURNING id::text"
    ).fetchone()
    assert target
    suggestion = test_db.execute(
        "INSERT INTO link_suggestions "
        "(source_doc_id, target_doc_id, score, graph_score, embed_score, status) "
        "VALUES (%s, %s, 0.7, 0.8, 0.6, 'pending') RETURNING id::text",
        (doc_id, target[0]),
    ).fetchone()
    assert suggestion
    return str(suggestion[0]), str(target[0])


@pytest.mark.parametrize("action", [
    "tag", "mcp_tag", "enrich", "tags", "edit", "mcp_edit", "draft", "delete", "mcp_delete",
    "connect", "mcp_connect",
])
def test_changed_mirror_is_protected(
    test_db: psycopg.Connection[Any], mirror: tuple[str, Path],
    monkeypatch: pytest.MonkeyPatch, action: str,
) -> None:
    doc_id, path = mirror
    path.write_bytes(path.read_bytes() + b"\n" + PRIVATE.encode())
    before = path.read_bytes()
    row = _projection(test_db, doc_id)
    args = ["tag", doc_id, "+later"]
    sid = ""
    if action == "enrich":
        fake = SimpleNamespace(
            model="fixture", count_tokens=lambda text: 60,
            summarize=lambda title, content: SummaryResult(summary="sample", model="fixture"),
        )
        monkeypatch.setattr(cli, "_build_enricher", lambda cfg: fake)
        args = ["enrich", "--backfill"]
    elif action == "edit":
        args = ["edit", doc_id, "--title", "new title"]
    elif action == "draft":
        args = ["mark-draft", doc_id]
    elif action == "delete":
        args = ["rm", doc_id, "--yes"]
    elif action == "tags":
        args = ["tags", "rename", "one", "later", "--apply"]
    elif action.endswith("connect"):
        sid, _ = _link(test_db, doc_id)
        args = ["connect", "accept", sid, "--write"]

    if action.startswith("mcp_"):
        with pytest.raises(MCPError) as error:
            if action == "mcp_edit":
                mcp_server.brain_edit(doc_id, title="new title")
            elif action == "mcp_delete":
                mcp_server.brain_rm(doc_id, confirm=True)
            elif action == "mcp_tag":
                mcp_server.brain_tag(doc_id, add=["later"])
            else:
                mcp_server.brain_connect_accept(id=sid, write=True)
        details: Any = getattr(error.value, "error", error.value)
        assert details.code == INTERNAL_ERROR
        message = details.message
    else:
        result = CliRunner().invoke(app, args)
        assert result.exit_code == 1, result.output
        message = result.stderr
    assert "mirror_conflict" in message
    for secret in (doc_id[:8], "Stored copy", PRIVATE, path.name):
        assert secret not in message
    assert _projection(test_db, doc_id) == row
    assert path.read_bytes() == before
    if sid:
        assert test_db.execute(
            "SELECT status FROM link_suggestions WHERE id=%s", (sid,),
        ).fetchone() == ("pending",)


@pytest.mark.parametrize("failure", [MirrorError, Pending, Unavailable, Withheld])
def test_only_fixed_errors_are_reported(
    test_db: psycopg.Connection[Any], mirror: tuple[str, Path],
    monkeypatch: pytest.MonkeyPatch, failure: type[MirrorError],
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        error = failure()
        error.args = (PRIVATE,)
        raise error from ValueError(PRIVATE)

    doc_id, _ = mirror
    monkeypatch.setattr(cli, "apply_tags", fail)
    monkeypatch.setattr(mcp_server, "apply_tags", fail)
    expected = f"{failure.code}: {failure.message}"
    result = CliRunner().invoke(app, ["tag", doc_id, "+later"])
    assert result.exit_code == 1 and result.stderr.strip() == expected
    assert PRIVATE not in result.output
    for connection in (None, SimpleNamespace(get=lambda: test_db)):
        monkeypatch.setattr(mcp_server._get_state(), "db_conn", connection)
        with pytest.raises(MCPError) as exc:
            mcp_server.brain_tag(doc_id, add=["later"])
        details: Any = getattr(exc.value, "error", exc.value)
        assert details.code == INTERNAL_ERROR
        assert details.message == expected


def test_confidential_upgrade_requires_reconciliation_even_on_repeat(
    test_db: psycopg.Connection[Any], mirror: tuple[str, Path],
) -> None:
    doc_id, path = mirror
    path.write_bytes(path.read_bytes() + PRIVATE.encode())
    before = path.read_bytes()
    for _ in range(2):
        result = CliRunner().invoke(app, ["mark-confidential", doc_id])
        assert result.exit_code == 1, result.output
        assert "mirror_pending" in result.stderr and "Stop publishing" in result.stderr
        for secret in (doc_id[:8], path.name, PRIVATE):
            assert secret not in result.output
        assert path.read_bytes() == before
        assert test_db.execute(
            "SELECT sensitivity FROM documents WHERE id=%s", (doc_id,),
        ).fetchone() == ("confidential",)


@pytest.mark.parametrize("generation", [1, 2])
def test_database_reset_gets_an_independent_default_vault(
    test_db: psycopg.Connection[Any], generation: int,
) -> None:
    # The same slug must be reusable after the DB fixture resets its rows.
    path = Config.load().vault_path / "synthetic-shared-name.md"
    assert not path.exists()
    path.write_text(f"Generation {generation}", encoding="utf-8")


@pytest.fixture
def explicit_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("BRAIN_VAULT_PATH", str(tmp_path))
    return tmp_path


def test_database_reset_respects_a_prior_explicit_vault(
    explicit_vault: Path, test_db: psycopg.Connection[Any],
) -> None:
    assert Config.load().vault_path == explicit_vault


def test_connect_repeated_approval_never_writes_over_a_managed_change(
    test_db: psycopg.Connection[Any], mirror: tuple[str, Path],
) -> None:
    doc_id, path = mirror
    sid, _ = _link(test_db, doc_id)
    accepted = CliRunner().invoke(app, ["connect", "accept", sid, "--write"])
    assert accepted.exit_code == 0 and "wikilink written" in accepted.output
    after = path.read_bytes()
    assert after.count(b"[[notes/target|Target]]") == 1
    modified = path.stat().st_mtime_ns
    repeat = mcp_server.brain_connect_accept(id=sid, write=True)
    assert repeat == {"status": "accepted", "wikilink_written": False}
    assert path.stat().st_mtime_ns == modified and path.read_bytes() == after

    # The link still exists, but the rest of the file changed too.
    path.write_bytes(after + PRIVATE.encode())
    result = CliRunner().invoke(app, ["connect", "accept", sid, "--write"])
    assert result.exit_code == 1 and "mirror_conflict" in result.stderr
    assert path.read_bytes() == after + PRIVATE.encode()


def test_connect_rechecks_target_after_acquiring_source_guard(
    test_db: psycopg.Connection[Any], mirror: tuple[str, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id, path = mirror
    sid, target = _link(test_db, doc_id)
    before = path.read_bytes()
    guard = mirrors.secondary

    def reclassify(*args: Any, **kwargs: Any) -> Any:
        test_db.execute(
            "UPDATE documents SET sensitivity='confidential' WHERE id=%s", (target,),
        )
        return guard(*args, **kwargs)

    monkeypatch.setattr(mirrors, "secondary", reclassify)
    result = CliRunner().invoke(app, ["connect", "accept", sid, "--write"])
    assert result.exit_code == 1 and "mirror_conflict" in result.stderr
    assert "Target" not in result.output
    assert path.read_bytes() == before
    assert test_db.execute(
        "SELECT status FROM link_suggestions WHERE id=%s", (sid,),
    ).fetchone() == ("pending",)
