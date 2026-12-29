/* FT-02. Only the complete, authorized graph can answer questions about
   omitted partners. Never send note IDs, titles or source values in this URL. */
import { derivedLine } from "/static/graph_model.js";
import * as W from "/static/workbench_model.js";

export function scoreRequest({ graph, filters }, lens, id) {
  const revision = graph.meta.revision;
  const selected = id ? graph.nodes.findIndex((node) => node.id === id) : null;
  requireValid(selected !== -1);
  const query = new URLSearchParams({
    revision, lens, show_unconnected: filters.showUnconnected ? "1" : "0",
  });
  if (selected !== null) query.set("selected", String(selected));
  for (const tier of filters.tiers) query.append("tier", tier);
  const remaining = new Set(filters.sources);
  graph.nodes.forEach(({ source }, index) => {
    if (source && remaining.delete(source)) query.append("source", String(index));
  });
  if (filters.sources.size && !query.has("source")) query.append("source", "missing");
  return { revision, lens, selected, path: "/api/graph/workbench?" + query };
}

const count = (n) => Number.isSafeInteger(n) && n >= 0;
const text = (s) => typeof s === "string";
const note = (id) => text(id) && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(id);
// Mirror the graph route's evidence allowlist before passing any fields
// to the same derived-link formatter used by the canvas.
function validEvidence(value) {
  return value === undefined || (value !== null && typeof value === "object"
    && !Array.isArray(value) && Object.entries(value).every(([key, n]) =>
      (key === "shared_count" && count(n)) || (key === "day_delta" && (n === 0 || n === 1))));
}

const derived = (edge) => (edge.rule === null || text(edge.rule))
  && (edge.weight === null || Number.isFinite(edge.weight))
  && validEvidence(edge.evidence);

function requireValid(ok) {
  if (!ok) throw new Error("Invalid Workbench response");
}

function diagnostics(d, id) {
  if (!id) {
    requireValid(d === null);
    return null;
  }
  requireValid(d && [d.incoming, d.outgoing, d.derived, d.more].every(count)
    && typeof d.low === "boolean" && Array.isArray(d.relations)
    && d.relations.length <= W.STRONG_RELATIONS_MAX);
  const seen = new Set([id]);
  const relations = d.relations.map((r) => {
    requireValid(r && note(r.id) && !seen.has(r.id) && text(r.title));
    seen.add(r.id);
    const written = r.kind === "written";
    requireValid(written ? typeof r.mutual === "boolean" : r.kind === "derived" && derived(r));
    const line = written ? (r.mutual ? "written link, both ways" : "written link") : derivedLine(r);
    return { id: r.id, title: r.title, line };
  });
  return { ...d, relations, issues: W.issuesOf(id, d) };
}

function ranking(result, budgeted) {
  const { ranked_count: total, ranked } = result;
  requireValid(Array.isArray(ranked) && (budgeted ? count(total) : total === null)
    && ranked.length === Math.min(total || 0, W.LENS_EDGE_BUDGET));
  const keys = new Set();
  for (const e of ranked) {
    requireValid(e && e.kind === "derived" && derived(e) && note(e.src) && note(e.dst)
      && e.src !== e.dst && text(e.src_title) && text(e.dst_title));
    keys.add(W.edgeKey(e));
  }
  requireValid(keys.size === ranked.length);
  return keys;
}

export function readScore(result, request, graph, shown) {
  const { revision, lens, selected } = request;
  requireValid(result && result.revision === revision && result.lens === lens
    && result.selected === selected && count(result.visible_nodes) && count(result.visible_edges));
  const id = selected === null ? null : graph.nodes[selected].id;
  const d = diagnostics(result.diagnostics, id);
  const selectionLens = ["overview", "incoming", "outgoing"].includes(lens);
  const dims = !selectionLens || id !== null;
  const budgeted = !selectionLens && !(lens === "missing" && id);
  const ranked = ranking(result, budgeted);
  const { matches, lit_nodes: indices } = result;
  const lit = new Set();
  if (dims) {
    requireValid(count(matches) && matches <= result.visible_nodes && Array.isArray(indices)
      && indices.length <= graph.nodes.length);
    for (const index of indices) {
      requireValid(count(index) && index < graph.nodes.length);
      lit.add(graph.nodes[index].id);
    }
    requireValid(lit.size === indices.length);
  } else requireValid(matches === null && indices === null);

  // Resolve membership by object identity once, outside the animation loop.
  const keep = new Set(shown.edges.filter((e) => e.kind === "derived" && ranked.has(W.edgeKey(e))));
  const node = (key) => !dims || lit.has(key);
  const edge = (e) => {
    if (!dims) return true;
    if (lens === "incoming") return e.kind !== "derived" && e.dst === id;
    if (lens === "outgoing") return e.kind !== "derived" && e.src === id;
    if (!budgeted) return e.src === id || e.dst === id;
    if (lens === "missing") return node(e.src) && node(e.dst);
    return e.kind === "derived" && (lens === "evidence"
      || (typeof e.weight === "number" && e.weight < W.LOW_CONFIDENCE_WEIGHT));
  };
  const strong = budgeted ? (e) => e.kind !== "derived" || keep.has(e) : null;
  const order = d ? new Map(d.relations.map((r, i) => [r.id, i])) : null;
  return { d, overlay: { node, edge, strong, order, ring: id, dims, matches } };
}
