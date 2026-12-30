"""U2-02 (spec §2.4, §2.5, §2.11 rows marked GM): the graph's pure model, executed.

``static/graph_model.js`` holds every rule the Graph tab draws by — the view
configurations ported from v0.3.0, the chip filters and orphan hiding, degree,
radius, recency, colour, the label plan with collision culling, search, the G14
derived-relation line, keyboard traversal and the visited list. It is DOM- and
storage-free precisely so it can be RUN here instead of grepped, the way
``tests/test_ui_tree_nav.py`` runs ``tree_nav.js``: the source is copied into a
tmp ``.mjs`` beside a harness, so no ``package.json`` ``type`` can change how
node parses it.

All ids, titles and tags are synthetic.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from brain.ui.app import static_dir
from tests.graph_model_node import stage_graph_modules

pytestmark = pytest.mark.nodb

GRAPH_MODEL = Path(str(static_dir())) / "graph_model.js"

HARNESS = r"""
import * as M from "./graph_model.mjs";

const failures = [];
function eq(actual, expected, what) {
  const a = JSON.stringify(actual), b = JSON.stringify(expected);
  if (a !== b) failures.push(`${what}: expected ${b}, got ${a}`);
}
function ok(cond, what) { if (!cond) failures.push(what); }
function near(a, b, what, tol = 1e-9) {
  if (!(Math.abs(a - b) <= tol)) failures.push(`${what}: expected ${b}, got ${a}`);
}

/* ---- view configurations: the §2.5 table, value by value (GM row 2) ---- */
const C = M.VIEW_CONFIGS;
eq(Object.keys(C).sort(), ["global", "local", "plain", "rail", "workbench"], "five views");
ok(Object.isFrozen(C) && Object.isFrozen(C.global), "configs are frozen");
const pick = (c) => [c.depth, c.scale, c.repel, c.centre, c.linkDistance, c.radial,
  c.hideUnconnected, c.recency, c.search, c.chips, c.radiusMult, c.radiusExp, c.radiusCeil,
  c.hubThreshold, c.hubLabelMult, c.labelMax, c.fontSize, c.opacityScale, c.wikiAlpha];
/* PR-U (§2.5 ruling): the rail card's hub names at 1.3x, its labels at 0.9 (10.8 px;
   v0.3.0's 0.6 was 7.2 px), a fit up to 2x, and the GS-00 hub budget and derived density. */
eq(pick(C.rail), [1, 1.1, 0.5, 0.3, 30, false, false, true, true, false, 1, 0.5, 10,
  6, 1.3, 30, 0.9, 1, 1], "rail");
eq([M.RAIL_FONT_SIZE, M.RAIL_FIT_MAX_ZOOM, C.rail.fitMaxZoom, C.rail.hubBudget,
    C.rail.densityAlpha], [0.9, 2, 2, true, "derived"], "rail: font, fit, budget, density (PR-U)");
eq([C.local.fitMaxZoom, C.global.fitMaxZoom, C.workbench.fitMaxZoom, C.plain.fitMaxZoom],
   [undefined, undefined, undefined, undefined], "only the rail fits past 1.0");
eq([C.rail.discZoomMax, C.rail.anchorRoot, C.global.discZoomMax, C.global.anchorRoot,
    C.workbench.anchorRoot, C.local.anchorRoot], [1, true, undefined, undefined, undefined,
    undefined], "only the rail caps disc growth and anchors its root (PR-U design review)");
eq([C.rail.fitLabelRoom, C.local.fitLabelRoom, C.global.fitLabelRoom, C.workbench.fitLabelRoom,
    C.plain.fitLabelRoom], [14, undefined, undefined, undefined, undefined],
   "only the rail keeps room under its fit for the lowest name (PR-U)");
eq(pick(C.local), [1, 1.1, 3.0, 0.05, 240, false, true, true, true, true, 2.5, 0.85, 25,
  6, 1.7, 10, 1.0, 6, 0.3], "local");
/* GS-00 rulings (owner-directed): radiusCeil 30 → 12, hubLabelMult 2.0 → 1.3. */
eq(pick(C.global), [null, 0.9, 4.5, 0.05, 280, true, true, false, true, true, 2, 0.85, 12,
  12, 1.3, 20, 1.0, 6, 0.25], "global");
/* Workbench at scale (the GS-00 follow-up): Global's 12 (24 px), 1.3x and 20. */
eq(pick(C.workbench), [null, 0.9, 4.5, 0.05, 280, true, false, false, true, true, 2, 0.85, 12,
  8, 1.3, 20, 1.0, 6, 0.25], "workbench");
