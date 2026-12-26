/* graph_tab.js — the Graph tab: Global, Local and Plain (U2-02, spec §2.6).
 *
 * The full-pane graph that replaces v0.3.0's fullscreen modals (ruling G9).
 * LOADED ON DEMAND: main.js imports this module the first time the tab is
 * shown, and keys.js on the first ⌘G / Ctrl+G, so nothing graph-related or
 * vendored is fetched at boot. ES modules are keyed by URL, so every later
 * import is the same instance and the session state below survives switching
 * tabs (chip selections live for the session, as v0.3.0's module state did).
 *
 * Exports:
 *   showGraphTab(previousTab)   main.js, after it un-hides #tab-graph
 *   hideGraphTab()              main.js, when another tab is shown
 *   openGraph(mode, rootId)     the rail card's buttons (PR-U) and ⌘G
 *   toggleGraph()               ⌘G: Local around the open note, and back
 *   focusSearch()               keys.js's `/` on this tab
 *   registerMode(name, spec)    a mode with hooks: setup/teardown on entering and
 *                               leaving it, render on every draw, onHover/onFocus/
 *                               onSelect from the canvas (the Workbench, js/workbench.js)
 *
 * Data: GET /api/graph (Global, Plain) and GET /api/notes/{id}/graph?depth=N
 * (Local). The server gates drafts and confidential notes and caps the size;
 * this module only draws what it was sent and says honestly what it was not.
 * Every string reaches the page through textContent; none offers to run a build.
 */

import { api } from "/static/js/api.js";
import { $, el, switchInput } from "/static/js/dom.js";
import { icon } from "/static/js/icons.js";
import { corpusRevision, state, subscribe } from "/static/js/store.js";
import * as M from "/static/graph_model.js";
import { createGraphView } from "/static/js/graph_canvas.js";
import { mountGraphList } from "/static/js/graph_list.js";
import { workbenchMode } from "/static/js/workbench.js";

const VISITED_KEY = "brain-ui-graph-visited";
const SEARCH_DEBOUNCE_MS = 100;
const JUMP_ZOOM = 2;
const KEY_HELP = "Arrow keys move between notes; ] and [ step through the neighbours; "
  + "Enter opens the note; + and - zoom; 0 fits; / searches; Escape goes back.";

/* The segmented control's modes, in order; the Workbench registers itself before
   Plain at the bottom of this module. */
const MODES = [
  { name: "global", label: "Global", rooted: false },
  { name: "local", label: "Local", rooted: true },
  { name: "plain", label: "Plain", rooted: false },
];
export function registerMode(name, spec) {
  if (MODES.some((m) => m.name === name)) return;
  const at = spec.before ? MODES.findIndex((m) => m.name === spec.before) : -1;
  const entry = { ...spec, name, label: spec.label, rooted: Boolean(spec.rooted) };
  if (at < 0) MODES.push(entry); else MODES.splice(at, 0, entry);
  if (ui) buildModes();
}

const session = {
  mode: "global", depth: 1, rootId: null, previousTab: "notes",
  tiers: new Set(), sources: new Set(), unconnected: new Map(), colourBy: "tier",
  /* GS-00: per-mode "All derived links" (off = the R2 backbone) and Plain's tag
     policy (null = the view's default). */
  derivedAll: new Map(), tags: null,
  query: "", pending: null, fetched: { key: null, rev: -1 }, token: 0,
  graph: null, listOpen: false, lastSelected: null, refocus: null,
};
let ui = null;
let view = null;
let searchTimer = 0;

/* -------------------------------------------------------------- helpers --- */
const config = () => M.VIEW_CONFIGS[session.mode];
const modeSpec = () => MODES.find((m) => m.name === session.mode) || MODES[0];
/* Calls the current mode's hook, if it has one (the Workbench's; the others have none). */
const hook = (name, ...args) => { const fn = modeSpec()[name]; return fn ? fn(...args) : undefined; };
const hookContext = () => ({ view, ui, openNote });

function readVisited() {
  try { return JSON.parse(localStorage.getItem(VISITED_KEY) || "[]"); } catch (e) { return []; }
}
function markVisited(id) {
  if (!id || id.startsWith("tag:")) return;
  try { localStorage.setItem(VISITED_KEY, JSON.stringify(M.visited(readVisited(), id))); } catch (e) { /* storage off */ }
}

