/* graph_list.js — the graph's text alternative (U2-02, spec §2.6, gate 5).
 *
 * The List button opens a table of the VISIBLE nodes — every chip and the
 * "Show unconnected" switch apply — sorted by links, 50 rows at a time. Each
 * title is a button that opens the note through the Graph tab's open path (so
 * the unsaved-draft guard applies). It is also what a browser with no canvas
 * gets instead of the drawing (§2.12). Text only, through textContent.
 */

import { describeGroup } from "/static/js/graph_overview.js";
import { el } from "/static/js/dom.js";
import { withIcon } from "/static/js/icons.js";
import { upgradeSelect } from "/static/js/picker.js";

const PAGE = 50;
/* [heading, class]: Folder and Source drop out of a narrow pane (graph_view.css),
   so the table never scrolls sideways at 375 px; Date never wraps mid-value. */
const COLUMNS = [["Title", ""], ["Folder", "graph-col-wide"], ["Tier", ""],
  ["Source", "graph-col-wide"], ["Links", ""], ["Date", "graph-col-date"]];

// Keep one action throughout filter updates so it can retain keyboard focus.
export function mountListHint(onOpen) {
  const bar = el("div", "graph-list-hint");
  const text = el("span");
  const button = el("button", "ghost-btn graph-try-list");
  button.type = "button";
  withIcon(button, "list", "Try List");
  button.addEventListener("click", () => { if (!bar.hidden) onOpen(); });
  bar.append(text, button);
  return {
    bar,
    update(counts) {
      const format = (n, noun) => n.toLocaleString("en-US") + " " + noun + (n === 1 ? "" : "s");
      text.textContent = counts
        ? `Large graph · ${format(counts.nodes, "node")} · ${format(counts.lines, "line")} at rest` : "";
    },
    sync(available) { bar.toggleAttribute("hidden", !available || !text.textContent); },
  };
}

export function mountGraphList(host, { onOpen, onTag, onGroup, navigation }) {
  const table = el("table", "graph-table");
  table.append(el("caption", "graph-table-caption", "Notes in the graph, most linked first"));
  table.caption.tabIndex = -1;
  const head = el("thead");
  const headRow = el("tr");
  for (const [name, className] of COLUMNS) {
    const th = el("th", className, name);
    th.scope = "col";
    headRow.append(th);
  }
  head.append(headRow);
  const body = el("tbody");
  table.append(head, body);
  const more = el("button", "ghost-btn graph-more", "");
  more.type = "button";
  const scroller = el("div", "graph-table-scroll");
  scroller.append(table);
  host.append(scroller, more);

  // The same picker works over the canvas and its text alternative. A
  // choice lights the spokes and restricts only the table to member notes.
  const control = el("div", "graph-tag-focus");
  const select = el("select");
  select.dataset.upgrade = "picker";
  select.id = "graph-tag-focus";
  select.setAttribute("aria-label", "Focus tag");
  select.dataset.filterNoun = "tags";
  control.append(el("span", "", "Focus tag"), select);
  const picker = upgradeSelect(select);
  let groups;
  let all = [];
  let rows = [];
  let shown = 0;

  function header(group) {
    const tr = el("tr");
    const cell = el("th");
    cell.colSpan = COLUMNS.length;
    if (group) {
      const label = group.title + " · " + describeGroup(group);
      const button = el("button", "graph-group-disclosure");
      withIcon(button, group.expanded ? "chevron-down" : "chevron-right", label);
      button.type = "button";
      button.dataset.id = String(group.id);
      button.setAttribute("aria-expanded", String(group.expanded));
      button.addEventListener("click", () => onGroup(group));
      cell.append(button);
    } else cell.textContent = "Ungrouped";
    tr.append(cell);
    return tr;
  }

  function grouped() {
    const byGroup = new Map();
    for (const item of all) {
      const key = item.node.community;
      if (!byGroup.has(key)) byGroup.set(key, []);
      byGroup.get(key).push(item);
    }
    const items = [];
    for (const group of groups) {
      items.push({ group });
      if (group.expanded) items.push(...byGroup.get(group.id));
    }
    if (byGroup.has(null)) items.push({ group: null }, ...byGroup.get(null));
    return items;
  }

  function row(item) {
    if ("group" in item) return header(item.group);
    const tr = el("tr");
    const titleCell = el("td");
    const open = el("button", "graph-link", item.node.title);
    open.type = "button";
    open.addEventListener("click", () => onOpen(item.node.id));
    titleCell.append(open);
    tr.append(titleCell,
      el("td", "graph-mono graph-col-wide", item.node.folder),
      el("td", "", item.node.tier),
      el("td", "graph-col-wide", item.node.source || "—"),
      el("td", "graph-mono", String(item.links)),
      el("td", "graph-mono graph-col-date", item.node.date || "—"));
    navigation.row(titleCell, open, item.node.id);
    return tr;
  }

  function page() {
    const next = rows.slice(shown, shown + PAGE);
    body.append(...next.map(row));
    shown += next.length;
    const left = rows.length - shown;
    more.toggleAttribute("hidden", left <= 0);
    more.textContent = `Show ${Math.min(PAGE, left)} more`;
  }

  more.addEventListener("click", page);

  function show(id) {
    const tag = id ? id.slice(4) : null;
    const active = body.contains(document.activeElement) ? document.activeElement.dataset.id : null;
    if (groups && host.hidden) { rows = []; body.replaceChildren(); return; }
    table.caption.textContent = groups && !tag ? "Groups by size, notes by links" : "Notes in the graph, most linked first";
    rows = tag === null ? (groups ? grouped() : all) : all.filter(({ node }) => node.tags.includes(tag));
    shown = 0;
    body.replaceChildren();
    page();
    if (active) {
      const selector = 'button[data-id="' + active + '"]';
      while (shown < rows.length && !body.querySelector(selector)) page();
      body.querySelector(selector)?.focus({ preventScroll: true });
    }
  }

  function focus(id) {
    const next = id && id.startsWith("tag:") ? id : "";
    if (select.value === next) return;
    select.value = next;
    show(select.value);
  }

  select.addEventListener("change", () => {
    show(select.value);
    onTag(select.value);
  });

  return {
    focusCaption() {
      table.caption.focus();
      table.caption.scrollIntoView({ block: "nearest" });
    },
    focusNote(id) {
      focus(id);
      const index = rows.findIndex(item => item.node?.id === id);
      if (index < 0) return;
      while (index >= shown) page();
      body.rows[index]?.querySelector(".graph-link")?.focus();
    },
    focus, tag: () => select.value, reveal: () => { if (groups) show(select.value); },
    appendPicker(legend) {
      if (select.options.length > 1) legend.append(control);
    },
    render(nodes, linksOf, nextGroups, preserve) {
      groups = nextGroups;
      const before = preserve && select.value;
      const tags = nodes.filter((n) => n.tier === "tag")
        .sort((a, b) => b.hub - a.hub || a.title.localeCompare(b.title));
      picker.close(false);
      const options = document.createDocumentFragment();
      options.append(new Option("All notes", ""));
      for (const n of tags) options.append(new Option(n.title, n.id));
      select.replaceChildren(options);
      if (before && tags.some(n => n.id === before)) select.value = before;
      picker.refresh();
      all = nodes.filter((n) => n.tier !== "tag")
        .map((node) => ({ node, links: linksOf(node.id) }))
        .sort((a, b) => b.links - a.links || a.node.title.localeCompare(b.node.title));
      show(select.value);
    },
  };
}