/* GS-00 rulings: Plain hides orphans by default and gets hub budget labels (1.5×, GS-00b). */
eq(pick(C.plain), [null, 0.9, 4.5, 0.05, 280, true, true, false, true, true, 1, 0.5, 10,
  null, 1.5, 20, 0.6, 1, 1], "plain");  // GS-00b NIT-5: Plain hubs at 1.5x
eq([C.rail.labelNeighbours, C.local.labelNeighbours, C.global.labelNeighbours,
    C.plain.labelNeighbours, C.workbench.labelNeighbours],
   [true, true, false, false, false], "rail and Local label every depth-1 neighbour (ruling)");
eq([C.global.restingAlpha, C.workbench.restingAlpha, C.plain.restingAlpha,
    C.local.restingAlpha, C.rail.restingAlpha], [0.6, 0.6, 0.15, 1, 1],
   "resting non-hub alpha: 0.6 in Global/Workbench (ruling, M1), v0.3.0's 0.15 in Plain only");
eq([C.plain.plain, C.plain.tagNodes, C.global.tagNodes], [true, true, false],
   "tag nodes are Plain's alone (row 20)");
eq(M.ZOOM_EXTENT, [0.25, 4], "zoom extent (row 5)");
eq([M.FIT_PADDING, M.FIT_MAX_ZOOM, M.PRESETTLE_TICKS], [0.12, 1, 300], "fit + pre-settle");

/* ---- normalise: the wire shape (§2.3) ---- */
const A = "aaaaaaaa-0000-4000-8000-000000000001";
const B = "aaaaaaaa-0000-4000-8000-000000000002";
const Cc = "aaaaaaaa-0000-4000-8000-000000000003";
const D = "aaaaaaaa-0000-4000-8000-000000000004";
const E = "aaaaaaaa-0000-4000-8000-000000000005";
const node = (id, title, extra = {}) => ({ id, title, tier: "vault", source: null,
  content_type: "note", folder: "projects", tags: [], date: "2026-11-02",
  distance: null, ...extra });
const payload = {
  scope: "all", root: null, depth: null,
  nodes: [
    node(A, "Planning Sync", { tags: ["planning"], source: "manual" }),
    node(B, "Vendor Evaluation", { tier: "ingested", source: "slack" }),
    node(Cc, "Budget Review", { source: "slack" }),
    node(D, "Lonely Draft Idea"),
    node(E, "Retro Notes", { tier: "ingested", source: "gmail", tags: ["planning", "retro"] }),
  ],
  edges: [
    { src: A, dst: B, kind: "wiki" },
    { src: B, dst: Cc, kind: "derived", rule: "shared_participant", weight: 0.4,
      evidence: { shared_count: 3 } },
    { src: A, dst: Cc, kind: "embed" },
    { src: A, dst: "ffffffff-0000-4000-8000-000000000009", kind: "wiki" },
  ],
  total_nodes: 5, truncated_nodes: 0, truncated_edges: 0,
  corpus_linked: true, derived_built: true,
};
const g = M.normalise(payload);
eq(g.nodes.map((n) => n.id), [A, B, Cc, D, E], "nodes keep the server order");
eq(g.edges.length, 3, "an edge to a node not in the payload is dropped");
eq(g.meta, { scope: "all", root: null, depth: null, totalNodes: 5, truncatedNodes: 0,
  truncatedEdges: 0, corpusLinked: true, derivedBuilt: true, derivedMode: "backbone",
  hiddenDerived: 0 }, "meta (GS-00 adds derivedMode and hiddenDerived)");
const capped = { ...payload, derived_mode: "all", truncated_edges: 1, revision: "a".repeat(64) };
eq(M.normalise(capped).meta.revision, capped.revision, "capped all retains revision");
for (const change of [{revision: "unsafe"}, {derived_mode: "strong"},
                      {root: A}, {truncated_edges: 0}]) {
  ok(!("revision" in M.normalise({...capped, ...change}).meta), "revision needs valid capped all");
}
for (const bad of [null, {}, { nodes: [], edges: {} }, { nodes: [{ id: 3 }], edges: [] },
                   { nodes: [{ id: A, title: 7 }], edges: [] }]) {
  let threw = false;
  try { M.normalise(bad); } catch (e) { threw = e instanceof M.MalformedGraphError; }
  ok(threw, `malformed payload ${JSON.stringify(bad)} raises MalformedGraphError`);
}

