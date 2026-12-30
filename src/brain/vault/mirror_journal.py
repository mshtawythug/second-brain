"""Bounded coordination of ingested mirrors. Never persist paths or body text."""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg

from ..errors import BrainError


class MirrorError(BrainError):
    code = "mirror_conflict"
    status = 409
    message = "The mirror changed or is unavailable. Review both copies before editing."

    def __init__(self) -> None:
        super().__init__(self.message)


class MirrorScannerError(MirrorError):
    """The YAML scanner rejected a file. Never retain the parser diagnostics."""


class Pending(MirrorError):
    code = "mirror_pending"
    message = "The database change committed. The mirror still needs verification."


class ProtectionPending(Pending):
    message = (
        "Database tier saved. Stop publishing until the mirror and links are reconciled."
    )


class Unavailable(MirrorError):
    code = "mirror_unavailable"
    status = 503
    message = "Mirror coordination is unavailable. Check the schema and database permissions."


class Withheld(MirrorError):
    code = "body_withheld"
    status = 403
    message = "This document is withheld."


def mirror_report(class_name: str) -> str:
    """Map a class name to fixed public copy without consulting instance fields."""
    known = (Pending, ProtectionPending, Unavailable, Withheld)
    kind = next((cls for cls in known if cls.__name__ == class_name), MirrorError)
    return f"{kind.code}: {kind.message}"


@dataclass(frozen=True)
class Claim:
    operation_id: UUID
    document_id: UUID
    previous_id: UUID | None
    path_hash: str
    prior_hash: str | None
    target_hash: str | None
    row_hash: str


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def path_key(relative: str) -> str:
    return digest(unicodedata.normalize("NFC", relative).casefold().encode())


_EXPECTED = {
    ("mirror_publications", "operation_id", "uuid", True, True, True),
    ("mirror_publications", "document_id", "uuid", True, False, True),
    ("mirror_publications", "previous_id", "uuid", False, False, True),
    ("mirror_publications", "path_hash", "text", True, False, True),
    ("mirror_publications", "prior_hash", "text", False, False, False),
    ("mirror_publications", "target_hash", "text", False, False, False),
    ("mirror_publications", "row_hash", "text", True, False, False),
    ("mirror_publications", "protocol", "smallint", True, False, False),
    ("mirror_baselines", "document_id", "uuid", True, True, True),
    ("mirror_baselines", "path_hash", "text", True, False, False),
    ("mirror_baselines", "row_hash", "text", True, False, False),
    ("mirror_baselines", "file_hash", "text", True, False, False),
}


def available(conn: psycopg.Connection[Any]) -> None:
    """Require supported schema and DML privileges before modifying managed data."""
    try:
        with conn.transaction():
            row = conn.execute(
                """
                SELECT obj_description('mirror_publications'::regclass, 'pg_class'),
                       obj_description('mirror_baselines'::regclass, 'pg_class'),
                       NOT EXISTS (
                           SELECT FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p
                           WHERE NOT has_table_privilege('mirror_publications', p)
                              OR NOT has_table_privilege('mirror_baselines', p)
                       )
                """
            ).fetchone()
            if row != ("brain mirror publications v1", "brain mirror baselines v1", True):
                raise Unavailable()
            shape = conn.execute(
                """
                SELECT c.relname, a.attname, a.atttypid::regtype::text, a.attnotnull,
                       COALESCE(bool_or(i.indisprimary), false), count(i.indexrelid) > 0
                FROM pg_attribute a
                JOIN pg_class c ON c.oid=a.attrelid
                LEFT JOIN pg_index i ON i.indrelid=c.oid AND i.indkey[0]=a.attnum
                    AND i.indnkeyatts=1 AND i.indisunique AND i.indisvalid AND i.indimmediate
                    AND i.indpred IS NULL
                WHERE c.oid IN ('mirror_publications'::regclass, 'mirror_baselines'::regclass)
                    AND a.attnum>0 AND NOT a.attisdropped AND NOT c.relrowsecurity
                GROUP BY c.relname,a.attname,a.atttypid,a.attnotnull
                """
            ).fetchall()
            if set(shape) != _EXPECTED:
                raise Unavailable()
    except psycopg.Error:
        raise Unavailable() from None


