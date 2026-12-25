/* The picker's pure logic (spec §0.3 gate 3, U2-08): no DOM, so node runs it.
 *
 * js/picker.js draws the WAI-ARIA APG combobox + listbox; everything it DECIDES
 * lives here and is executed directly by tests/test_ui_picker_core.py:
 *
 * - `buildRows` turns the options into the rows the listbox shows: an optional
 *   pinned "clear" option (value ""), then each section (a label row, then its
 *   options), with every `minor` option of a section folded behind one
 *   "Show N more" row until the reader expands it. A filter query searches every
 *   option, minor ones included, and drops the fold (a query is already the
 *   narrowing a fold stands in for).
 * - `keyAction` is the keyboard state machine: which key does what, closed or
 *   open, with or without a filter field.
 * - `filterPlaceholder` names the filter field from the picker's own name.
 * - `moveActive` and `typeahead` move the active row (aria-activedescendant)
 *   over the navigable rows only: enabled options and the "more" row, never a
 *   section label or a disabled option. No wrap, as the APG listbox example.
 *
 * Options are plain objects: { value, label, count?, section?, minor?, disabled? }.
 * Sections keep first-appearance order unless `sectionOrder` names them.
 */

/* What a sort compares: by count, highest first, then by label; or as given. */
export const SORTS = Object.freeze({
  none: null,
  count: (a, b) => (b.count ?? -1) - (a.count ?? -1)
    || a.label.localeCompare(b.label),
  label: (a, b) => a.label.localeCompare(b.label),
});

/* The filter field's placeholder and name from the picker's name. A name that
   already starts with the word "Filter" (the Notes filters' aria-labels are
   "Filter by source" …) loses it, and a following "by", so the field never reads
   "Filter filter by source…". */
export function filterPlaceholder(name) {
  const rest = String(name || "").trim().replace(/^filter\b\s*(?:by\b\s*)?/i, "");
  return rest ? `Filter ${rest.toLowerCase()}…` : "Filter…";
}

/* An option whose label or value contains every word of `query`, case-folded. */
export function matches(option, query) {
  const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = `${option.label} ${option.value}`.toLowerCase();
  return words.every((word) => hay.includes(word));
}

/* The options a query keeps, in their given order. */
export function filterOptions(options, query) {
  return options.filter((option) => matches(option, query));
}

function sectionsOf(options, sectionOrder) {
  const map = new Map();
  for (const option of options) {
    const key = option.section || "";
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(option);
  }
  const keys = [...map.keys()];
  if (Array.isArray(sectionOrder) && sectionOrder.length) {
    const rank = (key) => {
      const i = sectionOrder.indexOf(key);
      return i < 0 ? sectionOrder.length : i;
    };
    keys.sort((a, b) => rank(a) - rank(b));
  }
  return keys.map((key) => [key, map.get(key)]);
}

/* The rows to draw, top to bottom:
 *   { type: "option", option }        one choosable row
 *   { type: "section", label }        a group heading (only for a named section)
 *   { type: "more", section, count }  the fold over a section's minor options
 * `expanded` is the set (or array) of section keys whose fold is open. */
export function buildRows(options, {
  query = "", expanded = [], sort = "none", sectionOrder = null,
} = {}) {
  const open = new Set(expanded);
  const compare = typeof sort === "function" ? sort : SORTS[sort] || null;
  const searching = String(query).trim() !== "";
  const rows = [];
  const clear = options.find((o) => o.value === "");
  if (clear) rows.push({ type: "option", option: clear });
  const rest = filterOptions(options.filter((o) => o !== clear), query);
  for (const [key, members] of sectionsOf(rest, sectionOrder)) {
    const sorted = compare ? members.slice().sort(compare) : members;
    const major = searching ? sorted : sorted.filter((o) => !o.minor);
    const minor = searching ? [] : sorted.filter((o) => o.minor);
    if (key) rows.push({ type: "section", label: key });
    for (const option of major) rows.push({ type: "option", option });
    if (minor.length && open.has(key)) {
      for (const option of minor) rows.push({ type: "option", option });
    } else if (minor.length) {
      rows.push({ type: "more", section: key, count: minor.length });
    }
  }
  return rows;
}

