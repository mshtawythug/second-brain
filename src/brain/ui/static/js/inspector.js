/* The right column: view/edit toggle, save indicator, frontmatter, modals.
 *
 * Imports `loadTree` from tree.js while tree.js imports `openNote` from here —
 * see the cycle note at the top of tree.js. Nothing here calls an imported
 * binding at module-evaluation time, which is what makes that legal.
 */

import { api } from "/static/js/api.js";
import { $, el, toast } from "/static/js/dom.js";
import {
  bumpNoteRevision, dispatch, hasUnsavedDraft, state, syncUrl,
} from "/static/js/store.js";
import { loadTree } from "/static/js/tree.js";

const SAVE_LABELS = {
  saved: "● Saved", dirty: "● Unsaved", saving: "Saving…",
  error: "● Error", conflict: "● Conflict",
};

/* Update the save indicator WITHOUT a dispatch.
 *
 * Every status that leaves `editing` true must come through here. dispatch()
 * notifies renderInspector, which rebuilds the <textarea> and calls focus() on
 * the new one — dropping the caret at the end of the document. That is fine
 * when the editor is going away (a successful save sets editing:false and the
 * preview replaces it), and destructive when it is not: `saving` fires before
 * the request is even sent, and `error` / `conflict` fire while the user is
 * still holding unsaved text.
 *
 * This preserves the CARET on a failed save. It does not, by itself, preserve
 * the EDIT — that is A7, and phase 4 closed it: `confirmDiscardDraft` asks
 * before the reopen that used to destroy the draft, and `overwriteOnDisk` is
 * the exit that keeps it.
 *
 * The claim this comment used to make — "a 409 still discards in-progress
 * work" — was WRONG, and measuring it is what redirected the fix. A 409 never
 * discarded the edit: the text survived the conflict and survived retries. It
 * STRANDED it, unsaveable, and the reopen the toast recommended is what
 * destroyed it. So the defect was an interface advising the one action that
 * lost the work, not an interface throwing it away. */
function setSaveStatus(next) {
  state.saveStatus = next;
  const node = document.querySelector(".save-state");
  if (!node) return;
  node.dataset.state = next;
  node.textContent = SAVE_LABELS[next];
}

export async function openNote(id) {
  /* A7: ask BEFORE the dispatch below, which is what destroys the draft.
     Only when there is something to lose — a guard that prompted on every
     reopen would make the app unusable and would be the over-reaching form of
     this fix. */
  if (!(await confirmDiscardDraft())) return;
  dispatch({ selectedId: id, editing: false, saveStatus: "saved" });
  syncUrl();
  document.body.dataset.view = "note";
  try {
    const query = state.sessionId ? `?session_id=${encodeURIComponent(state.sessionId)}` : "";
    const note = await api(`/api/notes/${encodeURIComponent(id)}${query}`);
    /* `?? ""` because T8 made `body` OMITTED rather than nulled on a read-only
       server — it is the largest thing on the wire and unusable without an
       editor — so `note.body` is `undefined` there and `state.draftBody` is
       declared a string in store.js.
       Since PR #148 round 4 hasUnsavedDraft() is NOT gated on edit mode, so
       unreachable edit mode no longer keeps a read-only note clean: this
       coercion and the matching `?? ""` in hasUnsavedDraft() are what do.
       Drop either one and every read-only note reads as dirty (`"" !==
       undefined`, or `undefined !== ""`): leaving it raises the discard
       prompt, and the token notice offers a copy box of nothing.
       tests/test_ui_browser_draft_safety.py pins both. */
    dispatch({ note, draftBody: note.body ?? "" });
  } catch (error) {
    dispatch({ note: null });
    toast(error.message, "error");
  }
}

/* RM-23: "Copy path", so the note can be opened in any editor.
 *
 * Copies `abs_path` when the server sent one (a loopback bind only, and never
 * for a withheld note) and `vault_path` otherwise. Rendered only where the
 * clipboard API exists: an `http://127.0.0.1` page is a secure context, a
 * `--lan` `http://` page is not, so over the LAN the button is simply absent.
 * A rejected write (a denied permission) is reported, never swallowed. Both
 * outcomes are written with textContent. No `obsidian://` link (RM-23.D1). */
