/* brain ui — the entry point.
 *
 * No framework, no bundler, no CDN. Plain ES modules, loaded directly, so the
 * wheel stays pure-Python and the app works fully offline. Nothing here is
 * fetched from the network.
 *
 * State lives in one plain object with a subscriber list (store.js); each
 * render function updates only its own subtree with targeted DOM operations. No
 * virtual DOM, no full re-render.
 *
 * URL is the source of truth for shareable state (q, filters, id): navigations
 * are pushed, keystroke-level typing is replaced (see store.js), and popstate
 * rebuilds from the URL rather than from a history stack of this app's own.
 * Ephemeral state — editor mode, tree expansion, theme — lives in
 * localStorage, never the URL.
 *
 * This file owns BOOT ORDER, and the order is load-bearing. See boot().
 */

import { api } from "/static/js/api.js";
import { $, toast } from "/static/js/dom.js";
import { hydrateIcons } from "/static/js/icons.js";
import { upgradeAll } from "/static/js/picker.js";
import {
  bumpCorpusRevision, cancelPendingUrlWrite, dispatch, hasUnsavedDraft, readUrl, restoreUrl,
  state, subscribe, syncUrl,
} from "/static/js/store.js";
/* The filter row (PR-N seam): drawn into #filter-row BEFORE upgradeAll(), so its
   selects are upgraded like the static markup they replaced. */
import { loadFacets, mountFilterRow, syncFilterControls } from "/static/js/filters.js";
/* The two side panes and their drawers (U2-12, U2-19). Order-free: it owns the
   pane toggles and the scrim, and its subscriber only closes a drawer. */
import { closeDrawer, showTab, wireShell } from "/static/js/shell.js";
import { wireNoteAnnounce } from "/static/js/note_announce.js";
/* What boot shows with no note in the URL (PR-N seam, U2-07 builds on it). */
import { homeNoteId, showLanding } from "/static/js/landing.js";
import {
  loadTree, onTreeKeydown, renderTree, wireIngestedToggle,
} from "/static/js/tree.js";
import { renderResults, runSearch, scheduleSearch, wirePager } from "/static/js/results.js";
import {
  confirmDiscardDraft, confirmIsOpen, openNote, renderInspector, replaceIsInFlight,
  REPLACE_IN_PROGRESS,
} from "/static/js/inspector.js";
import { retireNote, wireRefresh } from "/static/js/note_refresh.js";
import { wireKeys } from "/static/js/keys.js";
/* palette.js registers its OWN ⌘P listener and builds its own <dialog>, so this
   import plus the wirePalette() call in boot() is the whole integration — there
   is deliberately no keys.js edit and no markup in index.html to keep in sync. */
import { wirePalette } from "/static/js/palette.js";
/* The A9 watcher status line. Order-free like wirePalette(): it owns
   #watcher-status in the top bar, which no renderer touches, and subscribes to
   nothing. */
import { wireWatcherStatus } from "/static/js/watcher.js";
/* marginalia.js is NOT symmetric with palette.js, and the difference is the
   whole reason its call site is where it is. wirePalette() builds a <dialog> on
   document.body and subscribes to nothing, so it is order-free. wireMarginalia()
   subscribes to the store and draws INTO #inspector — see boot(). */
import { wireMarginalia } from "/static/js/marginalia.js";
/* graph_rail.js (the rail's Graph view card, PR-U) has the SAME wiring
   constraint as marginalia.js: it subscribes and draws into the rail, so it is
   wired after subscribe(renderInspector). See boot(). Nothing graph-related is a
   static import of main.js (tests/test_ui_tabs_static.py): the card's module and
   graph_model.js load beside boot, not in it, and the canvas and its vendored
   modules only when a note with a rail graph is shown. A failed load leaves the
   rail without the card, as a failed graph fetch does (§2.12: silent). */
const wireGraph = () => import("/static/js/graph_rail.js")
  .then((rail) => rail.wireGraph(), () => {});
/* related.js has the same wiring constraint as graph_rail.js: it subscribes and
   draws into #inspector, so it is wired after subscribe(renderInspector). See
   boot(). */