/* True for a row the keyboard can land on. */
export function isNavigable(row) {
  if (!row) return false;
  if (row.type === "more") return true;
  return row.type === "option" && !row.option.disabled;
}

/* Indices of the navigable rows, in order. */
export function navigableIndices(rows) {
  const out = [];
  rows.forEach((row, i) => { if (isNavigable(row)) out.push(i); });
  return out;
}

/* The row index of `value`'s option, or -1. */
export function indexOfValue(rows, value) {
  return rows.findIndex((row) => row.type === "option" && row.option.value === value);
}

/* The next active row index for a movement: "next", "prev", "first", "last".
 * From nothing (-1), "next" lands on the first row and "prev" on the last. No wrap. */
export function moveActive(rows, active, movement) {
  const nav = navigableIndices(rows);
  if (!nav.length) return -1;
  const at = nav.indexOf(active);
  switch (movement) {
    case "first": return nav[0];
    case "last": return nav[nav.length - 1];
    case "next": return at < 0 ? nav[0] : nav[Math.min(at + 1, nav.length - 1)];
    case "prev": return at < 0 ? nav[nav.length - 1] : nav[Math.max(at - 1, 0)];
    default: return active;
  }
}

/* The first navigable option after `from` (wrapping) whose label starts with
 * `buffer`, case-folded; a buffer of one repeated letter cycles through the
 * options with that initial (APG type-ahead). -1 when nothing matches. */
export function typeahead(rows, buffer, from) {
  const text = String(buffer || "").toLowerCase();
  if (!text) return -1;
  const same = [...text].every((ch) => ch === text[0]);
  const needle = same ? text[0] : text;
  const nav = navigableIndices(rows).filter((i) => rows[i].type === "option");
  if (!nav.length) return -1;
  const start = same ? nav.findIndex((i) => i > from) : nav.findIndex((i) => i >= from);
  const order = start < 0 ? nav : [...nav.slice(start), ...nav.slice(0, start)];
  const hit = order.find((i) => rows[i].option.label.toLowerCase().startsWith(needle));
  return hit === undefined ? -1 : hit;
}

/* One printable character, with no modifier that makes it a shortcut. */
export function isPrintable(key, mods = {}) {
  return typeof key === "string" && key.length === 1 && key !== " "
    ? !(mods.ctrlKey || mods.metaKey || mods.altKey)
    : false;
}

/* What a key does. `state`: { open, filter } where `filter` says the popup has
 * a filter field (the keystroke then lands in it) and `filterEmpty` whether it
 * holds nothing yet. Returns one of:
 *   "open", "open-first", "open-last", "open-type" (open, then type the key),
 *   "next", "prev", "first", "last", "choose", "close", "tab", "type", null.
 * null means "not ours": the browser's default runs (a caret move in the field). */
export function keyAction(key, state, mods = {}) {
  const { open = false, filter = false, filterEmpty = true } = state || {};
  if (!open) {
    if (key === "ArrowDown" || key === "Enter" || key === " ") return "open";
    if (key === "ArrowUp") return "open-last";
    if (key === "Home") return "open-first";
    if (key === "End") return "open-last";
    return isPrintable(key, mods) ? "open-type" : null;
  }
  switch (key) {
    case "ArrowDown": return mods.altKey ? null : "next";
    case "ArrowUp": return mods.altKey ? "choose" : "prev";
    case "Home": return filter && !filterEmpty ? null : "first";
    case "End": return filter && !filterEmpty ? null : "last";
    case "Enter": return "choose";
    case "Escape": return "close";
    case "Tab": return "tab";
    case " ": return filter ? null : "choose";
    default: return !filter && isPrintable(key, mods) ? "type" : null;
  }
}