function chip(label, value, onClick, extra) {
  const button = el("button", "graph-chip", label);
  button.type = "button";
  button.dataset.value = value;
  button.setAttribute("aria-pressed", "false");
  if (extra !== undefined) button.append(el("span", "graph-chip-count", extra));
  button.addEventListener("click", onClick);
  return button;
}

function iconButton(name, label, onClick, id) {
  const button = el("button", "icon-btn graph-tool");
  button.type = "button";
  if (id) button.id = id;
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(icon(name));
  button.addEventListener("click", onClick);
  return button;
}

function group(label, className) {
  const box = el("div", `graph-group ${className || ""}`.trim());
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", label);
  box.append(el("span", "graph-group-label", label));
  return box;
}

/* A sentence with `code` spans, from ["text", {code: "brain vault sync"}, …]. */
function sentence(parts, className = "graph-notice-line") {
  const p = el("p", className);
  for (const part of parts) p.append(typeof part === "string" ? document.createTextNode(part) : el("code", "", part.code));
  return p;
}

/* -------------------------------------------------------------- building --- */
function build() {
  const root = $("graph-root");
  const toolbar = el("div", "graph-toolbar");
  toolbar.setAttribute("aria-label", "Graph controls");
  const modes = el("div", "graph-group graph-modes");
  modes.setAttribute("role", "group");
  modes.setAttribute("aria-label", "Graph mode");
  const depth = group("Depth", "graph-depth");
  const searchBox = el("div", "graph-search");
  const search = el("input", "graph-search-input");
  search.type = "search"; search.id = "graph-search";
  search.placeholder = "Search graph…";
  search.setAttribute("aria-label", "Search graph");
  search.autocomplete = "off";
  searchBox.append(icon("search", { className: "graph-search-glyph" }), search);
  const count = el("span", "graph-count");
  count.id = "graph-count";
  count.setAttribute("role", "status");
  count.setAttribute("aria-live", "polite");
  searchBox.append(count);
  const tiers = group("Tier", "graph-tiers");
  const sources = group("Source", "graph-sources");
  const unconnectedLabel = el("label", "graph-switch");
  const unconnected = switchInput();
  unconnected.id = "graph-unconnected";
  unconnectedLabel.append(unconnected, document.createTextNode("Show unconnected"));
  /* GS-00: off ships the R2 backbone; on re-fetches with ?derived=all. */
  const derivedLabel = el("label", "graph-switch");
  const derivedAll = switchInput();
  derivedAll.id = "graph-derived-all";
  /* GS-00b MINOR-4: the hidden-link count lives on the switch, not on the canvas.
     (MINOR-6, one toolbar row at 1440, is not met by the short name: "Colour by"
     wraps on its own; see spec G15.) */
  const derivedText = el("span", "graph-switch-text");
  derivedLabel.append(derivedAll, derivedText);
  const tags = group("Tags", "graph-tags");
  const colour = group("Colour by", "graph-colour");
  const tools = el("div", "graph-group graph-tools");
  tools.append(
    iconButton("zoom-out", "Zoom out", () => view && view.zoomBy(1 / 1.25)),
    iconButton("zoom-in", "Zoom in", () => view && view.zoomBy(1.25)),
    iconButton("maximize", "Fit the graph", () => view && view.fit()),
    iconButton("list", "Show as a list", toggleList, "graph-list-toggle"),
    iconButton("refresh-cw", "Reload the graph", () => load({ force: true })),
  );
  /* ≤1599 px: the filter groups fold behind a "Filters" disclosure (APG) so the
     toolbar is one row (GS-00b design MINOR-A) and never eats a phone's viewport;
     wider, the button is not shown and the wrapper is display: contents
     (graph_view.css), so nothing changes. */
  const filters = el("div", "graph-filters");
  filters.id = "graph-filters";
  filters.append(tiers, sources, tags, unconnectedLabel, derivedLabel, colour);
  const filtersToggle = el("button", "graph-filters-toggle");
  filtersToggle.type = "button";
  filtersToggle.id = "graph-filters-toggle";
  filtersToggle.setAttribute("aria-controls", "graph-filters");
  filtersToggle.setAttribute("aria-expanded", "false");
  const filtersBadge = el("span", "graph-filters-badge");
  filtersToggle.append(icon("tags"), el("span", "", "Filters"), filtersBadge,
    icon("chevron-down", { className: "graph-filters-chevron" }));
  filtersToggle.addEventListener("click", () => {
    const open = filtersToggle.getAttribute("aria-expanded") !== "true";
    filtersToggle.setAttribute("aria-expanded", String(open));
    toolbar.dataset.filters = open ? "open" : "closed";
  });
  toolbar.dataset.filters = "closed";
  toolbar.append(modes, depth, searchBox, filtersToggle, filters, tools);

  const stage = el("div", "graph-stage");
  const host = el("div", "graph-host");
  host.tabIndex = 0;
  host.setAttribute("role", "application");
  host.setAttribute("aria-roledescription", "graph");
  host.setAttribute("aria-label", "Graph");
  host.setAttribute("aria-describedby", "graph-keys");
  const keys = el("p", "graph-sr", KEY_HELP);
  keys.id = "graph-keys";
  const legend = el("div", "graph-legend");
  legend.setAttribute("aria-label", "Legend");
  const notice = el("div", "graph-notice");
  notice.setAttribute("role", "status");
  const status = el("p", "graph-status");
  status.setAttribute("aria-live", "polite");
  const announcer = el("p", "graph-sr");
  announcer.setAttribute("aria-live", "polite");
  const card = el("div", "graph-card");
  stage.append(host, legend, notice, status, card, keys, announcer);
  const list = el("div", "graph-list");
  /* The stage sits in a body a mode can add panes beside (the Workbench's lens
     rail and inspector, §2.7); hidden with the stage when the List view is open. */
  const body = el("div", "graph-body");
  body.append(stage);
  root.append(toolbar, body, list);

  ui = { root, toolbar, modes, depth, search, count, tiers, sources, unconnected,
    unconnectedLabel, derivedAll, derivedLabel, derivedText, tags, colour, filtersToggle, filtersBadge, host, legend, notice, status, announcer, card, stage, list, body,
    listView: mountGraphList(list, { onOpen: openNote }) };

  search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => applySearch(search.value), SEARCH_DEBOUNCE_MS);
  });
  search.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); applySearch(search.value, { jump: true }); }
  });
  unconnected.addEventListener("change", () => {
    session.unconnected.set(session.mode, unconnected.checked);
    applyFilters();
  });
  derivedAll.addEventListener("change", () => {
    session.derivedAll.set(session.mode, derivedAll.checked);
    load();
  });
  ui.root.closest("section").addEventListener("keydown", onEscape);
  buildModes();
  buildColour();
  buildTags();
  showCard(null);
  makeView();
  syncList();
  subscribe(onStore);
}

