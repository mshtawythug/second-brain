/* graph_labels.js — the graph's label text and placement geometry, pure:
   grapheme-safe cuts, the budgeted hubs' distinct resting labels (GS-00b), the
   width fit of a full title, and the label-against-disc tests labelPlan places
   with. Split out of graph_model.js to keep it under the 800-line ceiling;
   graph_model.js re-exports the text names. */

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/* GS-00b MINOR-5: a budgeted hub's resting label keeps up to 28 graphemes, cut in
   the middle so a shared prefix ("Weekly sync with …") still ends distinctly. */
export const HUB_LABEL_MAX = 28;

const SEGMENTER = typeof Intl !== "undefined" && Intl.Segmenter
  ? new Intl.Segmenter(undefined, { granularity: "grapheme" }) : null;

/* The text's graphemes: never splits an emoji or a combined mark. */
export function graphemes(text) {
  return SEGMENTER ? [...SEGMENTER.segment(text)].map((s) => s.segment) : [...text];
}

/* GI:160 shortLabel, grapheme-safe. */
export function truncate(text, max) {
  const parts = graphemes(text);
  return parts.length <= max ? text : `${parts.slice(0, Math.max(1, max - 1)).join("")}…`;
}

/* GS-00b MINOR-5: keep the head and the tail, cut the middle; by default 60% head,
   or `head` graphemes when given (max − 1: the end is cut). */
export function truncateMiddle(text, max, head = null) {
  const parts = graphemes(text);
  if (parts.length <= max) return text;
  const h = head === null ? Math.ceil((max - 1) * 0.6) : head;
  const tail = Math.max(0, max - 1 - h);
  return `${parts.slice(0, h).join("")}…${tail ? parts.slice(-tail).join("") : ""}`;
}

/* The resting labels of the budgeted hubs, distinct wherever their titles are.
   Hubs whose labels collide keep a longer head: one past the longest prefix they
   share with their nearest title in sort order, the length growing past `max`
   only when that prefix is longer than the cut (code review H1: a direct step,
   O(hubs × title length), not a search). The last result is reused while the hubs
   and their titles are unchanged, so panning and zooming cost one key per frame. */
let memo = { key: null, labels: null };

export function hubLabels(titles, ids, max = HUB_LABEL_MAX) {
  const key = `${max}\u0001${ids.map((id) => `${id}\u0000${titles.get(id) || ""}`).join("\u0001")}`;
  if (memo.key === key) return memo.labels;
  const parts = new Map(ids.map((id) => [id, graphemes(titles.get(id) || "")]));
  const cut = new Map(ids.map((id) => [id, { max, head: null }]));
  const text = (id) => truncateMiddle(titles.get(id) || "", cut.get(id).max, cut.get(id).head);
  for (let round = 0; round < ids.length + 1; round++) {
    const byText = new Map();
    for (const id of ids) byText.set(text(id), [...(byText.get(text(id)) || []), id]);
    const groups = [...byText.values()]
      .filter((g) => new Set(g.map((id) => titles.get(id))).size > 1);
    if (!groups.length) break;
    for (const g of groups) separate(g, parts, cut, max);
  }
  const labels = new Map(ids.map((id) => [id, text(id)]));
  memo = { key, labels };
  return labels;
}

/* The graphemes `a` and `b` share from the start. */
function sharedPrefix(a, b) {
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  return i;
}

/* A middle cut's tail shorter than this is noise (a stray "e"), so the end is cut
   instead (design review MINOR-B). */
const MIN_TAIL = 4;

/* One step: every hub in the group keeps a head past the longest prefix it shares
   with a different title next to it in sort order (non-neighbours share less), to
   the end of the word that tells them apart ("…note 0427…", not "…042…e"). */
