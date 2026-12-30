"""Inspector-only vault snapshots and cooperative save guards.

A stable Postgres key serializes editor saves through the final observation.
For other programs the final byte comparison and rename are separate operations.
An independent editor can still win the short interval between them.
"""
from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import yaml

from ..sensitivity import CONFIDENTIAL, DEFAULT_SENSITIVITY
from ..tags import normalize_tags
from ..vault.frontmatter import body_hash, dump_frontmatter, parse_frontmatter
from ..vault.link_rewrite import rewrite_wiki_links
from ..vault.sync import _coerce_tag_list, _normalized_body
from . import edit_metadata
from .errors import UiConflict, UiForbidden, UiNotFound


def stale() -> UiConflict:
    return UiConflict("The vault note changed or cannot be verified.", code="stale_write")


def sync_failed() -> UiConflict:
    return UiConflict(
        "The file was saved but the result could not be verified. Refresh before retrying.",
        code="sync_failed",
    )


@dataclass(frozen=True)
class Snapshot:
    raw: bytes
    info: os.stat_result
    fields: dict[str, Any]
    body: str
    level: str


@contextmanager
def _directory(root: Path, relative: Path) -> Iterator[int]:
    """Pin the parent, rejecting symlinks below the configured vault root."""
    if (relative.is_absolute() or relative.suffix.lower() != ".md"
            or relative.parts[0] in {"_ingested", "_templates", "_attachments"}
            or any(part.startswith(".") for part in relative.parts)):
        raise stale()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(root.resolve(strict=True), flags)
    try:
        for part in relative.parts[:-1]:
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        yield parent
    finally:
        os.close(parent)


def _same(left: os.stat_result, right: os.stat_result) -> bool:
    return (os.path.samestat(left, right) and left.st_mtime_ns == right.st_mtime_ns
            and left.st_ctime_ns == right.st_ctime_ns and left.st_size == right.st_size)


