"""What ``GET /api/search`` may not ship (U2-24): shared by the route and stage tests.

Phase timings and exception class names are developer aids. The CLI's ``--json
--meta`` envelope and MCP ``brain_search`` keep them; the UI route drops them.
The key names below occur in master's response builder only inside
``timing_ms``, so an exact key match at any depth is a fair test: ``facets``,
``embed_cached`` and ``total_documents`` are other keys and are left alone.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

#: Keys that must not appear anywhere in the UI search payload.
TIMING_KEYS = frozenset(
    {"timing_ms", "embed", "sql", "total", "rerank", "engagement", "doc_leg"}
)


def keys_at_any_depth(value: Any) -> Iterator[str]:
    """Every dict key in ``value``, recursively through dicts and lists."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from keys_at_any_depth(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys_at_any_depth(item)


def timing_keys_in(payload: Any) -> set[str]:
    """The forbidden timing keys present in ``payload``, at any depth."""
    return set(keys_at_any_depth(payload)) & TIMING_KEYS
