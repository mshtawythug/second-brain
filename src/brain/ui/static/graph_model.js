/* graph_model.js — the graph's rules, pure (U2-02, spec §2.4, §2.5).
 *
 * Every rule the Graph tab (and, from PR-U, the rail card) draws by: the view
 * configurations ported from v0.3.0, the chip filters and orphan hiding,
 * degree, radius, recency, colour, the label plan with collision culling,
 * search, the G14 derived-relation line, keyboard traversal and the visited
 * list. NO DOM, NO STORAGE, NO NETWORK. Imports only label geometry
 * and community projection helpers. It lives directly under
 * static/ (opted out of the js/* guards by location) and is EXECUTED by node in
 * tests/test_ui_graph_model.py, which is better coverage than any source
 * assertion. The tab reads and writes localStorage and passes the visited list
 * in; the renderer resolves the colour TOKENS this returns to CSS values.
 *
 * Citations (GI = v0.3.0 quartz/components/scripts/graph.inline.ts) are kept so
 * a later reader can check each value against the graph the owner remembered.
 */
import { overviewLabels } from "/static/graph_detail.js";
import { communitiesOf } from "/static/overview_model.js";
import { boxTouchesDisc, discGrid, fitLabelStart, fitTitle, hubLabels, truncate } from "/static/graph_labels.js";

/* The label text (cuts, the hubs' distinct labels) is graph_labels.js's (GS-00b);
   these names stay importable from here. */
export { HUB_LABEL_MAX, hubLabels, truncate, truncateMiddle } from "/static/graph_labels.js";

/* §2.5, value by value. `labelNeighbours` is the owner ruling ("only the centre
   is labelled"): the rail card and Local label the root and every depth-1
   neighbour at rest, at full opacity. `restingAlpha` multiplies a resting non-hub
   label's zoom opacity: v0.3.0's 0.15 (GI:1420-1444) is kept for Plain only;
   Global and Workbench rest at 0.6 (coordinator ruling 2026-12-25, design M1:
   0.15 was about 1.2:1 and unreadable; parity is for features, not for
   unreadable labels), never below `restingFloor` while the zoom opacity
   allows it. Collision culling still thins them.
   GS-00 (owner-directed, spec §2.5/§2.6 rulings): Global's radius ceiling drops to
   12 (24 px) and its hub labels to 1.3×; `hubBudget` labels only the top-k nodes
   by degree, truncated like every resting label; `densityAlpha` thins edges by
   how many are drawn; Plain hides orphans and draws tag nodes per `tagsDefault`.
   The Workbench-at-scale follow-up gives the Workbench the same scale settings;
   a lens still names its selection and the notes it lights in full. */
const view = (values) => Object.freeze(values);
/* The rail card (PR-U, §2.5 ruling): readable labels and a fit that fills the card. */
export const RAIL_FONT_SIZE = 0.9;
export const RAIL_FIT_MAX_ZOOM = 2;
export const VIEW_CONFIGS = Object.freeze({
  rail: view({
    name: "rail", depth: 1, scale: 1.1, repel: 0.5, centre: 0.3, linkDistance: 30,
    radial: false, hideUnconnected: false, recency: true, search: true, chips: false,
    radiusMult: 1, radiusExp: 0.5, radiusCeil: 10, hubThreshold: 6, hubLabelMult: 1.3,
    labelMax: 30, fontSize: RAIL_FONT_SIZE, opacityScale: 1, wikiAlpha: 1,
    labelNeighbours: true, restingAlpha: 1, restingFloor: 0, plain: false, tagNodes: false,
    /* PR-U (owner scale, coordinator ruling): every depth-1 neighbour is still
       named at rest (§2.6), but at depth 2-3 only the top-k hubs past depth 1 are,
       and derived edges thin by count, so a hub's card stays calm. */
    hubBudget: true, densityAlpha: "derived",
    /* PR-U (§2.5): hub names at 1.3x (1.7x spans half the card); font 0.9, as 0.6 is
       7.2 px; the fit may zoom to 2x to fill the card, but discs stop growing at 1x,
       and 14 px stay free over and under the nodes for names. */
    fitMaxZoom: RAIL_FIT_MAX_ZOOM, fitLabelRoom: 14, discZoomMax: 1, anchorRoot: true,
  }),
  local: view({
    name: "local", depth: 1, scale: 1.1, repel: 3.0, centre: 0.05, linkDistance: 240,
    radial: false, hideUnconnected: true, recency: true, search: true, chips: true,
    radiusMult: 2.5, radiusExp: 0.85, radiusCeil: 25, hubThreshold: 6, hubLabelMult: 1.7,
    labelMax: 10, fontSize: 1.0, opacityScale: 6, wikiAlpha: 0.3,
    labelNeighbours: true, restingAlpha: 1, restingFloor: 0, plain: false, tagNodes: false,
  }),
  global: view({
    name: "global", depth: null, scale: 0.9, repel: 4.5, centre: 0.05, linkDistance: 280,
    radial: true, hideUnconnected: true, recency: false, search: true, chips: true,
    radiusMult: 2, radiusExp: 0.85, radiusCeil: 12, hubThreshold: 12, hubLabelMult: 1.3,
    labelMax: 20, fontSize: 1.0, opacityScale: 6, wikiAlpha: 0.25,
    labelNeighbours: false, restingAlpha: 0.6, restingFloor: 0.5, plain: false, tagNodes: false,
    hubBudget: true, densityAlpha: "derived", linkChoices: true,
  }),
  workbench: view({
    name: "workbench", depth: null, scale: 0.9, repel: 4.5, centre: 0.05, linkDistance: 280,
    radial: true, hideUnconnected: false, recency: false, search: true, chips: true,
    radiusMult: 2, radiusExp: 0.85, radiusCeil: 12, hubThreshold: 8, hubLabelMult: 1.3,
    labelMax: 20, fontSize: 1.0, opacityScale: 6, wikiAlpha: 0.25,
    labelNeighbours: false, restingAlpha: 0.6, restingFloor: 0.5, plain: false, tagNodes: false,
    derivedDefault: "all", /* GS-00: diagnostics request all links, subject to caps (research §7) */
    /* Workbench at scale: Global's GS-00 values. Derived-only density alpha: the
       written links are few (327 of 10,017 on the clique fixture) and are the
       ones the owner wrote; the R2 hairball is the derived ones. */
    hubBudget: true, densityAlpha: "derived",
  }),
  /* "stock" (GI:396,518-543): monochrome with search and chips; tag nodes available but
     off by default, orphans hidden (GS-00 rulings: at corpus scale the stock
     defaults drew 2,443 nodes and 21,862 edges). */
  plain: view({
    name: "plain", depth: null, scale: 0.9, repel: 4.5, centre: 0.05, linkDistance: 280,
    radial: true, hideUnconnected: true, recency: false, search: true, chips: true,
    radiusMult: 1, radiusExp: 0.5, radiusCeil: 10, hubThreshold: null, hubLabelMult: 1.5,
    labelMax: 20, fontSize: 0.6, opacityScale: 1, wikiAlpha: 1,
    labelNeighbours: false, restingAlpha: 0.15, restingFloor: 0, plain: true, tagNodes: true,
    hubBudget: true, densityAlpha: "all", linkChoices: true, tagsDefault: "off",
  }),
});

