/* graph_rail.js — the rail's "Graph view" card (U2-02 §2.8; PR-U retires the ring).
 *
 * THE CARD, FIRST IN THE NOTE'S RAIL (U2-12, `#note-aside`). It goes in through
 * `placeInspectorBlock` (dom.js), which holds the ONE order of the rail's cards —
 * this graph, the table of contents, Related, Linked from — whatever order their
 * fetches resolve in.
 *
 * WHAT IT DRAWS. The local graph of the open note in the Rail view config
 * (graph_model.VIEW_CONFIGS.rail, §2.5), on the same canvas renderer as the Graph
 * tab (graph_canvas.js): labels with hub boost and collision culling, every
 * depth-1 neighbour named at rest (§2.6 ruling), recency sizing, hover highlight
 * and tooltip, drag, ⌘/Ctrl+wheel or pinch zoom (a plain wheel scrolls the rail:
 * a wheel that zooms inside a scrolling column is a trap), click to open. Above
 * the canvas: "Search graph…" and the four buttons, which open Graph tab modes
 * ONLY through `openGraph(mode, rootId)` (graph_tab.js; this module never edits
 * the tab). Under it: the compact legend and the depth control (1 | 2 | 3,
 * persisted in `brain-ui-graph-depth`).
 *
 * LAZY. graph_canvas.js imports the vendored d3 modules, so it is imported only
 * when a note with a rail graph is shown (§2.9: nothing under /static/vendor/ at
 * boot), and graph_tab.js only when a button is pressed.
 *
 * ONE perNoteFetch PER DEPTH (`graph?depth=N`, note_fetch.js unchanged): the
 * cache, the revision key, the failure sentinel and the stale-response guard are
 * that module's. A failed or malformed payload caches `null` and the card is
 * silent (§2.12). The card and its view survive every dispatch that does not
 * change what it shows; a save (new revision) or a depth change re-lays the same
 * view out, and a new note builds a new card.
 *
 * NO innerHTML. Every title and sentence reaches the page through textContent
 * (el()) or the canvas's fillText. None of the states offers to run a build.
 */

import { el, placeInspectorBlock, railCard, railHost } from "/static/js/dom.js";
import { icon } from "/static/js/icons.js";
import { perNoteFetch } from "/static/js/note_fetch.js";
import {
  isConfidentialNote, noteKey, servesConfidential, state, subscribe,
} from "/static/js/store.js";
import * as M from "/static/graph_model.js";

const DEPTH_KEY = "brain-ui-graph-depth";
const DEPTHS = Object.freeze([1, 2, 3]);
const SEARCH_DEBOUNCE_MS = 100;
const JUMP_ZOOM = 2;
const CARD_LABEL = "Graph view";
const KEY_HELP = "Arrow keys move between notes; ] and [ step through the neighbours; "
  + "Enter opens the note; + and - zoom; 0 fits; ⌘ or Ctrl and the wheel zooms.";

/* §2.8 / §2.12 wording, one place. */
const TEXT = Object.freeze({
  refused: "The graph is hidden for confidential notes on this server.",
  draft: "Drafts are not in the graph until published.",
  isolated: "No links to or from this note",
  unlinked: ["No links in this vault yet — run ", { code: "brain vault sync" }, "."],
  /* Split so the import scan never reads this sentence as a module specifier
     (tests/test_ui_static_assets.py); the sentence is §2.12's, word for word. */
  underived: ["Derived links come from" + " ", { code: "brain vault relink-derived" }, "."],
  layout: "Laying out…",
});

/* The four buttons (§2.8, old GT:263-351), in order: label, icon, mode, rooted. */
const BUTTONS = Object.freeze([
  ["Local graph", "maximize-2", "local", true],
  ["Workbench", "scan-search", "workbench", true],
  ["Global graph (plain)", "grid-3x3", "plain", false],
  ["Global graph", "globe", "global", false],
]);

let wired = false;
let card = null;          /* { noteId, key, depth, root, host, view, ... } or null */
let canvasModule = null;  /* the import() promise for graph_canvas.js */

