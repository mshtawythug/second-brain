"""The browser's view of a text-only retrieval: a mode and a content-free code (U2-24).

The CLI and MCP keep :func:`brain.search_fallback.fallback_json`'s four keys. The
UI routes (``/api/search`` and the Agent's ask result) ship only these two, so no
exception class name (``fallback_reason``) or sentence quoting one
(``fallback_note``) reaches the browser; ``static/js`` words the code.
"""
from __future__ import annotations

from typing import Any

from ..search_fallback import FALLBACK_MODE, SearchFallback

#: The ``fallback_code`` values, from ``SearchFallback.transient``.
FALLBACK_TRANSIENT = "transient"
FALLBACK_PERMANENT = "permanent"

#: The CLI-only keys a UI payload must not carry.
CLI_ONLY_FALLBACK_KEYS = ("fallback_reason", "fallback_transient", "fallback_note")


def ui_fallback(fallback: SearchFallback | None) -> dict[str, Any]:
    """``fallback`` as the two always-present, nullable keys the browser reads."""
    if fallback is None:
        return {"fallback": None, "fallback_code": None}
    return {
        "fallback": FALLBACK_MODE,
        "fallback_code": FALLBACK_TRANSIENT if fallback.transient else FALLBACK_PERMANENT,
    }