/* ---- visible: chips, tag nodes, orphans last (rows 25-27, 43) ---- */
const ids = (v) => v.nodes.map((n) => n.id);
const noFilter = { tiers: new Set(), sources: new Set(), showUnconnected: true };
eq(ids(M.visible(g, noFilter, C.global)), [A, B, Cc, D, E], "empty chip sets filter nothing");
eq(ids(M.visible(g, { ...noFilter, showUnconnected: false }, C.global)), [A, B, Cc],
   "orphans hidden");
eq(ids(M.visible(g, { ...noFilter, tiers: new Set(["vault"]) }, C.global)), [A, Cc, D],
   "tier chip vault");
eq(ids(M.visible(g, { ...noFilter, tiers: new Set(["vault"]), showUnconnected: false },
   C.global)), [A, Cc], "orphans are hidden AFTER the chips (B gone leaves A-C)");
eq(ids(M.visible(g, { ...noFilter, sources: new Set(["slack"]), showUnconnected: false },
   C.global)), [B, Cc], "source chip, then orphans");
const noSource = M.normalise({ ...payload, nodes: [node(A, "No Source"), node(B, "Slack",
  { source: "slack" })], edges: [] });
eq(ids(M.visible(noSource, { ...noFilter, sources: new Set(["slack"]) }, C.global)), [A, B],
   "a node missing the field passes the chip");
/* The ring called a nameless note "Untitled"; so do the tab and the rail (PR-U). */
eq(M.normalise({ ...payload, nodes: [node(A, "")], edges: [] }).nodes[0].title, "Untitled",
   "an empty title is Untitled");
const plainV = M.visible(g, { ...noFilter, tags: "all" }, C.plain);
ok(plainV.nodes.some((n) => n.id === "tag:planning" && n.title === "#planning"
   && n.tier === "tag"), "Plain builds tag nodes from tags (row 20)");
eq(plainV.edges.filter((e) => e.kind === "tag").length, 3, "one tag edge per (note, tag)");
ok(!M.visible(g, noFilter, C.global).nodes.some((n) => n.tier === "tag"),
   "no tag nodes outside Plain");
eq(ids(M.visible(g, { tiers: new Set(["vault"]), sources: new Set(["gmail"]),
   showUnconnected: true }, C.plain)).filter((i) => !i.startsWith("tag:")), [D],
   "Plain combines tier and source, including null source");
/* Code review M1 (§2.12): an unlinked corpus is drawn as its nodes, as dots, even
   with "Show unconnected" off; a rooted view never hides its own root. */
const unlinked = M.normalise({ ...payload, edges: [], corpus_linked: false });
eq(ids(M.visible(unlinked, { ...noFilter, showUnconnected: false }, C.global)), [A, B, Cc, D, E],
   "corpus with no links: every node drawn though orphans are hidden");
const lone = M.normalise({ ...payload, scope: "note", root: D, depth: 1,
  nodes: [node(D, "Lonely Draft Idea", { distance: 0 })], edges: [], corpus_linked: true });
eq(ids(M.visible(lone, { ...noFilter, showUnconnected: false }, C.local)), [D],
   "an isolated root survives orphan hiding (the lone node is drawn)");
eq(ids(M.visible(lone, { ...noFilter, tiers: new Set(["ingested"]), showUnconnected: false },
   C.local)), [], "a chip still filters the root out (then the reset notice applies)");

/* ---- degree: post-filter incident links (row 10) ---- */
const vAll = M.visible(g, noFilter, C.global);
const deg = M.degree(vAll);
eq([deg.get(A), deg.get(B), deg.get(Cc), deg.get(D)], [2, 2, 2, 0], "degree");
const vVault = M.visible(g, { ...noFilter, tiers: new Set(["vault"]) }, C.global);
eq(M.degree(vVault).get(A), 1, "degree is post-filter");

/* ---- recency (row 9) ---- */
const NOW = Date.parse("2026-12-01T00:00:00Z");
near(M.recency("2026-12-01", NOW), 2, "today doubles");
near(M.recency("2025-12-01", NOW), 1, "a year old is 1");
near(M.recency("2026-06-03", NOW), 1 + (1 - 181 / 365), "linear in between", 1e-6);
eq([M.recency(null, NOW), M.recency("not a date", NOW), M.recency("2027-03-01", NOW),
    M.recency("2001-01-01", NOW)], [1, 1, 2, 1], "missing/invalid 1, future 2, old 1");

