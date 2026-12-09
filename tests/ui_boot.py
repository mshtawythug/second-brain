"""Wait until the real ``index.html``'s ``boot()`` has finished, not just loaded (PR-G).

``networkidle`` and static markup such as ``#inspector`` say nothing about
``boot()``. The tabs are wired synchronously when ``main.js`` evaluates, before
the ``load`` event ``goto()`` waits for, so the wait is not what makes a click
work. A page whose module fetch was reset never runs ``main.js`` at all (the
tabs suite then saw the Ingest tab still showing ``tab-notes``); this wait turns
that dead boot into a clear boot timeout instead of a misleading assertion.
``boot()`` ends with ``await Promise.all([loadTree(),
loadFacets()])``, then reopens the URL's note. Both have drawn when the tree rail
has a child (a ``treeitem`` or its empty hint; the markup ships it empty) and the
source filter holds more than its placeholder option. They draw in a later task
than their dispatches, so once both show, ``boot()`` has finished.

The caller's ``/api/facets`` stub must therefore carry at least one source bucket,
or the filter never grows and the wait times out.

Used by ``tests/ui_draft_harness.py`` and ``tests/test_ui_browser_tabs.py``.
"""

from typing import Any

#: Bounds a boot that is slow, not one that is broken: a boot that never finishes
#: still fails, only later.
BOOT_TIMEOUT_MS = 30_000

_BOOTED = (
    "() => document.getElementById('tree').childElementCount > 0"
    " && document.getElementById('f-source').options.length > 1"
)


def wait_for_boot(page: Any) -> None:
    """Return once ``boot()`` has drawn the tree and the facets; see the module docstring."""
    page.wait_for_function(_BOOTED, timeout=BOOT_TIMEOUT_MS)
