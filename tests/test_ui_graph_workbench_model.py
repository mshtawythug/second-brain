"""U2-02 §2.7 (rows 45, 46 marked GM): the Workbench's diagnostics and lenses, executed.

``static/workbench_model.js`` computes, per render and over the post-filter graph, each
node's incoming / outgoing written links (wiki and embed, by direction), its derived
relations (undirected in storage, so counted ONCE, a recorded deviation from v0.3.0),
its issues, and its five strongest relations (written first, then derived by weight).
The six lenses say which nodes and links stay lit. Run under node like
``tests/test_ui_graph_model.py``; every id and title is synthetic.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from brain.ui.app import static_dir

pytestmark = pytest.mark.nodb

GRAPH_MODEL = Path(str(static_dir())) / "graph_model.js"
WORKBENCH_MODEL = Path(str(static_dir())) / "workbench_model.js"

HARNESS = r"""
import * as G from "./graph_model.mjs";
import * as W from "./workbench_model.mjs";
const M = { ...G, ...W };

const failures = [];
function eq(actual, expected, what) {
  const a = JSON.stringify(actual), b = JSON.stringify(expected);
  if (a !== b) failures.push(`${what}: expected ${b}, got ${a}`);
}
function ok(cond, what) { if (!cond) failures.push(what); }

