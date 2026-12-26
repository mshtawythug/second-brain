"""The Workbench at owner scale (U2-02 §2.5-§2.7, the GS-00 follow-up), executed.

The Workbench takes Global's GS-00 settings:

- a 24 px radius ceiling and 1.3x hub labels;
- a label budget of the top-k hubs, truncated at 20 graphemes;
- density-scaled alpha on derived links.

A lens still says what it is about. Its selection (or, with no lens, the open note)
and the notes it lights keep their full titles above the budget. The edges it lights
(``edgeLook``'s "lens" state) are drawn at the style's full alpha, never thinned by
density. Run under node like ``tests/test_ui_graph_model.py``; every id and title is
synthetic.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_ui_graph_model import GRAPH_MODEL

pytestmark = pytest.mark.nodb

HARNESS = r"""
import * as M from "./graph_model.mjs";

const failures = [];
function eq(actual, expected, what) {
  const a = JSON.stringify(actual), b = JSON.stringify(expected);
  if (a !== b) failures.push(`${what}: expected ${b}, got ${a}`);
}
function ok(cond, what) { if (!cond) failures.push(what); }
function near(a, b, what, tol = 1e-4) {
  if (!(Math.abs(a - b) <= tol)) failures.push(`${what}: expected ${b}, got ${a}`);
}
const W = M.VIEW_CONFIGS.workbench, G = M.VIEW_CONFIGS.global;

/* ---- the config: Global's GS-00 values, the Workbench's own data rule ---- */
eq([W.radiusCeil * W.radiusMult, W.hubLabelMult, W.labelMax, W.hubBudget, W.densityAlpha],
   [24, 1.3, 20, true, "derived"], "Workbench: 24 px ceiling, 1.3x hubs, budget, derived alpha");
eq([W.radiusCeil, W.hubLabelMult, W.labelMax, W.hubBudget, W.densityAlpha],
   [G.radiusCeil, G.hubLabelMult, G.labelMax, G.hubBudget, G.densityAlpha],
   "the same scale settings as Global");
eq([W.derivedDefault, Boolean(W.derivedSwitch), W.hideUnconnected], ["all", false, false],
   "it still reads every derived link, has no switch and keeps orphans (diagnostics)");
eq(M.radius(10_000, W), 24, "no disc over 24 px whatever the degree");

/* ---- labels: the budget at rest, full titles for what a lens is about ---- */
const id = (n) => `bbbbbbbb-0000-4000-8000-${String(n).padStart(12, "0")}`;
const long = "A considerably longer synthetic meeting title that runs past twenty";
const nodes = Array.from({ length: 40 }, (_, i) => ({ id: id(i), title: `${long} ${i}`,
  tier: "vault", source: null, content_type: "note", folder: "x", tags: [], date: null,
  distance: null }));
const positions = new Map(nodes.map((n, i) => [n.id,
  { x: (i % 5) * 280 + 80, y: Math.floor(i / 5) * 110 + 30, r: 6 }]));
const degree = new Map(nodes.map((n, i) => [n.id, 80 - i]));
const measure = (text, size) => [...text].length * size * 0.55;
const base = { config: W, degree, k: 0.25, hoveredId: null, rootId: null, measure, nodes,
  positions, depth1: new Set(), width: 1440, height: 900, inkFor: () => null };
const short = (l) => [...l.text].length <= 20;

const rest = M.labelPlan(base);
ok(rest.length > 0 && rest.length <= M.hubBudget(1440, 900),
   `at rest: the budget (${rest.length})`);
ok(rest.every((l) => l.hub && short(l)), "at rest: budgeted hubs only, each cut at 20");

const rooted = M.labelPlan({ ...base, rootId: id(39) });
eq(rooted.find((l) => l.id === id(39)).text, `${long} 39`, "no lens: the open note in full");

/* A lens on note 33 lights notes 22, 27 and 36 (none a budgeted hub; one per row,
   so their full titles never collide). */
const lensLit = new Set([id(22), id(27), id(33), id(36)]);
const lensed = M.labelPlan({ ...base, rootId: id(39), lensLit, lensRing: id(33) });
for (const n of [22, 27, 33, 36]) {
  const l = lensed.find((x) => x.id === id(n));
  ok(l && l.text === `${long} ${n}` && l.alpha === 1,
     `lens: note ${n} is named in full at full opacity, above the budget`);
}
const root = lensed.find((l) => l.id === id(39));
ok(!root || (short(root) && root.alpha < 1), "lens: the open note follows the lens");
const dimHubs = lensed.filter((l) => !lensLit.has(l.id));
ok(dimHubs.length > 0 && dimHubs.every((l) => short(l) && l.alpha < 1),
   "lens: the hubs it dims stay cut and faded");
const hovered = M.labelPlan({ ...base, lensLit, lensRing: id(33), hoveredId: id(20) });
eq(hovered.find((l) => l.id === id(20)).text, `${long} 20`, "hover still names in full");

/* ---- edges: what a lens lights is never thinned ---- */
const derived = { kind: "derived" }, wiki = { kind: "wiki" };
const drawn = 10_017;
const thinned = M.edgeStyle(derived, W, drawn).alpha;
ok(thinned < 0.4, "a dense Workbench thins its derived links");
near(M.edgeLook(derived, W, drawn, "lens").alpha, 0.4, "a lens-lit derived link: full 0.4");
near(M.edgeLook(wiki, W, drawn, "lens").alpha, W.wikiAlpha, "a lens-lit written link: full");
near(M.edgeLook(derived, W, drawn, "on").alpha, thinned, "at rest: density-scaled");
near(M.edgeLook(derived, W, drawn, "dim").alpha, thinned * 0.2, "dimmed: density x fade");
near(M.edgeLook(wiki, W, drawn, "dim").alpha, W.wikiAlpha * 0.2, "a dimmed written link: fade");
const active = M.edgeLook(derived, W, drawn, "active");
eq([active.token, active.alpha, active.width], ["--accent", 1, 0.75],
   "the hovered node's links: accent, full, 1.5x width");
eq(M.edgeLook(derived, W, drawn, "lens").dash, [4, 3], "a lit derived link stays dashed");

if (failures.length) { console.log(failures.join("\n")); process.exit(1); }
console.log("ok");
"""


def test_the_workbench_scale_model_rules(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    shutil.copy(GRAPH_MODEL, tmp_path / "graph_model.mjs")
    (tmp_path / "harness.mjs").write_text(HARNESS, encoding="utf-8")

    result = subprocess.run(
        [node, str(tmp_path / "harness.mjs")],
        capture_output=True, text=True, timeout=60, check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "ok"
