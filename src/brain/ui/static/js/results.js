/* The ledger: the result list, the count line, and the debounced search.
 *
 * DESIGNED STATES (U2-16): loading is a three-row skeleton in the rows' own
 * shape, so nothing shifts when the rows land; no results names the query, shows
 * the active filters as removable chips and "Clear filters" (the "try fewer
 * filters" hint only when a filter is set); an error gives the reason and Retry.
 * The meta line is the count alone (U2-24): no phase timing ships to the browser.
 */

import { onPrivateSearchChange, privateSearchMode } from "/static/js/private_search.js";
import { api } from "/static/js/api.js";
import { $, el, syncTruncationTitles, watchTruncation } from "/static/js/dom.js";
import { dayTime } from "/static/js/dates.js";
import { icon, rowIconName, withIcon } from "/static/js/icons.js";
import { displayTitle } from "/static/display_name.js";
import { dispatch, state } from "/static/js/store.js";
import { openNote } from "/static/js/inspector.js";
import { activeChips } from "/static/js/filters.js";
import {
  ceilingNote, emptyLedgerMessage, fallbackNotice, resultCount, searchErrorText,
} from "/static/js/ledger_status.js";
import { pagerModel } from "/static/js/pager.js";

/* Row icons come from the ONE map in js/icons.js (spec gate 3): the emoji table
   this file and discovery.js each used to carry is gone. `rowIconName` gives a
   source its icon, a vault note its content type, and an unknown source the
   generic `file`. */

/* What an undated gutter shows. Defensive only: /api/search never serves a
   dateless row, because documents.ingested_at is NOT NULL so the coalesce
   always resolves. The reachable null is a graph-shaped SearchResult, which
   this route does not return. */
const NO_DATE = "—";

/* Rows in the loading skeleton (U2-16). */
const SKELETON_ROWS = 3;

function renderSkeleton(host) {
  for (let i = 0; i < SKELETON_ROWS; i += 1) {
    const item = el("li", "result-skeleton");
    item.setAttribute("aria-hidden", "true");
    item.append(el("span", "skeleton-bar skeleton-gutter"), el("span", "skeleton-bar skeleton-title"),
      el("span", "skeleton-bar skeleton-line"));
    host.appendChild(item);
  }
}

function renderError(host) {
  const item = el("li", "error-state");
  item.setAttribute("role", "alert");
  item.appendChild(el("p", "state-text", state.searchError || "Search failed."));
  const retry = withIcon(el("button", "ghost-btn state-retry"), "refresh-cw", "Retry");
  retry.type = "button";
  retry.addEventListener("click", () => { runSearch(); });
  item.appendChild(retry);
  host.appendChild(item);
}

/* No results: the query and why (U2-16). The filters that may be the cause,
   with "Clear filters", are the row's chips just above, so neither is drawn a
   second time here. */
function renderEmpty(host, meta) {
  const item = el("li", "empty-state");
  const filtered = activeChips(state.filters).length > 0;
  item.appendChild(el("p", "state-text",
    emptyLedgerMessage(meta, { filtered, query: state.q.trim() })));
  host.appendChild(item);
}