/* --------------------------------------------------------------- depth --- */
/* With storage off the choice still lasts the session, here. */
let memoryDepth = 1;

function readDepth() {
  try {
    const n = Number(localStorage.getItem(DEPTH_KEY));
    return DEPTHS.includes(n) ? n : 1;
  } catch (e) { return memoryDepth; }
}
function writeDepth(n) {
  memoryDepth = n;
  try { localStorage.setItem(DEPTH_KEY, String(n)); } catch (e) { /* storage off: memoryDepth */ }
}

/* A payload graph_model cannot read is a failure: `null`, which draws nothing. */
function safeNormalise(payload) {
  try { return M.normalise(payload); } catch (e) { return null; }
}
const fetchers = new Map(DEPTHS.map((n) => [n, perNoteFetch({
  endpoint: `graph?depth=${n}`, normalise: safeNormalise, failed: null,
  rerender: () => renderGraph(),
})]));

/* ------------------------------------------------------------- wiring --- */
/* Idempotent, like wireMarginalia(): a second call must not register a second
   subscriber drawing a second card over the first. */
export function wireGraph() {
  if (wired) return;
  wired = true;
  subscribe(renderGraph);
  renderGraph();
}

/* MIRRORS routes_graph.note_graph's gate EXACTLY, and the two change together:
   the route refuses the graph of a confidential root unless the session serves
   confidential TITLES. This is the ONE place the client decides it. */
function graphRefusedHere(note) {
  return isConfidentialNote(note) && !servesConfidential("serve_confidential_titles");
}

function renderGraph() {
  const host = railHost();
  if (!host) return;
  const note = state.note;
  /* Editing: a graph beside raw markdown describes a rendering the reader is not
     looking at. Withheld: nothing about a withheld note is drawn or asked for. */
  if (!note || state.editing || note.withheld) { dropCard(); return; }
  /* Refused or draft: say so and do NOT ask (the request could only be a 403). */
  if (graphRefusedHere(note)) { showNotice(host, note, "refused", TEXT.refused); return; }
  if (note.draft) { showNotice(host, note, "draft", TEXT.draft); return; }

  const depth = card && card.noteId === note.id && card.depth ? card.depth : readDepth();
  const graph = fetchers.get(depth)(note);
  const key = `${noteKey(note.id)}|${depth}`;
  /* In flight: a card for this note keeps showing what it has until the answer
     lands (a depth change, a save); for a new note there is nothing yet (§2.12). */
  if (graph === undefined) {
    if (!card || card.noteId !== note.id || card.notice) dropCard();
    else keepPlaced(host);
    return;
  }
  if (graph === null || !graph.byId.has(note.id)) { dropCard(); return; }
  if (card && card.noteId === note.id && !card.notice && card.key === key) { keepPlaced(host); return; }
  showGraph(host, note, graph, depth, key);
}

/* The rail may have been rebuilt under the card; put it back in its slot. */
function keepPlaced(host) {
  if (card && !card.root.isConnected) placeInspectorBlock(host, card.root);
}

function dropCard() {
  if (!card) return;
  clearTimeout(card.searchTimer);
  if (card.view) card.view.destroy();
  card.root.remove();
  card = null;
}

/* A card that is only a sentence: the refused and draft states. */
function showNotice(host, note, kind, text) {
  if (card && card.noteId === note.id && card.notice === kind) { keepPlaced(host); return; }
  dropCard();
  const root = railCard("figure", "local-graph", CARD_LABEL);
  root.append(el("p", `rail-graph-note rail-graph-${kind}`, text));
  card = { noteId: note.id, notice: kind, root };
  placeInspectorBlock(host, root);
}

/* --------------------------------------------------------------- graph --- */
function showGraph(host, note, graph, depth, key) {
  const sameNote = card && card.noteId === note.id && !card.notice;
  if (!sameNote) {
    dropCard();
    card = buildCard(note.id, depth);
    placeInspectorBlock(host, card.root);
  } else {
    keepPlaced(host);
  }
  /* The same note again (a save, another depth): nodes already placed stay put. */
  const keepPositions = card.key !== null;
  card.key = key;
  card.depth = depth;
  card.graph = graph;
  syncDepth();
  drawCaption();
  ensureView().then((view) => {
    if (!view || !card || card.graph !== graph) return;
    view.setGraph(graph, { config: M.VIEW_CONFIGS.rail, rootId: note.id, keepPositions });
    view.setFilters({ tiers: new Set(), sources: new Set(), showUnconnected: true });
    drawLegend();
    if (card.query) applySearch(card.query);
  });
}

