/* A Local expansion joins two rooted responses. Neither the active note nor
   the currently drawn subset determines membership or the budget. */
const NODE_CAP = 400;
const EDGE_CAP = 4000;
const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
const RULES = new Set(["shared_thread", "shared_participant", "same_day_participant"]);
const GLOBAL_FIELDS = [
  "communities", "revision", "lens", "selected", "visible_nodes", "visible_edges",
  "matches", "lit_nodes", "ranked_count", "ranked", "diagnostics",
];
const text = v => typeof v === "string";
const optionalText = v => v === null || text(v);
const validId = v => text(v) && UUID.test(v);
const count = v => Number.isSafeInteger(v) && v >= 0;
const record = v => v !== null && typeof v === "object" && !Array.isArray(v);
const invalid = Object.freeze({ status: "invalid" });
const stale = Object.freeze({ status: "stale" });
const limit = kind => ({ status: "limit", kind });

function validReply(p, target) {
  return record(p) && p.root === target && p.depth === 1 && p.scope === "note"
    && p.derived_mode === "backbone" && !GLOBAL_FIELDS.some(key => key in p)
    && Array.isArray(p.nodes) && Array.isArray(p.edges)
    && p.nodes.length <= NODE_CAP && p.edges.length <= EDGE_CAP
    && count(p.total_nodes) && count(p.truncated_nodes) && count(p.truncated_edges)
    && p.total_nodes - p.truncated_nodes === p.nodes.length && count(p.hidden_derived)
    && typeof p.corpus_linked === "boolean" && typeof p.derived_built === "boolean";
}

function validBase(g, target) {
  if (!record(g) || !Array.isArray(g.nodes) || !Array.isArray(g.edges)
      || g.nodes.length > NODE_CAP || g.edges.length > EDGE_CAP || !record(g.meta)
      || !(g.byId instanceof Map) || !g.byId.has(target) || !validId(target)) return false;
  const m = g.meta;
  const base = m.expanded ? m.baseNodes : g.nodes.length;
  return m.scope === "note" && validId(m.root) && [1, 2, 3].includes(m.depth)
    && m.derivedMode === "backbone" && !("revision" in m || "communities" in g)
    && count(base) && base > 0 && base <= g.nodes.length
    && count(m.truncatedNodes) && count(m.truncatedEdges) && count(m.hiddenDerived)
    && count(m.totalNodes) && m.totalNodes - m.truncatedNodes === base
    && typeof m.corpusLinked === "boolean" && typeof m.derivedBuilt === "boolean";
}

// Match graph_model.normalise defaults only after checking the incoming shape.
// Ignore distance during overlap comparisons. Each query has a different root.
function fields(n, incoming) {
  if (!record(n) || !validId(n.id) || !text(n.title) || "community" in n
      || !["vault", "ingested"].includes(n.tier) || !optionalText(n.source)
      || !optionalText(n.folder) || !optionalText(n.date)
      || !Array.isArray(n.tags) || !n.tags.every(text)) return null;
  const contentType = incoming ? n.content_type : n.contentType;
  if (!text(contentType)) return null;
  return {
    id: n.id, title: n.title || "Untitled", tier: n.tier, source: n.source,
    contentType, folder: n.folder ?? "/", tags: [...n.tags], date: n.date,
  };
}

// Only the two server-approved summary counters can cross into a new graph.
// An absent summary stays absent, distinct from a present empty one.
function cleanEdge(e, ids) {
  if (!record(e) || !ids.has(e.src) || !ids.has(e.dst) || e.src === e.dst) return null;
  let { src, dst, kind } = e;
  if (kind === "wiki" || kind === "embed") {
    if ("rule" in e || "weight" in e || "evidence" in e) return null;
    return { src, dst, kind };
  }
  if (kind !== "derived" || !RULES.has(e.rule) || !Number.isFinite(e.weight)
      || e.weight < 0 || e.weight > 1) return null;
  if (src > dst) [src, dst] = [dst, src];
  const clean = { src, dst, kind, rule: e.rule, weight: e.weight };
  if ("evidence" in e) {
    const v = e.evidence;
    if (!record(v)) return null;
    const summary = {};
    if ("shared_count" in v) {
      if (!count(v.shared_count)) return null;
      summary.shared_count = v.shared_count;
    }
    if ("day_delta" in v) {
      if (![0, 1].includes(v.day_delta)) return null;
      summary.day_delta = v.day_delta;
    }
    clean.evidence = Object.freeze(summary);
  }
  return clean;
}

