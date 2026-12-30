"""Pin each prune candidate at inspection and revalidate it before unlink."""

from __future__ import annotations

import os
import unicodedata
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg

from . import mirror_files as files
from . import mirror_journal as journal
from .mirror_journal import MirrorError


@dataclass(frozen=True, repr=False)
class Candidate:
    vault_path: Path
    relative: str
    document_id: str
    canonical: str | None
    signature: tuple[int, int, int, int, str]


def _identity(file: files.File) -> str:
    raw_id = file.fields.get("id")
    if not isinstance(raw_id, str) or file.fields.get("kind", "ingested") != "ingested":
        raise MirrorError()
    try:
        return str(UUID(raw_id))
    except ValueError:
        raise MirrorError() from None


def _check(
    stack: ExitStack,
    conn: psycopg.Connection[Any],
    root: Path,
    relative: str,
    document_id: str,
    *,
    stale: bool,
) -> tuple[Candidate, files.File]:
    file = files.observe(root, relative)
    if file is None or _identity(file) != document_id:
        raise MirrorError()
    # Any tier can own the path. A foreign ID at that location is a
    # clobbered mirror, never an orphan or a superseded slug.
    # PostgreSQL lower() and Python casefold() differ on non-ASCII text.
    # Only discard definite ASCII non-matches before applying the lock key.
    owners = conn.execute(
        'SELECT vault_path FROM documents WHERE lower(vault_path COLLATE "C")=%s '
        "OR octet_length(vault_path) <> char_length(vault_path)",
        (unicodedata.normalize("NFC", relative).casefold(),),
    )
    key = journal.path_key(relative)
    if any(journal.path_key(name) == key for (name,) in owners):
        raise MirrorError()
    row = conn.execute(
        "SELECT kind,vault_path FROM documents WHERE id=%s", (document_id,)
    ).fetchone()
    canonical = None
    if stale:
        if not row or row[0] != "ingested" or not row[1]:
            raise MirrorError()
        canonical = str(row[1])
        if journal.path_key(canonical) == journal.path_key(relative):
            raise MirrorError()
        # A moved file may be the only surviving copy. Require the current
        # mirror and compare material content, including hand-edited metadata.
        stack.enter_context(journal.guard(conn, None, canonical))
        current = files.observe(root, canonical)
        if (
            not current
            or os.path.samestat(file.info, current.info)
            or _identity(current) != document_id
            or current.fingerprint != file.fingerprint
        ):
            raise MirrorError()
    elif row:
        raise MirrorError()
    info = file.info
    signature = (
        info.st_dev,
        info.st_ino,
        info.st_ctime_ns,
        info.st_mtime_ns,
        journal.digest(file.raw),
    )
    return Candidate(root, relative, document_id, canonical, signature), file


def inspect_candidate(
    conn: psycopg.Connection[Any], vault_path: Path, path: Path, *, stale: bool
) -> Candidate:
    """Check the exact candidate the CLI will offer for deletion."""
    try:
        relative = path.relative_to(vault_path).as_posix()
        if relative.casefold() == "_ingested/readme.md":
            raise MirrorError()
        file = files.observe(vault_path, relative)
        if file is None:
            raise MirrorError()
        document_id = _identity(file)
        with journal.guard(conn, document_id, relative), ExitStack() as stack:
            candidate, checked = _check(stack, conn, vault_path, relative, document_id, stale=stale)
            if file != checked:
                raise MirrorError()
            return candidate
    except (OSError, ValueError, RuntimeError, psycopg.Error):
        raise MirrorError() from None


def remove_orphan(conn: psycopg.Connection[Any], candidate: Candidate) -> None:
    """Reject pending, replaced, reclassified or newly owned files."""
    root = candidate.vault_path
    relative = candidate.relative
    try:
        with journal.guard(conn, candidate.document_id, relative), ExitStack() as stack:
            checked, file = _check(
                stack,
                conn,
                root,
                relative,
                candidate.document_id,
                stale=candidate.canonical is not None,
            )
            if checked != candidate:
                raise MirrorError()
            files.install(root, relative, file, None)
    except (OSError, ValueError, RuntimeError, psycopg.Error):
        raise MirrorError() from None
