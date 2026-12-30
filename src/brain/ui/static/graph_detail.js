/* GS-04: label the Overview relative to its fitted camera. All measurements
   are CSS pixels local to the canvas. The reported text box excludes the
   two-pixel stroke on each side, but every collision check includes it. */
import { discGrid, graphemes, truncateMiddle } from "/static/graph_labels.js";

const HALO = 2;
const clamp = (x, lo, hi) => Math.max(lo, Math.min(x, hi));
const overlaps = (a,b) => a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0;
const compare = (a,b) => a < b ? -1 : a > b ? 1 : 0;

/* For families of long titles, keep the differing words and a neighbouring
   word for context. The short form changes only painted text. Full titles
   still identify every group for navigation, focus and List. */
function compactTitles(nodes, limit, fits = () => true) {
  const parts = nodes.map(n => {
    const tail = n.title.match(/(?: \+\d+)?(?: · Group \d+)?$/)[0];
    const stem = n.title.slice(0, n.title.length - tail.length);
    return { n, tail, stem, words: stem.split(/\s+/) };
  });
  const frequencies = new Map();
  for (const { words } of parts) for (const word of new Set(words)) {
    frequencies.set(word, (frequencies.get(word) || 0) + 1);
  }
  const titles = new Map(), seen = new Set(), next = new Map();
  for (let { n, tail, stem, words } of parts) {
    const room = Math.max(7, limit - tail.length);
    let text = stem;
    if (graphemes(text).length > room) {
      const unique = words.findIndex(w => frequencies.get(w) === 1);
      if (unique >= 0 && words.length > 1) {
        const word = words[unique];
        const pair = unique ? words[unique - 1] + " " + word : word + " " + words[1];
        text = graphemes(pair).length <= room ? pair : word;
      }
      text = truncateMiddle(text, room);
    }
    // Crowded phone layouts can run out of room with wider system fonts.
    // For a numbered title retain its entire identifying number and count.
    // First close whitespace, then abbreviate the word if still necessary.
    if (!fits(text + tail)) {
      const numbered = /^(\p{L}+) (\d+)$/u.exec(text);
      if (numbered) {
        const [, word, number] = numbered;
        tail = tail.trimStart();
        text = word + number;
        const prefix = graphemes(word);
        if (prefix.length > 3 && !fits(text + tail)) {
          text = prefix.slice(0, 2).join("") + "." + number;
        }
      }
    }
    if (seen.has(text + tail)) {
      const base = text;
      let number = next.get(base + tail) || 2;
      while (seen.has(text + tail)) text = base + " · " + number++;
      next.set(base + tail, number);
    }
    titles.set(n.id, text + tail);
    seen.add(text + tail);
  }
  return titles;
}

function candidate(s, p, width, size, dx, dy) {
  const margin = HALO;
  const x0 = clamp(p.x + dx - width / 2, margin, s.width - width - margin);
  const lane = size + HALO * 2 + 0.1;
  const y = p.y + dy - size / 2;
  const y0 = clamp(s.pack ? Math.round((y - margin) / lane) * lane + margin : y,
    margin, s.height - size - margin);
  const bounds = { x0:x0-HALO, y0:y0-HALO, x1:x0+width+HALO, y1:y0+size+HALO };
  if (s.boxes.some(b => overlaps(b, bounds)) || s.discs.hits(bounds, null)) return null;
  const x = x0 + width / 2;
  const endX = clamp(p.x, x0, x0 + width), endY = clamp(p.y, y0, y0 + size);
  const distance = Math.hypot(endX - p.x, endY - p.y);
  const box = { x, y:y0, x0, y0, x1:x0+width, y1:y0+size };
  if (distance > p.r + 2.5) {
    const f = p.r / distance;
    box.leader = { x0:p.x+(endX-p.x)*f, y0:p.y+(endY-p.y)*f, x1:endX, y1:endY };
  }
  s.boxes.push(bounds);
  return box;
}

