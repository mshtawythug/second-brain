/* Draw leader lines under the entire text layer. Coordinates, text sizes
   and halo thickness are in canvas-local CSS pixels at every pixel ratio. */
/* The --paper halo behind a label drawn outside its node: wide enough that a lit
   edge crossing the text does not show through it (design review m6). */
const HALO_PX = 4;

export function paintLabels(ctx, host, s, fade) {
  const alpha = label => label.alpha *
    (s.search?.matches && !s.search.matches.has(label.id) ? fade : 1);
  ctx.lineWidth = 1;
  ctx.strokeStyle = s.colours["--ink-muted"];
  for (const label of s.labels) {
    if (!label.leader) continue;
    const { x0, y0, x1, y1 } = label.leader;
    ctx.globalAlpha = alpha(label);
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();
  }
  const family = getComputedStyle(host).fontFamily;
  ctx.lineJoin = "round";
  for (const label of s.labels) {
    ctx.globalAlpha = alpha(label);
    /* The lens subject: bold, one step larger (labelPlan) and in --accent, the
       ring's colour, so the ring and its name read as one object. */
    /* Drawn at the weight labelPlan measured it at (GS-00b). */
    ctx.font = `${label.weight} ${label.size}px ${family}`;
    ctx.textAlign = "center";
    ctx.textBaseline = label.inside ? "middle" : "top";
    /* Outside: --ink on a --paper halo. Inside a node: no halo (it smeared the
       text over the fill), in the ink with the best contrast on that fill. */
    label.halo = !label.inside;
    label.drawnInk = label.inside ? label.ink : label.subject ? "--accent" : "--ink";
    label.haloWidth = label.halo ? HALO_PX : 0;
    if (label.halo) {
      ctx.lineWidth = HALO_PX;
      ctx.strokeStyle = s.colours["--paper"];
      ctx.strokeText(label.text, label.x, label.y);
    }
    ctx.fillStyle = s.colours[label.drawnInk];
    ctx.fillText(label.text, label.x, label.y);
  }
}

export function strokeState(s, e, focus) {
  const active = s.hoveredId || (s.config.linkChoices && focus);
  if (active) return e.src === active || e.dst === active ? "active" : "dim";
  if (s.search && s.search.matches) {
    return s.search.matches.has(e.src) && s.search.matches.has(e.dst) ? "on" : "dim";
  }
  if (focus) return e.src === focus || e.dst === focus ? "active" : "dim";
  /* A lens that dims nothing (Overview with no selection) lights nothing out of
     the crowd: its edges are "on", thinned by density like Global's. */
  /* A capped lens (§2.7) draws the derived links it keeps "strong" and leaves the
     rest lit at the density alpha ("on"); its written links stay "lens". */
  if (s.lens && s.lens.dims) {
    if (!s.lens.edge(e)) return "dim";
    if (!s.lens.strong || e.kind !== "derived") return "lens";
    return s.lens.strong(e) ? "strong" : "on";
  }
  if (s.lens) return s.lens.edge(e) ? "on" : "dim";
  return "on";
}
