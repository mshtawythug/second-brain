/* The Ingest tab: the form, its Paste / File switch, and the job panel (RM-11, RM-13;
 * Ingest spec §8).
 *
 * LAZY. Nothing here runs at boot except `wireIngest()` attaching listeners. The
 * first time the tab is shown it loads `GET /api/ingest/config` — the tab
 * hard-codes no limit and no list — and resumes the jobs this browser tab
 * submitted before a reload. The form's fieldset ships DISABLED in index.html
 * and only a config that says ingest is allowed enables it, so a read-only or
 * LAN-bound server shows its reason instead of a form that can only fail.
 *
 * Wire after the tab switcher. Retained disclosures are refreshed on
 * entry, restoration and changes to document access.
 *
 * The job row is drawn by ingest_view.js; polling and storage are jobs.js; file
 * mode's staging and drop zone are ingest_file.js; inbox mode's list is
 * ingest_inbox.js (RM-40). Tags, sensitivity and the summary switch are shared by
 * every mode. Every server string reaches the page as text.
 *
 * TWO LISTS (UI-03). The job panel is the jobs THIS browser tab submitted (its
 * remembered ids, polled); "Recent jobs" below it is the server's history,
 * `GET /api/jobs`, drawn by ingest_history.js. This module refreshes it when the
 * tab is shown and when a job it tracks settles; it never polls the list.
 *
 * NOTHING PICKED, NOTHING TO INGEST (U2-30). In inbox mode the Ingest button is
 * disabled, not hidden, until a file is picked, and a hint beside it says why
 * (the button's aria-describedby while it shows). Paste and file mode keep their
 * own messages on submit: a paste has nothing to pick, and file mode's staging
 * says what it waits for.
 */

import { $, el, radioInput, toast } from "/static/js/dom.js";
import { api } from "/static/js/api.js";
import { onPrivateSearchChange, privateSearchMode } from "/static/js/private_search.js";
import {
  activateJob, beginRead, currentResult, isIngest, jobAction, onJobChange, unavailable, validDocument,
} from "/static/js/job_access.js";
import {
  JOB_ID_RE, MAX_REMEMBERED, cancelJob, forget, markSettled, nextState, pollJob, rememberedJobs,
  submitJob, wasSettled,
} from "/static/js/jobs.js";
import {
  announcement, createJobRow, isSettled, updateJobRow,
} from "/static/js/ingest_view.js";
import {
  acceptsFiles, describeFileLimits, fileProblem, submitStagedFile, wireFileMode,
} from "/static/js/ingest_file.js";
import {
  inboxProblem, showInbox, submitInboxFile, wireInboxMode,
} from "/static/js/ingest_inbox.js";
import { refreshHistory, validateHistory } from "/static/js/ingest_history.js";

const UNAVAILABLE = {
  read_only: "This server is read-only.",
  requires_loopback: "Ingest is available only when brain ui is bound to this machine. "
    + "From a terminal, use brain ingest.",
  jobs_unavailable: "The job runner is not available on this server.",
};

/* id -> { record, row, stop } for every job the panel shows. */
const jobs = new Map();
let config = null;
let loading = null;
/* True while a submit is in flight: the button waits for it. */
let submitting = false;

function bytes(text) {
  return new TextEncoder().encode(text).length;
}

function formatBytes(n) {
  return n >= 1024 * 1024 ? `${(n / (1024 * 1024)).toFixed(1)} MiB` : `${n} bytes`;
}

/* Clear, then set on the next frame: a screen reader may not re-read a live
   region whose new text equals its old text ("Paste job: Added" twice). */
function announce(text) {
  if (!text) return;
  const region = $("ingest-announce");
  region.textContent = "";
  requestAnimationFrame(() => { region.textContent = text; });
}

function showError(message) {
  const node = $("ingest-error");
  node.textContent = message || "";
  node.hidden = !message;
}

/* The hint beside Ingest: built once by wireIngest(), beside the button, and
   shown while the button is blocked. */
function buildSubmitHint() {
  const hint = el("p", "ingest-submit-hint");
  hint.id = "ingest-submit-hint";
  $("ingest-submit").before(hint);
  $("ingest-submit-hint").hidden = true;
}

/* Ingest is enabled unless a submit is in flight or inbox mode has no pick. */
function syncSubmit() {
  const blocked = mode() === "inbox" ? inboxProblem() : "";
  const button = $("ingest-submit");
  button.disabled = submitting || Boolean(blocked);
  $("ingest-submit-hint").textContent = blocked;
  $("ingest-submit-hint").hidden = !blocked;
  if (blocked) button.setAttribute("aria-describedby", "ingest-submit-hint");
  else button.removeAttribute("aria-describedby");
}

