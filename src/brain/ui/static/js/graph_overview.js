/* GS-03. Expansion is presentation state. The delivered graph stays intact
   for note navigation, search, the cap notices and filter counts. */
import { el } from "/static/js/dom.js";
import * as M from "/static/graph_model.js";
import { place, project, reconcile } from "/static/overview_model.js";

// Fixed rings and settled notes can exceed the available pane even at minimum zoom.
// Convert their coordinates to canvas units only on fit. The model keeps
// its world coordinates and all modes keep the same zoom limits.
export function overviewUnit(points, width, height) {
  if (!width || !height || !points.length) return 1;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const { x, y } of points) {
    x0 = Math.min(x0, x); x1 = Math.max(x1, x);
    y0 = Math.min(y0, y); y1 = Math.max(y1, y);
  }
  const room = (1 - 2 * M.FIT_PADDING) / M.ZOOM_EXTENT[0];
  return Math.min(1,
    width * room / Math.max(1, x1 - x0),
    height * room / Math.max(1, y1 - y0));
}

function action(name, label, onClick) {
  const button = el("button", "graph-chip", label);
  button.type = "button";
  button.id = "graph-" + name;
  button.addEventListener("click", onClick);
  return button;
}

export function describeGroup(group) {
  const notes = group.size === 1 ? "1 note" : `${group.size} notes`;
  const links = group.connections === 1 ? "1 connection" : `${group.connections} connections`;
  return `${notes} · ${links}`;
}

export function mountOverview({ redraw, update, announce, selected }) {
  const bar = el("div", "graph-overview-bar");
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "Graph detail");
  const choices = el("div", "graph-group");
  const overview = action("overview", "Overview", () => choose(true));
  const individual = action("all-notes", "All notes", () => choose(false));
  choices.append(overview, individual);
  const tools = el("div", "graph-group");
  const expand = action("expand-all", "Expand all", () => toggleAll(true));
  const collapse = action("collapse-all", "Collapse all", () => toggleAll(false));
  tools.append(expand, collapse);
  const status = el("span", "graph-overview-count");
  bar.append(choices, tools, status);
  bar.toggleAttribute("hidden", true);

  const slots = new Map();
  let slot = null;
  let drawing = null;
  let refresh = false;

  function move(id, point) {
    if (!drawing) return;
    const previous = slot.positions.get(id);
    if (!previous) return;
    if (id.startsWith("group:")) {
      const group = groupFor(id);
      // Translate cached offsets even for temporarily filtered members.
      for (const node of slot.graph.nodes) {
        if (node.community !== group.id) continue;
        const member = slot.positions.get(node.id);
        if (!member) continue;
        member.x += point.x - previous.x;
        member.y += point.y - previous.y;
      }
    }
    slot.positions.set(id, point);
  }

  function sync(mode, graph) {
    // Inactive modes only need membership for reconciliation. Never retain
    // a second complete payload or the titles of expired notes.
    if (slot && slot !== slots.get(mode)) {
      slot.graph = {
        nodes: slot.graph.nodes.map(({ id, community }) => ({ id, community })),
        communities: slot.graph.communities.map(() => null),
      };
      slot.positions.clear();
    }
    drawing = null;
    slot = null;
    if (!graph?.communities?.length || !["global", "plain"].includes(mode)) {
      bar.toggleAttribute("hidden", true);
      if (!graph) slots.clear();
      else slots.delete(mode);
      return;
    }
    bar.toggleAttribute("hidden", false);
    if (!slots.has(mode)) slots.set(mode, {
      enabled: mode === "global", graph, expanded: new Set(), positions: new Map(),
    });
    slot = slots.get(mode);
    if (slot.graph !== graph) {
      slot.expanded = reconcile(slot.graph, graph, slot.expanded);
      slot.graph = graph;
      slot.positions.clear();
    }
    refresh = true;
    overview.setAttribute("aria-pressed", String(slot.enabled));
    individual.setAttribute("aria-pressed", String(!slot.enabled));
    tools.toggleAttribute("hidden", !slot.enabled);
    status.toggleAttribute("hidden", !slot.enabled);
  }

  function choose(enabled) {
    if (!slot || slot.enabled === enabled) return;
    slot.enabled = enabled;
    redraw();
  }

  function render(shown) {
    if (!slot?.enabled) return null;
    drawing = project(slot.graph, shown, slot.expanded);
    const groups = drawing.groups;
    const open = groups.filter(g => g.expanded).length;
    status.textContent = `${groups.length} group${groups.length === 1 ? "" : "s"} · ${open} expanded`;
    expand.disabled = open === groups.length;
    collapse.disabled = open === 0;
    const positions = place(slot.graph, drawing, slot.positions);
    for (const [id, point] of positions) slot.positions.set(id, point);
    const fit = refresh;
    refresh = false;
    return { drawing, positions, fit };
  }

  function toggleAll(open) {
    if (!drawing) return;
    for (const g of drawing.groups) {
      if (open) slot.expanded.add(g.id);
      else slot.expanded.delete(g.id);
    }
    refresh = true;
    update({ preserve: true });
    announce(status.textContent);
    (open ? collapse : expand).focus({ preventScroll: true });
  }

  function toggle(group, origin) {
    if (!drawing || !group) return;
    if (group.expanded) slot.expanded.delete(group.id);
    else slot.expanded.add(group.id);
    const member = group.members.find(n => n.id === selected()) || group.members.find(n => n.id === group.hubId);
    const focus = group.expanded ? group.key : (member || group.members[0]).id;
    update({ focus: origin === "list" ? null : focus, origin, preserve: true });
    announce(`${group.expanded ? "Collapsed" : "Expanded"} ${group.title}. ${describeGroup(group)}.`);
  }

  function groupFor(id) {
    if (!drawing) return null;
    const number = drawing.byId.get(id)?.community;
    return drawing.groups.find(g => g.id === number);
  }

  function fold(id) {
    const group = groupFor(id);
    if (!group?.expanded) return false;
    toggle(group, "canvas");
    return true;
  }

  function jump(id) {
    const key = drawing?.representative.get(id);
    if (!key || key === id) return;
    const group = groupFor(key);
    if (!group) return;
    slot.expanded.add(group.id);
    update({ preserve: true });
    announce(`Expanded ${group.title}. ${describeGroup(group)}.`);
  }

  function projectMatches(result) {
    if (!drawing || !result.matches) return result;
    const matches = new Set();
    for (const id of result.matches) matches.add(drawing.representative.get(id) || id);
    return { ...result, matches };
  }

  function card(host, node, open) {
    const group = groupFor(node.id);
    const isGroup = node.tier === "group";
    host.append(el("strong", "graph-card-title", node.title));
    const label = isGroup ? "Expand group" : node.tier === "tag" ? "List notes" : "Open note";
    const button = el("button", "ghost-btn graph-open", label);
    button.type = "button";
    button.addEventListener("click", () => open(node.id));
    host.append(button);
    if (!group?.expanded) return;
    const close = el("button", "ghost-btn", "Collapse group");
    close.type = "button";
    close.addEventListener("click", () => fold(node.id));
    host.append(close);
  }

  return { bar, move, sync, render, toggle, groupFor, fold, jump, projectMatches, card,
    enabled: () => Boolean(slot?.enabled), current: () => drawing };
}
