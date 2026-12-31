/* The "Table of contents" card (U2-13): the open note's headings, in the rail.
 *
 * A CARD IN THE NOTE'S RAIL (U2-12), placed by `placeInspectorBlock` (dom.js),
 * which holds the one order of the cards. The breadcrumbs it used to open with
 * live in the note header now (U2-11, js/note_header.js), so this card is the
 * outline and nothing else: a note with no headings draws NO card, rather than
 * a heading over an empty list.
 *
 * THE CARD. A disclosure header (a button carrying `aria-expanded`, with a
 * chevron that turns when collapsed), then one `<ol>` whose left border is the
 * single rail line. Each entry is indented by its depth below the note's
 * shallowest heading, so indentation is monotone in level whatever level the
 * note starts at. The collapsed state lasts for the session, not across reloads
 * (the old site's TOC was not persisted either).
 *
 * THE CURRENT SECTION is the last heading whose top is above 30% of the note
 * scroller's height. An IntersectionObserver whose root is that scroller,
 * shrunk to its top 30%, fires whenever a heading crosses that line or leaves
 * the top, which are the only moments the answer can change; the callback then
 * measures. It is marked with `aria-current="location"` on the link (announced)
 * and `data-current` on its row (the accent mark on the rail line), one at a
 * time. A click scrolls the body, moves focus to the heading, and holds the mark
 * on the clicked entry until the reader scrolls: a short section's next heading
 * can sit above the line too, a last one may never reach it, and the reader
 * asked for this one.
 *
 * SUBSCRIBER ORDER. main.js wires this after subscribe(renderInspector): this
 * renderer reads the heading anchors renderInspector has just drawn.
 *
 * NO innerHTML ANYWHERE. Every node is built with `el()` from dom.js, which
 * sets `textContent`. Heading text arrives from the server as a plain string
 * (`extract_headings` returns the heading's text content, not its markup).
 */

import { el, placeInspectorBlock, railCard, railHost } from "/static/js/dom.js";
import { revealThreadTarget } from "/static/js/thread.js";
import { icon } from "/static/js/icons.js";
import { state, subscribe } from "/static/js/store.js";

const HEADING = "Table of contents";
const LIST_ID = "toc-list";
/* The current-section line, as a fraction of the scroller's height (U2-13). */
const CURRENT_LINE = 0.3;
/* Sub-pixel scroll rounding is not the reader scrolling. */
const PIN_SLACK_PX = 1;

let wired = false;
/* Session-only, so it survives the re-render every dispatch causes. */
let collapsed = false;
/* The live observer and the clicked heading it holds the mark on, if any. */
let tracker = { observer: null, unlisten: null, pinnedId: null, pinnedAt: null, noteId: null };

/* Idempotent by design: main.js's boot() calls this, and the browser harness
 * may call it again from page.evaluate. The second call must be a no-op rather
 * than a second subscriber drawing a second card over the first. */
export function wireMarginalia() {
  if (wired) return;
  wired = true;
  subscribe(renderMarginalia);
  renderMarginalia();
}

/* The headings the SERVER extracted, never a set derived here.
 *
 * DEFECT S4 LIVES ON THIS LINE. `notes_service.read_note` renders
 * `strip_redundant_title_heading(body, title)` and extracts headings from that
 * SAME stripped string, so `note.headings` agrees with `note.html` by
 * construction. A TOC that synthesised its own leading entry from `note.title`
 * would open with a link to an anchor the rendered HTML does not contain. So:
 * no synthesised entries, and nothing derived from `note.body`.
 */
function tocEntries(note) {
  if (!Array.isArray(note.headings) || !note.headings.length) return [];
  const body = document.querySelector("#inspector .note-body");
  const targets = new Map();
  for (const node of body?.querySelectorAll("h1[id],h2[id],h3[id],h4[id],h5[id],h6[id]") || []) {
    targets.set(node.dataset.sourceHeading || node.id, node);
  }
  return note.headings.map(heading => {
    const target = targets.get(heading.id);
    return { ...heading, id: target?.id ?? heading.id, target };
  });
}