function makeView() {
  if (view) view.destroy();
  view = createGraphView(ui.host, {
    view: session.mode,
    onOpen: openNote,
    onSelect: (id) => { showCard(id); hook("onSelect", id); },
    onHover: (id) => hook("onHover", id),
    onStatus: (phase) => { ui.status.textContent = phase === "layout" ? "Laying out…" : ""; },
    onFocus: (id, text) => { ui.announcer.textContent = text; hook("onFocus", id); },
  });
  if (!view) {
    /* No canvas (§2.12): the list is the graph, opened, with a sentence. */
    ui.stage.prepend(sentence(["This browser cannot draw the graph, so it is shown as a list."],
      "graph-notice-line graph-nocanvas"));
    session.listOpen = true;
  }
}

/* Pressed state is synced in place, never by rebuilding a row, so a click
   keeps keyboard focus on the chip that was pressed. */
function syncPressed(box, isPressed) {
  for (const button of box.querySelectorAll(".graph-chip")) {
    button.setAttribute("aria-pressed", String(isPressed(button.dataset.value)));
  }
}

function buildModes() {
  ui.modes.replaceChildren();
  for (const mode of MODES) ui.modes.append(chip(mode.label, mode.name, () => setMode(mode.name)));
  ui.depth.replaceChildren(el("span", "graph-group-label", "Depth"));
  for (const n of [1, 2, 3]) {
    ui.depth.append(chip(String(n), String(n), () => {
      session.depth = n; syncModes(); load();
    }));
  }
  syncModes();
}

function syncModes() {
  syncPressed(ui.modes, (v) => v === session.mode);
  syncPressed(ui.depth, (v) => v === String(session.depth));
  ui.depth.toggleAttribute("hidden", !modeSpec().rooted);
}