/* ---- radius (row 8) ---- */
near(M.radius(0, C.global), 4, "floor 2*mult");
near(M.radius(4, C.global), 2 + Math.pow(4, 0.85), "2 + degree^exp");
near(M.radius(10000, C.global), 24, "ceiling*mult (GS-00: 12 x 2 = 24 px)");
near(M.radius(9, C.plain), 5, "Plain: 2 + sqrt(degree)");
near(M.radius(400, C.plain), 10, "Plain clamps at 10");
near(M.radius(4, C.local, "2026-12-01", NOW), 2 * (2 + Math.pow(4, 0.85)),
   "Local applies recency");
near(M.radius(4, C.global, "2026-12-01", NOW), 2 + Math.pow(4, 0.85), "Global does not");

/* ---- colour (rows 26, 30, 32, 33) ---- */
const ranks = M.sourceColours([...Array(9).keys()].flatMap((i) =>
  Array(20 - i).fill({ source: `src${i}` })).concat([{ source: null }]));
eq([ranks.get("src0"), ranks.get("src7"), ranks.get("src8")],
   ["--source-1", "--source-8", "--source-other"], "8 most frequent sources, then Other");
const ctx = { rootId: A, colourBy: "tier", sourceColours: ranks, visited: new Set([B]),
  config: C.global };
eq(M.nodeColour(g.byId.get(A), ctx), { fill: "--accent", ring: null }, "root is --accent");
eq(M.nodeColour(g.byId.get(B), ctx), { fill: "--tier-ingested", ring: null }, "tier");
eq(M.nodeColour(g.byId.get(Cc), ctx), { fill: "--tier-vault", ring: null }, "tier vault");
eq(M.nodeColour(g.byId.get(B), { ...ctx, colourBy: "source",
   sourceColours: M.sourceColours(g.nodes) }), { fill: "--source-1", ring: null },
   "colour by source");
eq(M.nodeColour(g.byId.get(B), { ...ctx, config: C.plain }), { fill: "--ink-muted",
   ring: null }, "Plain: visited is --ink-muted");
eq(M.nodeColour(g.byId.get(Cc), { ...ctx, config: C.plain }), { fill: "--graph-dim",
   ring: null }, "Plain: unvisited is --graph-dim");
eq(M.nodeColour({ id: "tag:x", tier: "tag" }, { ...ctx, config: C.plain }),
   { fill: "--paper", ring: "--ink-muted" }, "tag node: paper fill, muted ring");

/* ---- edge styles (rows 17, 18) ---- */
eq(M.edgeStyle({ kind: "wiki" }, C.global), { token: "--graph-edge", dash: null, width: 1,
   alpha: 0.25 }, "wiki in Global");
eq(M.edgeStyle({ kind: "embed" }, C.local).alpha, 0.3, "embed is solid, view alpha");
eq(M.edgeStyle({ kind: "derived" }, C.global), { token: "--graph-edge-derived",
   dash: [4, 3], width: 0.5, alpha: 0.4 }, "derived dashed");
eq(M.edgeStyle({ kind: "derived" }, C.plain).dash, null, "Plain: dashes off");

/* ---- legend ---- */
const legend = M.legendItems({ config: C.global, colourBy: "tier", nodes: g.nodes,
  sourceColours: M.sourceColours(g.nodes), rootId: A });
eq(legend.map((i) => i.label), ["Current note", "Vault note", "Ingested note", "Written link",
  "Derived link"], "legend names every colour and both line styles");
eq(legend.find((i) => i.label === "Derived link").line, "dashed", "dashed = derived");
const legendSrc = M.legendItems({ config: C.global, colourBy: "source", nodes: g.nodes,
  sourceColours: M.sourceColours(g.nodes), rootId: null });
eq(legendSrc.filter((i) => i.swatch).map((i) => i.label),
   ["slack", "manual", "gmail", "No source"],
   "colour by source: one row per source in use, and the source-less notes named");
const onlyWritten = M.legendItems({ config: C.global, colourBy: "tier", nodes: g.nodes,
  edges: g.edges.filter((e) => e.kind !== "derived"), sourceColours: new Map(), rootId: null });
eq(onlyWritten.filter((i) => i.line).map((i) => i.label), ["Written link"],
   "design m5: no Derived-link row when no derived edge is drawn");
const nineSources = g.nodes.concat(["a", "b", "c", "d", "e", "f", "g", "h"].map((s, i) =>
  node(`bbbbbbbb-0000-4000-8000-00000000000${i}`, `S${i}`, { source: s })));
const overflowLegend = M.legendItems({ config: C.global, colourBy: "source", nodes: nineSources,
  sourceColours: M.sourceColours(nineSources), rootId: null });
eq(overflowLegend.at(-3).label, "Other or no source", "past eight sources, plus source-less");

