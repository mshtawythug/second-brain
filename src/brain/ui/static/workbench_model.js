/* workbench_model.js — the Workbench's diagnostics and lenses, pure (U2-02, §2.7).
 *
 * Split out of graph_model.js (which reached its 800-line ceiling with GS-00):
 * per-node diagnostics over the post-filter graph, the ranked strong relations,
 * the six lenses and what an empty lens says. NO DOM, NO STORAGE, NO NETWORK; its
 * one import is graph_model.js's derivedLine, so a relation says no more than the
 * tooltip does. It lives directly under static/ (opted out of the js/* guards by
 * location) and is EXECUTED by node in tests/test_ui_graph_workbench_model.py.
 *
 * Citations (GI = v0.3.0 quartz/components/scripts/graph.inline.ts).
 */

import { derivedLine } from "/static/graph_model.js";

/* A derived edge under this weight is low confidence (GI:356-366, dead in v0.3.0
   because no weight reached the client; live now). The rule weights are fixed
   (vault/derived_links/rules.py: thread 1.0, same-day participant 0.7, shared
   participant 0.4), so only "shared participant" falls under it, and the issue
   says so. */
export const LOW_CONFIDENCE_WEIGHT = 0.5;
export const ISSUES = Object.freeze({
  noBacklinks: "no backlinks",
  noOutgoing: "no outgoing links",
  lowConfidence: "low-confidence relation (shared participant only)",
});
export const STRONG_RELATIONS_MAX = 5;

/* The lens rail, in v0.3.0's order and words (GI:886-893). */
export const LENSES = Object.freeze([
  ["overview", "Overview", "All useful relations"],
  ["incoming", "Incoming", "Who points here"],
  ["outgoing", "Outgoing", "What this references"],
  ["missing", "Missing", "Thin or unlinked nodes"],
  ["suspicious", "Suspicious", "Low-confidence edges"],
  ["evidence", "Evidence", "Derived relations"],
].map(([name, label, hint]) => Object.freeze({ name, label, hint })));

const isWritten = (e) => e.kind === "wiki" || e.kind === "embed";
const isLowConfidence = (e) => e.kind === "derived" && typeof e.weight === "number"
  && e.weight < LOW_CONFIDENCE_WEIGHT;

/* GI:334-385 over the post-filter graph. Written links (wiki, embed) count by
   direction; a derived edge is undirected in storage, so it is counted ONCE for
   each end, never as in- or outgoing (a recorded deviation: v0.3.0 counted it in
   the fence's direction). Relations are ranked, not v0.3.0's first eight (§2.7,
   PR-T design review M2): written partners first, linked both ways before one
   way, then the better-connected partner, then by title; then derived partners
   by weight. A partner appears once; `more` counts the ones past the first five. */
export function diagnostics(view) {
  const title = new Map(view.nodes.map((n) => [n.id, n.title]));
  const links = new Map(view.nodes.map((n) => [n.id, 0]));
  const acc = new Map(view.nodes.map((n) => [n.id, { incoming: 0, outgoing: 0, derived: 0,
    low: false, outTo: new Set(), inFrom: new Set(), strongest: new Map() }]));
  for (const e of view.edges) {
    const a = acc.get(e.src); const b = acc.get(e.dst);
    if (!a || !b) continue;
    links.set(e.src, links.get(e.src) + 1); links.set(e.dst, links.get(e.dst) + 1);
    if (isWritten(e)) {
      a.outgoing += 1; b.incoming += 1;
      a.outTo.add(e.dst); b.inFrom.add(e.src);
    } else if (e.kind === "derived") {
      for (const [self, other] of [[a, e.dst], [b, e.src]]) {
        self.derived += 1;
        const held = self.strongest.get(other);
        if (!held || weightOf(e) > weightOf(held)) self.strongest.set(other, e);
        if (isLowConfidence(e)) self.low = true;
      }
    }
  }
  const out = new Map();
  for (const [id, d] of acc) {
    const relations = rankRelations(d, { title, links });
    out.set(id, Object.freeze({
      incoming: d.incoming, outgoing: d.outgoing, derived: d.derived,
      issues: Object.freeze(issuesOf(id, d)),
      relations: Object.freeze(relations.slice(0, STRONG_RELATIONS_MAX)),
      /* The full order, for the canvas's lens labels (Workbench at scale). */
      order: Object.freeze(relations.map((r) => r.id)),
      more: Math.max(0, relations.length - STRONG_RELATIONS_MAX),
    }));
  }
  return out;
}

