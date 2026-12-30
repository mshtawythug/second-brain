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
import { sentence, errorNotice, payloadNotices, iconButton, renderNotice } from "/static/js/graph_messages.js";
import { graphAccess, mountNavigation, plainKey, refused } from "/static/js/graph_navigation.js";
import { corpusRevision, onCorpusRevision, state, subscribe } from "/static/js/store.js";
import * as M from "/static/graph_model.js";
import { createGraphView } from "/static/js/graph_canvas.js";
import { ALL, buildChips, chip, group, mountWhen, syncPressed } from "/static/js/graph_filters.js";
import { mountLinks, nodeLegend, linkLegend, scopeText } from "/static/js/graph_links.js";
import { mountOverview } from "/static/js/graph_overview.js";
import { mountGraphList, mountListHint } from "/static/js/graph_list.js";
import { workbenchMode } from "/static/js/workbench.js";

const VISITED_KEY = "brain-ui-graph-visited";
const SEARCH_DEBOUNCE_MS = 100;
const JUMP_ZOOM = 2;
const KEY_HELP = "Arrow keys move between notes; ] and [ step through the neighbours; "
  + "Enter opens a note, group or tag list. Shift+Enter or Backspace collapses a member’s group. "
  + "Shift-click or tap to select. F focuses a note in Local, E expands its neighbours there. "
  + "+ and - zoom, 0 fits, / searches, Escape goes back.";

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
  active: false, explicit: false, loading: false,
  mode: "global", depth: 1, rootId: null, previousTab: "notes",
  tiers: new Set(), sources: new Set(), unconnected: new Map(), colourBy: "tier",
  linkModes: new Map(), focusedLinks: new Set(), tags: null,
  query: "", pending: null, fetched: { key: null, rev: -1 }, token: 0,
  graph: null, listOpen: false, lastSelected: null, refocus: null,
};
let ui = null;
let view = null;
let searchTimer = 0;

/* -------------------------------------------------------------- helpers --- */
const config = () => M.VIEW_CONFIGS[session.mode];
const modeSpec = () => MODES.find((m) => m.name === session.mode) || MODES[0];
const hook = (name, ...args) => { const fn = modeSpec()[name]; return fn ? fn(...args) : undefined; };
const hookContext = () => ({
  view, ui, openNote, graph: session.graph, filters: filters(),
  refresh: () => load({ force: true }),
});

