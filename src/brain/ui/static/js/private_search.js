/* Only an affirmative server capability permits an opt-in. This preference is
   local to the origin, independent of note URLs, filters and browser history.
   A missing capability also keeps old and network servers' requests unchanged. */
import { $, el, switchInput } from "/static/js/dom.js";

const KEY = "brain-ui-hide-confidential";
// Pending until health resolves. Null preserves a legacy server's protocol.
let mode;
const listeners = new Set();

export function onPrivateSearchChange(fn) { listeners.add(fn); }

export function privateSearchMode() { return mode; }

export function wirePrivateSearch(health) {
  if (!health) {
    // A failed probe must not replay even a stored public search without a
    // constraint. Retrying via reload will negotiate the capability again.
    mode = "0";
    return;
  }
  if (health.private_search_available !== true || health.read_only || health.demo) {
    mode = null;
    return;
  }
  const label = el("label", "search-privacy-control");
  const toggle = switchInput();
  toggle.id = "hide-confidential";
  toggle.autocomplete = "off";
  label.append(toggle, "Hide confidential results");
  const warning = el("span");
  warning.id = "search-privacy-warning";
  warning.setAttribute("role", "status");
  const localOnly = "Setting applies to this tab only.";

  function apply(hidden) {
    toggle.checked = hidden;
    const next = hidden ? "0" : "1";
    if (mode === next) return;
    const initial = mode === undefined;
    mode = next;
    // A remembered upload can finish while the health response is pending.
    for (const fn of listeners) fn(initial);
  }

  function restore() {
    let hidden = true;
    try {
      const stored = localStorage.getItem(KEY);
      // First visit defaults to inclusion. Never unhide an active tab on
      // removal of the preference or on an unfamiliar stored value.
      hidden = stored === null ? mode === "0" : stored !== "0";
    }
    catch (error) { warning.textContent = localOnly; }
    apply(hidden);
  }

  restore();
  $("search-privacy").append(label, warning);
  toggle.addEventListener("change", () => {
    try {
      localStorage.setItem(KEY, toggle.checked ? "1" : "0");
      warning.textContent = "";
    } catch (error) { warning.textContent = localOnly; }
    apply(toggle.checked);
  });
  window.addEventListener("storage", (event) => {
    if (event.key === KEY || event.key === null) restore();
  });
  window.addEventListener("pageshow", (event) => { if (event.persisted) restore(); });
}
