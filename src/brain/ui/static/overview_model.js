/* GS-03. Project the current visible drawing. Membership comes from the server.
   Visible counts, links and filtered hub titles come from the drawing itself.
   No DOM, requests, persistence or force simulation. */
const groupKey = (id) => "group:" + id;
const cmp = (a, b) => a < b ? -1 : a > b ? 1 : 0;

/* Reject the optional extension as a unit. Old or inconsistent payloads can
   still draw ordinary notes. Never treat a group key as a note ID. */
export function communitiesOf(payload) {
  const rows = payload.communities;
  if (payload.root || (payload.scope && payload.scope !== "all")
      || !Array.isArray(rows) || !rows.length || rows.length > payload.nodes.length) return null;
  const valid = (id) => Number.isInteger(id) && id >= 0 && id < rows.length;
  const ids = new Map();
  const sizes = new Array(rows.length).fill(0);
  for (const n of payload.nodes) {
    if (!n || typeof n.id !== "string" || !n.id || /^(group|tag):/.test(n.id)
        || ids.has(n.id) || (n.community !== null && !valid(n.community))) return null;
    ids.set(n.id, n.community);
    if (n.community !== null) sizes[n.community]++;
  }
  for (const [i, g] of rows.entries()) {
    if (!g || i !== g.id || !sizes[i] || sizes[i] !== g.size
        || !Array.isArray(g.hub_ids) || g.hub_ids.length !== Math.min(2, g.size)
        || new Set(g.hub_ids).size !== g.hub_ids.length || g.hub_ids.some(id => ids.get(id) !== i)
        || !Array.isArray(g.edge_counts)) return null;
    const targets = new Set();
    for (const e of g.edge_counts) {
      if (!e || !valid(e.to) || e.to === i || targets.has(e.to)
          || !Number.isSafeInteger(e.n) || e.n <= 0) return null;
      targets.add(e.to);
    }
  }
  return rows;
}

/* Numeric IDs are local to a response. Recover expansion only when the
   complete membership still matches, even if the current chips hide notes. */
function membersByGroup(graph) {
  const lists = (graph?.communities || []).map(() => []);
  if (lists.length) {
    for (const n of graph.nodes) if (n.community !== null) lists[n.community].push(n.id);
    for (const list of lists) list.sort(cmp);
  }
  return lists;
}

export function reconcile(previous, next, expanded) {
  const old = membersByGroup(previous);
  const keep = new Set();
  for (const id of expanded) if (old[id]) keep.add(JSON.stringify(old[id]));
  const result = new Set();
  membersByGroup(next).forEach((list, id) => {
    if (keep.has(JSON.stringify(list))) result.add(id);
  });
  return result;
}

function visibleGroups(graph, shown, expanded) {
  if (!graph.communities) return [];
  const buckets = graph.communities.map(() => []);
  const neighbours = new Map();
  for (const n of shown.nodes) {
    if (n.tier === "tag") continue;
    neighbours.set(n.id, new Set());
    if (n.community !== null) buckets[n.community].push(n);
  }
  for (const e of shown.edges) {
    if (e.kind === "tag") continue;
    neighbours.get(e.src).add(e.dst);
    neighbours.get(e.dst).add(e.src);
  }
  const filtered = neighbours.size !== graph.nodes.length;
  const groups = [];
  const labels = new Set(), duplicates = new Set();
  for (const [id, members] of buckets.entries()) {
    const size = members.length;
    if (!size) continue;
    const hubId = filtered ? members.reduce((a, b) => {
      const diff = neighbours.get(a.id).size - neighbours.get(b.id).size;
      return diff > 0 || (diff === 0 && a.id < b.id) ? a : b;
    }).id : graph.communities[id].hub_ids[0];
    const title = graph.byId.get(hubId).title + (size > 1 ? " +" + (size - 1) : "");
    if (labels.has(title)) duplicates.add(title);
    labels.add(title);
    groups.push({ id, key: groupKey(id), size, title, hubId, members,
      connections: 0, expanded: expanded.has(id) });
  }
  for (const g of groups) if (duplicates.has(g.title)) g.title += " · Group " + (g.id + 1);
  return groups.sort((a, b) => b.size - a.size || a.id - b.id);
}

