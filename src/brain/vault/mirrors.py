"""A committed document and its approved mirror have distinct durability boundaries."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg

from . import mirror_files as files
from . import mirror_journal as journal
from .derived_links.fence import extract_fence, render_fenced_section, replace_fence, strip_fence
from .export import (
    _build_frontmatter,
    _DocumentForExport,
    _fetch_document_for_export,
    _paths_taken_by_others,
    _resolve_relative_path,
)
from .mirror_journal import Claim, Pending, Withheld, digest, path_key
from .mirror_journal import MirrorError as MirrorError

_owned: ContextVar[frozenset[tuple[int, str]]] = ContextVar("mirror_owned", default=frozenset())


def _current(conn: psycopg.Connection[Any], document_id: str) -> _DocumentForExport:
    row = _fetch_document_for_export(conn, document_id)
    if not row or row.kind != "ingested":
        raise MirrorError()
    return row


def location(conn: psycopg.Connection[Any], root: Path, row: _DocumentForExport) -> str:
    return _resolve_relative_path(row, _paths_taken_by_others(conn, row.id), vault_root=root)


def _inspect(
    conn: psycopg.Connection[Any],
    root: Path,
    relative: str,
    row: _DocumentForExport,
) -> files.File | None:
    file = files.observe(root, relative)
    prior = journal.baseline(conn, row.id)
    if file is None:
        if prior or row.vault_path:
            raise MirrorError()
        return None
    if file.fields.get("id") != row.id or file.fields.get("kind") != "ingested":
        raise MirrorError()
    if prior:
        if prior.path_hash != path_key(relative) or prior.file_hash != file.fingerprint:
            raise MirrorError()
    elif not file.equivalent(row):
        raise MirrorError()
    return file


def _file_hash(file: files.File | None) -> str | None:
    return digest(file.raw) if file is not None else None


def _generation(root: Path, projection: str) -> str:
    return digest(str(root.resolve()).encode() + b"\x00" + projection.encode())


def _validate(
    root: Path,
    conn: psycopg.Connection[Any],
    relative: str,
    claim: Claim,
) -> _DocumentForExport | None:
    if path_key(relative) != claim.path_hash:
        raise MirrorError()
    row = _fetch_document_for_export(conn, str(claim.document_id))
    if claim.target_hash is None:
        if _generation(root, str(claim.document_id)) != claim.row_hash:
            raise MirrorError()
        if (
            row
            or conn.execute(
                "SELECT 1 FROM documents WHERE vault_path=%s",
                (relative,),
            ).fetchone()
        ):
            raise MirrorError()
        return None
    if (
        not row
        or row.kind != "ingested"
        or row.vault_path != relative
        or _generation(root, files.projection(row)) != claim.row_hash
    ):
        raise MirrorError()
    return row


def _render(
    conn: psycopg.Connection[Any],
    row: _DocumentForExport,
    prior: files.File | None,
) -> bytes:
    # Generated links may have changed visibility since the previous render.
    fence = None
    if prior and extract_fence(prior.body)[1] and not row.draft and row.sensitivity == "normal":
        fence = render_fenced_section(conn, row.id)
    return files.render(row, prior, fence=fence)


def _finish(
    conn: psycopg.Connection[Any],
    root: Path,
    relative: str,
    claim: Claim,
    original: files.File | None,
    payload: bytes | None,
) -> None:
    if claim != journal.pending(conn, str(claim.document_id), relative):
        raise MirrorError()
    row = _validate(root, conn, relative, claim)
    visible = files.observe(root, relative)
    if (
        row
        and visible
        and extract_fence(visible.body)[1]
        and digest(_render(conn, row, visible)) != claim.target_hash
    ):
        raise MirrorError()
    if _file_hash(visible) != claim.target_hash:
        if _file_hash(visible) != claim.prior_hash:
            raise MirrorError()
        if (digest(payload) if payload is not None else None) != claim.target_hash:
            raise MirrorError()
        files.install(root, relative, original, payload)
        visible = files.observe(root, relative)
    if _file_hash(visible) != claim.target_hash:
        raise MirrorError()
    if visible:
        files.flush_visible(root, relative, visible)
    with conn.transaction():
        row = _validate(root, conn, relative, claim)
        journal.acknowledge(
            conn,
            claim,
            visible.baseline(relative, row) if visible and row else None,
        )


@dataclass
class Change:
    conn: psycopg.Connection[Any]
    root: Path
    stack: ExitStack
    before: _DocumentForExport | None
    relative: str | None
    original: files.File | None
    claim: Claim | None = None
    payload: bytes | None = None
    on_pending: list[Callable[[], None]] = field(default_factory=list)

    def lock(self) -> None:
        """Call inside the transaction that owns all row changes."""
        if self.conn.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS:
            raise MirrorError()
        self.conn.execute("SET LOCAL lock_timeout = '2s'")
        if self.before:
            self.conn.execute(
                "SELECT id FROM documents WHERE id=%s FOR UPDATE NOWAIT",
                (self.before.id,),
            )
            if self.before != _current(self.conn, self.before.id):
                raise MirrorError()
            if self.relative:
                observed = files.observe(self.root, self.relative)
                if _file_hash(observed) != _file_hash(self.original):
                    raise MirrorError()

    def stage(self, document_id: str, *, deleting: bool = False) -> None:
        """Durably bind the intended generation to the owning transaction."""
        if self.conn.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS:
            raise MirrorError()
        prior = None
        if not self.before or self.before.id != document_id:
            self.stack.enter_context(journal.guard(self.conn, document_id))
            if self.before:
                prior = UUID(self.before.id)
        if deleting:
            if not self.before or not self.relative:
                raise MirrorError()
            row_hash = document_id
        else:
            row = _current(self.conn, document_id)
            if not self.relative:
                self.relative = location(self.conn, self.root, row)
                self.stack.enter_context(journal.guard(self.conn, None, self.relative))
                if files.observe(self.root, self.relative) is not None:
                    raise MirrorError()
            if row.vault_path and row.vault_path != self.relative:
                raise MirrorError()
            self.conn.execute(
                "UPDATE documents SET vault_path=%s WHERE id=%s AND vault_path IS DISTINCT FROM %s",
                (self.relative, document_id, self.relative),
            )
            self.payload = _render(self.conn, row, self.original)
            row_hash = files.projection(row)
        self.claim = Claim(
            uuid4(),
            UUID(document_id),
            prior,
            path_key(self.relative),
            _file_hash(self.original),
            digest(self.payload) if self.payload is not None else None,
            _generation(self.root, row_hash),
        )
        journal.reserve(self.conn, self.claim)

    def publish(self) -> None:
        if self.claim is None:
            return
        idle = self.conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        if not self.relative or not idle:
            raise MirrorError()
        try:
            _finish(self.conn, self.root, self.relative, self.claim, self.original, self.payload)
        except (MirrorError, OSError, psycopg.Error):
            # The DB committed. Preserve best-effort graph effects (including
            # removed UUIDs) even when a file cannot be installed. A retry
            # replays only the file work, never these callbacks.
            for callback in self.on_pending:
                try:
                    callback()
                except Exception:  # noqa: BLE001 - preserve the committed outcome
                    logging.getLogger(__name__).warning("Graph cleanup deferred after commit.")
            # Never echo an OS path or server detail across a command/UI boundary.
            raise Pending() from None


@contextmanager
def editing(
    conn: psycopg.Connection[Any],
    root: Path,
    document_id: str | None,
    *,
    allow_private: bool = True,
) -> Iterator[Change]:
    """Take the old projection and immutable disk snapshot before the first mutation."""
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise MirrorError()
    with ExitStack() as stack:
        stack.enter_context(journal.guard(conn, document_id))
        before = _current(conn, document_id) if document_id else None
        relative = None
        original = None
        if before:
            if before.sensitivity == "confidential" and not allow_private:
                raise Withheld()
            relative = location(conn, root, before)
            stack.enter_context(journal.guard(conn, None, relative))
            original = _inspect(
                conn,
                root,
                relative,
                before,
            )
            ownership = _owned.set(_owned.get() | {(id(conn), before.id)})
            stack.callback(_owned.reset, ownership)
        change = Change(conn, root, stack, before, relative, original)
        yield change
        change.publish()


def retry(
    conn: psycopg.Connection[Any],
    root: Path,
    document_id: str,
    token: str,
    *,
    allow_private: bool,
) -> None:
    """A reviewed retry may complete this one claim. Never replay the original edit."""
    row = _current(conn, document_id)
    if not allow_private and row.sensitivity == "confidential":
        raise Withheld()
    relative = row.vault_path
    if not relative:
        raise MirrorError()
    with journal.guard(conn, document_id, relative, operation=token) as claim:
        if not claim or str(claim.document_id) != document_id:
            raise MirrorError()
        verified = _validate(root, conn, relative, claim)
        if not verified:
            raise MirrorError()
        if verified.sensitivity == "confidential" and not allow_private:
            raise Withheld()
        current = files.observe(root, relative)
        actual = _file_hash(current)
        if actual not in {claim.prior_hash, claim.target_hash}:
            raise MirrorError()
        payload = _render(conn, verified, current) if actual != claim.target_hash else None
        try:
            _finish(conn, root, relative, claim, current, payload)
        except (OSError, psycopg.Error):
            raise Pending() from None


@contextmanager
def importing(
    conn: psycopg.Connection[Any],
    root: Path,
    relative: str,
) -> Iterator[files.File]:
    """An imported mirror must be read under its guard, even on watcher startup."""
    with journal.guard(conn, None, relative), ExitStack() as stack:
        original = files.observe(root, relative)
        if not original:
            raise MirrorError()
        identity = original.fields.get("id")
        owner = conn.execute(
            "SELECT id::text FROM documents WHERE vault_path=%s",
            (relative,),
        ).fetchone()
        if owner and identity != owner[0]:
            raise MirrorError()
        if identity:
            try:
                document_id = str(UUID(str(identity)))
            except ValueError:
                raise MirrorError() from None
            stack.enter_context(journal.guard(conn, document_id))
            row = _fetch_document_for_export(conn, document_id)
            prior = journal.baseline(conn, document_id)
            if row:
                if row.kind != "ingested":
                    raise MirrorError()
                canonical = _build_frontmatter(row)
                if any(
                    original.fields.get(key) != canonical.get(key)
                    for key in ("kind", "source", "external_id")
                ):
                    raise MirrorError()
                if prior and prior.row_hash != files.projection(row):
                    raise MirrorError()
                if (
                    row.vault_path
                    and row.vault_path != relative
                    and files.observe(root, row.vault_path) is not None
                ):
                    raise MirrorError()
        yield original


def authored_identity(conn: psycopg.Connection[Any], document_id: str) -> None:
    """A moved or deleted mirror cannot enter through the authored import path."""
    row = _fetch_document_for_export(conn, document_id)
    if row and row.kind != "vault":
        raise MirrorError()
    if row is None:
        with journal.guard(conn, document_id):
            pass


def imported(
    conn: psycopg.Connection[Any],
    root: Path,
    relative: str,
    document_id: str,
    *,
    expected: str | None,
) -> None:
    row = _current(conn, document_id)
    current = files.observe(root, relative)
    if not current or current.fields.get("id") != document_id:
        raise MirrorError()
    if strip_fence(current.raw.decode().replace("\r\n", "\n").replace("\r", "\n")) != expected:
        raise MirrorError()
    if files.semantic({}, current.body) != files.semantic({}, row.content):
        raise MirrorError()
    journal.record(conn, document_id, current.baseline(relative, row))


@contextmanager
def transaction(
    conn: psycopg.Connection[Any],
    document_id: str | None,
    vault_root: Path | None,
    *,
    managed_only: bool = False,
    allow_private: bool = True,
) -> Iterator[Change | None]:
    """Coordinate a row writer without changing unrelated authored or row-only writes."""
    if document_id:
        row = conn.execute(
            "SELECT kind, vault_path FROM documents WHERE id=%s",
            (document_id,),
        ).fetchone()
        if not row or row[0] != "ingested" or (managed_only and not row[1]):
            vault_root = None
        elif vault_root is None and row[1] and (id(conn), document_id) not in _owned.get():
            # A caller cannot silently opt a managed record out of coordination.
            raise MirrorError()
    if vault_root is None:
        with conn.transaction():
            yield None
        return
    with (
        editing(
            conn,
            vault_root,
            document_id,
            allow_private=allow_private,
        ) as change,
        conn.transaction(),
    ):
        change.lock()
        yield change


def _exact_append(
    row: _DocumentForExport,
    file: files.File,
    relative: str,
    prior: journal.Baseline | None,
    append: Callable[[str], str],
) -> bool:
    """Recognize a repeated Connect action before the watcher imports it."""
    _, fence = extract_fence(file.body)
    original = replace_fence(row.content, fence) if fence else row.content
    if append(original) != file.body:
        return False
    candidate = replace(file, body=original)
    if prior:
        return candidate.baseline(relative, row) == prior
    # Without a baseline, require an exact canonical export including all fields.
    return candidate.fields == _build_frontmatter(row)


def _refuse_write(path: Path, text: str) -> None:
    raise MirrorError()


@contextmanager
def secondary(
    conn: psycopg.Connection[Any],
    vault_root: Path,
    relative: str,
    *,
    expected_id: str | None = None,
    expected_append: Callable[[str], str] | None = None,
    stripping: bool = False,
) -> Iterator[Callable[[Path, str], None]]:
    """Guard an intentional file-only edit. A subsequent sync may import it."""
    from ._atomic import atomic_write_text

    if Path(relative).parts[0] != "_ingested":
        owner = conn.execute(
            "SELECT id::text,kind FROM documents WHERE vault_path=%s",
            (relative,),
        ).fetchone()
        if (owner and owner[1] != "vault") or (
            expected_id and (not owner or owner[0] != expected_id)
        ):
            raise MirrorError()
        yield atomic_write_text
        return
    with journal.guard(conn, None, relative):
        file = files.observe(vault_root, relative)
        if not file:
            raise MirrorError()
        try:
            doc_id = str(UUID(str(file.fields.get("id"))))
        except ValueError:
            raise MirrorError() from None
        if expected_id and doc_id != expected_id:
            raise MirrorError()
        with journal.guard(conn, doc_id):
            row = _current(conn, doc_id)
            if row.vault_path != relative:
                raise MirrorError()
            prior = journal.baseline(conn, doc_id)
            if (
                expected_append
                and expected_id == doc_id
                and not row.draft
                and row.sensitivity == "normal"
                and _exact_append(row, file, relative, prior, expected_append)
            ):
                yield _refuse_write
                return
            if stripping and row.sensitivity == "confidential":
                if not file.equivalent(row) and not file.equivalent(
                    replace(row, sensitivity="normal")
                ):
                    raise MirrorError()
            else:
                _inspect(conn, vault_root, relative, row)
                if prior and prior.row_hash != files.projection(row):
                    raise MirrorError()

            def write(target: Path, text: str) -> None:
                if target.resolve() != vault_root.resolve() / relative:
                    raise MirrorError()
                if row != _current(conn, doc_id):
                    raise MirrorError()
                files.install(vault_root, relative, file, text.encode())

            yield write


def regenerate(
    conn: psycopg.Connection[Any],
    root: Path,
    document_id: str,
    *,
    force: bool,
) -> Path:
    """Standalone forced refresh still requires the expected prior generation."""
    with editing(conn, root, document_id) as change:
        if not change.before or not change.relative:
            raise MirrorError()
        target = root / change.relative
        if (
            not force
            and change.original
            and files.semantic(
                {},
                change.original.body,
            )
            == files.semantic({}, change.before.content)
        ):
            return target.resolve()
        with conn.transaction():
            change.lock()
            change.stage(document_id)
    return target.resolve()


def bulk(
    conn: psycopg.Connection[Any],
    root: Path,
    relative: str,
    row: _DocumentForExport,
    *,
    new_vault: bool,
) -> bool:
    """Only write a new export or refresh a proven old generation."""
    with journal.guard(conn, row.id, relative):
        if row != _current(conn, row.id):
            raise MirrorError()
        current = files.observe(root, relative)
        if (
            current
            and current.fields.get("id") == row.id
            and files.semantic(
                {},
                current.body,
            )
            == files.semantic({}, row.content)
        ):
            return False
        if not (new_vault and current is None):
            current = _inspect(conn, root, relative, row)
        payload = _render(conn, row, current)
        files.install(root, relative, current, payload)
        if row.vault_path == relative and not new_vault:
            observed = files.observe(root, relative)
            if not observed or observed.raw != payload:
                raise MirrorError()
            journal.record(conn, row.id, observed.baseline(relative, row))
        return True


def fill_summary(
    conn: psycopg.Connection[Any],
    root: Path,
    relative: str,
    document_id: str,
    summary: str,
) -> bool:
    """Backfill an absent generated field only on an otherwise identical mirror."""
    with journal.guard(conn, document_id, relative):
        row = _current(conn, document_id)
        original = files.observe(root, relative)
        if not original or row.vault_path != relative or row.summary != summary:
            raise MirrorError()
        if "summary" in original.fields:
            if original.fields["summary"] == summary:
                return False
            raise MirrorError()
        payload = _render(conn, row, original)
        expected = files.File(
            b"", original.info, dict(original.fields, summary=summary), original.body
        )
        if not expected.equivalent(row):
            raise MirrorError()
        prior = journal.baseline(conn, document_id)
        if prior and (
            prior.path_hash != path_key(relative)
            or prior.file_hash not in {expected.fingerprint, original.fingerprint}
        ):
            raise MirrorError()
        files.install(root, relative, original, payload)
        visible = files.observe(root, relative)
        if not visible or visible.raw != payload:
            raise MirrorError()
        journal.record(conn, row.id, visible.baseline(relative, row))
        return True
