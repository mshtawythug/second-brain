"""Exercise type transitions through all three public ingested edit entry points."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from typer.testing import CliRunner

from brain import cli, mcp_server
from brain.config import Config
from brain.ingest import update_document

from .conftest import TEST_DATABASE_URL


@pytest.mark.parametrize("surface", ["editor", "flags", "mcp"])
def test_type_only_edit_builds_code_chunks(
    test_db: psycopg.Connection[Any],
    counting_embedder: Any,
    monkeypatch: pytest.MonkeyPatch,
    patch_embedder: Callable[[object], None],
    seed_doc: Callable[..., str],
    tmp_path: Path,
    surface: str,
) -> None:
    vault = tmp_path / "separate"
    monkeypatch.setenv("BRAIN_VAULT_PATH", str(vault))
    patch_embedder(counting_embedder)
    source = "def unique_name():\n    return 42\n"
    doc_id = seed_doc(content=source, metadata={"path": "demo.py"})
    before = test_db.execute(
        "UPDATE documents SET summary=%s WHERE id=%s RETURNING content_hash,summary",
        ("Preserve this summary", doc_id),
    ).fetchone()
    if surface == "mcp":
        cfg = Config(database_url=TEST_DATABASE_URL, vault_path=vault, embedder="none")
        state = mcp_server._State(cfg=cfg, embedder=counting_embedder)
        monkeypatch.setattr(mcp_server, "_state", state)
        result = mcp_server.brain_edit(id_prefix=doc_id[:8], content_type="code")
        assert result["fields_changed"] == ["content_type"] and result["rechunked"]
    else:
        flags = ["--content-type", "code"]
        if surface == "editor":

            def change(*args: Any, **kwargs: Any) -> tuple[dict[str, str], str]:
                return {"content_type": "code"}, source

            monkeypatch.setattr(cli, "run_editor_session", change)
            flags = []
        invoked = CliRunner().invoke(cli.app, ["edit", doc_id[:8], *flags])
        assert invoked.exit_code == 0, invoked.output
    assert counting_embedder.embed_calls == 1
    assert (
        test_db.execute(
            "SELECT content_hash,summary FROM documents WHERE id=%s", (doc_id,)
        ).fetchone()
        == before
    )
    head = test_db.execute(
        "SELECT content FROM chunks WHERE document_id=%s ORDER BY chunk_index", (doc_id,)
    ).fetchone()
    assert head and head[0].startswith("demo.py:1-2 unique_name")


def test_type_only_transition_requires_rebuild_or_leaves_row_intact(
    test_db: psycopg.Connection[Any],
    seed_doc: Callable[..., str],
) -> None:
    doc_id = seed_doc()
    first = update_document(test_db, document_id=doc_id, new_content_type="memo")
    assert first.fields_changed == ["content_type"] and not first.rechunked
    with pytest.raises(ValueError, match="embedder"):
        update_document(test_db, document_id=doc_id, new_content_type="code")
    assert test_db.execute(
        "SELECT content_type FROM documents WHERE id=%s", (doc_id,)
    ).fetchone() == ("memo",)