/* ---- G14 derived lines (row 19) ---- */
eq(M.derivedLine({ rule: "shared_thread", weight: 1, evidence: {} }),
   "Same email thread · 1.00", "shared thread");
eq(M.derivedLine({ rule: "same_day_participant", weight: 0.7, evidence: { day_delta: 0 } }),
   "Same day with a shared participant · 0.70", "same day");
eq(M.derivedLine({ rule: "shared_participant", weight: 0.4, evidence: { shared_count: 3 } }),
   "3 shared participants · 0.40", "shared participants");
eq(M.derivedLine({ rule: "shared_participant", weight: 0.4, evidence: { shared_count: 1 } }),
   "1 shared participant · 0.40", "singular");
eq(M.derivedLine({ rule: "shared_participant", weight: 0.4 }), "Shared participant",
   "no evidence (confidential endpoint, bodies withheld): the rule name alone");
eq(M.derivedLine({ rule: "shared_thread", weight: 1 }), "Same email thread",
   "rule name alone");
eq(M.derivedLine({ rule: "unknown_rule", weight: 0.5, evidence: {} }), "Derived link · 0.50",
   "an unknown rule is named generically");
eq(M.tooltipLines(g, B), ["Vendor Evaluation", "Budget Review — 3 shared participants · 0.40"],
   "tooltip: title, then one line per derived relation");

/* ---- hub sets: the threshold boundary, per view (row 10, review L7) ---- */
for (const name of ["rail", "local", "global", "workbench"]) {
  const th = C[name].hubThreshold;
  eq([M.isHub(th - 1, C[name]), M.isHub(th, C[name])], [false, true],
     `${name}: degree ${th - 1} is not a hub, ${th} is`);
}
eq(M.isHub(1000, C.plain), false, "Plain has no hubs");

/* ---- labels (rows 11-15) ---- */
eq(M.truncate("Quarterly planning notes", 10), "Quarterly…", "cut at max length with …");
eq(M.truncate("Short", 10), "Short", "short titles stay");
eq(M.truncate("👩‍👩‍👧‍👦👩‍👩‍👧‍👦👩‍👩‍👧‍👦", 2), "👩‍👩‍👧‍👦…", "grapheme-safe");
near(M.labelOpacity(1, C.global), 1, "saturated at k=1 in Global");
near(M.labelOpacity(0.15, C.global), 0, "faded out when zoomed far out");
near(M.labelOpacity(2, C.global), (2 * 6 - 1) / 3.75 > 1 ? 1 : (11 / 3.75), "opacity by zoom");
near(M.labelOpacity(0.5, C.global), (0.5 * 6 - 1) / 3.75, "opacity by zoom (partial)");
near(M.labelOpacity(1, C.rail), 0, "rail: k*1-1 = 0");

const pts = new Map([[A, { x: 0, y: 0, r: 100 }], [B, { x: 300, y: 0, r: 4 }],
  [Cc, { x: 302, y: 2, r: 4 }], [D, { x: -300, y: 0, r: 4 }]]);
const measure = (text, size) => text.length * size * 0.6;
const base = { config: C.global, degree: new Map([[A, 12], [B, 1], [Cc, 1], [D, 0]]),
  k: 1, hoveredId: null, rootId: null, measure, nodes: [A, B, Cc, D].map((i) => g.byId.get(i)),
  positions: pts, titles: g.byId, depth1: new Set(), inkFor: () => "--paper" };
const plan = M.labelPlan({ ...base, k: 0.15 });
const byId = new Map(plan.map((l) => [l.id, l]));
/* GS-00: Global budgets its hub labels: ≤ labelMax, fading with zoom to a 0.7 floor. */
ok(byId.has(A) && byId.get(A).hub && byId.get(A).text === "Planning Sync"
   && byId.get(A).alpha === 0.7, "a budgeted hub shows its (short) title at the 0.7 floor");
near(byId.get(A).size, 12 * 1.0 * 1.3, "hub label is larger (hub multiplier 1.3)");
ok(!byId.has(B) && !byId.has(Cc), "non-hub labels zoomed out at rest are invisible in Global");
const planZoom = M.labelPlan({ ...base, k: 4 });
const zB = planZoom.find((l) => l.id === B), zC = planZoom.find((l) => l.id === Cc);
ok(Boolean(zB) !== Boolean(zC), "two overlapping labels: one is culled");
near((zB || zC).alpha, 1 * 0.6, "Global: a resting non-hub label is 0.6 of the zoom opacity");
near(M.labelPlan({ ...base, config: C.plain, k: 4, degree: new Map() })
  .find((l) => !l.hub).alpha, M.labelOpacity(4, C.plain) * 0.15,
  "Plain keeps v0.3.0's resting 0.15");