import { wireRelated } from "/static/js/related.js";
import { wireBacklinks } from "/static/js/backlinks.js";
import { wireThread } from "/static/js/thread.js";
/* The Ingest tab (RM-11). Order-free like wirePalette(): it owns #tab-ingest,
   which no renderer touches, and subscribes to nothing. It loads its config the
   first time the tab is shown, so boot makes no extra request. */
import { wirePrivateSearch } from "/static/js/private_search.js";
import { wireIngest } from "/static/js/ingest.js";
/* RM-18b: the Agent tab, mounted like the Ingest tab (order-free, owns #tab-agent). */
import { wireAsk } from "/static/js/ask.js";

/* U2-27: Create is disabled until the title has a non-space character, with the
   hint saying why, as the delete confirm gates its button. A disabled submit
   also means Enter in a field cannot submit the form. */
function syncNewNoteGate() {
  const empty = !$("new-title").value.trim();
  $("new-create").disabled = empty;
  $("new-title-hint").hidden = !empty;
}

function newNote() {
  const dialog = $("new-dialog");
  $("new-title").value = ""; $("new-folder").value = ""; $("new-tags").value = "";
  syncNewNoteGate();
  dialog.addEventListener("close", async () => {
    if (dialog.returnValue !== "ok") return;
    const title = $("new-title").value.trim();
    if (!title) return;
    try {
      const created = await api("/api/notes", {
        method: "POST",
        body: {
          title,
          folder: $("new-folder").value.trim(),
          tags: $("new-tags").value.split(",").map((t) => t.trim()).filter(Boolean),
        },
      });
      bumpCorpusRevision();
      await loadTree();
      openNote(created.id);
      toast("Created");
    } catch (error) { toast(error.message, "error"); }
  }, { once: true });
  /* `returnValue` is STICKY: after one Create it stayed "ok", so a later Escape
     (or the token notice's close()) created a note. Cleared here, as
     configureConfirm (inspector.js) clears its own. Pre-existing; PR #148. */
  dialog.returnValue = "";
  /* "+ New" lives in the tree, which is a drawer below 1600px: close it first,
     focus on its toggle, so the dialog's close returns focus to a live control
     and Escape has no drawer behind the dialog to fight over. */
  closeDrawer();
  dialog.showModal();
  $("new-title").focus();
}

/* The Graph tab (U2-02 §2.6) is a DYNAMIC import, made the first time the tab is
   shown: nothing graph-related or vendored is fetched at boot. Once imported,
   leaving the tab pauses its canvas. */
let graphTab = null;
const loadGraphTab = () => (graphTab ||= import("/static/js/graph_tab.js"));

/* Visited notes for the graph's Plain mode (GI:137-146,2085): every note opened is
   recorded from boot, not only once the graph module has loaded. Same rule as
   graph_model.visited(): newest first, at most 500 ids, never a title. Inline so
   that recording a visit fetches nothing graph-related. */
const VISITED_KEY = "brain-ui-graph-visited";
let lastVisited = null;
function recordVisited() {
  const id = state.selectedId;
  if (!id || id === lastVisited) return;
  lastVisited = id;
  try {
    const prior = JSON.parse(localStorage.getItem(VISITED_KEY) || "[]");
    const rest = Array.isArray(prior) ? prior.filter((x) => typeof x === "string" && x !== id) : [];
    localStorage.setItem(VISITED_KEY, JSON.stringify([id, ...rest].slice(0, 500)));
  } catch (e) { /* storage off or a corrupt value: the graph just shows nothing visited */ }
}

function wireTabs() {
  for (const tab of document.querySelectorAll(".tab")) {
    tab.addEventListener("click", () => {
      const previous = document.body.dataset.tab;
      for (const other of document.querySelectorAll(".tab")) {
        other.classList.toggle("is-active", other === tab);
        if (other === tab) other.setAttribute("aria-current", "page");
        else other.removeAttribute("aria-current");
      }
      for (const name of ["notes", "graph", "ingest", "agent"]) {
        $(`tab-${name}`).hidden = name !== tab.dataset.tab;
      }
      /* The pane toggles show only on the tab that has the panes (U2-19). */
      document.body.dataset.tab = tab.dataset.tab;
      showTab();
      if (tab.dataset.tab === "graph") {
        loadGraphTab().then((graph) => graph.showGraphTab(previous))
          .catch(() => toast("The graph could not be loaded.", "error"));
      } else if (previous === "graph" && graphTab) {
        graphTab.then((graph) => graph.hideGraphTab()).catch(() => {});
      }
    });
  }
}