export function renderResults() {
  const host = $("results");
  host.textContent = "";
  renderFallbackNotice();

  /* THE PAGER IS LEFT ALONE WHILE LOADING, and that is not an oversight.
     Clicking Next dispatches `loading` before the request resolves; hiding or
     disabling the buttons on that render would destroy the focus of the very
     click that started it, on every page turn. The list below it is cleared
     either way, so a live pager over a "searching…" ledger is momentary. */
  host.setAttribute("aria-busy", state.searchStatus === "loading" ? "true" : "false");
  if (state.searchStatus === "loading") {
    $("meta").textContent = "Searching…";
    renderSkeleton(host);
    return;
  }
  if (state.searchStatus === "error") {
    $("meta").textContent = "";
    renderError(host);
    /* No payload means no page to be on. Offering Next beside an error would
       advertise navigation through results that were never returned. */
    renderPager(null);
    return;
  }
  if (state.searchStatus === "idle") {
    $("meta").textContent = "";
    renderPager(null);
    return;
  }

  const meta = state.meta || {};
  /* The count alone (U2-24): the route ships no timings, and a stub or an older
     server that still sends `timing_ms` is ignored. */
  /* No rows: the empty state says so, so no "0 notes" above it. With rows, the
     count is never below the rows shown (`total_documents` counts lexical
     matches only, so vector-only hits report 0). */
  const rows = state.results.length;
  const counted = { ...meta, total_documents: Math.max(meta.total_documents ?? 0, rows) };
  $("meta").textContent = rows === 0 ? "" : resultCount(counted, rows);

  if (state.results.length === 0) {
    /* WHICH empty page this is (#27). Both ranking legs cap their candidate
       pools independently of the caller's limit, so a page can be empty because
       the ranker stopped looking rather than because nothing matched — and the
       hardcoded sentence that used to live here told the second reader to go
       and broaden a query that was already over-matching. The server says which
       ending happened; `ledger_status.js` only picks the words. */
    renderEmpty(host, meta);
    return;
  }

  for (const result of state.results) {
    const item = document.createElement("li");
    const row = el("a", "result");
    row.href = `?id=${encodeURIComponent(result.id)}`;
    /* aria-current marks the open row for assistive tech; the class only makes
       it visible. Set on the selected row ONLY — there is deliberately no
       `removeAttribute` else-branch, because renderResults cleared the host
       above and this <a> was constructed one line ago, so removal would be a
       no-op on an element that never had the attribute. (An earlier version had
       one, justified by a comparison to wireTabs() that does not hold:
       wireTabs iterates PERSISTENT tab buttons, where clearing the previous
       tab's attribute is genuinely load-bearing.) */
    if (result.id === state.selectedId) {
      row.classList.add("is-selected");
      row.setAttribute("aria-current", "true");
    }
    /* No id tooltip (U2-17): the date in the gutter tells the reader which of
       four similarly-titled notes this is, and the id stays reachable through
       Copy path and the URL. The row's `title` is the full title, set by
       syncTruncationTitles below only when the one-line title is cut. */

    const gutter = el("div", "gutter");
    /* ADDITIVE — the icon goes beside the word, never instead of it. An
       icon-only gutter reads as decoration to anyone who does not know the
       vocabulary, and reads as nothing at all to a screen reader, which is why
       the icon is aria-hidden: "microphone" announced next to the word "krisp"
       is duplication, not information. */
    const source = el("div", "source-cell");
    source.appendChild(icon(rowIconName(result), { className: "source-icon" }));
    /* A null source kind is the vault tier: its word is "vault", never a dash
       (the search payload carries no vault_path to ask). */
    source.appendChild(el("span", null, result.source_kind || "vault"));
    gutter.appendChild(source);
    /* One line, the app's one format (U2-04): `<time>` via formatDay, never a
       raw timestamp. */
    const when = el("div");
    when.appendChild(dayTime(result.date) || document.createTextNode(NO_DATE));
    gutter.appendChild(when);
    row.appendChild(gutter);

    const main = el("div", "result-main");
    if (result.sensitivity === "confidential") {
      main.appendChild(el("span", "confidential-badge", "Confidential"));
    }
    main.appendChild(el("div", "result-title", displayTitle(result.title, result.vault_path)));
    main.appendChild(el("div", "result-snippet",
      result.withheld ? "— snippet withheld (confidential) —" : (result.snippet || "")));
    if (result.tags && result.tags.length) {
      const chips = el("div", "chips");
      for (const tag of result.tags.slice(0, 4)) chips.appendChild(el("span", "chip", tag));
      main.appendChild(chips);
    }
    row.appendChild(main);

    row.addEventListener("click", (event) => {
      if (event.metaKey || event.ctrlKey || event.button !== 0) return;
      event.preventDefault();
      openNote(result.id);
    });
    item.appendChild(row);
    host.appendChild(item);
  }

  /* The ceiling is also reachable on a PARTIALLY filled last page — 87 ranked,
     a page starting at 75, twelve rows and no more to come. That page is not
     empty, so the branch above never sees it, and without this line it would
     read as an ordinary end of list. Empty string when there is nothing to
     say, so an ordinary result set gains no row. */
  syncTruncationTitles(host, ".result", ".result-title");
  watchTruncation(host, ".result", ".result-title");

  const note = ceilingNote(meta);
  if (note) host.appendChild(el("li", "ledger-note", note));

  renderPager(meta);
}


/* The text-only notice (RM-03). Shown only beside the results of a READY
   answer whose `fallback` is set; every other render (loading, error, idle, a
   normal answer) hides AND empties it, so a notice can never outlive the
   search it describes. Since U2-24 the server sends a code, never its own text
   (which named exception classes): `fallbackNotice` words it plainly. */
function renderFallbackNotice() {
  const notice = $("search-fallback");
  const meta = state.meta || {};
  const shown = state.searchStatus === "ready" && meta.fallback != null;
  notice.textContent = shown ? fallbackNotice(meta.fallback_code) : "";
  notice.hidden = !shown;
}


/* ------------------------------------------------------------- paging --- */

/* The control's STATE only — `js/pager.js` makes every decision and
   `static/index.html` owns the elements. Nothing here is created or destroyed,
   which is what lets focus survive a page turn (see the markup's comment). */
