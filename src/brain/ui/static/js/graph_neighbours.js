/* Local additions get a short, deterministic settle. The existing nodes
   are fixed obstacles for this pass only. Their drag pins stay untouched. */
import { forceCollide, forceSimulation } from "/static/vendor/d3-force.js";

export function settleNeighbours(nodes, target, addedIds) {
  if (!addedIds.length) return;
  const parent = nodes.get(target);
  const additions = new Set(addedIds);
  const points = [];
  for (const n of nodes.values()) {
    if (!additions.has(n.id)) points.push({ fx: n.x, fy: n.y, r: n.r });
  }
  [...addedIds].sort().forEach((id, i) => {
    const n = nodes.get(id);
    const radius = parent.r + n.r + 25 * Math.sqrt(i + 1);
    const angle = i * Math.PI * (3 - Math.sqrt(5));
    n.x = parent.x + Math.cos(angle) * radius;
    n.y = parent.y + Math.sin(angle) * radius;
    points.push(n);
  });
  forceSimulation(points).stop().force("avoid", forceCollide(d => d.r + 5)).tick(16);
}