/* Push the URL's shareable state into the controls. Extracted because boot()
   and onPopState() must agree: a Back that restored the note but left a stale
   query in the search box would show a URL, a result list and an input that
   disagree about what the user searched for. Two copies of this loop is how one
   of them silently loses a filter — the same reason filters.js declares FILTERS once. */
function seedControls() {
  $("q").value = state.q;
  syncFilterControls();
}

/* Back / Forward. The URL is the source of truth for shareable state, so the
   handler re-reads it and rebuilds from that rather than keeping a history
   stack of its own — one authority, and the browser already owns it.
   `openNote` calls syncUrl(), which finds the URL it would write is the one
   already showing and does nothing, so restoring a note cannot push a new
   entry and trap the user going backwards.

   UI-13: an unsaved draft is ASKED ABOUT FIRST, before readUrl() touches the
   state. The browser has already moved the URL, but `state` still describes
   what is on screen, so a Cancel restores the address bar with syncUrl(): the
   shown note's id differs from the URL's, which makes it a navigation, so it is
   pushed. That drops the Forward entries past this one, the price of the URL
   naming what is shown. An entry that keeps the same note (only a filter
   differs) leaves nothing, so it neither asks nor reopens the note.
   HELD (PR #149 rulings 2 and 4): while any confirm dialog is open (the
   discard prompt itself, Replace, Delete) or a "Replace on disk" is in flight,
   a Back or Forward does nothing but put the shown note's URL back with
   restoreUrl() (a push). It never touches or reuses the open dialog, which
   still works afterwards. The entry this handler moved to is captured first:
   a second Back while the prompt is open restores the URL, so a Discard puts
   the captured entry back (replaceState) before reading it.
   A pending keystroke URL write is dropped FIRST, held or not: fired during
   the prompt, it would overwrite the entry Back moved to (store.js,
   cancelPendingUrlWrite). */
async function onPopState() {
  cancelPendingUrlWrite();
  if (confirmIsOpen() || replaceIsInFlight()) { restoreUrl(); return; }
  const target = location.pathname + location.search;
  const stays = new URLSearchParams(location.search).get("id") === state.selectedId;
  const dirty = hasUnsavedDraft();
  if (dirty && !stays) {
    const discard = await confirmDiscardDraft();
    if (!discard) { syncUrl(); return; }
    if (location.pathname + location.search !== target) {
      history.replaceState(null, "", target);
    }
  }
  /* History describes Notes. Only leave another tab once the draft guards
     accept the move. The tab handler also pauses Graph and updates the panes. */
  if (document.body.dataset.tab !== "notes") {
    document.querySelector('.tab[data-tab="notes"]').click();
  }
  readUrl();
  seedControls();
  /* Clear first. The outgoing note must not sit on screen while the incoming
     one is fetched — that is the "Back appeared to do nothing" bug, and with a
     slow request it is a long, convincing one. This dispatch is what makes the
     openNote below skip its own prompt; the draft was asked about above. */
  if (!(stays && dirty)) {
    retireNote();
    dispatch({ note: null, draftBody: "", editing: false });
    if (state.selectedId) openNote(state.selectedId);
  }
  /* UNCONDITIONAL, and the missing `if (state.q)` was a real bug caught in
     review. runSearch() already clears the ledger and returns to `idle` when
     the query is empty (results.js, `runSearch`'s first line: an empty `state.q`
     dispatches `results: []` and returns), so calling it covers Back to a state
     with no query too. Guarding it here left the PREVIOUS result list on screen
     under an empty search box and an id-less URL — a ledger describing a search
     the address bar no longer says was made, which is worse than a stale note
     because nothing about it looks wrong. Clearing it here instead would put a
     second copy of results.js's emptying rule in this file. */
  runSearch();
}

