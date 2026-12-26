/* graph_model.js — the graph's rules, pure (U2-02, spec §2.4, §2.5).
 *
 * Every rule the Graph tab (and, from PR-U, the rail card) draws by: the view
 * configurations ported from v0.3.0, the chip filters and orphan hiding,
 * degree, radius, recency, colour, the label plan with collision culling,
 * search, the G14 derived-relation line, keyboard traversal and the visited
 * list. NO DOM, NO STORAGE, NO NETWORK and no import: it lives directly under
 * static/ (opted out of the js/* guards by location) and is EXECUTED by node in
 * tests/test_ui_graph_model.py, which is better coverage than any source
 * assertion. The tab reads and writes localStorage and passes the visited list
 * in; the renderer resolves the colour TOKENS this returns to CSS values.
 *
 * Citations (GI = v0.3.0 quartz/components/scripts/graph.inline.ts) are kept so
 * a later reader can check each value against the graph the owner remembered.
 */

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
   how many are drawn; Plain hides orphans and draws tag nodes per `tagsDefault`. */
const view = (values) => Object.freeze(values);
export const VIEW_CONFIGS = Object.freeze({
  rail: view({
    name: "rail", depth: 1, scale: 1.1, repel: 0.5, centre: 0.3, linkDistance: 30,
    radial: false, hideUnconnected: false, recency: true, search: true, chips: false,
    radiusMult: 1, radiusExp: 0.5, radiusCeil: 10, hubThreshold: 6, hubLabelMult: 1.7,
    labelMax: 30, fontSize: 0.6, opacityScale: 1, wikiAlpha: 1,
    labelNeighbours: true, restingAlpha: 1, restingFloor: 0, plain: false, tagNodes: false,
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
    hubBudget: true, densityAlpha: "derived", derivedSwitch: true,
  }),
  workbench: view({
    name: "workbench", depth: null, scale: 0.9, repel: 4.5, centre: 0.05, linkDistance: 280,
    radial: true, hideUnconnected: false, recency: false, search: true, chips: true,
    radiusMult: 2, radiusExp: 0.85, radiusCeil: 30, hubThreshold: 8, hubLabelMult: 1.8,
    labelMax: 24, fontSize: 1.0, opacityScale: 6, wikiAlpha: 0.25,
    labelNeighbours: false, restingAlpha: 0.6, restingFloor: 0.5, plain: false, tagNodes: false,
    derivedDefault: "all", /* GS-00: diagnostics count every derived edge (research §7) */
  }),
  /* "stock" (GI:396,518-543): every brain extension off; tag nodes available but
     off by default, orphans hidden (GS-00 rulings: at corpus scale the stock
     defaults drew 2,443 nodes and 21,862 edges). */
  plain: view({
    name: "plain", depth: null, scale: 0.9, repel: 4.5, centre: 0.05, linkDistance: 280,
    radial: true, hideUnconnected: true, recency: false, search: false, chips: false,
    radiusMult: 1, radiusExp: 0.5, radiusCeil: 10, hubThreshold: null, hubLabelMult: 1.3,
    labelMax: 20, fontSize: 0.6, opacityScale: 1, wikiAlpha: 1,
    labelNeighbours: false, restingAlpha: 0.15, restingFloor: 0, plain: true, tagNodes: true,
    hubBudget: true, densityAlpha: "all", derivedSwitch: true, tagsDefault: "off",
  }),
});

export const ZOOM_EXTENT = Object.freeze([0.25, 4]);   /* GI:1844-1889 */
export const FIT_PADDING = 0.12;                       /* GI:1904-1933 */
export const FIT_MAX_ZOOM = 1;
export const PRESETTLE_TICKS = 300;                    /* GI:1054 */
export const LABEL_BASE_PX = 12;
export const VISITED_MAX = 500;
const LABEL_GAP = 3;                                   /* GI:177: y + r + 3 */
/* A label drawn INSIDE a node has no halo, so its ink must stand on the node's own
   fill: WCAG's 4.5:1 for text. When neither ink reaches it, the label goes below. */
export const INSIDE_LABEL_CONTRAST = 4.5;
/* GS-00 label budget: k = clamp(⌊canvas area / 90,000⌋, 6, 16) hubs are labelled
   (≈11 at 1440×900); a hub's label fades with zoom but never below 0.7. */
