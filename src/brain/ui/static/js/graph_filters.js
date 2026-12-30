/* Shared filter controls for the graph tab. */
import { el } from "/static/js/dom.js";
import { whenRange } from "/static/graph_model.js";

export function chip(label, value, onClick, extra) {
  const button = el("button", "graph-chip", label);
  button.type = "button";
  button.dataset.value = value;
  button.setAttribute("aria-pressed", "false");
  if (extra !== undefined) button.append(el("span", "graph-chip-count", extra));
  button.addEventListener("click", onClick);
  return button;
}

export function group(label, className) {
  const box = el("div", `graph-group ${className || ""}`.trim());
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", label);
  box.append(el("span", "graph-group-label", label));
  return box;
}

/* Pressed state is synced in place, never by rebuilding a row, so a click
   keeps keyboard focus on the chip that was pressed. */
export function syncPressed(box, isPressed) {
  for (const button of box.querySelectorAll(".graph-chip")) {
    button.setAttribute("aria-pressed", String(isPressed(button.dataset.value)));
  }
}

export const ALL = "\u0000all";

/* The chips follow the payload: the sources present, most frequent first.
   Rebuilt only when the payload changes; a click syncs them in place. */
export function buildChips(ui, session, applyFilters) {
  function toggle(set, value) {
    if (set === session.sources) set.delete(null);
    if (set.has(value)) set.delete(value); else set.add(value);
    applyFilters();
  }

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
  // Expired source chips cannot silently reappear on another refresh.
  // An empty set means unrestricted, so retain null until an explicit choice.
  if (session.mode === "workbench" && session.sources.size) {
    for (const source of session.sources) {
      if (!counts.has(source)) session.sources.delete(source);
    }
    if (!session.sources.size) session.sources.add(null);
  }
  ui.sources.append(chip("All", ALL, () => { session.sources.clear(); applyFilters(); }));
  for (const [source, n] of [...counts].sort((a, b) => b[1] - a[1])) {
    ui.sources.append(chip(source, source, () => toggle(session.sources, source), String(n)));
  }
  ui.sources.dataset.count = String(counts.size);
}

// The server sends date-only strings. Resolve the browser's local day once
// per filter pass and schedule the next local midnight, including DST days.
function localDay(now) {
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()]
    .map((n, i) => String(n).padStart(i ? 2 : 4, "0")).join("-");
}

export function mountWhen(root, session, applyFilters) {
  const box = group("When", "graph-when");
  const choices = new Map();
  let today = null, timer = 0, visible = false;
  const value = () => choices.get(session.mode) || "any";
  const active = () => value() !== "any";

  function schedule(now) {
    clearTimeout(timer);
    if (!visible || document.hidden || !active()) return;
    const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    timer = setTimeout(refresh, midnight - now);
  }
  function refresh() {
    const now = new Date();
    if (visible && !document.hidden && active() && today !== localDay(now)
        && root.getAttribute("aria-busy") !== "true") applyFilters();
    else schedule(now);
  }
  // A laptop can wake or change time zone before the pending timeout fires.
  // Refresh the drawing before a control can change the legend on its own.
  function beforeAction(event) {
    if (!active() || today === localDay(new Date())) return;
    refresh();
    // A click already dispatched to a List item survives its removal.
    if (!root.contains(event.target)) {
      event.preventDefault();
      event.stopPropagation();
    }
  }
  for (const event of ["pointerdown", "click", "keydown", "change"]) {
    root.addEventListener(event, beforeAction, true);
  }
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("focus", refresh);
  window.addEventListener("pageshow", refresh);

  for (const [key, label] of [["any", "Any"], ["30d", "30 d"], ["90d", "90 d"], ["1y", "1 y"]]) {
    box.append(chip(label, key, () => {
      choices.set(session.mode, key);
      applyFilters();
    }));
  }
  return {
    box, active,
    reset() { choices.delete(session.mode); },
    show(on) { visible = on; schedule(new Date()); },
    sync(config) {
      box.toggleAttribute("hidden", !config.linkChoices);
      syncPressed(box, key => key === value());
    },
    // Only advance the day with the filter pass that consumes it.
    begin() {
      const now = new Date();
      today = localDay(now);
      schedule(now);
    },
    filters() { return { when: value(), today }; },
    describe(legend) {
      const range = whenRange(value(), today);
      if (range) legend.append(el("span", "graph-when-range",
        `${range.from} to ${range.to} inclusive · undated notes included`));
    },
  };
}