/* The brand link (U2-01) goes home through the same draft-safety rules as Back
   (UI-13): held while a confirm dialog is open or a Replace is in flight, and
   an unsaved draft is asked about first; Cancel leaves everything as it was.
   Held during a Replace, the click says why, as opening a note does.
   Home is the same landing as boot, with the query and filters cleared.
   A different destination gets one history entry so Back returns to the note. A modified or middle click is left to
   the browser: it opens a new tab and this page loses nothing. */
async function goHome(event) {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
    return;
  }
  event.preventDefault();
  if (confirmIsOpen()) return;
  if (replaceIsInFlight()) { toast(REPLACE_IN_PROGRESS, "error"); return; }
  if (!(await confirmDiscardDraft())) return;
  document.querySelector('.tab[data-tab="notes"]').click();
  state.q = "";
  for (const key of Object.keys(state.filters)) state.filters[key] = "";
  state.folder = "";
  state.offset = 0;
  seedControls();
  /* Push the final target before landing replaces the current entry. Pushing
     an empty URL first would add a duplicate when already on the home note. */
  const home = homeNoteId();
  retireNote();
  dispatch({ selectedId: home, note: null, draftBody: "", editing: false });
  restoreUrl();
  showLanding(home);
  runSearch();
}

function wireControls() {
  $("q").addEventListener("input", (event) => {
    state.q = event.target.value; syncUrl(); scheduleSearch();
  });
  $("new-title").addEventListener("input", syncNewNoteGate);
  $("new-cancel").addEventListener("click", () => $("new-dialog").close("cancel"));
  /* One listener on the container, which survives every renderTree — the tree's
     children are replaced wholesale, the container never is. */
  $("tree").addEventListener("keydown", onTreeKeydown);
  $("new-note").addEventListener("click", newNote);
  document.querySelector(".brand").addEventListener("click", goHome);
  window.addEventListener("popstate", onPopState);
  $("theme-toggle").addEventListener("click", () => {
    const next = effectiveTheme() === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("brain-ui-theme", next); } catch (e) { /* ignore */ }
    syncThemeToggle();
  });
  /* With nothing stored the OS decides, live: keep the toggle naming the right action. */
  OS_DARK.addEventListener("change", syncThemeToggle);
}

/* U2-20. The theme that is SHOWING: the stored choice (`data-theme`, set by
   theme.js before first paint), else the OS scheme. Reading only the attribute
   made the first click under an OS dark scheme set dark over dark and do nothing. */
const OS_DARK = window.matchMedia("(prefers-color-scheme: dark)");

function effectiveTheme() {
  const set = document.documentElement.getAttribute("data-theme");
  if (set === "dark" || set === "light") return set;
  return OS_DARK.matches ? "dark" : "light";
}

/* The toggle names what a click does: its icon is the theme it switches TO
   (Lucide `sun` while dark shows, `moon` while light does) and its label says the
   action. Redrawn in place through icons.js, so the path data stays in one file. */
function syncThemeToggle() {
  const target = effectiveTheme() === "dark" ? "light" : "dark";
  const button = $("theme-toggle");
  button.setAttribute("aria-label", `Switch to ${target} theme`);
  const glyph = button.querySelector("svg[data-icon]");
  glyph.setAttribute("data-icon", target === "light" ? "sun" : "moon");
  hydrateIcons(button);
}

