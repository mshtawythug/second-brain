"""Versions of only the three editable note fields, independent of body bytes."""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING, Any

from ..tags import normalize_tags
from ..vault.sync import _coerce_tag_list
from .errors import UiBadRequest, UiConflict

if TYPE_CHECKING:
    from .schemas import NotePatch


def from_file(fields: dict[str, Any]) -> dict[str, Any]:
    """Use the same defaults as vault.sync for unsynchronized frontmatter."""
    title = fields.get("title")
    if not isinstance(title, str) or not title.strip():
        raise UiConflict("The note title cannot be verified.", code="stale_write")
    kind = fields.get("content_type")
    return {
        "title": title,
        "tags": normalize_tags(_coerce_tag_list(fields.get("tags"))),
        "content_type": kind if isinstance(kind, str) else "note",
    }


def version(document_id: str, tier: str, *, title: str, tags: list[str], content_type: str) -> str:
    value = ["note-metadata-v1", document_id, tier, title, normalize_tags(tags), content_type]
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def require(patch: NotePatch, current: str) -> None:
    """Run only after authorization, and again against the protected write snapshot."""
    if patch.title is None and patch.tags is None and patch.content_type is None:
        return
    token = patch.metadata_hash
    if token is None:
        raise UiBadRequest("Review the latest note metadata.", code="missing_metadata_hash")
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token):
        raise UiBadRequest("Invalid metadata version.", code="invalid_metadata_hash")
    if token != current:
        raise UiConflict("The note metadata changed. Review the latest note.", code="stale_write")
    if patch.title == "":
        raise UiBadRequest("Title must not be empty.", code="invalid_title")