export function renderMarginalia() {
  const host = railHost();
  if (!host) return;

  /* Our own previous card goes first: the rail is outside the inspector, so
     renderInspector's wipe never reaches it, and a TOC describing the
     previously open note is worse than none. Its observer goes with it. */
  stopTracking();
  const stale = host.querySelector(".marginalia");
  if (stale) stale.remove();

  const note = state.note;
  /* Editing: a TOC beside a textarea of raw markdown describes a rendering
     the reader is not looking at. Withheld: nothing about it is drawn. */
  if (!note || state.editing || note.withheld) return;

  /* A pin belongs to the note it was clicked in. */
  if (tracker.noteId !== note.id) {
    tracker = { ...tracker, pinnedId: null, pinnedAt: null, noteId: note.id };
  }

  const headings = tocEntries(note);
  if (!headings.length) return;

  const card = railCard("section", "marginalia", HEADING);
  const nav = renderToc(headings);
  card.replaceChild(renderDisclosure(nav), card.querySelector(".rail-heading"));
  card.appendChild(nav);
  placeInspectorBlock(host, card);
  trackCurrentSection(nav, headings);
}

/* The card's heading, as the disclosure's button. The `<h2>` stays the
   heading (one heading style for every card, U2-06); the button inside it is
   the control. */
function renderDisclosure(nav) {
  const heading = el("h2", "rail-heading");
  const toggle = el("button", "toc-toggle");
  toggle.type = "button";
  toggle.setAttribute("aria-controls", LIST_ID);
  toggle.append(icon("chevron-down", { className: "toc-chevron" }), HEADING);
  const apply = () => {
    toggle.setAttribute("aria-expanded", String(!collapsed));
    nav.toggleAttribute("hidden", collapsed);
  };
  toggle.addEventListener("click", () => {
    collapsed = !collapsed;
    apply();
  });
  apply();
  heading.appendChild(toggle);
  return heading;
}

/* A heading's level, 1 when the payload's is missing or not a number. */
function levelOf(heading) {
  return Number(heading.level) || 1;
}

function renderToc(headings) {
  const nav = el("nav", "toc");
  nav.id = LIST_ID;
  nav.setAttribute("aria-label", "On this page");
  const list = el("ol");
  /* Depth below the shallowest heading, never negative: a note that starts at
     h3 is not indented under an h2 it does not have, and a note that jumps
     h2 -> h4 is indented by two steps, as written (no nesting is invented). */
  const minLevel = Math.min(...headings.map(levelOf));

  for (const heading of headings) {
    const item = el("li");
    item.dataset.level = String(heading.level);
    const depth = Math.max(0, levelOf(heading) - minLevel);
    item.style.setProperty("--toc-depth", String(depth));

    const link = el("a", null, heading.text);
    link.setAttribute("href", `#${heading.id}`);
    link.dataset.headingId = heading.id;
    link.addEventListener("click", (event) => onTocClick(event, nav, heading.target));
    item.appendChild(link);
    list.appendChild(item);
  }

  nav.appendChild(list);
  return nav;
}

function onTocClick(event, nav, target) {
  /* preventDefault because the default action is a HASH NAVIGATION, which the
     browser performs whether or not the target exists; scrolling is done
     explicitly below, against the element. */
  event.preventDefault();

  /* Absent target (the S4 case): mark nothing, scroll nothing, and keep one
     bad entry from breaking the rest of the card. */
  if (!nav.isConnected || !revealThreadTarget(target)) return;
  const headingId = target.id;

  target.scrollIntoView({ block: "start" });
  /* A heading is not focusable by default; -1 makes it a focus target without
     adding it to the tab order. preventScroll: the line above did the scroll. */
  if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
  target.focus({ preventScroll: true });
  /* The pin holds until the READER scrolls: the scroll position the click left
     is recorded, and any later position releases it (the scroll events of the
     click's own jump land after this line and still read this position). */
  tracker = { ...tracker, pinnedId: headingId, pinnedAt: scrollTopOf(scrollerOf(target)) };
  markCurrent(nav, headingId);
}

