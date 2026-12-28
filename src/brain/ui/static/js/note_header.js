/* The note header (U2-11): the folder breadcrumb, one meta line, tag chips and
 * the Draft switch. inspector.js composes them around the title and the note
 * bar; it keeps Copy path and the write actions (edit, save, move, delete).
 *
 * Before: the raw path, "type note · vault · vault", tags as `[tag] [tag]`, and a
 * "Published" button that read as either a state or an action. Now:
 *
 *   projects / alpha /            -- each segment opens the folder view (?folder=)
 *   Note Title
 *   [Edit] [Copy path] (o Draft) [Move] [Delete]
 *   Note · Vault · Dec 9          -- content type, tier, date; the source only when
 *                                   it says more than the tier, with its icon
 *   (#planning) (#q3)             -- chips that set the tag filter
 *
 * THE BREADCRUMB NEVER STARTS A LINE WITH A SEPARATOR. Each segment and the "/"
 * after it are one unit in a single-line flex row, so a "/" cannot wrap away from
 * its segment. When the row is wider than the header, middle segments give way
 * to one "…" (first and last stay whole); only when even that does not fit may a
 * segment wrap inside itself (`overflow-wrap: anywhere`, note.css). Measured,
 * and re-measured when the header's width changes.
 *
 * Everything is built with `el` / `textContent`; no value from the payload is
 * ever parsed as markup.
 */

import { folderLabel } from "/static/display_name.js";
import { el, switchInput } from "/static/js/dom.js";
import { dayIso, formatDay } from "/static/js/dates.js";
import { sourceIconName, withIcon } from "/static/js/icons.js";

const SEPARATOR = "/";
const ELLIPSIS = "…";
const DRAFT_HINT = "Hidden from Recent, Related and the graph";

/* `?folder=` for the folder holding segments[0..index]. */
function folderHref(segments, index) {
  return `?folder=${encodeURIComponent(segments.slice(0, index + 1).join(SEPARATOR))}`;
}

function crumb(text, href) {
  const item = el("li", "crumb");
  const link = el("a", "crumb-link", text);
  link.href = href;
  item.append(link, el("span", "crumb-sep", SEPARATOR));
  item.lastChild.setAttribute("aria-hidden", "true");
  return item;
}

/* The folders above `vaultPath`, or null for a note at the vault root. */
export function breadcrumb(vaultPath) {
  const segments = (vaultPath || "").split(SEPARATOR).slice(0, -1).filter(Boolean);
  if (!segments.length) return null;
  const nav = el("nav", "crumbs");
  nav.setAttribute("aria-label", "Folder");
  const list = el("ol", "crumb-list");
  segments.forEach((segment, index) => {
    list.appendChild(crumb(folderLabel(segment), folderHref(segments, index)));
  });
  const gap = el("li", "crumb crumb-gap");
  gap.append(el("span", "crumb-ellipsis", ELLIPSIS), el("span", "crumb-sep", SEPARATOR));
  gap.lastChild.setAttribute("aria-hidden", "true");
  list.insertBefore(gap, list.children[1] || null);
  showGap(list, false);
  nav.appendChild(list);
  watchBreadcrumb(nav);
  return nav;
}

/* The one "…" item stands in for the hidden middle segments. */
function showGap(list, shown) {
  for (const gapNode of list.querySelectorAll(".crumb-gap")) gapNode.hidden = !shown;
}

/* Hide middle segments, second first, until the row fits; then let it wrap. */
export function fitBreadcrumb(nav) {
  const list = nav.querySelector(".crumb-list");
  if (!list) return;
  const middles = [...list.querySelectorAll(".crumb:not(.crumb-gap)")].slice(1, -1);
  nav.classList.remove("crumbs--tight");
  for (const node of middles) node.hidden = false;
  showGap(list, false);
  const overflows = () => list.scrollWidth > nav.clientWidth + 1;
  for (const node of middles) {
    if (!overflows()) break;
    node.hidden = true;
    showGap(list, true);
  }
  if (overflows()) nav.classList.add("crumbs--tight");
}

function watchBreadcrumb(nav) {
  if (typeof ResizeObserver === "undefined") return;
  let width = -1;
  new ResizeObserver(() => {
    if (nav.clientWidth === width) return;
    width = nav.clientWidth;
    fitBreadcrumb(nav);
  }).observe(nav);
}

/* "email_thread" → "Email thread". */
function sentenceCase(value) {
  const words = String(value || "").replaceAll("_", " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : "";
}

/* `Note · Vault · Dec 9`, as a <p> of parts with "·" between them. */
export function metaLine(note) {
  const line = el("p", "note-meta");
  const parts = [];
  if (note.content_type) parts.push(el("span", "meta-type", sentenceCase(note.content_type)));
  if (note.tier) parts.push(el("span", "meta-tier", sentenceCase(note.tier)));
  const source = note.source_kind;
  if (source && source !== note.tier) {
    parts.push(withIcon(el("span", "meta-source"), sourceIconName(source), sentenceCase(source)));
  }
  if (note.sensitivity && note.sensitivity !== "normal") {
    parts.push(el("span", "meta-sensitivity", sentenceCase(note.sensitivity)));
  }
  const label = formatDay(note.date || note.ingested_at || "");
  if (label) {
    const time = el("time", "meta-date", label);
    time.dateTime = dayIso(note.date || note.ingested_at);
    parts.push(time);
  }
  parts.forEach((part, index) => {
    if (index) line.appendChild(el("span", "meta-dot", " · ")).setAttribute("aria-hidden", "true");
    line.appendChild(part);
  });
  return line;
}

/* The tags as chips; a click applies that tag as the filter (`onPick(tag)`). */
export function tagChips(tags, onPick) {
  if (!tags || !tags.length) return null;
  const list = el("ul", "tag-chips");
  list.setAttribute("aria-label", "Tags");
  for (const tag of tags) {
    const item = el("li");
    const chip = withIcon(el("button", "tag-chip"), "tag", tag);
    chip.type = "button";
    chip.title = `Show notes tagged ${tag}`;
    chip.addEventListener("click", () => onPick(tag));
    item.appendChild(chip);
    list.appendChild(item);
  }
  return list;
}

/* "Draft" as a switch (role=switch, aria-checked), with its hint when on.
   `onToggle(next)` is called with the requested state; the control is redrawn
   from the payload afterwards, so it never shows a state the server refused. */
export function draftSwitch(note, onToggle) {
  const wrap = el("span", "draft-control");
  const label = el("label", "draft-switch");
  const box = switchInput();
  box.checked = Boolean(note.draft);
  box.setAttribute("aria-checked", String(Boolean(note.draft)));
  box.addEventListener("change", () => {
    box.setAttribute("aria-checked", String(box.checked));
    onToggle(box.checked);
  });
  label.append(box, el("span", null, "Draft"));
  wrap.appendChild(label);
  if (note.draft) {
    const hint = el("span", "draft-hint", DRAFT_HINT);
    hint.id = "draft-hint";
    box.setAttribute("aria-describedby", hint.id);
    wrap.appendChild(hint);
  }
  return wrap;
}