function distances(root, adjacency) {
  const queue = [root];
  const hops = new Map([[root, 0]]);
  for (const src of queue) {
    for (const dst of adjacency.get(src)) {
      if (hops.has(dst)) continue;
      hops.set(dst, hops.get(src) + 1);
      queue.push(dst);
    }
  }
  return hops;
}

export function mergeExpansion(current, payload, targetId) {
  if (!validBase(current, targetId) || !validReply(payload, targetId)) return invalid;
  const m = current.meta;
  const docs = new Map();
  const links = new Map();
  const adjacency = new Map();
  const addedIds = [];
  let addedEdges = 0;
  // IDs and direct paths are checked within each reply, never against the
  // union. Previous membership must not legitimize a dangling endpoint.
  for (const incoming of [false, true]) {
    const part = incoming ? payload : current;
    const ids = new Set();
    for (const raw of part.nodes) {
      const item = fields(raw, incoming);
      if (!item || ids.has(item.id)) return invalid;
      if (incoming && raw.distance !== (item.id === targetId ? 0 : 1)) return invalid;
      ids.add(item.id);
      if (docs.has(item.id)) {
        if (JSON.stringify(item) !== JSON.stringify(docs.get(item.id))) return stale;
      } else {
        docs.set(item.id, item);
        adjacency.set(item.id, []);
        if (incoming) addedIds.push(item.id);
      }
    }
    if (incoming && !ids.has(targetId)) return stale;
    if (!incoming && (!ids.has(m.root) || !ids.has(targetId))) return invalid;

    const direct = new Set([targetId]);
    for (const raw of part.edges) {
      const edge = cleanEdge(raw, ids);
      if (!edge) return invalid;
      const { src, dst, kind, rule } = edge;
      if (src === targetId) direct.add(dst);
      if (dst === targetId) direct.add(src);
      const key = [src, dst, kind, rule].join(":");
      if (links.has(key)) {
        if (JSON.stringify(links.get(key)) !== JSON.stringify(edge)) return stale;
        continue;
      }
      links.set(key, Object.freeze(edge));
      adjacency.get(src).push(dst);
      adjacency.get(dst).push(src);
      if (incoming) addedEdges++;
    }
    if (incoming && direct.size !== ids.size) {
      return payload.truncated_edges ? limit("edges") : invalid;
    }
  }
  if (docs.size > NODE_CAP) return limit("nodes");
  if (links.size > EDGE_CAP) return limit("edges");

  const hops = distances(m.root, adjacency);
  if (hops.size !== docs.size) return m.truncatedEdges ? limit("edges") : invalid;
  const nodes = Array.from(docs.values(), n => Object.freeze({ ...n, distance: hops.get(n.id) }));
  const meta = {
    scope: "note", root: m.root, depth: m.depth, derivedMode: "backbone",
    totalNodes: m.totalNodes, truncatedNodes: m.truncatedNodes, truncatedEdges: m.truncatedEdges,
    corpusLinked: m.corpusLinked, derivedBuilt: m.derivedBuilt, hiddenDerived: m.hiddenDerived,
    expanded: true, baseNodes: m.expanded ? m.baseNodes : current.nodes.length,
    expansionCapped: m.expansionCapped === true
      || payload.truncated_nodes > 0 || payload.truncated_edges > 0,
  };
  const graph = { nodes, edges: [...links.values()], byId: new Map(nodes.map(n => [n.id, n])), meta };
  return { status: "ok", graph, addedIds, addedEdges };
}
