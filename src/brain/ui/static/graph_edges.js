/* GS-12. Choose strokes after projection. Hidden links still participate in
   layout, search, counts and navigation. No client filter can widen scope. */
export const DENSITY_EDGES = 1500;
export const MIN_EDGE_ALPHA = 0.08;
const REFERENCE_AREA = 1440 * 810;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

// Only Global and Plain thin widths. Pixel ratio and manual zoom have no effect.
export function edgeBudget(config, width, height) {
  if (!config.linkChoices || !(width > 0 && height > 0) || !Number.isFinite(width * height)) {
    return null;
  }
  return Math.max(1, Math.floor(DENSITY_EDGES * width * height / REFERENCE_AREA));
}

export function paintKind(edge) {
  return edge.kind === "group" && edge.writtenCount === 0 ? "derived" : edge.kind;
}

export function paintEdges(edges, focusOnly, active, focus) {
  return edges.filter(e => {
    // A >20-use tag is never expanded by incidental hover (GS-10).
    if (e.collapsed && (e.dst !== focus || (focusOnly && active !== focus))) return false;
    if (!focusOnly || (active && (active === e.src || active === e.dst))) return true;
    return e.kind !== "tag" && paintKind(e) !== "derived";
  });
}

// Count the resting projection. Hover, search and focus reveal extra strokes
// only temporarily, and a mixed group crossing is one line.
export function listOffer(drawing, focusOnly) {
  const nodes = drawing.nodes.length;
  const lines = paintEdges(drawing.edges, focusOnly, null, null).length;
  return nodes > 1500 || lines > 5000 ? { nodes, lines } : null;
}

/* GS-00: the factor a dense drawing scales its edge alpha by, so 3,000 edges read
   as structure rather than a solid fill. 1 at or below DENSITY_EDGES drawn. */
export function densityFactor(drawnEdges, base, budget = null) {
  if (!Number.isFinite(drawnEdges) || drawnEdges <= 0 || !(base > 0)) return 1;
  return clamp(Math.sqrt((budget ?? DENSITY_EDGES) / drawnEdges), MIN_EDGE_ALPHA / base, 1);
}

/* Written links solid at the view's alpha; derived dashed [4,3], 0.5 px, 0.4
   (GI:1360-1393, 1963-1985). Plain turns the dashes off. With `drawnEdges`, a
   view's `densityAlpha` scales every edge ("all", Plain) or derived ones only
   ("derived", Global: written links are the ones the owner wrote). */
export function edgeStyle(edge, config, drawnEdges = null, budget = null) {
  const derived = paintKind(edge) === "derived" && !config.plain;
  const style = derived
    ? { token: "--graph-edge-derived", dash: [4, 3], width: 0.5, alpha: 0.4 }
    : { token: "--graph-edge", dash: null, width: 1, alpha: config.wikiAlpha };
  const scaled = config.densityAlpha === "all"
    || (config.densityAlpha === "derived" && paintKind(edge) === "derived");
  if (scaled && drawnEdges !== null) style.alpha *= densityFactor(drawnEdges, style.alpha, budget);
  if (budget && drawnEdges > 0) style.width *= clamp(Math.sqrt(budget / drawnEdges), 0.5, 1);
  return style;
}

// Nearest-rank P95. Use the filtered projection before suppressing strokes.
// A group crossing contributes one neighbour regardless of multiplicity.
export function hubCutoff(view, degree) {
  const values = view.nodes.filter(n => n.tier !== "tag").map(n => degree.get(n.id) || 0);
  values.sort((a, b) => a - b);
  return clamp(values[Math.ceil(values.length * 0.95) - 1] || 0, 6, 20);
}

/* An edge's look in its lit state ("strong": below). "active" (the hovered or focused node's links):
   accent, full strength, 1.5× width. "lens" (a Workbench lens lights it): the
   style's full alpha, never thinned by density, so what the lens is about stands
   out of a dense drawing. "on": density-scaled. "dim": density-scaled × EDGE_DIM. */
export const EDGE_DIM = 0.2;
/* "strong": a derived link a capped lens keeps (§2.7). A full-alpha 0.5 px dash
   did not stand out of the 9,650 fainter ones (PR #199 design review MAJOR), so it
   is heavier, longer-dashed and near-opaque, and drawn last (`layer`). Never the
   accent: that is the hovered node's. */
export const STRONG_EDGE = Object.freeze({ width: 1.5, alpha: 0.9, dash: Object.freeze([6, 3]) });
export function edgeLook(edge, config, drawnEdges, lit, budget = null, incidentHub = false) {
  if (lit === "strong") {
    return { ...edgeStyle(edge, config, null), ...STRONG_EDGE, dash: [...STRONG_EDGE.dash], layer: 1 };
  }
  const style = edgeStyle(edge, config, lit === "lens" || lit === "active" ? null : drawnEdges, budget);
  if (lit === "active") {
    if (budget) style.layer = 1;
    return { ...style, token: "--accent", alpha: 1, width: style.width * 1.5 };
  }
  if (lit === "dim") style.alpha *= EDGE_DIM;
  if (incidentHub && config.linkChoices && lit !== "lens") style.alpha *= 0.5;
  return style;
}
