/* The DOM primitives every render module uses — `$`, `el`, `toast` — and the
 * one rule for where a card goes in the note's rail (`placeInspectorBlock`).
 *
 * NOT in the spec's §2 table, which lists seven js modules. `$`, `el` and
 * `toast` are used by tree.js, results.js, inspector.js and main.js alike, so
 * the alternative was to park them in store.js — a module whose entire job is
 * "state and URL sync" and which would then also own element construction. One
 * reason to change per module is the inherited rule; this is the file that
 * keeps store.js honest.
 */

export const $ = (id) => document.getElementById(id);

export const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;   // textContent, never innerHTML
  return node;
};

/* The app's designed controls (spec §0.3 gate 3). A setting checkbox is a
   SWITCH: still a real checkbox (form semantics, Space toggles, `.checked`), with
   `role="switch"` so it is announced as on/off, drawn by css/controls.css from the
   `ui-switch` class. A radio keeps its semantics and is drawn from `ui-radio`.
   The no-native-control guard (tests/test_ui_native_controls.py) accepts a
   checkbox or radio only with its class, so these two are where JS makes one. */
export function switchInput() {
  const box = el("input", "ui-switch");
  box.type = "checkbox";
  box.setAttribute("role", "switch");
  return box;
}

export function radioInput() {
  const radio = el("input", "ui-radio");
  radio.type = "radio";
  return radio;
}

export function toast(message, kind) {
  const node = $("toast");
  node.textContent = message;
  node.dataset.kind = kind || "info";
  node.hidden = false;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => { node.hidden = true; }, 3600);
}

/* U2-17: a row's tooltip is its FULL title, and only while the visible title is
   truncated (the title text is one line with an ellipsis). Never an id: the id
   is reachable through Copy path and the URL, not hover. Measured, so it is
   called after the rows are in the document; `watchTruncation` re-measures when
   the list's box changes size. */
export function syncTruncationTitles(host, rowSelector, textSelector) {
  for (const row of host.querySelectorAll(rowSelector)) {
    const text = row.querySelector(textSelector);
    if (text && text.scrollWidth > text.clientWidth) row.title = text.textContent;
    else row.removeAttribute("title");
  }
}

const watchedHosts = new WeakSet();

/* Re-run `syncTruncationTitles` whenever `host` is resized. Idempotent per host. */
export function watchTruncation(host, rowSelector, textSelector) {
  if (watchedHosts.has(host) || typeof ResizeObserver === "undefined") return;
  watchedHosts.add(host);
  new ResizeObserver(() => syncTruncationTitles(host, rowSelector, textSelector))
    .observe(host);
}

/* THE NOTE'S RAIL: its host, its card shape, and the order of its cards,
 * DEFINED ONCE (U2-12).
 *
 * Four modules draw a card into the rail, `#note-aside` — graph_rail.js, marginalia.js
 * (the table of contents), related.js and backlinks.js — and each re-renders
 * when ITS OWN fetch resolves. With a bare `appendChild` the order on screen
 * would be the order the network answered in. This list is the one source of
 * truth for the order, by the class each card carries, and
 * `placeInspectorBlock` is the only way a card enters the host. The order is
 * the old site's right column: Graph view, Table of contents (above Related, so
 * a long list cannot squash it), Related, then Linked from.
 *
 * The rail is a sibling of `#inspector`, not inside its grid, so a card never
 * takes one of the note's grid tracks; renderInspector's wipe does not reach it,
 * and each renderer removes its own previous card before drawing.
 */
const INSPECTOR_BLOCKS = ["local-graph", "marginalia", "related-rail", "backlinks-rail"];

/* The rail every card is placed in. */
export const railHost = () => $("note-aside");

/* A rail card: `<tag class="<block> rail-card" aria-label=…>` opening with its
   heading, one shared heading style for every card (U2-06). */
export function railCard(tag, blockClass, heading) {
  const card = el(tag, `${blockClass} rail-card`);
  card.setAttribute("aria-label", heading);
  card.appendChild(el("h2", "rail-heading", heading));
  return card;
}

function blockRank(node) {
  return INSPECTOR_BLOCKS.findIndex((name) => node.classList.contains(name));
}

export function placeInspectorBlock(host, node) {
  const rank = blockRank(node);
  /* A block this list does not name has no place in the order, and guessing
     one is how the order stops being defined in one place. */
  if (rank < 0) throw new Error(`unknown inspector block: ${node.className}`);
  for (const child of host.children) {
    if (blockRank(child) > rank) {
      host.insertBefore(node, child);
      return;
    }
  }
  host.appendChild(node);
}