function syncEmpty() {
  $("ingest-jobs-empty").hidden = jobs.size > 0;
}

function fillControls(cfg) {
  const select = $("ingest-content-type");
  select.replaceChildren(...cfg.content_types.map((type) => new Option(type, type)));
  select.value = cfg.default_content_type;
  const group = $("ingest-sensitivity");
  for (const old of group.querySelectorAll(".ingest-radio")) old.remove();
  for (const level of cfg.sensitivity_levels.slice().sort(
    (a, b) => (a === cfg.default_sensitivity ? -1 : b === cfg.default_sensitivity ? 1 : 0),
  )) {
    const wrap = el("div", "ingest-radio");
    const input = radioInput();
    input.name = "ingest-sensitivity";
    input.id = `ingest-sensitivity-${level}`;
    input.value = level;
    input.checked = level === cfg.default_sensitivity;
    const label = el("label", "", level);
    label.htmlFor = input.id;
    wrap.append(input, label);
    group.append(wrap);
  }
  $("ingest-body-hint").textContent =
    `Up to ${formatBytes(cfg.limits.paste_body_bytes)}. Credential-like strings are `
    + "checked by the secret guard before anything is saved.";
  describeFileLimits(cfg);
  /* File mode is offered only when this server accepts at least one type. */
  $("ingest-mode-file").disabled = !acceptsFiles(cfg);
}

function mode() {
  if ($("ingest-mode-file").checked) return "file";
  return $("ingest-mode-inbox").checked ? "inbox" : "paste";
}

function onModeChange() {
  const current = mode();
  $("ingest-paste-fields").hidden = current !== "paste";
  $("ingest-file-fields").hidden = current !== "file";
  $("ingest-inbox-fields").hidden = current !== "inbox";
  showError("");
  syncSubmit();
  if (current === "inbox") {
    showInbox();
  } else if (config) {
    /* The inbox preselects its folder's level; leaving it restores this mode's. */
    const input = document.getElementById(`ingest-sensitivity-${config.default_sensitivity}`);
    if (input) input.checked = true;
  }
}

async function loadConfig() {
  const notice = $("ingest-unavailable");
  try {
    config = await api("/api/ingest/config");
  } catch (error) {
    notice.textContent = "Could not load the ingest settings. Reload the page to retry.";
    notice.hidden = false;
    return;
  }
  fillControls(config);
  if (!config.enabled) {
    notice.textContent = UNAVAILABLE[config.reason] || "Ingest is not available on this server.";
    notice.hidden = false;
    return;
  }
  notice.hidden = true;
  $("ingest-fieldset").disabled = false;
}

function track(record, { immediate }) {
  if (!access.visible() || !isIngest(record.kind)) record.result = null;
  const row = createJobRow(record);
  $("ingest-jobs").prepend(row);
  const entry = { record, row, stop: () => {} };
  jobs.set(record.id, entry);
  while (jobs.size > MAX_REMEMBERED) {
    const [oldest] = jobs.keys();
    drop(oldest);
  }
  syncEmpty();
  if (isSettled(record)) {
    refreshReceipt(entry);
    refreshHistory(access.visible());
  } else {
    entry.stop = pollJob(record.id, {
      immediate, generation: access.generation,
      accepts: job => isIngest(job.kind) && (entry.record.quiet || entry.record.kind === job.kind),
      onUpdate: (snapshot) => apply(record.id, fromSnapshot(snapshot)),
      onGone: () => {
        /* Seen finished before: an ordinary eviction (1 h, or past 50 jobs), so
           there is nothing to report. Never seen finished: the outcome is lost. */
        const evicted = wasSettled(record.id);
        forget(record.id);
        if (evicted) {
          drop(record.id);
          syncEmpty();
        } else {
          apply(record.id, { gone: true });
        }
      },
      onUnreachable: () => apply(record.id, { unreachable: true }),
    });
  }
}

function drop(id) {
  const entry = jobs.get(id);
  entry.stop();
  entry.read?.abort();
  entry.row.remove();
  jobs.delete(id);
}

/* The record fields a snapshot carries. Events are merged by seq, not replaced:
   a poll returns only the ones newer than the last seen. */
function fromSnapshot(snapshot) {
  return {
    kind: snapshot.kind,
    createdAt: snapshot.created_at,
    state: snapshot.state,
    cancellable: snapshot.cancellable,
    cancelRequested: snapshot.cancel_requested,
    result: snapshot.result,
    error: snapshot.error,
    newEvents: snapshot.events || [],
    unreachable: false,
  };
}