const far = M.labelOpacity(0.5, C.global);
near(M.labelPlan({ ...base, k: 0.5, degree: new Map(), nodes: [g.byId.get(D)],
  positions: new Map([[D, { x: 0, y: 0, r: 4 }]]) })[0].alpha, Math.min(far, 0.5),
  "Global's resting floor: at a phone's fitted zoom the label stays at the floor, not 0.6x");
eq([C.global.restingFloor, C.workbench.restingFloor, C.plain.restingFloor], [0.5, 0.5, 0],
   "the floor is Global/Workbench only");
const hovered = M.labelPlan({ ...base, k: 4, hoveredId: Cc,
  neighbours: new Map([[Cc, new Set([B])]]) });
ok(hovered.some((l) => l.id === Cc && l.text === "Budget Review" && l.alpha === 1),
   "the hovered label wins the collision and shows in full");
ok(!hovered.some((l) => l.id === B), "and its overlapping neighbour is culled");
for (let i = 0; i < hovered.length; i++) for (let j = i + 1; j < hovered.length; j++) {
  const a = hovered[i], b = hovered[j];
  ok(a.x1 <= b.x0 || b.x1 <= a.x0 || a.y1 <= b.y0 || b.y1 <= a.y0, "no two labels overlap");
}
eq([byId.get(A).y, byId.get(A).inside, byId.get(A).ink], [0, true, "--paper"],
   "a hub that fits its label holds it inside, in the ink inkFor names");
const noInk = M.labelPlan({ ...base, k: 0.15, inkFor: () => null }).find((l) => l.id === A);
eq([noInk.inside, noInk.ink, noInk.y > 0], [false, null, true],
   "no ink reaches 4.5:1 on the fill: the hub's label goes below, on its halo");

/* ---- inside-label ink: WCAG contrast (the smeared root label) ---- */
near(M.contrastRatio([255, 255, 255], [0, 0, 0]), 21, "white on black is 21:1", 1e-6);
near(M.contrastRatio([0, 0, 0], [0, 0, 0]), 1, "a colour on itself is 1:1", 1e-9);
const PAPER = [247, 245, 240], INK = [30, 27, 24];
eq(M.insideInk([20, 120, 110], { "--paper": PAPER, "--ink": INK }).token, "--paper",
   "a dark fill takes the light ink");
eq(M.insideInk([110, 200, 190], { "--paper": [32, 28, 25], "--ink": [232, 228, 220] }).token,
   "--paper", "a light fill (dark theme) takes the dark paper ink");
eq(M.insideInk([128, 128, 128], { "--paper": [140, 140, 140], "--ink": [110, 110, 110] }), null,
   "no candidate reaches 4.5:1: null");
const below = M.labelPlan({ ...base, k: 4, degree: new Map(), nodes: [g.byId.get(D)] });
eq(below[0].y, 0 + 4 + 3, "placed below the circle at y + r + 3 (row 13)");
const localPlan = M.labelPlan({ ...base, config: C.local, k: 0.2, degree: new Map(),
  rootId: A, depth1: new Set([B, D]) });
eq(localPlan.filter((l) => l.alpha === 1).map((l) => l.id).sort(), [A, B, D].sort(),
   "Local: root and every depth-1 neighbour labelled at rest, full opacity");
eq(localPlan.find((l) => l.id === B).text, "Vendor Ev…", "Local truncates at 10");
/* Design review M4: the keyboard-focused node gets the hovered treatment. */
const focusPlan = M.labelPlan({ ...base, k: 4, focusedId: Cc,
  neighbours: new Map([[Cc, new Set([B])]]) });
ok(focusPlan.some((l) => l.id === Cc && l.text === "Budget Review" && l.alpha === 1),
   "the focused label wins the collision, in full, at full opacity");
ok(!focusPlan.some((l) => l.id === B), "its overlapping neighbour is culled, as under hover");
const longTitle = M.normalise({ ...payload,
  nodes: [node(A, "A considerably longer synthetic title")], edges: [] });
const focusFull = M.labelPlan({ ...base, k: 4, degree: new Map(), nodes: longTitle.nodes,
  focusedId: A, positions: new Map([[A, { x: 0, y: 0, r: 4 }]]) });