function copyPathControl(note) {
  const path = note.abs_path || note.vault_path;
  if (!path || !window.isSecureContext || !navigator.clipboard) return null;
  const wrap = el("span", "copy-path");
  const button = el("button", "ghost-btn", "Copy path");
  button.type = "button";
  button.title = path;
  const status = el("span", "copy-path-state");
  status.setAttribute("role", "status");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(path);
      status.textContent = "Copied";
    } catch (error) {
      status.textContent = `Copy failed (${(error && error.name) || "Error"})`;
    }
  });
  wrap.append(button, status);
  return wrap;
}

/* THE HOST HAS EXACTLY TWO ROWS. READ THIS BEFORE ADDING ANYTHING TO IT.
 *
 * `.inspector` is `display: grid; grid-template-rows: auto 1fr` (layout.css),
 * so this host takes exactly TWO children on every path: `.note-head`, then the
 * body/editor on the `1fr` track. A third `host.appendChild` inserted between
 * them takes the fill track and pushes the body/editor onto an implicit auto
 * row — where `.inspector > .editor { align-self: stretch }` has nothing to
 * stretch into and `resize: vertical` on the editor stops meaning anything.
 *
 * SO: NEW FURNITURE GOES INSIDE `head`, NOT BESIDE IT. That is what the
 * `.note-head` wrapper is for — "everything above the body" — and it is why
 * the summary lede below appends to `head` even though its two early-return
 * guards live further down.
 *
 * THIS NOTE IS HERE, AT THE SHARED HOST, ON PURPOSE. The constraint is fully
 * documented in layout.css beside the `grid-template-rows` rule, and
 * `marginalia.js` documents its own consequence of it (its block goes AFTER
 * the note — the marginalia, graph and related blocks all enter through
 * `placeInspectorBlock` in dom.js, which never inserts before this function's
 * children). Neither was reachable from this line: a rule about a shared DOM host,
 * written only in one consumer's file or only in the stylesheet, is invisible
 * to the next author editing this function — which is exactly how the lede
 * shipped as a sixth append and was caught by a static count guard rather than
 * by anyone reading. Two guards hold it, and they are NOT redundant:
 *   - `check_resize_is_not_inert` (tests/test_ui_static_behaviour.py) counts
 *     `host.appendChild(` textually and pins it at five;
 *   - `test_the_body_is_the_second_inspector_child_even_with_a_lede`
 *     (tests/test_ui_browser_lede.py) asserts the rendered POSITION.
 * The second exists because raising the first's expected count from 5 to 6 is
 * the tempting fix and the wrong one — it silences the guard while leaving the
 * body off the fill track. The position test stays red through that.
 */