function findSlot(s, p, width, size, priority) {
  if (width + 2 * HALO + 2 > s.width || size + 2 * HALO + 2 > s.height) return null;
  const gap = p.r + HALO + 1, y = size / 2 + gap, x = width / 2 + gap;
  for (const dx of [0,-width*.35,width*.35]) {
    for (const dy of [y,-y]) {
      const box = candidate(s,p,width,size,dx,dy);
      if (box) return box;
    }
  }
  if (!priority) return null;
  for (const dx of [-x,x]) {
    const box = candidate(s,p,width,size,dx,0);
    if (box) return box;
  }
  // Bound the search radius and work per group. Try the nearest empty
  // positions first so a leader remains short even on a phone.
  for (let step=1; step<=20; step++) {
    for (let i=-step; i<=step; i++) {
      for (const sign of [-1,1]) {
        const dy = sign * (y + 4 * (step-Math.abs(i)));
        const box = candidate(s,p,width,size,6*i,dy);
        if (box) return box;
      }
    }
  }
  return null;
}

export function overviewLabels(input) {
  const { nodes, width, height, overview, measure, k } = input;
  if (!(width > 0 && height > 0 && overview.fitZoom > 0)) return [];
  // Focus and selection add an outer ring at r + 3 with a 3px stroke.
  const rings = new Set([input.focusedId, input.selectedId].filter(Boolean));
  const positions = rings.size ? new Map(input.positions) : input.positions;
  for (const id of rings) {
    const p = positions.get(id);
    if (p) positions.set(id, { ...p, r: p.r + 4.5 });
  }
  const ratio = k / overview.fitZoom;
  const active = new Set([input.hoveredId,input.focusedId,input.selectedId].filter(Boolean));
  const count = n => input.degree?.get(n.id) || 0;
  const rank = n => active.has(n.id) ? 0 : n.tier === "group" ? 1 : 2;
  const items = nodes.filter(n => {
    const p = positions.get(n.id);
    return p && p.x>=0 && p.x<=width && p.y>=0 && p.y<=height && (rank(n)<2 || ratio>1.15);
  }).sort((a,b) => rank(a)-rank(b) || (b.size||count(b))-(a.size||count(a)) || compare(a.id,b.id));
  const groups = items.filter(n => n.tier === "group");
  const dense = width < 460 && groups.length > 16;
  const hubSize = dense && width < 360 ? 11 : width >= 600 ? 14 : 12;
  const s = { width, height, boxes:[...(overview.obstacles || [])], discs:discGrid(nodes,positions),
    pack: dense };
  // Aim for four title columns. A shallow viewport has fewer lanes, so
  // shorten the available span there before sacrificing a whole label.
  const span = Math.min(width / 4, height / 4 - 2 * HALO);
  const compact = compactTitles(groups, width < 600 ? 13 : 21,
    text => !dense || measure(text, hubSize, 600) <= span);
  const titles = compactTitles(items.filter(n => n.tier !== "group"), 24);
  const labels = [];
  let members = 0;
  const cap = Math.min(200, Math.floor(width * height / 1900));
  const detail = clamp((ratio - 1.15) / 2, 0, 1);
  const budget = Math.ceil(Math.min(cap, items.length-groups.length) * detail);
  for (const n of items) {
    const p = positions.get(n.id);
    const hub = n.tier === "group";
    const full = active.has(n.id);
    if (!hub && !full && members >= budget) break;
    const size = hub ? hubSize : 12;
    const weight = hub || full ? 600 : 400;
    const short = hub ? compact.get(n.id) : titles.get(n.id);
    const options = full || (hub && groups.length <= 8) ? [n.title, short] : [short];
    for (const text of new Set(options)) {
      const box = findSlot(s,p,measure(text,size,weight),size,hub || full);
      if (!box) continue;
      const alpha = hub || full ? 1 : Math.min(1, detail * 3);
      labels.push({id:n.id, text, size, weight, hub, alpha, inside:false, ...box});
      if (!hub && !full) members++;
      break;
    }
  }
  return labels;
}