async function boot() {
  /* First, and order-free: fills index.html's static <svg data-icon> chrome,
     which no renderer rebuilds. */
  hydrateIcons();
  mountFilterRow();
  /* Also order-free, and before seedControls(): every `<select data-upgrade="picker">`
     in the markup (the three filters, the Ingest type, the Agent mode) is hidden
     and drawn as the designed picker (gate 3). The selects stay the value
     holders, so filters.js's listeners and seedControls() below are unchanged. */
  upgradeAll();
  syncThemeToggle();
  readUrl();
  /* wireIngestedToggle() is ORDER-FREE, unlike wireMarginalia() below, and the
     asymmetry is the point rather than an inconsistency: it INJECTS a control
     into the static .rail-head and subscribes to nothing, so no renderer wipes
     it. Its filtering and its counts already reach the app through renderTree —
     only the control was missing, which is why the feature was fully working
     and completely unreachable. No ordering pin is added for it: pinning an
     order that is not real is a change-detector, the shape the guard file
     exists to refuse. */
  /* wirePager() is ORDER-FREE for the same reason wireIngestedToggle() is: it
     attaches two listeners to STATIC elements in index.html and subscribes to
     nothing, so no renderer can wipe it. renderResults — which is what drives
     the control — is subscribed on the line below like every other renderer. */
  wireTabs(); wireKeys(); wireControls(); wirePalette(); wireIngestedToggle(); wirePager();
  wireShell();
  wireNoteAnnounce();
  /* wireMarginalia() IS LAST ON THIS LINE AND MAY NOT MOVE LEFT OF
     subscribe(renderInspector). store.js's dispatch() runs listeners in
     REGISTRATION order, and renderInspector opens with `host.textContent = ""`
     — so a marginalia subscriber registered first is drawn and then wiped on
     the same dispatch, every dispatch. The failure is SILENT: no error, no
     console warning, the page boots normally, the block simply never appears.
     The browser suite barely sees it, and the reason is STRUCTURAL rather than
     a matter of how many tests happen to be red: the marginalia's own T13 tests
     each call wireMarginalia() themselves from page.evaluate, so they mount the
     block regardless of whether boot() ever did, and the backlinks rail
     re-creates the element asynchronously outside the dispatch that wiped it.
     A pass/fail tally was cited here and is deliberately gone — it was counted
     against a version of that file which no longer exists, and a number nobody
     can reproduce reads as evidence while proving nothing. The claim above is
     checkable from the two sources instead. So the position is pinned by
     check_the_marginalia_is_wired_after_the_inspector, whose
     `marginalia-wired-after-the-inspector` entry relocates this call to the
     head of the line to prove the pin can fail. It is on the SAME line as the
     subscription it must follow so that the constraint is literal rather than
     separated from its reason by this comment. */
  subscribe(renderTree); subscribe(renderResults); subscribe(renderInspector); wireMarginalia();
  wireThread();
  wireRefresh();
  /* wireGraph() and wireRelated() must stay after subscribe(renderInspector),
     which wipes #inspector on every dispatch. Their order relative to
     wireMarginalia() and to each other NO LONGER decides where their blocks
     land: all three go in through placeInspectorBlock (dom.js), which holds
     the one order — marginalia, graph, related — whatever order the renderers
     run in or their fetches resolve in. Pinned behaviourally, for every
     arrival order, by tests/test_ui_browser_inspector_blocks.py. They sit on
     their own lines, after wireThread(), rather than on the subscribe line
     above, because the guard mutations in tests/test_ui_static_behaviour.py
     anchor on that line and on the line pair it forms with wireThread().
     renderThread decorates the body and appends nothing, so it is immaterial
     to the block order. */
  wireGraph();
  wireRelated();
  /* The "Linked from" card, split out of marginalia.js (U2-12). Placed by
     placeInspectorBlock like the three above, so its line is order-free. */
  wireBacklinks();
  subscribe(recordVisited);
  wireWatcherStatus();
  wireIngest();
  wireAsk();

  seedControls();

  try {
    const health = await api("/api/health");
    dispatch({ health });
    wirePrivateSearch(health);
    if (health.read_only) {
      $("mode-badge").hidden = false;
      /* Hide every write affordance, not just the inspector's. The middleware
         refuses the request either way, but offering a "+ New" that can only
         produce a 403 is a UI that lies about what it can do. */
      $("new-note").hidden = true;
    }
    for (const notice of health.notices || []) toast(notice);
  } catch (e) {
    wirePrivateSearch(null);
    toast("Cannot reach the brain server. Reload to retry.", "error");
  }

  await Promise.all([loadTree(), loadFacets()]);
  if (state.q) runSearch();
  if (state.selectedId) openNote(state.selectedId);
  else showLanding();
  dispatch({});
}

boot();
