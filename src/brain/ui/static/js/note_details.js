/* In-memory field edits. Keep the exact comparison version until the author
   reviews a newer one. Do not split on commas or punctuation in tag names. */
import { state, dispatch } from "/static/js/store.js";
import { el } from "/static/js/dom.js";

const fields = ["title", "content_type", "tags"];
const ids = { title: "edit-title", tags: "edit-tags", content_type: "edit-type" };
const labels = { title: "Title", tags: "Tags", content_type: "Content type" };

export function authorized(note) {
  return note?.editable === true && !note.withheld && state.health?.read_only === false
    && ["ingested", "vault"].includes(note.tier) && typeof note.metadata_hash === "string"
    && /^[a-f0-9]{64}$/.test(note.metadata_hash)
    && typeof note.title === "string" && typeof note.content_type === "string"
    && Array.isArray(note.tags) && note.tags.every(tag => typeof tag === "string");
}

function initial(note) {
  return {
    title: note.title, content_type: note.content_type,
    tags: note.tier === "ingested" ? "" : note.tags.join("\n"),
  };
}

function edit(note, values) {
  const base = initial(note);
  const patch = {};
  for (const key of fields) {
    if (values[key] === base[key]) continue;
    if (key === "tags") {
      const tags = [...new Set(values.tags.split("\n").map(tag => tag.trim()).filter(Boolean))];
      const additions = tags.filter(tag => !note.tags.includes(tag));
      if (note.tier === "vault") {
        if (tags.join("\n") !== base.tags) patch.tags = tags;
      } else if (additions.length) patch.tags = additions;
    } else {
      const value = values[key].trim();
      if (value !== base[key] && (value || key === "title")) patch[key] = value;
    }
  }
  return { id: note.id, version: note.metadata_hash, tier: note.tier,
    originalTags: note.tags, base, values, patch, dirty: Object.keys(patch).length > 0 };
}

export function rebase(fresh, previous, current) {
  const values = initial(fresh);
  for (const key of fields) {
    if (current.values[key] !== previous[key]) values[key] = current.values[key];
  }
  return edit(fresh, values);
}

export function stale(fresh) {
  return state.details?.dirty && (state.details.version !== fresh.metadata_hash
    || state.details.tier !== fresh.tier);
}

export function validate() {
  const title = state.details?.patch.title;
  if (title === undefined || (title && [...title].length <= 200)) return true;
  const field = document.getElementById(ids.title);
  if (field) {
    field.closest("details").open = true;
    field.setAttribute("aria-invalid", "true");
    document.querySelector(".detail-error").textContent = "Enter a title of 1 to 200 characters.";
    field.focus();
  }
  return false;
}

// A confirmed pending write can consume only the submitted values, never
// anything typed later. If normalization is uncertain require comparison.
export function matchesSubmission(fresh, save) {
  if (!authorized(fresh) || save.draft.tier !== fresh.tier) return false;
  if (save.token) return fresh.metadata_hash === save.token && fresh.body_hash === save.hash;
  if (!save.pending || fresh.body !== save.body) return false;
  return Object.entries(save.draft.patch).every(([key, value]) => {
    if (key !== "tags") return value === fresh[key];
    return fresh.tier === "ingested" ? value.every(tag => fresh.tags.includes(tag))
      : JSON.stringify(value) === JSON.stringify(fresh.tags);
  });
}

export function recoveryText(includeBody = true) {
  const draft = state.details;
  const original = state.draftBody === state.conflictOrigin;
  if (!draft?.dirty && !state.detailSave) return original ? "" : state.draftBody;
  const changed = {};
  if (draft) {
    const previous = state.detailSave?.draft.values ?? draft.base;
    for (const key of fields) {
      if (draft.values[key] === previous[key] || draft.values[key] === draft.base[key]) continue;
      if (key === "tags") {
        const old = new Set([...previous.tags.split("\n"), ...draft.originalTags]);
        changed.tags = draft.values.tags.split("\n").map(tag => tag.trim()).filter(tag => tag && !old.has(tag));
      } else changed[key] = draft.values[key];
    }
  }
  if (includeBody && !original && state.draftBody !== (state.note?.body ?? "") && state.draftBody !== state.detailSave?.body) {
    changed.body = state.draftBody;
  }
  return Object.keys(changed).length ? JSON.stringify(changed, null, 2)
    : "Check access again to review the saved fields.";
}

export function render(head, note, changed) {
  if (!authorized(note) || !state.editing || note.mirrorIssue || note.mirror_pending) return;
  const existing = state.details;
  const values = existing?.values ?? initial(note);
  const panel = el("details", "note-details");
  panel.open = Boolean(existing?.expanded ?? document.querySelector(".note-details")?.open);
  panel.append(el("summary", "", "Note details"));
  const grid = el("div", "detail-fields");
  for (const key of fields) {
    const tags = key === "tags";
    const add = tags && note.tier === "ingested";
    const label = el("label", "", add ? "Add tags" : labels[key]);
    const multiline = tags || values[key].includes("\n");
    const input = el(multiline ? "textarea" : "input");
    input.id = ids[key];
    input.autocomplete = "off";
    input.value = values[key];
    if (multiline) input.rows = 2;
    input.addEventListener("input", () => {
      if (note !== state.note || !input.isConnected) return;
      const updated = { ...(state.details?.values ?? values), [key]: input.value };
      // Never assign a refreshed version to an older draft on input.
      const base = existing?.dirty ? { ...note, ...existing.base,
        tags: existing.originalTags,
        metadata_hash: existing.version, tier: existing.tier } : note;
      const wasDirty = !!state.details?.dirty;
      state.details = { ...edit(base, updated), expanded: panel.open };
      if (state.saveStatus === "conflict" && wasDirty !== state.details.dirty) dispatch({});
      if (key === "title") {
        input.removeAttribute("aria-invalid");
        panel.querySelector(".detail-error").textContent = "";
      }
      changed();
    });
    label.append(input);
    if (tags) {
      const hint = el("span", "", add ? "One per line. Existing tags stay." : "One per line. Clear to remove all.");
      hint.id = "detail-tag-help";
      input.setAttribute("aria-describedby", hint.id);
      label.append(hint);
    }
    grid.append(label);
  }
  const error = el("p", "detail-error");
  error.setAttribute("role", "alert");
  panel.append(grid, error);
  panel.addEventListener("toggle", () => {
    if (panel.isConnected && state.details) state.details.expanded = panel.open;
  });
  head.append(panel);
}


// Replacing the inspector header after a store refresh must not interrupt
// keyboard editing. Preserve direction for backward selections, too.
export function rememberFocus() {
  const field = document.activeElement;
  if (!field?.closest(".note-details")) return () => {};
  const selection = [field.selectionStart, field.selectionEnd, field.selectionDirection];
  const scroll = field.scrollTop;
  const id = state.selectedId;
  return () => {
    if (id !== state.selectedId) return;
    const next = field.id ? document.getElementById(field.id) : document.querySelector(".note-details summary");
    if (!next) return;
    next.focus({ preventScroll: true });
    if (next.id) next.setSelectionRange(...selection);
    next.scrollTop = scroll;
  };
}