const weightOf = (e) => (typeof e.weight === "number" ? e.weight : -1);

export function issuesOf(id, d) {
  const issues = [];
  if (d.incoming === 0) issues.push(ISSUES.noBacklinks);
  if (d.outgoing === 0 && !id.startsWith("tag:")) issues.push(ISSUES.noOutgoing);
  if (d.low) issues.push(ISSUES.lowConfidence);
  return issues;
}

/* Match the full graph scorer across locales, including non-BMP titles. */
function compareTitles(left, right) {
  const a = left.normalize("NFC");
  const b = right.normalize("NFC");
  if (a === b) return 0;
  for (let i = 0; i < Math.min(a.length, b.length); i += 1) {
    const delta = a.codePointAt(i) - b.codePointAt(i);
    if (delta) return delta;
  }
  return a.length - b.length;
}

/* Each relation carries its own line: "written link" (or "…, both ways"), or the
   tooltip's derivedLine for the strongest derived edge, so the inspector says no
   more than the tooltip does (the rule alone when evidence is withheld). */
function rankRelations(d, { title, links }) {
  const byTitle = (x, y) => compareTitles(title.get(x), title.get(y)) || (x < y ? -1 : 1);
  const partners = new Set([...d.outTo, ...d.inFrom]);
  const mutual = (id) => d.outTo.has(id) && d.inFrom.has(id);
  const written = [...partners].sort((x, y) => Number(mutual(y)) - Number(mutual(x))
    || links.get(y) - links.get(x) || byTitle(x, y))
    .map((other) => ({ id: other, title: title.get(other), kind: "written",
      line: mutual(other) ? "written link, both ways" : "written link" }));
  const derived = [...d.strongest].filter(([other]) => !partners.has(other))
    .sort((x, y) => weightOf(y[1]) - weightOf(x[1]) || byTitle(x[0], y[0]))
    .map(([other, e]) => ({ id: other, title: title.get(other), kind: "derived",
      line: derivedLine(e) }));
  return [...written, ...derived];
}

/* What an empty lens says (PR-T design review m2); keyed by lens name. */
export const LENS_EMPTY = Object.freeze({
  incoming: "No written links point to this note.",
  outgoing: "This note links to no other note in view.",
  missing: "No thin or unlinked notes in view.",
  suspicious: "No low-confidence relations in view.",
  evidence: "No derived relations in view.",
});

/* GI:963-1000: which nodes and links a lens keeps lit; the rest are drawn at the
   hover fade. With nothing selected, the selection lenses light everything (as
   v0.3.0). The selected node stays lit in Incoming and Outgoing (it is what they
   are about), and Suspicious lights only the low-confidence links (v0.3.0 lit the
   selection's links there). An unknown lens lights everything: a lens only dims. */
export function lensActive(name, { view, diagnostics: diag, selectedId }) {
  const sel = selectedId && diag.has(selectedId) ? selectedId : null;
  const touches = (e) => e.src === sel || e.dst === sel;
  /* `dims` says whether the lens dims anything (the labels follow it); `matches`
     counts the notes it is about, so an empty lens can say so (PR-T design
     review m2). */
  const all = { node: () => true, edge: () => true, ring: sel, dims: false, matches: null,
    strong: null, more: 0 };
  /* The lenses about the selection (Overview, Incoming, Outgoing) count the notes
     beyond it; the lenses about a property of the notes (Missing, Suspicious,
     Evidence) count every note that has it, the selection included, so a lit,
     selected orphan never reads "No thin or unlinked notes" (code review round 2). */
  const count = (node, aboutSel) =>
    view.nodes.filter((n) => !(aboutSel && n.id === sel) && node(n.id)).length;
  const by = (node, edge, aboutSel = false) =>
    ({ node, edge, ring: sel, dims: true, matches: count(node, aboutSel), strong: null, more: 0 });
  /* The lenses about a property of the notes light derived links graph-wide;
     those are capped (lensEdgeCap). */
  const capped = (lens) => ({ ...lens, ...lensEdgeCap(view, name, lens.edge, sel) });
  const d = (id) => diag.get(id);
  if (name === "overview" || name === "incoming" || name === "outgoing") {
    if (!sel) return all;
    if (name === "overview") {
      const near = new Set([sel]);
      for (const e of view.edges) if (touches(e)) { near.add(e.src); near.add(e.dst); }
      return by((id) => near.has(id), touches, true);
    }
    const into = name === "incoming";
    const edge = (e) => isWritten(e) && (into ? e.dst === sel : e.src === sel);
    const lit = new Set([sel]);
    for (const e of view.edges) if (edge(e)) lit.add(into ? e.src : e.dst);
    return by((id) => lit.has(id), edge, true);
  }
  if (name === "missing") {
    const node = (id) => Boolean(d(id)) && (d(id).incoming === 0 || d(id).outgoing === 0);
    /* With a selection Missing lights the selection's links alone: not capped. */
    if (sel) return by(node, touches);
    return capped(by(node, (e) => node(e.src) && node(e.dst)));
  }
  if (name === "suspicious") {
    return capped(by((id) => Boolean(d(id)) && d(id).issues.includes(ISSUES.lowConfidence),
      isLowConfidence));
  }
  if (name === "evidence") {
    return capped(by((id) => Boolean(d(id)) && d(id).derived > 0, (e) => e.kind === "derived"));
  }
  return all;
}

