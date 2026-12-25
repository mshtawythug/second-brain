/* The landing: what boot shows when the URL names no note (PR-N seam, spec §3).
 *
 * The no-`id` branch of main.js's boot(), moved here so the home-note work
 * (U2-07) owns one module and never edits main.js. Today it shows the list:
 * on a narrow screen boot starts in the list view (U2-21), and the inspector
 * keeps its "Select a note" empty state.
 */

/* Called by boot() after the tree has loaded, only when no `id` is in the URL. */
export function showLanding() {
  document.body.dataset.view = "list";
}
