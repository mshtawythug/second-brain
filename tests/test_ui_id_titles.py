"""U2-17: no internal id in a tooltip, as a static guard over every shipped script.

Hovering a ledger or discovery row used to show the document UUID, from
``row.title = result.id`` (results.js) and ``row.title = doc.id`` (discovery.js).
The id stays reachable through Copy path and the URL; it is never UI text.

The guard fails on any ``.title =`` assignment or ``setAttribute("title", …)``
whose right-hand side ends in ``.id`` / ``?.id`` / ``["id"]`` or names an id
variable (``id``, ``docId``, ``note_id``), across ``static/`` (vendor excluded:
it draws no UI). It is proven to fire on synthetic samples.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from brain.ui.app import static_dir

pytestmark = pytest.mark.nodb

STATIC = Path(str(static_dir()))

_TITLE_ASSIGN = re.compile(r"\.title\s*=(?!=)\s*(?P<rhs>[^;\n]+)")
_TITLE_SET = re.compile(
    r"""setAttribute\(\s*["']title["']\s*,\s*(?P<rhs>[^)\n]+)\)"""
)
_ID_VALUED = re.compile(
    r"""(?:\??\.id|\[\s*["']id["']\s*\]|\b(?:id|[A-Za-z_$][\w$]*(?:Id|_id|ID)))\s*\)?\s*$"""
)


def id_valued_titles(source: str) -> list[str]:
    """Every title assignment in ``source`` whose value is an id."""
    hits: list[str] = []
    for pattern in (_TITLE_ASSIGN, _TITLE_SET):
        for match in pattern.finditer(source):
            if _ID_VALUED.search(match.group("rhs").strip()):
                hits.append(match.group(0).strip())
    return hits


def _scripts() -> list[Path]:
    return [path for path in sorted(STATIC.rglob("*.js")) if "vendor" not in path.parts]


def test_no_script_puts_an_id_in_a_title() -> None:
    scripts = _scripts()
    assert any(path.name == "results.js" for path in scripts), "the scan lost js/"
    hits = {
        str(path.relative_to(STATIC)): found
        for path in scripts
        if (found := id_valued_titles(path.read_text(encoding="utf-8")))
    }
    assert not hits, f"an internal id is shown as a tooltip (U2-17): {hits}"


@pytest.mark.parametrize("sample", [
    "row.title = result.id;",
    "row.title = doc.id",
    "row.title=note?.id;",
    'row.title = doc["id"];',
    "item.title = id;",
    "item.title = noteId;",
    "item.title = note_id;",
    'row.setAttribute("title", result.id);',
    "row.setAttribute('title', docId)",
])
def test_the_guard_fires_on_an_id_valued_title(sample: str) -> None:
    assert id_valued_titles(sample), sample


@pytest.mark.parametrize("sample", [
    "row.title = doc.title;",
    "row.title = full;",
    'row.setAttribute("title", node.title);',
    "if (doc.title === other.id) {}",
    "row.title = `${doc.vault_path}`;",
    "row.title = valid;",
])
def test_the_guard_passes_a_title_that_is_not_an_id(sample: str) -> None:
    assert id_valued_titles(sample) == [], sample