function readVisited() {
  try { return JSON.parse(localStorage.getItem(VISITED_KEY) || "[]"); } catch (e) { return []; }
}
function markVisited(id) {
  if (!id || id.startsWith("tag:")) return;
  try { localStorage.setItem(VISITED_KEY, JSON.stringify(M.visited(readVisited(), id))); } catch (e) { /* storage off */ }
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
  const when = mountWhen(root, session, applyFilters);
  const tiers = group("Tier", "graph-tiers");
  const sources = group("Source", "graph-sources");
  const unconnectedLabel = el("label", "graph-switch");
  const unconnected = switchInput();
  unconnected.id = "graph-unconnected";
  unconnectedLabel.append(unconnected, document.createTextNode("Show unconnected"));
  const links = group("Links", "graph-links");
  const linkControls = mountLinks(links, chip, value => {
    if (linkMode() === value && session.graph) return;
    session.linkModes.set(session.mode, value);
    load();
  }, on => {
    if (on) session.focusedLinks.add(session.mode);
    else session.focusedLinks.delete(session.mode);
    syncChips();
    restyle();
  });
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
  /* ≤780 px: the filter groups fold behind a "Filters" disclosure (APG) so
     the toolbar never eats the phone's viewport; wider, the button is not shown
     and the wrapper is display: contents (graph_view.css), so nothing changes. */
  const filters = el("div", "graph-filters");
  filters.id = "graph-filters";
  filters.append(tiers, sources, tags, unconnectedLabel, links, when.box, colour);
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
  stage.append(host, legend, notice, status, card, keys);
  const list = el("div", "graph-list");
  /* The stage sits in a body a mode can add panes beside (the Workbench's lens
     rail and inspector, §2.7); hidden with the stage when the List view is open. */
  const body = el("div", "graph-body");
  body.append(stage);
  const scope = el("div", "graph-scope");
  scope.setAttribute("role", "status");
  const linkKey = el("div", "graph-link-legend");
  linkKey.setAttribute("role", "group");
  linkKey.setAttribute("aria-label", "Link legend");
  const overview = mountOverview({
    redraw: () => draw({ keepPositions: false }), update: applyFilters,
    announce: text => { announcer.textContent = text; }, selected: () => state.selectedId,
  });
  const navigation = mountNavigation(root, session, {
    focus: focusLocal, reset: () => load({ force: true }), invalidate, merge: mergeLocal,
    focusRow: id => ui.listView.focusNote(id),
  });
  const hint = mountListHint(() => { toggleList(); ui.listView.focusCaption(); });
  root.append(toolbar, overview.bar, linkKey, scope, hint.bar, navigation.bar, body, list, announcer);

  ui = { root, hint, navigation, overview, when, toolbar, modes, depth, search, count, tiers, sources, unconnected,
    unconnectedLabel, links, linkControls, scope, linkKey, tags, colour, filtersToggle, filtersBadge, host, legend, notice, status, announcer, card, stage, list, body,
    listView: mountGraphList(list, { navigation, onGroup: g => overview.toggle(g, "list"), onOpen: openNote, onTag: (id) => {
      if (id) view?.focusNode(id);
      else view?.clearFocus();
      showCard(null);
    } }) };

  search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => applySearch(search.value), SEARCH_DEBOUNCE_MS);
  });
  search.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && plainKey(event)) {
      event.preventDefault(); clearTimeout(searchTimer); applySearch(search.value, { jump: true });
    }
  });
  unconnected.addEventListener("change", () => {
    session.unconnected.set(session.mode, unconnected.checked);
    applyFilters();
  });
  ui.root.closest("section").addEventListener("keydown", onEscape);
  buildModes();
  buildColour();
  buildTags();
  showCard(null);
  makeView();
  syncList();
  subscribe(onStore);
  onCorpusRevision(() => { if (session.loading || session.graph) invalidate("The graph has changed. Reload to continue."); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { ui.navigation.cancel(); cancelLoad(); }
    else if (session.active && session.loading) load({ force: true });
  });
}

function makeView() {
  if (view) view.destroy();
  view = createGraphView(ui.host, {
    view: session.mode,
    onOpen: openNote, shiftSelect: () => session.mode !== "workbench",
    onMove: ui.overview.move,
    onCollapse: id => ui.overview.fold(id),
    onClear: () => { ui.navigation.select(null); ui.listView.focus(null); showCard(null); },
    onSelect: (id) => { ui.navigation.select(id); ui.listView.focus(id); showCard(id); hook("onSelect", id); },
    onHover: (id) => hook("onHover", id),
    onStatus: (phase) => { ui.status.textContent = phase === "layout" ? "Laying out…" : ""; },
    onFocus: (id, text) => {
      showCard(null);
      ui.navigation.select(id);
      ui.listView.focus(id);
      ui.announcer.textContent = text;
      hook("onFocus", id);
    },
  });
  if (!view) {
    /* No canvas (§2.12): the list is the graph, opened, with a sentence. */
    ui.stage.prepend(sentence(["This browser cannot draw the graph, so it is shown as a list."],
      "graph-notice-line graph-nocanvas"));
    session.listOpen = true;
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
  small: `Tags used by ${M.TAG_SMALL_MIN}–${M.TAG_SMALL_MAX} notes`,
  all: `Focus tags used by more than ${M.TAG_SMALL_MAX} notes to show their links` });
function buildTags() {
  ui.tags.replaceChildren(el("span", "graph-group-label", "Tags"));
  for (const mode of M.TAG_MODES) {
    const button = chip(TAG_LABELS[mode], mode, () => {
      session.tags = mode;
      syncChips();
      if (session.graph && session.graph.nodes.length) draw({ keepPositions: true });
    });
    button.title = TAG_TITLES[mode];
    button.setAttribute("aria-description", button.title);
    ui.tags.append(button);
  }
}

const focusOnly = () => session.focusedLinks.has(session.mode);
const linkMode = () => config().derivedDefault || session.linkModes.get(session.mode) || "backbone";

