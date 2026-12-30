/* A note selection has a lifetime, even when the same ID is opened twice.
   Background GETs are independent of both watcher status and search opens. */
import { api } from "/static/js/api.js";
import { $ } from "/static/js/dom.js";
import { bumpNoteRevision, dispatch, hasUnsavedDraft, state } from "/static/js/store.js";
import { clearNoteAnnounce } from "/static/js/note_announce.js";

let generation = 0;
let view = 0;
let operation = null;
let dialog = false;
let scheduled = false;
let timer;
let reading;
let openRead;
let savedBase;

export function selection() { return { id: state.selectedId, version: generation }; }

// The server resolves prefixes against the dashed lowercase UUID text.
const UUID = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
export function canonical(id) {
  const lower = id.toLowerCase();
  if (UUID.test(lower)) return lower;
  if (!/^[0-9a-f]{6,32}$/.test(lower)) return id;
  return [lower.slice(0, 8), lower.slice(8, 12), lower.slice(12, 16),
    lower.slice(16, 20), lower.slice(20)].filter(Boolean).join("-");
}

export function resolves(id, found) {
  return found === id || (typeof found === "string" && UUID.test(found)
    && id.length >= 6 && found.startsWith(id));
}

export function current(ticket) {
  return ticket.version === generation && ticket.id === state.selectedId;
}

function cancelRead() {
  clearTimeout(timer);
  reading?.abort();
  reading = null;
}

export function retireNote() {
  generation++;
  cancelRead();
  openRead?.abort();
  openRead = operation = savedBase = null;
  scheduled = false;
  clearNoteAnnounce();
}

export function start(id, opening = false) {
  if (opening) retireNote();
  else {
    if (reading) scheduled = true;
    cancelRead();
  }
  if (opening) openRead = new AbortController();
  operation = { id, version: ++generation, signal: openRead?.signal };
  return operation;
}

export function busy() { return Boolean(operation); }

export function finish(ticket) {
  if (ticket !== operation) return;
  operation = openRead = null;
  queue();
}

export function holdDialog(value) {
  dialog = value;
  if (value && reading) {
    scheduled = true;
    cancelRead();
  }
  if (!value) queue();
}

// Detect a trip away and back even if a confirmation or retry spans both.
export function viewVersion() { return view; }

export function visible() {
  return !document.hidden && document.body.dataset.tab === "notes";
}

function queue() {
  if (!scheduled || dialog || operation || reading || !visible()) return;
  clearTimeout(timer);
  timer = setTimeout(check, 60);
}

export function requestRefresh() {
  if (!visible()) {
    view++;
    cancelRead();
    return;
  }
  if (!state.selectedId) return;
  scheduled = true;
  queue();
}

export function wireRefresh() {
  window.addEventListener("focus", requestRefresh);
  window.addEventListener("pageshow", requestRefresh);
  window.addEventListener("pagehide", () => { view++; cancelRead(); });
  document.addEventListener("visibilitychange", requestRefresh);
  let tab = document.body.dataset.tab;
  for (const button of document.querySelectorAll(".tab")) {
    button.addEventListener("click", () => {
      const next = document.body.dataset.tab;
      if (next !== tab) requestRefresh();
      tab = next;
    });
  }
}

function rememberPosition() {
  const host = $("inspector");
  const scroll = host.scrollTop;
  const body = host.querySelector(".note-body");
  const offset = body?.scrollTop;
  const title = host.querySelector(".note-title") === document.activeElement;
  return () => {
    host.scrollTop = scroll;
    if (offset) host.querySelector(".note-body")?.scrollTo(0, offset);
    if (title) host.querySelector(".note-title")?.focus({ preventScroll: true });
  };
}

function reasonFor(status) {
  if (status === "delete_pending") {
    return "Deleted from the database. Ask the operator to check the remaining vault copy.";
  }
  if (status === "sync_failed") {
    return "The file was written but sync could not be verified. Check the file and run brain vault sync.";
  }
  if (status === 404 || status === 409) {
    return "This note may have moved or changed. Check the file and run brain vault sync.";
  }
  if (status === 403) return "This note is no longer available here.";
  return "Couldn’t check this note. Check your connection and try again.";
}

