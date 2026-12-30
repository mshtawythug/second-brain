/* Test and measurement snapshot. Never uploaded or persisted. */
import * as M from "/static/graph_model.js";

export function snapshot(s, toScreen, screenR, alphaOf, edgeLit) {
  const nodes = [];
  for (const n of s.drawn.nodes) {
    const sn = s.simNodes.get(n.id);
    if (!sn) continue;
    const p = toScreen(sn);
    const fill = M.nodeColour(n, { rootId: s.rootId, colourBy: s.colourBy,
      sourceColours: s.ranks, visited: s.visited, config: s.config }).fill;
    nodes.push({ id: n.id, x: p.x, y: p.y, r: screenR(sn), pinned: sn.fx != null, fill,
      alpha: alphaOf(n.id) });
  }
  /* "lens" and "strong" read as "on" (lit; `strong` says which a capped lens
     keeps); `alpha` is the alpha the last frame stroked
     (null for an edge it did not draw). */
  const strokes = s.strokes || new Map();
  const edges = s.drawn.edges.map((e) => {
    const lit = edgeLit(e);
    const style = strokes.get(e);
    const total = e.count ?? 1;
    const writtenCount = e.writtenCount ?? (e.kind === "wiki" || e.kind === "embed" ? 1 : 0);
    const derivedCount = e.derivedCount ?? (e.kind === "derived" ? 1 : 0);
    const paintedCount = s.focusOnly && lit !== "active" ? writtenCount : total;
    return { src: e.src, dst: e.dst, kind: e.kind, count: e.count,
      lit: lit === "lens" || lit === "strong" ? "on" : lit, strong: lit === "strong",
      writtenCount, derivedCount, paintedCount: style ? paintedCount : 0,
      paintKind: style ? M.paintKind(e) : null,
      alpha: style?.alpha ?? null, width: style?.width ?? null };
  });
  return { focusOnly: s.focusOnly, paintedEdges: strokes.size, state: s.state, fitZoom: s.fitZoom, unit: s.unit, cam: { ...s.cam }, draws: s.draws, nodes, edges, w: s.w, h: s.h,
    rootId: s.rootId, dpr: s.dpr, searchMatches: s.search ? [...s.search.matches] : null,
    labels: s.labels.map((l) => ({ id: l.id, text: l.text, alpha: l.alpha, hub: l.hub, leader: l.leader,
      style: l.subject ? "subject" : l.hub ? "hub" : "plain", size: l.size, weight: l.weight,
      inside: l.inside, ink: l.drawnInk, halo: l.halo, haloWidth: l.haloWidth,
      fill: l.fill || null,
      x0: l.x0, x1: l.x1, y0: l.y0, y1: l.y1 })),
    hoveredId: s.hoveredId, focusedId: s.focusedId, selectedId: s.selectedId,
    colours: { ...s.colours }, forces: forcesAsWired(s), autoFit: s.autoFit,
    lens: s.lens ? { ring: s.lens.ring, dims: s.lens.dims } : null };
}

/* What the simulation was actually given (2.11a GI:1036-1043), read back from
   d3's accessors on one node and one link, for the browser suite. */
function forcesAsWired(s) {
  if (!s.sim) return null;
  const node = s.simNodes.values().next().value || { r: 2 };
  const f = (name) => s.sim.force(name);
  const links = f("link").links();
  const radial = f("radial");
  return {
    charge: f("charge").strength()(node),
    centre: f("center").strength(),
    linkCount: links.length,
    linkDistance: links.length ? f("link").distance()(links[0]) : null,
    collideIterations: f("collide").iterations(),
    collideRadius: f("collide").radius()(node) === node.r,
    radial: radial ? { radius: radial.radius()(node), strength: radial.strength()(node) } : null,
  };
}
