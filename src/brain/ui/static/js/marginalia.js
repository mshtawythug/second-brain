/* The table of contents card: breadcrumbs and the open note's headings.
 *
 * A CARD IN THE NOTE'S RAIL (U2-12), "Table of contents", placed by
 * `placeInspectorBlock` (dom.js), which holds the one order of the cards and
 * inserts this one before any card that ranks after it. Until PR-N this block
 * sat in `#inspector` after the note and also carried the backlinks; those are
 * now their own card, js/backlinks.js, behaviour unchanged.
 *
 * SUBSCRIBER ORDER. main.js still wires this after subscribe(renderInspector),
 * and the guard that pins it stays: the rail is no longer wiped by
 * renderInspector, but this renderer reads the note renderInspector has just
 * drawn (the heading anchors), so drawing after it is still the safe order.
 *
 * NO innerHTML ANYWHERE. Every node is built with `el()` from dom.js, which
 * sets `textContent`. Heading text arrives from the server as a plain string
 * (`extract_headings` returns the heading's text content, not its markup), and
 * it is inserted as text, never parsed.
 */

import { el, placeInspectorBlock, railCard, railHost } from "/static/js/dom.js";
import { state, subscribe } from "/static/js/store.js";

let wired = false;

/* Idempotent by design, and that idempotence is now LOAD-BEARING rather than
 * anticipatory: main.js's boot() calls this, AND the browser harness calls it
 * again from page.evaluate (it was written while index.html and main.js were
 * integrator-owned and it must not edit them). Both calls happen on every test
 * run, so the second must be a no-op rather than a second subscriber drawing a
 * second TOC over the first. Same contract as wirePalette(). */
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
 * SAME stripped string, so `note.headings` is in agreement with `note.html` by
 * construction. A TOC that synthesised its own leading entry from `note.title`
 * — which is exactly what the unstripped body would have yielded — would open
 * with a link to an anchor the rendered HTML does not contain. So: no
 * synthesised entries, and nothing derived from `note.body` (which is the raw,
 * UNSTRIPPED markdown source).
 */
function tocEntries(note) {
  return Array.isArray(note.headings) ? note.headings : [];
}

function breadcrumbTrail(note) {
  return (note.vault_path || "").split("/").filter(Boolean);
}

export function renderMarginalia() {
  const host = railHost();
  if (!host) return;

  /* Remove our own previous block before deciding whether to draw a new one.
     The rail lives outside the inspector (U2-12), so renderInspector's wipe
     never reaches it: this removal is the only thing that clears it, and a
     stale TOC describing the previously-open note is worse than none. */
  const stale = host.querySelector(".marginalia");
  if (stale) stale.remove();

  const note = state.note;
  /* Three reasons to draw nothing. `editing` is the interesting one: the editor
     wants the 1fr track to itself, and a table of contents beside a textarea of
     raw markdown describes a rendering the reader is not looking at. */
  if (!note || state.editing || note.withheld) return;

  const headings = tocEntries(note);
  const crumbs = breadcrumbTrail(note);
  /* No headings and no path is not an empty rail — it is no rail. An empty
     <nav> is chrome that promises a table of contents and delivers a blank. */
  if (!headings.length && !crumbs.length) return;

  const card = railCard("section", "marginalia", "Table of contents");
  if (crumbs.length) card.appendChild(renderBreadcrumbs(crumbs));
  if (headings.length) card.appendChild(renderToc(headings));

  placeInspectorBlock(host, card);
}

function renderBreadcrumbs(crumbs) {
  const nav = el("nav", "breadcrumbs");
  nav.setAttribute("aria-label", "Vault location");
  const list = el("ol");
  for (const segment of crumbs) list.appendChild(el("li", null, segment));
  nav.appendChild(list);
  return nav;
}

function renderToc(headings) {
  const nav = el("nav", "toc");
  nav.setAttribute("aria-label", "On this page");
  const list = el("ol");

  for (const heading of headings) {
    const item = el("li");
    /* The level drives indentation in CSS rather than nested <ol>s. Markdown
       heading levels are not guaranteed to nest properly — a document may jump
       h2 -> h4 — and building real nesting from a flat, possibly-skipping
       sequence invents a hierarchy the author did not write. */
    item.dataset.level = String(heading.level);

    const link = el("a", null, heading.text);
    link.setAttribute("href", `#${heading.id}`);
    link.dataset.headingId = heading.id;
    link.addEventListener("click", (event) => onTocClick(event, nav, heading.id));
    item.appendChild(link);
    list.appendChild(item);
  }

  nav.appendChild(list);
  return nav;
}

function onTocClick(event, nav, headingId) {
  /* preventDefault because the default action is a HASH NAVIGATION, and the
     hash is not what this feature is. The browser writes location.hash whether
     or not the target exists and whether or not anything moved, so relying on
     it would make a TOC that links to nothing indistinguishable from one that
     works. Scrolling is performed explicitly below, against the element. */
  event.preventDefault();

  const target = document.getElementById(headingId);
  /* Absent target: mark nothing, scroll nothing. This is the S4 case, and
     failing silently here rather than throwing keeps one bad entry from
     breaking the rest of the rail — the browser test is what makes the
     condition visible, not a console error the reader never sees. */
  if (!target) return;

  target.scrollIntoView({ block: "start" });

  /* aria-current, not a class alone: the TOC is a navigation landmark, so the
     active entry has to be announced to a screen reader rather than merely
     tinted for a sighted one. */
  for (const other of nav.querySelectorAll("a[aria-current]")) {
    other.removeAttribute("aria-current");
  }
  event.currentTarget.setAttribute("aria-current", "location");
}