eq(focusFull[0].text, "A considerably longer synthetic title", "focus shows the full title");
/* Design review m2: a label near the canvas edge is slid back inside it. */
const edgePlan = M.labelPlan({ ...base, k: 4, degree: new Map(), nodes: [g.byId.get(D)],
  positions: new Map([[D, { x: 5, y: 0, r: 4 }]]), width: 375 });
ok(edgePlan[0].x0 >= 0 && edgePlan[0].x1 <= 375, "the label stays inside the canvas");
/* Design review m6: a label written across another node's disc is culled. */
const overDisc = M.labelPlan({ ...base, k: 4, degree: new Map(),
  nodes: [g.byId.get(D), g.byId.get(B)],
  positions: new Map([[D, { x: 0, y: 0, r: 4 }], [B, { x: 0, y: 14, r: 6 }]]) });
const dOver = overDisc.find((l) => l.id === D);
ok(dOver && dOver.y1 <= -4, "D's label would cross B's disc below: it moves above D (n3)");
const boxedIn = M.labelPlan({ ...base, k: 4, degree: new Map(),
  nodes: [g.byId.get(D), g.byId.get(B), g.byId.get(E)],
  positions: new Map([[D, { x: 0, y: 0, r: 4 }], [B, { x: 0, y: 14, r: 6 }],
    [E, { x: 0, y: -16, r: 6 }]]) });
ok(!boxedIn.some((l) => l.id === D), "a disc below and above: D's label is culled");
const boxedPos = new Map([[D, { x: 0, y: 0, r: 4 }], [B, { x: 0, y: 14, r: 6 }],
  [E, { x: 0, y: -16, r: 6 }]]);
const boxedNodes = [g.byId.get(D), g.byId.get(B), g.byId.get(E)];
for (const [why, extra] of [
  ["hovered", { hoveredId: D, degree: new Map() }],
  ["a hub", { degree: new Map([[D, 99]]) }],
  ["Local's depth-1 neighbour", { config: C.local, depth1: new Set([D]), degree: new Map() }],
]) {
  const kept = M.labelPlan({ ...base, k: 4, nodes: boxedNodes, positions: boxedPos, ...extra })
    .find((l) => l.id === D);
  ok(kept && kept.y0 > 0, `${why}: discs above and below, the label keeps the slot below`);
}
ok(M.labelPlan({ ...base, k: 4, degree: new Map(), nodes: [g.byId.get(D), g.byId.get(B)],
  hoveredId: D, positions: new Map([[D, { x: 0, y: 0, r: 4 }], [B, { x: 0, y: 14, r: 6 }]]) })
  .some((l) => l.id === D), "the hovered node's label is never culled by a disc");
/* Design review round 2 (n1, n2): a depth-1 neighbour Local labels, and a hub, are
   never culled by a disc, only by another label. */
const discPos = new Map([[D, { x: 0, y: 0, r: 4 }], [B, { x: 0, y: 14, r: 6 }]]);
ok(M.labelPlan({ ...base, config: M.VIEW_CONFIGS.local, k: 4, degree: new Map(),
  nodes: [g.byId.get(D), g.byId.get(B)], depth1: new Set([D]), positions: discPos })
  .some((l) => l.id === D), "Local's depth-1 neighbour keeps its label over a disc");
ok(M.labelPlan({ ...base, k: 4, nodes: [g.byId.get(D), g.byId.get(B)],
  degree: new Map([[D, 99]]), positions: discPos })
  .some((l) => l.id === D), "a hub keeps its label over a disc");
ok(M.labelPlan({ ...base, k: 4, degree: new Map(), nodes: [g.byId.get(D), g.byId.get(B)],
  hoveredId: B, neighbours: new Map([[B, new Set([D])]]), positions: discPos })
  .some((l) => l.id === D), "the hovered node's neighbour keeps its label over a disc");

/* ---- search (rows 22, 23) ---- */
const s = M.search(g.nodes, "PLAN");
eq([...s.matches].sort(), [A, E].sort(), "title + tags, case-insensitive");
eq(s.target, A, "the jump target is the TITLE match (tag-only matches are not targets)");
eq(M.search(g.nodes, "re").target, E, "lowest substring index wins (Retro at 0)");
eq(M.search(g.nodes, "").matches, null, "an empty query matches everything (null set)");
eq(M.search(g.nodes, "zzz").count, 0, "no matches");
eq(M.matchCountText(4), "4 matches", "count text");
eq([M.matchCountText(1), M.matchCountText(0)], ["1 match", "No matches"], "count text");

/* ---- keyboard (§2.6 accessibility) ---- */
const kp = new Map([[A, { x: 0, y: 0 }], [B, { x: 100, y: 5 }], [Cc, { x: 0, y: 100 }],
  [D, { x: -50, y: 0 }], [E, { x: 200, y: -5 }]]);
