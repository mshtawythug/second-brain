/* workbench.js — the Graph tab's Workbench mode (U2-02, spec §2.7; GI:880-1000).
 *
 * v0.3.0's Graph Diagnostic Workbench, ported into the Graph tab: a lens rail
 * (9.5rem) | the canvas | an inspector (18rem), stacking below 900 px, the
 * inspector at its natural height under the canvas (css/graph_view.css). graph_tab.js registers this
 * object as a mode and calls its hooks:
 *   setup(ctx)            entering the mode: the rail and the inspector appear
 *   teardown(ctx)         leaving it: they go, and the lens is lifted
 *   render(ctx, shown)    every draw, with the post-filter graph
 *   onHover / onFocus / onSelect(id)   hover, keyboard focus and a tap select
 * A click still opens the note (graph_tab's openNote). The model work (the
 * diagnostics, the lenses) is workbench_model.js's; this module only draws it.
 * Every string reaches the page through textContent.
 */

import { api } from "/static/js/api.js";
import { scopeText } from "/static/js/graph_links.js";
import { readScore, scoreRequest } from "/static/js/workbench_results.js";
import { derivedLine } from "/static/graph_model.js";
import { el } from "/static/js/dom.js";
import { state } from "/static/js/store.js";
import * as W from "/static/workbench_model.js";

const EMPTY = "Select a node to inspect relations.";
const NO_ISSUES = "No obvious graph issues from available data.";
const NO_RELATIONS = "No relations in this filtered view.";

const wb = {
  lens: "overview", selectedId: null, shown: { nodes: [], edges: [] },
  diagnostics: new Map(), ids: new Set(), ctx: null, rail: null, inspector: null,
  status: null, active: false, pending: null, timer: 0, refreshed: false, capped: false,
};

function buildPanes(ctx) {
  const rail = el("div", "graph-lenses");
  rail.setAttribute("role", "group");
  rail.setAttribute("aria-label", "Lens");
  /* The buttons sit in a set of their own, sized by its content, so its rows can
     share the tallest button's height without stretching down the rail. */
  const set = el("div", "graph-lens-set");
  for (const lens of W.LENSES) {
    const button = el("button", "graph-lens");
    button.type = "button";
    button.dataset.lens = lens.name;
    /* The hint is read once, as the description, at every width (it is not
       drawn on a phone); the drawn copy is hidden from the accessibility tree. */
    button.setAttribute("aria-description", lens.hint);
    const hint = el("span", "graph-lens-hint", lens.hint);
    hint.setAttribute("aria-hidden", "true");
    button.append(el("span", "graph-lens-label", lens.label), hint);
    button.addEventListener("click", () => setLens(lens.name));
    set.append(button);
  }
  rail.append(set);
  /* What an empty lens says (design review m2), read out when it changes. The
     live region is always rendered and only its text changes (design review
     round 2, n3): a region that appears together with its text is not reliably
     announced. Empty, it takes no room (css/graph_view.css). */
  const status = el("p", "graph-lens-status");
  status.setAttribute("role", "status");
  rail.append(status);
  wb.status = status;
  const inspector = el("aside", "graph-inspector");
  inspector.tabIndex = -1;
  inspector.setAttribute("aria-label", "Graph inspector");
  ctx.ui.body.prepend(rail);
  ctx.ui.body.append(inspector);
  wb.rail = rail;
  wb.inspector = inspector;
}

function syncRail() {
  for (const button of wb.rail.querySelectorAll(".graph-lens")) {
    button.setAttribute("aria-pressed", String(button.dataset.lens === wb.lens));
  }
}

function setLens(name) {
  wb.lens = name;
  syncRail();
  apply();
}

function select(id) {
  const next = id && wb.ids.has(id) ? id : null;
  if (next === wb.selectedId) return;
  wb.selectedId = next;
  apply();
}

function cancelScore() {
  clearTimeout(wb.timer);
  if (wb.pending) wb.pending.abort();
  wb.pending = null;
}

function suspend() {
  cancelScore();
  wb.active = false;
  if (wb.ctx?.view) wb.ctx.view.setLens(null);
  wb.inspector?.replaceChildren();
  if (wb.status) wb.status.textContent = "";
}