def pending(
    conn: psycopg.Connection[Any],
    document_id: str | None,
    relative: str | None = None,
) -> Claim | None:
    rows = conn.execute(
        "SELECT operation_id,document_id,previous_id,path_hash,prior_hash,target_hash,row_hash,"
        "protocol FROM mirror_publications "
        "WHERE document_id=%s OR previous_id=%s OR path_hash=%s LIMIT 2",
        (document_id, document_id, path_key(relative) if relative else None),
    ).fetchall()
    if len(rows) > 1 or (rows and rows[0][-1] != 1):
        raise MirrorError()
    return Claim(*rows[0][:-1]) if rows else None


def token(conn: psycopg.Connection[Any], document_id: str) -> str | None:
    """A capability failure must not turn otherwise safe reads into errors."""
    try:
        with conn.transaction():
            available(conn)
            claim = pending(conn, document_id)
    except (psycopg.Error, MirrorError):
        return None
    if claim and str(claim.document_id) == document_id and claim.target_hash:
        return claim.operation_id.hex
    return None


@contextmanager
def guard(
    conn: psycopg.Connection[Any],
    document_id: str | None,
    relative: str | None = None,
    *,
    operation: str | None = None,
    protecting: bool = False,
) -> Iterator[Claim | None]:
    """Non-blocking session locks span commit and acknowledgement on autocommit connections.

    Inside an enclosing transaction use transaction-scoped locks to avoid leaked
    sessions on rollback. Such callers must defer publication to the commit owner.
    """
    available(conn)
    keys = []
    if document_id:
        keys.append("brain:mirror:doc:" + document_id)
    if relative:
        keys.append("brain:mirror:path:" + path_key(relative))
    release: list[str] = []
    idle = conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
    try:
        for key in sorted(keys):
            row = conn.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s,0))"
                if idle
                else "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                (key,),
            ).fetchone()
            if not row or not row[0]:
                raise MirrorError()
            if idle:
                release.append(key)
        claim = pending(conn, document_id, relative)
        if not protecting and (claim.operation_id.hex if claim else None) != operation:
            raise MirrorError()
        yield claim
    finally:
        for key in reversed(release):
            conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s,0))", (key,))


@dataclass(frozen=True)
class Baseline:
    path_hash: str
    file_hash: str
    row_hash: str


def baseline(conn: psycopg.Connection[Any], document_id: str) -> Baseline | None:
    row = conn.execute(
        "SELECT path_hash,file_hash,row_hash FROM mirror_baselines WHERE document_id=%s",
        (document_id,),
    ).fetchone()
    return Baseline(*row) if row else None


def record(conn: psycopg.Connection[Any], document_id: str, value: Baseline) -> None:
    conn.execute(
        "INSERT INTO mirror_baselines(document_id,path_hash,file_hash,row_hash) "
        "VALUES (%s,%s,%s,%s) ON CONFLICT(document_id) DO UPDATE SET "
        "path_hash=excluded.path_hash,file_hash=excluded.file_hash,row_hash=excluded.row_hash",
        (document_id, value.path_hash, value.file_hash, value.row_hash),
    )


def reserve(conn: psycopg.Connection[Any], claim: Claim) -> None:
    try:
        conn.execute(
            "INSERT INTO mirror_publications(operation_id,document_id,previous_id,path_hash,"
            "prior_hash,target_hash,row_hash) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (
                claim.operation_id,
                claim.document_id,
                claim.previous_id,
                claim.path_hash,
                claim.prior_hash,
                claim.target_hash,
                claim.row_hash,
            ),
        )
    except psycopg.errors.UniqueViolation:
        raise MirrorError() from None


def acknowledge(conn: psycopg.Connection[Any], claim: Claim, value: Baseline | None) -> None:
    with conn.transaction():
        retired = conn.execute(
            "DELETE FROM mirror_publications WHERE operation_id=%s AND document_id=%s "
            "AND path_hash=%s AND row_hash=%s AND target_hash IS NOT DISTINCT FROM %s "
            "AND prior_hash IS NOT DISTINCT FROM %s AND previous_id IS NOT DISTINCT FROM %s "
            "AND protocol=1 RETURNING document_id",
            (
                claim.operation_id,
                claim.document_id,
                claim.path_hash,
                claim.row_hash,
                claim.target_hash,
                claim.prior_hash,
                claim.previous_id,
            ),
        ).fetchone()
        if not retired:
            raise Pending()
        if value is not None:
            record(conn, str(claim.document_id), value)
        if claim.previous_id or value is None:
            conn.execute(
                "DELETE FROM mirror_baselines WHERE document_id=%s",
                (claim.previous_id or claim.document_id,),
            )
