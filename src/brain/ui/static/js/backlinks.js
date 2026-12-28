/* The "Linked from" card: which documents link INTO the open note.
 *
 * Split out of marginalia.js by PR-N (U2-12), behaviour unchanged: the same
 * `/links` fetch, the same rows, the same silence on failure. It is now its own
 * card in the note's rail, last in the order (dom.js INSPECTOR_BLOCKS), where
 * the old site kept its backlinks.
 *
 * NOT AWAITED, and that is the T14 requirement rather than a style choice. The
 * note body is painted by renderInspector before this runs; making the card's
 * request block would put a second round trip between the reader and a note
 * that is already fetched and ready. `fetchBacklinks` answers from its cache or
 * starts the request and answers `undefined`; when the answer lands it
 * re-renders this card.
 *
 * SILENT ON FAILURE — no toast, no placeholder, no empty card; see
 * note_fetch.js. NO innerHTML: every node is built with `el()`.
 *
 * ONE ROW PER DOCUMENT (U2-03). The route already collapses a page that links
 * here in several forms into one row (routes_links._dedupe_backlinks); the rows
 * are drawn with the Related card's `railRow`, so the two lists look alike: an
 * icon, the display title, and the draft dot the tree uses when the linking
 * page is a draft. When two rows still share a title, which is two different
 * documents, each shows its parent folder as a muted line under the title, so
 * neither is hidden and they can be told apart.
 */

import { displayTitle } from "/static/display_name.js";
import { el, placeInspectorBlock, railCard, railHost } from "/static/js/dom.js";
import { icon } from "/static/js/icons.js";
import { perNoteFetch } from "/static/js/note_fetch.js";
import { railRow } from "/static/js/related.js";
import { state, subscribe } from "/static/js/store.js";

let wired = false;

/* The backlink rows for a note, through the shared per-note fetch (note_fetch.js
 * — read its header for the cache, the revision key, the failure sentinel and
 * the stale-response guard). The rows are `payload.backlinks`, and a FAILED
 * fetch caches `[]` — no card — where the graph and the related rail cache
 * `null`. */
const fetchBacklinks = perNoteFetch({
  endpoint: "links",
  normalise: (payload) => (
    Array.isArray(payload && payload.backlinks) ? payload.backlinks : []
  ),
  failed: [],
  rerender: () => renderBacklinks(),
});

/* Idempotent, like wireMarginalia(): a second call must not register a second
   subscriber drawing a second card over the first. */
export function wireBacklinks() {
  if (wired) return;
  wired = true;
  subscribe(renderBacklinks);
  renderBacklinks();
}

export function renderBacklinks() {
  const host = railHost();
  if (!host) return;
  /* Remove our own previous card before deciding whether to draw a new one:
     a card describing the previously open note is worse than none. */
  const stale = host.querySelector(".backlinks-rail");
  if (stale) stale.remove();

  const note = state.note;
  /* Editing: the card describes a rendering the reader is not looking at.
     Withheld: nothing about a withheld note is drawn or requested. */
  if (!note || state.editing || note.withheld) return;

  const rows = fetchBacklinks(note);
  if (rows === undefined || !rows.length) return;
  placeInspectorBlock(host, buildCard(rows));
}

/* The icon for a linking row: a computed (derived) connection shows waypoints,
   an authored link a page. */
const AUTHORED_ICON = "file-text";
const DERIVED_ICON = "waypoints";

function buildCard(rows) {
  const nav = railCard("nav", "backlinks-rail", "Linked from");
  const list = el("ul");
  const collisions = collidingTitles(rows);
  for (const row of rows) list.appendChild(buildRow(row, collisions));
  nav.appendChild(list);
  return nav;
}

/* The display titles more than one row shows. */
function collidingTitles(rows) {
  const seen = new Map();
  for (const row of rows) {
    const shown = shownTitle(row);
    seen.set(shown, (seen.get(shown) || 0) + 1);
  }
  return new Set([...seen].filter(([, count]) => count > 1).map(([shown]) => shown));
}

/* The TITLE, not the link text. `link_text` is what the AUTHOR typed inside
   the brackets, an alias or a partial, and a card that showed it would name
   the same document differently on every page that links to it. */
function shownTitle(row) {
  return displayTitle(String(row.title ?? ""), row.vault_path);
}

/* The folder a vault path sits in ("people/archive"), or "" at the root. */
function parentFolder(vaultPath) {
  if (typeof vaultPath !== "string") return "";
  const cut = vaultPath.lastIndexOf("/");
  return cut > 0 ? vaultPath.slice(0, cut) : "";
}

function buildRow(row, collisions) {
  const item = el("li");
  const folder = collisions.has(shownTitle(row)) ? parentFolder(row.vault_path) : "";
  const link = railRow({
    id: row.id,
    title: row.title,
    vaultPath: row.vault_path,
    iconName: row.link_kind === "derived" ? DERIVED_ICON : AUTHORED_ICON,
    detail: folder ? el("span", "rail-row-folder", folder) : null,
    /* Labelled, not decorative, as in the tree: the dot is the only sign that
       the linking page is a draft. */
    extra: row.draft === true
      ? [icon("circle-dot", { label: "Draft", className: "dot-draft" })]
      : [],
  });
  /* `derived` edges are computed, not authored, so they are marked: a reader
     deciding whether a connection is one they made needs to see which are
     theirs. The attribute carries it rather than a class, so the distinction
     survives restyling. */
  if (row.link_kind) link.dataset.linkKind = row.link_kind;
  item.appendChild(link);
  return item;
}
