/* graph_canvas.js — the graph renderer: one <canvas>, a d3-force layout, a
 * camera, and draw-on-demand (U2-02, spec §2.4; rulings G1 G2 G4).
 *
 * createGraphView(host, options) → the view API the Graph tab (and, from PR-U,
 * the rail card) drives:
 *   setGraph(graph, {config, rootId, keepPositions})  a normalised graph (graph_model)
 *   setFilters(filters)       chips + "Show unconnected"; applied IN PLACE (no re-layout)
 *   setStyle({colourBy, visited, focusOnly})
 *   setSearch(result)         graph_model.search() output; null clears
 *   setLens(lens)             the Workbench lens: {node(id), edge(e), ring, strong(e)}
 *                             (or a node predicate); inactive nodes, links and labels fade
 *   focusNode(id, {zoom})     centre (and optionally zoom) on a node, and focus it
 *   fit(), zoomBy(f), pause(), resume(), destroy(), debug()
 *
 * THE LAYOUT RUNS ONCE, BEFORE THE FIRST PAINT, AND THEN STOPS (v0.3.0's
 * pre-settle, GI:1054-1099): 300 ticks, time-sliced at 28 ms per animation
 * frame (SLICE_MS, below: the spec's ≤8 ms left most of the layout idling,
 * pending the coordinator's ruling on that measured deviation) with "Laying
 * out…" in the status line, then recentred and fitted.
 * Nothing drifts at rest and no frame is drawn at rest: every draw is
 * requested by something that changed. Dragging pins the node and re-energises
 * the simulation (not under reduced motion) until it cools and stops again.
 *
 * The layout universe is every node the mode can show (chips off, orphans on);
 * filters only change what is DRAWN, so a chip click moves nothing (§2.11b
 * row 43). Hubs above the tag cap stay outside the simulation.
 * The one exception is Plain's tag policy (GS-00): tag nodes and their
 * edges are part of the layout, so the universe takes `filters.tags`, and the
 * tab re-lays out (keeping positions) when it changes. Colours are CSS custom properties read from the host and re-read on
 * a theme change. Titles reach the canvas through fillText and the tooltip
 * through textContent: no HTML string exists anywhere in the graph.
 */

import {
  forceCenter, forceCollide, forceLink, forceManyBody, forceRadial, forceSimulation, forceX,
  forceY,
} from "/static/vendor/d3-force.js";
import { quadtree } from "/static/vendor/d3-quadtree.js";
import * as M from "/static/graph_model.js";
import { el } from "/static/js/dom.js";
import { snapshot } from "/static/js/graph_debug.js";
import { paintLabels, strokeState } from "/static/js/graph_paint.js";
import { describeGroup, overviewUnit } from "/static/js/graph_overview.js";
import { settleNeighbours } from "/static/js/graph_neighbours.js";
import { wireInput } from "/static/js/graph_input.js";

/* The pre-settle runs in rAF slices so the page never freezes. Nothing is drawn
   while it runs, so a slice may take most of a frame: measured at 1,500 nodes /
   6,000 edges (scripts/measure_graph_view.py), 8 ms slices spent ~1.2 s of the
   layout idling between frames; 28 ms keeps input at ~30 fps and loses little. */
const SLICE_MS = 28;
const DRAG_ALPHA_TARGET = 0.3;
const HOVER_FADE = 0.2;
const TOOLTIP_OFFSET = 12;
const HIT_SLOP_PX = 4;
const TWEEN_MS = 220;
const TOKENS = ["--accent", "--tier-vault", "--tier-ingested", "--graph-edge",
  "--graph-edge-derived", "--graph-dim", "--ink", "--ink-muted", "--paper",
  "--source-other", ...Array.from({ length: 8 }, (_, i) => `--source-${i + 1}`)];
const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)");
const OS_DARK = window.matchMedia("(prefers-color-scheme: dark)");

