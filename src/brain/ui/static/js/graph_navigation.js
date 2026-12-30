/* Navigation within delivered graph documents. No note-body requests, history writes
   or saved graph state. The server checks the requested root on every read. */
import { api } from "/static/js/api.js";
import { el } from "/static/js/dom.js";
import { corpusRevision, graphRefusedHere, servesConfidential, state } from "/static/js/store.js";
import { mergeExpansion } from "/static/graph_expand.js";

export function plainKey(e) {
  return !e.isComposing && !e.repeat && !e.altKey && !e.ctrlKey && !e.metaKey
    && !e.shiftKey && !document.querySelector("dialog[open]");
}

export function refused(id) {
  const note = state.note;
  return Boolean(note) && note.id === id && (note.withheld || note.draft || graphRefusedHere(note));
}

export function graphAccess() {
  return [servesConfidential("serve_confidential_titles"), servesConfidential("serve_confidential_bodies"),
    refused(state.note?.id) ? state.note.id : ""].join("/");
}

export function mountNavigation(root, session, { focus, reset, invalidate, merge, focusRow }) {
  const bar = el("div", "graph-navigation");
  const status = el("span", "graph-nav-status");
  status.setAttribute("role", "status");
  const title = el("span", "graph-nav-title");
  const rows = new WeakMap();
  let rowNumber = 0;
  const local = () => session.mode === "local";
  let visible = new Set();
  let target = null, pending = null;
  const eligible = id => visible.has(id) && !refused(id) && !session.loading && session.active
    && session.fetched.rev === corpusRevision() && session.fetched.access === graphAccess();

  function button(cls, label, run, key) {
    const control = el("button", "ghost-btn " + cls, label);
    control.type = "button";
    if (key) control.setAttribute("aria-keyshortcuts", key);
    control.addEventListener("click", () => {
      if (root.contains(control)) run();
    });
    return control;
  }

  function controls(id) {
    const actions = el("span", "graph-nav-actions");
    actions.append(button("graph-note-focus", "Focus", () => {
      if (eligible(id)) focus(id);
    }, "f"));
    if (local()) actions.append(button("graph-note-expand", "Expand neighbours", () => expand(id), "e"));
    return actions;
  }

  function render(message = "") {
    const label = session.graph?.byId.get(target)?.title;
    title.textContent = label || "";
    status.textContent = message;
    bar.replaceChildren();
    if (label && !session.listOpen) bar.append(title, controls(target));
    if (session.graph?.meta.expanded) bar.append(button("graph-reset-expansion", "Reset Local", reset));
    bar.append(status);
    bar.toggleAttribute("hidden", bar.children.length === 1 && !message);
  }

  function cancel() {
    pending?.controller.abort();
    pending = null;
    status.textContent = "";
  }
  function select(id) {
    if (pending && pending.id !== id) cancel();
    target = eligible(id) ? id : null;
    render(pending ? "Loading neighbours…" : "");
  }
  function update(nodes) {
    cancel();
    visible = new Set(session.mode === "workbench" ? [] : nodes.map(n => n.id));
    select(null);
  }

  async function expand(id) {
    if (!local() || !eligible(id) || pending || document.hidden) return;
    const { graph, rootId, token } = session;
    const controller = new AbortController();
    pending = { controller, id };
    status.textContent = "Loading neighbours…";
    bar.removeAttribute("hidden");
    const current = () => pending?.controller === controller && graph === session.graph && local()
      && session.token === token && session.rootId === rootId && eligible(id) && !document.hidden;
    let payload;
    try {
      const path = `/api/notes/${encodeURIComponent(id)}/graph?depth=1&derived=backbone`;
      payload = await api(path, { signal: controller.signal });
    } catch (error) {
      if (!current()) return;
      pending = null;
      if ([401, 403, 404].includes(error.status)) {
        invalidate("This neighbourhood is no longer available.");
      } else {
        render("Could not load neighbours.");
        bar.append(button("graph-retry-expand", "Retry", () => expand(id)));
      }
      return;
    }
    if (!current()) return;
    pending = null;
    const result = mergeExpansion(graph, payload, id);
    if (result.status === "stale") {
      invalidate("The graph has changed. Reload to continue.");
    } else if (result.status === "limit") {
      render(`Reached the ${result.kind === "nodes" ? "note" : "link"} limit. Start a new Local view here.`);
      bar.append(button("graph-new-local", "Start here", () => { if (eligible(id)) focus(id); }));
    } else if (result.status === "ok") {
      const inList = root.querySelector(".graph-list")?.contains(document.activeElement);
      const onBar = bar.contains(document.activeElement);
      merge(result, id);
      target = eligible(id) ? id : null;
      const added = (n, noun) => `${n} new ${noun}${n === 1 ? "" : "s"}`;
      render(`${added(result.addedIds.length, "note")} · ${added(result.addedEdges, "link")}.`);
      if (inList) focusRow(id);
      if (onBar) bar.querySelector(".graph-note-expand")?.focus({ preventScroll: true });
    } else render("Could not verify the neighbourhood. Try expanding again.");
  }

  root.addEventListener("focusin", e => {
    const id = rows.get(e.target.closest("tr"));
    if (pending && id && id !== pending.id) cancel();
  });
  root.addEventListener("keydown", e => {
    if (!plainKey(e) || !["f", "e"].includes(e.key) || e.target.isContentEditable
        || e.target.closest("input,textarea,select,[role=textbox]")) return;
    const row = e.target.closest("tr");
    const id = row ? rows.get(row) : target;
    if (!eligible(id) || (!row && !bar.contains(e.target) && !e.target.matches(".graph-host"))) return;
    if (e.key === "e" && !local()) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "f") focus(id);
    else expand(id);
  });
  return {
    bar, cancel, update, select, render,
    row(cell, open, id) {
      if (!visible.has(id) || refused(id)) return;
      rows.set(cell.parentElement, id);
      const actions = controls(id);
      open.id = `graph-list-note-${++rowNumber}`;
      for (const button of actions.children) button.setAttribute("aria-describedby", open.id);
      cell.append(actions);
    },
  };
}