function apply(id, change) {
  const entry = jobs.get(id);
  if (!entry) return;
  const before = entry.record;
  /* Terminal state stays fixed. Data can still be withdrawn by reload(). A poll or a cancel answer that was already in flight
     when the row settled is older than what the row shows; letting it through
     would put a finished job back to "running" and offer Cancel again. */
  if (isSettled(before)) return;
  const { newEvents = [], ...fields } = change;
  const seen = new Set(before.events.map((e) => e.seq));
  const record = {
    ...before,
    ...fields,
    /* Sticky for the same reason: a poll sent before the cancel still says false,
       and still says "running" (UI-04). */
    state: "state" in fields ? nextState(before.state, fields.state) : before.state,
    cancelRequested: before.cancelRequested || Boolean(fields.cancelRequested),
    /* Only a real snapshot restores the row; an "unreachable" note does not. */
    quiet: before.quiet && !("state" in fields),
    events: [...before.events, ...newEvents.filter((e) => !seen.has(e.seq))],
  };
  if (!access.visible() || !isIngest(record.kind)) record.result = null;
  entry.record = record;
  updateJobRow(entry.row, record);
  if (isSettled(record)) {
    entry.stop();
    if (!record.gone) markSettled(id);
    refreshReceipt(entry);
    refreshHistory(access.visible());
  }
  /* A job resumed after a reload is not news: its first answer only restores
     the row, so it is drawn and not announced. */
  const moved = before.state !== record.state || before.gone !== record.gone;
  if (moved && !before.quiet) announce(announcement(record));
}

function newRecord(snapshot) {
  return {
    id: snapshot.id,
    kind: snapshot.kind,
    createdAt: snapshot.created_at,
    state: snapshot.state,
    cancellable: snapshot.cancellable,
    cancelRequested: snapshot.cancel_requested,
    events: snapshot.events || [],
    result: snapshot.result,
    error: snapshot.error,
    gone: false,
    unreachable: false,
    cancelNote: "",
  };
}

function pendingRecord(id) {
  return { ...newRecord({ id, kind: "ingest.paste", state: "queued", events: [] }),
           cancellable: false, quiet: true };
}

function resumeRemembered() {
  for (const id of rememberedJobs().reverse()) {
    if (JOB_ID_RE.test(id) && !jobs.has(id)) track(pendingRecord(id), { immediate: true });
  }
}

/* The fields both modes send. */
function readCommon() {
  const checked = $("ingest-sensitivity").querySelector("input:checked");
  return {
    tags: $("ingest-tags").value.split(",").map((t) => t.trim()).filter(Boolean),
    sensitivity: checked ? checked.value : config.default_sensitivity,
    enrich: !$("ingest-no-enrich").checked,
  };
}

function readForm() {
  return {
    title: $("ingest-title").value.trim(),
    body: $("ingest-body").value,
    content_type: $("ingest-content-type").value,
    ...readCommon(),
  };
}

/* The checks the server repeats; here they save a round trip and keep the form. */
function problem(paste) {
  if (!paste.title) return "Give the paste a title.";
  if (!paste.body.trim()) return "Paste some text to ingest.";
  const size = bytes(paste.body);
  const limit = config.limits.paste_body_bytes;
  if (size > limit) return `The text is ${formatBytes(size)}; the limit is ${formatBytes(limit)}.`;
  return "";
}

async function submitPaste() {
  const paste = readForm();
  const message = problem(paste);
  showError(message);
  if (message) return null;
  const snapshot = await submitJob("/api/ingest/paste", paste);
  $("ingest-title").value = "";
  $("ingest-body").value = "";
  return snapshot;
}

async function submitFile() {
  const message = fileProblem();
  showError(message);
  if (message) return null;
  return submitStagedFile(readCommon());
}

async function submitInbox() {
  const message = inboxProblem();
  showError(message);
  if (message) return null;
  return submitInboxFile(readCommon());
}

const SUBMIT = { paste: submitPaste, file: submitFile, inbox: submitInbox };

async function onSubmit(event) {
  event.preventDefault();
  if (!config || !config.enabled) return;
  const version = access.generation();
  submitting = true;
  syncSubmit();
  try {
    const snapshot = await SUBMIT[mode()]();
    if (!snapshot) return;
    const record = newRecord(snapshot);
    const stale = version !== access.generation() && record.state === "succeeded";
    if (stale) record.result = null;
    track(record, { immediate: false });
    if (stale && access.visible()) reload(jobs.get(record.id));
    announce(announcement(jobs.get(snapshot.id).record));
    $("ingest-tags").value = "";
  } catch (error) {
    showError(error.code === "unknown_field" ? "Check the submitted fields and try again." : error.message);
  } finally {
    submitting = false;
    syncSubmit();
  }
}

