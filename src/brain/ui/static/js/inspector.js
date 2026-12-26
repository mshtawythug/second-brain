/* The note pane: the header (note_header.js), view/edit toggle, save indicator, modals.
 *
 * Imports `loadTree` from tree.js while tree.js imports `openNote` from here —
 * see the cycle note at the top of tree.js. Nothing here calls an imported
 * binding at module-evaluation time, which is what makes that legal.
 */

import { displayTitle } from "/static/display_name.js";
import { api } from "/static/js/api.js";
import { $, el, toast } from "/static/js/dom.js";
import {
  bumpCorpusRevision, bumpNoteRevision, dispatch, hasUnsavedDraft, state, syncUrl,
} from "/static/js/store.js";
import { loadTree } from "/static/js/tree.js";
import { withIcon } from "/static/js/icons.js";
import { isDrawer } from "/static/js/shell.js";
import { applyTag, decorateLinks, wireLinks } from "/static/js/links.js";
import { homeNoteId, welcomePanel } from "/static/js/landing.js";
import { openMoveDialog } from "/static/js/move_dialog.js";
import { captureAnchor, placeCaret, revealHeading } from "/static/js/reading_position.js";
import { breadcrumb, draftSwitch, metaLine, tagChips } from "/static/js/note_header.js";

/* U2-26: a refused clipboard write, said in a toast. */
const COPY_FAILED = "Couldn't copy — your browser blocked clipboard access.";

/* The save indicator: an icon from the one set beside the word (gate 3). The
   word carries the meaning; the icon is decorative and inherits the state's ink. */
const SAVE_LABELS = {
  saved: ["circle-check", "Saved"], dirty: ["circle-dot", "Unsaved"],
  saving: ["loader-circle", "Saving…"], error: ["circle-alert", "Error"],
  conflict: ["circle-alert", "Conflict"],
};

/* Draw save status `name` into `node`, replacing whatever it showed. */
function drawSaveState(node, name) {
  const [glyph, words] = SAVE_LABELS[name];
  node.replaceChildren();
  withIcon(node, glyph, words);
}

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
  drawSaveState(node, next);
}

/* WHERE A NOTE WAS OPENED FROM (U2-21), for the narrow view's back control:
   "Results", "Recent", "Home", else "Back". A caller that knows says so
   (`openNote(id, {origin: "Home"})`); otherwise the click that led here is
   read by a capture listener, so the ledger's modules need not pass anything.
   Read once per open and cleared, so a stale click never labels a later open. */
const ORIGIN_BY_REGION = [["#results", "Results"], ["#discovery", "Recent"]];
let clickedOrigin = null;
document.addEventListener("click", (event) => {
  const target = event.target instanceof Element ? event.target : null;
  const hit = target && ORIGIN_BY_REGION.find(([sel]) => target.closest(sel));
  clickedOrigin = hit ? hit[1] : null;
}, true);

/* Back on a phone (U2-21): the list again, with focus on the row of the note
   just left (results or recent, both `?id=` links), else on the search box, so
   keyboard and screen-reader users land where they were, not on the page. */
function returnToList() {
  document.body.dataset.view = "list";
  const href = `?id=${encodeURIComponent(state.selectedId || "")}`;
  const row = [...document.querySelectorAll("#results a.result, #discovery a.disc-row")]
    .find((link) => link.getAttribute("href") === href);
  (row || $("q")).focus({ preventScroll: false });
}

export function backLabel(origin) {
  return ["Results", "Recent", "Home"].includes(origin) ? origin : "Back";
}

/* `landing` (U2-07): the home note opened at boot. Its URL is written in place
   (`syncUrl({replace: true})`), so Back leaves the app rather than stopping on
   an empty page, and a narrow screen stays on the list view. */
/* A text field the user may be typing in: focus is never taken from one. */
function isTextEntry(node) {
  if (!node || node === document.body) return false;
  if (node.isContentEditable) return true;
  const tag = node.tagName;
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag !== "INPUT") return false;
  return !["button", "checkbox", "radio", "submit", "reset", "range", "color", "file"]
    .includes((node.type || "text").toLowerCase());
}