export function renderInspector() {
  const host = $("inspector");
  host.textContent = "";
  const note = state.note;
  if (!note) {
    host.appendChild(el("p", "empty", "Select a note from the vault, or search."));
    return;
  }

  /* One wrapper for everything above the body, so .inspector is exactly TWO
     grid rows — `auto 1fr` — and the body/editor always lands on the 1fr track
     however many header pieces are showing. Without it the fill target's row
     index varies: .back-btn is `display: none` above 780px and generates no
     box at all, so the count changes with the viewport. Grid is what lets a
     user's resize win (an explicit height defeats `stretch`, unlike flex-grow,
     which treats it as a mere base size) — measured, not assumed. */
  const head = el("div", "note-head");

  /* Below 780px the ledger and inspector are a two-view stack, so opening a
     note replaces the result list entirely. Without this the only way back is
     the browser's back button — a dead end on a touch device. CSS shows it
     only at that breakpoint; every shortcut needs a visible equivalent. */
  const back = el("button", "ghost-btn back-btn", "← Results");
  back.type = "button";
  back.addEventListener("click", () => { document.body.dataset.view = "list"; });
  head.appendChild(back);

  head.appendChild(el("h1", "note-title", note.title));

  const bar = el("div", "note-bar");
  const readOnly = state.health && state.health.read_only;

  if (!readOnly && note.editable && !note.withheld) {
    const edit = el("button", "ghost-btn", state.editing ? "Preview" : "Edit");
    edit.type = "button";
    edit.addEventListener("click", () => dispatch({ editing: !state.editing }));
    bar.appendChild(edit);

    if (state.editing) {
      const save = el("button", "accent-btn", "Save");
      save.type = "button";
      save.addEventListener("click", saveNote);
      bar.appendChild(save);
    }
  }

  const status = el("span", "save-state", SAVE_LABELS[state.saveStatus]);
  status.dataset.state = state.saveStatus;
  bar.appendChild(status);

  /* Read-only too: copying a path mutates nothing. */
  const copy = copyPathControl(note);
  if (copy) bar.appendChild(copy);

  if (!readOnly) {
    const draft = el("button", "ghost-btn", note.draft ? "○ Draft" : "Published");
    draft.type = "button";
    draft.addEventListener("click", () => toggleDraft(!note.draft));
    bar.appendChild(draft);

    if (note.movable) {
      const move = el("button", "ghost-btn", "⋯ Move");
      move.type = "button";
      move.addEventListener("click", moveNote);
      bar.appendChild(move);
    }

    const del = el("button", "ghost-btn", "⌫ Delete");
    del.type = "button";
    del.addEventListener("click", deleteNote);
    bar.appendChild(del);
  }
  head.appendChild(bar);

  const fm = el("div", "frontmatter");
  fm.appendChild(el("div", null, note.vault_path || "(not exported to the vault)"));
  fm.appendChild(el("div", null,
    `type ${note.content_type} · ${note.tier} · ${note.source_kind || "—"}` +
    (note.sensitivity && note.sensitivity !== "normal" ? ` · ${note.sensitivity}` : "")));
  if (note.tags.length) fm.appendChild(el("div", null, note.tags.map((t) => `[${t}]`).join(" ")));
  head.appendChild(fm);
  host.appendChild(head);

  if (note.withheld) {
    /* `withheld` is present ONLY when the body was withheld — same key and
       same message vocabulary as MCP brain_show, so a client handles one
       spelling across both surfaces. */
    host.appendChild(el("p", "withheld", note.withheld));
    return;
  }

  if (state.editing) {
    const area = el("textarea", "editor");
    area.value = state.draftBody;
    area.setAttribute("aria-label", "Note source");
    /* NO dispatch() here, and that is the whole point — see setSaveStatus. The
       first keystroke after opening a note used to rebuild this very textarea
       and throw away the caret position and the scroll offset. */
    area.addEventListener("input", () => {
      state.draftBody = area.value;
      if (state.saveStatus !== "dirty") setSaveStatus("dirty");
    });
    host.appendChild(area);
    area.focus();
    return;
  }

  /* The summary lede — `documents.summary`, the LLM-generated precis.
   *
   * TRUTHINESS AFTER TRIMMING, not key presence, and that is the whole guard.
   * `notes_service.read_note` omits the key when the column is NULL, so `in`
   * would be right for that case and wrong for the other two the column
   * actually holds: an empty string, and whitespace an enricher left behind.
   * Either one renders an <aside> with a rule and a block of padding above a
   * note that has nothing to say — on a corpus where most documents predate
   * enrichment, that is a band of empty furniture over most of the vault.
   * So: no summary, no element. Not a hidden element, not an empty one.
   *
   * Placed AFTER the withheld early-return above and it must stay there.
   * `summary` is derived FROM the body, so a precis beside a withheld body
   * hands out exactly the content being protected — the server already
   * withholds it for that reason, and this is the client-side half of the same
   * rule rather than a duplicate of it.
   *
   * Read mode only: in the editor the <textarea> IS the document, and a
   * server-generated summary of the pre-edit text sitting above it would
   * describe something the user is in the middle of changing.
   *
   * IT GOES INTO `head`, NOT ONTO `host`, and that is a layout constraint
   * rather than a preference. `.inspector` is `grid-template-rows: auto 1fr`,
   * so the body/editor must be the SECOND host child on every path; a lede
   * appended beside it makes the LEDE the 1fr child and the body stops
   * filling. `check_resize_is_not_inert` in tests/test_ui_static_behaviour.py
   * pins the host-append count at five for exactly this reason, and it is what
   * caught the first version of this line. `head` is already in the DOM by
   * here — appending to a live node is what keeps the guard's count honest
   * while still letting the two early returns above decide whether this runs
   * at all, which is the whole reason the call site is down here. */
  const summary = (note.summary || "").trim();
  if (summary) head.appendChild(el("aside", "lede", summary));

  const body = el("div", "note-body");
  /* The ONLY innerHTML in this file. The value is server-rendered by
     brain.ui.render, which parses with html=False (raw tags are escaped, not
     passed through) and strips any href scheme outside http/https/mailto. The
     default-src 'none' CSP is the second layer behind that. */
  body.innerHTML = note.html;
  host.appendChild(body);
}

