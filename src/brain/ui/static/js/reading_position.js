/* The reading position across Edit and back (U2-26), for inspector.js.
 *
 * Edit keeps the reader where they were. The renderer emits no source
 * map, so the shared anchor is a HEADING: the last one above the top of the
 * view. Entering the editor puts the caret at the start of that heading's
 * source line and scrolls it to the top of the editor; leaving it shows the
 * heading the caret was under. With no heading above, the editor starts at the
 * start and the preview at the top: no position is invented.
 *
 * A heading is matched by level and text, counting repeats (the n-th "## Notes"
 * in the view is the n-th in the source). Text is compared with inline markup
 * removed on both sides, the way render.extract_headings flattens it.
 *
 * `captureAnchor` must run BEFORE renderInspector wipes the pane: it reads the
 * view being replaced (the body's headings, or the editor's caret).
 */

import { state } from "/static/js/store.js";

const HEADING_LINE = /^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/;
const FENCE_LINE = /^ {0,3}(?:```|~~~)/;
const HEADING_TAGS = "h1, h2, h3, h4, h5, h6";
let lastRender = { id: null, editing: false };

function plainHeading(text) {
  return String(text)
    .replace(/\[\[([^\]|]*)\|([^\]]*)\]\]/g, "$2").replace(/\[\[([^\]]*)\]\]/g, "$1")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[\^[^\[\]\s]{1,128}\]/gu, "").replace(/[*_`~]/g, "")
    .replace(/\s+/g, " ").trim().toLowerCase();
}

/* A generated superscript is a reference number, not part of the authored
   heading. Match the rest of the label even inside emphasized text. */
function shownHeading(node) {
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  let text = "";
  while (walker.nextNode()) {
    const part = walker.currentNode;
    if (!part.parentElement.closest(".footnote-ref")) text += part.textContent;
  }
  return { level: Number(node.tagName[1]), text: plainHeading(text), node };
}

/* Every ATX heading in `source`, in order: {level, text, offset}. */
function sourceHeadings(source) {
  const found = [];
  let offset = 0;
  let fenced = false;
  for (const line of source.split("\n")) {
    if (FENCE_LINE.test(line)) fenced = !fenced;
    const match = fenced ? null : HEADING_LINE.exec(line);
    if (match) found.push({ level: match[1].length, text: plainHeading(match[2]), offset });
    offset += line.length + 1;
  }
  return found;
}

/* The `occurrence`-th entry of `list` with this level and text, or null. */
function nthMatch(list, level, text, occurrence) {
  const same = list.filter((item) => item.level === level && item.text === text);
  return same[occurrence] || null;
}

function occurrenceIn(list, index) {
  const { level, text } = list[index];
  return list.slice(0, index).filter((item) => item.level === level && item.text === text).length;
}

function scrollerOf(node) {
  for (let up = node.parentElement; up; up = up.parentElement) {
    const flow = getComputedStyle(up).overflowY;
    if ((flow === "auto" || flow === "scroll") && up.scrollHeight > up.clientHeight) return up;
  }
  return document.scrollingElement;
}

/* The anchor to carry across this render's edit/read switch, or null. */
export function captureAnchor(note) {
  const was = lastRender;
  lastRender = { id: note ? note.id : null, editing: state.editing };
  if (!note || was.id !== note.id || was.editing === state.editing) return null;
  return state.editing ? readAnchor() : editAnchor();
}

/* Entering edit: the heading above the view → its source offset. */
function readAnchor() {
  const body = document.querySelector("#inspector .note-body");
  if (!body) return null;
  const scroller = scrollerOf(body);
  const top = (scroller === document.scrollingElement ? 0 : scroller.getBoundingClientRect().top) + 1;
  const shown = [...body.querySelectorAll(HEADING_TAGS)].map(shownHeading);
  let index = -1;
  shown.forEach((item, i) => { if (item.node.getBoundingClientRect().top <= top) index = i; });
  if (index < 0) return { kind: "edit", offset: 0 };
  const { level, text } = shown[index];
  const match = nthMatch(sourceHeadings(state.draftBody), level, text, occurrenceIn(shown, index));
  return { kind: "edit", offset: match ? match.offset : 0 };
}

/* Leaving edit: the heading the caret is under → which rendered heading. */
function editAnchor() {
  const area = document.querySelector("#inspector .editor");
  if (!area) return null;
  const heads = sourceHeadings(area.value);
  let index = -1;
  heads.forEach((item, i) => { if (item.offset <= area.selectionStart) index = i; });
  if (index < 0) return { kind: "read", level: 0 };
  return { kind: "read", ...heads[index], occurrence: occurrenceIn(heads, index) };
}

/* The caret at `offset`, that line at the top of the editor, without the page jumping. */
export function placeCaret(area, offset) {
  const text = area.value;
  const height = area.style.height;
  const style = getComputedStyle(area);
  area.style.height = "0px";
  area.value = text.slice(0, offset);
  const lineTop = offset ? area.scrollHeight - parseFloat(style.paddingBottom)
    - parseFloat(style.lineHeight) - parseFloat(style.paddingTop) : 0;
  area.value = text;
  area.style.height = height;
  area.setSelectionRange(offset, offset);
  area.focus({ preventScroll: true });
  area.scrollTop = Math.max(0, lineTop);
  area.scrollIntoView({ block: "nearest" });
}

/* Back in the preview: the heading the caret was under, at the top of the view. */
export function revealHeading(body, anchor) {
  if (!anchor.level) return;
  const shown = [...body.querySelectorAll(HEADING_TAGS)].map(shownHeading);
  const match = nthMatch(shown, anchor.level, anchor.text, anchor.occurrence);
  if (match) match.node.scrollIntoView({ block: "start" });
}