function buildColour() {
  ui.colour.replaceChildren(el("span", "graph-group-label", "Colour by"));
  for (const [value, label] of [["tier", "Tier"], ["source", "Source"]]) {
    ui.colour.append(chip(label, value, () => {
      session.colourBy = value; syncPressed(ui.colour, (v) => v === session.colourBy); restyle();
    }));
  }
  syncPressed(ui.colour, (v) => v === session.colourBy);
}

/* GS-00: Plain's Tags chip. Changing it changes the layout universe (tag nodes
   are laid out), so it re-lays out, keeping the positions of every survivor. */
const TAG_LABELS = Object.freeze({ off: "Off", small: "Small", all: "All" });
const TAG_TITLES = Object.freeze({ off: "No tag nodes",
  small: `Tags used by ${M.TAG_SMALL_MIN}–${M.TAG_SMALL_MAX} notes`, all: "Every tag" });
function buildTags() {
  ui.tags.replaceChildren(el("span", "graph-group-label", "Tags"));
  for (const mode of M.TAG_MODES) {
    const button = chip(TAG_LABELS[mode], mode, () => {
      session.tags = mode;
      syncChips();
      if (session.graph && session.graph.nodes.length) draw({ keepPositions: true });
    });
    button.title = TAG_TITLES[mode];
    ui.tags.append(button);
  }
}

/* All derived links: a view that always reads them (the Workbench's diagnostics,
   GS-00 review of the PR-T merge), or the switch where a view has one. */
const derivedAllOn = () => config().derivedDefault === "all"
  || Boolean(config().derivedSwitch && session.derivedAll.get(session.mode));

const ALL = "\u0000all";

/* The chips follow the payload: the sources present, most frequent first.
   Rebuilt only when the payload changes; a click syncs them in place. */
function buildChips() {
  const resetRow = (box, label) => box.replaceChildren(el("span", "graph-group-label", label));
  resetRow(ui.tiers, "Tier");
  ui.tiers.append(chip("All", ALL, () => { session.tiers.clear(); applyFilters(); }));
  for (const [value, label] of [["vault", "Vault"], ["ingested", "Ingested"]]) {
    ui.tiers.append(chip(label, value, () => toggle(session.tiers, value)));
  }
  resetRow(ui.sources, "Source");
  const counts = new Map();
  for (const n of session.graph ? session.graph.nodes : []) {
    if (n.source) counts.set(n.source, (counts.get(n.source) || 0) + 1);
  }
  ui.sources.append(chip("All", ALL, () => { session.sources.clear(); applyFilters(); }));
  for (const [source, n] of [...counts].sort((a, b) => b[1] - a[1])) {
    ui.sources.append(chip(source, source, () => toggle(session.sources, source), String(n)));
  }
  ui.sources.dataset.count = String(counts.size);
  syncChips();
}

function syncChips() {
  const cfg = config();
  syncPressed(ui.tiers, (v) => (v === ALL ? session.tiers.size === 0 : session.tiers.has(v)));
  syncPressed(ui.sources, (v) => (v === ALL ? session.sources.size === 0 : session.sources.has(v)));
  const searchBox = ui.search.closest(".graph-search");
  ui.tiers.toggleAttribute("hidden", !cfg.chips);
  const noSources = ui.sources.dataset.count === "0";
  ui.sources.toggleAttribute("hidden", !cfg.chips || noSources);
  ui.unconnectedLabel.toggleAttribute("hidden", !cfg.chips && !cfg.plain);
  /* Shown only where it can change something: derived links are built and the
     backbone hid some, or it is already on (design review MINOR-3). */
  const meta = session.graph ? session.graph.meta : null;
  const switchUseful = derivedAllOn()
    || Boolean(meta && meta.derivedBuilt && meta.derivedMode === "backbone" && meta.hiddenDerived > 0);
  ui.derivedLabel.toggleAttribute("hidden", !cfg.derivedSwitch || !switchUseful);
  ui.derivedAll.checked = derivedAllOn();
  syncDerivedText(meta);
  ui.tags.toggleAttribute("hidden", !cfg.tagNodes);
  syncPressed(ui.tags, (v) => v === M.tagModeOf({ tags: session.tags }, cfg));
  ui.colour.toggleAttribute("hidden", cfg.plain);
  searchBox.toggleAttribute("hidden", !cfg.search);
  ui.unconnected.checked = showUnconnected();
  /* The disclosure names how many chip rows narrow the graph. Every mode has a
     group to fold now (Plain: Tags, Show unconnected, All links; GS-00). */
  /* GS-00b MINOR-7: and the folded switches a user turned away from the view's
     default (All links on, a Tags mode other than the default). */
  const derivedOn = cfg.derivedSwitch && derivedAllOn() ? 1 : 0;
  const tagsMoved = cfg.tagNodes && M.tagModeOf({ tags: session.tags }, cfg) !== cfg.tagsDefault ? 1 : 0;
  const active = (session.tiers.size ? 1 : 0) + (session.sources.size ? 1 : 0) + derivedOn + tagsMoved;
  ui.filtersBadge.textContent = active ? String(active) : "";
  ui.filtersBadge.toggleAttribute("hidden", !active);
  ui.filtersToggle.setAttribute("aria-label", active ? `Filters, ${active} active` : "Filters");
}