def _read(parent: int, name: str) -> tuple[bytes, os.stat_result]:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise stale()
        raw = source.read()
        if not _same(info, os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise stale()
        return raw, info


def editor_hash(body: str) -> str:
    """Bind the token to the entire, already parsed editor source.

    Snapshot reads normalize line endings. The domain prefix rejects older
    lossy tokens even if a later editor removed the original whitespace.
    """
    return hashlib.sha256(b"brain-ui-vault-v1\0" + body.encode()).hexdigest()


def reading_hash(body: str) -> str:
    """Preserve legacy hashes, except where prose between rules fails YAML parsing."""
    try:
        return body_hash(body)
    except (ValueError, RuntimeError, yaml.YAMLError):
        return editor_hash(body)


def _check_keys(text: str) -> None:
    # Ordinary YAML loading silently accepts a second sensitivity or identity.
    lines = text.splitlines()
    header = "\n".join(lines[1:lines.index("---", 1)])
    node = yaml.compose(header, Loader=yaml.SafeLoader)
    if not isinstance(node, yaml.MappingNode):
        raise stale()
    keys: set[str] = set()
    for key, _ in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.value == "<<" or key.value in keys:
            raise stale()
        keys.add(key.value)


def snapshot(root: Path, relative: Path, document_id: str) -> Snapshot:
    """Fail closed on missing, unreadable, malformed or substituted managed files."""
    try:
        with _directory(root, relative) as parent:
            raw, info = _read(parent, relative.name)
        text = raw.decode().replace("\r\n", "\n").replace("\r", "\n")
        fields, body = parse_frontmatter(text)
        if fields.get("id") != document_id or fields.get("kind", "vault") != "vault":
            raise stale()
        _check_keys(text)
        level = fields.get("sensitivity", DEFAULT_SENSITIVITY)
        if level not in (DEFAULT_SENSITIVITY, CONFIDENTIAL):
            raise stale()
        return Snapshot(raw, info, fields, body, level)
    except FileNotFoundError:
        raise UiNotFound("The vault note file is missing.", code="vault_file_missing") from None
    except (OSError, ValueError, RuntimeError, yaml.YAMLError):
        raise stale() from None


def private_source(
    conn: psycopg.Connection[Any], root: Path, relative: Path, document_id: str, source: Snapshot,
) -> bool:
    """Recheck row policy after file I/O and reject a replaced file."""
    row = conn.execute(
        "SELECT vault_path, kind, sensitivity FROM documents WHERE id=%s", (document_id,),
    ).fetchone()
    if not row:
        raise UiNotFound("No such document.", code="note_not_found")
    if row[:2] != (relative.as_posix(), "vault"):
        raise stale()
    try:
        with _directory(root, relative) as parent:
            if not _same(source.info, os.stat(relative.name, dir_fd=parent, follow_symlinks=False)):
                raise stale()
    except (OSError, ValueError, RuntimeError):
        raise stale() from None
    return CONFIDENTIAL in (source.level, row[2])


def prepare(
    conn: psycopg.Connection[Any], document_id: str, fields: dict[str, Any], body: str,
    *, edit_body: bool,
) -> tuple[str, str]:
    """Apply sync's normalizations before the one guarded write."""
    tags = _coerce_tag_list(fields.get("tags"))
    normalized = normalize_tags(tags)
    if normalized != tags:
        fields["tags"] = normalized
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    if edit_body and fields.get("content_type") != "code":
        body, _ = rewrite_wiki_links(body, document_id=document_id, conn=conn)
    text = dump_frontmatter(fields, body)
    if "\0" in text:
        raise stale()
    return text, body


@contextmanager
def serial_save(conn: psycopg.Connection[Any], document_id: str) -> Iterator[None]:
    key = ("brain-ui-save:" + document_id,)
    locked = conn.execute(
        "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", key
    ).fetchone()
    if not locked or not locked[0]:
        raise stale()
    try:
        yield
    finally:
        conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", key)


def authorize(
    conn: psycopg.Connection[Any], document_id: str, relative: Path, level: str,
    allow_private: bool,
) -> None:
    row = conn.execute(
        "SELECT vault_path, kind, sensitivity FROM documents WHERE id=%s FOR UPDATE NOWAIT",
        (document_id,),
    ).fetchone()
    if row is None or row[:2] != (relative.as_posix(), "vault"):
        raise stale()
    if CONFIDENTIAL in (row[2], level) and not allow_private:
        raise UiForbidden("This note is withheld.", code="body_withheld")
    if row[2] == CONFIDENTIAL and level != CONFIDENTIAL:
        # An inspector edit cannot implicitly declassify a row.
        raise stale()


def _replace(
    conn: psycopg.Connection[Any], document_id: str, root: Path, relative: Path,
    original: Snapshot, text: str, allow_private: bool,
) -> os.stat_result:
    if not original.info.st_mode & 0o222 or not os.access(root / relative, os.W_OK):
        raise stale()
    with _directory(root, relative) as parent:
        name = ".brain-edit-" + uuid4().hex + ".tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(name, flags, 0o600, dir_fd=parent)
        staged = os.fstat(fd)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(text.encode())
                stream.flush()
                os.fchmod(fd, original.info.st_mode & 0o777)
                os.fsync(fd)
                staged = os.fstat(fd)
            with conn.transaction(), _directory(root, relative) as current:
                authorize(conn, document_id, relative, original.level, allow_private)
                if not os.path.samestat(os.fstat(parent), os.fstat(current)):
                    raise stale()
                if not _same(staged, os.stat(name, dir_fd=parent, follow_symlinks=False)):
                    raise stale()
                raw, info = _read(parent, relative.name)
                if not _same(original.info, info) or original.raw != raw:
                    raise stale()
                os.replace(name, relative.name, src_dir_fd=parent, dst_dir_fd=parent)
                return staged
        finally:
            try:
                if os.path.samestat(staged, os.stat(name, dir_fd=parent, follow_symlinks=False)):
                    os.unlink(name, dir_fd=parent)
            except FileNotFoundError:
                pass


def replace(
    conn: psycopg.Connection[Any], document_id: str, root: Path, relative: Path,
    original: Snapshot, text: str, allow_private: bool,
) -> os.stat_result:
    try:
        return _replace(conn, document_id, root, relative, original, text, allow_private)
    except (OSError, ValueError, RuntimeError, psycopg.Error):
        raise stale() from None


def verify_row(
    conn: psycopg.Connection[Any], document_id: str, relative: Path, level: str, text: str
) -> None:
    row = conn.execute(
        "SELECT vault_path,kind,sensitivity,content_hash,content,title,tags,content_type "
        "FROM documents WHERE id=%s",
        (document_id,),
    ).fetchone()
    fields, body = parse_frontmatter(text)
    if not row or row[:5] != (
        relative.as_posix(), "vault", level, body_hash(text), _normalized_body(body),
    ):
        raise sync_failed()
    visible = edit_metadata.from_file(fields)
    if (row[5] != visible["title"] or sorted(row[6] or []) != sorted(visible["tags"])
            or row[7] != visible["content_type"]):
        raise sync_failed()
