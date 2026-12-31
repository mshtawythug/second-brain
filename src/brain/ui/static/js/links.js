/* Links inside the note (U2-07 b): every in-app link does something, and none
 * navigates the browser away from the app.
 *
 * The renderer (brain.ui.render_links) gives folder, tag-index and tag links an
 * in-app href — `?folder=…`, `?view=tags`, `?tag=…` — beside the `?id=…` of a
 * resolved wiki link. One delegated click listener on `#inspector` answers them
 * without a page load:
 *
 *   ?id=      → openNote (only an id-shaped value: a UUID or a hex prefix)
 *   ?folder=  → state.folder, which the ledger's folder view lists (PR-P) and
 *               the tree reveals (PR-Q); a navigation, so it is pushed. Through
 *               discovery.js's openFolderFromLink, which clears a showing
 *               search first so the folder view is what the ledger shows
 *   ?tag=     → the tag filter, a plain dispatch of `filters.tag` (filters.js
 *               re-seeds its control from state on every dispatch)
 *   ?view=tags → requestUi("tag-picker"); every other `view` is ignored
 *
 * ONLY SAME-ORIGIN URLS ARE ACTED ON. An external link keeps its default (it
 * leaves, and says so with its trailing icon); so does a `#fragment`. A query
 * href (`?…`) is ours. Any other same-origin link — a relative `notes/x.md`
 * written by hand — would have loaded the app's JSON 404; it is matched against
 * the gated tree instead and opened when a note has that path, else the click
 * says so in a toast. A modified or middle
 * click is left to the browser (a new tab loses nothing here).
 *
 * URL values reach the page only through `textContent` (the toast) and the
 * store; nothing here builds markup from them.
 */

import { openFolderFromLink } from "/static/js/discovery.js";
import { toast } from "/static/js/dom.js";
import { revealThreadTarget } from "/static/js/thread.js";
import { icon } from "/static/js/icons.js";
import { openNote } from "/static/js/inspector.js";
import { runSearch } from "/static/js/results.js";
import { dispatch, requestUi, state, syncUrl } from "/static/js/store.js";

/* A full UUID or a hex id prefix: anything else in `?id=` is not followed. */
const ID_SHAPE = /^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{6,32})$/i;
/* The only `view` a link may ask for, and the UI request it maps to. */
const VIEW_REQUESTS = Object.freeze({ tags: "tag-picker" });
const NOTE_SUFFIX = ".md";

/* Every note in the (already gated) tree, as `path -> id`. */
function treePaths(node, into = new Map()) {
  if (!node) return into;
  for (const note of node.notes || []) into.set(note.path, note.id);
  for (const child of node.children || []) treePaths(child, into);
  return into;
}

/* `a/./b/../c.md` -> `a/c.md`: the vault path a relative link lands on. A `..`
   past the vault root stays at the root, as a browser's URL resolution would. */
function normalizePath(path) {
  const out = [];
  for (const segment of path.split("/")) {
    if (segment === "" || segment === ".") continue;
    if (segment === "..") out.pop();
    else out.push(segment);
  }
  return out.join("/");
}

/* The note a vault path names, from the open note's folder, then the vault root.
   `raw` is the link as written (`notes/x.md`, `./x`, `/projects/y.md`), with any
   query or fragment already removed. */
function resolvePath(raw) {
  const paths = treePaths(state.tree);
  let decoded;
  try { decoded = decodeURIComponent(raw); } catch (error) { decoded = raw; }
  const wanted = decoded.endsWith(NOTE_SUFFIX) ? decoded : `${decoded}${NOTE_SUFFIX}`;
  const here = (state.note && state.note.vault_path) || "";
  const folder = here.includes("/") ? here.slice(0, here.lastIndexOf("/") + 1) : "";
  const base = wanted.startsWith("/") ? "" : folder;
  const relative = normalizePath(`${base}${wanted}`);
  const rooted = normalizePath(wanted);
  return { id: paths.get(relative) || paths.get(rooted) || null, shown: rooted };
}

/* Set the tag filter (a tag link, or a header chip): a plain dispatch, which
   filters.js mirrors into its control; a navigation, so the URL is pushed; and
   the search re-runs, as when the Tag picker itself changes. */
export function applyTag(tag) {
  dispatch({ filters: { ...state.filters, tag } });
  syncUrl();
  runSearch();
}

