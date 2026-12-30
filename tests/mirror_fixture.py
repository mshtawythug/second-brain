"""Materialize an exact legacy export for a synthetic, manually seeded row."""
from pathlib import Path
from typing import Any

import psycopg

from brain.vault.export import _build_frontmatter, _fetch_document_for_export
from brain.vault.frontmatter import dump_frontmatter


def write_snapshot(conn: psycopg.Connection[Any], doc_id: str, vault_root: Path) -> Path:
    row = _fetch_document_for_export(conn, doc_id)
    assert row and row.kind == "ingested" and row.vault_path
    target = vault_root / row.vault_path
    target.parent.mkdir(parents=True, exist_ok=True)
    assert not target.exists()
    target.write_text(dump_frontmatter(_build_frontmatter(row), row.content), encoding="utf-8")
    return target
