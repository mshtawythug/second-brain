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

from tests.graph_model_node import stage_graph_modules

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
/* GS-00b MINOR-5: a budgeted hub rests on 28 graphemes, any other label on 20. */
const short = (l) => [...l.text].length <= (l.hub ? M.HUB_LABEL_MAX : 20);

const rest = M.labelPlan(base);
ok(rest.length > 0 && rest.length <= M.hubBudget(1440, 900),
   `at rest: the budget (${rest.length})`);
ok(rest.every((l) => l.hub && short(l)), "at rest: budgeted hubs only, each cut (28 for a hub)");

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
ok(dimHubs.length === 0, "lens: the hubs it dims are not labelled");
const hovered = M.labelPlan({ ...base, lensLit, lensRing: id(33), hoveredId: id(20) });
eq(hovered.find((l) => l.id === id(20)).text, `${long} 20`, "hover still names in full");

/* ---- under a budget a lens names at most hubBudget() of the notes it lights (by
   degree), never the notes it dims; its selection and hover are never capped ---- */
const grid = Array.from({ length: 36 }, (_, i) => ({ ...nodes[0], id: id(100 + i),
  title: `Lit ${i}` }));
const gridPos = new Map(grid.map((n, i) => [n.id,
  { x: (i % 6) * 220 + 100, y: Math.floor(i / 6) * 140 + 40, r: 4 }]));
const gridDeg = new Map(grid.map((n, i) => [n.id, 100 - i]));
const gridLit = new Set(grid.slice(0, 30).map((n) => n.id));
const ring = id(129);
const gridBase = { ...base, nodes: grid, positions: gridPos, degree: gridDeg, k: 1,
  lensLit: gridLit, lensRing: ring };
const capped = M.labelPlan(gridBase);
const cap = M.hubBudget(1440, 900);
const litLabels = capped.filter((l) => gridLit.has(l.id) && l.id !== ring);
eq(litLabels.length, cap, `lens: ${cap} lit notes named, not all 29`);
eq(litLabels.map((l) => l.id), grid.slice(0, cap).map((n) => n.id),
   "lens: the cap keeps the best-connected lit notes");
ok(litLabels.every((l) => l.alpha === 1 && !l.text.endsWith("\u2026")),
   "lens: the named lit notes are in full at full strength");
ok(capped.some((l) => l.id === ring && l.alpha === 1), "the selection is never capped");
ok(!capped.some((l) => !gridLit.has(l.id)), "lens: a dimmed note gets no label at all");
const hoverPast = M.labelPlan({ ...gridBase, hoveredId: grid[28].id });
ok(hoverPast.some((l) => l.id === grid[28].id && l.alpha === 1),
   "hover names a lit note past the cap");
const unbudgeted = M.labelPlan({ ...gridBase, config: { ...W, hubBudget: false } });
ok(unbudgeted.filter((l) => gridLit.has(l.id)).length === 30
   && unbudgeted.some((l) => !gridLit.has(l.id)),
   "without a budget nothing is capped and a dimmed note is still placed (faded)");

/* ---- lens order (design review minor 1): the notes named are the ones most
   related to the subject, in the inspector's order, when workbench.js passes it ---- */
const reversed = new Map(grid.slice(0, 29).map((n, i) => [n.id, 28 - i]));
const ordered = M.labelPlan({ ...gridBase, lensOrder: reversed })
  .filter((l) => gridLit.has(l.id) && l.id !== ring).map((l) => l.id).sort();
eq(ordered, grid.slice(29 - cap, 29).map((n) => n.id).sort(),
   "lensOrder: the first k of the subject's relation order are named, not the top degrees");

/* ---- the subject stands out (design review MAJOR-1) ---- */
const sub = (n, x, y, title) => [{ ...nodes[0], id: id(200 + n), title },
  { x, y, r: n === 0 ? 6 : 4 }];
