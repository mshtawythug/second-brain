/* What started a note open, read by inspector.js openNote when it begins: had
   the user done anything yet, and is this open the user's own action on the
   vault tree. Both are judged from input events, not from where focus is. */

/* Keyboard focus moves to a note's title when it opens, but never for an open
   made before the user did anything (boot, a `?id=` deep link): script focus
   with no prior input counts as :focus-visible and would paint a ring on load.
   The page's first pointer or key press is that test; userActivation is not
   (automation and some navigations report it set at load). */
let userHasActed = false;
for (const type of ["pointerdown", "keydown"]) {
  window.addEventListener(type, () => { userHasActed = true; }, { capture: true, once: true });
}

export function hasUserActed() {
  return userHasActed;
}

/* True while the user's own click, Enter or Space on something in #tree is
   being handled: tree.js opens a note synchronously inside that event. An open
   is a tree open only then. "Focus was in the tree" is not enough: a palette
   pick closes its dialog, which returns focus to a tree item, and only then
   opens (#190 design). Reset on a task, not a microtask: microtasks run
   between listeners, so one would reset it before tree.js's own handler. */
let treeTrigger = false;
for (const type of ["click", "keydown"]) {
  window.addEventListener(type, (event) => {
    if (type === "keydown" && event.key !== "Enter" && event.key !== " ") return;
    if (!event.target?.closest?.("#tree")) return;
    treeTrigger = true;
    setTimeout(() => { treeTrigger = false; }, 0);
  }, { capture: true });
}

export function isTreeOpen() {
  return treeTrigger;
}