export async function saveNote() {
  const note = state.note;
  setSaveStatus("saving");     /* editing stays true — must not rebuild the editor */
  try {
    const result = await api(`/api/notes/${encodeURIComponent(note.id)}`, {
      method: "PUT",
      body: { body_hash: note.body_hash, body: state.draftBody },
    });
    note.body = state.draftBody;
    note.body_hash = result.body_hash;
    note.html = result.html;
    /* BEFORE the dispatch: the dispatch is what re-renders the backlinks rail,
       the graph and the related rail, and they must see the new revision on
       that render or they redraw the pre-save neighbourhood from cache. See
       the per-note revisions note in store.js. */
    bumpNoteRevision(note.id);
    dispatch({ saveStatus: "saved", editing: false });
    toast("Saved");
  } catch (error) {
    /* Both of these leave `editing` true — the user is still in the editor
       holding text that did not save. Dispatching here would rebuild the
       textarea and throw their caret to the end at the worst possible moment. */
    if (error.code === "stale_write") {
      setSaveStatus("conflict");
      /* The old message advised reopening — the ONE action that destroys the
         work, phrased as the safe option. Measured: the edit survives the 409
         and survives retries; the reopen is what kills it. Point at the button
         instead, which is now the only exit that keeps the text. */
      showConflictAction();
      toast(
        "This note changed on disk. Your text is safe here — use “Replace on "
        + "disk” to save it over the other version.",
        "error",
      );
      return;
    }
    setSaveStatus("error");
    toast(error.message, "error");
  }
}

async function toggleDraft(next) {
  try {
    await api(`/api/notes/${encodeURIComponent(state.note.id)}/draft`, {
      method: "POST", body: { draft: next },
    });
    state.note.draft = next;
    dispatch({});
    loadTree();
    toast(next ? "Marked as draft" : "Published");
  } catch (error) { toast(error.message, "error"); }
}

async function moveNote() {
  const folder = prompt("Move to folder (vault-relative, blank for root):", "");
  if (folder === null) return;
  try {
    await api(`/api/notes/${encodeURIComponent(state.note.id)}/move`, {
      method: "POST", body: { confirm: true, new_folder: folder },
    });
    toast("Moved");
    await openNote(state.note.id);
    loadTree();
  } catch (error) { toast(error.message, "error"); }
}

/* Configure the shared confirm dialog COMPLETELY, every time.
 *
 * `#confirm-dialog` is markup shared by every destructive action, and its
 * defaults are delete's: the heading says "Delete note", the button says
 * "Delete", and a typed-title field gates it. Before this helper, `deleteNote`
 * set only two of those and relied on the rest being untouched — which is fine
 * with exactly one caller and silently wrong with two. A second caller that
 * changed the heading would leave delete's dialog reading "Overwrite" forever
 * after, and nothing would fail.
 *
 * So every caller states every field. `hidden` rather than a style property:
 * the CSP is `style-src 'self'` with no `'unsafe-inline'`, and the attribute
 * costs no stylesheet rule.
 *
 * Returns the elements the caller still needs.
 */
function configureConfirm({ title, text, okLabel, gateOnTitle }) {
  const dialog = $("confirm-dialog");
  const input = $("confirm-input");
  const ok = $("confirm-ok");
  $("confirm-title").textContent = title;
  $("confirm-text").textContent = text;
  ok.textContent = okLabel;
  input.value = "";
  /* A dismissed dialog must never read as consent. `returnValue` is STICKY —
     it survives a bare `close()` — so today the only thing preventing a
     dismissal from carrying the previous "ok" is Chromium's Escape handling.
     Clearing it here makes that safety ours rather than the browser's. */
  dialog.returnValue = "";
  /* The label element is the input's parent `.field`; hiding the input alone
     would leave its caption floating. */
  const field = input.closest(".field");
  if (field) field.hidden = !gateOnTitle;
  ok.disabled = Boolean(gateOnTitle);
  return { dialog, input, ok };
}

/* hasUnsavedDraft() lives in store.js since PR #148 round 2: api.js asks it too
   (the token notice offers an unsaved draft in a copy box), and api.js cannot
   import this module, which imports api.js. */

