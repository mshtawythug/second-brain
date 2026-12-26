/* The ledger's idle state: what you captured recently, and what you tag.
 *
 * U2-16 COMPOSITION, top to bottom under the search head: "Recent" (the pinned
 * newest daily brief, then at most 12 rows: type icon, display title, one-line
 * date), then "Top tags" (the 15 most used, two weights, each with its count)
 * and "All tags…", which opens the Tag picker. A tag opens the tag view (U2-31:
 * an `h2` naming the tag and its count, and a full-size back button). With
 * `state.folder` set the column is the folder view instead (js/folder_view.js).
 * Every state is designed: a skeleton while loading, one sentence and the
 * "+ New" / Ingest actions for an empty corpus, the reason and Retry on error.
 *
 * NEW DESIGN, not a port. The wiki had a home page; `brain ui` has a ledger
 * that is BLANK until you type — `renderResults` returns early on
 * `searchStatus === "idle"` after clearing the host, so the widest column of
 * the app shows nothing at all to a reader who has not yet asked a question.
 * These two surfaces are that column's answer to "what do I have?".
 *
 * WHY THE LEDGER AND NOT THE RAIL. The left rail is the vault TREE, with a
 * roving tabindex and its own keyboard model; a tag list bolted underneath it
 * would either join that model or sit beside it as a second, differently-driven
 * widget. More decisively: a tag's COUNT and the documents that count refers to
 * have to be readable together, because they do not always agree (see
 * `tagScopeNote`). Putting the index in the ledger keeps the number and its
 * click-through in one column, which is the only place a reader can notice the
 * difference — and noticing it is the point.
 *
 * WIRED FROM index.html, NOT FROM main.js's boot(). `js/main.js` is owned by
 * another task for the whole of this phase, so this module is loaded by its own
 * <script type="module"> and mounts itself at evaluation time. `wireDiscovery`
 * is exported and IDEMPOTENT for the same reason `wirePalette` is: the browser
 * suite calls it directly, and a second call must be a no-op rather than a
 * second subscriber drawing a second copy.
 *
 * ES modules are keyed by URL, so the `store.js` this imports is the SAME
 * module instance main.js imports — one `state`, one listener list, two entry
 * points. Registration ORDER does not matter here the way it does for the
 * marginalia: this draws into `#discovery`, which `renderInspector` never
 * touches.
 *
 * NO CLIENT-SIDE DRAFT FILTER, DELIBERATELY. The route payload is
 * `{id, title, vault_path, source_kind, date}` — it carries no `draft` flag, so
 * a client-side draft guard is not merely redundant, it is unimplementable.
 * Drafts and the People-Hub namespace are excluded by `_DISCOVERABLE` in
 * ui/queries.py and asserted against the real route payload by
 * `test_recent_hides_drafts_and_the_people_hub` and
 * `test_tag_page_hides_drafts_and_the_people_hub`. A filter here would be inert
 * code that reads as load-bearing — the defect this codebase keeps deleting.
 */

import { api } from "/static/js/api.js";
import { $, el, syncTruncationTitles, watchTruncation } from "/static/js/dom.js";
import { dayTime, formatDay } from "/static/js/dates.js";
import { openTagPicker } from "/static/js/filters.js";
import { renderFolderView } from "/static/js/folder_view.js";
import { icon, rowIconName, withIcon } from "/static/js/icons.js";
import { displayTitle } from "/static/display_name.js";
import { runSearch } from "/static/js/results.js";
import { dispatch, state, subscribe, syncUrl } from "/static/js/store.js";
import { openNote } from "/static/js/inspector.js";

/* Row icons come from the one map in js/icons.js (spec gate 3), shared with the
   ledger: `rowIconName` gives a vault note (null `source_kind`) its content type
   or the vault sprout, and any other row its source. */

/* How many tags the idle column shows (U2-16), and the share drawn heavier. */
export const TOP_TAGS = 15;
const HEAVY_SHARE = 1 / 3;
/* Skeleton rows while the rail loads. */
const SKELETON_ROWS = 3;
const SKELETON_TAGS = 6;
/* The folder "All briefs" opens (U2-14): the brief writer's `daily/YYYY/…`. */
export const BRIEF_FOLDER = "daily";

let wired = false;
let recent = null;
let brief = null;
let tagIndex = null;
let tagView = null;
let loadError = null;
/* The tag whose load failed: Retry re-opens it rather than redrawing an empty
   view of it. */
let retryTag = null;
/* The selector of the control that opened the folder view, focused again when
   the view's Back closes it. */
let folderReturn = null;