function syncChips() {
  const cfg = config();
  ui.when.sync(cfg);
  syncPressed(ui.tiers, (v) => (v === ALL ? session.tiers.size === 0 : session.tiers.has(v)));
  syncPressed(ui.sources, (v) => (v === ALL ? session.sources.size === 0 : session.sources.has(v)));
  const searchBox = ui.search.closest(".graph-search");
  ui.tiers.toggleAttribute("hidden", !cfg.chips);
  ui.sources.querySelector(".graph-group-label").textContent = session.sources.has(null)
    ? "Source · unnamed only" : "Source";
  const noSources = ui.sources.dataset.count === "0";
  ui.sources.toggleAttribute("hidden", !cfg.chips || (noSources && !session.sources.size));
  ui.unconnectedLabel.toggleAttribute("hidden", !cfg.chips && !cfg.plain);
  ui.linkControls.sync(session.graph, cfg, linkMode(), focusOnly());
  syncPressed(ui.links, (v) => v === linkMode());
  ui.tags.toggleAttribute("hidden", !cfg.tagNodes);
  syncPressed(ui.tags, (v) => v === M.tagModeOf({ tags: session.tags }, cfg));
  ui.colour.toggleAttribute("hidden", cfg.plain);
  searchBox.toggleAttribute("hidden", !cfg.search);
  ui.unconnected.checked = showUnconnected();
  const derivedOn = cfg.linkChoices && linkMode() !== "backbone" ? 1 : 0;
  const tagsMoved = cfg.tagNodes && M.tagModeOf({ tags: session.tags }, cfg) !== cfg.tagsDefault ? 1 : 0;
  const active = (cfg.chips && session.tiers.size ? 1 : 0)
    + (cfg.chips && session.sources.size ? 1 : 0) + derivedOn + tagsMoved + Number(focusOnly())
    + Number(ui.when.active());
  ui.filtersBadge.textContent = active ? String(active) : "";
  ui.filtersBadge.toggleAttribute("hidden", !active);
  ui.filtersToggle.setAttribute("aria-label", active ? `Filters, ${active} active` : "Filters");
}

const showUnconnected = () => (session.unconnected.has(session.mode)
  ? session.unconnected.get(session.mode) : !config().hideUnconnected);

function setNotice(lines, options) {
  renderNotice(ui, session, load, applyFilters, lines, options);
}

/* ---------------------------------------------------------------- data --- */
function graphUrl() {
  if (modeSpec().rooted) {
    return `/api/notes/${encodeURIComponent(session.rootId)}/graph?depth=${session.depth}`;
  }
  return linkMode() === "backbone" ? "/api/graph" : `/api/graph?derived=${linkMode()}`;
}

/* A backbone that hid nothing, with no node or edge cut by a cap, is the
   all-links payload, so a view that wants them all (the Workbench)
   reuses it, layout and all. Under a cap the two modes rank differently and
   hidden_derived counts only shipped pairs, so that payload is refetched (GS-00
   audit @ 8d47221e; GS-00b for the edge cap). */
function backboneIsComplete(key) {
  const meta = session.graph.meta;
  return session.mode === "workbench" && key === "/api/graph?derived=all"
    && session.fetched.key === "/api/graph"
    && meta.derivedMode === "backbone" && meta.hiddenDerived === 0
    && meta.truncatedNodes === 0 && meta.truncatedEdges === 0;
}

function cancelLoad() {
  session.token++;
  session.request?.abort();
  ui.navigation.cancel();
}

function invalidate(message) {
  cancelLoad();
  session.graph = null;
  session.returnFocus = false;
  session.fetched = { key: null, rev: -1 };
  clearSearch(); clearView(); buildChips(ui, session, applyFilters); syncChips(); setLoading(false);
  session.listOpen = !view; syncList();
  setNotice([sentence([message])], { retry: true });
}

function mergeLocal(result, id) {
  session.graph = result.graph;
  session.fetched.key = null;
  view?.expand(result.graph, id, result.addedIds);
  buildChips(ui, session, applyFilters);
  applyFilters({ preserve: true });
}

function focusLocal(id) {
  session.explicit = session.returnFocus = true;
  session.rootId = id;
  session.depth = 1;
  clearSearch();
  if (session.mode !== "local") setMode("local");
  else { syncModes(); load({ force: true }); }
}

