/* The editor is the only local recovery buffer. A protected note contributes
   no title, path, metadata or preview to this view. */
import { recoveryText } from "/static/js/note_details.js";
import { el, toast } from "/static/js/dom.js";
import { state } from "/static/js/store.js";
import { discardRecovery, reloadNote, requestRefresh } from "/static/js/note_refresh.js";

function control(host, css, label, run) {
  const button = el("button", "ghost-btn refresh-control " + css, label);
  button.type = "button";
  button.addEventListener("click", () => run(button));
  host.appendChild(button);
}

function notice(head, text) {
  const panel = el("div", "note-refresh");
  const message = el("p", "", text);
  message.setAttribute("role", "status");
  panel.appendChild(message);
  head.appendChild(panel);
  return panel;
}

export function conflict(head, askDiscard, overwrite, review) {
  if (!head || head.querySelector(".note-refresh")) return;
  if (state.details?.dirty) {
    const panel = notice(head, "This note changed. Review your edits before saving again.");
    control(panel, "reload-note", "Reload file", () => reloadNote(askDiscard));
    control(panel, "review-details", "Review changes", review);
    return;
  }
  const panel = notice(head, "The file changed. Keep editing, reload the file or review replacing it.");
  control(panel, "reload-note", "Reload file", () => reloadNote(askDiscard));
  control(panel, "conflict-action", "Replace on disk", overwrite);
}

async function copyDraft() {
  try {
    await navigator.clipboard.writeText(recoveryText());
    toast("Copied draft");
  } catch {
    toast("Select and copy the draft below.", "error");
  }
}

export function recovery(head, note, askDiscard) {
  const panel = notice(head, note.blocked + (note.recovery ? " Your unsaved text is below." : ""));
  if (!note.deletionPending) control(panel, "retry-note", "Check again", requestRefresh);
  if (note.recovery) {
    if (state.details?.dirty || state.detailSave) {
      panel.appendChild(el("pre", "changed-details", recoveryText(false)));
    }
    control(panel, "copy-draft", "Copy draft", copyDraft);
    control(panel, "discard-draft", "Discard draft", async () => {
      if (await askDiscard() && state.note === note) discardRecovery();
    });
  }
}