/* The count a tag carries in the index, or null when the index has not loaded.
   Looked up rather than threaded through the click handler so the tag view can
   state both numbers even when it is reached before the index finishes. */
function indexedCountFor(tag) {
  if (!tagIndex) return null;
  const bucket = tagIndex.find((entry) => entry.value === tag);
  return bucket ? bucket.count : null;
}

/* THE HONEST LINE. `/api/tags` serves `browseable_tag_counts`, scoped to the
   same `_DISCOVERABLE` predicates as the tag page, so the count and its
   click-through describe the same corpus; what remains is the server's page
   limit (`routes_discovery.TAG_PAGE_LIMIT`). The payload does not carry the cap,
   so the line states both numbers rather than guessing a cause. */
function tagScopeNote(tag, shown) {
  const indexed = indexedCountFor(tag);
  if (indexed == null || shown >= indexed) return null;
  return `${indexed} tagged · ${shown} shown on this page.`;
}

/* One browse row. `options.label` replaces the title (the pinned brief row);
   `options.draft` badges a draft (the folder view); `options.date: false` drops
   the gutter date (the pinned brief, whose label already names the day). */
export function documentRow(doc, options = {}) {
  const item = document.createElement("li");
  const row = el("a", "disc-row");
  /* Same href shape as the ledger's result rows, so a middle-click or
     Cmd-click opens a real, shareable URL instead of being swallowed. */
  row.href = `?id=${encodeURIComponent(doc.id)}`;
  /* No id tooltip (U2-17): the row's `title` is the full display title, set by
     syncTruncationTitles only when the one-line title is cut. aria-hidden icon
     (icons.js's default): the title beside it is the row's name. */
  row.appendChild(icon(options.icon || rowIconName(doc), { className: "disc-icon" }));

  const main = el("div", "disc-main");
  const title = el("div", "disc-title", options.label || displayTitle(doc.title, doc.vault_path));
  main.appendChild(title);
  row.appendChild(main);
  /* One line, the app's one format (U2-04), in the mono gutter: never raw. */
  const meta = el("div", "disc-meta");
  if (options.draft) meta.appendChild(el("span", "badge disc-draft", "draft"));
  if (options.date !== false) meta.appendChild(dayTime(doc.date) || document.createTextNode("—"));
  row.appendChild(meta);

  row.addEventListener("click", (event) => {
    if (event.metaKey || event.ctrlKey || event.button !== 0) return;
    event.preventDefault();
    openNote(doc.id);
  });
  item.appendChild(row);
  return item;
}

/* A loading skeleton in the rows' own shape, so nothing shifts when they land. */
export function skeletonList(rows = SKELETON_ROWS) {
  const list = el("ol", "disc-list disc-skeleton");
  list.setAttribute("aria-hidden", "true");
  for (let i = 0; i < rows; i += 1) {
    /* The title bar sits in a line box of the real title's type, so a skeleton
       row is as tall as the row that replaces it (design review L2). */
    const text = el("span", "disc-title skeleton-text");
    text.appendChild(el("span", "skeleton-bar skeleton-title"));
    const item = el("li", "disc-skeleton-row");
    item.append(el("span", "skeleton-bar skeleton-icon"), text,
      el("span", "skeleton-bar skeleton-date"));
    list.appendChild(item);
  }
  return list;
}

/* Placeholder chips in the tags' own box, while the tag index loads. */
function skeletonTags(count = SKELETON_TAGS) {
  const list = el("ul", "disc-tags disc-skeleton");
  list.setAttribute("aria-hidden", "true");
  for (let i = 0; i < count; i += 1) {
    const item = document.createElement("li");
    item.appendChild(el("span", "disc-tag-skeleton"));
    list.appendChild(item);
  }
  return list;
}

/* Open a folder in the ledger (U2-14 "All briefs"; the folder view). `from` is
   the selector of the opening control, focused again when the view closes. */
export function openFolder(path, { from = null } = {}) {
  state.folder = path;
  tagView = null;
  folderReturn = path ? from : folderReturn;
  syncUrl();
  render();
}

/* A folder link in a note (`?folder=…`, js/links.js) opens the folder view
   even while a search is showing (L6 ruling): the query is cleared, so the
   ledger goes back to idle and shows the folder. The filters stay; the folder
   view does not read them. runSearch() with an empty query is what returns the
   ledger to idle (results.js), so there is no second copy of that rule here. */
