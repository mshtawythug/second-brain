/* The Date filter (U2-09): a designed range picker, with no native date input.
 *
 * One button in the filter row ("Date", "Since Nov 1", "Nov 1 – Dec 9") opens a
 * popover holding, top to bottom:
 *   - presets ("Past week" … "Any time"), which apply at once;
 *   - two labelled text fields, From and To (`YYYY-MM-DD`, validated on blur: an
 *     invalid or reversed range shows an inline error and is not applied);
 *   - a month grid, the WAI-ARIA APG Date Picker Dialog pattern: arrows move by
 *     day, PageUp/PageDown by month, Home/End to the week's ends, Enter picks
 *     (the first pick sets From, the second To), Escape closes and returns focus
 *     to the button;
 *   - Clear and Apply.
 * A non-modal dialog: Tab moves on and the popover closes when focus leaves it,
 * so it never traps the keyboard (gate 5).
 *
 * THE PURE HALF IS EXPORTED and executed under node (tests/test_ui_date_range.py):
 * parsing, validation, presets, the button label and the grid's arithmetic. All
 * day values are `YYYY-MM-DD` strings in the reader's calendar, worked in UTC so
 * a daylight-saving change can never move a day.
 */

import { el } from "/static/js/dom.js";
import { MONTHS } from "/static/js/dates.js";
import { icon } from "/static/js/icons.js";

const DAY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const MS_PER_DAY = 86400000;
/* Gap between the button and the popover, and the popover and the window, in px. */
const GAP_PX = 4;
const EDGE_PX = 8;
const WEEKDAY_SHORT = Object.freeze(["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"]);
const WEEKDAY_NAMES = Object.freeze(
  ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]);

/* ------------------------------------------------------------ pure part -- */

function toDate(day) {
  const match = DAY_RE.exec(day);
  return match ? new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])))
    : null;
}

function fromDate(date) {
  return date.toISOString().slice(0, 10);
}

/* True for a real calendar day written `YYYY-MM-DD` (2024-02-29 yes, 2023-02-29 no). */
export function isDay(text) {
  const date = typeof text === "string" ? toDate(text) : null;
  return Boolean(date) && fromDate(date) === text;
}

/* A typed field's value: `{ ok, value, error }`. Blank is a valid "no bound". */
export function parseTyped(text) {
  const value = String(text ?? "").trim();
  if (!value) return { ok: true, value: "", error: "" };
  if (!DAY_RE.test(value)) return { ok: false, value, error: "Use the form YYYY-MM-DD." };
  if (!isDay(value)) return { ok: false, value, error: `${value} is not a real date.` };
  return { ok: true, value, error: "" };
}

/* Both fields together: each must parse, and From may not be after To. */
export function validateRange(fromText, toText) {
  const from = parseTyped(fromText);
  if (!from.ok) return { ok: false, after: "", before: "", error: `From: ${from.error}` };
  const to = parseTyped(toText);
  if (!to.ok) return { ok: false, after: "", before: "", error: `To: ${to.error}` };
  if (from.value && to.value && from.value > to.value) {
    return { ok: false, after: "", before: "", error: "From is after To." };
  }
  return { ok: true, after: from.value, before: to.value, error: "" };
}

export function addDays(day, n) {
  return fromDate(new Date(toDate(day).getTime() + n * MS_PER_DAY));
}

/* `day` moved by `n` months, clamped to the target month's last day (Jan 31 + 1 = Feb 28/29). */
export function addMonths(day, n) {
  const date = toDate(day);
  const first = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + n, 1));
  const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0));
  first.setUTCDate(Math.min(date.getUTCDate(), last.getUTCDate()));
  return fromDate(first);
}

