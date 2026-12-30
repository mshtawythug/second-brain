/* graph_input.js — pointer, wheel, pinch and keyboard input for a graph view
 * (U2-02, spec §2.4, §2.6; ruling G3: hand-written, no d3-zoom / d3-drag).
 *
 * wireInput(host, canvas, handlers) translates raw events into the view's
 * verbs and knows nothing about drawing:
 *   hover(id, x, y) / leave()        pointer over a node, hit-tested per frame
 *   pan(dx, dy) / zoomAt(f, x, y)    background drag, wheel, pinch
 *   drag(id, x, y, phase)            "start" | "move" | "end"
 *   open(id) / select(id, x, y)      a click opens; a touch tap selects
 *   keyboard(action) → handled?      arrows, ] [, Enter, + -, 0, Escape
 *
 * CLICK VERSUS DRAG (GI:1797-1842): a press that moves 4 px or more, or lasts
 * 500 ms or longer, is a drag and never opens the note. A plain wheel zooms
 * unless `wheelNeedsModifier` (the rail card, PR-U), where only ⌘/Ctrl+wheel
 * zooms and a plain wheel scrolls the column.
 */

const DRAG_PX = 4;
const CLICK_MS = 500;
const WHEEL_RATE = 0.002;
const KEY_ZOOM = 1.25;
const DIRECTIONS = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" };

export function wireInput(host, canvas, h) {
  const pointers = new Map();
  let press = null;          /* { id, x, y, t, dragging, pointerType } */
  let pinch = null;          /* { dist } */
  let hoverFrame = 0;
  let lastMove = null;

  const local = (event) => {
    const rect = canvas.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  };

  function onDown(event) {
    if (event.button !== 0 && event.pointerType === "mouse") return;
    const p = local(event);
    pointers.set(event.pointerId, p);
    canvas.setPointerCapture(event.pointerId);
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { dist: Math.hypot(a.x - b.x, a.y - b.y) };
      if (press && press.dragging && press.id) h.drag(press.id, p.x, p.y, "end");
      press = null;
      return;
    }
    press = { id: h.hitTest(p.x, p.y), x: p.x, y: p.y, lastX: p.x, lastY: p.y,
      t: performance.now(), dragging: false, pointerType: event.pointerType };
    host.focus({ preventScroll: true });
  }

  function onMove(event) {
    const p = local(event);
    if (pointers.has(event.pointerId)) pointers.set(event.pointerId, p);
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (pinch.dist > 0) h.zoomAt(dist / pinch.dist, (a.x + b.x) / 2, (a.y + b.y) / 2);
      pinch.dist = dist;
      return;
    }
    if (!press) { scheduleHover(p); return; }
    const moved = Math.hypot(p.x - press.x, p.y - press.y);
    if (press.id) {
      if (!press.dragging && moved >= DRAG_PX) {
        press.dragging = true;
        h.drag(press.id, p.x, p.y, "start");
      }
      if (press.dragging) h.drag(press.id, p.x, p.y, "move");
    } else if (press.dragging || moved >= DRAG_PX) {
      press.dragging = true;
      h.pan(p.x - press.lastX, p.y - press.lastY);
    }
    press.lastX = p.x; press.lastY = p.y;
  }

  function onUp(event) {
    pointers.delete(event.pointerId);
    if (pinch) { if (pointers.size < 2) pinch = null; return; }
    if (!press) return;
    const p = local(event);
    const done = press;
    press = null;
    if (done.dragging) {
      if (done.id) h.drag(done.id, p.x, p.y, "end");
      return;
    }
    const quick = performance.now() - done.t < CLICK_MS;
    const still = Math.hypot(p.x - done.x, p.y - done.y) < DRAG_PX;
    if (!quick || !still) return;
    if (done.pointerType === "touch" || done.pointerType === "pen" || (event.shiftKey && h.shiftSelect?.())) {
      h.select(done.id, p.x, p.y);
    } else if (done.id) {
      h.open(done.id);
    }
  }

  function onCancel(event) {
    pointers.delete(event.pointerId);
    if (press && press.dragging && press.id) h.drag(press.id, press.lastX, press.lastY, "end");
    press = null; pinch = null;
  }

  /* Hit-testing is throttled to one per animation frame. */
  function scheduleHover(p) {
    lastMove = p;
    if (hoverFrame) return;
    hoverFrame = requestAnimationFrame(() => {
      hoverFrame = 0;
      if (lastMove) h.hover(h.hitTest(lastMove.x, lastMove.y), lastMove.x, lastMove.y);
    });
  }

  function onLeave() {
    if (press) return;
    cancelAnimationFrame(hoverFrame); hoverFrame = 0; lastMove = null;
    h.leave();
  }

  function onWheel(event) {
    if (h.wheelNeedsModifier && !(event.metaKey || event.ctrlKey)) return;
    event.preventDefault();
    const p = local(event);
    const delta = event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
    h.zoomAt(Math.exp(-delta * WHEEL_RATE), p.x, p.y);
  }

  function onKey(event) {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    let action = null;
    if (DIRECTIONS[event.key]) action = { type: "move", direction: DIRECTIONS[event.key] };
    else if (event.key === "]") action = { type: "cycle", step: 1 };
    else if (event.key === "[") action = { type: "cycle", step: -1 };
    else if (event.key === "Backspace" || (event.key === "Enter" && event.shiftKey)) {
      action = { type: "collapse" };
    } else if (event.key === "Enter") action = { type: "open" };
    else if (event.key === "+" || event.key === "=") action = { type: "zoom", factor: KEY_ZOOM };
    else if (event.key === "-" || event.key === "_") action = { type: "zoom", factor: 1 / KEY_ZOOM };
    else if (event.key === "0") action = { type: "fit" };
    if (action && h.keyboard(action)) { event.preventDefault(); event.stopPropagation(); }
  }

  canvas.addEventListener("pointerdown", onDown);
  canvas.addEventListener("pointermove", onMove);
  canvas.addEventListener("pointerup", onUp);
  canvas.addEventListener("pointercancel", onCancel);
  canvas.addEventListener("pointerleave", onLeave);
  canvas.addEventListener("wheel", onWheel, { passive: false });
  host.addEventListener("keydown", onKey);

  return {
    destroy() {
      cancelAnimationFrame(hoverFrame);
      canvas.removeEventListener("pointerdown", onDown);
      canvas.removeEventListener("pointermove", onMove);
      canvas.removeEventListener("pointerup", onUp);
      canvas.removeEventListener("pointercancel", onCancel);
      canvas.removeEventListener("pointerleave", onLeave);
      canvas.removeEventListener("wheel", onWheel);
      host.removeEventListener("keydown", onKey);
    },
  };
}
