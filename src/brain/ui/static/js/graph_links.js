/* GS-01 graph density and scope. Hidden counts refer only to delivered
   endpoints. Caps, client filters and the Workbench lens each act separately. */
import * as M from "/static/graph_model.js";
import { el } from "/static/js/dom.js";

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

export function linkLegend(legend, graph, shown, choice) {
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
  const memberships = shown.edges.filter((e) => e.kind === "tag").length;
  const removed = graph.edges.length - (shown.edges.length - memberships);
  if (removed > 0) legend.append(el("span", "graph-filter-count", `${links(removed)} filtered out`));
  if (memberships) legend.append(el("span", "graph-tag-count",
    `${count(memberships)} tag membership${memberships === 1 ? "" : "s"}`));
}

export function scopeText(graph, workbench) {
  const m = graph.meta;
  const parts = [];
  if (m.truncatedNodes > 0) {
    const order = m.root ? "nearest first" : "most connected first";
    parts.push(`Showing ${count(graph.nodes.length)} of ${count(m.totalNodes)} notes, ${order}.`);
  }
  if (m.truncatedEdges > 0) parts.push(`Graph limit excluded ${links(m.truncatedEdges)}.`);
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
    const total = drawn.edges.reduce((sum, e) => sum + (e.kind === "group" ? e.count : 0), 0);
    if (total) items.push({ label: links(total) + " grouped", line: "solid" });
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
