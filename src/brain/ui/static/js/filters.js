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
 * the UI). Before a search its counts are the browseable corpus's (`/api/tags`,
 * the same numbers as Top tags, so the two lists agree); after one they are the
 * response's match-scoped `facets.tag`, so the numbers describe the results
 * (routes_meta.facets' docstring).
 *
 * THE SOURCE AND TYPE PICKERS: sorted by count, values with no notes left out,
 * and the vault's `none` source named "Vault notes".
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
import { $, el, syncTruncationTitles, watchTruncation } from "/static/js/dom.js";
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

/* Display names for facet values that are not words (the value is unchanged). */
const VALUE_LABELS = { source: { none: "Vault notes" } };

/* The line under the chips while filters are set but no search runs. */
export const IDLE_FILTER_HINT = "Filters apply when you search.";

function valueLabel(key, value) {
  return (VALUE_LABELS[key] && VALUE_LABELS[key][value]) || value;
}

let mounted = false;
let dateRange = null;
/* The corpus vocabularies from /api/facets, with `tags` replaced by /api/tags'
   browseable counts, kept so an idle ledger can put the Tag picker's corpus
   counts back after a search showed match-scoped ones. */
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

/* The Source and Type pickers: by count, like the Tag picker. */
function configureCountPicker(id) {
  const select = $(id);
  return select ? upgradeSelect(select, { sort: "count" }) : null;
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
  configureCountPicker("f-source");
  configureCountPicker("f-type");
  configureTagPicker();
  const hint = el("p", "filter-idle-hint", IDLE_FILTER_HINT);
  hint.id = "filter-idle-hint";
  row.appendChild(hint);
  onUiRequest("tag-picker", openTagPicker);
  measureSearchHead(row);
  subscribe(syncFilterControls);
  subscribe(refillTagsFromSearch);
  /* A chosen value cut to fit the row is named in full in its trigger's title
     (U2-17's rule for cut text), again whenever the row is resized. */
  watchTruncation(controls, ".picker-trigger", ".picker-value");
  syncFilterControls();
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
    if (filters[key]) {
      chips.push({ keys: [key], label: `${CHIP_NAMES[key]}: ${valueLabel(key, filters[key])}` });
    }
  }
  if (filters.after || filters.before) {
    chips.push({ keys: DATE_KEYS, label: rangeLabel(filters.after, filters.before) });
  }
  return chips;
}

/* Draw removable chips for `filters` into `host` (the row's); each chip clears
   its filter, and "Clear filters" clears them all. */
export function drawChips(host, filters) {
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
  if (chips.length) {
    const clear = el("button", "ghost-btn filter-clear", "Clear filters");
    clear.type = "button";
    clear.addEventListener("click", clearFilters);
    host.appendChild(clear);
  }
  return chips.length;
}

function clearFilters() {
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
      node.appendChild(bucketOption({ value, count: null }, key));
    }
    node.value = value;
  }
  if (dateRange) dateRange.sync();
  const controls = document.querySelector(".filter-controls");
  if (controls) syncTruncationTitles(controls, ".picker-trigger", ".picker-value");
  let set = 0;
  for (const chips of document.querySelectorAll(".filter-chips")) {
    chips.textContent = "";
    set = drawChips(chips, state.filters);
    chips.hidden = set === 0;
  }
  /* A filter with no search changes nothing on screen yet: say so (design M6). */
  for (const hint of document.querySelectorAll(".filter-idle-hint")) {
    hint.hidden = set === 0 || state.searchStatus !== "idle";
  }
}

export async function loadFacets() {
  try {
    const [facets, index] = await Promise.all([
      api("/api/facets"),
      api("/api/tags").catch(() => null),
    ]);
    corpus = { ...facets, tags: index && Array.isArray(index.tags) ? index.tags : facets.tags };
    fillSelect($("f-source"), "Source", corpus.sources, { key: "source", dropEmpty: true });
    fillSelect($("f-type"), "Type", corpus.content_types, { dropEmpty: true });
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

function bucketOption(bucket, key = "") {
  const option = new Option(valueLabel(key, bucket.value), bucket.value);
  if (bucket.count != null) option.dataset.count = String(bucket.count);
  return option;
}

/* Refill `node` with `buckets`; `dropEmpty` leaves out values no note carries
   (the chosen one stays). */
function fillSelect(node, label, buckets, { key = "", dropEmpty = false } = {}) {
  if (!node) return;
  const keep = node.value;
  const options = [new Option(label, "")];
  for (const bucket of buckets || []) {
    if (dropEmpty && bucket.count === 0 && bucket.value !== keep) continue;
    options.push(bucketOption(bucket, key));
  }
  /* The chosen value survives a refill even when the new buckets lack it. */
  if (keep && !options.some((option) => option.value === keep)) {
    options.push(bucketOption({ value: keep, count: null }, key));
  }
  node.replaceChildren(...options);
  node.value = keep;
}