/* When a note opens, keyboard focus moves to its title (the row or link that
   opened it is usually redrawn away). Never from a text field, and never for an
   open made before the user did anything (boot, a `?id=` deep link): script
   focus with no prior input counts as :focus-visible and would paint a ring on
   load. The page's first pointer or key press is that test; userActivation is
   not (automation and some navigations report it set at load). */
let userHasActed = false;
for (const type of ["pointerdown", "keydown"]) {
  window.addEventListener(type, () => { userHasActed = true; }, { capture: true, once: true });
}

/* The polite, hidden live region for "Opened <title>", outside the redrawn
   #inspector; made when an open STARTS, so it exists before its first words. */
function noteAnnouncer() {
  let region = document.getElementById("note-announce");
  if (!region) {
    region = el("p", "note-announce");
    region.id = "note-announce";
    region.setAttribute("role", "status");
    region.setAttribute("aria-live", "polite");
    document.body.appendChild(region);
  }
  return region;
}

/* Says what the heading shows (the display title). Cleared, then filled after
   a timeout (not a frame a redraw can race), so a repeat open is said again. */
const ANNOUNCE_DELAY_MS = 50;
function announceOpened() {
  const region = noteAnnouncer();
  const shown = document.querySelector("#inspector .note-title")?.textContent || "note";
  region.textContent = "";
  setTimeout(() => { region.textContent = `Opened ${shown}`; }, ANNOUNCE_DELAY_MS);
}

/* `start` is taken when the open STARTS (what had focus; had the user acted):
   - an open before any input (boot, a `?id=` deep link) never moves focus,
     even if a key is pressed while it loads;
   - focus moves only if it is still on the opener, on <body> (the row was
     redrawn away) or on #inspector (shell.js after a drawer pick); focus the
     user moved while the note loaded stays put (#178 design LOW);
   - an open from the tree COLUMN keeps focus in the tree (renderTree restores
     it, tree.js) and is announced instead; a drawer pick lands on #inspector,
     so it gets the title. */
function focusNoteTitle(start) {
  if (!start.acted) return;
  const active = document.activeElement;
  const inspector = document.getElementById("inspector");
  if (isTextEntry(active)) return;
  if (start.inTree && active !== inspector) {
    announceOpened();
    return;
  }
  const stayed = !active || active === document.body || active === start.opener
    || active === inspector;
  if (!stayed) return;
  const title = document.querySelector("#inspector .note-title");
  if (title) title.focus({ preventScroll: true });
}