const adj = new Map([[A, new Set([B, Cc])], [B, new Set([A])], [Cc, new Set([A])],
  [D, new Set()], [E, new Set()]]);
eq(M.neighbourInDirection(kp, adj, A, "right"), B, "right: neighbour");
eq(M.neighbourInDirection(kp, adj, A, "down"), Cc, "down: neighbour");
eq(M.neighbourInDirection(kp, adj, A, "left"), D,
   "no neighbour that way: the nearest node in the half-plane");
eq(M.neighbourInDirection(kp, adj, D, "left"), null, "nothing that way");
const titles = new Map([[B, "Bravo"], [Cc, "Alpha"]]);
eq(M.cycleNeighbour(adj, titles, A, null, 1), Cc, "] starts at the first by title");
eq(M.cycleNeighbour(adj, titles, A, Cc, 1), B, "] next");
eq(M.cycleNeighbour(adj, titles, A, B, 1), Cc, "] wraps");
eq(M.cycleNeighbour(adj, titles, A, Cc, -1), B, "[ previous wraps");
eq(M.announce({ title: "Planning Sync", tier: "vault" }, 2), "Planning Sync, vault, 2 links",
   "announce");
eq(M.announce({ title: "Planning Sync", tier: "ingested" }, 1),
   "Planning Sync, ingested, 1 link", "announce singular");

/* ---- visited (row 30) ---- */
eq(M.visited(["b", "a"], "a"), ["a", "b"], "newest first, deduped");
const many = [...Array(500).keys()].map((i) => `id${i}`);
const after = M.visited(many, "new");
eq([after.length, after[0], after[499]], [500, "new", "id498"], "capped at 500");
eq(M.visited("garbage", "x"), ["x"], "a corrupt stored value starts afresh");
eq(M.visited([1, "a", null], "b"), ["b", "a"], "non-strings dropped");

/* ---- fit (row 4) ---- */
const fit = M.fitTransform([{ x: -100, y: -50 }, { x: 100, y: 50 }], 1000, 500);
near(fit.k, 1, "never zoomed past 1.0");
near(M.fitTransform([{ x: -100, y: -50 }, { x: 100, y: 50 }], 1000, 500, 2).k, 2,
   "the rail's cap: up to 2.0 (PR-U)");
near(fit.x, 500, "centred x"); near(fit.y, 250, "centred y");
const fitBig = M.fitTransform([{ x: -1000, y: 0 }, { x: 1000, y: 0 }], 1000, 500);
near(fitBig.k, 1000 * (1 - 2 * 0.12) / 2000, "12% padding");
near(M.fitTransform([{ x: -1e6, y: 0 }, { x: 1e6, y: 0 }], 100, 100).k, 0.25,
   "clamped to the zoom extent");
near(M.clampZoom(10), 4, "zoom max"); near(M.clampZoom(0.01), 0.25, "zoom min");

if (failures.length) { console.log(failures.join("\n")); process.exit(1); }
console.log("ok");
"""


def test_the_graph_model_behaves(tmp_path: Path) -> None:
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


#: Allow only the pure label, geometry and projection helpers.
_PURE_IMPORT = re.compile(r'^(?:import|export) \{[^}]*\} from "/static/graph_labels\.js";$')


@pytest.mark.parametrize(
    "name",
    ["graph_model.js", "graph_edges.js", "graph_labels.js", "overview_model.js",
     "graph_detail.js", "graph_expand.js"],
)
def test_the_model_is_pure(name: str) -> None:
    """No DOM, no storage, no network, and only the pure helpers. The tab
    owns all of those (§2.4)."""
    source = (GRAPH_MODEL.parent / name).read_text(encoding="utf-8")
    code = "\n".join(
        line for line in source.splitlines()
        if not line.lstrip().startswith(("*", "/*", "//")) and not (
            (name in {"graph_model.js", "graph_detail.js"} and _PURE_IMPORT.match(line))
            or (name == "graph_model.js" and re.fullmatch(
                r'export \{ [a-zA-Z_, ]+ \} from "/static/graph_edges\.js";', line,
            ))
            or (name == "graph_model.js" and line in {
                'import { communitiesOf } from "/static/overview_model.js";',
                'import { overviewLabels } from "/static/graph_detail.js";',
            })
        )
    )
    for word in ("document", "window", "localStorage", "fetch(", "import ", "innerHTML"):
        assert word not in code, f"{name} uses {word!r}"