export function unavailable(status) {
  const id = state.selectedId;
  if (!id) return;
  const recovery = hasUnsavedDraft();
  const reason = reasonFor(status);
  if (state.note?.blocked === reason && state.note.recovery === recovery) return;
  if (!state.note?.blocked) savedBase = recovery ? state.note?.body_hash : null;
  clearNoteAnnounce();
  bumpNoteRevision(id, { external: true });
  dispatch({
    note: {
      id, blocked: reason, withheld: true, recovery, editable: false,
      deletionPending: status === "delete_pending",
    },
    editing: recovery, draftBody: recovery ? state.draftBody : "", saveStatus: "error",
  });
}

export function discardRecovery() {
  savedBase = null;
  dispatch({ note: { ...state.note, recovery: false }, draftBody: "", editing: false });
}

export function matches(fresh, id) {
  return fresh?.id === id && !fresh.withheld && typeof fresh.body_hash === "string"
    && fresh.body_hash.length > 0 && typeof fresh.html === "string"
    && (!fresh.editable || typeof fresh.body === "string");
}

export function apply(fresh, discard = false, review = false) {
  const old = state.note;
  const committed = typeof old?.mirrorSubmitted === "string"
    && old.mirrorSubmitted === fresh?.body;
  const dirty = !discard && (committed ? fresh.body !== state.draftBody : hasUnsavedDraft());
  if (!matches(fresh, state.selectedId) || (dirty && !fresh.editable)) {
    unavailable(403);
    return;
  }
  if (!review && old?.mirrorIssue && !(old.mirrorIssue === "mirror_pending" && fresh.mirror_pending)) {
    fresh.mirrorIssue = old.mirrorIssue;
  }
  if (!discard && JSON.stringify(old) === JSON.stringify(fresh)) return;
  const restore = rememberPosition();
  const base = old?.blocked ? savedBase : old?.body_hash;
  const conflict = dirty && !committed && (base !== fresh.body_hash || state.saveStatus === "conflict");
  if (conflict) {
    // Retain the user's edit token, never the refreshed one, until explicit Replace.
    fresh.body_hash = base;
    fresh.conflict = true;
    if (old?.conflict && JSON.stringify(old) === JSON.stringify(fresh)) return;
  }
  savedBase = null;
  clearNoteAnnounce();
  bumpNoteRevision(fresh.id, { external: true });
  dispatch({
    note: fresh, draftBody: dirty ? state.draftBody : fresh.body ?? "",
    editing: state.editing && fresh.editable && !discard,
    saveStatus: conflict ? "conflict" : dirty ? "dirty" : "saved",
  });
  restore();
}

async function check(discard = false, review = false) {
  const id = state.selectedId;
  if (!id || !visible() || operation || dialog || reading) return;
  scheduled = false;
  // A committed deletion has no row to refresh. Preserve its recovery instructions.
  if (state.note?.deletionPending) return;
  const ticket = { id, version: generation };
  const owner = reading = new AbortController();
  const valid = () => reading === owner && current(ticket) && visible();
  const draft = state.draftBody;
  try {
    const note = await api("/api/notes/" + encodeURIComponent(id), {
      signal: owner.signal, cache: "no-store",
    });
    if (valid()) apply(note, discard && draft === state.draftBody, review);
  } catch (error) {
    if (valid()) unavailable(error.status);
  } finally {
    if (reading === owner) reading = null;
    queue();
  }
}

export async function reloadNote(askDiscard) {
  if (operation || dialog) return;
  const ticket = selection();
  const draft = state.draftBody;
  if (!await askDiscard() || !current(ticket) || draft !== state.draftBody) return;
  cancelRead();
  return check(true);
}

export function reviewMirror() {
  if (operation || dialog) return;
  cancelRead();
  return check(false, true);
}
