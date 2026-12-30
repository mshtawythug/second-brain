/* The polite live region that says "Opened <title>" when an open from the tree
   column keeps focus in the tree (inspector.js focusNoteTitle).

   - Made once at boot (wireNoteAnnounce, main.js), so it is in the page before
     its first sentence: a region and its text added together can go unread.
   - Kept outside #inspector, which is redrawn on every dispatch, and visually
     hidden (note.css .note-announce): the note is on screen; the sentence is
     for a screen-reader user whose focus stayed in the tree.
   - Written with textContent only: a title is text, never markup.
   - Emptied once its note is no longer the open one (Home, a deleted note,
     another note opened by any route), so a reader moving through the page
     does not find a sentence about a note that is gone.
   - One sentence pending at a time: a new announcement cancels the last, and
     a sentence is said only if its note is still the selected one when it
     fires (some paths, main.js goHome, set state.selectedId before they
     dispatch). openNote selects the new note before it fetches, so a second
     open within the delay silences the first. */
import { el } from "/static/js/dom.js";
import { state, subscribe } from "/static/js/store.js";

/* Cleared, then filled after this delay (a timeout, not a frame a redraw can
   race), so the same note opened twice is said twice. */
const ANNOUNCE_DELAY_MS = 50;

let region = null;
let pending = 0;
let announcedId = null;

export function wireNoteAnnounce() {
  region = el("p", "note-announce");
  region.id = "note-announce";
  region.setAttribute("role", "status");
  region.setAttribute("aria-live", "polite");
  document.body.appendChild(region);
  subscribe(() => { if (state.selectedId !== announcedId) clearNoteAnnounce(); });
}

/* Empties the region and drops any sentence still waiting. */
export function clearNoteAnnounce() {
  clearTimeout(pending);
  pending = 0;
  if (region) region.textContent = "";
}

/* `id` is the note being announced; `title` is what its heading shows. */
export function announceOpened(id, title) {
  if (!region) return;
  clearNoteAnnounce();
  announcedId = id;
  pending = setTimeout(() => {
    pending = 0;
    if (state.selectedId === id) region.textContent = `Opened ${title || "note"}`;
  }, ANNOUNCE_DELAY_MS);
}