function scoreFailed() {
  wb.status.textContent = "Full results unavailable.";
  const retry = el("button", "ghost-btn graph-score-retry", "Retry full results");
  retry.type = "button";
  retry.addEventListener("click", () => {
    wb.refreshed = false;
    wb.rail.querySelector('[aria-pressed="true"]').focus();
    wb.ctx.refresh();
  });
  wb.inspector.replaceChildren(el("p", "graph-inspector-empty", "The drawing is partial."), retry);
}

function queueScore() {
  const ctx = wb.ctx;
  ctx.ui.scope.textContent = scopeText(ctx.graph, true);
  if (ctx.view) ctx.view.setLens(null);
  wb.inspector.replaceChildren();
  if (!ctx.graph.meta.revision || ctx.graph.meta.derivedMode !== "all" || ctx.graph.meta.root) { scoreFailed(); return; }
  const pending = new AbortController();
  wb.pending = pending;
  wb.status.textContent = "Checking the full graph…";
  // A fast pointer sweep should not schedule one database read per node.
  wb.timer = setTimeout(async () => {
    try {
      const request = scoreRequest(ctx, wb.lens, wb.selectedId);
      const result = await api(request.path, { signal: pending.signal });
      if (wb.pending !== pending) return;
      const { overlay, d } = readScore(result, request, ctx.graph, wb.shown);
      if (ctx.view) ctx.view.setLens(overlay);
      renderInspector(d);
      renderRanking(result);
      ctx.ui.scope.textContent = scopeText(ctx.graph, false);
      wb.status.textContent = scoreStatus(result);
      wb.refreshed = false;
    } catch (error) {
      if (wb.pending !== pending) return;
      if (error.status === 409 && error.code === "stale_graph" && !wb.refreshed) {
        wb.refreshed = true;
        ctx.refresh();
      } else scoreFailed();
    } finally {
      if (wb.pending === pending) wb.pending = null;
    }
  }, 100);
}

function scoreStatus(result) {
  const amount = (n, word, ending = "s") => n.toLocaleString("en-US") + " " + word
    + (n === 1 ? "" : ending);
  const lines = [
    "Full results after filters.",
    amount(result.visible_nodes, "note") + ", " + amount(result.visible_edges, "link") + ".",
  ];
  if (result.matches !== null) {
    lines.push((result.matches === 0 && W.LENS_EMPTY[wb.lens])
      || amount(result.matches, "match", "es") + ".");
  }
  const more = result.ranked_count - result.ranked.length;
  if (more > 0) lines.push("Top " + W.LENS_EDGE_BUDGET + " links listed. +" + more.toLocaleString("en-US") + " more.");
  return lines.join(" ");
}

function renderRanking(result) {
  if (!result.ranked.length) return;
  const list = el("ol", "graph-ranked");
  for (const row of result.ranked) {
    const item = el("li");
    for (const [id, title] of [[row.src, row.src_title], [row.dst, row.dst_title]]) {
      const button = el("button", "graph-relation", title || "Untitled");
      button.type = "button";
      button.addEventListener("click", () => wb.ctx.openNote(id));
      item.append(button);
    }
    item.append(el("span", "graph-relation-kind", derivedLine(row)));
    list.append(item);
  }
  wb.inspector.append(el("h4", "graph-inspector-section", "Ranked links"),
    el("p", "graph-inspector-empty", "Open either note, including notes outside the drawing."), list);
}

function apply() {
  cancelScore();
  if (!wb.active) return;
  if (wb.capped) { queueScore(); return; }
  const view = wb.ctx && wb.ctx.view;
  const lens = W.lensActive(wb.lens, { view: wb.shown, diagnostics: wb.diagnostics,
    selectedId: wb.selectedId });
  /* The subject's relation order (the inspector's), for the lens labels. */
  const d = wb.selectedId && wb.diagnostics.get(wb.selectedId);
  const order = d ? new Map(d.order.map((id, i) => [id, i])) : null;
  if (view) view.setLens({ ...lens, order });
  /* An empty lens says so; a capped one counts the links past its cap (§2.7). */
  const empty = lens.dims && lens.matches === 0 ? W.LENS_EMPTY[wb.lens] : null;
  const line = empty || W.lensCapText(lens);
  if (wb.status && wb.status.textContent !== line) wb.status.textContent = line;
  renderInspector(d);
}

/* A relation button selects its note, which rebuilds the inspector for that
   note; the keyboard moves to the new title, where the reader now is (code review
   M2: focus used to fall to <body>). The button itself cannot survive: a note is
   never among its own relations. */
