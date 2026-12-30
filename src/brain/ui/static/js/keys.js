/* The global keyboard map, and the typing guard that scopes single-key binds. */

import { $ } from "/static/js/dom.js";
import { dispatch, state } from "/static/js/store.js";
import { saveNote } from "/static/js/inspector.js";
import { closeDrawer, toggleAside, toggleTree } from "/static/js/shell.js";

export function wireKeys() {
  document.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    const typing = event.target.closest("input, textarea, [contenteditable]");

    if ((event.metaKey || event.ctrlKey) && event.key === "k") {
      event.preventDefault(); $("q").focus(); $("q").select(); return;
    }
    if ((event.metaKey || event.ctrlKey) && event.key === "s") {
      event.preventDefault(); if (state.editing) saveNote(); return;
    }
    /* ⌘G / Ctrl+G opens the Graph tab in Local mode around the open note, and
       toggles back (v0.3.0's shortcut, GI:2229-2242; it shadows find-next, as the
       old site did, ruling G12). The module is imported on first use, so the
       graph costs nothing until it is asked for. ⇧⌘G (find-previous) is left alone. */
    if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey
        && (event.key === "g" || event.key === "G")) {
      event.preventDefault();
      if (!document.querySelector("dialog[open]")) {
        import("/static/js/graph_tab.js").then((graph) => graph.toggleGraph()).catch(() => {});
      }
      return;
    }
    if ((event.metaKey || event.ctrlKey) && event.key === "e") {
      event.preventDefault();
      if (state.note?.editable && !state.note.withheld) dispatch({ editing: !state.editing });
      return;
    }
    /* ⌘B hides and shows the vault tree at every width (U2-12): its column
       where it is one, its drawer below 1600px. Both pane shortcuts act only on
       the Notes tab, where the panes and their toggles exist, and never while a
       modal dialog is open: a drawer opened behind it is one nobody can see. */
    const panesLive = document.body.dataset.tab === "notes"
      && !document.querySelector("dialog[open]");
    if ((event.metaKey || event.ctrlKey) && event.key === "b") {
      event.preventDefault(); if (panesLive) toggleTree(); return;
    }
    /* ⌘\ / Ctrl+\ hides and shows the note's rail: unbound in Chrome, Firefox
       and Safari (⌘⇧B is Chrome's bookmarks bar; Option-combinations change
       `event.key` on macOS). */
    if ((event.metaKey || event.ctrlKey) && event.key === "\\") {
      event.preventDefault(); if (panesLive) toggleAside(); return;
    }
    /* Escape closes an open drawer first, even from a field inside it, and
       returns focus to the drawer's toggle (U2-19) — unless a modal dialog is
       open: Escape is the dialog's, never the drawer's behind it. */
    if (event.key === "Escape" && !document.querySelector("dialog[open]")
        && closeDrawer()) { event.preventDefault(); return; }
    if (typing) return;                       /* single-key bindings only outside inputs */
    /* `/` focuses the search of the ACTIVE tab: the graph's on the Graph tab. */
    if (event.key === "/") {
      event.preventDefault();
      if (document.body.dataset.tab === "graph") {
        import("/static/js/graph_tab.js").then((graph) => graph.focusSearch()).catch(() => {});
      } else {
        $("q").focus();
      }
    }
    if (event.key === "Escape") { document.activeElement.blur(); }
  });
}