/* "All links", or "All links · 8,572 hidden" while the backbone hides some; the
   full sentence is the switch's title and accessible description. */
function syncDerivedText(meta) {
  const hidden = !derivedAllOn() && meta && meta.derivedMode === "backbone" ? meta.hiddenDerived : 0;
  const n = hidden.toLocaleString("en-US");
  ui.derivedText.textContent = hidden ? `All links \u00b7 ${n} hidden` : "All links";
  const why = hidden ? `${n} weaker shared-participant link${hidden === 1 ? " is" : "s are"} hidden. `
    + "Turn on to show every derived link." : "Every derived link is shown.";
  ui.derivedLabel.title = why;
  ui.derivedAll.setAttribute("aria-description", why);
  session.hiddenLinks = hidden;
  const old = ui.legend.querySelector(".graph-legend-hidden");
  if (old) old.remove();
  const cue = hiddenCue();
  if (cue) ui.legend.append(cue);
}

/* GS-00b design NIT-B: a legend line for the hidden links, shown only where the
   switch folds behind Filters (≤1599 px, graph_view.css). */
function hiddenCue() {
  const n = session.hiddenLinks || 0;
  if (!n) return null;
  const row = el("span", "graph-legend-item graph-legend-hidden");
  row.append(el("span", "graph-legend-line is-dashed"),
    document.createTextNode(`${n.toLocaleString("en-US")} weaker link${n === 1 ? "" : "s"} hidden`));
  return row;
}

function toggle(set, value) {
  if (set.has(value)) set.delete(value); else set.add(value);
  applyFilters();
}

const showUnconnected = () => (session.unconnected.has(session.mode)
  ? session.unconnected.get(session.mode) : !config().hideUnconnected);

/* -------------------------------------------------------------- notices --- */
function setNotice(lines, { retry = false, reset = false } = {}) {
  ui.notice.replaceChildren(...lines);
  if (retry) {
    const button = el("button", "ghost-btn graph-retry", "Retry");
    button.type = "button";
    button.addEventListener("click", () => load({ force: true }));
    ui.notice.append(button);
  }
  if (reset) {
    const button = el("button", "ghost-btn graph-reset", "Reset filters");
    button.type = "button";
    button.addEventListener("click", () => {
      session.tiers.clear(); session.sources.clear();
      session.unconnected.set(session.mode, true);
      applyFilters();
    });
    ui.notice.append(button);
  }
}

function payloadNotices(graph) {
  const lines = [];
  const meta = graph.meta;
  if (!meta.corpusLinked) {
    lines.push(sentence(["Nothing in this brain is linked yet. Wiki links appear when vault notes are synced (",
      { code: "brain vault sync" }, "); derived links come from ", { code: "brain vault relink-derived" }, "."]));
  } else if (!meta.derivedBuilt && !config().plain) {
    /* Plain draws no derived styling, so the notice would explain nothing there. */
    lines.push(sentence(["Derived links have not been built (", { code: "brain vault relink-derived" }, ")."]));
  }
  if (meta.truncatedNodes > 0) {
    const shown = graph.nodes.length.toLocaleString("en-US");
    const total = meta.totalNodes.toLocaleString("en-US");
    const order = meta.root ? "nearest first" : "most connected first";
    lines.push(sentence([`Showing ${shown} of ${total} notes, ${order}.`]));
  }
  return lines;
}