async function load({ force = false } = {}) {
  if (!ui || !session.active) return;
  cancelLoad();
  const token = session.token;
  const rooted = modeSpec().rooted;
  const access = session.requestAccess = graphAccess();
  if (rooted && refused(session.rootId)) {
    invalidate("This note’s graph is unavailable."); return;
  }
  if (rooted && !session.rootId) {
    session.graph = null; clearView(); syncChips(); setLoading(false);
    setNotice([sentence(["Open a note to see its local graph."])]);
    return;
  }
  const key = graphUrl();
  const rev = corpusRevision();
  if (!force && session.fetched.rev === rev && session.fetched.access === access && session.graph
      && (session.fetched.key === key || backboneIsComplete(key))) {
    session.fetched = { key, rev, access };
    draw({ keepPositions: true });
    setLoading(false);
    return;
  }
  const keep = session.fetched.key === key;
  const current = () => {
    if (token !== session.token || !session.active || document.hidden) return false;
    if (rev === corpusRevision() && access === graphAccess()) return true;
    invalidate("The graph has changed. Reload to continue.");
    return false;
  };
  hook("suspend");
  setLoading(true);
  try {
    session.request = new AbortController();
    const payload = await api(key, { signal: session.request.signal });
    if (!current()) return;
    session.graph = M.normalise(payload);
    if (rooted && session.explicit && (session.graph.meta.root !== session.rootId
        || payload.scope !== "note" || payload.derived_mode !== "backbone"
        || session.graph.meta.depth !== session.depth || !session.graph.byId.has(session.rootId))) {
      invalidate("Could not verify the requested neighbourhood."); return;
    }
    session.fetched = { key, rev, access };
    draw({ keepPositions: keep });
    if (session.returnFocus) {
      session.returnFocus = false;
      setLoading(false);
      if (session.listOpen) ui.listView.focusNote(session.rootId);
      else ui.host.focus({ preventScroll: true });
    }
  } catch (error) {
    if (!current()) return;
    if (error.status === 403 || error.status === 404) {
      clearSearch(); session.listOpen = !view; syncList();
    }
    session.graph = null;
    session.fetched = { key: null, rev: -1 };
    clearView(); buildChips(ui, session, applyFilters); syncChips();
    const [lines, opts] = errorNotice(error);
    setNotice(lines, opts);
  } finally {
    if (session.loading && token === session.token) setLoading(false);
  }
}

function setLoading(on) {
  session.loading = on; ui.navigation.bar.inert = on;
  ui.overview.bar.inert = ui.list.inert = ui.stage.inert = on;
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
  syncHint();
  if (on) { ui.status.textContent = "Loading the graph…"; setNotice([]); }
  else if (ui.status.textContent === "Loading the graph…") ui.status.textContent = "";
}

function clearView() {
  ui.hint.update(null);
  syncHint();
  ui.navigation.update([]);
  ui.announcer.textContent = "";
  ui.stage.removeAttribute("data-detail");
  ui.overview.sync(session.mode, null);
  showCard(null);
  if (view) view.setGraph({ nodes: [], edges: [], byId: new Map(), meta: {} }, { config: config() });
  ui.legend.replaceChildren();
  ui.scope.textContent = "";
  ui.linkKey.replaceChildren();
  ui.listView.render([], () => 0);
  ui.host.setAttribute("aria-label", "Graph");
  hook("render", hookContext(), { nodes: [], edges: [] });
}

function draw({ keepPositions }) {
  const graph = session.graph;
  ui.when.begin();
  buildChips(ui, session, applyFilters);
  syncChips();
  ui.overview.sync(session.mode, graph);
  if (!graph.nodes.length) {
    clearView();
    setNotice([sentence(["Nothing to draw yet. Add a note or ingest something."])]);
    return;
  }
  const rootId = modeSpec().rooted ? graph.meta.root || session.rootId : state.selectedId;
  if (view) {
    view.setFilters(filters());
    view.setStyle({ colourBy: session.colourBy, focusOnly: focusOnly(), visited: new Set(readVisited()) });
    if (!ui.overview.enabled()) view.setGraph(graph, { config: config(), rootId, keepPositions });
  }
  applyFilters({ dayReady: true });
}

function filters() {
  return { ...ui.when.filters(), tiers: new Set(session.tiers), sources: new Set(session.sources),
    showUnconnected: showUnconnected(), tags: M.tagModeOf({ tags: session.tags }, config()) };
}