/* The lens edge cap (§2.7, the WB-scale follow-up). Evidence and Suspicious, and
   Missing with nothing selected, light derived links across the whole graph; on a
   dense graph that drew the derived hairball back at full strength. So at most
   LENS_EDGE_BUDGET of the derived links a lens lights are kept, drawn in the
   kept-link style (graph_model.STRONG_EDGE):
   the selection's own first, then by weight, then the better-connected pair (the
   sum of the two ends' links in view), then a stable key. The rest stay lit but
   are drawn at the density alpha, and the status line counts them ("+N more
   lit"). Written links are never capped. A fixed number, not one scaled to the
   canvas, so the count read out does not change when the window does. */
export const LENS_EDGE_BUDGET = 40;
export const edgeKey = (e) => `${e.src}\u0000${e.dst}\u0000${e.kind}\u0000${e.rule || ""}`;

/* The derived links a capped lens lights, ranked without the selection (weight,
   pair, key), sorted once per shown graph and lens: hovering, which moves the
   selection, only re-picks (PR #199 code review). Keyed by the view object, which
   every render replaces. A capped lens's lit set does not depend on the selection
   (Missing with one is not capped), so the lens name is a sound key. */
const RANKED = new WeakMap();
function rankedLit(view, name, edge) {
  let byLens = RANKED.get(view);
  if (!byLens) { byLens = new Map(); RANKED.set(view, byLens); }
  if (byLens.has(name)) return byLens.get(name);
  const links = new Map();
  for (const e of view.edges) {
    links.set(e.src, (links.get(e.src) || 0) + 1);
    links.set(e.dst, (links.get(e.dst) || 0) + 1);
  }
  const ranked = view.edges.filter((e) => e.kind === "derived" && edge(e))
    .map((e) => ({ e, w: weightOf(e), pair: links.get(e.src) + links.get(e.dst), key: edgeKey(e) }))
    .sort((a, b) => b.w - a.w || b.pair - a.pair || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))
    .map((x) => x.e);
  byLens.set(name, ranked);
  return ranked;
}

/* The kept links are held by identity (the canvas draws the same
   edge objects: graph_model.visible filters, never copies, them), so the per-frame
   test is a Set lookup with no key to build (PR #199 security review). */
function lensEdgeCap(view, name, edge, sel) {
  const ranked = rankedLit(view, name, edge);
  if (ranked.length <= LENS_EDGE_BUDGET) return { strong: null, more: 0 };
  const keep = new Set();
  if (sel) {
    for (const e of ranked) {
      if (keep.size >= LENS_EDGE_BUDGET) break;
      if (e.src === sel || e.dst === sel) keep.add(e);
    }
  }
  for (const e of ranked) {
    if (keep.size >= LENS_EDGE_BUDGET) break;
    keep.add(e);
  }
  return { strong: (e) => e.kind !== "derived" || keep.has(e), more: ranked.length - LENS_EDGE_BUDGET };
}

/* What the status line says about a capped lens (empty when nothing is capped). */
export function lensCapText(lens) {
  return lens && lens.more > 0
    ? `Strongest ${LENS_EDGE_BUDGET} derived links shown; +${lens.more.toLocaleString("en-US")} more lit.`
    : "";
}
