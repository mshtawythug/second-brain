"""Only remove reviewed orphan bytes with no outstanding publication claim."""

from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest

from brain.vault import mirror_journal as journal
from brain.vault.frontmatter import dump_frontmatter

from . import test_ui_routes as routes
from .conftest import TEST_DATABASE_URL

DB = psycopg.Connection[Any]
ingested = routes.ingested


def _mirror(root: Path, document_id: str) -> Path:
    path = root / "_ingested" / "old.md"
    path.parent.mkdir()
    path.write_text(dump_frontmatter({"id": document_id, "title": "Synthetic"}, "body"))
    return path


@pytest.mark.parametrize(
    "change", ["id", "previous", "path", "edit", "replace", "owner", "symlink"]
)
def test_prune_revalidates_on_apply(
    test_db: DB, tmp_path: Path, change: str, ingested: dict[str, str]
) -> None:
    from brain.vault.mirror_prune import inspect_candidate, remove_orphan

    doc_id = uuid4()
    path = _mirror(tmp_path, str(doc_id))
    relative = path.relative_to(tmp_path).as_posix()
    candidate = inspect_candidate(test_db, tmp_path, path, stale=False)
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as other:
        if change in ("id", "previous", "path"):
            journal.reserve(
                other,
                journal.Claim(
                    uuid4(),
                    doc_id if change == "id" else uuid4(),
                    doc_id if change == "previous" else None,
                    journal.path_key(relative if change == "path" else "elsewhere.md"),
                    journal.digest(path.read_bytes()),
                    None,
                    "a" * 64,
                ),
            )
        elif change == "owner":
            other.execute(
                "UPDATE documents SET vault_path=%s WHERE id=%s", (relative, ingested["id"])
            )
        elif change == "edit":
            path.write_bytes(path.read_bytes() + b"late text")
        else:
            other_file = path.rename(tmp_path / "other.md")
            if change == "replace":
                path.write_bytes(other_file.read_bytes())
            else:
                path.symlink_to(other_file)
    before = path.read_bytes()
    with pytest.raises(journal.MirrorError):
        remove_orphan(test_db, candidate)
    assert path.read_bytes() == before
    if change in ("id", "previous", "path", "owner", "symlink"):
        with pytest.raises(journal.MirrorError):
            inspect_candidate(test_db, tmp_path, path, stale=False)


def test_prune_legacy_orphan_and_missing_schema(test_db: DB, tmp_path: Path) -> None:
    from brain.vault.mirror_prune import inspect_candidate, remove_orphan

    path = _mirror(tmp_path, str(uuid4()))
    candidate = inspect_candidate(test_db, tmp_path, path, stale=False)
    with test_db.transaction(force_rollback=True):
        test_db.execute("ALTER TABLE mirror_publications RENAME TO test_pending")
        with pytest.raises(journal.Unavailable):
            remove_orphan(test_db, candidate)
        assert path.is_file()
    remove_orphan(test_db, candidate)
    assert not path.exists()


@pytest.mark.parametrize("change", ["clean", "missing", "edit", "wrong"])
def test_prune_stale_needs_a_live_matching_copy(
    test_db: DB, tmp_path: Path, ingested: dict[str, str], change: str
) -> None:
    from brain.vault.mirror_prune import inspect_candidate, remove_orphan

    doc_id = ingested["id"]
    path = _mirror(tmp_path, doc_id)
    canonical = path.with_name("new.md")
    canonical.write_bytes(path.read_bytes())
    test_db.execute("UPDATE documents SET vault_path=%s WHERE id=%s", ("_ingested/new.md", doc_id))
    with pytest.raises(journal.MirrorError):
        inspect_candidate(test_db, tmp_path, path, stale=False)
    candidate = inspect_candidate(test_db, tmp_path, path, stale=True)
    if change == "clean":
        remove_orphan(test_db, candidate)
        assert not path.exists() and canonical.is_file()
        return
    if change == "missing":
        canonical.unlink()
    elif change == "edit":
        canonical.write_bytes(canonical.read_bytes() + b"extra")
    else:
        canonical.write_text(canonical.read_text().replace(doc_id, str(uuid4())))
    with pytest.raises(journal.MirrorError):
        remove_orphan(test_db, candidate)
    assert path.is_file()


@pytest.mark.parametrize(
    "disk,stored", [("CASE", "case"), ("café", "cafe\u0301"), ("strasse", "Straße")]
)
def test_live_alias_is_not_an_orphan(
    test_db: DB, tmp_path: Path, ingested: dict[str, str], disk: str, stored: str
) -> None:
    from brain.vault.mirror_prune import inspect_candidate

    path = _mirror(tmp_path, str(uuid4()))
    path = path.rename(path.with_name(disk + ".md"))
    test_db.execute(
        "UPDATE documents SET vault_path=%s WHERE id=%s", (f"_ingested/{stored}.md", ingested["id"])
    )
    with pytest.raises(journal.MirrorError):
        inspect_candidate(test_db, tmp_path, path, stale=False)
    assert path.exists()
