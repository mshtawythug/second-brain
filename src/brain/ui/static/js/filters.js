/* The filter row (PR-N seam, spec §3): Source, Type and Tag pickers and the two
 * date fields, drawn into `#filter-row`.
 *
 * MOVED OUT OF index.html AND main.js UNCHANGED, so the middle-column work owns
 * one module instead of editing the shell's markup and boot. The controls are
 * the same elements with the same ids, labels and `data-upgrade="picker"`
 * markers; main.js mounts the row BEFORE `upgradeAll()`, so the three selects
 * are upgraded to the designed picker exactly as when they were static markup.
 *
 * STATE -> CONTROLS ON EVERY DISPATCH. Before PR-N the controls were seeded only
 * at boot and on popstate (main.js `seedControls`), so a filter set from
 * anywhere else (a tag link, a header chip) left its control showing the old
 * value. `syncFilterControls` subscribes, so setting `state.filters.tag` and
 * dispatching is all such a caller does. A control is written only when it
 * differs: a date field mid-entry reads "" and must not be cleared under the
 * reader's fingers.
 *
 * CONTROLS -> STATE on `change`, as before: the URL is synced (a filter is a
 * navigation, store.js) and the search re-runs.
 */

import { api } from "/static/js/api.js";
import { $, el } from "/static/js/dom.js";
import { runSearch } from "/static/js/results.js";
import { state, subscribe, syncUrl } from "/static/js/store.js";

/* The filter controls, as [element id, state.filters key] pairs. Declared once
   because the row is drawn from it, seeded from it and bound from it, and two
   hand-maintained copies of the same list is how one of them silently loses a
   filter. */
export const FILTERS = [
  ["f-source", "source"], ["f-type", "type"],
  ["f-tag", "tag"], ["f-after", "after"], ["f-before", "before"],
];

/* The three facet pickers: [id, placeholder label, filter noun, aria-label]. */
const PICKERS = [
  ["f-source", "Source", "sources", "Filter by source"],
  ["f-type", "Type", "types", "Filter by type"],
  ["f-tag", "Tag", "tags", "Filter by tag"],
];

const DATES = [["f-after", "Updated after"], ["f-before", "Updated before"]];

let mounted = false;

function buildPicker([id, label, noun, aria]) {
  const select = el("select");
  select.dataset.upgrade = "picker";
  select.id = id;
  select.dataset.filterNoun = noun;
  select.setAttribute("aria-label", aria);
  select.appendChild(new Option(label, ""));
  return select;
}

function buildDate([id, aria]) {
  const input = el("input");
  input.type = "date"; // u2-native-ok: U2-09
  /* The marker the in-browser control sweep reads (test_ui_browser_controls). */
  input.dataset.nativeOk = "U2-09";
  input.id = id;
  input.setAttribute("aria-label", aria);
  return input;
}

/* Draws the row once and binds it. Idempotent. Called by main.js's boot before
   `upgradeAll()`. */
export function mountFilterRow() {
  if (mounted) return;
  const row = $("filter-row");
  if (!row) return;
  mounted = true;
  for (const spec of PICKERS) row.appendChild(buildPicker(spec));
  for (const spec of DATES) row.appendChild(buildDate(spec));
  for (const [id, key] of FILTERS) {
    $(id).addEventListener("change", (event) => {
      state.filters[key] = event.target.value; syncUrl(); runSearch();
    });
  }
  subscribe(syncFilterControls);
}

/* Push `state.filters` into the controls, writing only what differs. */
export function syncFilterControls() {
  for (const [id, key] of FILTERS) {
    const node = $(id);
    const value = state.filters[key] || "";
    if (node && node.value !== value) node.value = value;
  }
}

export async function loadFacets() {
  try {
    const facets = await api("/api/facets");
    fillSelect($("f-source"), "Source", facets.sources);
    fillSelect($("f-type"), "Type", facets.content_types);
    fillSelect($("f-tag"), "Tag", facets.tags);
    /* Options arrived after the URL seeded the value: re-apply it. */
    syncFilterControls();
  } catch (e) { /* dropdowns degrade to empty; search still works */ }
}

function fillSelect(node, label, buckets) {
  node.textContent = "";
  node.appendChild(new Option(label, ""));
  for (const bucket of buckets) {
    const text = bucket.count == null ? bucket.value : `${bucket.value} (${bucket.count})`;
    node.appendChild(new Option(text, bucket.value));
  }
}
