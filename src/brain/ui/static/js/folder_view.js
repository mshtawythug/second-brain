/* The folder view (U2-14 "All briefs", U2-07's folder links): the ledger lists
 * one folder's notes, newest first, driven by `state.folder` (a navigational URL
 * param, so Back works and the view is shareable).
 *
 * GATED DATA ONLY. The rows come from the vault tree the app already loaded
 * (`state.tree`, `/api/tree`), which the server gates on the titles lens like
 * every unprompted listing; this view adds no request and no second gate. The
 * tree's leaves carry `draft`, so drafts show, badged, as they do in the tree.
 * A folder lists its whole subtree: the brief writer files `daily/YYYY/…`, and
 * "All briefs" opens `daily`.
 *
 * Drawn into `#discovery` by js/discovery.js's render, which owns that host.
 */

import { folderPathLabel } from "/static/display_name.js";
import { el } from "/static/js/dom.js";
import { icon, withIcon } from "/static/js/icons.js";
import { state } from "/static/js/store.js";
import { documentRow, skeletonList } from "/static/js/discovery.js";

/* The tree node at `path` ("daily", "daily/2026"), or null. */
export function findFolder(tree, path) {
  if (!tree) return null;
  const parts = String(path || "").split("/").filter(Boolean);
  let node = tree;
  for (let i = 0; i < parts.length; i += 1) {
    const want = parts.slice(0, i + 1).join("/");
    node = (node.children || []).find((child) => child.path === want) || null;
    if (!node) return null;
  }
  return node;
}

/* Every note under `node`, newest first (undated last, then by title). */
export function folderNotes(node) {
  const notes = [];
  const walk = (folder) => {
    notes.push(...(folder.notes || []));
    for (const child of folder.children || []) walk(child);
  };
  if (node) walk(node);
  return notes.sort((a, b) => {
    if (a.date !== b.date) {
      if (!a.date) return 1;
      if (!b.date) return -1;
      return a.date < b.date ? 1 : -1;
    }
    return String(a.title).localeCompare(String(b.title));
  });
}

/* Render the view for `state.folder` into `host`; `onClose` leaves it, and
   `focusBack` focuses its back button (set when the view first opens). */
export function renderFolderView(host, { onClose, focusBack = false }) {
  const section = el("section", "disc-panel disc-folder-view");
  section.setAttribute("aria-labelledby", "disc-folder-head");
  /* It returns to the column's idle view, which is headed "Recent". */
  const back = withIcon(el("button", "disc-back"), "arrow-left", "Recent");
  back.type = "button";
  back.addEventListener("click", onClose);
  section.appendChild(back);
  const heading = el("h2", "view-head");
  heading.id = "disc-folder-head";
  heading.append(icon("folder-open", { className: "view-head-icon" }),
    el("span", "view-head-name", folderPathLabel(state.folder)));
  section.appendChild(heading);

  if (!state.tree) {
    section.appendChild(skeletonList());
    host.appendChild(section);
    if (focusBack) back.focus({ preventScroll: true });
    return;
  }
  const notes = folderNotes(findFolder(state.tree, state.folder));
  heading.appendChild(el("span", "view-head-count",
    `${notes.length} ${notes.length === 1 ? "note" : "notes"}`));
  if (notes.length === 0) {
    section.appendChild(el("p", "disc-empty", "No notes in this folder"));
  } else {
    const list = el("ol", "disc-list");
    for (const note of notes) {
      list.appendChild(documentRow(
        { id: note.id, title: note.title, vault_path: note.path, date: note.date,
          /* Tree notes are vault notes: the note icon, as in Recent. */
          source_kind: null, content_type: "note" },
        { draft: Boolean(note.draft) },
      ));
    }
    section.appendChild(list);
  }
  host.appendChild(section);
  if (focusBack) back.focus({ preventScroll: true });
}