function errorNotice(error) {
  if (error && error.status === 403 && error.code === "graph_withheld") {
    return [[sentence(["The graph is hidden for confidential notes on this server."])], {}];
  }
  if (error && error.status === 403 && error.code === "graph_draft") {
    return [[sentence(["Drafts are not in the graph until published."])], {}];
  }
  if (error && error.status === 503) {
    return [[sentence(["The graph could not be loaded: the database is unavailable."])], { retry: true }];
  }
  if (error instanceof M.MalformedGraphError) {
    return [[sentence(["The graph could not be drawn."])], { retry: true }];
  }
  return [[sentence(["The graph could not be loaded."])], { retry: true }];
}

/* ---------------------------------------------------------------- data --- */
function requestKey() {
  if (modeSpec().rooted) return `${session.rootId}?depth=${session.depth}`;
  return derivedAllOn() ? "all?derived=all" : "all";
}

/* A backbone that hid nothing, with no node or edge cut by a cap, is the
   all-links payload, so a view that wants them all (the Workbench, or the switch)
   reuses it, layout and all. Under a cap the two modes rank differently and
   hidden_derived counts only shipped pairs, so that payload is refetched (GS-00
   audit @ 8d47221e; GS-00b for the edge cap). */
function backboneIsComplete(key) {
  const meta = session.graph.meta;
  return key === "all?derived=all" && session.fetched.key === "all"
    && meta.derivedMode === "backbone" && meta.hiddenDerived === 0
    && meta.truncatedNodes === 0 && meta.truncatedEdges === 0;
}

async function load({ force = false } = {}) {
  if (!ui) return;
  const rooted = modeSpec().rooted;
  if (rooted && !session.rootId) {
    session.graph = null; clearView();
    setNotice([sentence(["Open a note to see its local graph."])]);
    return;
  }
  const key = requestKey();
  const rev = corpusRevision();
  if (!force && session.fetched.rev === rev && session.graph
      && (session.fetched.key === key || backboneIsComplete(key))) {
    session.fetched = { key, rev };
    draw({ keepPositions: true });
    return;
  }
  const token = ++session.token;
  const keep = session.fetched.key === key;
  setLoading(true);
  try {
    const url = rooted
      ? `/api/notes/${encodeURIComponent(session.rootId)}/graph?depth=${session.depth}`
      : derivedAllOn() ? "/api/graph?derived=all" : "/api/graph";
    const payload = await api(url);
    if (token !== session.token) return;
    session.graph = M.normalise(payload);
    session.fetched = { key, rev };
    draw({ keepPositions: keep });
  } catch (error) {
    if (token !== session.token) return;
    session.graph = null;
    session.fetched = { key: null, rev: -1 };
    clearView();
    const [lines, opts] = errorNotice(error);
    setNotice(lines, opts);
  } finally {
    if (token === session.token) setLoading(false);
  }
}

function setLoading(on) {
  ui.root.setAttribute("aria-busy", String(on));
  /* Disabling the pressed control drops keyboard focus to <body>; remember it and
     give it back when the load settles (code review L2). */
  if (on && ui.toolbar.contains(document.activeElement)) session.refocus = document.activeElement;
  for (const control of ui.toolbar.querySelectorAll("button, input")) control.disabled = on;
  if (!on && session.refocus) {
    const target = session.refocus;
    session.refocus = null;
    if (target.isConnected && document.activeElement === document.body) target.focus({ preventScroll: true });
  }
  if (on) { ui.status.textContent = "Loading the graph…"; setNotice([]); }
  else if (ui.status.textContent === "Loading the graph…") ui.status.textContent = "";
}

function clearView() {
  if (view) view.setGraph({ nodes: [], edges: [], byId: new Map(), meta: {} }, { config: config() });
  ui.legend.replaceChildren();
  ui.listView.render([], () => 0);
  ui.host.setAttribute("aria-label", "Graph");
  hook("render", hookContext(), { nodes: [], edges: [] });
}

function draw({ keepPositions }) {
  const graph = session.graph;
  buildChips();
  if (!graph.nodes.length) {
    clearView();
    setNotice([sentence(["Nothing to draw yet. Add a note or ingest something."])]);
    return;
  }
  const rootId = modeSpec().rooted ? graph.meta.root || session.rootId : state.selectedId;
  if (view) {
    view.setFilters(filters());
    view.setStyle({ colourBy: session.colourBy, visited: new Set(readVisited()) });
    view.setGraph(graph, { config: config(), rootId, keepPositions });
  }
  applyFilters();
}