export const HUB_BUDGET_AREA = 90_000;
export const HUB_BUDGET_MIN = 6;
export const HUB_BUDGET_MAX = 16;
export const HUB_LABEL_FLOOR = 0.7;
/* A budgeted view draws a resting non-hub label only once the ZOOM opacity reaches
   this (Global's resting alpha is then max(0.6, 0.5) × it ≥ 0.45, about 3:1; design
   review MINOR-1), so at fit only hubs are labelled. Gating the zoom opacity, not the
   final alpha, keeps Plain's resting 0.15 (M1 ruling) once zoomed in. */
export const BUDGET_REST_MIN_OPACITY = 0.45;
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
  const byId = new Map();
  const nodes = payload.nodes.map((raw) => {
    if (!raw || !isStr(raw.id) || !isStr(raw.title)) {
      throw new MalformedGraphError("a node without an id or a title");
    }
    const node = Object.freeze({
      id: raw.id,
      title: raw.title,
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
    derivedMode: payload.derived_mode === "all" ? "all" : "backbone",
    hiddenDerived: Number.isInteger(payload.hidden_derived) && payload.hidden_derived > 0
      ? payload.hidden_derived : 0,
  };
  return { nodes, edges, byId, meta };
}

/* The chip rules (GI:188-224, 764-832): an empty set is no filter, a node
   missing the field passes, and orphans are hidden LAST, after the chips, so a
   note whose only partner was filtered out disappears with it. Plain mode has
   no chips; it adds tag nodes (GI:697-710) per `filters.tags` (Off · Small ·
   All, default `config.tagsDefault`), and hides orphans like Global (GS-00).
   Two exceptions to orphan hiding (§2.12): a corpus with no links at all is drawn
   as its nodes, as dots, and a rooted view never hides its own root (an isolated
   note shows the lone node, as the rail card does, §2.8). */
export function visible(graph, filters, config) {
  const plain = config.plain;
  const meta = graph.meta || {};
  const tiers = plain ? new Set() : (filters.tiers || new Set());
  const sources = plain ? new Set() : (filters.sources || new Set());
  const showUnconnected = filters.showUnconnected !== false || meta.corpusLinked === false;
  let nodes = graph.nodes.filter((n) => (tiers.size === 0 || tiers.has(n.tier))
    && (sources.size === 0 || n.source === null || sources.has(n.source)));
  const kept = new Set(nodes.map((n) => n.id));
  let edges = graph.edges.filter((e) => kept.has(e.src) && kept.has(e.dst));
  const tagMode = tagModeOf(filters, config);
  if (tagMode !== "off") {
    const uses = new Map();
    for (const n of nodes) for (const tag of new Set(n.tags)) uses.set(tag, (uses.get(tag) || 0) + 1);
    const shown = (tag) => tagMode === "all"
      || (uses.get(tag) >= TAG_SMALL_MIN && uses.get(tag) <= TAG_SMALL_MAX);
    const tagNodes = new Map();
    const tagEdges = [];
    for (const n of nodes) {
      for (const tag of new Set(n.tags)) {
        if (!shown(tag)) continue;
        const id = `tag:${tag}`;
        if (!tagNodes.has(id)) {
          tagNodes.set(id, Object.freeze({ id, title: `#${tag}`, tier: "tag", source: null,
            contentType: null, folder: "/", tags: [], date: null, distance: null }));
        }
        tagEdges.push(Object.freeze({ src: n.id, dst: id, kind: "tag" }));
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
    if (config.tagNodes && has((n) => n.tags.length)) items.push({ label: "Tag", swatch: "--paper", ring: "--ink-muted" });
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
  return [node.title, ...lines];
}

const SEGMENTER = typeof Intl !== "undefined" && Intl.Segmenter
  ? new Intl.Segmenter(undefined, { granularity: "grapheme" }) : null;

/* GI:160 shortLabel, grapheme-safe: never splits an emoji or a combined mark. */
export function truncate(text, max) {
  const parts = SEGMENTER ? [...SEGMENTER.segment(text)].map((s) => s.segment) : [...text];
  return parts.length <= max ? text : `${parts.slice(0, Math.max(1, max - 1)).join("")}…`;
}

/* GI:1575-1590: max((k·opacityScale − 1)/3.75, 0), capped at 1. */
export function labelOpacity(k, config) {
  return clamp((k * config.opacityScale - 1) / 3.75, 0, 1);
}

export function isHub(deg, config) {
  return config.hubThreshold !== null && deg >= config.hubThreshold;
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
   would overlap one already placed is skipped for the frame. */
export function labelPlan(input) {
  const { config, k, hoveredId, rootId, measure, positions } = input;
  /* The keyboard-focused (or touch-selected) node is treated like the hovered one
     (gate 5: a sighted keyboard user sees where they are): full title, top
     priority, its neighbours lit, everything else faded. */
  const focusedId = input.focusedId || null;
  const activeId = hoveredId || focusedId;
  const deg = input.degree || new Map();
  const depth1 = input.depth1 || new Set();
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
  const base = labelOpacity(k, config);
  const isActive = (id) => id === hoveredId || id === focusedId;
  /* GS-00: a budgeted view labels only its top-k hubs, truncated at rest, fading
     with zoom to HUB_LABEL_FLOOR; the full title is for hover, focus and root. */
  const budget = config.hubBudget
    ? budgetHubs(deg, config, input.width, input.height) : null;
  const hubOf = (id, d) => (budget ? budget.has(id) : isHub(d, config));
  const rank = (n) => {
    if (isActive(n.id)) return 0;
    if (subject && n.id === subject) return 1;
    if (lit.has(n.id)) return 2;
    if (lensLit) return lensLit.has(n.id) ? 2 : 6;
    if (config.labelNeighbours && depth1.has(n.id)) return 3;
    if (hubOf(n.id, deg.get(n.id) || 0)) return 4;
    return 5;
  };
  const ordered = input.nodes.filter((n) => positions.has(n.id))
    .map((n, i) => ({ n, i, r: rank(n), d: deg.get(n.id) || 0 }))
    .sort((a, b) => a.r - b.r || b.d - a.d || a.i - b.i);
  const placed = [];
  const discs = discGrid(input.nodes, positions);
  for (const { n, r: rk, d } of ordered) {
    const hub = hubOf(n.id, d);
    let alpha;
    /* A Workbench lens dims what it does not light (PR-T). The hovered node's (or
       the lens's) lit nodes are at 1, a budgeted hub among them too (GS-00 code
       review L2); a resting budgeted hub fades with zoom to HUB_LABEL_FLOOR. */
    if (rk === 6) alpha = base * 0.2;
    else if (rk <= 3) alpha = 1;
    else if (hub) alpha = budget ? Math.max(base, HUB_LABEL_FLOOR) : 1;
    else if (activeId) alpha = base * 0.2;
    /* The floor keeps a resting label at ≥3:1 at the phone's fitted zoom
       (design review of #179, M2) while the zoom fade still wins far out. */
    else alpha = Math.max(base * config.restingAlpha, Math.min(base, config.restingFloor));
    if (alpha <= 0.01) continue;
    /* GS-00 (§2.6): a budgeted view labels only its hubs at fit; another resting
       label follows the zoom fade once the zoom opacity reaches 0.45. */
    if (budget && rk === 5 && base < BUDGET_REST_MIN_OPACITY) continue;
    const full = budget ? isActive(n.id) || n.id === rootId : hub || isActive(n.id);
    const text = full ? n.title : truncate(n.title, config.labelMax);
    const size = LABEL_BASE_PX * config.fontSize * (hub ? config.hubLabelMult : 1);
    const p = positions.get(n.id);
    const w = measure(text, size);
    const ink = hub && w <= 2 * p.r - 2 && input.inkFor ? input.inkFor(n.id) : null;
    const inside = ink !== null;
    /* A label below a node near the canvas edge is slid back inside it (never cut
       at x = 0); a label inside its node stays centred on it. */
    const x = inside || !input.width ? p.x : clamp(p.x, w / 2 + 2, Math.max(w / 2 + 2, input.width - w / 2 - 2));
    const at = (y) => ({ y, x0: x - w / 2, x1: x + w / 2,
      y0: inside ? y - size / 2 : y, y1: inside ? y + size / 2 : y + size });
    const clearOfLabels = (b) => !placed.some((o) =>
      !(b.x1 <= o.x0 || o.x1 <= b.x0 || b.y1 <= o.y0 || o.y1 <= b.y0));
    const below = at(inside ? p.y : p.y + p.r + LABEL_GAP);
    /* A label that would overlap one already placed is skipped (§2.6). */
    if (!clearOfLabels(below)) continue;
    /* A label written across another node's disc reads as that node's (design
       review m6), so it moves above its node when that slot is clear (design n3).
       If it is not, the label is culled, except for the labels the owner asked to
       always see: the hovered/focused node, the root, the active node's
       neighbours, the depth-1 neighbours the rail and Local label (§2.6 ruling)
       and hubs, which keep the below slot. */
    let chosen = below;
    if (!inside && discs.hits(below, n.id)) {
      const above = at(p.y - p.r - LABEL_GAP - size);
      const exempt = rk <= 3 || hub;
      if (clearOfLabels(above) && !discs.hits(above, n.id)) chosen = above;
      else if (!exempt) continue;
    }
    const { y, ...box } = chosen;
    placed.push({ id: n.id, text, x, y, size, alpha, hub, inside, ink, ...box });
  }
  return placed;
}

/* A uniform grid over the node discs, so the label-on-disc test stays O(labels)
   rather than O(labels × nodes) at 3,000 nodes. */
const DISC_CELL = 64;
function discGrid(nodes, positions) {
  const cells = new Map();
  const key = (cx, cy) => `${cx},${cy}`;
  for (const n of nodes) {
    const p = positions.get(n.id);
    if (!p) continue;
    for (let cx = Math.floor((p.x - p.r) / DISC_CELL); cx <= Math.floor((p.x + p.r) / DISC_CELL); cx++) {
      for (let cy = Math.floor((p.y - p.r) / DISC_CELL); cy <= Math.floor((p.y + p.r) / DISC_CELL); cy++) {
        const k = key(cx, cy);
        if (!cells.has(k)) cells.set(k, []);
        cells.get(k).push({ id: n.id, ...p });
      }
    }
  }
  const touches = (b, c) => {
    const dx = c.x - clamp(c.x, b.x0, b.x1);
    const dy = c.y - clamp(c.y, b.y0, b.y1);
    return dx * dx + dy * dy < c.r * c.r;
  };
  return {
    hits(box, ownId) {
      for (let cx = Math.floor(box.x0 / DISC_CELL); cx <= Math.floor(box.x1 / DISC_CELL); cx++) {
        for (let cy = Math.floor(box.y0 / DISC_CELL); cy <= Math.floor(box.y1 / DISC_CELL); cy++) {
          for (const c of cells.get(key(cx, cy)) || []) if (c.id !== ownId && touches(box, c)) return true;
        }
      }
      return false;
    },
  };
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
export function fitTransform(points, width, height) {
  if (!points.length) return { k: 1, x: width / 2, y: height / 2 };
  let x0 = Infinity; let x1 = -Infinity; let y0 = Infinity; let y1 = -Infinity;
  for (const p of points) {
    x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x);
    y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y);
  }
  const usable = 1 - 2 * FIT_PADDING;
  const k = clampZoom(Math.min(width * usable / Math.max(x1 - x0, 1),
    height * usable / Math.max(y1 - y0, 1), FIT_MAX_ZOOM));
  return { k, x: width / 2 - ((x0 + x1) / 2) * k, y: height / 2 - ((y0 + y1) / 2) * k };
}

/* -------------------------------------------------- the Workbench (§2.7) --- */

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
      more: Math.max(0, relations.length - STRONG_RELATIONS_MAX),
    }));
  }
  return out;
}