function applyFilters({ focus = null, origin, preserve = false, dayReady = false } = {}) {
  if (!ui) return;
  if (!dayReady) ui.when.begin();
  syncChips();
  if (!session.graph || !session.graph.nodes.length) return;
  const f = filters();
  ui.announcer.textContent = "";
  if (config().plain && !preserve) view?.clearFocus();
  showCard(null);
  const shown = M.visible(session.graph, f, config());
  const projection = ui.overview.render(shown);
  if (projection) {
    view?.setProjection(projection, config(), state.selectedId, focus || (preserve && ui.listView.tag()));
    if (origin === "canvas") {
      ui.host.focus({ preventScroll: true });
      if (ui.overview.groupFor(focus)?.expanded) showCard(focus);
    }
  } else view?.setFilters(f);
  ui.scope.textContent = scopeText(session.graph, session.mode === "workbench");
  const notes = shown.nodes.filter((n) => n.tier !== "tag");
  const edges = shown.edges.filter((e) => e.kind !== "tag");
  ui.navigation.update(notes);
  const degree = M.degree({ nodes: notes, edges });
  const lines = payloadNotices(session.graph, config().plain);
  // A link mode can leave only orphans even without a chip filter.
  const filtering = config().chips && (session.tiers.size > 0 || session.sources.size > 0 || ui.when.active());
  const partial = session.mode === "workbench"
    && (session.graph.meta.truncatedNodes > 0 || session.graph.meta.truncatedEdges > 0);
  if (!shown.nodes.length && partial) {
    setNotice([...lines, sentence(["No notes on the canvas with these filters."])], { reset: true });
  } else if (!shown.nodes.length && filtering) {
    setNotice([...lines, sentence(["No notes match these filters."])], { reset: true });
  } else if (!shown.nodes.length) {
    // Strong can omit the last remaining relationship. A capped response
    // can also have no connected pairs among the notes it returned.
    const suggest = linkMode() === "strong" && session.graph.meta.hiddenDerived > 0
      ? " Choose Backbone to include shared-participant links." : "";
    setNotice([...lines, sentence([`No notes are linked in this view.${suggest} Turn on Show unconnected to see the notes.`])],
      { reset: true });
  } else if (isolatedRoot()) {
    setNotice([...lines, sentence(["No links to or from this note."])]);
  } else {
    setNotice(lines);
  }
  const links = edges.length;
  ui.host.setAttribute("aria-label",
    `Graph of ${notes.length} note${notes.length === 1 ? "" : "s"} and ${links} link${links === 1 ? "" : "s"}`);
  ui.listView.render(shown.nodes, (id) => degree.get(id) || 0, projection?.drawing.groups, preserve);
  restyle(shown);
  hook("render", hookContext(), shown);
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
  if (view) view.setStyle({ colourBy: session.colourBy, focusOnly: focusOnly(), visited: new Set(readVisited()) });
  const root = modeSpec().rooted ? session.graph.meta.root || session.rootId : state.selectedId;
  const groups = ui.overview.current();
  ui.hint.update(M.listOffer(groups || drawn, focusOnly()));
  syncHint();
  // Both Local and Overview need an unobstructed drawing after expansion.
  ui.stage.toggleAttribute("data-detail", session.mode === "local" || Boolean(groups));
  nodeLegend(ui.legend, groups || drawn, config(), session.colourBy, groups?.representative.get(root) || root);
  ui.linkKey.replaceChildren();
  ui.linkControls.available(Boolean(view && drawn.edges.some(e => e.kind === "tag" || e.kind === "derived")));
  linkLegend(ui.linkKey, session.graph, drawn, ui.linkControls.choice() ? linkMode() : null, ui.linkControls.display());
  ui.when.describe(ui.linkKey);
  ui.listView.appendPicker(ui.linkKey);
}

/* -------------------------------------------------------------- search --- */
function applySearch(value, { jump = false } = {}) {
  session.query = value;
  if (!session.graph) return;
  const shown = M.visible(session.graph, filters(), config());
  const result = M.search(shown.nodes.filter((n) => n.tier !== "tag"), value);
  if (jump && result.target) ui.overview.jump(result.target);
  view?.setSearch(ui.overview.projectMatches(result));
  ui.count.textContent = result.matches ? M.matchCountText(result.count) : "";
  if (jump && result.target) {
    showCard(null);
    ui.navigation.select(result.target);
    ui.listView.focus(result.target);
    if (session.listOpen) ui.listView.focusNote(result.target);
    else ui.host.focus({ preventScroll: true });
    view?.focusNode(result.target, { zoom: JUMP_ZOOM });
  }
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
  if (!id) return;
  if (id.startsWith("group:")) return ui.overview.toggle(ui.overview.groupFor(id), "canvas");
  if (id.startsWith("tag:")) {
    ui.listView.focus(id);
    view?.focusNode(id);
    session.listOpen = true;
    syncList();
    $("graph-tag-focus-picker")?.focus();
    return;
  }
  markVisited(id);
  const { openNote: open } = await import("/static/js/inspector.js");
  document.querySelector('.tab[data-tab="notes"]').click();
  open(id);
}

