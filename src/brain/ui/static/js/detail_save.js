import { api } from "/static/js/api.js";
import { toast } from "/static/js/dom.js";
import { state, dispatch, bumpNoteRevision } from "/static/js/store.js";
import * as refresh from "/static/js/note_refresh.js";
import * as mirror from "/static/js/mirror_status.js";
import * as details from "/static/js/note_details.js";

function read(id) {
  return api("/api/notes/" + encodeURIComponent(id), { cache: "no-store" });
}

export async function saveDetails(ticket, note, body) {
  const draft = state.details;
  const save = state.detailSave = { draft, body };
  const active = () => refresh.current(ticket) && state.note === note;
  const fields = { ...draft.patch, body_hash: note.body_hash, metadata_hash: draft.version };
  if (body !== note.body) fields.body = body;
  try {
    const result = await api("/api/notes/" + encodeURIComponent(note.id), {
      method: "PUT", body: fields,
    });
    if (!active()) return;
    if (result.id !== note.id || !result.body_hash || typeof result.metadata_hash !== "string"
        || !/^[a-f0-9]{64}$/.test(result.metadata_hash)) {
      refresh.unavailable(409);
      return;
    }
    save.token = result.metadata_hash;
    save.hash = result.body_hash;
    bumpNoteRevision(note.id);
    const fresh = await read(note.id);
    if (!active()) return;
    refresh.apply(fresh);
    if (!state.note?.blocked && state.saveStatus !== "conflict") {
      toast(state.saveStatus === "saved" ? "Saved" : "Saved. Your later edits are still unsaved.");
    }
  } catch (error) {
    if (!active()) return;
    if (save.token) {
      refresh.unavailable(error.status);
      return;
    }
    if (error.code === "mirror_pending") save.pending = true;
    else state.detailSave = null;
    if (mirror.report(error, note, { submitted: body })) return;
    if ([403, 404].includes(error.status) || error.code === "sync_failed") {
      refresh.unavailable(error.code === "sync_failed" ? error.code : error.status);
    } else if (error.code === "stale_write") {
      dispatch({ note: { ...note, conflict: true }, saveStatus: "conflict" });
      refresh.requestRefresh();
    } else {
      dispatch({ saveStatus: "error" });
      toast("Couldn’t save the changes. Check the fields and try again.", "error");
    }
  }
}

export async function reviewDetails(ask) {
  const note = state.note;
  const draft = state.details;
  if (!draft || !details.authorized(note) || mirror.blocked(note) || refresh.busy()) return;
  const ticket = refresh.start(note.id);
  const view = refresh.viewVersion();
  const current = () => refresh.current(ticket) && state.note === note && draft === state.details
    && refresh.visible() && refresh.viewVersion() === view;
  try {
    const fresh = await read(note.id);
    if (!current()) return;
    if (!refresh.matches(fresh, note.id) || !details.authorized(fresh)) {
      refresh.unavailable(403);
      return;
    }
    if (mirror.blocked(fresh)) { refresh.apply(fresh); return; }
    if (fresh.tier !== draft.tier || fresh.body_hash !== note.body_hash) {
      toast("The source changed too. Copy your edits before reloading.", "error");
      return;
    }
    const comparison = [
      ["Title", fresh.title, draft.patch.title],
      ["Content type", fresh.content_type, draft.patch.content_type],
      ["Tags", fresh.tags, draft.patch.tags],
    ].filter(([, , value]) => value !== undefined).map(([key, now, value]) => {
      const label = key === "Tags" && draft.tier === "ingested" ? "Add" : "Your edit";
      return key + " now — " + JSON.stringify(now) + "\n" + label + " — " + JSON.stringify(value) + "\n";
    });
    const ok = await ask({
      title: "Review changed details",
      text: comparison.join("\n") + "\nKeep your edits against this version? Save separately to apply them.",
      okLabel: "Keep my edits",
      gateOnTitle: false,
    });
    if (!ok || !current()) return;
    const updated = details.rebase(fresh, draft.base, draft);
    dispatch({ note: fresh, conflictOrigin: null, details: { ...updated, expanded: true }, editing: true,
      saveStatus: updated.dirty || state.draftBody !== fresh.body ? "dirty" : "saved" });
    document.getElementById("edit-title")?.focus();
  } catch (error) {
    if (current()) refresh.unavailable(error.status);
  } finally {
    refresh.finish(ticket);
  }
}