/* Today in the reader's own calendar, as `YYYY-MM-DD`. */
export function today(now = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/* The presets, first in the popover because a "since" is what this filter is
   mostly for. `range(today)` gives the `after`/`before` pair each sets. */
export const PRESETS = Object.freeze([
  { label: "Past week", range: (t) => ({ after: addDays(t, -7), before: "" }) },
  { label: "Past month", range: (t) => ({ after: addMonths(t, -1), before: "" }) },
  { label: "Past 3 months", range: (t) => ({ after: addMonths(t, -3), before: "" }) },
  { label: "Past year", range: (t) => ({ after: addMonths(t, -12), before: "" }) },
  { label: "Any time", range: () => ({ after: "", before: "" }) },
]);

function short(day, year) {
  const date = toDate(day);
  const label = `${MONTHS[date.getUTCMonth()]} ${date.getUTCDate()}`;
  return date.getUTCFullYear() === year ? label : `${label}, ${date.getUTCFullYear()}`;
}

/* The button's text: "Date", "Since Nov 1", "Until Dec 9" or "Nov 1 – Dec 9". */
export function rangeLabel(after, before, now = new Date()) {
  const year = now.getFullYear();
  const a = isDay(after) ? after : "";
  const b = isDay(before) ? before : "";
  if (a && b) return `${short(a, year)} – ${short(b, year)}`;
  if (a) return `Since ${short(a, year)}`;
  if (b) return `Until ${short(b, year)}`;
  return "Date";
}

/* The Date button's compact value ("Nov 1–", "–Dec 9", "Nov 1–Dec 9"): the
   row is narrow at 1024-1440, and the chip and the button's name carry the
   full words (design review). */
export function rangeShort(after, before, now = new Date()) {
  const year = now.getFullYear();
  const a = isDay(after) ? short(after, year) : "";
  const b = isDay(before) ? short(before, year) : "";
  return a || b ? `${a}–${b}` : "Date";
}

/* The grid's weeks for the month holding `day`: Sunday first, `null` padding. */
export function monthWeeks(day) {
  const date = toDate(day);
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  const lead = new Date(Date.UTC(year, month, 1)).getUTCDay();
  const length = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const cells = Array(lead).fill(null);
  for (let d = 1; d <= length; d += 1) cells.push(fromDate(new Date(Date.UTC(year, month, d))));
  while (cells.length % 7) cells.push(null);
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

/* Where a grid key moves the focused day (APG), or null for any other key. */
export function gridMove(day, key) {
  const weekday = toDate(day).getUTCDay();
  switch (key) {
    case "ArrowLeft": return addDays(day, -1);
    case "ArrowRight": return addDays(day, 1);
    case "ArrowUp": return addDays(day, -7);
    case "ArrowDown": return addDays(day, 7);
    case "PageUp": return addMonths(day, -1);
    case "PageDown": return addMonths(day, 1);
    case "Home": return addDays(day, -weekday);
    case "End": return addDays(day, 6 - weekday);
    default: return null;
  }
}

/* A grid pick: the first sets From (and clears To), the second sets To; a second
   pick before the first swaps them, so a pick never makes a reversed range. */
export function pick(range, day) {
  if (!range.after || range.before) return { after: day, before: "" };
  return day < range.after ? { after: day, before: range.after } : { after: range.after, before: day };
}

/* ------------------------------------------------------------- the DOM --- */

let serial = 0;

/* Draw the Date button and its popover into `host`.
 *   read()          -> { after, before } currently applied
 *   apply(range)    the caller writes the filters and re-runs the search
 * Returns { button, sync } — `sync()` redraws the button from read(). */
export function mountDateRange(host, { read, apply }) {
  const id = `date-range-${++serial}`;
  const root = el("div", "date-range");
  const button = el("button", "date-trigger");
  button.type = "button";
  button.id = "f-date";
  button.setAttribute("aria-haspopup", "dialog");
  button.setAttribute("aria-expanded", "false");
  const value = el("span", "date-value", "Date");
  button.append(icon("calendar-range", { className: "date-glyph" }), value);

  const pop = el("div", "date-popover");
  pop.id = `${id}-popup`;
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", "Filter by date");
  button.setAttribute("aria-controls", pop.id);
  root.append(button, pop);
  for (const node of root.querySelectorAll(".date-popover")) node.hidden = true;
  host.appendChild(root);

  let draft = { after: "", before: "" };
  let focusDay = today();
  /* The first grid pick after opening always starts a new range (sets From),
     whatever was applied before; the next sets To. */
  let fresh = true;

  /* ---- presets ---- */
  const presets = el("div", "date-presets");
  presets.setAttribute("role", "group");
  presets.setAttribute("aria-label", "Presets");
  for (const preset of PRESETS) {
    const chip = el("button", "date-preset", preset.label);
    chip.type = "button";
    chip.addEventListener("click", () => { commit(preset.range(today())); });
    presets.appendChild(chip);
  }

  /* ---- typed fields ---- */
  const fields = el("div", "date-fields");
  const makeField = (key, text) => {
    const label = el("label", "date-field");
    label.appendChild(el("span", "date-field-name", text));
    const input = el("input", "date-input");
    input.type = "text";
    input.id = `${id}-${key}`;
    input.inputMode = "numeric";
    input.autocomplete = "off";
    input.placeholder = "YYYY-MM-DD";
    input.setAttribute("aria-describedby", `${id}-error`);
    label.appendChild(input);
    fields.appendChild(label);
    return input;
  };
  const fromInput = makeField("from", "From");
  const toInput = makeField("to", "To");
  const error = el("p", "date-error");
  error.id = `${id}-error`;
  error.setAttribute("aria-live", "polite");

  /* ---- the month grid ---- */
  const nav = el("div", "date-nav");
  const prev = el("button", "date-step");
  prev.type = "button";
  prev.setAttribute("aria-label", "Previous month");
  prev.appendChild(icon("chevron-left"));
  const next = el("button", "date-step");
  next.type = "button";
  next.setAttribute("aria-label", "Next month");
  next.appendChild(icon("chevron-right"));
  const heading = el("h3", "date-month");
  heading.id = `${id}-month`;
  heading.setAttribute("aria-live", "polite");
  nav.append(prev, heading, next);
  const grid = el("table", "date-grid");
  grid.setAttribute("role", "grid");
  grid.setAttribute("aria-labelledby", heading.id);

  /* ---- actions ---- */
  const actions = el("div", "date-actions");
  const clear = el("button", "ghost-btn date-clear", "Clear");
  clear.type = "button";
  const applyButton = el("button", "accent-btn date-apply", "Apply");
  applyButton.type = "button";
  actions.append(clear, applyButton);

  pop.append(presets, fields, error, nav, grid, actions);

  function showError(text) {
    error.textContent = text;
    pop.classList.toggle("has-error", Boolean(text));
  }

  function drawGrid() {
    const date = toDate(focusDay);
    heading.textContent = `${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`;
    const head = el("thead");
    const row = el("tr");
    WEEKDAY_SHORT.forEach((label, i) => {
      const th = el("th", null, label);
      th.scope = "col";
      th.abbr = WEEKDAY_NAMES[i];
      row.appendChild(th);
    });
    head.appendChild(row);
    const body = el("tbody");
    const now = today();
    for (const week of monthWeeks(focusDay)) {
      const tr = el("tr");
      for (const day of week) {
        const td = el("td", "date-cell");
        if (day) {
          td.dataset.date = day;
          td.textContent = String(Number(day.slice(8)));
          td.tabIndex = day === focusDay ? 0 : -1;
          const inRange = draft.after && draft.before && day >= draft.after && day <= draft.before;
          const isEnd = day === draft.after || day === draft.before;
          td.setAttribute("aria-selected", isEnd || inRange ? "true" : "false");
          td.classList.toggle("is-end", isEnd);
          td.classList.toggle("is-in-range", Boolean(inRange) && !isEnd);
          if (day === now) {
            td.classList.add("is-today");
            td.setAttribute("aria-current", "date");
          }
        }
        tr.appendChild(td);
      }
      body.appendChild(tr);
    }
    grid.replaceChildren(head, body);
  }

  function focusGrid() {
    const cell = grid.querySelector(`[data-date="${focusDay}"]`);
    if (cell) cell.focus();
  }

  function setFields() {
    fromInput.value = draft.after;
    toInput.value = draft.before;
  }

  function sync() {
    const current = read();
    const full = rangeLabel(current.after, current.before);
    value.textContent = rangeShort(current.after, current.before);
    const isSet = full !== "Date";
    button.classList.toggle("is-set", isSet);
    if (isSet) {
      button.setAttribute("aria-label", `Date: ${full}`);
      button.title = full;
    } else {
      button.removeAttribute("aria-label");
      button.removeAttribute("title");
    }
  }

  function place() {
    const box = button.getBoundingClientRect();
    const width = pop.offsetWidth;
    const height = pop.offsetHeight;
    const left = Math.max(EDGE_PX, Math.min(box.left, window.innerWidth - width - EDGE_PX));
    const below = box.bottom + GAP_PX;
    const above = box.top - GAP_PX - height;
    const room = window.innerHeight - EDGE_PX;
    /* Below the button if it fits, else above it, else pinned so its bottom
       (Clear and Apply) stays on screen; the CSS caps its height at the window's
       and it scrolls inside (design review H1). */
    let top = below;
    if (below + height > room) top = above >= EDGE_PX ? above : Math.max(EDGE_PX, room - height);
    pop.style.left = `${Math.round(left)}px`;
    pop.style.top = `${Math.round(top)}px`;
  }

  const onOutside = (event) => { if (!root.contains(event.target)) close(false); };
  const onReflow = () => { if (!pop.hidden) place(); };

  function open() {
    if (!pop.hidden) return;
    /* The URL is outside input: a value that is not a calendar day is ignored
       here (the grid and its selectors need real days). */
    const current = read();
    draft = { after: isDay(current.after) ? current.after : "",
              before: isDay(current.before) ? current.before : "" };
    fresh = true;
    focusDay = draft.after || draft.before || today();
    setFields();
    showError("");
    drawGrid();
    for (const node of root.querySelectorAll(".date-popover")) node.hidden = false;
    button.setAttribute("aria-expanded", "true");
    place();
    presets.querySelector("button").focus();
    document.addEventListener("pointerdown", onOutside, true);
    window.addEventListener("resize", onReflow);
    document.addEventListener("scroll", onReflow, true);
  }

  function close(refocus = true) {
    if (pop.hidden) return;
    for (const node of root.querySelectorAll(".date-popover")) node.hidden = true;
    button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", onOutside, true);
    window.removeEventListener("resize", onReflow);
    document.removeEventListener("scroll", onReflow, true);
    if (refocus) button.focus();
  }

  function commit(range) {
    close();
    apply({ after: range.after, before: range.before });
    sync();
  }

  function readFields() {
    const checked = validateRange(fromInput.value, toInput.value);
    showError(checked.error);
    if (checked.ok) {
      /* Only a typed CHANGE continues the range; tabbing through untouched
         fields on the way to the grid leaves the next grid pick a fresh start. */
      if (checked.after !== draft.after || checked.before !== draft.before) fresh = false;
      draft = { after: checked.after, before: checked.before };
      if (draft.after || draft.before) focusDay = draft.after || draft.before;
      drawGrid();
    }
    return checked;
  }

  button.addEventListener("click", () => { if (pop.hidden) open(); else close(); });
  for (const input of [fromInput, toInput]) {
    input.addEventListener("blur", readFields);
    input.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      const checked = readFields();
      if (checked.ok) commit(checked);
    });
  }
  applyButton.addEventListener("click", () => {
    const checked = readFields();
    if (checked.ok) commit(checked);
  });
  clear.addEventListener("click", () => { commit({ after: "", before: "" }); });
  const step = (n) => { focusDay = addMonths(focusDay, n); drawGrid(); };
  prev.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  grid.addEventListener("click", (event) => {
    const cell = event.target.closest("[data-date]");
    if (!cell) return;
    choose(cell.dataset.date);
  });
  grid.addEventListener("keydown", (event) => {
    const cell = event.target.closest("[data-date]");
    if (!cell) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      choose(cell.dataset.date);
      return;
    }
    const moved = gridMove(cell.dataset.date, event.key);
    if (!moved) return;
    event.preventDefault();
    focusDay = moved;
    drawGrid();
    focusGrid();
  });
  pop.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    close();
  });
  root.addEventListener("focusout", (event) => {
    if (!pop.hidden && event.relatedTarget && !root.contains(event.relatedTarget)) close(false);
  });

  function choose(day) {
    draft = fresh ? { after: day, before: "" } : pick(draft, day);
    fresh = false;
    focusDay = day;
    setFields();
    showError("");
    drawGrid();
    focusGrid();
  }

  sync();
  return { button, sync, open, close };
}