function selectFromRelation(id) {
  if (!wb.ids.has(id)) { wb.ctx.openNote(id); return; }
  select(id);
  const title = wb.inspector && wb.inspector.querySelector(".graph-inspector-title");
  if (title) title.focus();
  else wb.inspector.focus();
}

/* ------------------------------------------------------------ inspector --- */
function renderInspector(d) {
  const box = wb.inspector;
  if (!box) return;
  if (!d) {
    box.replaceChildren(el("h3", "graph-inspector-heading", "Graph inspector"),
      el("p", "graph-inspector-empty", EMPTY));
    return;
  }
  const node = wb.shown.nodes.find((n) => n.id === wb.selectedId);
  const meta = node.source ? `${node.tier} / ${node.source}` : node.tier;
  const metrics = el("div", "graph-metrics");
  for (const [value, label] of [[d.incoming, "incoming"], [d.outgoing, "outgoing"],
    [d.derived, "derived"], [d.issues.length, "issues"]]) {
    const cell = el("div", "graph-metric");
    cell.append(el("strong", "graph-metric-value", String(value)), el("span", "graph-metric-label", label));
    metrics.append(cell);
  }
  const issues = el("ul", "graph-issues");
  for (const issue of d.issues.length ? d.issues : [NO_ISSUES]) issues.append(el("li", "", issue));
  const relations = el("ul", "graph-relations");
  for (const r of d.relations) {
    const item = el("li");
    item.append(relationButton(r));
    relations.append(item);
  }
  if (!d.relations.length) relations.append(el("li", "graph-relations-none", NO_RELATIONS));
  if (d.more) relations.append(el("li", "graph-relations-more", `+${d.more} more`));
  const heading = el("h3", "graph-inspector-title", node.title);
  heading.tabIndex = -1;
  box.replaceChildren(
    heading,
    el("p", "graph-inspector-meta", meta),
    metrics,
    el("h4", "graph-inspector-section", "Needs review"), issues,
    el("h4", "graph-inspector-section", "Strong relations"), relations,
  );
}

function relationButton(r) {
  const button = el("button", "graph-relation");
  button.type = "button";
  button.dataset.id = r.id;
  button.append(el("span", "graph-relation-title", r.title),
    el("span", "graph-relation-kind", r.line));
  if (!wb.ids.has(r.id)) button.append(el("span", "graph-relation-kind", "Open outside the drawing"));
  button.addEventListener("click", () => selectFromRelation(r.id));
  return button;
}

/* ---------------------------------------------------------------- hooks --- */
export const workbenchMode = Object.freeze({
  setup(ctx) {
    wb.ctx = ctx;
    if (!wb.rail) buildPanes(ctx);
    wb.rail.toggleAttribute("hidden", false);
    wb.inspector.toggleAttribute("hidden", false);
    ctx.ui.body.dataset.mode = "workbench";
    /* Nothing from the last visit is trusted before the first render (code
       review L4): a hover before it must not select from stale diagnostics. */
    wb.selectedId = null;
    wb.ids = new Set();
    wb.refreshed = false;
    wb.diagnostics = new Map();
    wb.shown = { nodes: [], edges: [] };
    syncRail();
    renderInspector();
  },
  suspend,
  teardown(ctx) {
    suspend();
    if (wb.rail) { wb.rail.toggleAttribute("hidden", true); wb.inspector.toggleAttribute("hidden", true); }
    delete ctx.ui.body.dataset.mode;
    wb.ctx = null;
  },
  /* Per draw, on the post-filter graph (§2.7). The selection starts on the open
     note, and a selection the filters hid is dropped, not kept invisibly. */
  render(ctx, shown) {
    wb.ctx = ctx;
    wb.shown = shown;
    wb.active = !ctx.ui.root.closest("[hidden]");
    wb.ids = new Set(shown.nodes.map((node) => node.id));
    const meta = ctx.graph?.meta;
    wb.capped = meta && (meta.truncatedNodes > 0 || meta.truncatedEdges > 0);
    wb.diagnostics = wb.capped ? new Map() : W.diagnostics(shown);
    const wanted = wb.selectedId || state.selectedId;
    wb.selectedId = wanted && wb.ids.has(wanted) ? wanted : null;
    apply();
  },
  onHover(id) { if (id) select(id); },
  onFocus(id) { if (id) select(id); },
  onSelect(id) { if (id) select(id); },
});

/* For the browser suite. */
export function workbenchState() {
  return { lens: wb.lens, selectedId: wb.selectedId };
}