export const ZOOM_EXTENT = Object.freeze([0.25, 4]);   /* GI:1844-1889 */
export const FIT_PADDING = 0.12;                       /* GI:1904-1933 */
export const FIT_MAX_ZOOM = 1;
export const PRESETTLE_TICKS = 300;                    /* GI:1054 */
export const LABEL_BASE_PX = 12;
export const VISITED_MAX = 500;
const LABEL_GAP = 3;                                   /* GI:177: y + r + 3 */
/* Workbench at scale (PR #193 design review): the lens subject's label is one step
   over a hub's (and bold, in --accent: graph_canvas.js); the subject's ring and the
   hovered/focused disc are a hard keep-out for every other label (the disc, the
   ring drawn at r + 3 and 3 px wide, and a margin); full-title lens labels keep
   LENS_LABEL_PAD of vertical air between them when the lens lights more notes
   than it may name. */
export const SUBJECT_LABEL_STEP = 1.15;
export const SUBJECT_WEIGHT = 700;   /* measured at this weight too: it is drawn bold */
/* A hub's label is drawn semibold, a plain one regular. labelPlan measures every
   label at the weight it hands the canvas to draw with (GS-00b: hubs were
   measured at 400 and drawn at 600, so their boxes were too narrow). */
export const HUB_WEIGHT = 600;
export const LABEL_WEIGHT = 400;
export const KEEP_OUT_PAD = 6;
export const LENS_LABEL_PAD = 4;
/* A hovered node's lit neighbours are count-capped only past this many (NIT-A,
   #203 design review M1): 3 × the largest hub budget, and fixed, so a resize
   does not change which names a hover shows. */
export const HOVER_CAP_FROM = 48;
/* Clear space on every side of the lens subject's label (lens-cap PR). */
export const SUBJECT_LABEL_AIR = 8;
/* A label drawn INSIDE a node has no halo, so its ink must stand on the node's own
   fill: WCAG's 4.5:1 for text. When neither ink reaches it, the label goes below. */
export const INSIDE_LABEL_CONTRAST = 4.5;
/* GS-00 label budget: k = clamp(⌊canvas area / 90,000⌋, 6, 16) hubs are labelled
   (≈11 at 1440×900); a hub's label fades with zoom but never below 0.7. */
export const HUB_BUDGET_AREA = 90_000;
export const HUB_BUDGET_MIN = 6;
export const HUB_BUDGET_MAX = 16;
export const HUB_LABEL_FLOOR = 0.7;
/* A budgeted view fades its resting non-hub labels in across this band of ZOOM
   opacity: none below 0.40, full from 0.50 (design review MINOR-1, so at fit only
   hubs are labelled; GS-00b NIT-6, a ramp, not a one-step jump from 7 labels to
   ~300). Ramping on the zoom opacity, not the final alpha, keeps Plain's resting
   0.15 (M1 ruling) once zoomed in. */
export const BUDGET_REST_RAMP = Object.freeze([0.4, 0.5]);
/* GS-00b NIT-1: while a node is hovered or focused, an unlit budgeted hub's label
   drops to this share of its resting alpha, so the lit neighbourhood leads. */
export const HOVER_HUB_DIM = 0.25;
/* GS-00b NIT-2: the hover tooltip lists at most this many relations, then "+N more". */
export const TOOLTIP_RELATIONS_MAX = 8;
/* GS-00 edge density: alpha = base × clamp(√(1,500 / drawn edges), 0.08 / base, 1). */
export const DENSITY_EDGES = 1500;
export const MIN_EDGE_ALPHA = 0.08;
/* GS-00 Plain "Tags" chip: Off · Small (tags on 2-20 notes) · All. */
export const TAG_MODES = Object.freeze(["off", "small", "all"]);
export const TAG_SMALL_MIN = 2;
export const TAG_SMALL_MAX = 20;
const DAY_MS = 86_400_000;

export class MalformedGraphError extends Error {}

const isStr = (v) => typeof v === "string";