export function openFolderFromLink(path) {
  if (state.q) {
    state.q = "";
    const box = $("q");
    if (box) box.value = "";
  }
  state.offset = 0;
  tagView = null;
  folderReturn = null;
  /* On a phone (≤780px) the note page hides the list. Show the list first, as
     the note's Back does (inspector.js returnToList), so the folder view lands
     visible and its back button can take focus; a no-op where both columns
     show. */
  document.body.dataset.view = "list";
  dispatch({ folder: path });
  syncUrl();
  runSearch();
}

function closeFolder() {
  const target = folderReturn;
  folderReturn = null;
  openFolder("");
  const host = $("discovery");
  const node = target && host ? host.querySelector(target) : null;
  if (node) node.focus({ preventScroll: true });
}

function sectionHead(text, id) {
  const head = el("h2", "disc-head", text);
  head.id = id;
  return head;
}

function renderRecent(host) {
  const section = el("section", "disc-panel");
  section.setAttribute("aria-labelledby", "disc-recent-head");
  section.appendChild(sectionHead("Recent", "disc-recent-head"));
  if (!recent) {
    section.appendChild(skeletonList());
  } else if (recent.length === 0 && !brief) {
    section.appendChild(emptyCorpus());
  } else {
    const list = el("ol", "disc-list");
    if (brief) {
      const label = `Daily brief · ${formatDay(brief.date) || "latest"}`;
      const pinned = documentRow(brief, { label, icon: "calendar-days", date: false });
      pinned.classList.add("disc-pinned");
      list.appendChild(pinned);
    }
    for (const doc of recent) list.appendChild(documentRow(doc));
    section.appendChild(list);
    if (brief) {
      const all = el("button", "disc-link disc-all-briefs", "All briefs");
      all.type = "button";
      all.addEventListener("click", () => openFolder(BRIEF_FOLDER, { from: ".disc-all-briefs" }));
      section.appendChild(all);
    }
  }
  host.appendChild(section);
}

/* An empty corpus: one sentence and the two ways to fill it (U2-16). */
function emptyCorpus() {
  const wrap = el("div", "disc-empty-state");
  wrap.appendChild(el("p", "disc-empty", "Nothing captured yet. Write a note or ingest a file."));
  const actions = el("div", "disc-actions");
  const write = withIcon(el("button", "ghost-btn disc-action"), "plus", "New note");
  write.type = "button";
  write.addEventListener("click", () => { $("new-note").click(); });
  const ingest = withIcon(el("button", "ghost-btn disc-action"), "upload", "Ingest");
  ingest.type = "button";
  ingest.addEventListener("click", () => {
    document.querySelector('.tab[data-tab="ingest"]').click();
  });
  actions.append(write, ingest);
  wrap.appendChild(actions);
  return wrap;
}

/* The most used tags, highest first (ties by name), at most `limit`. */
export function topTags(buckets, limit = TOP_TAGS) {
  return buckets.slice().sort((a, b) => (b.count - a.count) || a.value.localeCompare(b.value))
    .slice(0, limit);
}

function renderTopTags(host) {
  const section = el("section", "disc-panel");
  section.setAttribute("aria-labelledby", "disc-tags-head");
  section.appendChild(sectionHead("Top tags", "disc-tags-head"));
  if (!tagIndex) {
    section.appendChild(skeletonTags());
    host.appendChild(section);
    return;
  }
  if (tagIndex.length === 0) {
    section.appendChild(el("p", "disc-empty", "No tags yet."));
    host.appendChild(section);
    return;
  }
  const top = topTags(tagIndex);
  const heavy = Math.ceil(top.length * HEAVY_SHARE);
  const list = el("ul", "disc-tags");
  top.forEach((bucket, index) => {
    const item = document.createElement("li");
    const button = el("button", "disc-tag");
    if (index < heavy) button.classList.add("is-heavy");
    button.type = "button";
    button.dataset.tag = bucket.value;
    button.append(el("span", "disc-tag-name", bucket.value),
      el("span", "disc-tag-count", String(bucket.count)));
    button.addEventListener("click", () => { openTag(bucket.value); });
    item.appendChild(button);
    list.appendChild(item);
  });
  section.appendChild(list);
  const all = el("button", "disc-link disc-all-tags", "All tags…");
  all.type = "button";
  all.setAttribute("aria-haspopup", "listbox");
  all.addEventListener("click", () => { openTagPicker(); });
  section.appendChild(all);
  host.appendChild(section);
}