function filters() {
  return { tiers: new Set(session.tiers), sources: new Set(session.sources),
    showUnconnected: showUnconnected(), tags: M.tagModeOf({ tags: session.tags }, config()) };
}

function applyFilters() {
  if (!ui) return;
  syncChips();
  if (!session.graph || !session.graph.nodes.length) return;
  const f = filters();
  if (view) view.setFilters(f);
  const shown = M.visible(session.graph, f, config());
  const degree = M.degree(shown);
  const lines = payloadNotices(session.graph);
  /* "No notes match these filters." only when a chip actually filters (§2.12);
     an unlinked corpus draws its nodes and a rooted view keeps its root
     (graph_model.visible), so nothing else empties the view. */
  const filtering = session.tiers.size > 0 || session.sources.size > 0;
  if (!shown.nodes.length && filtering) {
    setNotice([...lines, sentence(["No notes match these filters."])], { reset: true });
  } else if (!shown.nodes.length) {
    /* Linked elsewhere, but no two of these notes link to each other (a
       truncated payload): orphan hiding left nothing, so say how to see them. */
    setNotice([...lines, sentence(["None of these notes link to each other. Turn on Show unconnected to see them."])],
      { reset: true });
  } else if (isolatedRoot()) {
    setNotice([...lines, sentence(["No links to or from this note."])]);
  } else {
    setNotice(lines);
  }
  const links = shown.edges.length;
  ui.host.setAttribute("aria-label",
    `Graph of ${shown.nodes.length} note${shown.nodes.length === 1 ? "" : "s"} and ${links} link${links === 1 ? "" : "s"}`);
  ui.listView.render(shown.nodes, (id) => degree.get(id) || 0);
  restyle(shown);
  hook("render", hookContext(), shown);
  /* The search survives a chip change (GI:2090), re-counted over what is shown. */
  if (session.query && config().search) applySearch(session.query);
}

/* A rooted view whose root has no link at all in the payload (before any chip):
   the lone node is drawn with this sentence (§2.8's wording). Not said when the
   whole corpus is unlinked: that notice already covers it. */
function isolatedRoot() {
  const graph = session.graph;
  const root = modeSpec().rooted && graph && graph.meta.root;
  if (!root || !graph.meta.corpusLinked) return false;
  return !graph.edges.some((e) => e.src === root || e.dst === root);
}

function restyle(shown) {
  if (!session.graph) return;
  const drawn = shown || M.visible(session.graph, filters(), config());
  if (view) view.setStyle({ colourBy: session.colourBy, visited: new Set(readVisited()) });
  ui.legend.replaceChildren();
  const rootId = modeSpec().rooted ? session.graph.meta.root || session.rootId : state.selectedId;
  for (const item of M.legendItems({ config: config(), colourBy: session.colourBy, nodes: drawn.nodes,
    edges: drawn.edges, sourceColours: M.sourceColours(drawn.nodes), rootId })) {
    const row = el("span", "graph-legend-item");
    const mark = el("span", item.line ? `graph-legend-line is-${item.line}` : "graph-legend-dot");
    if (item.swatch) mark.dataset.token = item.swatch.slice(2);
    if (item.ring) mark.dataset.ring = "true";
    row.append(mark, document.createTextNode(item.label));
    ui.legend.append(row);
  }
  const cue = hiddenCue();
  if (cue) ui.legend.append(cue);
}

/* -------------------------------------------------------------- search --- */
function applySearch(value, { jump = false } = {}) {
  session.query = value;
  if (!session.graph) return;
  const shown = M.visible(session.graph, filters(), config());
  const result = M.search(shown.nodes, value);
  if (view) view.setSearch(result);
  ui.count.textContent = result.matches ? M.matchCountText(result.count) : "";
  if (jump && result.target && view) view.focusNode(result.target, { zoom: JUMP_ZOOM });
}

function clearSearch() {
  clearTimeout(searchTimer);
  session.query = "";
  if (!ui) return;
  ui.search.value = "";
  ui.count.textContent = "";
  if (view) view.setSearch(null);
}