export async function openNote(id, { origin, landing = false } = {}) {
  /* Before any await: the rebuild detaches the opener. Only the tree COLUMN
     keeps focus; a drawer pick goes to the title (a phone hides #inspector). */
  const opener = document.activeElement;
  const inTree = Boolean(opener?.closest?.("#tree")) && !isDrawer("tree");
  const start = { opener, acted: userHasActed, inTree };
  if (start.acted) noteAnnouncer();
  const from = origin || clickedOrigin;
  clickedOrigin = null;
  /* A7: ask BEFORE the dispatch below, which is what destroys the draft.
     Only when there is something to lose — a guard that prompted on every
     reopen would make the app unusable and would be the over-reaching form of
     this fix. Refused while a "Replace on disk" is in flight (ruling 4): the
     note it is replacing must stay the open one. */
  if (refuseWhileReplacing()) return;
  if (!(await confirmDiscardDraft())) return;
  dispatch({ selectedId: id, editing: false, saveStatus: "saved", noteOrigin: backLabel(from) });
  syncUrl({ replace: landing });
  if (!landing) document.body.dataset.view = "note";
  try {
    const query = state.sessionId ? `?session_id=${encodeURIComponent(state.sessionId)}` : "";
    const note = await api(`/api/notes/${encodeURIComponent(id)}${query}`);
    /* Stale: the user moved on while this was out (another note, or the brand
       link home, U2-01). Showing it now would put a note under a URL that does
       not name it. */
    if (state.selectedId !== id) return;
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
    focusNoteTitle(start);
  } catch (error) {
    if (state.selectedId !== id) return;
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
 * Success shows "Copied" beside the button. A refusal (a denied permission) is
 * reported, never swallowed: in a toast (U2-26), so the button row keeps its
 * size, and the status is cleared. Both are written with textContent. No
 * `obsidian://` link (RM-23.D1). */
function copyPathControl(note) {
  const path = note.abs_path || note.vault_path;
  if (!path || !window.isSecureContext || !navigator.clipboard) return null;
  const wrap = el("span", "copy-path");
  const button = withIcon(el("button", "ghost-btn"), "copy", "Copy path");
  button.type = "button";
  button.title = path;
  const status = el("span", "copy-path-state");
  status.setAttribute("role", "status");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(path);
      status.textContent = "Copied";
    } catch (error) {
      status.textContent = "";
      toast(COPY_FAILED, "error");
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
  wireLinks();
  const note = state.note;
  /* U2-26: the reading position, carried across Edit and back. Read from the
     view being replaced, so it is captured BEFORE the wipe below. */
  const anchor = captureAnchor(note);
  host.textContent = "";
  if (!note) {
    /* U2-07: with no home note in the tree, a designed welcome; otherwise the
       plain prompt. Not before the tree has loaded, so boot does not flash it. */
    host.appendChild(state.tree && !homeNoteId()
      ? welcomePanel() : el("p", "empty", "Select a note from the vault, or search."));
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
  const back = withIcon(el("button", "ghost-btn back-btn"), "arrow-left", state.noteOrigin || "Back");
  back.type = "button";
  back.addEventListener("click", returnToList);
  head.appendChild(back);

  /* U2-11: the folder breadcrumb above the title; each segment opens the
     folder view (an in-app `?folder=` link, answered by links.js). */
  const crumbs = breadcrumb(note.vault_path);
  if (crumbs) head.appendChild(crumbs);
  const title = el("h1", "note-title", displayTitle(note.title, note.vault_path));
  /* Focusable by script only (focusNoteTitle), never a Tab stop. */
  title.tabIndex = -1;
  head.appendChild(title);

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

  /* U2-26: the save state belongs to the editor; in read mode "Saved" says
     nothing. setSaveStatus finds no node then, which is what it expects. */
  if (state.editing) {
    const status = el("span", "save-state");
    drawSaveState(status, state.saveStatus);
    status.dataset.state = state.saveStatus;
    bar.appendChild(status);
  }

  /* Read-only too: copying a path mutates nothing. */
  const copy = copyPathControl(note);
  if (copy) bar.appendChild(copy);

  if (!readOnly) {
    /* U2-11: a switch, not a button whose label was either a state or an action. */
    bar.appendChild(draftSwitch(note, toggleDraft));

    if (note.movable) {
      const move = withIcon(el("button", "ghost-btn move-btn"), "folder-input", "Move");
      move.type = "button";
      move.addEventListener("click", () => moveNote(move));
      bar.appendChild(move);
    }

    const del = withIcon(el("button", "ghost-btn"), "trash-2", "Delete");
    del.type = "button";
    del.addEventListener("click", deleteNote);
    bar.appendChild(del);
  }
  head.appendChild(bar);

  /* U2-11: the metadata block is one meta line (`Note · Vault · Dec 9`) and the
     tags as chips that set the tag filter; the raw path is gone (the breadcrumb
     and Copy path carry it). */
  const fm = el("div", "frontmatter");
  fm.appendChild(metaLine(note));
  const chips = tagChips(note.tags, applyTag);
  if (chips) fm.appendChild(chips);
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
    if (anchor && anchor.kind === "edit") placeCaret(area, anchor.offset);
    else area.focus();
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
  decorateLinks(body);
  host.appendChild(body);
  if (anchor && anchor.kind === "read") revealHeading(body, anchor);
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
  } catch (error) {
    dispatch({});   /* redraw the switch from the unchanged payload */
    toast(error.message, "error");
  }
}

/* U2-11: the Move dialog (js/move_dialog.js) — a folder picker over the gated
   tree, never a typed browser prompt. Escape and Cancel give focus back to the
   Move button; success reopens the note and focuses its new Move button. */
function moveNote(button) {
  const note = state.note;
  openMoveDialog(note, {
    returnFocus: button,
    onMoved: async () => {
      bumpCorpusRevision();
      toast("Moved");
      await openNote(note.id);
      /* Awaited: the tree's dispatch redraws the note bar, and focus given to
         the Move button before that would go with the old button. */
      await loadTree();
      const again = document.querySelector("#inspector .move-btn");
      if (again) again.focus();
    },
  });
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

/* ONE OPEN AT A TIME, AND EACH OPEN OWNS ITS LISTENERS (PR #149 ruling 1).
 *
 * Every use of `#confirm-dialog` goes through here. Each open gets its own
 * AbortController; every listener the open adds is bound to its signal, and the
 * close aborts it, so a handler from an earlier open can never fire under a
 * later label. While a dialog is open, a new open is REFUSED (null), never
 * merged into, relabelled or reused. Round 2 of the review found what reuse
 * did: a Back that retitled an open Replace or Delete left that action bound,
 * and "Discard changes" then wrote the draft over disk or sent a DELETE.
 *
 * `onClose(ok)` runs once, after the abort. `confirmOpen` stays set until the
 * close event, which is queued, so the gap between a click and its close
 * still counts as open.
 */
let confirmOpen = null;

export function confirmIsOpen() {
  return confirmOpen !== null || $("confirm-dialog").open;
}

function openConfirm(fields, onClose) {
  if (confirmIsOpen()) return null;
  const parts = configureConfirm(fields);
  const controller = new AbortController();
  confirmOpen = controller;
  parts.dialog.addEventListener("close", () => {
    controller.abort();
    confirmOpen = null;
    onClose(parts.dialog.returnValue === "ok");
  }, { signal: controller.signal });
  parts.dialog.showModal();
  return { ...parts, signal: controller.signal };
}

/* The same, as a promise of the answer. A refused open answers false: the
   question was not asked, so nothing proceeds on it. */
function askConfirm(fields) {
  return new Promise((resolve) => {
    if (!openConfirm(fields, resolve)) resolve(false);
  });
}

/* Ask before throwing away an in-progress edit. Resolves true to proceed.
 *
 * A7. Opening another note calls `dispatch({ note, draftBody: note.body })`,
 * which overwrites the draft — and after a 409 that reopen is the ONLY exit the
 * interface offers, so the advice destroyed the work. Measured, not assumed:
 * the text survives the conflict and survives retries; reopening is what kills
 * it. This is the consent that was missing.
 *
 * Exported for main.js's onPopState (UI-13): Back and Forward ask through this
 * same prompt rather than a second copy of it. Asked while another prompt is
 * open, it is refused and resolves false (ruling 1).
 */
export function confirmDiscardDraft() {
  if (!hasUnsavedDraft()) return Promise.resolve(true);
  return askConfirm({
    title: "Discard your unsaved changes?",
    text: `"${state.note.title}" has edits that were never saved. Leaving this `
      + `note discards them; there is no undo.`,
    okLabel: "Discard changes",
    gateOnTitle: false,
  });
}

/* A "Replace on disk" is in flight from its click, through its GET and its
   confirm, to the PUT's answer (ruling 4). Back and Forward restore the URL
   and do nothing else while it is (main.js); opening another note and Delete
   are refused, the conservative reading, so the note being replaced cannot
   change or vanish under it. */
let replaceInFlight = false;

export function replaceIsInFlight() {
  return replaceInFlight;
}

/* Exported for the brand link (main.js, goHome), which is held the same way. */
export const REPLACE_IN_PROGRESS = "Replace on disk is still in progress";

function refuseWhileReplacing() {
  if (!replaceInFlight) return false;
  toast(REPLACE_IN_PROGRESS, "error");
  return true;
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
 * SNAPSHOT AT CLICK TIME (PR #149 ruling 3). The note's id and the draft are
 * taken when the button is clicked, and the PUT sends only that snapshot; it
 * never reads `state.draftBody` later. Read lazily, the body came from
 * whichever note was open at PUT time: after Back, Discard and another note,
 * the PUT wrote the new note's text over the old one. The base `body_hash` is
 * NOT in the snapshot: the PUT must carry the fresh one from the GET, and the
 * base is the one the server just refused.
 *
 * Text typed after the click is not lost and not reported as saved: the PUT
 * saves the snapshot, and the draft is cleared only when it still equals the
 * snapshot (ruling 5). Otherwise the editor keeps the newer text, unsaved.
 */
async function overwriteOnDisk(button) {
  if (replaceInFlight || confirmIsOpen()) return;
  const note = state.note;
  const snapshot = { noteId: note.id, body: state.draftBody };
  replaceInFlight = true;
  /* `aria-busy` for the whole flight: assistive tech hears the wait, and the
     browser tests read "false" as "the flight is over". */
  button.setAttribute("aria-busy", "true");
  try {
    await replaceOnDisk(note, snapshot);
  } finally {
    replaceInFlight = false;
    button.setAttribute("aria-busy", "false");
  }
}

/* The open note is still the one the snapshot was taken from. Checked before
   the confirm opens and again before the PUT; a late openNote response
   (pre-existing, deferred) is the route that can change it. */
function snapshotStillOpen(snapshot, note) {
  if (state.note && state.note.id === snapshot.noteId) return true;
  toast(`Not saved: "${note.title}" is no longer the open note`, "error");
  return false;
}

async function replaceOnDisk(note, snapshot) {
  let fresh;
  try {
    /* Carries `session_id` like `openNote` — without it this read is
       unattributed in telemetry, and it is a read the user genuinely made. */
    const query = state.sessionId
      ? `?session_id=${encodeURIComponent(state.sessionId)}` : "";
    fresh = await api(`/api/notes/${encodeURIComponent(snapshot.noteId)}${query}`);
  } catch (error) {
    toast(error.message, "error");
    return;
  }
  if (!snapshotStillOpen(snapshot, note)) return;

  const where = fresh.vault_path || note.vault_path || "the stored copy";
  const ok = await askConfirm({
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
  if (!ok || !snapshotStillOpen(snapshot, note)) return;

  try {
    const result = await api(`/api/notes/${encodeURIComponent(snapshot.noteId)}`, {
      method: "PUT",
      body: { body_hash: fresh.body_hash, body: snapshot.body },
    });
    note.body = snapshot.body;
    note.body_hash = result.body_hash;
    note.html = result.html;
    /* The other successful save — same bump, same reason as saveNote. */
    bumpNoteRevision(note.id);
    if (state.note === note && state.draftBody === snapshot.body) {
      dispatch({ saveStatus: "saved", editing: false });
      toast("Saved — the version on disk was replaced");
    } else {
      setSaveStatus("dirty");
      toast("Saved the text from when you clicked Replace; later edits are unsaved");
    }
  } catch (error) {
    /* The draft stays exactly as it is (ruling 5). */
    setSaveStatus("conflict");
    toast(error.message, "error");
  }
}

/* Offer the way out, WITHOUT a dispatch — the user is still holding text and a
   rebuild would take their caret. Injected next to the save indicator rather
   than rendered by renderInspector for exactly that reason. */
function showConflictAction() {
  const bar = document.querySelector(".note-bar");
  if (!bar || bar.querySelector(".conflict-action")) return;
  const button = withIcon(el("button", "ghost-btn conflict-action"), "refresh-cw",
    "Replace on disk");
  button.type = "button";
  button.addEventListener("click", () => overwriteOnDisk(button));
  bar.appendChild(button);
}

function deleteNote() {
  if (refuseWhileReplacing()) return;
  const note = state.note;
  const opened = openConfirm({
    title: "Delete note",
    text: `This permanently deletes "${note.title}", its chunks, and its vault file.`,
    okLabel: "Delete",
    gateOnTitle: true,
  }, async (ok) => {
    if (!ok) return;
    try {
      await api(`/api/notes/${encodeURIComponent(note.id)}`, {
        method: "DELETE",
        body: { confirm: true, expected_title: input.value },
      });
      bumpCorpusRevision();
      dispatch({ note: null, selectedId: null });
      loadTree();
      toast("Deleted");
    } catch (error) { toast(error.message, "error"); }
  });
  if (!opened) return;
  const { input, ok, signal } = opened;

  /* The confirm button stays disabled until the typed title matches. The
     server checks it again — this is the convenience layer, not the control.
     Bound to this open's signal, so the close removes it. */
  input.addEventListener("input", () => { ok.disabled = input.value !== note.title; }, { signal });
  input.focus();
}