const id = (n) => `c0000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const [HUB, IN1, OUT1, DER1, DER2, LONE, BOTH] = [1, 2, 3, 4, 5, 6, 7].map(id);
const node = (i, title) => ({ id: i, title, tier: "vault", source: null, content_type: "note",
  folder: "/", tags: [], date: null, distance: null });
const graph = M.normalise({ nodes: [
  node(HUB, "Hub Note"), node(IN1, "Points In"), node(OUT1, "Pointed At"),
  node(DER1, "Thread Mate"), node(DER2, "Participant Mate"), node(LONE, "Lonely"),
  node(BOTH, "Both Ways"),
], edges: [
  { src: IN1, dst: HUB, kind: "wiki" },
  { src: HUB, dst: OUT1, kind: "embed" },
  { src: HUB, dst: BOTH, kind: "wiki" },
  { src: [HUB, DER1].sort()[0], dst: [HUB, DER1].sort()[1], kind: "derived",
    rule: "shared_thread", weight: 1.0 },
  { src: [HUB, DER2].sort()[0], dst: [HUB, DER2].sort()[1], kind: "derived",
    rule: "shared_participant", weight: 0.4 },
  { src: [HUB, BOTH].sort()[0], dst: [HUB, BOTH].sort()[1], kind: "derived",
    rule: "same_day_participant", weight: 0.7 },
] });
const view = { nodes: graph.nodes, edges: graph.edges };
const D = M.diagnostics(view);

/* ---- row 45: counts ---- */
const hub = D.get(HUB);
eq([hub.incoming, hub.outgoing, hub.derived], [1, 2, 3],
   "hub: 1 written in, 2 written out (wiki + embed), 3 derived");
eq([D.get(DER1).incoming, D.get(DER1).outgoing, D.get(DER1).derived], [0, 0, 1],
   "a derived edge is counted once, never as in or out (recorded deviation)");
eq([D.get(BOTH).incoming, D.get(BOTH).derived], [1, 1], "written and derived to one partner");
eq(D.get(LONE).incoming + D.get(LONE).outgoing + D.get(LONE).derived, 0, "the orphan has nothing");

/* ---- issues ---- */
eq(D.get(LONE).issues, ["no backlinks", "no outgoing links"], "orphan: both thin-link issues");
eq(D.get(IN1).issues, ["no backlinks"], "a note that only points out has no backlinks");
eq(D.get(DER2).issues, ["no backlinks", "no outgoing links",
   "low-confidence relation (shared participant only)"],
   "weight < 0.5 is low confidence, worded as the only rule that has it");
ok(D.get(HUB).issues.includes("low-confidence relation (shared participant only)"),
   "both ends of a low-confidence edge carry the issue");
eq(D.get(OUT1).issues, ["no outgoing links"], "an embed target has a backlink");
ok(!D.get(DER1).issues.some((s) => s.startsWith("low")), "weight 1.0 is not low confidence");
eq(M.LOW_CONFIDENCE_WEIGHT, 0.5, "the threshold (spec §2.7)");
const edgeOnly = M.diagnostics({ nodes: [node(id(50), "Edge Weight")], edges: [] });
eq(edgeOnly.get(id(50)).relations, [], "no relations");
const tagged = M.diagnostics({ nodes: [{ ...node("tag:retro", "#retro") }], edges: [] });
eq(tagged.get("tag:retro").issues, ["no backlinks"], "a tag node owes no outgoing link");

/* ---- strong relations (§2.7, design review M2): written first — both ways
   before one way, then the better-connected partner, then title — then derived
   by weight; top 5 and a count of the rest ---- */
eq(hub.relations.map((r) => [r.title, r.kind]),
   [["Both Ways", "written"], ["Pointed At", "written"], ["Points In", "written"],
    ["Thread Mate", "derived"], ["Participant Mate", "derived"]],
   "written (Both Ways has 2 links, so first; then title), then derived by weight");
eq(hub.relations.map((r) => r.line), ["written link", "written link", "written link",
   "Same email thread", "Shared participant"],
   "each relation's line; derived lines are the tooltip's (no evidence: the rule alone)");
eq(hub.more, 0, "nothing cut");
const shown = M.normalise({ nodes: [node(HUB, "Centre"), node(IN1, "Zed Mutual"),
  node(OUT1, "Alpha One Way"), node(DER1, "Busy One Way"), node(DER2, "Ev Mate"),
  node(LONE, "Spare")],
  edges: [
    { src: HUB, dst: IN1, kind: "wiki" }, { src: IN1, dst: HUB, kind: "wiki" },
    { src: HUB, dst: OUT1, kind: "wiki" },
    { src: HUB, dst: DER1, kind: "wiki" }, { src: LONE, dst: DER1, kind: "wiki" },
    { src: [HUB, DER2].sort()[0], dst: [HUB, DER2].sort()[1], kind: "derived",
      rule: "shared_participant", weight: 0.4, evidence: { shared_count: 3 } },
  ] });
const ranked = M.diagnostics({ nodes: shown.nodes, edges: shown.edges }).get(HUB);
eq(ranked.relations.map((r) => r.title), ["Zed Mutual", "Busy One Way", "Alpha One Way",
   "Ev Mate"], "both ways first, then the partner with more links, then title");
eq(ranked.relations[0].line, "written link, both ways", "a mutual link says so");
eq(ranked.relations[3].line, "3 shared participants · 0.40",
   "with evidence, the derived line is the tooltip's, with the weight");
const odd = M.diagnostics({ nodes: [node(HUB, "A"), node(DER1, "B")], edges: [
  { src: [HUB, DER1].sort()[0], dst: [HUB, DER1].sort()[1], kind: "derived",
    rule: "shared_thread", weight: "x", evidence: { shared_count: 1 } }] }).get(HUB);
eq(odd.relations[0].line, "Same email thread", "a non-number weight is not shown as 0.00");
const many = M.normalise({ nodes: [node(HUB, "Centre"),
  ...[8, 9, 10, 11, 12, 13, 14].map((n) => node(id(n), `Spoke ${n}`))],
  edges: [8, 9, 10, 11, 12, 13, 14].map((n) => ({ src: HUB, dst: id(n), kind: "wiki" })) });
const cut = M.diagnostics({ nodes: many.nodes, edges: many.edges }).get(HUB);
eq([cut.relations.length, cut.more], [5, 2], "at most five relations, and the rest counted");

/* ---- row 46: the six lenses ---- */
eq(M.LENSES.map((l) => [l.name, l.label, l.hint]), [
  ["overview", "Overview", "All useful relations"],
  ["incoming", "Incoming", "Who points here"],
  ["outgoing", "Outgoing", "What this references"],
  ["missing", "Missing", "Thin or unlinked nodes"],
  ["suspicious", "Suspicious", "Low-confidence edges"],
  ["evidence", "Evidence", "Derived relations"],
], "the lens rail, with v0.3.0's hint text");
const active = (name, selectedId) => {
  const lens = M.lensActive(name, { view, diagnostics: D, selectedId });
  return {
    nodes: graph.nodes.filter((n) => lens.node(n.id)).map((n) => n.title).sort(),
    edges: graph.edges.filter((e) => lens.edge(e)).length,
    lens,
  };
};
eq(active("overview", null).nodes.length, 7, "overview with nothing selected: everything lit");
eq(active("overview", DER1).nodes, ["Hub Note", "Thread Mate"], "overview: selected + neighbours");
eq(active("overview", DER1).edges, 1, "overview: the selected node's links");
eq(active("incoming", HUB).nodes, ["Hub Note", "Points In"],
   "incoming: who points here (+ itself)");
eq(active("incoming", HUB).edges, 1, "incoming: only the written links into it");
eq(active("outgoing", HUB).nodes, ["Both Ways", "Hub Note", "Pointed At"],
   "outgoing: what it references");
eq(active("outgoing", HUB).edges, 2, "outgoing: only the written links out of it");
eq(active("incoming", null).nodes.length, 7, "incoming with no selection: everything lit");
eq(active("missing", null).nodes,
   ["Both Ways", "Lonely", "Participant Mate", "Pointed At", "Points In", "Thread Mate"],
   "missing: incoming 0 or outgoing 0");
eq(active("suspicious", null).nodes, ["Hub Note", "Participant Mate"],
   "suspicious: low confidence");
eq(active("suspicious", HUB).edges, 1, "suspicious: only the low-confidence edge is lit");
eq(active("evidence", null).nodes, ["Both Ways", "Hub Note", "Participant Mate", "Thread Mate"],
   "evidence: nodes with a derived relation");
eq(active("evidence", HUB).edges, 3, "evidence: every derived link lit");
eq(active("overview", HUB).lens.ring, HUB, "the selected node is ringed");
ok(M.lensActive("nope", { view, diagnostics: D, selectedId: null }).node(HUB),
   "an unknown lens lights everything (fails open: it only dims)");
eq([active("overview", null).lens.dims, active("overview", HUB).lens.dims], [false, true],
   "a lens that lights everything does not dim (the labels follow dims)");
eq([active("incoming", HUB).lens.matches, active("incoming", IN1).lens.matches,
    active("evidence", null).lens.matches], [1, 0, 4],
   "matches: the notes a lens is about, beyond the selection");
eq(Object.keys(M.LENS_EMPTY), ["incoming", "outgoing", "missing", "suspicious", "evidence"],
   "each narrowing lens has an empty-state line (design review m2)");
/* Code review round 2, finding 1: a lens about a property of the notes (Missing,
   Suspicious, Evidence) counts the selection too, so an orphan that is open and
   lit as missing never reads "No thin or unlinked notes in view." */
const loneOnly = { nodes: [graph.byId.get(LONE)], edges: [] };
const loneLens = M.lensActive("missing", { view: loneOnly, diagnostics: M.diagnostics(loneOnly),
  selectedId: LONE });
ok(loneLens.node(LONE) && loneLens.matches === 1,
   "missing: a lit, selected orphan is counted, so the empty line cannot contradict it");
eq(active("evidence", HUB).lens.matches, 4, "evidence: the selection counts when it has one");
/* Security review round 2: a rule named like an Object.prototype key is unknown. */
for (const rule of ["constructor", "toString", "__proto__", "hasOwnProperty"]) {
  eq(M.derivedLine({ kind: "derived", rule, weight: 0.4 }), "Derived link",
     `derivedLine: rule ${rule} is an unknown rule, never [object Object]`);
}

/* ---- design review M1: the notes a lens lights are named, the rest go last ---- */
const C = M.VIEW_CONFIGS.workbench;
const pos = new Map([[HUB, { x: 0, y: 0, r: 4 }], [IN1, { x: 300, y: 0, r: 4 }],
  [LONE, { x: 302, y: 2, r: 4 }]]);
const labelNodes = [graph.byId.get(HUB), graph.byId.get(IN1), graph.byId.get(LONE)];
const plan = (extra) => M.labelPlan({ config: C, degree: new Map(), k: 1, hoveredId: null,
  rootId: null, measure: (s, size) => s.length * size * 0.6, nodes: labelNodes,
  positions: pos, ...extra });
const lensPlan = plan({ lensLit: new Set([HUB, LONE]) });
const lone = lensPlan.find((l) => l.id === LONE);
ok(lone && lone.alpha === 1, "a lit note is labelled at full opacity");
ok(!lensPlan.some((l) => l.id === IN1), "a dimmed note overlapping a lit one gives way");
/* Workbench at scale: under the label budget a dimmed note gets no label (it was
   placed at alpha ~0.03 on a large graph); unbudgeted, it is placed last and faded. */
const dimPlan = plan({ lensLit: new Set([HUB]) });
ok(!dimPlan.some((l) => l.id === IN1 || l.id === LONE), "a dimmed note is not labelled");
const unbudgeted = plan({ lensLit: new Set([HUB]), config: { ...C, hubBudget: false } });
const faded = unbudgeted.find((l) => l.id === IN1 || l.id === LONE);
ok(faded && faded.alpha <= M.labelOpacity(1, C) * 0.2 + 1e-9,
   "unbudgeted, a dimmed note's label is faded");
ok(plan({ lensLit: new Set([HUB]), hoveredId: LONE }).find((l) => l.id === LONE).alpha === 1,
   "hover outranks the lens");
/* Design review round 2, m7: under a lens the selection (the ring) is named in
   full; the open note (root) follows the lens like any other note. */
const far = new Map([[HUB, { x: 0, y: 0, r: 4 }], [IN1, { x: 300, y: 0, r: 4 }],
  [LONE, { x: -300, y: 0, r: 4 }]]);
const ringPlan = plan({ positions: far, lensLit: new Set([LONE]), lensRing: IN1, rootId: HUB });
const ringLabel = ringPlan.find((l) => l.id === IN1);
ok(ringLabel && ringLabel.alpha === 1, "the lens's selection is labelled at full strength");
const rootLabel = ringPlan.find((l) => l.id === HUB);
ok(!rootLabel || rootLabel.alpha <= M.labelOpacity(1, C) * 0.2 + 1e-9,
   "the open note, not lit by the lens and not the selection, is faded like the rest");
ok(plan({ positions: far, rootId: HUB }).find((l) => l.id === HUB).alpha === 1,
   "with no lens the open note keeps its full label");

/* Workbench at scale (design review minor 1): the full relation order, for the
   canvas's lens labels; its head is the inspector's STRONG RELATIONS. */
const hubDiag = M.diagnostics(graph).get(HUB);
eq(hubDiag.order.slice(0, hubDiag.relations.length), hubDiag.relations.map((r) => r.id),
   "order begins with the strong relations");
eq(hubDiag.order.length, hubDiag.relations.length + hubDiag.more, "order holds every relation");
if (failures.length) { console.log(failures.join("\n")); process.exit(1); }
console.log("ok");
"""


def test_the_workbench_model_behaves(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    shutil.copy(GRAPH_MODEL, tmp_path / "graph_model.mjs")
    # The browser resolves the /static/ specifier; node gets the sibling copy.
    source = WORKBENCH_MODEL.read_text(encoding="utf-8")
    specifier = '"/static/graph_model.js"'
    assert source.count(specifier) == 1
    (tmp_path / "workbench_model.mjs").write_text(
        source.replace(specifier, '"./graph_model.mjs"'), encoding="utf-8")
    (tmp_path / "harness.mjs").write_text(HARNESS, encoding="utf-8")

    result = subprocess.run(
        [node, str(tmp_path / "harness.mjs")],
        capture_output=True, text=True, timeout=60, check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "ok"