/* aria-disabled, NOT `disabled`, while the request is in flight: a disabled
   button drops keyboard focus to <body>, and focus must stay on the button so
   that, once the button goes away, ingest_view.js can hand it to the row. */
async function onCancel(row, button) {
  const id = row.dataset.jobId;
  if (button.getAttribute("aria-disabled") === "true") return;
  button.setAttribute("aria-disabled", "true");
  try {
    const version = access.generation();
    const snapshot = await cancelJob(id);
    if (version === access.generation() && snapshot.id === id && snapshot.kind === jobs.get(id)?.record.kind) {
      apply(id, fromSnapshot(snapshot));
    }
  } catch (error) {
    if (error.status === 409) {
      apply(id, { cancellable: false, cancelNote: error.message });
    } else {
      button.removeAttribute("aria-disabled");
      toast(error.message, "error");
    }
  }
}

let access;
function privateId(result) {
  if (privateSearchMode() === "1" && result?.title_withheld === true && result.sensitivity === "confidential"
      && ["ingested", "updated", "skipped", "mirror_repaired"].includes(result.outcome)
      && validDocument(result.document_id)) return result.document_id;
  return null;
}

async function refreshReceipt(entry) {
  const { row, record } = entry;
  if (!access.visible() || !isIngest(record.kind) || privateSearchMode() !== "1" || record.state !== "succeeded"
      || !record.result?.title_withheld || !["normal", "confidential"].includes(record.result.sensitivity)
      || !JOB_ID_RE.test(record.id)) return;
  const signal = beginRead(entry);
  const result = await currentResult(record.id, record.kind, signal, true);
  if (signal.aborted || !access.visible() || result?.outcome !== record.result.outcome) return;
  entry.privateId = privateId(result);
  if (entry.privateId) {
    row.querySelector(".job-withheld").after(jobAction("ghost-btn job-open private-open", "Open document"));
  }
}

async function reload(entry, active = access.visible()) {
  const { record, row } = entry;
  if (record.state !== "succeeded" || !isIngest(record.kind)) return;
  const signal = beginRead(entry);
  entry.privateId = null;
  record.result = null;
  record.pendingRead = active;
  record.unavailable = false;
  updateJobRow(row, record);
  if (!active) return;
  const fresh = await currentResult(record.id, record.kind, signal);
  if (signal.aborted || !access.visible()) return;
  record.result = fresh;
  record.pendingRead = false;
  record.unavailable = !fresh;
  updateJobRow(row, record);
  refreshReceipt(entry);
}

function refresh(active, origin) {
  for (const [id, entry] of jobs) if (id !== origin) reload(entry, active);
  if (!origin || !jobs.has(origin)) refreshHistory(active);
}

async function validate(button, entry) {
  if (!access.visible() || !button.isConnected) return;
  let id;
  if (!entry) {
    id = await validateHistory(button);
  } else {
    const { record } = entry;
    const scoped = Boolean(entry.privateId);
    const expected = entry.privateId || record.result?.document_id;
    const signal = beginRead(entry);
    const fresh = await currentResult(record.id, record.kind, signal, scoped);
    if (signal.aborted || !access.visible() || !button.isConnected) return;
    const current = scoped ? privateId(fresh) : !fresh?.title_withheld && fresh?.document_id;
    if (validDocument(current) && current === expected && fresh.outcome === record.result?.outcome) {
      return current;
    }
    id = null;
  }
  if (id === null) { access.invalidate(); unavailable(); }
  return id;
}

function onJobsClick(event) {
  const target = event.target.closest("[data-action]");
  if (!target) return;
  const row = target.closest(".job");
  const entry = row && jobs.get(row.dataset.jobId);
  if (target.dataset.action === "open") {
    activateJob(event, target, () => validate(target, entry));
  } else if (event.type === "click" && entry) {
    if (target.dataset.action === "cancel") onCancel(row, target);
    if (target.dataset.action === "retry") reload(entry);
  }
}

export function wireIngest() {
  access = onJobChange("ingest", refresh);
  onPrivateSearchChange(() => access.invalidate());
  document.querySelector('.tab[data-tab="ingest"]').addEventListener("click", () => {
    if (!loading) loading = loadConfig().then(resumeRemembered);
  });
  for (const host of [$("ingest-jobs"), $("ingest-history")]) {
    host.addEventListener("auxclick", onJobsClick);
  }
  $("ingest-form").addEventListener("submit", onSubmit);
  $("ingest-jobs").addEventListener("click", onJobsClick);

  $("ingest-history").addEventListener("click", onJobsClick);
  $("ingest-mode").addEventListener("change", onModeChange);
  wireFileMode({ config: () => config, showError, announce });
  buildSubmitHint();
  wireInboxMode({ showError, announce, changed: syncSubmit });
}
