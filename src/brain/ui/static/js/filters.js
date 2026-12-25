/* The filter row (U2-08, U2-09, U2-18): Source, Type and Tag pickers and the Date
 * button, one row, with the active filters as removable chips under it.
 *
 * Drawn into `#filter-row` (the PR-N seam, spec §3), so the middle column owns
 * one module and never edits the shell's markup or boot. main.js mounts the row
 * BEFORE `upgradeAll()`, so the three selects are upgraded to the designed
 * picker (js/picker.js) as any static `<select data-upgrade="picker">` is. This
 * module configures them only through `upgradeSelect`'s API; picker.js is not
 * edited. Each select keeps `data-filter-noun`, so its filter field is always on
 * whatever any configuration says (owner, 2026-12-24, spec §0.6 item 2).
 *
 * THE TAG PICKER (U2-08, U2-18): options sorted by count, highest first, with the
 * count right-aligned; tags used once folded behind "Show N tags used once"; a
 * footer pointing at `brain tags suggest-merges` (text only: no write path from
 * the UI). Before a search its counts are the corpus's (`/api/facets`); after
 * one they are the response's match-scoped `facets.tag`, so the numbers describe
 * the results (routes_meta.facets' docstring).
 *
 * THE DATE (U2-09) is js/date_range.js's designed range picker: there is no
 * native date input. `state.filters.after` / `before` are its values, and the
 * URL round-trip is unchanged (store.js reads and writes them).
 *
 * STATE -> CONTROLS ON EVERY DISPATCH (PR-N): a filter set from anywhere (a tag
 * link, a chip) is drawn by `syncFilterControls`, so such a caller only sets
 * `state.filters` and dispatches. CONTROLS -> STATE on `change`: the URL is
 * synced (a filter is a navigation) and the search re-runs.
 */

import { api } from "/static/js/api.js";
import { mountDateRange, rangeLabel } from "/static/js/date_range.js";
import { $, el } from "/static/js/dom.js";
import { icon } from "/static/js/icons.js";
import { pickerFor, upgradeSelect } from "/static/js/picker.js";
import { runSearch } from "/static/js/results.js";
import { onUiRequest, state, subscribe, syncUrl } from "/static/js/store.js";

/* The picker controls, as [element id, state.filters key] pairs. Declared once:
   the row is drawn, seeded and bound from it. */
export const FILTERS = [["f-source", "source"], ["f-type", "type"], ["f-tag", "tag"]];

/* The filter keys the Date button owns. */
const DATE_KEYS = ["after", "before"];

/* The three facet pickers: [id, placeholder label, filter noun, aria-label]. */
const PICKERS = [
  ["f-source", "Source", "sources", "Filter by source"],
  ["f-type", "Type", "types", "Filter by type"],
  ["f-tag", "Tag", "tags", "Filter by tag"],
];

/* The words a chip says before a filter's value. */
const CHIP_NAMES = { source: "Source", type: "Type", tag: "Tag" };

let mounted = false;
let dateRange = null;
/* The corpus vocabularies from /api/facets, kept so an idle ledger can put the
   Tag picker's corpus counts back after a search showed match-scoped ones. */
let corpus = null;
/* Which tag buckets the Tag picker shows now: "corpus" or the facets object. */
let tagSource = null;

function buildPicker([id, label, noun, aria]) {
  const select = el("select");
  select.dataset.upgrade = "picker";
  select.id = id;
  select.dataset.filterNoun = noun;
  select.setAttribute("aria-label", aria);
  select.appendChild(new Option(label, ""));
  return select;
}

/* The Tag picker's configuration (U2-08, U2-18), through picker.js's API only. */
export function configureTagPicker() {
  const select = $("f-tag");
  if (!select) return null;
  return upgradeSelect(select, {
    sort: "count",
    minor: (option) => option.count === 1,
    moreLabel: (n) => `Show ${n} ${n === 1 ? "tag" : "tags"} used once`,
    /* U2-18: text only; the merge tooling exists and is dry-run first. */
    footer: (node) => {
      const hint = el("p", "picker-hint");
      hint.append("Similar tags? Run ", el("code", null, "brain tags suggest-merges"), ".");
      node.appendChild(hint);
    },
  });
}

/* Open the Tag picker, as "All tags…" and `requestUi("tag-picker")` do. */
export function openTagPicker() {
  const select = $("f-tag");
  const picker = select ? pickerFor(select) : null;
  if (!picker) return false;
  if (!picker.open) picker.trigger.click();
  return true;
}

function writeFilters(patch) {
  Object.assign(state.filters, patch);
  syncUrl();
  runSearch();
}

/* Draws the row once and binds it. Idempotent. Called by main.js's boot before
   `upgradeAll()`. */
export function mountFilterRow() {
  if (mounted) return;
  const row = $("filter-row");
  if (!row) return;
  mounted = true;
  const controls = el("div", "filter-controls");
  for (const spec of PICKERS) controls.appendChild(buildPicker(spec));
  row.appendChild(controls);
  dateRange = mountDateRange(controls, {
    read: () => ({ after: state.filters.after || "", before: state.filters.before || "" }),
    apply: (range) => writeFilters({ after: range.after, before: range.before }),
  });
  const chips = el("div", "filter-chips");
  chips.id = "filter-chips";
  chips.setAttribute("aria-label", "Active filters");
  chips.setAttribute("role", "group");
  row.appendChild(chips);
  for (const [id, key] of FILTERS) {
    $(id).addEventListener("change", (event) => { writeFilters({ [key]: event.target.value }); });
  }
  configureTagPicker();
  onUiRequest("tag-picker", openTagPicker);
  measureSearchHead(row);
  subscribe(syncFilterControls);
  subscribe(refillTagsFromSearch);
}

