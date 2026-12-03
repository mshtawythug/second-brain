"""The one format for a vault note's ``created`` / ``updated`` frontmatter fields."""
from __future__ import annotations

from datetime import UTC, datetime


def frontmatter_timestamp(now: datetime | None = None) -> str:
    """UTC, seconds precision, explicit offset: '2026-11-17T05:04:44+00:00'.

    Every writer of a ``created`` or ``updated`` field calls this (UI-06), so a
    note created and later moved, renamed or retagged carries one format. A
    naive ``now`` is taken as local time; ``None`` means the current time.
    """
    moment = datetime.now(UTC) if now is None else now.astimezone(UTC)
    return moment.isoformat(timespec="seconds")