const weightOf = (e) => (typeof e.weight === "number" ? e.weight : -1);

function issuesOf(id, d) {
  const issues = [];
  if (d.incoming === 0) issues.push(ISSUES.noBacklinks);
  if (d.outgoing === 0 && !id.startsWith("tag:")) issues.push(ISSUES.noOutgoing);
  if (d.low) issues.push(ISSUES.lowConfidence);
  return issues;
}

/* Each relation carries its own line: "written link" (or "…, both ways"), or the
   tooltip's derivedLine for the strongest derived edge, so the inspector says no
   more than the tooltip does (the rule alone when evidence is withheld). */
function rankRelations(d, { title, links }) {
  const byTitle = (x, y) => title.get(x).localeCompare(title.get(y)) || (x < y ? -1 : 1);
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
  const all = { node: () => true, edge: () => true, ring: sel, dims: false, matches: null };
  /* The lenses about the selection (Overview, Incoming, Outgoing) count the notes
     beyond it; the lenses about a property of the notes (Missing, Suspicious,
     Evidence) count every note that has it, the selection included, so a lit,
     selected orphan never reads "No thin or unlinked notes" (code review round 2). */
  const count = (node, aboutSel) =>
    view.nodes.filter((n) => !(aboutSel && n.id === sel) && node(n.id)).length;
  const by = (node, edge, aboutSel = false) =>
    ({ node, edge, ring: sel, dims: true, matches: count(node, aboutSel) });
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
    return by(node, (e) => (sel ? touches(e) : node(e.src) && node(e.dst)));
  }
  if (name === "suspicious") {
    return by((id) => Boolean(d(id)) && d(id).issues.includes(ISSUES.lowConfidence), isLowConfidence);
  }
  if (name === "evidence") {
    return by((id) => Boolean(d(id)) && d(id).derived > 0, (e) => e.kind === "derived");
  }
  return all;
}
