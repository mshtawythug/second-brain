"""GS-00 rules in ``static/graph_model.js``, executed by node.

The Graph tab stopgap: the hub label budget and truncation, density-scaled edge
alpha, Plain's Tags policy (Off · Small · All) and orphan hiding, and the new
``derived_mode`` / ``hidden_derived`` payload fields. Run the way
``tests/test_ui_graph_model.py`` runs the model: the source copied to a tmp
``.mjs`` beside a harness. All ids, titles and tags are synthetic.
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
const C = M.VIEW_CONFIGS;
const id = (n) => `aaaaaaaa-0000-4000-8000-${String(n).padStart(12, "0")}`;
const node = (n, extra = {}) => ({ id: id(n), title: `Synthetic note ${n}`, tier: "vault",
  source: null, content_type: "note", folder: "x", tags: [], date: null, distance: null,
  ...extra });

/* ---- configs: the GS-00 rulings ---- */
eq([C.global.radiusCeil * C.global.radiusMult, C.global.hubLabelMult], [24, 1.3],
   "Global: 24 px radius ceiling, 1.3x hub labels");
eq([C.global.hubBudget, C.plain.hubBudget, Boolean(C.local.hubBudget), Boolean(C.rail.hubBudget),
    Boolean(C.workbench.hubBudget)], [true, true, false, false, false],
   "the label budget is Global's and Plain's (the Workbench keeps its own: a follow-up)");
eq([C.global.densityAlpha, C.plain.densityAlpha, C.local.densityAlpha || null],
   ["derived", "all", null],
   "density alpha: Global derived only, Plain every edge");
eq([C.global.derivedSwitch, C.plain.derivedSwitch, Boolean(C.local.derivedSwitch)],
   [true, true, false],
   "the All derived links switch is in both whole-corpus toolbars");
eq([C.plain.hideUnconnected, C.plain.tagsDefault], [true, "off"], "Plain: orphans and tags off");
eq([C.workbench.derivedDefault, C.global.derivedDefault, C.plain.derivedDefault,
    Boolean(C.workbench.derivedSwitch)], ["all", undefined, undefined, false],
   "the Workbench always reads every derived link and needs no switch");

/* ---- hub budget: k = clamp(floor(area / 90,000), 6, 16) ---- */
eq([M.hubBudget(0, 0), M.hubBudget(375, 667), M.hubBudget(1440, 900), M.hubBudget(2560, 1440)],
   [6, 6, 14, 16], "budget by canvas area");
const many = new Map(Array.from({ length: 40 }, (_, i) => [id(i), 40 - i]));
const hubs = M.budgetHubs(many, C.global, 1440, 900);
eq([...hubs].sort(), Array.from({ length: 14 }, (_, i) => id(i)).sort(),
   "the top 14 by degree, at or above Global's threshold");
eq(M.budgetHubs(new Map([[id(1), 11], [id(2), 50]]), C.global, 1440, 900).size, 1,
   "Global keeps its 12-degree floor");
eq(M.budgetHubs(new Map([[id(1), 1], [id(2), 0]]), C.plain, 1440, 900).size, 1,
   "Plain has no threshold: degree >= 1");
eq([...M.budgetHubs(new Map([[id(2), 20], [id(1), 20], [id(3), 20]]), C.global, 0, 0)],
   [id(1), id(2), id(3)], "ties break by id");

/* ---- labelPlan under the budget ---- */
const long = "A considerably longer synthetic meeting title that runs past twenty";
const nodes = Array.from({ length: 30 }, (_, i) => node(i, { title: `${long} ${i}` }));
const positions = new Map(nodes.map((n, i) => [n.id,
  { x: (i % 6) * 240 + 60, y: Math.floor(i / 6) * 160 + 40, r: 6 }]));
const degree = new Map(nodes.map((n, i) => [n.id, 60 - i]));
const measure = (text, size) => [...text].length * size * 0.55;
const base = { config: C.global, degree, k: 0.15, hoveredId: null, rootId: null, measure, nodes,
  positions, depth1: new Set(), width: 1440, height: 900, inkFor: () => null };
const rest = M.labelPlan(base);
ok(rest.length > 0 && rest.length <= 14,
   `Global at rest labels at most its budget (${rest.length})`);
ok(rest.every((l) => l.hub && [...l.text].length <= 20),
   "every resting label is a hub, <= 20 graphemes");
ok(rest.every((l) => l.alpha === 0.7), "zoomed out, hub labels sit at the 0.7 floor");
near(rest[0].size, 12 * 1.3, "hub labels at 1.3x");
/* Audit gap 1 / design MINOR-1: at a fit-like zoom M1's resting floor would draw the
   other 16 labels at ~0.21; the budget keeps them off until the zoom opacity is 0.45. */
const fitLike = M.labelPlan({ ...base, k: 0.3 });
ok(fitLike.length > 0 && fitLike.every((l) => l.hub),
   `at k 0.3 only hubs are labelled (${fitLike.filter((l) => !l.hub).length} others)`);
eq(M.BUDGET_REST_MIN_OPACITY, 0.45, "the zoom-opacity threshold");
const justBelow = (0.449 * 3.75 + 1) / 6, justAbove = (0.451 * 3.75 + 1) / 6;
ok(M.labelPlan({ ...base, k: justBelow }).every((l) => l.hub), "below 0.45: hubs only");
ok(M.labelPlan({ ...base, k: justAbove }).some((l) => !l.hub && l.alpha >= 0.45),
   "from 0.45 the others follow the fade, already at about 3:1 in Global");
const close = M.labelPlan({ ...base, k: 4 });
ok(close.filter((l) => l.hub).every((l) => l.alpha === 1),
   "zoomed in, hubs follow the fade up to 1");
ok(close.some((l) => !l.hub && l.alpha >= 0.45), "zoomed in, the other labels come back");
/* Code review L2: a budgeted hub that neighbours the hovered node is lit like the rest. */
const litHub = M.labelPlan({ ...base, hoveredId: id(29),
  neighbours: new Map([[id(29), new Set([id(0), id(24)])]]) });
const litAlpha = (i) => (litHub.find((l) => l.id === id(i)) || { alpha: null }).alpha;
eq([litAlpha(0), litAlpha(24)], [1, 1], "the hovered node's neighbours, hub or not, at 1");
const hovered = M.labelPlan({ ...base, hoveredId: id(29) });
eq(hovered.find((l) => l.id === id(29)).text, `${long} 29`,
   "the hovered node shows its full title");
const rooted = M.labelPlan({ ...base, rootId: id(28) });
eq(rooted.find((l) => l.id === id(28)).text, `${long} 28`, "the root shows its full title");
const focused = M.labelPlan({ ...base, focusedId: id(27) });
eq(focused.find((l) => l.id === id(27)).text, `${long} 27`,
   "the focused node shows its full title");
const plain = M.labelPlan({ ...base, config: C.plain, k: 1 });
ok(plain.length > 0 && plain.length <= 14, `Plain labels its hubs at fit (${plain.length})`);
for (const plan of [rest, fitLike, close, plain]) {
  for (let i = 0; i < plan.length; i++) for (let j = i + 1; j < plan.length; j++) {
    const a = plan[i], b = plan[j];
    ok(a.x1 <= b.x0 || b.x1 <= a.x0 || a.y1 <= b.y0 || b.y1 <= a.y0, "no two labels overlap");
  }
}
const local = M.labelPlan({ ...base, config: C.local, degree: new Map([[id(0), 99]]), k: 4,
  nodes: [nodes[0]] });
eq(local[0].text, `${long} 0`, "Local is unchanged: a hub keeps its full title");

/* ---- density alpha: base x clamp(sqrt(1,500 / drawn), 0.08 / base, 1) ---- */
near(M.densityFactor(500, 1), 1, "at or under 1,500 edges nothing changes");
eq([M.densityFactor(0, 1), M.densityFactor(NaN, 1), M.densityFactor(9000, 0),
    M.densityFactor(undefined, 0.4)], [1, 1, 1, 1],
   "no edges, a bad count or a zero base: no scaling (and no division by zero)");
near(M.densityFactor(2970, 1), Math.sqrt(1500 / 2970), "2,970 edges");
near(M.densityFactor(21862, 1), Math.sqrt(1500 / 21862), "21,862 edges");
const wiki = { kind: "wiki" }, derived = { kind: "derived" };
near(M.edgeStyle(wiki, C.plain, 2970).alpha, 0.7107, "Plain at 2,970: ~0.71");
near(M.edgeStyle(wiki, C.plain, 21862).alpha, 0.2619, "Plain at 21,862: ~0.26");
near(M.edgeStyle(derived, C.global, 2970).alpha, 0.2843, "Global derived at 2,970: ~0.28");
near(M.edgeStyle(wiki, C.global, 21862).alpha, 0.25, "Global's written links keep their alpha");
near(M.edgeStyle(derived, C.global, 10_000_000).alpha, 0.08, "alpha never drops below 0.08");
near(M.edgeStyle(wiki, C.local, 21862).alpha, 0.3, "Local is not density-scaled");
near(M.edgeStyle(derived, C.global).alpha, 0.4, "no count, no scaling");

/* ---- Plain's tag policy and orphans on a synthetic tag fixture ---- */
const tagNodes = [
  ...Array.from({ length: 25 }, (_, i) => node(100 + i, { tags: ["big"] })),
  ...Array.from({ length: 5 }, (_, i) => node(200 + i, { tags: ["mid", "mid"] })),
  node(300, { tags: ["solo"] }), node(301),
];
const tagGraph = M.normalise({ nodes: tagNodes, edges: [
  { src: id(100), dst: id(200), kind: "wiki" }] });
const shown = (tags, unconnected = true) => M.visible(tagGraph,
  { tiers: new Set(), sources: new Set(), showUnconnected: unconnected, tags }, C.plain);
const tagIds = (v) => v.nodes.filter((n) => n.tier === "tag").map((n) => n.id).sort();
eq(tagIds(shown(undefined)), [], "Plain draws no tag nodes by default");
eq(tagIds(shown("off")), [], "Off: none");
eq(tagIds(shown("small")), ["tag:mid"], "Small: tags on 2-20 notes only");
eq(tagIds(shown("all")), ["tag:big", "tag:mid", "tag:solo"], "All: every tag");
eq(shown("small").edges.filter((e) => e.kind === "tag").length, 5, "a repeated tag is one edge");
eq(tagIds(shown("bogus")), [], "an unknown mode falls back to the view default");
eq(M.tagModeOf({ tags: "all" }, C.global), "off", "no tag nodes outside Plain");
eq(shown("off", false).nodes.map((n) => n.id).sort(), [id(100), id(200)].sort(),
   "Plain hides orphans when Show unconnected is off");
eq(shown("off", true).nodes.length, 32, "and shows them when it is on");
ok(shown("all", false).nodes.some((n) => n.id === id(300)),
   "a note linked only by a tag counts as connected");

/* ---- payload fields ---- */
const meta = (p) => M.normalise({ nodes: [], edges: [], ...p }).meta;
eq([meta({ derived_mode: "all", hidden_derived: 7 }).derivedMode,
    meta({ hidden_derived: 7 }).hiddenDerived],
   ["all", 7], "derived_mode and hidden_derived are read");
eq([meta({}).derivedMode, meta({ hidden_derived: -1 }).hiddenDerived,
    meta({ hidden_derived: "9" }).hiddenDerived],
   ["backbone", 0, 0], "absent or malformed fields fail safe");

if (failures.length) { console.log(failures.join("\n")); process.exit(1); }
console.log("ok");
"""


def test_the_gs00_model_rules(tmp_path: Path) -> None:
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