/* Mark `headingId`'s entry current, and only it. `null` marks none. When the
   mark moves, the card (which scrolls on its own past 40vh, aside.css) is
   scrolled just enough to show it: a mark the reader cannot see marks nothing. */
function markCurrent(nav, headingId) {
  let marked = null;
  for (const link of nav.querySelectorAll("a[data-heading-id]")) {
    const current = link.dataset.headingId === headingId;
    if (current) {
      if (!link.hasAttribute("aria-current")) marked = link;
      link.setAttribute("aria-current", "location");
    } else {
      link.removeAttribute("aria-current");
    }
    link.parentElement.toggleAttribute("data-current", current);
  }
  if (marked) revealInCard(nav.closest(".marginalia"), marked);
}

/* Scroll `card` (only `card`, never the page or the rail) so `link` is inside
   its visible box. */
function revealInCard(card, link) {
  if (!card || card.scrollHeight <= card.clientHeight) return;
  const box = card.getBoundingClientRect();
  const row = link.getBoundingClientRect();
  if (row.top < box.top) card.scrollTop -= box.top - row.top;
  else if (row.bottom > box.bottom) card.scrollTop += row.bottom - box.bottom;
}

/* The nearest ancestor that scrolls vertically (the note pane, #inspector), or
   null for the viewport. */
function scrollerOf(node) {
  for (let up = node.parentElement; up; up = up.parentElement) {
    const flow = getComputedStyle(up).overflowY;
    if (flow === "auto" || flow === "scroll") return up;
  }
  return null;
}

function scrollTopOf(scroller) {
  return scroller ? scroller.scrollTop : window.scrollY;
}

function rootBox(root) {
  return root ? root.getBoundingClientRect() : { top: 0, bottom: window.innerHeight };
}

/* The id of the last heading whose top is above the current-section line, or
   null for none. A clicked (pinned) heading wins until the reader scrolls away
   from where the click left the pane: a short section's next heading can be
   above the line too, and a last, short section may never reach it, but the
   reader asked for this one. Once the reader scrolls, the rule decides again. */
function currentHeadingId(targets, root) {
  const box = rootBox(root);
  const line = box.top + (box.bottom - box.top) * CURRENT_LINE;
  const pinned = targets.find((target) => target.id === tracker.pinnedId);
  if (pinned) {
    if (Math.abs(scrollTopOf(root) - tracker.pinnedAt) <= PIN_SLACK_PX) return pinned.id;
    tracker = { ...tracker, pinnedId: null, pinnedAt: null };
  }
  let current = null;
  for (const target of targets) {
    if (target.getBoundingClientRect().top <= line) current = target.id;
  }
  return current;
}

function trackCurrentSection(nav, headings) {
  const targets = headings
    .map((heading) => heading.target)
    .filter(Boolean);
  if (!targets.length) return;
  const root = scrollerOf(targets[0]);
  const update = () => markCurrent(nav, currentHeadingId(targets, root));
  if (typeof IntersectionObserver === "function") {
    const below = `-${Math.round((1 - CURRENT_LINE) * 100)}%`;
    const observer = new IntersectionObserver(update, {
      root, rootMargin: `0px 0px ${below} 0px`, threshold: [0, 1],
    });
    for (const target of targets) observer.observe(target);
    tracker = { ...tracker, observer };
  }
  /* The observer fires only when a heading crosses the band, and a reader
     scrolling near a clicked heading the pane cannot bring up to the line (the
     last, short section) may cross none: while a heading is pinned, every
     scroll re-decides, at most once a frame (currentHeadingId keeps the pin
     until the position moves off the one the click left). */
  const scroller = root || window;
  let queued = false;
  const onScroll = () => {
    if (!tracker.pinnedId || queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; update(); });
  };
  scroller.addEventListener("scroll", onScroll, { passive: true });
  tracker = { ...tracker, unlisten: () => scroller.removeEventListener("scroll", onScroll) };
  update();
}

function stopTracking() {
  if (tracker.observer) tracker.observer.disconnect();
  if (tracker.unlisten) tracker.unlisten();
  tracker = { ...tracker, observer: null, unlisten: null };
}
