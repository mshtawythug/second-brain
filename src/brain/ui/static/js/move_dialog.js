/* The Move dialog (U2-11): replaces the bare browser prompt the Move button used.
 *
 * A typed path is how notes end up in misspelled folders, so the dialog offers a
 * folder picker (`picker.js`) listing only the folders the reader can already
 * see — the gated tree (`state.tree`), vault folders only, since ingested paths
 * are derived and cannot be moved into — plus "New folder…", which reveals a text
 * field. Built in JS (PR-R does not edit index.html), on the shared `.modal`
 * family's classes.
 *
 * Escape and Cancel close it and return focus to the Move button; a server error
 * stays inside the dialog as text (`role="alert"`), the dialog open; success
 * closes it and hands over to `onMoved`. One open at a time: a second open while
 * one is showing is refused.
 */

import { api } from "/static/js/api.js";
import { el } from "/static/js/dom.js";
import { upgradeSelect } from "/static/js/picker.js";
import { state } from "/static/js/store.js";

/* The "New folder…" option's value. A NUL cannot occur in a folder path, so it
   can never collide with a real one. */
const NEW_FOLDER = "\u0000new";
const ROOT_LABEL = "Vault root";
const INGESTED_ROOT = "_ingested";

let openDialog = null;

/* Every vault folder in `tree`, depth-first, by path. */
export function folderPaths(tree) {
  const found = [];
  const walk = (node) => {
    for (const child of (node && node.children) || []) {
      const path = child.path || "";
      if (!path || path === INGESTED_ROOT || path.startsWith(`${INGESTED_ROOT}/`)) continue;
      found.push(path.replace(/\/+$/, ""));
      walk(child);
    }
  };
  walk(tree);
  return found;
}

function currentFolder(note) {
  const path = note.vault_path || "";
  return path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
}

function folderSelect(note) {
  const select = el("select");
  select.dataset.upgrade = "picker";
  select.id = "move-folder";
  select.appendChild(new Option(ROOT_LABEL, ""));
  const folders = folderPaths(state.tree);
  /* The note's own folder is always offered, and chosen. The tree can lack it
     (a folder holding only confidential notes is hidden from the strict tree,
     or the tree failed to load), and an unlisted value would leave the select
     on "" — the vault root — so Move would move the note there unasked
     (review @ 6f1c062b). The folder is the open note's own, so listing it
     reveals nothing. */
  const here = currentFolder(note);
  if (here && !folders.includes(here)) folders.unshift(here);
  for (const path of folders) select.appendChild(new Option(path, path));
  select.appendChild(new Option("New folder…", NEW_FOLDER));
  select.value = here;
  return select;
}

function field(caption, control) {
  const label = el("label", "field");
  label.append(el("span", null, caption), control);
  return label;
}

function buildDialog(note) {
  const dialog = el("dialog", "modal move-dialog");
  dialog.setAttribute("aria-labelledby", "move-title");
  const form = el("form", "modal-body");
  form.method = "dialog";
  const heading = el("h2", null, "Move note");
  heading.id = "move-title";
  const text = el("p", "move-text", `Choose the folder for "${note.title}".`);
  const select = folderSelect(note);
  const newInput = el("input");
  newInput.type = "text";
  newInput.id = "move-new";
  newInput.autocomplete = "off";
  newInput.placeholder = "e.g. projects/archive";
  const newField = field("New folder", newInput);
  newField.classList.add("move-new-field");
  const error = el("p", "move-error");
  error.setAttribute("role", "alert");
  const actions = el("menu", "modal-actions");
  const cancel = el("button", "ghost-btn", "Cancel");
  cancel.type = "button";
  const submit = el("button", "accent-btn", "Move");
  submit.type = "submit";
  actions.append(cancel, submit);
  form.append(heading, text, field("Folder", select), newField, error, actions);
  dialog.appendChild(form);
  showNewField(dialog, false);
  showErrorLine(dialog, false);
  return { dialog, form, select, newInput, error, cancel, submit };
}

function showErrorLine(dialog, shown) {
  for (const line of dialog.querySelectorAll(".move-error")) line.hidden = !shown;
}

function showError(parts, message) {
  parts.error.textContent = message;
  showErrorLine(parts.dialog, true);
}

function showNewField(dialog, shown) {
  for (const row of dialog.querySelectorAll(".move-new-field")) row.hidden = !shown;
}

/* Move is offered only when the form names a folder other than the note's
   own: moving a note to where it already is does nothing. */
function syncSubmit(parts, note) {
  parts.submit.disabled = chosenFolder(parts) === currentFolder(note);
}

/* The folder the form names, or null when "New folder…" is chosen and empty. */
function chosenFolder(parts) {
  if (parts.select.value !== NEW_FOLDER) return parts.select.value;
  const typed = parts.newInput.value.trim().replace(/^\/+|\/+$/g, "");
  return typed || null;
}

async function submitMove(note, parts, onMoved) {
  const folder = chosenFolder(parts);
  if (folder === currentFolder(note)) return;
  if (folder === null) {
    showError(parts, "Name the new folder.");
    parts.newInput.focus();
    return;
  }
  parts.submit.disabled = true;
  showErrorLine(parts.dialog, false);
  try {
    await api(`/api/notes/${encodeURIComponent(note.id)}/move`, {
      method: "POST", body: { confirm: true, new_folder: folder },
    });
  } catch (error) {
    syncSubmit(parts, note);
    showError(parts, error.message || "The note could not be moved.");
    return;
  }
  parts.dialog.close("moved");
  await onMoved();
}

/* Open the dialog for `note`. `returnFocus` gets focus back on Escape or Cancel;
   `onMoved()` runs after a successful move. Returns false when one is open. */
export function openMoveDialog(note, { returnFocus, onMoved }) {
  if (openDialog) return false;
  const parts = buildDialog(note);
  document.body.appendChild(parts.dialog);
  upgradeSelect(parts.select, {
    filter: true, filterLabel: "Filter folders", emptyText: "No folders match",
  });
  parts.select.addEventListener("change", () => {
    const wanted = parts.select.value === NEW_FOLDER;
    showNewField(parts.dialog, wanted);
    syncSubmit(parts, note);
    if (wanted) parts.newInput.focus();
  });
  parts.newInput.addEventListener("input", () => syncSubmit(parts, note));
  syncSubmit(parts, note);
  parts.cancel.addEventListener("click", () => parts.dialog.close("cancel"));
  parts.form.addEventListener("submit", (event) => {
    event.preventDefault();
    submitMove(note, parts, onMoved);
  });
  parts.dialog.addEventListener("close", () => {
    const moved = parts.dialog.returnValue === "moved";
    parts.dialog.remove();
    openDialog = null;
    if (!moved && returnFocus && returnFocus.isConnected) returnFocus.focus();
  });
  openDialog = parts.dialog;
  parts.dialog.showModal();
  const trigger = parts.dialog.querySelector(".picker-trigger");
  (trigger || parts.select).focus();
  return true;
}