/* Ask before throwing away an in-progress edit. Resolves true to proceed.
 *
 * A7. Opening another note calls `dispatch({ note, draftBody: note.body })`,
 * which overwrites the draft — and after a 409 that reopen is the ONLY exit the
 * interface offers, so the advice destroyed the work. Measured, not assumed:
 * the text survives the conflict and survives retries; reopening is what kills
 * it. This is the consent that was missing.
 *
 * Exported for main.js's onPopState (UI-13): Back and Forward ask through this
 * same prompt rather than a second copy of it.
 *
 * ONE PENDING PROMPT (PR #149 review). A second Back while the prompt is open
 * gets the SAME promise back, so one answer settles both and the dialog is not
 * rebuilt under the user. And the dialog is shared: if it is open for another
 * action ("Replace on disk", "Delete note"), that action is closed as a CANCEL
 * first, and the prompt waits for its close event. Retitling the open dialog
 * instead left the old action's close listener bound, so "Discard changes" ran
 * it: after a 409 it wrote the draft over disk; on delete it sent a DELETE.
 */
let pendingDiscard = null;

export function confirmDiscardDraft() {
  if (!hasUnsavedDraft()) return Promise.resolve(true);
  if (pendingDiscard) return pendingDiscard;
  pendingDiscard = dismissConfirm()
    .then(askDiscard)
    .finally(() => { pendingDiscard = null; });
  return pendingDiscard;
}

/* Close the shared confirm dialog as a Cancel, if another action holds it.
   Resolves after its close event, so that action's own listener has already
   seen "cancel" and returned before configureConfirm reuses the dialog. A
   listener added before the event fires would otherwise hear it too. */
function dismissConfirm() {
  const dialog = $("confirm-dialog");
  if (!dialog.open) return Promise.resolve();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(), { once: true });
    dialog.close("cancel");
  });
}

function askDiscard() {
  const { dialog } = configureConfirm({
    title: "Discard your unsaved changes?",
    text: `"${state.note.title}" has edits that were never saved. Leaving this `
      + `note discards them; there is no undo.`,
    okLabel: "Discard changes",
    gateOnTitle: false,
  });
  return new Promise((resolve) => {
    dialog.addEventListener(
      "close", () => resolve(dialog.returnValue === "ok"), { once: true },
    );
    dialog.showModal();
  });
}

/* B: re-save the user's text over a version that moved underneath them.
 *
 * Two round trips on purpose. The stale `body_hash` is the reason the save was
 * refused, so a fresh one must come from the server before the PUT — and the
 * GET is also what lets the confirm name what is about to be replaced. Sending
 * the user's body with the NEW hash is the whole operation; refreshing the hash
 * without re-sending the body would silently save nothing while reporting
 * success.
 *
 * THE DIALOG OPENS LATE, so it re-checks first (PR #149 review 2). The GET is a
 * round trip with nothing modal up: the user can press Back, answer the discard
 * prompt, open another note, start a Delete or undo the edit. Opening the
 * dialog regardless took over the discard prompt or the Delete dialog with both
 * close listeners bound (a Discard could write the draft over disk), or asked
 * to replace a note that was no longer shown. See `replaceStillWanted`.
 */