/* The wire shape (§2.3) → { nodes, edges, byId, meta }. Fails closed on a shape
   it does not recognise (the tab says "The graph could not be drawn."); an edge
   whose endpoint is not in the payload is dropped, never drawn to nowhere. */
export function normalise(payload) {
  if (!payload || !Array.isArray(payload.nodes) || !Array.isArray(payload.edges)) {
    throw new MalformedGraphError("not a graph payload");
  }
  const communities = communitiesOf(payload);
  const byId = new Map();
  const nodes = payload.nodes.map((raw) => {
    if (!raw || !isStr(raw.id) || !isStr(raw.title)) {
      throw new MalformedGraphError("a node without an id or a title");
    }
    const node = Object.freeze({
      id: raw.id,
      ...(communities ? { community: raw.community } : {}),
      title: raw.title || "Untitled",
      tier: raw.tier === "ingested" ? "ingested" : "vault",
      source: isStr(raw.source) ? raw.source : null,
      contentType: isStr(raw.content_type) ? raw.content_type : null,
      folder: isStr(raw.folder) ? raw.folder : "/",
      tags: Array.isArray(raw.tags) ? raw.tags.filter(isStr) : [],
      date: isStr(raw.date) ? raw.date : null,
      distance: Number.isInteger(raw.distance) ? raw.distance : null,
    });
    byId.set(node.id, node);
    return node;
  });
  const edges = [];
  for (const raw of payload.edges) {
    if (!raw || !byId.has(raw.src) || !byId.has(raw.dst) || raw.src === raw.dst) continue;
    const kind = ["wiki", "embed", "derived"].includes(raw.kind) ? raw.kind : "wiki";
    const edge = { src: raw.src, dst: raw.dst, kind };
    if (kind === "derived") {
      edge.rule = isStr(raw.rule) ? raw.rule : null;
      edge.weight = typeof raw.weight === "number" ? raw.weight : null;
      if (raw.evidence && typeof raw.evidence === "object") edge.evidence = raw.evidence;
    }
    edges.push(Object.freeze(edge));
  }
  const meta = {
    scope: isStr(payload.scope) ? payload.scope : "all",
    root: isStr(payload.root) ? payload.root : null,
    depth: Number.isInteger(payload.depth) ? payload.depth : null,
    totalNodes: Number.isInteger(payload.total_nodes) ? payload.total_nodes : nodes.length,
    truncatedNodes: Number.isInteger(payload.truncated_nodes) ? payload.truncated_nodes : 0,
    truncatedEdges: Number.isInteger(payload.truncated_edges) ? payload.truncated_edges : 0,
    corpusLinked: payload.corpus_linked !== false,
    derivedBuilt: payload.derived_built !== false,
    derivedMode: ["strong", "all"].includes(payload.derived_mode) ? payload.derived_mode : "backbone",
    hiddenDerived: Number.isInteger(payload.hidden_derived) && payload.hidden_derived > 0
      ? payload.hidden_derived : 0,
  };
  // Revision is optional. Keep the existing shape for complete and rooted graphs.
  if (!meta.root && meta.derivedMode === "all" && (meta.truncatedEdges > 0 || meta.truncatedNodes > 0)
      && isStr(payload.revision) && /^[0-9a-f]{64}$/.test(payload.revision)) {
    meta.revision = payload.revision;
  }
  return { nodes, edges, byId, meta, ...(communities ? { communities } : {}) };
}

/* The chip rules (GI:188-224, 764-832): an empty set is no filter, a node
   missing the field passes, and orphans are hidden LAST, after the chips, so a
   note whose only partner was filtered out disappears with it. Plain mode
   adds tag nodes (GI:697-710) per `filters.tags` (Off · Small ·
   All, default `config.tagsDefault`), and hides orphans like Global (GS-00).
   Two exceptions to orphan hiding (§2.12): a corpus with no links at all is drawn
   as its nodes, as dots, and a rooted view never hides its own root (an isolated
   note shows the lone node, as the rail card does, §2.8). */
export function visible(graph, filters, config) {
  const meta = graph.meta || {};
  const tiers = filters.tiers || new Set();
  const sources = filters.sources || new Set();
  const showUnconnected = filters.showUnconnected !== false || meta.corpusLinked === false;
  let nodes = graph.nodes.filter((n) => (tiers.size === 0 || tiers.has(n.tier))
    && (sources.size === 0 || n.source === null || sources.has(n.source)));
  const kept = new Set(nodes.map((n) => n.id));
  let edges = graph.edges.filter((e) => kept.has(e.src) && kept.has(e.dst));
  const tagMode = tagModeOf(filters, config);
  if (tagMode !== "off") {
    const uses = new Map();
    for (const n of nodes) for (const tag of new Set(n.tags)) uses.set(tag, (uses.get(tag) || 0) + 1);
    // The layout reserves a position for hubs even in Small. A chip may
    // bring them below the threshold without moving any other nodes.
    const shown = (tag) => tagMode === "all"
      || (uses.get(tag) >= TAG_SMALL_MIN && (filters.layout || uses.get(tag) <= TAG_SMALL_MAX));
    const tagNodes = new Map();
    const tagEdges = [];
    for (const n of nodes) {
      for (const tag of new Set(n.tags)) {
        if (!shown(tag)) continue;
        const id = `tag:${tag}`;
        const hub = uses.get(tag) > TAG_SMALL_MAX;
        if (!tagNodes.has(id)) {
          const title = hub ? `#${tag} · ${uses.get(tag)}` : `#${tag}`;
          tagNodes.set(id, Object.freeze({ id, title, tier: "tag", hub, source: null,
            contentType: null, folder: "/", tags: [], date: null, distance: null }));
        }
        tagEdges.push(Object.freeze({ src: n.id, dst: id, kind: "tag", collapsed: hub }));
      }
    }
    nodes = [...nodes, ...tagNodes.values()];
    edges = [...edges, ...tagEdges];
  }
  if (!showUnconnected) {
    const linked = new Set();
    for (const e of edges) { linked.add(e.src); linked.add(e.dst); }
    if (meta.root) linked.add(meta.root);
    nodes = nodes.filter((n) => linked.has(n.id));
  }
  return { nodes, edges };
}