/* The tag view (U2-31): a real view with a heading, not a filter chip. */
function renderTagView(host, focusBack) {
  const section = el("section", "disc-panel disc-tag-view");
  section.setAttribute("aria-labelledby", "disc-tag-view-head");
  const back = withIcon(el("button", "disc-back"), "arrow-left", "All tags");
  back.type = "button";
  back.addEventListener("click", () => { tagView = null; render(); });
  section.appendChild(back);
  const heading = el("h2", "view-head");
  heading.id = "disc-tag-view-head";
  const count = tagView.documents.length;
  heading.append(icon("tag", { className: "view-head-icon" }),
    el("span", "view-head-name", tagView.tag),
    el("span", "view-head-count", `${count} ${count === 1 ? "note" : "notes"}`));
  section.appendChild(heading);

  /* A tag the server does not know (404 `tag_not_found`, UI-08) gets no
     reconciliation line: the index's count is stale. */
  const note = tagView.missing ? null : tagScopeNote(tagView.tag, count);
  if (note) section.appendChild(el("p", "disc-note", note));

  if (count === 0) {
    section.appendChild(el("p", "disc-empty", "No notes carry this tag."));
  } else {
    const list = el("ol", "disc-list");
    for (const doc of tagView.documents) list.appendChild(documentRow(doc));
    section.appendChild(list);
  }
  host.appendChild(section);
  if (focusBack) back.focus({ preventScroll: true });
}

function renderLoadError(host) {
  const wrap = el("div", "disc-error");
  wrap.setAttribute("role", "alert");
  wrap.appendChild(el("p", "disc-empty", loadError));
  const retry = withIcon(el("button", "ghost-btn state-retry"), "refresh-cw", "Retry");
  retry.type = "button";
  retry.addEventListener("click", () => {
    loadError = null;
    if (retryTag) {
      const tag = retryTag;
      retryTag = null;
      openTag(tag);
      return;
    }
    recent = null; tagIndex = null;
    render();
    load();
  });
  wrap.appendChild(retry);
  host.appendChild(wrap);
}

let shownTagView = null;
let shownFolder = "";

export function render() {
  const host = $("discovery");
  if (!host) return;
  const backHadFocus = Boolean(document.activeElement?.closest?.("#discovery .disc-back"));
  host.textContent = "";

  /* The ledger has ONE occupant at a time. Anything other than `idle` means
     results.js is drawing into #results directly below. */
  if (state.searchStatus !== "idle") { host.hidden = true; return; }
  host.hidden = false;

  if (!state.folder) shownFolder = "";
  if (state.folder) {
    /* Focus moves to the back button when the view first opens, and stays on
       it across a re-render (every dispatch redraws the column, which would
       otherwise drop a focused back button to <body>). */
    const opening = shownFolder !== state.folder;
    shownFolder = state.folder;
    renderFolderView(host, { onClose: closeFolder, focusBack: opening || backHadFocus });
  } else if (loadError) {
    renderLoadError(host);
  } else if (tagView) {
    /* Focus moves to the back button only when the view first opens. */
    const opening = shownTagView !== tagView;
    shownTagView = tagView;
    renderTagView(host, opening || backHadFocus);
  } else {
    shownTagView = null;
    renderRecent(host);
    /* An empty corpus says one sentence (U2-16), not a second "No tags yet." */
    const emptyCorpusShown = recent && recent.length === 0 && !brief;
    if (!(emptyCorpusShown && tagIndex && tagIndex.length === 0)) renderTopTags(host);
  }
  syncTruncationTitles(host, ".disc-row", ".disc-title");
  watchTruncation(host, ".disc-row", ".disc-title");
}

async function openTag(tag) {
  try {
    const payload = await api(`/api/tags/${encodeURIComponent(tag)}`);
    /* The response's OWN `tag` is used, not the clicked label: the route
       canonicalizes. */
    tagView = { tag: payload.tag, documents: payload.documents, missing: false };
  } catch (error) {
    /* UI-08: a tag no listable note carries is a 404 `tag_not_found`, the
       empty state under the tag that was asked for. Only a real failure takes
       the column over with `loadError`. */
    const missing = error.status === 404 && error.code === "tag_not_found";
    tagView = missing ? { tag, documents: [], missing } : null;
    if (!missing) { loadError = error.message; retryTag = tag; }
  }
  render();
}

async function load() {
  try {
    const [recentPayload, tagPayload] = await Promise.all([
      api("/api/recent"), api("/api/tags"),
    ]);
    recent = recentPayload.documents;
    brief = recentPayload.brief || null;
    tagIndex = tagPayload.tags;
  } catch (error) {
    /* A dead discovery rail must not take the search box with it. */
    loadError = "Could not load recent notes and tags.";
  }
  render();
}

export function wireDiscovery() {
  if (wired) return;
  wired = true;
  subscribe(render);
  render();
  load();
}

wireDiscovery();
