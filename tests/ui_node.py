"""Run a node harness that imports shipped front-end modules by their ``/static/`` URLs.

The browser resolves ``import ... from "/static/js/dates.js"`` against the page's
origin; node has no origin. A resolve hook maps every ``/static/`` specifier onto
the package's static directory, so a harness imports the SHIPPED files (no copy,
no rewrite) exactly as the browser names them. Same technique as the runtime
fixture in ``tests/test_ui_vendor.py``; shared here by the PR-M node tests
(``test_ui_icons.py``, ``test_ui_dates.py``, ``test_ui_display_name.py``).

Harnesses print ``ok`` on success and exit non-zero with the failures on stderr.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from brain.ui.app import static_dir

#: Seconds before a hung harness is killed; every harness here finishes in well under one.
NODE_TIMEOUT_S = 60

_HOOKS = """
const ROOT = %s;
export async function resolve(specifier, context, nextResolve) {
  if (specifier.startsWith("/static/")) {
    return { url: new URL(specifier.slice("/static/".length), ROOT).href,
             format: "module", shortCircuit: true };
  }
  return nextResolve(specifier, context);
}
"""
_REGISTER = """
import { register } from "node:module";
register(%s);
"""

#: Prepended to every harness: a failure list and an equality check by JSON value.
PRELUDE = """
const failures = [];
function eq(actual, expected, what) {
  const a = JSON.stringify(actual), b = JSON.stringify(expected);
  if (a !== b) failures.push(`${what}: expected ${b}, got ${a}`);
}
function finish() {
  if (failures.length) { console.error(failures.join("\\n")); process.exit(1); }
  console.log("ok");
}
"""


def node_binary() -> str:
    """The ``node`` executable, or skip: these tests execute shipped JavaScript."""
    node = shutil.which("node")
    if node is None:  # pragma: no cover — environment-dependent
        pytest.skip("node is required to execute the shipped front-end modules")
    return node


def run_harness(tmp_path: Path, harness: str) -> subprocess.CompletedProcess[str]:
    """Run ``PRELUDE + harness`` under node with ``/static/`` mapped to the package."""
    root = Path(str(static_dir())).as_uri() + "/"
    hooks = tmp_path / "hooks.mjs"
    hooks.write_text(_HOOKS % json.dumps(root), encoding="utf-8")
    register = tmp_path / "register.mjs"
    register.write_text(_REGISTER % json.dumps(hooks.as_uri()), encoding="utf-8")
    script = tmp_path / "harness.mjs"
    script.write_text(PRELUDE + harness, encoding="utf-8")
    return subprocess.run(
        [node_binary(), "--import", register.as_uri(), str(script)],
        capture_output=True, text=True, check=False, timeout=NODE_TIMEOUT_S,
    )
