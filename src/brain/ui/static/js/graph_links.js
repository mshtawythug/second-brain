/* GS-01 graph density and scope. Hidden counts refer only to delivered
   endpoints. Caps, client filters and the Workbench lens each act separately. */
import * as M from "/static/graph_model.js";
import { el, switchInput } from "/static/js/dom.js";

export const LINK_CHOICES = [
  ["strong", "Strong", "Written links, shared email threads and same-day participants."],
  ["backbone", "Backbone", "Strong links plus each note’s top three shared-participant links."],
  ["all", "All", "Request every link, subject to the graph limits."],
];

const count = (n) => n.toLocaleString("en-US");
const links = (n) => `${count(n)} link${n === 1 ? "" : "s"}`;

export function hasChoice(graph, mode) {
  if (mode !== "backbone") return true; // Always let the user switch back.
  if (!graph || !graph.meta.derivedBuilt) return false;
  const m = graph.meta;
  return m.hiddenDerived > 0 || m.truncatedNodes > 0 || m.truncatedEdges > 0
    || graph.edges.some((edge) => edge.rule === "shared_participant");
}

const HELP = "Written links stay visible. Hover, focus or select a node to reveal its other links.";
const HINT = "Turn on Extra links on focus to keep only written links visible at rest.";

export function mountLinks(group, chip, choose, display) {
  const buttons = LINK_CHOICES.map(([value, label, help]) => {
    const button = chip(label, value, () => choose(value));
    button.id = `graph-derived-${value}`;
    button.title = help;
    button.setAttribute("aria-description", help);
    group.append(button);
    return button;
  });
  const toggle = switchInput();
  toggle.id = "graph-focus-links";
  toggle.setAttribute("aria-description", HELP);
  const label = el("label", "graph-focus-toggle");
  label.title = HELP;
  label.append(toggle, document.createTextNode("Extra links on focus"));
  group.append(label);
  toggle.addEventListener("change", () => {
    display(toggle.checked);
    // Turning this off after the last extra link disappears hides the switch.
    if (label.hidden) (group.querySelector('[aria-pressed="true"]:not([hidden])')
      || document.getElementById("graph-unconnected")).focus();
  });
  let enabled = false;
  let scoped = false;
  let extras = false;
  function syncVisibility() {
    label.toggleAttribute("hidden", !enabled || !(extras || toggle.checked));
    group.toggleAttribute("hidden", !scoped && label.hidden);
  }
  return {
    sync(graph, config, mode, on) {
      enabled = Boolean(config.linkChoices);
      scoped = enabled && hasChoice(graph, mode);
      if (!graph) extras = false;
      toggle.checked = on;
      for (const button of buttons) button.toggleAttribute("hidden", !scoped);
      syncVisibility();
    },
    available(value) { extras = value; syncVisibility(); },
    choice: () => scoped,
    display: () => label.hidden ? null : toggle.checked,
  };
}

export function linkLegend(legend, graph, shown, choice, focusOnly) {
  if (choice) {
    const caption = {
      strong: "Strong · written, thread and same-day links",
      backbone: "Backbone · strong + top shared links",
      all: "All · includes shared links",
    }[choice];
    legend.append(el("span", "graph-link-mode", caption));
    const n = graph.meta.hiddenDerived;
    if (n && graph.meta.derivedBuilt && choice !== "all") {
      const note = el("span", "graph-legend-note");
      note.append(el("span", "graph-legend-mark-off"),
        document.createTextNode(`${links(n)} hidden by ${choice === "strong" ? "Strong" : "Backbone"}`));
      legend.append(note);
    }
  }
  if (focusOnly != null) {
    // Keep both messages in one grid cell so switching preserves the canvas height.
    const help = el("span", "graph-focus-help");
    for (const message of [HINT, HELP]) {
      const line = el("span", null, message);
      if (message !== (focusOnly ? HELP : HINT)) line.setAttribute("aria-hidden", "true");
      help.append(line);
    }
    legend.append(help);
  }
  const memberships = shown.edges.filter((e) => e.kind === "tag").length;
  const removed = graph.edges.length - (shown.edges.length - memberships);
  if (removed > 0) legend.append(el("span", "graph-filter-count", `${links(removed)} filtered out`));
  if (memberships) legend.append(el("span", "graph-tag-count",
    `${count(memberships)} tag membership${memberships === 1 ? "" : "s"}`));
}

export function scopeText(graph, workbench) {
  const m = graph.meta;
  const parts = [];
  if (m.expanded) parts.push(`Expanded Local · ${count(graph.nodes.length)} notes · ${links(graph.edges.length)}.`);
  if (m.truncatedNodes > 0) {
    const order = m.root ? "nearest first" : "most connected first";
    parts.push(`${m.expanded ? "Original view showed" : "Showing"} ${count(m.baseNodes ?? graph.nodes.length)} of ${count(m.totalNodes)} notes, ${order}.`);
  }
  if (m.truncatedEdges > 0) parts.push(`${m.expanded ? "Original graph" : "Graph"} limit excluded ${links(m.truncatedEdges)}.`);
  if (m.expansionCapped) parts.push("A server limit omitted some neighbours or links during expansion.");
  if (workbench && parts.length) parts.push("The drawing is partial. Full rankings and diagnostics require a separate check.");
  return parts.join(" ");
}

export function nodeLegend(legend, drawn, config, colourBy, rootId) {
  legend.replaceChildren();
  const nodes = drawn.nodes.filter(n => n.tier !== "group");
  const edges = drawn.edges.filter(e => e.kind !== "group");
  const hasGroups = nodes.length !== drawn.nodes.length;
  const items = M.legendItems({ config, colourBy, nodes, edges,
    sourceColours: M.sourceColours(nodes), rootId });
  if (hasGroups) {
    if (config.plain && !nodes.some(n => n.tier !== "tag")) {
      items.length = 0;
      if (nodes.length) items.push({ label: "Tag", swatch: "--paper", ring: "--ink-muted" });
    }
    if (drawn.byId.get(rootId)?.tier === "group") {
      items.push({ label: "Current note’s group", swatch: "--accent" });
    }
    items.push({ label: "Group", swatch: "--paper", ring: "--ink-muted" });
    const crossings = drawn.edges.filter(e => e.kind === "group");
    const total = crossings.reduce((sum, e) => sum + e.count, 0);
    const written = crossings.reduce((sum, e) => sum + e.writtenCount, 0);
    if (total) items.push({
      label: links(total) + " grouped" + (written < total ? ` · ${count(written)} written` : ""),
      line: written || config.plain ? "solid" : "dashed",
    });
  }
  for (const item of items) {
    const row = el("span", "graph-legend-item");
    const mark = el("span", item.line ? `graph-legend-line is-${item.line}` : "graph-legend-dot");
    if (item.swatch) mark.dataset.token = item.swatch.slice(2);
    if (item.ring) mark.dataset.ring = "true";
    row.append(mark, document.createTextNode(item.label));
    legend.append(row);
  }
}