/* The tag policy in force: "off" outside a tag-node view, else the filter's mode
   when it is a known one, else the view's `tagsDefault` (Plain: "off"). */
export function tagModeOf(filters, config) {
  if (!config.tagNodes) return "off";
  const asked = filters && filters.tags;
  if (TAG_MODES.includes(asked)) return asked;
  return config.tagsDefault;
}

/* Incident links per node over the VISIBLE graph (post-filter, as v0.3.0). */
export function degree(view) {
  const out = new Map(view.nodes.map((n) => [n.id, 0]));
  for (const e of view.edges) {
    out.set(e.src, (out.get(e.src) || 0) + 1);
    out.set(e.dst, (out.get(e.dst) || 0) + 1);
  }
  return out;
}

export function adjacency(view) {
  const out = new Map(view.nodes.map((n) => [n.id, new Set()]));
  for (const e of view.edges) {
    if (out.has(e.src)) out.get(e.src).add(e.dst);
    if (out.has(e.dst)) out.get(e.dst).add(e.src);
  }
  return out;
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/* GI:245-268: 1 + clamp(1 − days/365, 0, 1); missing/invalid 1.0, future 2.0. */
export function recency(date, now) {
  if (!isStr(date)) return 1;
  const t = Date.parse(date);
  if (Number.isNaN(t)) return 1;
  return 1 + clamp(1 - (now - t) / DAY_MS / 365, 0, 1);
}

/* GI:1172-1200: clamp(2 + degree^exp, 2·mult, ceiling·mult) × recency. */
export function radius(deg, config, date = null, now = Date.now()) {
  const r = clamp(2 + Math.pow(deg, config.radiusExp), 2 * config.radiusMult,
    config.radiusCeil * config.radiusMult);
  return config.recency ? r * recency(date, now) : r;
}

/* `--source-1…8` to the eight most frequent sources (ties: first seen), the rest
   share `--source-other` (§2.11b row 26). */
export function sourceColours(nodes) {
  const counts = new Map();
  for (const n of nodes) if (isStr(n.source)) counts.set(n.source, (counts.get(n.source) || 0) + 1);
  const order = [...counts.entries()].map(([source, count], i) => ({ source, count, i }))
    .sort((a, b) => b.count - a.count || a.i - b.i);
  return new Map(order.map((o, i) => [o.source, i < 8 ? `--source-${i + 1}` : "--source-other"]));
}

/* GI:1149-1170. Tokens, not values: the renderer resolves them per theme. */
export function nodeColour(node, ctx) {
  if (node.tier === "tag") return { fill: "--paper", ring: "--ink-muted" };
  if (node.id === ctx.rootId) return { fill: "--accent", ring: null };
  if (node.tier === "group") return { fill: "--paper", ring: "--ink-muted" };
  if (ctx.config.plain) {
    return { fill: ctx.visited && ctx.visited.has(node.id) ? "--ink-muted" : "--graph-dim",
      ring: null };
  }
  if (ctx.colourBy === "source") {
    return { fill: (node.source && ctx.sourceColours.get(node.source)) || "--source-other",
      ring: null };
  }
  return { fill: node.tier === "ingested" ? "--tier-ingested" : "--tier-vault", ring: null };
}

/* GS-00: the factor a dense drawing scales its edge alpha by, so 3,000 edges read
   as structure rather than a solid fill. 1 at or below DENSITY_EDGES drawn. */
export function densityFactor(drawnEdges, base) {
  if (!Number.isFinite(drawnEdges) || drawnEdges <= 0 || !(base > 0)) return 1;
  return clamp(Math.sqrt(DENSITY_EDGES / drawnEdges), MIN_EDGE_ALPHA / base, 1);
}

/* Written links solid at the view's alpha; derived dashed [4,3], 0.5 px, 0.4
   (GI:1360-1393, 1963-1985). Plain turns the dashes off. With `drawnEdges`, a
   view's `densityAlpha` scales every edge ("all", Plain) or derived ones only
   ("derived", Global: written links are the ones the owner wrote). */
export function edgeStyle(edge, config, drawnEdges = null) {
  const derived = edge.kind === "derived" && !config.plain;
  const style = derived
    ? { token: "--graph-edge-derived", dash: [4, 3], width: 0.5, alpha: 0.4 }
    : { token: "--graph-edge", dash: null, width: 1, alpha: config.wikiAlpha };
  const scaled = config.densityAlpha === "all"
    || (config.densityAlpha === "derived" && edge.kind === "derived");
  if (scaled && drawnEdges !== null) style.alpha *= densityFactor(drawnEdges, style.alpha);
  return style;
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
export function edgeLook(edge, config, drawnEdges, lit) {
  if (lit === "strong") {
    return { ...edgeStyle(edge, config, null), ...STRONG_EDGE, dash: [...STRONG_EDGE.dash], layer: 1 };
  }
  const style = edgeStyle(edge, config, lit === "lens" ? null : drawnEdges);
  if (lit === "active") return { ...style, token: "--accent", alpha: 1, width: style.width * 1.5 };
  if (lit === "dim") return { ...style, alpha: style.alpha * EDGE_DIM };
  return style;
}

/* The legend names every colour in use and says what solid and dashed mean —
   the explanation the owner found missing. */
export function legendItems({ config, colourBy, nodes, edges, sourceColours: ranks, rootId }) {
  const items = [];
  const has = (pred) => nodes.some(pred);
  /* Only the link styles actually drawn (a "Derived link" row with no dashes on
     screen explained nothing). Without `edges` (older callers) both are listed. */
  const drawn = (pred) => !edges || edges.some(pred);
  if (rootId && has((n) => n.id === rootId)) items.push({ label: "Current note", swatch: "--accent" });
  if (config.plain) {
    items.push({ label: "Visited", swatch: "--ink-muted" }, { label: "Not visited", swatch: "--graph-dim" });
    if (config.tagNodes && has((n) => n.tier === "tag")) items.push({ label: "Tag", swatch: "--paper", ring: "--ink-muted" });
    items.push({ label: "Link", line: "solid" });
    return items;
  }
  if (colourBy === "source") {
    for (const [source, token] of ranks) {
      if (token !== "--source-other") items.push({ label: source, swatch: token });
    }
    const noSource = has((n) => !n.source);
    const overflow = has((n) => n.source && ranks.get(n.source) === "--source-other");
    if (noSource || overflow) {
      const label = noSource && overflow ? "Other or no source" : noSource ? "No source" : "Other";
      items.push({ label, swatch: "--source-other" });
    }
  } else {
    if (has((n) => n.tier === "vault")) items.push({ label: "Vault note", swatch: "--tier-vault" });
    if (has((n) => n.tier === "ingested")) items.push({ label: "Ingested note", swatch: "--tier-ingested" });
  }
  if (drawn((e) => e.kind !== "derived")) items.push({ label: "Written link", line: "solid" });
  if (drawn((e) => e.kind === "derived")) items.push({ label: "Derived link", line: "dashed" });
  return items;
}

/* G14 wording. With evidence absent (an edge with a confidential endpoint under
   titles-shown, bodies-withheld) the line is the rule name alone. */
const RULE_PHRASE = {
  shared_thread: () => "Same email thread",
  same_day_participant: () => "Same day with a shared participant",
  shared_participant: (ev) => {
    const n = ev && Number.isInteger(ev.shared_count) ? ev.shared_count : null;
    if (n === null) return "Shared participant";
    return `${n} shared participant${n === 1 ? "" : "s"}`;
  },
};
export function derivedLine(edge) {
  /* Own keys only: a rule named like an Object.prototype key ("constructor")
     is an unknown rule, never "[object Object]" (PR-T security review). */
  const phrase = Object.hasOwn(RULE_PHRASE, edge.rule) ? RULE_PHRASE[edge.rule] : null;
  if (!edge.evidence) return phrase ? phrase(null) : "Derived link";
  const text = phrase ? phrase(edge.evidence) : "Derived link";
  return typeof edge.weight === "number" ? `${text} · ${edge.weight.toFixed(2)}` : text;
}

/* GI:1311-1355: the node's title, then one line per derived relation,
   strongest first. Text only — the tab sets it with textContent. */
export function tooltipLines(graph, id) {
  const node = graph.byId.get(id);
  if (!node) return [];
  const lines = graph.edges
    .filter((e) => e.kind === "derived" && (e.src === id || e.dst === id))
    .map((e) => ({ e, other: graph.byId.get(e.src === id ? e.dst : e.src) }))
    .filter((x) => x.other)
    .sort((a, b) => (b.e.weight || 0) - (a.e.weight || 0)
      || a.other.title.localeCompare(b.other.title))
    .map((x) => `${x.other.title} — ${derivedLine(x.e)}`);
  if (lines.length <= TOOLTIP_RELATIONS_MAX) return [node.title, ...lines];
  const more = lines.length - TOOLTIP_RELATIONS_MAX;
  return [node.title, ...lines.slice(0, TOOLTIP_RELATIONS_MAX),
    `+${more.toLocaleString("en-US")} more`];
}

/* GI:1575-1590: max((k·opacityScale − 1)/3.75, 0), capped at 1. */
export function labelOpacity(k, config) {
  return clamp((k * config.opacityScale - 1) / 3.75, 0, 1);
}

export function isHub(deg, config) {
  return config.hubThreshold !== null && deg >= config.hubThreshold;
}

/* GS-00b NIT-6: 0 below the band, 1 above it, linear inside. */
export function restRamp(base) {
  const [lo, hi] = BUDGET_REST_RAMP;
  return clamp((base - lo) / (hi - lo), 0, 1);
}

/* GS-00: how many hubs a canvas of `width` × `height` CSS px labels. */
export function hubBudget(width, height) {
  const area = (width > 0 && height > 0) ? width * height : 0;
  return clamp(Math.floor(area / HUB_BUDGET_AREA), HUB_BUDGET_MIN, HUB_BUDGET_MAX);
}

/* The hubs a budgeted view labels: the top hubBudget() nodes by degree (ties by
   id), each at or above the view's hub threshold (1 where it has none). */
export function budgetHubs(deg, config, width, height) {
  const floor = config.hubThreshold === null ? 1 : config.hubThreshold;
  return new Set([...deg.entries()].filter(([, d]) => d >= floor)
    .sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))
    .slice(0, hubBudget(width, height)).map(([id]) => id));
}

