"""U2-02 §2.7 (rows 45, 46 marked GM): the Workbench's diagnostics and lenses, executed.

``static/graph_model.js`` computes, per render and over the post-filter graph, each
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

HARNESS = r"""
import * as M from "./graph_model.mjs";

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

/* ---- strong relations: written first, then derived by weight, top 5 ---- */
eq(hub.relations.map((r) => [r.title, r.kind]),
   [["Both Ways", "written"], ["Pointed At", "written"], ["Points In", "written"],
    ["Thread Mate", "derived"], ["Participant Mate", "derived"]],
   "ranked: written (by title), then derived by weight descending; a partner listed once");
eq(hub.relations.find((r) => r.title === "Thread Mate").weight, 1.0, "the weight rides along");
const many = M.normalise({ nodes: [node(HUB, "Centre"),
  ...[8, 9, 10, 11, 12, 13].map((n) => node(id(n), `Spoke ${n}`))],
  edges: [8, 9, 10, 11, 12, 13].map((n) => ({ src: HUB, dst: id(n), kind: "wiki" })) });
eq(M.diagnostics({ nodes: many.nodes, edges: many.edges }).get(HUB).relations.length, 5,
   "at most five relations");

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

if (failures.length) { console.log(failures.join("\n")); process.exit(1); }
console.log("ok");
"""


def test_the_workbench_model_behaves(tmp_path: Path) -> None:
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
