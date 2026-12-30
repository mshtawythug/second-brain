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

from tests.graph_model_node import stage_graph_modules

pytestmark = pytest.mark.nodb

HARNESS = r"""
import * as M from "./graph_model.mjs";
import { graphemes } from "./graph_labels.mjs";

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
    Boolean(C.workbench.hubBudget)], [true, true, false, true, true],
   "the label budget is Global's, Plain's, the Workbench's and (PR-U) the rail card's");
eq([C.global.densityAlpha, C.plain.densityAlpha, C.local.densityAlpha || null],
   ["derived", "all", null],
   "density alpha: Global derived only, Plain every edge");
eq([C.global.linkChoices, C.plain.linkChoices, Boolean(C.local.linkChoices)],
   [true, true, false],
   "the Links control is in both whole-corpus toolbars");
eq([C.plain.hideUnconnected, C.plain.tagsDefault], [true, "off"], "Plain: orphans and tags off");
eq([C.workbench.derivedDefault, C.global.derivedDefault, C.plain.derivedDefault,
    Boolean(C.workbench.linkChoices)], ["all", undefined, undefined, false],
   "the Workbench requests all links and needs no Links group");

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
ok(rest.every((l) => l.hub && [...l.text].length <= M.HUB_LABEL_MAX),
   "every resting label is a hub, <= 28 graphemes");
eq(M.HUB_LABEL_MAX, 28, "GS-00b MINOR-5: hub labels keep 28 graphemes");
eq(new Set(rest.map((l) => l.text)).size, rest.length,
   "GS-00b MINOR-5: hubs sharing a long prefix still read differently");
ok(rest.every((l) => /\d$/.test(l.text) && l.text.includes("\u2026")),
   "cut in the middle: the distinctive tail survives");
ok(rest.every((l) => l.alpha === 0.7), "zoomed out, hub labels sit at the 0.7 floor");
near(rest[0].size, 12 * 1.3, "hub labels at 1.3x");
near(C.plain.hubLabelMult, 1.5, "GS-00b NIT-5: Plain hub labels at 1.5x");
/* Audit gap 1 / design MINOR-1: at a fit-like zoom M1's resting floor would draw the
   other 16 labels at ~0.21; the budget keeps them off until the zoom opacity is 0.45. */
const fitLike = M.labelPlan({ ...base, k: 0.3 });
ok(fitLike.length > 0 && fitLike.every((l) => l.hub),
   `at k 0.3 only hubs are labelled (${fitLike.filter((l) => !l.hub).length} others)`);
eq(M.BUDGET_REST_RAMP, [0.4, 0.5], "GS-00b NIT-6: the zoom-opacity band");
const kAt = (o) => (o * 3.75 + 1) / 6;
eq([M.restRamp(0.3), M.restRamp(0.45), M.restRamp(0.6)], [0, 0.5, 1], "a linear ramp");
ok(M.labelPlan({ ...base, k: kAt(0.399) }).every((l) => l.hub), "below 0.40: hubs only");
const mid = M.labelPlan({ ...base, k: kAt(0.45) }).filter((l) => !l.hub);
ok(mid.length > 0 && mid.every((l) => Math.abs(l.alpha - 0.225) < 1e-6),
   "mid-band the others fade in at half their resting alpha (0.45 x 0.5)");
ok(M.labelPlan({ ...base, k: kAt(0.5) }).some((l) => !l.hub && l.alpha >= 0.45),
   "from 0.50 the others are at their resting alpha, about 3:1 in Global");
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
const unlitHubs = hovered.filter((l) => l.hub && l.id !== id(29));
ok(unlitHubs.length > 0 && unlitHubs.every((l) => Math.abs(l.alpha - 0.7 * 0.25) < 1e-9),
   "GS-00b NIT-1: while a node is hovered, unlit hubs dim to a quarter");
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

/* ---- GS-00b: middle ellipsis, distinct hub labels, the tooltip cap ---- */
eq(M.truncateMiddle("short", 28), "short", "short titles are untouched");
eq(M.truncateMiddle("abcdefghijklmnopqrstuvwxyz", 11), "abcdef\u2026wxyz", "head 6, tail 4");
eq(M.truncateMiddle("abcdefghijklmnopqrstuvwxyz", 11, 9), "abcdefghi\u2026z", "or a given head");
eq(M.truncateMiddle("abcdefghijklmnopqrstuvwxyz", 11, 10), "abcdefghij\u2026", "or the end cut");
const midNumbers = new Map([[id(1), "Synthetic meeting note 0427 of a moderately long title"],
  [id(2), "Synthetic meeting note 0607 of a moderately long title"]]);
const moved = M.hubLabels(midNumbers, [id(1), id(2)]);
ok(moved.get(id(1)) !== moved.get(id(2)) && [...moved.get(id(1))].length <= 28,
   `a later cut separates titles that differ mid-way, within 28 (${moved.get(id(1))})`);
eq([moved.get(id(1)), moved.get(id(2))],
   ["Synthetic meeting note 0427\u2026", "Synthetic meeting note 0607\u2026"],
   "design MINOR-B: the cut finishes the word that tells them apart, no stray tail");
const pairOf = (a, b) => { const l = M.hubLabels(new Map([[id(401), a], [id(402), b]]),
  [id(401), id(402)]); return [l.get(id(401)), l.get(id(402))]; };
eq(pairOf("Synthetic planning 0427 retro of the platform",
          "Synthetic planning 0607 retro of the platform"),
   ["Synthetic planning 0427\u2026form", "Synthetic planning 0607\u2026form"],
   "MINOR-B: the head runs to the end of the differing word, keeping a 4-grapheme tail");
eq(pairOf("Synthetic planning sync 0427 retro of the platform",
          "Synthetic planning sync 0607 retro of the platform"),
   ["Synthetic planning sync 042\u2026", "Synthetic planning sync 060\u2026"],
   "MINOR-B: a middle-cut tail under 4 graphemes becomes an end cut (no stray 'm')");
const near27 = (n) => `Synthetic meeting note 042${n} of a moderately long title`;
const lastPlace = M.hubLabels(new Map([[id(1), near27(7)], [id(2), near27(8)]]), [id(1), id(2)]);
eq([lastPlace.get(id(1)), lastPlace.get(id(2))],
   ["Synthetic meeting note 0427\u2026", "Synthetic meeting note 0428\u2026"],
   "differing only at grapheme 27: the end is cut, still within 28");
/* Code review H1: a long shared prefix is separated in one step, and cached. */
const prefix = "Weekly sync with the platform team about the roadmap ".repeat(3);
const longIds = Array.from({ length: 16 }, (_, i) => id(200 + i));
const longTitles = new Map(longIds.map((x, i) => [x, `${prefix}item ${i} and more`]));
const longLabels = M.hubLabels(longTitles, longIds);
eq(new Set(longLabels.values()).size, 16, "16 hubs sharing a 159-grapheme prefix read apart");
/* Colliding labels share the cut point. Even the widest item number has two digits. */
const maxLongLabel = graphemes(`${prefix}item 15…`).length;
for (const [i, key] of longIds.entries()) {
  ok(graphemes(longLabels.get(key)).length <= maxLongLabel,
     `H1: label ${i} exceeds the two-digit item and ellipsis budget (${maxLongLabel} graphemes)`);
}
/* One step: a label the default cut leaves distinct keeps it ("…6 and more"); one
   that collides gets a head run past the shared prefix to the end of the first
   word that differs, keeping "item N" whole. The old search grew the length 4 at a
   time instead ("Weekly sync with th…m 0 and more", 32). A wall-clock bound was
   flaky on CI (112 ms against 50), and the old search was fast here too. */
ok(longIds.every((x, i) => [...longLabels.get(x)].length <= M.HUB_LABEL_MAX
   || longLabels.get(x).startsWith(`${prefix}item ${i}`)),
   "separating them is one step: the default cut, or a head to the differing word's end");
ok(M.hubLabels(new Map(longTitles), [...longIds]) === longLabels,
   "the same hubs and titles reuse the last result (one key per frame)");
ok(M.hubLabels(new Map([...longTitles, [id(200), "Renamed"]]), longIds) !== longLabels,
   "a renamed hub recomputes");
/* Code review L1: a hub panned off screen still keeps the on-screen one apart. */
const pair = new Map([[id(301), near27(7)], [id(302), near27(8)]]);
const offscreen = M.labelPlan({ ...base, k: 0.15, nodes: [node(301, { title: near27(7) })],
  positions: new Map([[id(301), { x: 400, y: 300, r: 6 }]]),
  degree: new Map([[id(301), 90], [id(302), 80]]), allTitles: pair });
eq(offscreen.map((l) => l.text), ["Synthetic meeting note 0427\u2026"],
   "the separation uses the whole drawn graph's titles");

/* GS-00b (lead, from #193 review): every label is measured at the weight it is
   drawn at, and labelPlan hands the canvas that weight. */
const byWeight = (text, size, weight) => [...text].length * size * (weight >= 600 ? 0.7 : 0.55);
const weighed = M.labelPlan({ ...base, measure: byWeight, k: 2 });
const hubLabel = weighed.find((l) => l.hub);
const plainLabel = weighed.find((l) => !l.hub);
eq([hubLabel.weight, plainLabel.weight, M.HUB_WEIGHT, M.LABEL_WEIGHT, M.SUBJECT_WEIGHT],
   [600, 400, 600, 400, 700], "a hub is drawn semibold, a plain label regular, a subject bold");
near(hubLabel.x1 - hubLabel.x0, byWeight(hubLabel.text, hubLabel.size, 600),
     "a hub's box is measured at 600");
near(plainLabel.x1 - plainLabel.x0, byWeight(plainLabel.text, plainLabel.size, 400),
     "a plain label's box at 400");
/* A hovered hub's full title is cut to the canvas, at its own weight. */
const phone = M.labelPlan({ ...base, measure: byWeight, width: 375, height: 700,
  hoveredId: id(0), positions: new Map([[id(0), { x: 190, y: 300, r: 6 }]]),
  nodes: [nodes[0]] });
ok(phone[0].x0 >= 2 && phone[0].x1 <= 373 && phone[0].text.endsWith("\u2026"),
   `a full title wider than a 375 px canvas is cut to fit it (${phone[0].x0}-${phone[0].x1})`);

/* GS-00b code L2: at 375 px 16 hubs sharing a long prefix keep distinct, on-canvas
   labels: a hub's resting label is fitted from its start, not its end. */
const shared = "Weekly sync with the platform team about the roadmap ".repeat(3);
const sixteen = Array.from({ length: 16 },
  (_, i) => node(600 + i, { title: `${shared}item ${i} of the quarterly review` }));
const narrow = M.labelPlan({ ...base, measure: byWeight, width: 375, height: 4000, k: 0.15,
  nodes: sixteen, degree: new Map(sixteen.map((n, i) => [n.id, 90 - i])),
  allTitles: new Map(sixteen.map((n) => [n.id, n.title])),
  positions: new Map(sixteen.map((n, i) => [n.id, { x: 188, y: 60 + i * 240, r: 6 }])) });
eq(narrow.length, 16, "every budgeted hub is labelled (4000 px tall: a 16-hub budget)");
eq(new Set(narrow.map((l) => l.text)).size, 16, "and their 375 px labels stay distinct");
ok(narrow.every((l) => l.x0 >= 0 && l.x1 <= 375 && l.text.startsWith("\u2026")),
   "each is cut from its start to fit the canvas");

/* GS-00b NIT-3: a hub's label goes inside its disc only when the whole label is on
   the canvas; at the edge it takes the outside slot, which is slid back inside. */
const edgeHub = (x) => M.labelPlan({ ...base, measure: byWeight, width: 400, height: 400, k: 2,
  nodes: [node(500, { title: "Hub" })], degree: new Map([[id(500), 90]]),
  positions: new Map([[id(500), { x, y: 200, r: 30 }]]), inkFor: () => "--paper" })[0];
eq(edgeHub(200).inside, true, "a hub well inside the canvas holds its label inside");
const atEdge = edgeHub(4);
ok(!atEdge.inside && atEdge.x0 >= 2, "a hub at the edge labels outside, kept on the canvas");
const sharedEnds = new Map([[id(1), `Weekly sync ${"x".repeat(30)} north ${"y".repeat(30)} end`],
  [id(2), `Weekly sync ${"x".repeat(30)} south ${"y".repeat(30)} end`],
  [id(3), "Same title"], [id(4), "Same title"]]);
const labels = M.hubLabels(sharedEnds, [id(1), id(2), id(3), id(4)]);
ok(labels.get(id(1)) !== labels.get(id(2)), "titles that differ only mid-way grow apart");
eq(labels.get(id(3)), labels.get(id(4)), "identical titles stay identical");
const tipGraph = { edges: [], byId: new Map([[id(0), { id: id(0), title: "Centre" }]]) };
for (let i = 1; i <= 12; i++) {
  tipGraph.byId.set(id(i), { id: id(i), title: `Mate ${String(i).padStart(2, "0")}` });
  tipGraph.edges.push({ kind: "derived", src: id(0), dst: id(i), rule: "shared_thread",
    weight: 1, evidence: {} });
}
const tip = M.tooltipLines(tipGraph, id(0));
eq([tip.length, tip[0], tip[tip.length - 1]], [10, "Centre", "+4 more"],
   "GS-00b NIT-2: the title, eight relations, then +N more");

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

const boundary = M.normalise({ nodes: Array.from({ length: 21 }, (_, i) =>
  node(500 + i, { tags: i < 2 ? ["cap", "cap", "pair"] : ["cap"],
    source: i === 20 ? "alt" : i === 19 ? null : "primary" })), edges: [] });
const tagsFor = (tags, ...sources) => M.visible(boundary,
  { tags, sources: new Set(sources), showUnconnected: false }, C.plain);
eq(tagIds(tagsFor("small")), ["tag:pair"], "Small includes two distinct notes");
eq(tagIds(tagsFor("small", "primary")), ["tag:cap", "tag:pair"], "Small includes filtered 20");
eq(tagIds(tagsFor("all", "absent")), ["tag:cap"], "null source passes alone");
const cap = (v) => v.nodes.find((n) => n.id === "tag:cap");
eq(cap(tagsFor("all")).title, "#cap · 21", "distinct filtered count on hub");
eq(cap(tagsFor("all", "primary")).title, "#cap", "20 is not a hub");
eq(tagsFor("all").nodes.length, 23, "hiding spokes preserves tag-only notes");
eq(tagIds(M.visible({nodes: [], edges: []}, {tags:"all"}, C.plain)), [], "no tags");

/* ---- payload fields ---- */
const meta = (p) => M.normalise({ nodes: [], edges: [], ...p }).meta;
eq([meta({ derived_mode: "all", hidden_derived: 7 }).derivedMode,
    meta({ hidden_derived: 7 }).hiddenDerived],
   ["all", 7], "derived_mode and hidden_derived are read");
eq([meta({}).derivedMode, meta({ hidden_derived: -1 }).hiddenDerived,
    meta({ hidden_derived: "9" }).hiddenDerived],
   ["backbone", 0, 0], "absent or malformed fields fail safe");

eq([meta({ derived_mode: "strong" }).derivedMode, meta({ derived_mode: "unknown" }).derivedMode],
   ["strong", "backbone"], "Strong is a distinct server choice");

if (failures.length) { console.log(failures.join("\n")); process.exit(1); }
console.log("ok");
"""


def test_the_gs00_model_rules(tmp_path: Path) -> None:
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