const subjectScene = [sub(0, 500, 300, "Subject"), sub(1, 500, 272, "Lit A"),
  sub(2, 440, 296, "Lit B with a long title here"), sub(3, 900, 600, "Far")];
const sceneBase = { ...base, k: 1, degree: new Map(subjectScene.map(([n]) => [n.id, 1])),
  nodes: subjectScene.map(([n]) => n),
  positions: new Map(subjectScene.map(([n, p]) => [n.id, p])) };
const [S, A, B] = subjectScene.map(([n]) => n.id);
const sceneLit = new Set(subjectScene.map(([n]) => n.id));
const ringPad = M.KEEP_OUT_PAD;
const crosses = (l, c) => {
  const dx = c.x - Math.min(Math.max(c.x, l.x0), l.x1);
  const dy = c.y - Math.min(Math.max(c.y, l.y0), l.y1);
  return dx * dx + dy * dy < (c.r + ringPad) * (c.r + ringPad);
};
const sDisc = { x: 500, y: 300, r: 6 };
const lensScene = M.labelPlan({ ...sceneBase, lensLit: sceneLit, lensRing: S });
ok(lensScene.every((l) => l.id === S || !crosses(l, sDisc)),
   "no other label crosses the subject's ring");
const aLabel = lensScene.find((l) => l.id === A);
ok(aLabel && aLabel.y1 <= sDisc.y - sDisc.r - ringPad,
   "a label whose below slot crosses moves above");
ok(!lensScene.some((l) => l.id === B), "a label whose two slots both cross is culled");
const sLabel = lensScene.find((l) => l.id === S);
ok(sLabel && sLabel.subject === true && lensScene.every((l) => l.id === S || !l.subject),
   "the subject's label is marked as the subject");
ok(lensScene.every((l) => l.id === S || l.size < sLabel.size), "and is larger than every other");
near(sLabel.size, M.LABEL_BASE_PX * W.hubLabelMult * M.SUBJECT_LABEL_STEP, "one step over a hub");
const noLens = M.labelPlan({ ...sceneBase, rootId: S });
ok(!noLens.some((l) => l.subject), "with no lens the open note keeps the ordinary look");
const hoverScene = M.labelPlan({ ...sceneBase, hoveredId: S });
ok(hoverScene.every((l) => l.id === S || !crosses(l, sDisc)),
   "the hovered node's disc is a keep-out too");

/* ---- vertical air between full-title lens labels (design review minor 2) ---- */
eq(M.LENS_LABEL_PAD, 4, "4 px of air (§2.7)");
const air = [sub(10, 200, 100, "Lit P"), sub(11, 230, 114, "Lit Q"), sub(12, 900, 600, "Ring")];
const airBase = { ...base, k: 1, nodes: air.map(([n]) => n),
  positions: new Map(air.map(([n, p]) => [n.id, p])),
  degree: new Map([[id(210), 3], [id(211), 2], [id(212), 1]]) };
/* Crowded: the lens lights more notes (here 20 off-canvas ones too) than it may name. */
const crowd = Array.from({ length: 20 }, (_, i) => id(300 + i));
const airLens = M.labelPlan({ ...airBase, lensRing: id(212),
  lensLit: new Set([id(210), id(211), id(212), ...crowd]) });
ok(airLens.some((l) => l.id === id(210)) && !airLens.some((l) => l.id === id(211)),
   "a crowded lens: a label 2 px under another gives way (4 px of air)");
const smallLens = M.labelPlan({ ...airBase, lensRing: id(212),
  lensLit: new Set([id(210), id(211), id(212)]) });
ok(smallLens.some((l) => l.id === id(210)) && smallLens.some((l) => l.id === id(211)),
   "a lens that can name all it lights adds no air (PR-T M1: every lit note named)");
const airHover = M.labelPlan({ ...airBase, config: G, hoveredId: id(212),
  neighbours: new Map([[id(212), new Set([id(210), id(211)])]]) });