export function createGraphView(host, options = {}) {
  const canvas = el("canvas", "graph-canvas");
  canvas.setAttribute("aria-hidden", "true");
  const tooltip = el("div", "graph-tooltip");
  tooltip.setAttribute("role", "tooltip");
  host.append(canvas, tooltip);
  const ctx = canvas.getContext("2d");
  tooltip.toggleAttribute("hidden", true);
  if (!ctx) { canvas.remove(); tooltip.remove(); return null; }

  const s = {
    graph: null, config: M.VIEW_CONFIGS[options.view || "global"], rootId: null,
    filters: { tiers: new Set(), sources: new Set(), showUnconnected: true },
    colourBy: "tier", visited: new Set(), search: null, lens: null,
    universe: { nodes: [], edges: [] }, drawn: { nodes: [], edges: [] },
    simNodes: new Map(), sim: null, degree: new Map(), adj: new Map(), drawnIds: new Set(),
    ranks: new Map(), cam: { k: 1, x: 0, y: 0 }, w: 0, h: 0, dpr: 1,
    hoveredId: null, focusedId: null, selectedId: null, pointer: null,
    state: "empty", paused: false, frame: 0, draws: 0, tree: null, colours: {},
    labels: [], measured: new Map(), rgb: new Map(), settleToken: 0, tween: 0, camTarget: null,
    autoFit: true, tooltipId: null, unit: 1, fitZoom: 1, focusOnly: false,
  };

  /* ------------------------------------------------------------ colours --- */
  function readColours() {
    const style = getComputedStyle(host);
    for (const token of TOKENS) s.colours[token] = style.getPropertyValue(token).trim() || "#888";
    s.measured.clear();
    s.rgb.clear();
  }
  /* A resolved colour as sRGB [r, g, b]: painted on a 1×1 probe and read back, so
     any CSS colour syntax (oklch included) resolves exactly as the canvas draws it. */
  const probe = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  function rgbOf(token) {
    if (!s.rgb.has(token)) {
      probe.clearRect(0, 0, 1, 1);
      probe.fillStyle = s.colours[token] || "#888";
      probe.fillRect(0, 0, 1, 1);
      s.rgb.set(token, [...probe.getImageData(0, 0, 1, 1).data.slice(0, 3)]);
    }
    return s.rgb.get(token);
  }
  /* The ink for a label inside a node with this fill token, or null (then below). */
  function inkForFill(fill) {
    const best = M.insideInk(rgbOf(fill), { "--paper": rgbOf("--paper"), "--ink": rgbOf("--ink") });
    return best ? best.token : null;
  }
  const themeObserver = new MutationObserver(() => { readColours(); requestDraw(); });
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  const onScheme = () => { readColours(); requestDraw(); };
  OS_DARK.addEventListener("change", onScheme);

  /* ------------------------------------------------------------- sizing --- */
  let tooltipRoom = null;
  const pane = host.closest(".graph-pane");
  const onScroll = () => { if (!tooltip.hidden) requestDraw(); };
  pane?.addEventListener("scroll", onScroll);
  function resize() {
    const rect = host.getBoundingClientRect();
    tooltipRoom = null;
    s.w = Math.max(1, Math.round(rect.width));
    s.h = Math.max(1, Math.round(rect.height));
    s.dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(s.w * s.dpr);
    canvas.height = Math.round(s.h * s.dpr);
  }
  const toolbar = pane?.querySelector(".graph-toolbar");
  let filtersOpen = false;
  const resizeObserver = new ResizeObserver(() => {
    const width = s.w;
    const opening = toolbar?.dataset.filters === "open";
    const folded = filtersOpen && !opening;
    filtersOpen = opening;
    resize();
    /* The radial force's radius follows the pane (0.8·min(w,h)/2, GI:1036-1043):
       a parameter change only, nothing re-energises, so nothing moves at rest. */
    const radial = s.sim && s.sim.force("radial");
    if (radial) radial.radius(0.8 * Math.min(s.w, s.h) / 2);
    if (s.state === "ready") {
      // Docking a card or wrapping the legend changes only the height.
      // Preserve a manual camera and stable points whenever they still fit.
      // Closing Filters restores fit after a small phone pane forced a refit.
      const preserve = s.projected && !folded || (s.config.linkChoices || s.config.name === "local") && !s.autoFit;
      if (width === s.w && preserve) refitIfOutOfView(false);
      else fit({ animate: false });
    }
    requestDraw();
  });
  resizeObserver.observe(host);
  resize();
  readColours();

  /* ------------------------------------------------------------- layout --- */
  function radiusOf(id) {
    const node = s.simNodes.get(id);
    return node ? node.r : 2;
  }

  function buildUniverse(keepPositions) {
    const all = { tiers: new Set(), sources: new Set(), showUnconnected: true,
      layout: true, tags: s.filters ? s.filters.tags : undefined };
    s.universe = M.visible(s.graph, all, s.config);
    // Hubs are overlays. No charge, collision, degree or link force from them.
    s.hubs = s.universe.nodes.filter((n) => n.hub);
    if (s.hubs.length) {
      s.universe.nodes = s.universe.nodes.filter((n) => !n.hub);
      s.universe.edges = s.universe.edges.filter((e) => !e.collapsed);
    }
    const deg = M.degree(s.universe);
    const now = Date.now();
    const old = keepPositions ? s.simNodes : new Map();
    s.simNodes = new Map(s.universe.nodes.map((n) => {
      const prior = old.get(n.id);
      const sn = { id: n.id, node: n, r: M.radius(deg.get(n.id) || 0, s.config, n.date, now) };
      if (prior) { sn.x = prior.x; sn.y = prior.y; if (prior.fx != null) { sn.fx = prior.fx; sn.fy = prior.fy; } }
      return [n.id, sn];
    }));
  }

  const ROOT_ANCHOR = 0.5;
  function makeSimulation(fresh) {
    if (s.sim) s.sim.stop();
    const nodes = [...s.simNodes.values()];
    const links = s.universe.edges.map((e) => ({ source: e.src, target: e.dst }));
    const c = s.config;
    const sim = forceSimulation(nodes).stop()
      .force("charge", forceManyBody().strength(-100 * c.repel))
      .force("center", forceCenter(0, 0).strength(c.centre))
      .force("link", forceLink(links).id((d) => d.id).distance(c.linkDistance))
      .force("collide", forceCollide((d) => d.r).iterations(3));
    if (c.radial) sim.force("radial", forceRadial(0.8 * Math.min(s.w, s.h) / 2, 0, 0).strength(0.2));
    /* `anchorRoot` (the rail card, PR-U design review): the open note is pulled to the
       layout's centre, so at depth 2-3 its own neighbours keep the inner ring instead of
       the centre of mass deciding where it lands. Only the root feels this force. */
    if (c.anchorRoot && s.rootId) {
      const pull = (d) => (d.id === s.rootId ? ROOT_ANCHOR : 0);
      sim.force("rootX", forceX(0).strength(pull)).force("rootY", forceY(0).strength(pull));
    }
    if (!fresh) sim.alpha(0.3);
    sim.on("tick", () => { s.tree = null; requestDraw(); });
    s.sim = sim;
  }

  function presettle() {
    const token = ++s.settleToken;
    let ticks = 0;
    s.state = "layout";
    canvas.dataset.state = "layout";
    if (options.onStatus) options.onStatus("layout");
    const step = () => {
      if (token !== s.settleToken) return;
      const start = performance.now();
      while (ticks < M.PRESETTLE_TICKS && performance.now() - start < SLICE_MS) {
        s.sim.tick(); ticks += 1;
      }
      if (ticks < M.PRESETTLE_TICKS) { requestAnimationFrame(step); return; }
      recentre();
      // Stable positions outside the notes, including when a filtered hub
      // becomes an ordinary tag. No force simulation restart on chip changes.
      if (s.hubs.length) {
        let radius = 0;
        for (const n of s.simNodes.values()) radius = Math.max(radius, Math.hypot(n.x, n.y));
        s.hubs.forEach((node, i) => {
          const a = i * 2 * Math.PI / s.hubs.length;
          s.simNodes.set(node.id, { id: node.id, node, r: 8,
            x: (radius + 50) * Math.cos(a), y: (radius + 50) * Math.sin(a) });
        });
      }
      s.state = "ready";
      canvas.dataset.state = "ready";
      s.tree = null;
      fit({ animate: false });
      // This is already an animation frame. Publish the new labels with
      // ready so consumers cannot observe remnants of an older Overview.
      draw();
      if (options.onStatus) options.onStatus("ready");
    };
    requestAnimationFrame(step);
  }

  function recentre() {
    const nodes = [...s.simNodes.values()];
    if (!nodes.length) return;
    let cx = 0; let cy = 0;
    for (const n of nodes) { cx += n.x; cy += n.y; }
    cx /= nodes.length; cy /= nodes.length;
    for (const n of nodes) {
      n.x -= cx; n.y -= cy;
      if (n.fx != null) { n.fx -= cx; n.fy -= cy; }
    }
  }

  function applyFilters(projection = null) {
    s.labels = [];
    s.drawn = projection || M.visible(s.graph, s.filters, s.config);
    s.drawnIds = new Set(s.drawn.nodes.map((n) => n.id));
    if (s.selectedId && !s.drawnIds.has(s.selectedId)) s.selectedId = null;
    s.degree = M.degree(s.drawn);
    const cutoff = s.config.linkChoices ? M.hubCutoff(s.drawn, s.degree) : Infinity;
    s.edgeHubs = new Set(s.drawn.nodes.filter(n => n.tier !== "tag" && s.degree.get(n.id) >= cutoff)
      .map(n => n.id));
    s.labelConfig = s.config.name === "global" ? { ...s.config, hubThreshold: cutoff } : s.config;
    s.titles = new Map(s.drawn.nodes.map((n) => [n.id, n.title]));
    s.adj = M.adjacency(s.drawn);
    s.ranks = M.sourceColours(s.drawn.nodes);
    s.tree = null;
    if (s.focusedId && !s.drawnIds.has(s.focusedId)) s.focusedId = null;
    if (s.hoveredId && !s.drawnIds.has(s.hoveredId)) setHover(null);
  }

  /* ------------------------------------------------------------- camera --- */
  // Never rescale simulation coordinates. Keep forces, picking, dragging
  // and the model's cached anchors in a single world coordinate space.
  const scale = () => s.cam.k * s.unit;
  const toScreen = (n) => ({ x: n.x * scale() + s.cam.x, y: n.y * scale() + s.cam.y });
  const toWorld = (sx, sy) => ({ x: (sx - s.cam.x) / scale(), y: (sy - s.cam.y) / scale() });
  /* A disc's on-screen radius. `discZoomMax` (the rail card, PR-U) stops the discs
     growing past that zoom while the fit zooms on, so spreading a small graph over
     the card does not swell its discs over their neighbours' names. */
  const screenR = (sn) => {
    const r = sn.r * Math.min(s.cam.k, s.config.discZoomMax || Infinity);
    return sn.node.tier === "group" || s.unit === 1 ? r : Math.max(1, r * s.unit);
  };

  function setCamera(target, animate) {
    cancelAnimationFrame(s.tween);
    s.tween = 0;
    if (!animate || REDUCED.matches) { s.cam = target; requestDraw(); return; }
    s.camTarget = target;
    const from = { ...s.cam };
    const start = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - start) / TWEEN_MS);
      const e = 1 - Math.pow(1 - t, 3);
      s.cam = { k: from.k + (target.k - from.k) * e, x: from.x + (target.x - from.x) * e,
        y: from.y + (target.y - from.y) * e };
      draw();
      s.tween = t < 1 ? requestAnimationFrame(step) : 0;
    };
    s.tween = requestAnimationFrame(step);
  }

  function fit({ animate = true } = {}) {
    const pts = s.drawn.nodes.map((n) => s.simNodes.get(n.id)).filter(Boolean);
    const scaleToFit = s.config.name === "global" || s.config.name === "plain";
    s.unit = scaleToFit ? overviewUnit(pts, s.w, s.h) : 1;
    const points = s.unit === 1 ? pts : pts.map(p => ({ x: p.x * s.unit, y: p.y * s.unit }));
    s.autoFit = true;
    /* `fitLabelRoom` (the rail card, PR-U): screen px kept free above and below the
       fitted nodes, so a name drawn under the lowest node or over the highest is not
       cut by the canvas edge. */
    const room = s.config.fitLabelRoom || 0;
    const cam = M.fitTransform(points, s.w, s.h - 2 * room, s.config.fitMaxZoom || M.FIT_MAX_ZOOM);
    s.fitZoom = cam.k;
    setCamera({ ...cam, y: cam.y + room }, animate);
  }

  /* A filter change that brings a drawn node outside the view refits (design
     review M3: "Show unconnected" revealed orphans off-screen and under the
     legend). Only while the camera is still the fitted one — never against a
     pan or zoom the reader made — and only when something is out of view, so a
     chip that narrows the graph moves nothing (row 43). A camera move, never a
     re-layout. */
  function refitIfOutOfView(animate = !REDUCED.matches) {
    if (s.state !== "ready" || !s.autoFit) return;
    const out = s.drawn.nodes.some((n) => {
      const sn = s.simNodes.get(n.id);
      if (!sn) return false;
      const p = toScreen(sn);
      const r = screenR(sn);
      return p.x < r || p.y < r || p.x + r > s.w || p.y + r > s.h;
    });
    if (out) fit({ animate });
  }

  function zoomAt(factor, sx = s.w / 2, sy = s.h / 2, animate = false) {
    s.autoFit = false;
    /* Zoom from where a running tween is heading, not where it is now: rapid
       clicks or key repeats would otherwise each restart from a lagging camera
       and lose most of their zoom. */
    const base = s.tween && s.camTarget ? s.camTarget : s.cam;
    const k = M.clampZoom(base.k * factor);
    const w = { x: (sx - base.x) / base.k, y: (sy - base.y) / base.k };
    setCamera({ k, x: sx - w.x * k, y: sy - w.y * k }, animate);
  }

  function centreOn(id, k = s.cam.k, animate = true) {
    const n = s.simNodes.get(id);
    if (!n) return;
    const kk = M.clampZoom(k);
    s.autoFit = false;
    setCamera({ k: kk, x: s.w / 2 - n.x * kk * s.unit, y: s.h / 2 - n.y * kk * s.unit }, animate);
  }

  /* ------------------------------------------------------------ hit-test --- */
  function hitTest(sx, sy) {
    if (s.state !== "ready") return null;
    if (!s.tree) {
      s.tree = quadtree().x((d) => d.x).y((d) => d.y)
        .addAll(s.drawn.nodes.map((n) => s.simNodes.get(n.id)).filter(Boolean));
    }
    const w = toWorld(sx, sy);
    const found = s.tree.find(w.x, w.y, 60 / scale());
    if (!found) return null;
    const reach = (screenR(found) + HIT_SLOP_PX) / scale();
    return Math.hypot(found.x - w.x, found.y - w.y) <= reach ? found.id : null;
  }

  /* --------------------------------------------------- hover and tooltip --- */
  function setHover(id) {
    if (id === s.hoveredId) return;
    s.hoveredId = id;
    showTooltip(id || activeFocus());
    if (options.onHover) options.onHover(id);
    requestDraw();
  }

  /* The tooltip lists the node's derived relations (GI:1311-1355), strongest
     first. It does not repeat the title: hover and focus already draw the full
     title as the node's label, and a box saying it again only hid that label
     (design review m3). In Overview a compact or suppressed label needs
     a title in the tooltip, decided only after the label layout below. */
  function showTooltip(id) {
    tooltip.replaceChildren();
    tooltipRoom = null;
    s.tooltipId = id || null;
    const node = id && s.graph?.byId.get(id);
    const lines = node?.tier === "group" ? [describeGroup(node), "Enter to expand"]
      : node ? M.tooltipLines(s.graph, id).slice(1) : [];
    if (!id || !lines.length) { tooltip.toggleAttribute("hidden", true); return; }
    for (const line of lines) tooltip.append(el("span", "graph-tooltip-line", line));
    tooltip.toggleAttribute("hidden", false);
    placeTooltip(id);
  }

  function syncOverviewTitle() {
    const node = s.graph.byId.get(s.tooltipId);
    if (!node) return;
    const compact = s.labels.find(l => l.id === node.id)?.text !== node.title;
    const title = tooltip.querySelector(".graph-full-title");
    if (compact === Boolean(title)) return;
    if (compact) tooltip.prepend(el("strong", "graph-tooltip-line graph-full-title", node.title));
    else title.remove();
    tooltip.toggleAttribute("hidden", !tooltip.childElementCount);
    tooltipRoom = null;
  }

  /* Beside the node, ABOVE its centre line, so it never covers the label drawn
     below (or inside) the node; flipped left or down at the canvas edges. */
  function placeTooltip(id) {
    const sn = id && s.simNodes.get(id);
    if (tooltip.hidden || !sn) return;
    const p = toScreen(sn);
    const r = screenR(sn);
    /* On a stacked phone Workbench the canvas extends below the viewport.
       Measure against its visible slice, including after scrolling the pane. */
    const box = canvas.getBoundingClientRect();
    const top = Math.max(0, Math.ceil(-box.top));
    const bottom = Math.floor(Math.min(box.height, window.innerHeight - box.top));
    const room = bottom - top;
    if (tooltipRoom !== room) {
      tooltipRoom = room;
      delete tooltip.dataset.lines;
      if (tooltip.offsetHeight > room) tooltip.dataset.lines = "2";
      if (tooltip.offsetHeight > room) tooltip.dataset.lines = "1";
    }
    const width = tooltip.offsetWidth;
    const height = Math.ceil(tooltip.getBoundingClientRect().height);
    const right = p.x + r + TOOLTIP_OFFSET;
    const x = right + width > s.w ? Math.max(0, p.x - r - TOOLTIP_OFFSET - width) : right;
    const label = s.projected && s.labels.find(l => l.id === id);
    const y0 = label ? Math.min(p.y - r, label.y0) : p.y - r;
    const y1 = label ? Math.max(p.y + r, label.y1) : p.y + r;
    const above = y0 - TOOLTIP_OFFSET - height;
    const below = y1 + TOOLTIP_OFFSET;
    const y = Math.max(top, Math.min(bottom - height, above >= top ? above : below));
    tooltip.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
  }

  /* ---------------------------------------------------------------- draw --- */
  function requestDraw() {
    if (s.frame || s.paused) return;
    s.frame = requestAnimationFrame(() => { s.frame = 0; draw(); });
  }

  function measure(text, size, weight = 400) {
    const key = `${weight}|${size}|${text}`;
    let width = s.measured.get(key);
    if (width === undefined) {
      ctx.font = `${weight} ${size}px ${getComputedStyle(host).fontFamily}`;
      width = ctx.measureText(text).width;
      s.measured.set(key, width);
    }
    return width;
  }

  /* The keyboard-focused or touch-selected node, when it is drawn: it gets the
     hover treatment (gate 5), below hover and an active search in precedence. */
  const activeFocus = () => {
    const id = s.focusedId || s.selectedId;
    return id && s.drawnIds.has(id) ? id : null;
  };
  const inNeighbourhood = (centre, id) => id === centre || (s.adj.get(centre) || new Set()).has(id);

  function alphaOf(id) {
    if (s.hoveredId) return inNeighbourhood(s.hoveredId, id) ? 1 : HOVER_FADE;
    if (s.search && s.search.matches) return s.search.matches.has(id) ? 1 : HOVER_FADE;
    const focus = activeFocus();
    if (focus) return inNeighbourhood(focus, id) ? 1 : HOVER_FADE;
    if (s.lens) return s.lens.node(id) ? 1 : HOVER_FADE;
    return 1;
  }

  /* The nodes a dimming lens lights, for the label plan (which names them and
     fades the rest), unless a search is already deciding what is lit. */
  function lensLit(nodes) {
    if (!s.lens || !s.lens.dims || (s.search && s.search.matches)) return null;
    return new Set(nodes.filter((n) => s.lens.node(n.id)).map((n) => n.id));
  }

  const edgeLit = e => strokeState(s, e, activeFocus());

  function drawEdges() {
    const batches = new Map();
    s.strokes = new Map();
    const focus = activeFocus();
    const edges = s.focusOnly || s.hubs.length
      ? M.paintEdges(s.drawn.edges, s.focusOnly, s.hoveredId || focus, focus) : s.drawn.edges;
    const budget = M.edgeBudget(s.config, s.w, s.h);
    const drawnEdges = edges.length;
    for (const e of edges) {
      const a = s.simNodes.get(e.src); const b = s.simNodes.get(e.dst);
      if (!a || !b) continue;
      const hub = s.edgeHubs.has(e.src) || s.edgeHubs.has(e.dst);
      const style = M.edgeLook(e, s.config, drawnEdges, edgeLit(e), budget, hub);
      const { token, alpha } = style;
      s.strokes.set(e, style);
      const key = `${token}|${alpha}|${style.width}|${style.dash ? style.dash.join(",") : ""}`;
      if (!batches.has(key)) batches.set(key, { token, alpha, style, lines: [] });
      batches.get(key).lines.push(a, b);
    }
    /* A layered style (a capped lens's strong links) is stroked over the rest. */
    const layered = [...batches.values()].sort((x, y) => (x.style.layer || 0) - (y.style.layer || 0));
    for (const batch of layered) {
      ctx.globalAlpha = batch.alpha;
      ctx.strokeStyle = s.colours[batch.token];
      ctx.lineWidth = batch.style.width;
      ctx.setLineDash(batch.style.dash || []);
      ctx.beginPath();
      for (let i = 0; i < batch.lines.length; i += 2) {
        const p = toScreen(batch.lines[i]); const q = toScreen(batch.lines[i + 1]);
        ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y);
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);
  }

  function drawNodes(positions) {
    const colourCtx = { rootId: s.rootId, colourBy: s.colourBy, sourceColours: s.ranks,
      visited: s.visited, config: s.config };
    const batches = new Map();
    for (const n of s.drawn.nodes) {
      const sn = s.simNodes.get(n.id);
      if (!sn) continue;
      const p = toScreen(sn);
      const r = Math.max(1, screenR(sn));
      const colour = M.nodeColour(n, colourCtx);
      positions.set(n.id, { x: p.x, y: p.y, r, fill: colour.fill });
      if (p.x < -r || p.y < -r || p.x > s.w + r || p.y > s.h + r) continue;
      const alpha = alphaOf(n.id);
      const key = `${colour.fill}|${colour.ring}|${alpha}`;
      if (!batches.has(key)) batches.set(key, { colour, alpha, pts: [] });
      batches.get(key).pts.push({ x: p.x, y: p.y, r });
    }
    for (const batch of batches.values()) {
      ctx.globalAlpha = batch.alpha;
      ctx.fillStyle = s.colours[batch.colour.fill];
      ctx.beginPath();
      for (const p of batch.pts) { ctx.moveTo(p.x + p.r, p.y); ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); }
      ctx.fill();
      if (batch.colour.ring) {
        ctx.strokeStyle = s.colours[batch.colour.ring];
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
    }
    for (const id of [s.selectedId, s.focusedId, s.lens && s.lens.ring]) {
      const p = id && positions.get(id);
      if (!p) continue;
      ctx.globalAlpha = 1;
      ctx.strokeStyle = s.colours["--accent"];
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r + 3, 0, Math.PI * 2);
      ctx.stroke();
    }
  }

  function drawLabels(positions) {
    const depth1 = new Set(s.drawn.nodes.filter((n) => n.distance === 1).map((n) => n.id));
    const onScreen = s.drawn.nodes.filter((n) => {
      const p = positions.get(n.id);
      return p && p.x > -200 && p.x < s.w + 200 && p.y > -50 && p.y < s.h + 50;
    });
    // Overview controls are docked outside the drawing. There are no
    // persistent overlays to measure while panning or zooming.
    const overview = s.projected ? { fitZoom: s.fitZoom, obstacles: [] } : null;
    s.labels = M.labelPlan({ overview, groupIds: s.groupIds, selectedId: s.selectedId,
      config: s.labelConfig, degree: s.degree, k: s.cam.k, hoveredId: s.hoveredId,
      focusedId: !overview && s.search?.matches ? null : activeFocus(), width: s.w, height: s.h,
      rootId: s.rootId, neighbours: s.adj, depth1, measure, nodes: onScreen, positions,
      allTitles: s.titles,
      lensLit: lensLit(onScreen), lensRing: s.lens ? s.lens.ring : null,
      lensOrder: s.lens ? s.lens.order : null,
      inkFor: (id) => inkForFill(positions.get(id).fill) })
      .map((l) => ({ ...l, fill: positions.get(l.id).fill }));
    paintLabels(ctx, host, s, HOVER_FADE);
  }

  function draw() {
    if (s.paused) return;
    s.draws += 1;
    canvas.dataset.draws = String(s.draws);
    ctx.setTransform(s.dpr, 0, 0, s.dpr, 0, 0);
    ctx.clearRect(0, 0, s.w, s.h);
    if (s.state !== "ready" || !s.graph) return;
    const positions = new Map();
    drawEdges();
    drawNodes(positions);
    drawLabels(positions);
    ctx.globalAlpha = 1;
    if (s.projected && s.tooltipId) syncOverviewTitle();
    if (!tooltip.hidden) placeTooltip(s.tooltipId);   /* follows its node through pan and zoom */
  }

  /* -------------------------------------------------------------- drag ---- */
  function dragTo(id, sx, sy, phase) {
    const n = s.simNodes.get(id);
    if (!n) return;
    const w = toWorld(sx, sy);
    n.fx = w.x; n.fy = w.y;
    if (s.projected) options.onMove?.(id, w);
    if (!s.sim || REDUCED.matches || n.node.hub) {
      n.x = w.x; n.y = w.y; s.tree = null; requestDraw(); return;
    }
    if (phase === "start") s.sim.alphaTarget(DRAG_ALPHA_TARGET).restart();
    if (phase === "end") s.sim.alphaTarget(0);
    requestDraw();
  }

  /* -------------------------------------------------------------- input --- */
  const input = wireInput(host, canvas, {
    shiftSelect: options.shiftSelect, hitTest,
    hover: (id) => setHover(id),
    leave: () => setHover(null),
    pan: (dx, dy) => {
      s.autoFit = false;
      s.cam = { ...s.cam, x: s.cam.x + dx, y: s.cam.y + dy };
      requestDraw();
    },
    zoomAt: (f, sx, sy) => zoomAt(f, sx, sy),
    drag: dragTo,
    open: (id) => { if (options.onOpen) options.onOpen(id); },
    select: (id) => {
      if (s.config.plain) s.focusedId = null;
      s.selectedId = id;
      showTooltip(id);
      if (options.onSelect) options.onSelect(id);
      requestDraw();
    },
    keyboard: (action) => keyboard(action),
    wheelNeedsModifier: Boolean(options.wheelNeedsModifier),
  });

  function screenPositions() {
    const out = new Map();
    for (const n of s.drawn.nodes) {
      const sn = s.simNodes.get(n.id);
      if (sn) out.set(n.id, toScreen(sn));
    }
    return out;
  }

  function setFocus(id) {
    s.focusedId = id;
    if (!id) { showTooltip(s.hoveredId); requestDraw(); return; }
    const p = toScreen(s.simNodes.get(id));
    if (p.x < 0 || p.y < 0 || p.x > s.w || p.y > s.h) centreOn(id, s.cam.k, !REDUCED.matches);
    if (!s.hoveredId) showTooltip(id);
    const node = s.graph.byId.get(id) || s.drawn.nodes.find((n) => n.id === id);
    if (options.onFocus && node) options.onFocus(id, node.tier === "group"
      ? `${node.title}. ${describeGroup(node)}. Enter to expand.` : M.announce(node, s.degree.get(id) || 0));
    requestDraw();
  }

  function keyboard(action) {
    if (action.type === "clear-focus") {
      if (!s.focusedId && !s.selectedId) return false;
      s.focusedId = null; s.selectedId = null; showTooltip(null); requestDraw();
      if (options.onClear) options.onClear();
      return true;
    }
    if (s.state !== "ready" || !s.drawn.nodes.length) return false;
    const start = s.focusedId || (s.drawnIds.has(s.rootId) ? s.rootId : null);
    if (action.type === "move") {
      if (!start) { setFocus(s.drawn.nodes[0].id); return true; }
      const next = M.neighbourInDirection(screenPositions(), s.adj, start, action.direction);
      if (next) setFocus(next);
      return true;
    }
    if (action.type === "cycle") {
      const anchor = s.rootId && s.drawnIds.has(s.rootId) ? s.rootId : start;
      if (!anchor) { setFocus(s.drawn.nodes[0].id); return true; }
      const titles = new Map(s.drawn.nodes.map((n) => [n.id, n.title]));
      const next = M.cycleNeighbour(s.adj, titles, anchor, s.focusedId, action.step);
      if (next) setFocus(next);
      return true;
    }
    if (action.type === "collapse") return Boolean(options.onCollapse?.(activeFocus()));
    if (action.type === "open") {
      if (s.focusedId && options.onOpen) options.onOpen(s.focusedId);
      return Boolean(s.focusedId);
    }
    if (action.type === "zoom") { zoomAt(action.factor, s.w / 2, s.h / 2, true); return true; }
    if (action.type === "fit") { fit(); return true; }
    return false;
  }

  /* ---------------------------------------------------------------- API --- */
  return {
    expand(graph, id, addedIds) {
      s.settleToken++; cancelAnimationFrame(s.tween); s.tween = 0;
      s.graph = graph;
      buildUniverse(true);
      settleNeighbours(s.simNodes, id, addedIds);
      makeSimulation(false);
      s.tree = null;
      s.state = canvas.dataset.state = "ready";
      options.onStatus?.("ready");
      applyFilters(); requestDraw();
    },
    setGraph(graph, { config, rootId = null, keepPositions = false } = {}) {
      const sameConfig = !s.projected && config === s.config;
      s.projected = false; s.groupIds = null; s.unit = 1;
      cancelAnimationFrame(s.tween); s.tween = 0;
      s.graph = graph; s.config = config || s.config; s.rootId = rootId;
      s.hoveredId = null; s.selectedId = null; s.focusedId = null; showTooltip(null);
      buildUniverse(keepPositions && sameConfig);
      applyFilters();
      const fresh = ![...s.simNodes.values()].some((n) => n.x !== undefined);
      makeSimulation(fresh);
      presettle();
    },
    // Overview has its own deterministic positions. Supersede pending
    // force ticks and camera moves before replacing any selection.
    setProjection({ drawing, positions, fit: reset }, config, root, focus) {
      s.settleToken += 1;
      s.sim?.stop(); s.sim = null;
      cancelAnimationFrame(s.tween); s.tween = 0;
      s.projected = true; s.config = config; s.graph = drawing;
      s.hoveredId = null; s.selectedId = null; s.focusedId = null; showTooltip(null);
      s.rootId = drawing.representative.get(root) || null;
      s.hubs = drawing.nodes.filter(n => n.hub);
      const ids = drawing.groups.filter(g => !g.expanded).map(g => g.key);
      s.groupIds = new Set(ids);
      applyFilters(drawing);
      s.simNodes = new Map(drawing.nodes.map(node => {
        const id = node.id;
        const r = node.tier === "group" ? Math.min(28, 10 + Math.sqrt(node.size) * 1.6)
          : M.radius(s.degree.get(id) || 0, config, node.date);
        return [id, { node, id, r, ...positions.get(id) }];
      }));
      s.state = canvas.dataset.state = "ready";
      if (reset) fit({ animate: false });
      else refitIfOutOfView();
      if (focus && s.drawnIds.has(focus)) setFocus(focus);
      options.onStatus?.("ready");
      requestDraw();
    },
    setFilters(filters) {
      s.filters = filters;
      if (!s.graph || s.projected) return;
      applyFilters();
      refitIfOutOfView();
      requestDraw();
    },
    setStyle({ colourBy = s.colourBy, visited = s.visited, focusOnly = s.focusOnly } = {}) {
      s.focusOnly = Boolean(s.config.linkChoices && focusOnly);
      s.colourBy = colourBy; s.visited = visited; requestDraw();
    },
    setSearch(result) { s.search = result && result.matches ? result : null; requestDraw(); },
    setLens(lens) {
      if (typeof lens === "function") {
        s.lens = { node: lens, edge: (e) => lens(e.src) && lens(e.dst), ring: null, dims: true };
      } else {
        s.lens = lens ? { node: lens.node, edge: lens.edge, ring: lens.ring || null,
          dims: lens.dims !== false, order: lens.order || null, strong: lens.strong || null }
          : null;
      }
      requestDraw();
    },
    focusNode(id, { zoom = null } = {}) {
      // The picker is usable during layout. Hubs get their coordinates at
      // the end of pre-settle, but the first frame must honour this choice.
      if (!s.drawnIds.has(id)) return;
      if (zoom !== null && host.offsetWidth) resize();
      if (s.projected) setFocus(id);
      else s.focusedId = id;
      centreOn(id, zoom === null ? s.cam.k : zoom);
      requestDraw();
    },
    clearFocus: () => keyboard({ type: "clear-focus" }),
    fit: () => fit(),
    zoomBy: (f) => zoomAt(f, s.w / 2, s.h / 2, true),
    pause() { s.paused = true; cancelAnimationFrame(s.frame); s.frame = 0; },
    resume() { s.paused = false; requestDraw(); },
    visibleNodes: () => s.drawn.nodes,
    degreeOf: (id) => s.degree.get(id) || 0,
    destroy() {
      s.settleToken += 1;
      if (s.sim) s.sim.stop();
      cancelAnimationFrame(s.frame); cancelAnimationFrame(s.tween);
      themeObserver.disconnect(); resizeObserver.disconnect();
      pane?.removeEventListener("scroll", onScroll);
      OS_DARK.removeEventListener("change", onScheme);
      input.destroy();
      canvas.remove(); tooltip.remove();
    },
    /* For the browser suites and the measuring script only: what is on screen. */
    debug() {
      return snapshot(s, toScreen, screenR, alphaOf, edgeLit);
    },
  };

}
