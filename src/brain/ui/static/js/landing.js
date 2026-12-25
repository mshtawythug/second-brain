/* The landing: what boot shows when the URL names no note (U2-07 a).
 *
 * The no-`id` branch of main.js's boot() (moved here by PR-N so this work never
 * edits main.js). The old site opened on `index.md`; so does this one:
 *
 * - With a home note in the (gated) tree, it is opened WITHOUT a history entry
 *   (`openNote(id, {landing: true})` writes the URL with `syncUrl({replace:
 *   true})`), so Back leaves the app instead of landing on an empty page first,
 *   and the narrow two-view stack stays on the list (U2-21).
 * - With none, the inspector shows a designed welcome (`welcomePanel`), not a
 *   random note: "No home note yet. Create index.md at the top of your vault and
 *   it opens here." with the "+ New" action when the server is writable.
 */

import { $, el } from "/static/js/dom.js";
import { withIcon } from "/static/js/icons.js";
import { openNote } from "/static/js/inspector.js";
import { state } from "/static/js/store.js";

/* The home note's vault path: the vault root's index. */
export const HOME_PATH = "index.md";

/* The id of the home note in `tree`, or null. Root-level notes only. */
export function homeNoteId(tree = state.tree) {
  const found = ((tree && tree.notes) || []).find((note) => note.path === HOME_PATH);
  return found ? found.id : null;
}

/* Called by boot() after the tree has loaded, only when no `id` is in the URL. */
export function showLanding() {
  document.body.dataset.view = "list";
  const id = homeNoteId();
  if (id) openNote(id, { landing: true, origin: "Home" });
}

/* The no-home welcome, for the inspector's empty state. */
export function welcomePanel() {
  const panel = el("section", "welcome");
  panel.setAttribute("aria-labelledby", "welcome-title");
  const heading = el("h2", "welcome-title", "No home note yet");
  heading.id = "welcome-title";
  const text = el("p", "welcome-text");
  text.append("Create ", el("code", null, HOME_PATH),
    " at the top of your vault and it opens here.");
  panel.append(heading, text);
  const create = $("new-note");
  if (create && !create.hidden) {
    const button = withIcon(el("button", "accent-btn welcome-new"), "plus", "New");
    button.type = "button";
    button.addEventListener("click", () => create.click());
    panel.appendChild(button);
  }
  return panel;
}