/* The view is made once per card, after graph_canvas.js has loaded. No canvas
   (§2.12): no card; "Linked from" carries the links. */
function ensureView() {
  const mine = card;
  if (mine.viewReady) return mine.viewReady;
  canvasModule ||= import("/static/js/graph_canvas.js");
  mine.viewReady = canvasModule.then((mod) => {
    if (card !== mine) return null;
    mine.view = mod.createGraphView(mine.host, {
      view: "rail",
      wheelNeedsModifier: true,
      onOpen: openNoteById,
      onStatus: (phase) => { mine.status.textContent = phase === "layout" ? TEXT.layout : ""; },
      onFocus: (id, text) => { mine.announcer.textContent = text; },
    });
    if (!mine.view) dropCard();
    return mine.view;
  }, () => { if (card === mine) dropCard(); return null; });
  return mine.viewReady;
}

function buildCard(noteId, depth) {
  const root = railCard("figure", "local-graph", CARD_LABEL);
  root.setAttribute("aria-label", CARD_LABEL);
  const tools = el("div", "rail-graph-tools");
  tools.setAttribute("role", "group");
  tools.setAttribute("aria-label", "Open in the Graph tab");
  for (const [label, glyph, mode, rooted] of BUTTONS) {
    const button = el("button", "icon-btn rail-graph-button");
    button.type = "button";
    button.dataset.mode = mode;
    button.title = label;
    button.setAttribute("aria-label", label);
    button.append(icon(glyph));
    button.addEventListener("click", () => openTab(mode, rooted ? noteId : null));
    tools.append(button);
  }

  const searchBox = el("div", "rail-graph-search");
  const search = el("input", "rail-graph-search-input");
  search.type = "search";
  search.placeholder = "Search graph…";
  search.setAttribute("aria-label", "Search graph");
  search.autocomplete = "off";
  const count = el("span", "rail-graph-count");
  count.setAttribute("role", "status");
  count.setAttribute("aria-live", "polite");
  searchBox.append(icon("search", { className: "rail-graph-search-glyph" }), search, count);

  const stage = el("div", "rail-graph-stage");
  const graphHost = el("div", "rail-graph-host");
  graphHost.tabIndex = 0;
  graphHost.setAttribute("role", "application");
  graphHost.setAttribute("aria-roledescription", "graph");
  graphHost.setAttribute("aria-label", "Links around this note");
  const keys = el("p", "graph-sr", KEY_HELP);
  keys.id = "rail-graph-keys";
  graphHost.setAttribute("aria-describedby", keys.id);
  const status = el("p", "rail-graph-status");
  status.setAttribute("aria-live", "polite");
  const announcer = el("p", "graph-sr");
  announcer.setAttribute("aria-live", "polite");
  stage.append(graphHost, status);

  const notes = el("div", "rail-graph-notes");
  const foot = el("div", "rail-graph-foot");
  const legend = el("div", "rail-graph-legend");
  legend.setAttribute("aria-label", "Legend");
  const depthBox = el("div", "rail-graph-depth");
  depthBox.setAttribute("role", "group");
  depthBox.setAttribute("aria-label", "Depth");
  depthBox.append(el("span", "rail-graph-depth-label", "Depth"));
  for (const n of DEPTHS) {
    const button = el("button", "rail-graph-chip", String(n));
    button.type = "button";
    button.dataset.value = String(n);
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => setDepth(n));
    depthBox.append(button);
  }
  foot.append(legend, depthBox);
  /* The heading stays the card's own child (every rail card's `> h2`, pinned by
     tests/test_ui_browser_layout.py); graph_rail.css's grid sets the tools beside it. */
  root.append(tools, searchBox, stage, notes, foot, keys, announcer);

  const made = { noteId, depth, key: null, root, host: graphHost, view: null, viewReady: null,
    graph: null, notice: null, query: "", searchTimer: 0,
    search, count, status, announcer, notes, legend, depthBox };
  search.addEventListener("input", () => {
    clearTimeout(made.searchTimer);
    made.searchTimer = setTimeout(() => applySearch(search.value), SEARCH_DEBOUNCE_MS);
  });
  search.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); applySearch(search.value, { jump: true }); }
    if (event.key === "Escape" && search.value) {
      event.preventDefault(); event.stopPropagation();
      search.value = ""; applySearch("");
    }
  });
  return made;
}