/* The labels to draw this frame, in screen space, with no two overlapping.
   Priority (new, §2.6): hovered/focused > root (or, under a Workbench lens, the
   lens's selection) > neighbours of hovered and the notes a lens lights >
   depth-1 neighbours where the view labels them > hubs by degree > the rest >
   the notes a lens dims (placed last, so culled first, and faded); a label that
   would overlap one already placed is skipped for the frame. The work is split:
   labelScene (who is what), labelRanked (the order), labelAlpha, labelLook (text
   and size), labelSlot (where it goes, or nowhere). */
export function labelPlan(input) {
  if (input.overview) return overviewLabels(input);
  const scene = labelScene(input);
  const placed = [];
  let litNamed = 0;
  for (const { n, r: rk, d } of labelRanked(input, scene)) {
    if (scene.budget && rk === 6) continue;
    if (rk === 2 && litNamed >= scene.litCap) continue;
    const hub = scene.hubOf(n.id, d);
    const alpha = labelAlpha(rk, hub, scene);
    if (alpha <= 0.01) continue;
    const look = labelLook(n, rk, hub, input, scene);
    const slot = labelSlot(n, rk, hub, look, input, scene, placed);
    if (!slot) continue;
    placed.push({ id: n.id, text: look.text, alpha, hub, ink: look.ink, subject: look.isSubject,
      size: look.size, weight: look.weight, inside: look.inside, ...slot });
    if (rk === 2) litNamed += 1;
  }
  return placed;
}

