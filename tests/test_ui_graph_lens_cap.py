"""U2-02 §2.7, the lens edge cap and the subject's clear space, executed under node.

Evidence, Suspicious, and Missing with nothing selected light derived links across the
whole graph. ``workbench_model.lensEdgeCap`` keeps at most ``LENS_EDGE_BUDGET`` of them
at full strength, chosen in this order:

1. the selection's own links;
2. then by weight;
3. then the better-connected pair;
4. then a stable key.

Every other lit link is drawn at the density alpha and counted in the status line
("+N more lit"). Written links are never capped. ``graph_model.labelPlan`` keeps
``SUBJECT_LABEL_AIR`` clear around the lens subject's label, so a lit name never
stacks right under it. Every id and title is synthetic.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_ui_graph_workbench_model import GRAPH_MODEL, WORKBENCH_MODEL

pytestmark = pytest.mark.nodb

HARNESS = r"""
import * as G from "./graph_model.mjs";
import * as W from "./workbench_model.mjs";

const failures = [];
function eq(actual, expected, what) {
  const a = JSON.stringify(actual), b = JSON.stringify(expected);
  if (a !== b) failures.push(`${what}: expected ${b}, got ${a}`);
}
function ok(cond, what) { if (!cond) failures.push(what); }

const id = (n) => `d0000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const node = (i) => ({ id: id(i), title: `Synthetic note ${i}`, tier: "vault", source: null,
  content_type: "note", folder: "/", tags: [], date: null, distance: null });
const der = (a, b, weight) => ({ src: id(a), dst: id(b), kind: "derived",
  rule: weight === 1 ? "shared_thread" : weight === 0.7 ? "same_day_participant"
    : "shared_participant", weight });
const wiki = (a, b) => ({ src: id(a), dst: id(b), kind: "wiki" });

/* 100 notes. Derived links: 10 at 1.0 (notes 0-9 to 10-19), 20 at 0.7 (20-39 to
   40-59), 50 at 0.4 (60-99 in a chain, plus 10 from note 95 to 60-69). Written links:
   0→1, 1→0 and 2→3 (2 and 3 stay "missing": no incoming, no outgoing). 80 derived
   links in all. */
const nodes = Array.from({ length: 100 }, (_, i) => node(i));
const strong1 = Array.from({ length: 10 }, (_, i) => der(i, 10 + i, 1));
const mid = Array.from({ length: 20 }, (_, i) => der(20 + i, 40 + i, 0.7));
const chain = Array.from({ length: 40 }, (_, i) => der(60 + i, i === 39 ? 60 : 61 + i, 0.4));
/* Note 95 (late in key order, so only the pair tie-break can pick its links) is the
   best-connected 0.4 note: 10 links to 60-69 on top of its 2 in the chain. */
const fromHub = Array.from({ length: 10 }, (_, i) => der(95, 60 + i, 0.4));
const written = [wiki(0, 1), wiki(1, 0), wiki(2, 3)];
const view = { nodes, edges: [...strong1, ...mid, ...chain, ...fromHub, ...written] };
const diag = W.diagnostics(view);
const lens = (name, selectedId = null, v = view) =>
  W.lensActive(name, { view: v, diagnostics: v === view ? diag : W.diagnostics(v), selectedId });
const strongOf = (l, v = view) => v.edges.filter((e) => e.kind === "derived" && l.edge(e)
  && (!l.strong || l.strong(e)));
const keys = (es) => es.map(W.edgeKey).sort();

eq(W.LENS_EDGE_BUDGET, 40, "the budget is 40 derived links");

/* ---- Evidence, nothing selected: weight first, then the better-connected pair ---- */
const ev = lens("evidence");
const evStrong = strongOf(ev);
eq(evStrong.length, 40, "Evidence lights 40 derived links at full strength");
eq(ev.more, 40, "and counts the other 40 as more lit");
ok([...strong1, ...mid].every((e) => ev.strong(e)), "every 1.0 and 0.7 link is among them");
/* Of the 0.4 links, note 95's (12 links + 3 at 60-69) win the pair tie-break over
   the chain's (2 or 3 at each end), though the chain's come first by key. */
ok(fromHub.every((e) => ev.strong(e)), "the better-connected 0.4 pairs come next");
ok(chain.filter((e) => ev.strong(e)).length === 0,
   `no chain-only link fits (${chain.filter((e) => ev.strong(e)).length})`);
eq(W.lensCapText(ev), "Strongest 40 derived links shown; +40 more lit.", "the status line");

/* Deterministic whatever the edge order. */
const shuffled = { nodes, edges: [...view.edges].reverse() };
eq(keys(strongOf(lens("evidence", null, shuffled), shuffled)), keys(evStrong),
   "the same 40 links whatever order the edges arrive in");

/* ---- Evidence with a selection: the selection's own links rank first ---- */
const ev70 = lens("evidence", id(70));
ok(chain.filter((e) => e.src === id(70) || e.dst === id(70)).every((e) => ev70.strong(e)),
   "the selection's own 0.4 links outrank stronger links elsewhere");
eq(strongOf(ev70).length, 40, "still 40 in all");

/* ---- Suspicious (any selection) and Missing with nothing selected are capped ---- */
const sus = lens("suspicious");
eq([strongOf(sus).length, sus.more], [40, 10], "Suspicious: 40 of the 50 low-confidence links");
ok(lens("suspicious", id(3)).more === 10, "Suspicious with a selection is capped the same way");
const miss = lens("missing");
ok(miss.more > 0 && strongOf(miss).length === 40,
   `Missing, nothing selected: capped (${miss.more})`);
ok(miss.edge(written[2]) && miss.strong(written[2]),
   "a written link Missing lights is never capped");
const missSel = lens("missing", id(95));
eq([missSel.strong, missSel.more], [null, 0],
   "Missing with a selection lights its 12 links only: under the cap");

/* ---- The lenses about the selection are never capped ---- */
const fan = { nodes, edges: Array.from({ length: 60 }, (_, i) => der(0, 1 + i, 0.4)) };
for (const name of ["overview", "incoming", "outgoing", "missing"]) {
  const l = lens(name, id(0), fan);
  eq([l.strong, l.more], [null, 0], `${name} is not capped`);
}
eq(W.lensCapText(lens("overview", id(0), fan)), "", "an uncapped lens adds nothing to the line");
/* The ranking is cached per shown graph and lens; a new selection only re-picks.
   Edge 0→55 ranks 55th by key, past the 40, so only the selection keeps it. */
const evFan = lens("evidence", null, fan), evFan55 = lens("evidence", id(55), fan);
ok(!evFan.strong(fan.edges[54]), "with no selection the 55th link is past the cap");
ok(evFan55.strong(fan.edges[54]), "after a cached ranking, the new selection's link is kept");
eq(strongOf(evFan55, fan).length, 40, "and still 40");
eq(lens("evidence", null, fan).more, 20, "while Evidence on the same fan is");

/* ---- Under the budget nothing is capped ---- */
const small = { nodes, edges: strong1 };
const evSmall = lens("evidence", null, small);
eq([evSmall.strong, evSmall.more, W.lensCapText(evSmall)], [null, 0, ""], "10 links: no cap");

/* ---- edgeLook: a capped lens's kept links stand out (PR #199 design MAJOR) ---- */
const C0 = G.VIEW_CONFIGS.workbench;
const look = G.edgeLook(strong1[0], C0, 10_000, "strong");
eq([look.width, look.alpha, look.dash, look.layer, look.token],
   [1.5, 0.9, [6, 3], 1, "--graph-edge-derived"],
   "heavier, longer-dashed, near-opaque, drawn last, never the accent");
ok(G.edgeLook(strong1[0], C0, 10_000, "on").alpha < 0.4, "the rest: density-scaled");
eq(G.edgeLook(strong1[0], C0, 10_000, "lens").alpha, 0.4, "an uncapped lens keeps 0.4");

/* ---- labelPlan: the subject's label keeps SUBJECT_LABEL_AIR clear ---- */
const C = G.VIEW_CONFIGS.workbench;
const measure = (text, size) => [...text].length * size * 0.55;
const S = id(500), L = id(501);
const labelNodes = [{ ...node(500), title: "Sub" }, { ...node(501), title: "A long lit title" }];
const plan = (litY) => G.labelPlan({ config: C, k: 1, hoveredId: null, rootId: null, measure,
  nodes: labelNodes, positions: new Map([[S, { x: 500, y: 100, r: 6 }],
    [L, { x: 530, y: litY, r: 4 }]]),
  degree: new Map([[S, 1], [L, 1]]), depth1: new Set(), width: 1440, height: 900,
  lensLit: new Set([S, L]), lensRing: S, inkFor: () => null });
const subj = plan(400).find((l) => l.id === S);
ok(subj && subj.subject, "the subject is labelled");
/* The lit label's box starts `gap` px under the subject's (its disc clear of it). */
const litAt = (gap) => plan(subj.y1 + gap - 4 - 3).find((l) => l.id === L);
eq(G.SUBJECT_LABEL_AIR, 8, "8 px of clear space");
ok(!litAt(5), "a lit name 5 px under the subject's is not drawn there");
const clear = litAt(9);
ok(clear && clear.y0 >= subj.y1 + G.SUBJECT_LABEL_AIR, "9 px under it, it is");
/* Side by side: the clear space holds on the sides too. */
const far = plan(400).find((l) => l.id === L);
const litW = far.x1 - far.x0;
const besideAt = (gap) => G.labelPlan({ config: C, k: 1, hoveredId: null, rootId: null, measure,
  nodes: labelNodes, positions: new Map([[S, { x: 500, y: 100, r: 6 }],
    [L, { x: subj.x1 + gap + litW / 2, y: 100, r: 4 }]]),
  degree: new Map([[S, 1], [L, 1]]), depth1: new Set(), width: 1440, height: 900,
  lensLit: new Set([S, L]), lensRing: S, inkFor: () => null }).find((l) => l.id === L);
ok(!besideAt(4), "a lit name 4 px beside the subject's is not drawn there");
ok(besideAt(10), "10 px beside it, it is");

/* ---- NIT-A: a hovered hub's neighbours are capped under a budget ---- */
const HUB = id(600);
const ring = Array.from({ length: 60 }, (_, i) => ({ ...node(601 + i), title: `Neighbour ${i}` }));
const hoverNodes = [{ ...node(600), title: "Hub" }, ...ring];
/* A zig-zag column of neighbours 18 px apart: each label clears the next disc and
   overlaps the next label sideways, 2.4 px above it: room for the label, none for
   the air. */
const hoverPos = new Map([[HUB, { x: 100, y: 40, r: 8 }],
  ...ring.map((n, i) => [n.id, { x: 600 + (i % 2) * 20, y: 60 + i * 18, r: 0.5 }])]);
/* Degree runs against input order, so 'best connected first' is not 'first in'. */
const hoverDeg = new Map([[HUB, 60], ...ring.map((n, i) => [n.id, 1 + i])]);
const hoverPlan = (config, around = ring, positions = hoverPos, nodes = hoverNodes) =>
  G.labelPlan({
  config, k: 1, hoveredId: HUB, rootId: null, measure, nodes, positions,
  degree: hoverDeg, depth1: new Set(), width: 1440, height: 900,
  neighbours: new Map([[HUB, new Set(around.map((n) => n.id))]]), inkFor: () => null });
const wbHover = hoverPlan(G.VIEW_CONFIGS.workbench).filter((l) => l.id !== HUB);
const cap = G.hubBudget(1440, 900);
ok(wbHover.length > 0 && wbHover.length <= cap,
   `Workbench hover: at most ${cap} neighbours named (${wbHover.length})`);
ok(wbHover.every((l) => Number(l.text.split(" ")[1]) >= 60 - 2 * cap),
   "the best-connected neighbours, not the first that fit");
const ys = wbHover.map((l) => [l.y0, l.y1]).sort((x, y) => x[0] - y[0]);
ok(wbHover.length > 1 && ys.every((b, i) => i === 0 || b[0] - ys[i - 1][1] >= G.LENS_LABEL_PAD),
   `crowded: 4 px of air between the named neighbours (${JSON.stringify(ys)})`);
eq(G.HOVER_CAP_FROM, 48, "hover is count-capped past 48 lit neighbours");
/* 14 px apart: the 12 px labels of low-degree neighbours fit with 2 px between
   them, not with the air. */
const tight = new Map([[HUB, { x: 100, y: 40, r: 8 }],
  ...ring.map((n, i) => [n.id, { x: 600 + (i % 2) * 20, y: 60 + i * 14, r: 0.5 }])]);
/* #203 design review M1 and m1: a 20-neighbour hub is neither count-capped nor
   given the air: below HOVER_CAP_FROM a hover names every neighbour that fits. */
const twenty = ring.slice(0, 20);
const twentyIds = new Set(twenty.map((n) => n.id));
const fewLit = hoverPlan(G.VIEW_CONFIGS.workbench, twenty, tight)
  .filter((l) => twentyIds.has(l.id));
eq(fewLit.length, 20, "20 neighbours: all named, no cap and no air");
/* The boundary: exactly HOVER_CAP_FROM neighbours is not capped, one more is. */
const named = (n) => {
  const ids = new Set(ring.slice(0, n).map((x) => x.id));
  return hoverPlan(G.VIEW_CONFIGS.workbench, ring.slice(0, n), tight)
    .filter((l) => ids.has(l.id)).length;
};
ok(named(48) > cap && named(49) <= cap, `48 not capped (${named(48)}), 49 capped (${named(49)})`);
/* #203 code review M1: zoomed in on the 60-neighbour hub, 5 of them on screen
   (input.nodes is what is on screen): not crowded, so no air, all 5 named. */
const inFrame = [hoverNodes[0], ...ring.slice(0, 5)];
const zoomed = hoverPlan(G.VIEW_CONFIGS.workbench, ring, tight, inFrame)
  .filter((l) => l.id !== HUB);
eq(zoomed.length, 5, "zoomed in: every on-screen neighbour of a big hub is named");
const localHover = hoverPlan(G.VIEW_CONFIGS.local).filter((l) => l.id !== HUB).length;
ok(localHover > cap, `an unbudgeted view (Local) is not capped (${localHover} named)`);

if (failures.length) { console.log(failures.join("\n")); process.exit(1); }
console.log("ok");
"""


def test_the_lens_edge_cap_and_subject_air(tmp_path: Path) -> None:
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
