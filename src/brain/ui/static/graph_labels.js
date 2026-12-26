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
   Hubs whose labels collide first move the cut later (same length, more head);
   only when no cut separates them does the length grow by 4. */
export function hubLabels(titles, ids, max = HUB_LABEL_MAX) {
  const cut = new Map(ids.map((id) => [id, { max, head: null }]));
  const text = (id) => truncateMiddle(titles.get(id) || "", cut.get(id).max, cut.get(id).head);
  for (let round = 0; round < 64; round++) {
    const byText = new Map();
    for (const id of ids) byText.set(text(id), [...(byText.get(text(id)) || []), id]);
    const groups = [...byText.values()]
      .filter((g) => new Set(g.map((id) => titles.get(id))).size > 1);
    if (!groups.length) break;
    for (const g of groups) separate(g, titles, cut);
  }
  return new Map(ids.map((id) => [id, text(id)]));
}

function separate(group, titles, cut) {
  const max = Math.max(...group.map((id) => cut.get(id).max));
  const distinct = (h) => {
    const seen = new Map();
    for (const id of group) {
      const t = truncateMiddle(titles.get(id) || "", max, h);
      if (seen.has(t) && seen.get(t) !== titles.get(id)) return false;
      seen.set(t, titles.get(id));
    }
    return true;
  };
  for (let h = Math.ceil((max - 1) * 0.6) + 1; h <= max - 1; h++) {
    if (distinct(h)) {
      for (const id of group) cut.set(id, { max, head: h });
      return;
    }
  }
  for (const id of group) cut.set(id, { max: max + 4, head: null });
}