/* Who is what this frame: the active (hovered/focused) node and its neighbours,
   the lens, its subject, the budget, the keep-out discs. */
function labelScene(input) {
  const { config, k, hoveredId, rootId, positions } = input;
  /* The keyboard-focused (or touch-selected) node is treated like the hovered one
     (gate 5: a sighted keyboard user sees where they are): full title, top
     priority, its neighbours lit, everything else faded. */
  const focusedId = input.focusedId || null;
  const activeId = hoveredId || focusedId;
  const deg = input.degree || new Map();
  const lit = activeId && input.neighbours ? input.neighbours.get(activeId) || new Set() : new Set();
  /* The Workbench lens (PR-T design review M1): the nodes a lens lights are
     named like the hovered node's neighbours, at full opacity; the ones it dims
     are placed last, so they are culled first, and faded. Hover and keyboard
     focus outrank the lens, as they do for the node colours. */
  const lensLit = !activeId && input.lensLit ? input.lensLit : null;
  /* Under a lens the subject is the lens's selection (its ring), not the open
     note: the ring is named in full and the root follows the lens like any other
     note (PR-T design review round 2, m7). */
  const subject = lensLit ? input.lensRing || null : rootId;
  /* GS-00: a budgeted view labels only its top-k hubs, truncated at rest, fading
     with zoom to HUB_LABEL_FLOOR; the full title is for hover, focus and root. */
  const budget = input.groupIds || (config.hubBudget ? budgetHubs(deg, config, input.width, input.height) : null);
  /* GS-00b: the budgeted hubs' distinct labels, from the whole drawn graph's titles
     (`input.allTitles`), so a hub panned off screen still keeps the others apart
     (code review L1). */
  const titles = input.allTitles || new Map(input.nodes.map((n) => [n.id, n.title]));
  const hubText = budget ? hubLabels(titles, [...budget]) : null;
  /* Workbench at scale: under a budget a lens names at most hubBudget() of the
     notes it lights, and none of the notes it dims. Its selection (rank 1) and
     hover/focus (rank 0) are never capped; hover names a lit note past the cap.
     The hovered or focused node's lit neighbours are capped the same way, best
     connected first, but only past HOVER_CAP_FROM: hovering a 151-link hub stacked
     every neighbour that fitted into one block (NIT-A, GS-00b design review), while
     a 20-link hub's names never crowded and are what hover is for (#203 design
     review M1). Past it they also keep the air once more are on screen than k;
     below it a hover is unchanged, air included (#203 design review m1). */
  const hubK = budget ? hubBudget(input.width, input.height) : Infinity;
  const hoverCapped = Boolean(activeId) && lit.size > HOVER_CAP_FROM;
  const litCap = lensLit || hoverCapped ? hubK : Infinity;
  /* The canvas hands the lens only what is on screen; a hover's `lit` is every
     neighbour, so a zoomed-in hover counts only the ones in input.nodes, which is
     what is on screen (#203 code review M1). The cap's threshold above counts them
     all, so a pan or zoom does not change which names it shows. */
  const litShown = lensLit ? lensLit.size
    : activeId ? input.nodes.filter((n) => lit.has(n.id)).length : 0;
  const keepOut = [lensLit ? subject : null, hoveredId, focusedId]
    .filter((id, i, all) => id && all.indexOf(id) === i && positions.has(id))
    .map((id) => ({ id, ...positions.get(id) }));
  return {
    config, activeId, deg, lit, lensLit, subject, budget, hubText, litCap, keepOut,
    base: labelOpacity(k, config),
    isActive: (id) => id === hoveredId || id === focusedId,
    hubOf: (id, d) => (budget ? budget.has(id) : isHub(d, config)),
    /* Air only when more is lit than can be named: a small lens (or a small
       neighbourhood) still names every lit note (PR-T design review M1). */
    crowded: (lensLit !== null || hoverCapped) && litShown > hubK,
    discs: discGrid(input.nodes, positions),
  };
}

/* The nodes on screen in placement order: by rank, then (under a lens, among the
   notes it lights) the subject's relation order (the inspector's STRONG
   RELATIONS order, passed in by workbench.js), then degree, then input order. */
