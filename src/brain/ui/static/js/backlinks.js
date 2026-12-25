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
 */

import { el, placeInspectorBlock, railCard, railHost } from "/static/js/dom.js";
import { perNoteFetch } from "/static/js/note_fetch.js";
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

function buildCard(rows) {
  const nav = railCard("nav", "backlinks-rail", "Linked from");
  const list = el("ul");
  for (const row of rows) {
    const item = el("li");
    /* The TITLE, not the link text. `link_text` is what the AUTHOR typed inside
       the brackets — an alias, a partial, sometimes a lower-cased fragment —
       and a card that showed it would name the same document differently on
       every page that links to it. The title is the document's own name. */
    const link = el("a", null, row.title);
    link.setAttribute("href", `?id=${encodeURIComponent(row.id)}`);
    link.dataset.noteId = row.id;
    /* `derived` edges are computed, not authored, so they are marked: a reader
       deciding whether a connection is one they made needs to see which are
       theirs. The attribute carries it rather than a class, so the distinction
       survives restyling. */
    if (row.link_kind) link.dataset.linkKind = row.link_kind;
    link.addEventListener("click", (event) => {
      event.preventDefault();
      openNoteById(row.id);
    });
    item.appendChild(link);
    list.appendChild(item);
  }
  nav.appendChild(list);
  return nav;
}

/* Imported lazily, at click time, to keep this module out of the
   inspector <-> tree import cycle that store.js's header documents. */
async function openNoteById(id) {
  const inspector = await import("/static/js/inspector.js");
  inspector.openNote(id);
}