/* ------------------------------------------------------------ open note --- */
async function openNote(id) {
  if (!id || id.startsWith("tag:")) return;
  markVisited(id);
  const { openNote: open } = await import("/static/js/inspector.js");
  document.querySelector('.tab[data-tab="notes"]').click();
  open(id);
}

function showCard(id) {
  ui.card.replaceChildren();
  ui.card.toggleAttribute("hidden", !id);
  if (!id || !session.graph) return;
  const node = session.graph.byId.get(id);
  if (!node) { ui.card.toggleAttribute("hidden", true); return; }
  const button = el("button", "ghost-btn graph-open", "Open note");
  button.type = "button";
  button.addEventListener("click", () => openNote(id));
  ui.card.append(el("strong", "graph-card-title", node.title), button);
}

/* ------------------------------------------------------- list and modes --- */
function toggleList() {
  session.listOpen = !session.listOpen;
  syncList();
}

function syncList() {
  ui.list.toggleAttribute("hidden", !session.listOpen);
  ui.body.toggleAttribute("hidden", session.listOpen && Boolean(view));
  const toggleButton = $("graph-list-toggle");
  if (toggleButton) toggleButton.setAttribute("aria-pressed", String(session.listOpen));
  if (view) { if (session.listOpen) view.pause(); else view.resume(); }
}

function setMode(name) {
  if (name === session.mode) return;
  hook("teardown", hookContext());
  session.mode = name;
  const spec = modeSpec();
  if (spec.rooted && state.selectedId) session.rootId = state.selectedId;
  syncModes();
  hook("setup", hookContext());
  load();
}

function onEscape(event) {
  if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
  event.stopPropagation();
  event.preventDefault();
  if (session.query || ui.search.value) { clearSearch(); return; }
  if (view && view.clearFocus()) { showCard(null); return; }
  if (session.listOpen && view) { session.listOpen = false; syncList(); return; }
  returnToPrevious();
}

function returnToPrevious() {
  const target = session.previousTab && session.previousTab !== "graph" ? session.previousTab : "notes";
  const button = document.querySelector(`.tab[data-tab="${target}"]`);
  if (button) { button.click(); button.focus(); }
}

/* Cleared on note navigation (GI:2090); a note opened anywhere is visited. */
function onStore() {
  if (state.selectedId === session.lastSelected) return;
  session.lastSelected = state.selectedId;
  if (state.selectedId) markVisited(state.selectedId);
  clearSearch();
}

/* -------------------------------------------------------------- exports --- */
export function showGraphTab(previousTab) {
  if (previousTab && previousTab !== "graph") session.previousTab = previousTab;
  if (!ui) build();
  session.lastSelected = state.selectedId;
  const pending = session.pending;
  session.pending = null;
  if (pending) {
    const prior = session.mode;
    const next = M.VIEW_CONFIGS[pending.mode] && MODES.some((m) => m.name === pending.mode)
      ? pending.mode : "global";
    if (next !== prior) hook("teardown", hookContext());
    session.mode = next;
    if (pending.rootId) session.rootId = pending.rootId;
    syncModes();
    /* The same setup setMode runs, so a mode opened from outside (the rail card's
       buttons, ⌘G) is wired exactly as one picked in the toolbar (review L1). */
    if (session.mode !== prior) hook("setup", hookContext());
  } else if (modeSpec().rooted && state.selectedId && state.selectedId !== session.rootId) {
    session.rootId = state.selectedId;
  }
  syncList();
  if (view) view.resume();
  load();
  if (pending && pending.focus !== false) ui.host.focus({ preventScroll: true });
}

export function hideGraphTab() {
  if (view) view.pause();
}

export function openGraph(mode, rootId) {
  session.pending = { mode, rootId: rootId || null };
  const tab = document.querySelector('.tab[data-tab="graph"]');
  if (tab) tab.click();
}

export function toggleGraph() {
  if (document.body.dataset.tab === "graph") { returnToPrevious(); return; }
  if (state.selectedId) openGraph("local", state.selectedId);
  else openGraph("global", null);
}

export function focusSearch() {
  if (!ui || !config().search) return false;
  ui.search.focus();
  ui.search.select();
  return true;
}

/* For the browser suites and scripts/measure_graph_view.py. */
export function currentView() {
  return view;
}

registerMode("workbench", { ...workbenchMode, label: "Workbench", before: "plain" });