function separate(group, parts, cut, max) {
  const sorted = [...group].sort((x, y) => {
    const a = parts.get(x).join(""), b = parts.get(y).join("");
    return a < b ? -1 : a > b ? 1 : 0;
  });
  let need = 0;
  for (let i = 1; i < sorted.length; i++) {
    const a = parts.get(sorted[i - 1]), b = parts.get(sorted[i]);
    if (a.join("") !== b.join("")) need = Math.max(need, sharedPrefix(a, b) + 1);
  }
  let head = Math.max(need, Math.ceil((max - 1) * 0.6) + 1);
  let wordEnd = head;
  for (const id of group) {
    const p = parts.get(id);
    /* For "item 1" versus "item 11", the distinguishing grapheme of
       the shorter number is a space. Do not absorb the following word. */
    if (/\s/u.test(p[head - 1])) continue;
    let e = head;
    while (e < p.length && !/\s/u.test(p[e])) e++;
    wordEnd = Math.max(wordEnd, e);
  }
  if (wordEnd <= max - 1 || head > max - 1) head = wordEnd;
  if (head <= max - 1 && max - 1 - head < MIN_TAIL) head = max - 1;
  for (const id of group) cut.set(id, { max: Math.max(max, head + 1), head });
}

/* Does a label box cross a disc grown by `pad`? */
export function boxTouchesDisc(b, c, pad) {
  const dx = c.x - clamp(c.x, b.x0, b.x1);
  const dy = c.y - clamp(c.y, b.y0, b.y1);
  return dx * dx + dy * dy < (c.r + pad) * (c.r + pad);
}

/* The longest cut of `title` whose width fits `room` (PR #193 design review: at
   375 px a full lens title ran off the canvas). */
export function fitTitle(title, size, measure, room) {
  if (measure(title, size) <= room) return title;
  let lo = 2;
  let hi = graphemes(title).length - 1;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (measure(truncate(title, mid), size) <= room) lo = mid; else hi = mid - 1;
  }
  return truncate(title, lo);
}

/* The longest end of `label` that fits `room`, cut at the start ("…note 0427…"):
   a hub's distinct label keeps what tells it apart, which is at its end, where
   fitTitle's end cut would make two of them identical again (GS-00b code L2). */
export function fitLabelStart(label, size, measure, room) {
  if (measure(label, size) <= room) return label;
  const parts = graphemes(label);
  let lo = 1;
  let hi = parts.length - 1;
  const tail = (k) => `\u2026${parts.slice(parts.length - k).join("")}`;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (measure(tail(mid), size) <= room) lo = mid; else hi = mid - 1;
  }
  return tail(lo);
}

/* A uniform grid over the node discs, so the label-on-disc test stays O(labels)
   rather than O(labels × nodes) at 3,000 nodes. */
const DISC_CELL = 64;
export function discGrid(nodes, positions) {
  const cells = new Map();
  const key = (cx, cy) => `${cx},${cy}`;
  for (const n of nodes) {
    const p = positions.get(n.id);
    if (!p) continue;
    for (let cx = Math.floor((p.x - p.r) / DISC_CELL); cx <= Math.floor((p.x + p.r) / DISC_CELL); cx++) {
      for (let cy = Math.floor((p.y - p.r) / DISC_CELL); cy <= Math.floor((p.y + p.r) / DISC_CELL); cy++) {
        const k = key(cx, cy);
        if (!cells.has(k)) cells.set(k, []);
        cells.get(k).push({ id: n.id, ...p });
      }
    }
  }
  const touches = (b, c) => boxTouchesDisc(b, c, 0);
  return {
    hits(box, ownId) {
      for (let cx = Math.floor(box.x0 / DISC_CELL); cx <= Math.floor(box.x1 / DISC_CELL); cx++) {
        for (let cy = Math.floor(box.y0 / DISC_CELL); cy <= Math.floor(box.y1 / DISC_CELL); cy++) {
          for (const c of cells.get(key(cx, cy)) || []) if (c.id !== ownId && touches(box, c)) return true;
        }
      }
      return false;
    },
  };
}