export function project(graph, shown, expanded = new Set()) {
  const groups = visibleGroups(graph, shown, expanded);
  const owner = new Map();
  for (const g of groups) for (const n of g.members) owner.set(n.id, g);
  const representative = new Map();
  const nodes = [];
  for (const n of shown.nodes) {
    const g = owner.get(n.id);
    const collapsed = g && !g.expanded;
    if (n.tier !== "tag") representative.set(n.id, collapsed ? g.key : n.id);
    if (!collapsed) nodes.push(n);
  }
  const edges = [];
  const pairs = new Map();
  for (const e of shown.edges) {
    const a = owner.get(e.src), b = owner.get(e.dst);
    const tag = e.kind === "tag";
    if (!tag && a !== b) {
      if (a) a.connections++;
      if (b) b.connections++;
    }
    let src = representative.get(e.src);
    let dst = tag ? e.dst : representative.get(e.dst);
    if (src === dst) continue;
    if (!tag && src === e.src && dst === e.dst) {
      edges.push(e);
      continue;
    }
    // Tag links keep their note-to-tag orientation and focus-only flag.
    // Each directed document link crossing the boundary contributes once.
    if (!tag && src > dst) [src, dst] = [dst, src];
    if (!pairs.has(src)) pairs.set(src, new Map());
    const targets = pairs.get(src);
    if (!targets.has(dst)) {
      const edge = tag ? { src, dst, kind: "tag", collapsed: e.collapsed, count: 0 }
        : { src, dst, kind: "group", count: 0, writtenCount: 0, derivedCount: 0 };
      targets.set(dst, edge);
      edges.push(edge);
    }
    const crossing = targets.get(dst);
    crossing.count++;
    if (!tag) {
      if (e.kind === "derived") crossing.derivedCount++;
      else crossing.writtenCount++;
    }
  }
  for (const g of groups) if (!g.expanded) {
    nodes.push({ id: g.key, tier: "group", community: g.id, title: g.title, size: g.size,
      connections: g.connections, source: null, tags: [], date: null });
  }
  return { nodes, edges, byId: new Map(nodes.map(n => [n.id, n])), groups, representative };
}

/* Fixed slots from the full graph keep surviving notes stationary under
   filtering. Each ring has six more slots than the last. Members spread
   locally around a group's anchor, with the first slot exactly at its centre. */
function slot(index, spacing) {
  if (!index) return { x: 0, y: 0 };
  const ring = Math.ceil((Math.sqrt(1 + 4 * index / 3) - 1) / 2);
  const theta = Math.PI * (index - 1 - 3 * ring * (ring - 1)) / (3 * ring) + ring * 0.37;
  return { x: spacing * ring * Math.cos(theta), y: spacing * ring * Math.sin(theta) };
}

const MEMBER_STEP = 56;

export function place(graph, projection, previous = new Map()) {
  const result = new Map();
  const slots = membersByGroup(graph);
  const large = slots.reduce((n, list) => Math.max(n, list.length), 1);
  const pitch = 2 * MEMBER_STEP * Math.ceil(Math.sqrt(large / 3)) + 120;
  for (const g of projection.groups) {
    const members = slots[g.id];
    let anchor = previous.get(g.key);
    if (!anchor) {
      const i = members.findIndex(id => previous.has(id));
      if (i !== -1) {
        const prior = previous.get(members[i]), delta = slot(i, MEMBER_STEP);
        anchor = { x: prior.x - delta.x, y: prior.y - delta.y };
      } else anchor = slot(g.id, pitch);
    }
    if (!g.expanded) {
      result.set(g.key, { x: anchor.x, y: anchor.y });
      continue;
    }
    members.forEach((id, i) => {
      if (!projection.byId.has(id)) return;
      const prior = previous.get(id), delta = slot(i, MEMBER_STEP);
      result.set(id, prior ? { x: prior.x, y: prior.y }
        : { x: anchor.x + delta.x, y: anchor.y + delta.y });
    });
  }
  // Put isolates and tags in separate outer rings, independent of expansion.
  const radius = pitch * (Math.ceil(Math.sqrt(slots.length / 3)) + 0.75);
  // Allocate slots even for hidden notes. Otherwise restoring a tag or an
  // isolate could put it directly on top of a retained neighbour.
  const peripheral = graph.nodes.filter(n => n.community == null).map(n => n.id).sort(cmp);
  if (projection.nodes.some(n => n.tier === "tag")) {
    const tags = new Set();
    for (const n of graph.nodes) for (const tag of n.tags) tags.add("tag:" + tag);
    for (const id of [...tags].sort(cmp)) peripheral.push(id);
  }
  let index = 0, r = radius;
  for (const id of peripheral) {
    const capacity = Math.max(1, Math.floor(2 * Math.PI * r / MEMBER_STEP));
    if (index >= capacity) { r += MEMBER_STEP; index = 0; }
    const theta = 2 * Math.PI * index++ / capacity;
    if (!projection.byId.has(id)) continue;
    const p = previous.get(id);
    result.set(id, p ? { x: p.x, y: p.y } : { x: r * Math.cos(theta), y: r * Math.sin(theta) });
  }
  return result;
}