function labelRanked(input, scene) {
  const { isActive, subject, lit, lensLit, config, deg } = scene;
  const depth1 = input.depth1 || new Set();
  const rank = (n) => {
    if (isActive(n.id)) return 0;
    if (subject && n.id === subject) return 1;
    if (lit.has(n.id)) return 2;
    if (lensLit) return lensLit.has(n.id) ? 2 : 6;
    if (config.labelNeighbours && depth1.has(n.id)) return 3;
    if (scene.hubOf(n.id, deg.get(n.id) || 0)) return 4;
    return 5;
  };
  const order = lensLit && input.lensOrder ? input.lensOrder : null;
  const orderOf = (id) => (order.has(id) ? order.get(id) : Infinity);
  const byOrder = (a, b) => (order && a.r === 2 ? orderOf(a.n.id) - orderOf(b.n.id) || 0 : 0);
  return input.nodes.filter((n) => input.positions.has(n.id))
    .map((n, i) => ({ n, i, r: rank(n), d: deg.get(n.id) || 0 }))
    .sort((a, b) => a.r - b.r || byOrder(a, b) || b.d - a.d || a.i - b.i);
}

/* A Workbench lens dims what it does not light (PR-T). The hovered node's (or
   the lens's) lit nodes are at 1, a budgeted hub among them too (GS-00 code
   review L2); a resting budgeted hub fades with zoom to HUB_LABEL_FLOOR, and to a
   quarter of that while a node is hovered or focused (GS-00b NIT-1). */
function labelAlpha(rk, hub, { base, budget, activeId, config }) {
  if (rk === 6) return base * 0.2;
  if (rk <= 3) return 1;
  if (hub) return budget ? Math.max(base, HUB_LABEL_FLOOR) * (activeId ? HOVER_HUB_DIM : 1) : 1;
  /* GS-00 (§2.6): a budgeted view labels only its hubs at fit; another resting
     label fades in across BUDGET_REST_RAMP of zoom opacity (GS-00b NIT-6). */
  const ramp = budget && rk === 5 ? restRamp(base) : 1;
  if (activeId) return base * 0.2 * ramp;
  /* The floor keeps a resting label at ≥3:1 at the phone's fitted zoom
     (design review of #179, M2) while the zoom fade still wins far out. */
  return Math.max(base * config.restingAlpha, Math.min(base, config.restingFloor)) * ramp;
}

/* The label's text, size and (for a hub drawn inside its disc) ink. */
function labelLook(n, rk, hub, input, scene) {
  const { config, budget, isActive, subject, lensLit } = scene;
  const { measure } = input;
  /* Under a budget the full title is for hover/focus, the subject (the lens's
     selection, or the root) and the notes a lens lights (Workbench at scale). */
  const full = budget
    ? isActive(n.id) || n.id === subject || (lensLit !== null && lensLit.has(n.id))
    : hub || isActive(n.id);
  const lensLabel = lensLit !== null && (rk === 1 || rk === 2);
  const isSubject = lensLit !== null && rk === 1;
  const size = LABEL_BASE_PX * config.fontSize * (isSubject
    ? Math.max(config.hubLabelMult, 1) * SUBJECT_LABEL_STEP : hub ? config.hubLabelMult : 1);
  /* GS-00b MINOR-5: a budgeted hub rests on its distinct, middle-cut label. */
  const rest = scene.hubText && scene.hubText.has(n.id)
    ? scene.hubText.get(n.id) : truncate(n.title, config.labelMax);
  let text = full ? n.title : rest;
  const weight = isSubject ? SUBJECT_WEIGHT : hub ? HUB_WEIGHT : LABEL_WEIGHT;
  /* Any label wider than the canvas is cut to fit it (PR #193 for the lens; GS-00b
     for a hovered hub's full title on a phone). */
  const fit = !full && scene.hubText && scene.hubText.has(n.id) ? fitLabelStart : fitTitle;
  if (input.width) text = fit(text, size, (s, z) => measure(s, z, weight), input.width - 4);
  const p = input.positions.get(n.id);
  const w = measure(text, size, weight);
  /* Inside its disc only when the whole label is on the canvas too: a hub at the
     edge takes the outside slot, which is slid back inside (GS-00b NIT-3). */
  const onCanvas = !input.width || (p.x - w / 2 >= 2 && p.x + w / 2 <= input.width - 2
    && (!input.height || (p.y - size / 2 >= 2 && p.y + size / 2 <= input.height - 2)));
  const ink = hub && !isSubject && w <= 2 * p.r - 2 && onCanvas && input.inkFor
    ? input.inkFor(n.id) : null;
  return { text, size, w, weight, ink, inside: ink !== null, isSubject,
    air: scene.crowded && (rk === 2 || (lensLabel && full)) ? LENS_LABEL_PAD : 0 };
}

/* Where a label goes: below its node (or inside a hub's disc), else above, else
   nowhere (null). Returns the box and the text's y. */
function labelSlot(n, rk, hub, look, input, scene, placed) {
  const { size, w, inside, air } = look;
  const p = input.positions.get(n.id);
  /* A label below a node near the canvas edge is slid back inside it (never cut
     at x = 0); a label inside its node stays centred on it. */
  const x = inside || !input.width ? p.x : clamp(p.x, w / 2 + 2, Math.max(w / 2 + 2, input.width - w / 2 - 2));
  const at = (y) => ({ x, y, x0: x - w / 2, x1: x + w / 2,
    y0: inside ? y - size / 2 : y, y1: inside ? y + size / 2 : y + size });
  /* The lens subject's label keeps SUBJECT_LABEL_AIR clear on every side, so a
     lit hub's bold name never stacks right under it (PR #193 design nit). */
  const clearOfLabels = (b) => !placed.some((o) => {
    const pad = o.subject ? Math.max(air, SUBJECT_LABEL_AIR) : air;
    const side = o.subject ? pad : 0;
    return !(b.x1 + side <= o.x0 || o.x1 <= b.x0 - side || b.y1 + pad <= o.y0 || o.y1 <= b.y0 - pad);
  });
  const keptOut = (b) => scene.keepOut.some((c) => c.id !== n.id && boxTouchesDisc(b, c, KEEP_OUT_PAD));
  const below = at(inside ? p.y : p.y + p.r + LABEL_GAP);
  /* A label that would overlap one already placed is skipped (§2.6). */
  if (!clearOfLabels(below)) return null;
  const blocked = keptOut(below);
  if (inside || !(blocked || scene.discs.hits(below, n.id))) return blocked ? null : below;
  /* A label written across another node's disc reads as that node's (design
     review m6), so it moves above its node when that slot is clear (design n3).
     If it is not, the label is culled, except for the labels the owner asked to
     always see: the hovered/focused node, the root, the active node's
     neighbours, the depth-1 neighbours the rail and Local label (§2.6 ruling)
     and hubs, which keep the below slot. The keep-out discs (the lens subject's
     ring, the hovered/focused node) exempt no one: a label crossing one moves
     above, and is culled when that slot crosses one too. */
  const above = at(p.y - p.r - LABEL_GAP - size);
  const aboveFree = clearOfLabels(above) && !keptOut(above);
  const exempt = rk <= 3 || hub;
  if (aboveFree && !scene.discs.hits(above, n.id)) return above;
  if (blocked) return aboveFree && exempt ? above : null;
  return exempt ? below : null;
}

