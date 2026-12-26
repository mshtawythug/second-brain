/* graph_labels.js — the graph's label text, pure: grapheme-safe cuts and the
   budgeted hubs' distinct resting labels (GS-00b). Split out of graph_model.js to
   keep it under the 800-line ceiling; graph_model.js re-exports every name. */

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
    let e = head;
    while (e < p.length && !/\s/u.test(p[e])) e++;
    wordEnd = Math.max(wordEnd, e);
  }
  if (wordEnd <= max - 1 || head > max - 1) head = wordEnd;
  if (head <= max - 1 && max - 1 - head < MIN_TAIL) head = max - 1;
  for (const id of group) cut.set(id, { max: Math.max(max, head + 1), head });
}