/* The sticky head's height, as `--search-head-h` on the ledger, so its
   `scroll-padding-top` keeps a focused row out from under the head (U2-08). The
   head's height varies (chips, the fallback notice), so it is measured, live. */
function measureSearchHead(row) {
  const head = row.closest(".search-head");
  const ledger = row.closest(".ledger");
  if (!head || !ledger || typeof ResizeObserver !== "function") return;
  const write = () => {
    ledger.style.setProperty("--search-head-h", `${Math.ceil(head.getBoundingClientRect().height)}px`);
  };
  new ResizeObserver(write).observe(head);
  write();
}

/* The active filters, as `{ key, label }` chips: one per set picker, one for the date. */
export function activeChips(filters) {
  const chips = [];
  for (const [, key] of FILTERS) {
    if (filters[key]) chips.push({ keys: [key], label: `${CHIP_NAMES[key]}: ${filters[key]}` });
  }
  if (filters.after || filters.before) {
    chips.push({ keys: DATE_KEYS, label: rangeLabel(filters.after, filters.before) });
  }
  return chips;
}

/* Draw removable chips for `filters` into `host` (the row's, and the no-results
   state's in results.js). Each chip clears its filter; with `withClear` a
   "Clear filters" button clears them all. */
export function drawChips(host, filters, { withClear = false } = {}) {
  const chips = activeChips(filters);
  for (const chip of chips) {
    const button = el("button", "filter-chip");
    button.type = "button";
    button.setAttribute("aria-label", `Remove filter ${chip.label}`);
    button.append(el("span", "filter-chip-label", chip.label), icon("x"));
    button.addEventListener("click", () => {
      writeFilters(Object.fromEntries(chip.keys.map((key) => [key, ""])));
    });
    host.appendChild(button);
  }
  if (withClear && chips.length) {
    const clear = el("button", "ghost-btn filter-clear", "Clear filters");
    clear.type = "button";
    clear.addEventListener("click", clearFilters);
    host.appendChild(clear);
  }
  return chips.length;
}

export function clearFilters() {
  writeFilters(Object.fromEntries(Object.keys(state.filters).map((key) => [key, ""])));
}

/* Push `state.filters` into the controls, writing only what differs. */
export function syncFilterControls() {
  for (const [id, key] of FILTERS) {
    const node = $(id);
    const value = state.filters[key] || "";
    if (!node || node.value === value) continue;
    /* A value the options do not hold yet (a tag link to a tag the match-scoped
       list lacks) gets an option, or the select would silently stay on "". */
    if (value && ![...node.options].some((option) => option.value === value)) {
      node.appendChild(bucketOption({ value, count: null }));
    }
    node.value = value;
  }
  if (dateRange) dateRange.sync();
  for (const chips of document.querySelectorAll(".filter-chips")) {
    chips.textContent = "";
    chips.hidden = drawChips(chips, state.filters) === 0;
  }
}

export async function loadFacets() {
  try {
    corpus = await api("/api/facets");
    fillSelect($("f-source"), "Source", corpus.sources);
    fillSelect($("f-type"), "Type", corpus.content_types);
    fillSelect($("f-tag"), "Tag", corpus.tags);
    tagSource = "corpus";
    /* Options arrived after the URL seeded the value: re-apply it. */
    syncFilterControls();
    refillTagsFromSearch();
  } catch (e) { /* pickers degrade to empty; search still works */ }
}

/* After a search, the Tag picker's counts are the response's match-scoped facets
   (U2-08); idle again, they go back to the corpus's. */
export function refillTagsFromSearch() {
  const select = $("f-tag");
  if (!select || !corpus) return;
  const facets = state.searchStatus === "ready" && state.meta && state.meta.facets
    ? state.meta.facets : null;
  if (facets && Array.isArray(facets.tag)) {
    if (tagSource === facets) return;
    tagSource = facets;
    fillSelect(select, "Tag", facets.tag);
  } else if (state.searchStatus === "idle" && tagSource !== "corpus") {
    tagSource = "corpus";
    fillSelect(select, "Tag", corpus.tags);
  } else {
    return;
  }
  syncFilterControls();
}

function bucketOption(bucket) {
  const option = new Option(bucket.value, bucket.value);
  if (bucket.count != null) option.dataset.count = String(bucket.count);
  return option;
}

function fillSelect(node, label, buckets) {
  if (!node) return;
  const keep = node.value;
  const options = [new Option(label, "")];
  for (const bucket of buckets || []) options.push(bucketOption(bucket));
  /* The chosen value survives a refill even when the new buckets lack it. */
  if (keep && !options.some((option) => option.value === keep)) {
    options.push(bucketOption({ value: keep, count: null }));
  }
  node.replaceChildren(...options);
  node.value = keep;
}