/* WCAG 2 relative luminance and contrast ratio over sRGB [r, g, b] in 0-255. */
function luminance(rgb) {
  const lin = (c) => { const v = c / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2]);
}
export function contrastRatio(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/* The ink for a label inside a node of colour `fill`: the candidate token with the
   highest contrast, or null when none reaches INSIDE_LABEL_CONTRAST (the label
   then sits below the node, on its halo). `inks` maps token → [r, g, b]. */
export function insideInk(fill, inks) {
  let best = null;
  for (const [token, rgb] of Object.entries(inks)) {
    const ratio = contrastRatio(fill, rgb);
    if (!best || ratio > best.ratio) best = { token, ratio };
  }
  return best && best.ratio >= INSIDE_LABEL_CONTRAST ? best : null;
}

/* GI:1692-1794: case-insensitive substring over title and tags. The jump target
   is the TITLE match with the lowest substring index; tag-only matches light up
   but are not targets. An empty query matches everything (`matches: null`). */
export function search(nodes, query) {
  const q = (query || "").trim().toLowerCase();
  if (!q) return { matches: null, target: null, count: 0 };
  const matches = new Set();
  let target = null;
  let best = Infinity;
  for (const n of nodes) {
    const at = n.title.toLowerCase().indexOf(q);
    if (at >= 0 || n.tags.some((t) => t.toLowerCase().includes(q))) matches.add(n.id);
    if (at >= 0 && at < best) { best = at; target = n.id; }
  }
  return { matches, target, count: matches.size };
}

export function matchCountText(n) {
  if (n === 0) return "No matches";
  return `${n} match${n === 1 ? "" : "es"}`;
}

const HALF_PLANE = {
  left: (dx) => dx < 0, right: (dx) => dx > 0,
  up: (dx, dy) => dy < 0, down: (dx, dy) => dy > 0,
};

/* Arrows: the neighbour nearest that direction, else the nearest node in that
   half-plane (§2.6). `positions` are screen or world points; y grows down. */
export function neighbourInDirection(positions, adj, fromId, direction) {
  const from = positions.get(fromId);
  const inPlane = HALF_PLANE[direction];
  if (!from || !inPlane) return null;
  const nearest = (ids) => {
    let best = null; let bestD = Infinity;
    for (const id of ids) {
      const p = positions.get(id);
      if (id === fromId || !p || !inPlane(p.x - from.x, p.y - from.y)) continue;
      const dist = Math.hypot(p.x - from.x, p.y - from.y);
      if (dist < bestD) { bestD = dist; best = id; }
    }
    return best;
  };
  return nearest(adj.get(fromId) || []) || nearest(positions.keys());
}

/* `]` / `[`: the neighbours of `fromId` by title, wrapping. */
export function cycleNeighbour(adj, titles, fromId, currentId, step) {
  const list = [...(adj.get(fromId) || [])]
    .sort((a, b) => (titles.get(a) || "").localeCompare(titles.get(b) || "") || (a < b ? -1 : 1));
  if (!list.length) return null;
  const at = list.indexOf(currentId);
  if (at < 0) return step > 0 ? list[0] : list[list.length - 1];
  return list[(at + step + list.length) % list.length];
}

export function announce(node, links) {
  return `${node.title}, ${node.tier}, ${links} link${links === 1 ? "" : "s"}`;
}

/* GI:137-146: newest first, deduped, at most 500 ids, no titles. */
export function visited(list, id, max = VISITED_MAX) {
  const prior = Array.isArray(list) ? list.filter((x) => isStr(x) && x !== id) : [];
  return [id, ...prior].slice(0, max);
}

export function clampZoom(k) {
  return clamp(k, ZOOM_EXTENT[0], ZOOM_EXTENT[1]);
}

/* GI:1904-1933: fit the points with 12% padding, never zoomed past 1.0. */
export function fitTransform(points, width, height, maxZoom = FIT_MAX_ZOOM) {
  if (!points.length) return { k: 1, x: width / 2, y: height / 2 };
  let x0 = Infinity; let x1 = -Infinity; let y0 = Infinity; let y1 = -Infinity;
  for (const p of points) {
    x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x);
    y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y);
  }
  const usable = 1 - 2 * FIT_PADDING;
  const k = clampZoom(Math.min(width * usable / Math.max(x1 - x0, 1),
    height * usable / Math.max(y1 - y0, 1), maxZoom));
  return { k, x: width / 2 - ((x0 + x1) / 2) * k, y: height / 2 - ((y0 + y1) / 2) * k };
}