function setDepth(n) {
  writeDepth(n);
  if (!card || card.depth === n) return;
  card.depth = n;
  syncDepth();
  renderGraph();
}

function syncDepth() {
  for (const button of card.depthBox.querySelectorAll(".rail-graph-chip")) {
    button.setAttribute("aria-pressed", String(button.dataset.value === String(card.depth)));
  }
}

/* -------------------------------------------------- notes, legend, search --- */
function sentence(parts, className) {
  const p = el("p", className);
  for (const part of parts) {
    p.append(typeof part === "string" ? document.createTextNode(part) : el("code", "", part.code));
  }
  return p;
}

/* The states under the canvas (§2.8, §2.12): an unlinked vault, an isolated
   note, and the server's cap. The lone node is still drawn above them. */
function drawCaption() {
  const { graph, notes } = card;
  const lines = [];
  const root = graph.meta.root;
  const isolated = !graph.edges.some((e) => e.src === root || e.dst === root);
  if (!graph.meta.corpusLinked) {
    lines.push(sentence(TEXT.unlinked, "rail-graph-note"));
    if (!graph.meta.derivedBuilt) lines.push(sentence(TEXT.underived, "rail-graph-note"));
  } else if (isolated) {
    lines.push(el("p", "rail-graph-note", TEXT.isolated));
  }
  if (graph.meta.truncatedNodes > 0) {
    lines.push(el("p", "rail-graph-more", `+${graph.meta.truncatedNodes} more not shown`));
  }
  notes.replaceChildren(...lines);
}

/* Compact (§2.8): the two tier dots and solid/dashed; the current note is the
   accent dot the reader is already looking at, so it is not listed. */
function drawLegend() {
  const { graph, legend } = card;
  legend.replaceChildren();
  const items = M.legendItems({ config: M.VIEW_CONFIGS.rail, colourBy: "tier", nodes: graph.nodes,
    edges: graph.edges, sourceColours: new Map(), rootId: null });
  for (const item of items) {
    const row = el("span", "graph-legend-item");
    const mark = el("span", item.line ? `graph-legend-line is-${item.line}` : "graph-legend-dot");
    if (item.swatch) mark.dataset.token = item.swatch.slice(2);
    row.append(mark, document.createTextNode(item.label));
    legend.append(row);
  }
}

function applySearch(value, { jump = false } = {}) {
  if (!card) return;
  card.query = value;
  if (!card.view || !card.graph) return;
  const result = M.search(card.graph.nodes, value);
  card.view.setSearch(value ? result : null);
  card.count.textContent = value && result.matches ? M.matchCountText(result.count) : "";
  if (jump && result.target) card.view.focusNode(result.target, { zoom: JUMP_ZOOM });
}

/* ------------------------------------------------------------- opening --- */
/* Imported at click time: the tab's module (and its vendored imports) load only
   when a button asks for it. */
async function openTab(mode, rootId) {
  const tab = await import("/static/js/graph_tab.js");
  tab.openGraph(mode, rootId);
}

/* Imported lazily, to keep this module out of the inspector <-> tree import
   cycle store.js's header documents (the same pattern as marginalia.js). */
async function openNoteById(id) {
  if (!id || id.startsWith("tag:")) return;
  const inspector = await import("/static/js/inspector.js");
  inspector.openNote(id);
}

/* For the browser suite. */
export function railView() {
  return card && card.view ? card.view : null;
}