async function overwriteOnDisk(button) {
  const note = state.note;
  /* `state.draftBody` is read at PUT TIME, deliberately, and NOT captured here.
     Between this click and the modal appearing there is a real network round
     trip with no dialog up — the textarea is live and the user can keep typing.
     Capturing the body at click time sent the PRE-GET text and reported
     "Saved", destroying every keystroke made during the GET.
     That is this fix reproducing, at a smaller scale, the exact defect it was
     written to close: an interface reporting success while discarding work.
     The HASH is different and must stay captured from the GET — a fresh body
     with a stale hash is the 409 all over again. */
  let fresh;
  /* `aria-busy` while the GET is out: assistive tech hears the wait, and the
     browser tests read "false" as "the response was read" before checking
     that no dialog opened. */
  button.setAttribute("aria-busy", "true");
  try {
    /* Carries `session_id` like `openNote` — without it this read is
       unattributed in telemetry, and it is a read the user genuinely made. */
    const query = state.sessionId
      ? `?session_id=${encodeURIComponent(state.sessionId)}` : "";
    fresh = await api(`/api/notes/${encodeURIComponent(note.id)}${query}`);
  } catch (error) {
    toast(error.message, "error");
    return;
  } finally {
    button.setAttribute("aria-busy", "false");
  }

  /* A discard prompt raised during the GET owns the dialog: wait for its
     answer. Discard means the draft is gone; abandon. openNote's Discard keeps
     the old note in `state` until the new one arrives, so the answer is the
     only thing that says so. Cancel keeps the note and the draft, so the
     Replace the user asked for is asked next. */
  if (pendingDiscard && await pendingDiscard) return;
  if (!replaceStillWanted(note)) return;

  const where = fresh.vault_path || note.vault_path || "the stored copy";
  const { dialog } = configureConfirm({
    title: "Replace the version on disk?",
    /* Names the file, and says what is lost rather than asking "are you sure?".
       The other version is not junk — it is usually the watcher or brain-mcp
       having written something real — so the wording does not imply it is. */
    text: `"${note.title}" changed on disk at ${where} after you started `
      + `editing. Saving now replaces that version with the text in your `
      + `editor. The changes made on disk will be lost.`,
    okLabel: "Replace on disk",
    /* NO typed-title gate, unlike delete — and the asymmetry is deliberate.
       The same friction has opposite effects depending on what the user does
       when they give up. For permanent deletion, giving up means not deleting,
       so friction is pure benefit. Here, giving up means reopening the note —
       which is exactly the destructive default this whole change removed. A
       gate would push users off the safe path onto the unsafe one. */
    gateOnTitle: false,
  });

  dialog.addEventListener("close", async () => {
    if (dialog.returnValue !== "ok") return;
    /* `state.draftBody` is the OPEN note's draft. A late openNote response
       (pre-existing, deferred) can swap the note under this dialog, and the
       PUT would then write that note's text over this one. */
    if (state.note !== note) {
      toast(`Not saved: "${note.title}" is no longer the open note`, "error");
      return;
    }
    try {
      /* Read HERE, not at click time — see the note at the top of this
         function. Anything typed while the GET was in flight is included. */
      const mine = state.draftBody;
      const result = await api(`/api/notes/${encodeURIComponent(note.id)}`, {
        method: "PUT",
        body: { body_hash: fresh.body_hash, body: mine },
      });
      note.body = mine;
      note.body_hash = result.body_hash;
      note.html = result.html;
      /* The other successful save — same bump, same reason as saveNote. */
      bumpNoteRevision(note.id);
      dispatch({ saveStatus: "saved", editing: false });
      toast("Saved — the version on disk was replaced");
    } catch (error) {
      setSaveStatus("conflict");
      toast(error.message, "error");
    }
  }, { once: true });
  dialog.showModal();
}

/* Whether "Replace on disk" may still ask, after its GET. The shared dialog
   is not open for another action (Delete, a second Replace); the note the
   click started on is still the open one (the same object: a reopen is a new
   one); and it still holds a draft, since a draft undone back to the saved
   text would write that older text over the newer version on disk. */
function replaceStillWanted(note) {
  if ($("confirm-dialog").open) return false;
  if (state.note !== note) return false;
  return hasUnsavedDraft();
}

/* Offer the way out, WITHOUT a dispatch — the user is still holding text and a
   rebuild would take their caret. Injected next to the save indicator rather
   than rendered by renderInspector for exactly that reason. */
function showConflictAction() {
  const bar = document.querySelector(".note-bar");
  if (!bar || bar.querySelector(".conflict-action")) return;
  const button = el("button", "ghost-btn conflict-action", "⟳ Replace on disk");
  button.type = "button";
  button.addEventListener("click", () => overwriteOnDisk(button));
  bar.appendChild(button);
}

function deleteNote() {
  const note = state.note;
  const { dialog, input, ok } = configureConfirm({
    title: "Delete note",
    text: `This permanently deletes "${note.title}", its chunks, and its vault file.`,
    okLabel: "Delete",
    gateOnTitle: true,
  });

  /* The confirm button stays disabled until the typed title matches. The
     server checks it again — this is the convenience layer, not the control. */
  const onInput = () => { ok.disabled = input.value !== note.title; };
  input.addEventListener("input", onInput);

  dialog.addEventListener("close", async () => {
    input.removeEventListener("input", onInput);
    if (dialog.returnValue !== "ok") return;
    try {
      await api(`/api/notes/${encodeURIComponent(note.id)}`, {
        method: "DELETE",
        body: { confirm: true, expected_title: input.value },
      });
      dispatch({ note: null, selectedId: null });
      loadTree();
      toast("Deleted");
    } catch (error) { toast(error.message, "error"); }
  }, { once: true });

  dialog.showModal();
  input.focus();
}
