"""Stage the graph's pure ES modules for node: each copied as ``.mjs`` beside a harness.

The browser resolves their ``/static/<name>.js`` specifiers (the CSP rule); node gets
the sibling ``.mjs`` copies instead, so no ``package.json`` ``type`` is involved.
"""

from __future__ import annotations

import re
from pathlib import Path

from brain.ui.app import static_dir

#: Every pure graph module a node harness may import, in no particular order.
MODULES = (
    "graph_labels", "graph_edges", "graph_model", "graph_detail",
    "overview_model", "workbench_model", "graph_expand",
)
_SPECIFIER = re.compile(r'from "/static/([\w-]+)\.js"')


def stage_graph_modules(tmp_path: Path) -> None:
    """Write ``<name>.mjs`` for every module into ``tmp_path``, specifiers rewritten."""
    static = Path(str(static_dir()))
    for name in MODULES:
        source = (static / f"{name}.js").read_text(encoding="utf-8")
        unknown = set(_SPECIFIER.findall(source)) - set(MODULES)
        assert not unknown, f"{name}.js imports {sorted(unknown)}: add them to MODULES"
        for other in MODULES:
            source = source.replace(f'"/static/{other}.js"', f'"./{other}.mjs"')
        (tmp_path / f"{name}.mjs").write_text(source, encoding="utf-8")
