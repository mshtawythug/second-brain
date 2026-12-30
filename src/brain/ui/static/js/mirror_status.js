/* An ingested document can commit before its managed vault copy. Never pass a
   failed write back to saveNote or use generic Replace for these outcomes. */
import { api } from "/static/js/api.js";
import { el, toast } from "/static/js/dom.js";
import { dispatch, hasUnsavedDraft, state } from "/static/js/store.js";
import * as refresh from "/static/js/note_refresh.js";

const messages = new Map([
  ["mirror_conflict", "The vault copy changed. Review both versions before trying again."],
  ["mirror_unavailable", "Mirror protection is unavailable. Ask the operator to check the installation."],
  ["mirror_pending", "Saved to the database. The vault copy is still pending."],
  ["retry_changed", "The vault copy could not be verified. Check the current version before retrying."],
]);

export function blocked(note) {
  return Boolean(note?.mirror_pending || note?.mirrorIssue);
}

export function report(error, note, { submitted, deleting = false } = {}) {
  if (!messages.has(error.code)) return false;
  if (deleting && error.code === "mirror_pending") {
    refresh.unavailable("delete_pending");
    return true;
  }
  const pending = error.code === "mirror_pending";
  const patch = { ...note, mirrorIssue: error.code };
  if (pending && submitted !== undefined) patch.mirrorSubmitted = submitted;
  dispatch({ note: patch, saveStatus: hasUnsavedDraft() ? "dirty" : "error" });
  if (pending) refresh.requestRefresh();
  return true;
}

function eligible(note) {
  return note.mirror_pending === true && !note.mirrorIssue && !note.withheld
    && note.tier === "ingested" && note.editable === true && state.health?.read_only === false
    && typeof note.mirror_token === "string" && /^[a-f0-9]{32}$/.test(note.mirror_token);
}

function retired(note, button) {
  return !button.isConnected || state.note !== note || refresh.busy() || !refresh.visible();
}

async function retry(note, button, ask) {
  if (retired(note, button) || !eligible(note)) return;
  const view = refresh.viewVersion();
  const accepted = await ask({
    title: "Retry the vault copy?",
    text: "Copy the saved database version only if the vault file still matches. Unsaved edits stay here.",
    okLabel: "Retry vault copy",
    gateOnTitle: false,
  });
  if (!accepted || retired(note, button) || !eligible(note) || view !== refresh.viewVersion()) return;
  const ticket = refresh.start(note.id);
  button.setAttribute("aria-busy", "true");
  const valid = () => refresh.current(ticket) && state.note === note;
  try {
    const fresh = await api("/api/notes/" + encodeURIComponent(note.id) + "/mirror/retry", {
      method: "POST", body: { mirror_token: note.mirror_token }, cache: "no-store",
    });
    if (!valid()) return;
    if (!refresh.visible() || view !== refresh.viewVersion()) {
      refresh.requestRefresh();
      return;
    }
    if (!refresh.matches(fresh, note.id) || !fresh.editable || fresh.tier !== "ingested") {
      refresh.unavailable(403);
      return;
    }
    if (blocked(fresh) || fresh.mirror_token !== undefined) {
      requireCheck(note);
      return;
    }
    refresh.apply(fresh);
    toast("Vault copy verified");
  } catch (error) {
    if (!valid()) return;
    if ([403, 404].includes(error.status)) {
      refresh.unavailable(error.status);
      return;
    }
    requireCheck(note);
  } finally {
    button.removeAttribute("aria-busy");
    refresh.finish(ticket);
  }
}

// The generation could have changed even if the connection simply dropped.
function requireCheck(note) {
  const next = { ...note, mirrorIssue: "retry_changed" };
  delete next.mirror_token;
  dispatch({ note: next });
}

function control(css, label, callback) {
  const button = el("button", "ghost-btn refresh-control " + css, label);
  button.type = "button";
  button.addEventListener("click", () => callback(button));
  return button;
}

export function render(head, note, ask) {
  if (note.withheld) return;
  const panel = el("div", "note-refresh mirror-status");
  const message = el("p", "", messages.get(note.mirrorIssue || "mirror_pending"));
  message.setAttribute("role", "status");
  panel.appendChild(message);
  panel.appendChild(control("mirror-review", "Check database", button => {
    if (!retired(note, button)) refresh.reviewMirror();
  }));
  if (eligible(note)) {
    panel.appendChild(control("mirror-retry", "Retry vault copy", button => retry(note, button, ask)));
  }
  head.appendChild(panel);
}
