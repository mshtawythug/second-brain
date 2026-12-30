/* The layout shell's two side panes (U2-12, U2-19): the vault tree on the left
 * and the note's rail (`#note-aside`) on the right.
 *
 * EACH PANE IS A COLUMN OR A DRAWER, by width (spec §0.3 gate 1): the tree is a
 * column at >=1600px and a drawer below; the rail is a column at >=1280px and a
 * drawer below. The two toggles (the menu button / ⌘B and the panel button / ⌘\) mean "hide or
 * show the column" where it is one — a preference persisted in localStorage
 * (`brain-ui-tree`, `brain-ui-aside`: "shown" | "hidden", UI state only, no note
 * data) — and "open or close the drawer" where it is one, which is transient: a
 * drawer never reopens itself on reload.
 *
 * ONE DRAWER BEHAVIOUR FOR BOTH (U2-19). At most one drawer is open. A closed
 * drawer is `inert`, so it is out of the tab order AND the accessibility tree
 * while it sits off-screen; opening moves focus into it; Escape, the scrim, or
 * choosing a note closes it, and Escape and the scrim return focus to its
 * toggle. Toggles carry `aria-expanded` (and the rail's also `aria-pressed`,
 * U2-12) following what is showing.
 *
 * The CSS reads three body attributes this module writes: `data-tree` and
 * `data-aside` (the column preferences, applied only inside the column-width
 * media queries) and `data-drawer` ("tree" | "aside" | absent).
 */

import { $ } from "/static/js/dom.js";
import { state, subscribe } from "/static/js/store.js";

const TREE_COLUMN = window.matchMedia("(min-width: 1600px)");
const ASIDE_COLUMN = window.matchMedia("(min-width: 1280px)");

const PANES = {
  tree: { pane: "vault-rail", toggle: "rail-toggle", key: "brain-ui-tree", column: TREE_COLUMN },
  aside: { pane: "note-aside", toggle: "aside-toggle", key: "brain-ui-aside", column: ASIDE_COLUMN },
};

const shown = { tree: readPref("tree"), aside: readPref("aside") };
let drawer = null;
let lastSelected;
let wired = false;

function readPref(name) {
  try { return localStorage.getItem(PANES[name].key) !== "hidden"; }
  catch (e) { return true; }
}

function writePref(name) {
  try { localStorage.setItem(PANES[name].key, shown[name] ? "shown" : "hidden"); }
  catch (e) { /* private mode: the preference lasts this page only */ }
}

export function isDrawer(name) {
  return !PANES[name].column.matches;
}

/* Is the pane showing: its column (by preference) or its open drawer. */
export function isShowing(name) {
  return isDrawer(name) ? drawer === name : shown[name];
}

function apply() {
  const body = document.body;
  /* The rail has nothing to show without a note (layout.css drops its column). */
  body.dataset.note = state.selectedId ? "open" : "none";
  body.dataset.tree = shown.tree ? "shown" : "hidden";
  body.dataset.aside = shown.aside ? "shown" : "hidden";
  /* Off the Notes tab the toggles keep their slot (components.css hides them
     with visibility, so the tabs beside them do not move) and are inert. */
  const onNotes = body.dataset.tab === "notes";
  if (drawer) body.dataset.drawer = drawer;
  else delete body.dataset.drawer;
  for (const name of Object.keys(PANES)) {
    const pane = $(PANES[name].pane);
    const toggle = $(PANES[name].toggle);
    const asDrawer = isDrawer(name);
    if (pane) {
      pane.classList.toggle("is-open", asDrawer && drawer === name);
      pane.inert = asDrawer && drawer !== name;
    }
    if (toggle) {
      const on = String(isShowing(name));
      toggle.inert = !onNotes;
      toggle.setAttribute("aria-expanded", on);
      if (name === "aside") applyAsideToggle(toggle, on);
    }
  }
  const scrim = $("scrim");
  if (scrim) scrim.hidden = drawer === null;
}

/* The rail's toggle without a note is disabled, and a disabled button is not
   "pressed": aria-pressed comes off rather than announcing a state it cannot
   change. If it held focus, focus moves to the search box first; a button
   disabled under the caret would drop it to <body>. */