/* Act on an in-app query. True when it was one of ours. */
function followQuery(params) {
  const id = params.get("id");
  if (id !== null) {
    if (ID_SHAPE.test(id)) openNote(id);
    return true;
  }
  const folder = params.get("folder");
  if (folder !== null) {
    openFolderFromLink(folder);
    return true;
  }
  const tag = params.get("tag");
  if (tag !== null) {
    applyTag(tag);
    return true;
  }
  const view = params.get("view");
  if (view !== null) {
    if (Object.hasOwn(VIEW_REQUESTS, view)) requestUi(VIEW_REQUESTS[view]);
    return true;
  }
  return false;
}

/* Handle the href of a clicked link. True when it was ours (the default is
   then prevented); false leaves it to the browser: a fragment, or a link to
   another origin. */
export function followLink(raw) {
  if (!raw || raw.startsWith("#")) return false;
  if (raw.startsWith("?")) {
    followQuery(new URLSearchParams(raw.slice(1)));
    return true;
  }
  let url;
  try { url = new URL(raw, location.href); } catch (error) { return false; }
  if (url.origin !== location.origin) return false;
  /* The app's own URL written out in full (`127.0.0.1:8765/?id=…` with its scheme). */
  if (url.pathname === location.pathname && url.search) {
    followQuery(url.searchParams);
    return true;
  }
  const path = /^[a-z][a-z0-9+.-]*:|^\/\//i.test(raw) ? url.pathname : raw.split(/[?#]/, 1)[0];
  const { id, shown } = resolvePath(path);
  if (id) openNote(id);
  else toast(`No note at ${shown}`, "error");
  return true;
}

/* Generated references stay inside this rendering. Never hand their fragments
   to the URL, including a broken target, a modifier click or a middle click. */
function onFootnote(event) {
  const link = event.target instanceof Element
    ? event.target.closest("a.footnote-ref, a.footnote-backref") : null;
  const body = link?.closest(".note-body");
  if (!body || event.defaultPrevented || event.button > 1) return;
  event.preventDefault();
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const ref = link.classList.contains("footnote-ref");
  const fragment = link.getAttribute("href") || "";
  if (!(ref ? /^#_fn-[1-9][0-9]*$/ : /^#_fnref-[1-9][0-9]*-[1-9][0-9]*$/).test(fragment)) return;
  const target = body.querySelector((ref ? ".footnotes > ol > li" : "sup > a.footnote-ref") + fragment);
  if (!revealThreadTarget(target)) return;
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "center", inline: "nearest" });
}

function onClick(event) {
  if (event.defaultPrevented || event.button !== 0) return;
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
  if (!link || !link.closest(".note-body, .note-head")) return;
  if (followLink(link.getAttribute("href") || "")) event.preventDefault();
}

/* The server keeps slugs unique within a note. The shell can also own a
   slug, including controls mounted just after the note. Only those headings
   move to a namespace the Markdown slugger cannot generate. */
function avoidHeadingCollisions(body) {
  const reserved = new Set(["toc-list", "rail-graph-keys", "note-announce"]);
  const moved = new Map();
  for (const heading of body.querySelectorAll("h1[id],h2[id],h3[id],h4[id],h5[id],h6[id]")) {
    const slug = heading.id;
    if (!reserved.has(slug) && !document.getElementById(slug)) continue;
    heading.dataset.sourceHeading = slug;
    heading.id = `_heading-${moved.size + 1}`;
    moved.set("#" + slug, "#" + heading.id);
  }
  if (moved.size) {
    for (const link of body.querySelectorAll('a[href^="#"]')) {
      const target = moved.get(link.getAttribute("href"));
      if (target) link.setAttribute("href", target);
    }
  }
}

/* After the server-rendered body lands: the decorative icons the link kinds
   carry — `arrow-up-right` after a link that leaves the app (gate 3 replaced
   reading.css's generated glyph), `folder` before a folder link. Both
   aria-hidden: the link text and href are what a screen reader announces. */
export function decorateLinks(body) {
  avoidHeadingCollisions(body);
  for (const link of body.querySelectorAll('a[data-brain-link-kind="external"]')) {
    link.appendChild(icon("arrow-up-right", { className: "link-out" }));
  }
  for (const link of body.querySelectorAll('a[data-brain-link-kind="folder"]')) {
    link.prepend(icon("folder", { className: "link-folder" }));
  }
}

let wired = false;

/* Delegate to the note pane, which no render replaces. */
export function wireLinks() {
  if (wired) return;
  const host = document.getElementById("inspector");
  if (!host) return;
  wired = true;
  host.addEventListener("click", onFootnote);
  host.addEventListener("auxclick", onFootnote);
  host.addEventListener("click", onClick);
}