ok(airHover.some((l) => l.id === id(210)) && airHover.some((l) => l.id === id(211)),
   "other labels keep their placement (no air added)");

/* ---- a full title wider than the canvas is cut to fit (design review minor 3) ---- */
const wide = [sub(20, 180, 200, `${long} wide`), sub(21, 180, 500, `${long} hovered`),
  sub(22, 180, 700, `${long} ring`)];
const wideBase = { ...base, k: 1, width: 375, height: 800, nodes: wide.map(([n]) => n),
  positions: new Map(wide.map(([n, p]) => [n.id, p])), degree: new Map() };
const widePlan = M.labelPlan({ ...wideBase, lensLit: new Set([id(220), id(222)]),
  lensRing: id(222) });
for (const which of [220, 222]) {
  const l = widePlan.find((x) => x.id === id(which));
  ok(l && l.text.endsWith("\u2026") && l.x1 - l.x0 <= 371 + 1e-9 && l.x0 >= 0 && l.x1 <= 375,
     `a ${which === 222 ? "subject" : "lens"} label is cut to the canvas width`);
}
/* The subject is drawn bold, so it is measured bold: a box measured at the regular
   weight let the bold title run off the canvas at 375 px. */
const boldMeasure = (text, size, weight) => measure(text, size) * (weight === 700 ? 1.2 : 1);
const boldPlan = M.labelPlan({ ...wideBase, measure: boldMeasure,
  lensLit: new Set([id(220), id(222)]), lensRing: id(222) });
const boldSubject = boldPlan.find((l) => l.id === id(222));
near(boldSubject.x1 - boldSubject.x0, boldMeasure(boldSubject.text, boldSubject.size, 700),
     "the subject's box is its bold width");
ok(boldSubject.x0 >= 0 && boldSubject.x1 <= 375, "and the bold title fits the canvas");
/* GS-00b (lead, from this PR's code review): a hovered title wider than the canvas
   is cut to it too, as it would otherwise be cut by the canvas edge; the tooltip
   keeps the full title, and a title that fits is still shown whole on hover. */
const wideHover = M.labelPlan({ ...wideBase, hoveredId: id(221) }).find((l) => l.id === id(221));
ok(wideHover.text.endsWith("\u2026") && wideHover.x0 >= 0 && wideHover.x1 <= 375,
   "a hovered title wider than the canvas is cut to it");
const fitHover = M.labelPlan({ ...wideBase, width: 1440, hoveredId: id(221) });
eq(fitHover.find((l) => l.id === id(221)).text, `${long} hovered`,
   "a hovered title that fits is shown whole");

/* ---- edges: what a lens lights is never thinned ---- */
const derived = { kind: "derived" }, wiki = { kind: "wiki" };
const drawn = 10_017;
const thinned = M.edgeStyle(derived, W, drawn).alpha;
ok(thinned < 0.4, "a dense Workbench thins its derived links");
near(M.edgeLook(derived, W, drawn, "lens").alpha, 0.4, "a lens-lit derived link: full 0.4");
near(M.edgeLook(wiki, W, drawn, "lens").alpha, W.wikiAlpha, "a lens-lit written link: full");
near(M.edgeLook(derived, W, drawn, "on").alpha, thinned, "at rest: density-scaled");
eq(M.EDGE_DIM, 0.2, "a dimmed edge keeps 20% (§2.7)");
near(M.edgeLook(derived, W, drawn, "dim").alpha, thinned * M.EDGE_DIM, "dimmed: density x fade");
near(M.edgeLook(wiki, W, drawn, "dim").alpha, W.wikiAlpha * M.EDGE_DIM,
     "a dimmed written link: fade");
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
    stage_graph_modules(tmp_path)
    (tmp_path / "harness.mjs").write_text(HARNESS, encoding="utf-8")

    result = subprocess.run(
        [node, str(tmp_path / "harness.mjs")],
        capture_output=True, text=True, timeout=60, check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "ok"