function applyAsideToggle(toggle, on) {
  const disabled = !state.selectedId;
  if (disabled && document.activeElement === toggle) $("q")?.focus();
  toggle.disabled = disabled;
  if (disabled) toggle.removeAttribute("aria-pressed");
  else toggle.setAttribute("aria-pressed", on);
}

/* Focus goes to the drawer itself, not its first control: Tab then starts at
   the top of the panel, and nothing inside is "in hand" just for opening it (a
   focused graph node would show its label). */
function focusInto(name) {
  const pane = $(PANES[name].pane);
  if (!pane) return;
  pane.tabIndex = -1;
  pane.focus({ preventScroll: true });
}

function openDrawer(name) {
  drawer = name;
  apply();
  focusInto(name);
}

/* Closes the open drawer, if any. `returnFocus`: back to its toggle (Escape,
   the scrim, the toggle itself). True when a drawer was open. */
export function closeDrawer({ returnFocus = true } = {}) {
  if (!drawer) return false;
  const name = drawer;
  const pane = $(PANES[name].pane);
  const focusWasInside = pane && pane.contains(document.activeElement);
  drawer = null;
  apply();
  if (returnFocus) $(PANES[name].toggle)?.focus();
  else if (focusWasInside) focusNote();
  return true;
}

/* After a note is chosen inside a drawer, focus follows it to the note. */
function focusNote() {
  const note = $("inspector");
  if (!note) return;
  note.tabIndex = -1;
  note.focus({ preventScroll: true });
}

function toggle(name) {
  if (isDrawer(name)) {
    if (drawer === name) closeDrawer();
    else openDrawer(name);
    return;
  }
  shown[name] = !shown[name];
  writePref(name);
  apply();
}

/* ⌘B and the menu button: the vault tree. */
export function toggleTree() { toggle("tree"); }
/* ⌘\ and the panel button: the note's rail. */
/* No note, no rail: ⌘\ does nothing, as the disabled button does. */
export function toggleAside() { if (state.selectedId) toggle("aside"); }

/* A drawer is only a drawer below its breakpoint: crossing into column width
   closes it (its column then shows by preference). */
function onWidthChange() {
  if (drawer && !isDrawer(drawer)) drawer = null;
  // Move focus before a collapsed drawer becomes inert on a narrower window.
  for (const [name, { pane, toggle }] of Object.entries(PANES)) {
    if (!isShowing(name) && $(pane)?.contains(document.activeElement)) {
      $(toggle)?.focus({ preventScroll: true });
    }
  }
  apply();
}

/* Choosing a note closes the drawer it was chosen from (U2-19). */
function onStateChange() {
  if (state.selectedId !== lastSelected) {
    lastSelected = state.selectedId;
    if (!closeDrawer({ returnFocus: false })) apply();
  }
}

/* THE TOP BAR'S REAL HEIGHT (U2-21). The bar has a minimum (--topbar-min) but
   no fixed height: at 320px a read-only badge or a watcher line can wrap a row.
   Its measured height is written to --topbar-h, which the shell, the panes and
   the drawers subtract, so a taller bar pushes them down instead of painting
   over them. CSSOM, not a style attribute: the CSP allows it. */
function trackTopbar() {
  const bar = document.querySelector(".topbar");
  if (!bar || typeof ResizeObserver === "undefined") return;
  const root = document.documentElement;
  const write = () => root.style.setProperty("--topbar-h", `${bar.offsetHeight}px`);
  new ResizeObserver(write).observe(bar);
  write();
}

/* A tab change (js/main.js): close any drawer, and re-apply so the toggles'
   inert state follows the tab. */
export function showTab() {
  if (!closeDrawer({ returnFocus: false })) apply();
}

export function wireShell() {
  if (wired) return;
  wired = true;
  lastSelected = state.selectedId;
  $("rail-toggle")?.addEventListener("click", toggleTree);
  $("aside-toggle")?.addEventListener("click", toggleAside);
  $("scrim")?.addEventListener("click", () => closeDrawer());
  TREE_COLUMN.addEventListener("change", onWidthChange);
  ASIDE_COLUMN.addEventListener("change", onWidthChange);
  subscribe(onStateChange);
  trackTopbar();
  apply();
}