function showCard(id) {
  ui.card.replaceChildren();
  ui.card.toggleAttribute("hidden", !id);
  if (!id || !session.graph) return;
  const node = session.graph.byId.get(id) || view?.visibleNodes().find((n) => n.id === id);
  if (!node) { ui.card.toggleAttribute("hidden", true); return; }
  ui.overview.card(ui.card, node, openNote);
}

/* ------------------------------------------------------- list and modes --- */
function toggleList() {
  session.listOpen = !session.listOpen;
  syncList();
}

function syncHint() {
  ui.hint.sync(session.active && view && session.graph && !session.loading && !session.listOpen);
}

function syncList() {
  syncHint();
  ui.navigation.render();
  ui.list.toggleAttribute("hidden", !session.listOpen);
  if (session.listOpen) ui.listView.reveal();
  ui.body.toggleAttribute("hidden", session.listOpen && Boolean(view));
  const toggleButton = $("graph-list-toggle");
  if (toggleButton) toggleButton.setAttribute("aria-pressed", String(session.listOpen));
  if (view) { if (session.listOpen || !session.active) view.pause(); else view.resume(); }
}

function setMode(name) {
  if (name === session.mode) return;
  hook("teardown", hookContext());
  session.mode = name;
  const spec = modeSpec();
  if (!spec.rooted) session.explicit = session.returnFocus = false;
  if (spec.rooted && !session.explicit && state.selectedId) session.rootId = state.selectedId;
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
  if (session.listOpen && view) { toggleList(); $("graph-list-toggle").focus(); return; }
  returnToPrevious();
}

function returnToPrevious() {
  const target = session.previousTab && session.previousTab !== "graph" ? session.previousTab : "notes";
  const button = document.querySelector(`.tab[data-tab="${target}"]`);
  if (button) { button.click(); button.focus(); }
}

/* Cleared on note navigation (GI:2090); a note opened anywhere is visited. */
function onStore() {
  if ((session.loading || session.graph) && session.requestAccess !== graphAccess()) {
    invalidate("Graph access changed. Reload to continue.");
  }
  if (state.selectedId === session.lastSelected) return;
  session.lastSelected = state.selectedId;
  if (state.selectedId) markVisited(state.selectedId);
  clearSearch();
}

/* -------------------------------------------------------------- exports --- */
export function showGraphTab(previousTab) {
  if (previousTab && previousTab !== "graph") session.previousTab = previousTab;
  session.active = true;
  if (!ui) build();
  ui.when.show(true);
  session.lastSelected = state.selectedId;
  const pending = session.pending;
  session.pending = null;
  if (pending) {
    const prior = session.mode;
    const next = M.VIEW_CONFIGS[pending.mode] && MODES.some((m) => m.name === pending.mode)
      ? pending.mode : "global";
    if (next !== prior) hook("teardown", hookContext());
    session.mode = next;
    session.explicit = false;
    if (pending.rootId) session.rootId = pending.rootId;
    syncModes();
    /* The same setup setMode runs, so a mode opened from outside (the rail card's
       buttons, ⌘G) is wired exactly as one picked in the toolbar (review L1). */
    if (session.mode !== prior) hook("setup", hookContext());
  } else if (modeSpec().rooted && !session.explicit && state.selectedId && state.selectedId !== session.rootId) {
    session.rootId = state.selectedId;
  }
  syncList();
  // A merged Local session is never a depth cache. Restore that same
  // session only when returning directly from a different tab.
  const expanded = !pending && !session.loading && session.mode === "local"
    && session.graph?.meta.expanded && session.rootId === session.graph.meta.root
    && session.fetched.rev === corpusRevision() && session.fetched.access === graphAccess();
  if (!expanded) load();
  if (pending && pending.focus !== false) ui.host.focus({ preventScroll: true });
}

export function hideGraphTab() {
  session.active = false;
  if (ui) { cancelLoad(); syncHint(); }
  ui?.when.show(false);
  hook("suspend");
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