function renderPager(meta) {
  const model = pagerModel(meta);
  const prev = $("pager-prev");
  const next = $("pager-next");
  const focused = document.activeElement;

  $("pager").hidden = !model.visible;
  prev.disabled = !model.canPrev;
  next.disabled = !model.canNext;
  /* The range and the reason, in that order, with the separator dropped when
     either is absent — `join` over a filtered pair rather than a template with
     a dangling "·" on the first page. */
  $("pager-status").textContent =
    [model.rangeLabel, model.boundary].filter(Boolean).join(" · ");

  /* A disabled button is not focusable, so paging to the last page would take
     the keyboard user's focus with it and drop them at <body> — the top of the
     document, several tab stops from where they were working. Hand focus to
     the sibling that is still live; when neither is, the pager is hidden
     anyway and there is nothing here to hold it. */
  if (focused === prev && prev.disabled && !next.disabled) next.focus();
  if (focused === next && next.disabled && !prev.disabled) prev.focus();
}

/* Wired once, from boot(). The elements are static, so unlike the result rows
   these listeners are attached a single time and survive every render. */
export function wirePager() {
  onPrivateSearchChange((initial) => {
    // Boot schedules the initial URL search after loading the tree.
    if (!initial || state.searchStatus !== "idle") runSearch({ resetScope: true });
  });
  $("pager-prev").addEventListener("click", () => goToPage(pagerModel(state.meta).prevOffset));
  $("pager-next").addEventListener("click", () => goToPage(pagerModel(state.meta).nextOffset));
}

/* The ONLY thing that moves the ledger off page one. The model is recomputed
   from `state.meta` at CLICK time rather than closed over at render time, so a
   handler can never act on the page before last. */
function goToPage(offset) {
  state.offset = offset;
  runSearch();
}

let searchTimer = null;
let inFlight = null;

export function scheduleSearch() {
  if (inFlight) inFlight.abort();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(runSearch, 180);
}

/* The query+filters of the last search that was actually issued. Used ONLY to
   decide whether `state.offset` still refers to the ranking it was chosen in;
   see runSearch. */
let lastSearchKey = null;

export async function runSearch({ resetScope = false } = {}) {
  clearTimeout(searchTimer);
  if (inFlight) inFlight.abort();
  if (resetScope) {
    // Clear counts, page range, scoped tag facets and snippets synchronously.
    state.offset = 0;
    dispatch({ results: [], meta: null, sessionId: null, searchStatus: "idle" });
  }
  if (!state.q.trim()) {
    state.offset = 0;
    dispatch({ results: [], meta: null, searchStatus: "idle" });
    return;
  }

  // A query typed during boot is replayed after the health check in main.js.
  const scope = privateSearchMode();
  if (scope === undefined) return;

  /* Every in-flight request is cancelled by the next keystroke, so a slow
     query can never overwrite a newer result. With a multi-second embed on a
     real corpus this is load-bearing, not a nicety. */
  inFlight = new AbortController();
  const { signal } = inFlight;

  const params = new URLSearchParams({ q: state.q });
  for (const [key, value] of Object.entries(state.filters)) if (value) params.set(key, value);

  /* PAGE ONE WHENEVER THE SEARCH ITSELF CHANGED — derived from what actually
     changed, never announced by the caller. An offset is a position inside one
     ranking; carry it into a different query and the reader lands on page 4 of
     something they have not seen page 1 of, or on an empty page for a query
     with three matches.

     The alternative was `state.offset = 0` in the query handler and in each
     filter handler in main.js. That is the hand-maintained roster again: the
     next control that narrows a search is added by someone who has not read
     this comment, and it silently keeps the stale offset. store.js makes the
     same argument for deriving `isNavigation` from the URL diff rather than
     from a flag passed by the caller.

     Compared BEFORE the offset is appended, so paging — which changes nothing
     but the offset — leaves the key equal and the offset intact. */
  if (scope !== null) params.set("include_confidential", scope);
  const searchKey = params.toString();
  if (searchKey !== lastSearchKey) {
    state.offset = 0;
    lastSearchKey = searchKey;
  }
  /* Omitted at zero rather than sent as `offset=0`. `_parse_offset` reads an
     absent offset as `DEFAULT_OFFSET`, so the two are identical to the server,
     and keeping a first-page request byte-identical to the one the ledger sent
     before paging existed means this change cannot perturb a cache, a log line
     or a telemetry row for any search that never pages. */
  if (state.offset > 0) params.set("offset", String(state.offset));

  dispatch({ searchStatus: "loading" });
  try {
    const payload = await api(`/api/search?${params}`, { signal, cache: "no-store" });
    if (signal.aborted) return;
    // Fail closed if a server sends private rows despite the narrower request.
    if (scope === "0" && payload.results.some((row) => row.sensitivity === "confidential")) {
      throw new Error("Search unavailable.");
    }
    dispatch({
      results: payload.results, meta: payload, searchStatus: "ready",
      // Hiding reruns the previous private query. Neither scope logs opens.
      sessionId: scope === null ? payload.session_id : null,
    });
  } catch (error) {
    if (signal.aborted || error.name === "AbortError") return;
    state.searchError = searchErrorText(error);
    dispatch({ searchStatus: "error" });
  }
}
