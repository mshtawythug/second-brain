/* The Agent tab: the question form and its turns (RM-18b; roadmap spec RM-18,
 * decisions A1–A10).
 *
 * LAZY, like ingest.js. Nothing runs at boot except `wireAsk()` attaching
 * listeners. The first time the tab is shown it loads `GET /api/ask/config` and
 * resumes the asks this browser tab submitted before a reload. The fieldset
 * ships DISABLED in index.html and only a config that says asking is allowed
 * enables it, so a read-only or LAN-bound server shows its reason (A6).
 *
 * Wire after the tab switcher. Retained disclosures are refreshed on
 * entry, restoration and changes to document access.
 *
 * Polling, cancel and the remembered ids are jobs.js, in the "ask" scope so an
 * ask never turns up in the Ingest tab (plan doc D2). A turn is drawn by
 * ask_view.js, which holds the hardening rules: every server string, the model's
 * answer above all, reaches the page as text. `sessionStorage` holds ask ids
 * only, never a question or an answer (plan doc D3).
 *
 * FOLLOW UP. The page holds the user's questions and parent job ids.
 * Revalidate the chain before activating and submitting it. The server
 * verifies the pairs and their current evidence. A fresh request has no
 * history, and a reload leaves the browser without the original questions.
 *
 * MODES (UI-05). The mode select lists `config.modes`, what the server can run
 * now, and stays hidden when that is hybrid alone. A hybrid ask sends no `mode`
 * (the server's default), so its body is unchanged; any other sends it. A follow-up
 * keeps the mode of the turn it follows: the select is set to it and locked while
 * the follow-up is set up, as Quick answer is.
 *
 * WAITING FOR AN INGEST (A1, plan doc D4). One worker runs ingest and ask jobs,
 * from a FIFO queue. A snapshot carries no queue position, so while an ask is
 * queued the tab reads `GET /api/jobs` and says "waiting for the ingest job" only
 * when an INGEST is AHEAD: running (or cancelling, UI-04), or queued with an
 * earlier `created_at` than the ask's own. An ingest queued after the ask runs
 * after it. The list also carries asks, anonymously (A10, UI-03: no id, nothing
 * named), and those are skipped: an earlier ask is not an ingest.
 *
 * THE MODEL IS DOWN (U2-30). After a `chat_unavailable` failure a notice above
 * the form says so, with the start command the server's own sentence carries
 * (`ask_errors.OLLAMA_UNAVAILABLE`, its backticked span), and stays until an ask
 * succeeds. No liveness probe and no disabled form: /api/ask/config reports
 * configuration, not liveness, and retrying is the user's next action.
 */

import { $, el, toast } from "/static/js/dom.js";
import { firstCode } from "/static/js/inline_code.js";
import { api } from "/static/js/api.js";
import {
  activateJob, beginRead, currentResult, onJobChange, unavailable,
} from "/static/js/job_access.js";
import {
  ASK_KIND, MAX_REMEMBERED, cancelJob, forget, isActive, markSettled, nextState, pollJob,
  rememberedJobs, submitJob, wasSettled,
} from "/static/js/jobs.js";
import {
  citationRef, linkableId, announcement, canFollowUp, createTurn, isSettled, updateTurn, visibleResult,
} from "/static/js/ask_view.js";

const SCOPE = "ask";
const HYBRID = "hybrid";

/* The select's wording per mode; a mode the server adds later shows its name. */
const MODE_LABELS = {
  hybrid: "Hybrid: notes only",
  auto: "Auto: the graph router picks",
  fuse: "Fuse: notes and the entity graph",
  local: "Local: around the people and topics named",
};

/* The failure code that means the local chat model is not answering. */
const CHAT_UNAVAILABLE = "chat_unavailable";

const UNAVAILABLE = {
  read_only: "This server is read-only, so it cannot run the agent.",
  requires_loopback: "The agent is available only when brain ui is bound to this machine. "
    + "From a terminal, use brain ask.",
  jobs_unavailable: "The job runner is not available on this server.",
};

/* id -> { record, row, stop } for every turn the tab shows. */
const turns = new Map();
let config = null;
let loading = null;
let sending = false;
let revision = 0;
let decision = null;
/* The follow-up being set up: { id, parents, mode }, or null for a fresh ask. */
let followUp = null;

function announce(text) {
  if (!text) return;
  const region = $("agent-announce");
  region.textContent = "";
  requestAnimationFrame(() => { region.textContent = text; });
}

function showError(message) {
  const node = $("agent-error");
  node.textContent = message || "";
  node.hidden = !message;
}

/* The model-down notice: shown after a chat_unavailable failure, until a model
   answer succeeds. Built once by wireAsk(), not in index.html, and placed above the
   form. `role` by property: the Agent tab sets no attribute from data. */
function buildModelNotice() {
  const notice = el("p", "agent-model-notice");
  notice.id = "agent-model-notice";
  notice.role = "status";
  $("agent-form").before(notice);
  $("agent-model-notice").hidden = true;
}

function showModelDown(message) {
  const command = firstCode(message);
  const notice = $("agent-model-notice");
  notice.replaceChildren("The local model isn't running. ");
  if (command) {
    notice.append("Start it with ", el("code", "", command), ", then ask again.");
  } else {
    notice.append("Start it, then ask again.");
  }
  $("agent-model-notice").hidden = false;
}

function syncModelNotice(record) {
  // A direct transcript lookup bypasses the model and cannot confirm recovery.
  if (record.state === "succeeded" && !record.gone && !record.result?.call_status
      && record.result?.used_chat !== false) {
    $("agent-model-notice").hidden = true;
  } else if (record.state === "failed" && record.error
             && record.error.code === CHAT_UNAVAILABLE) {
    showModelDown(String(record.error.message || ""));
  }
}

function syncEmpty() {
  $("agent-empty").hidden = turns.size > 0;
}

/* One ask at a time from this tab (plan doc D5): the server has one worker. */
function syncSubmit() {
  const busy = [...turns.values()].some((entry) => !isSettled(entry.record));
  $("agent-submit").disabled = busy || sending;
  $("agent-busy").hidden = !busy;
}

async function loadConfig(version) {
  const notice = $("agent-unavailable");
  try {
    const next = await api("/api/ask/config", { cache: "no-store" });
    if (access.generation() !== version) return;
    config = next;
  } catch (error) {
    if (access.generation() !== version) return;
    notice.textContent = "Could not load the agent settings. Reload the page to retry.";
    notice.hidden = false;
    return;
  }
  $("agent-question-hint").textContent =
    `Up to ${config.max_question_chars} characters. Answers are plain text; `
    + "a number in brackets opens the note it cites.";
  $("agent-follow-up-hint").textContent = followUpHint(config.max_history_turns);
  if (!config.enabled) {
    notice.textContent = UNAVAILABLE[config.reason] || "The agent is not available on this server.";
    notice.hidden = false;
    return;
  }
  notice.hidden = true;
  fillModes(config.modes);
  $("agent-fieldset").disabled = false;
}

/* The modes the server offers now, as text options; hidden when hybrid is all. */
function fillModes(modes) {
  const offered = modeList(modes);
  const select = $("agent-mode");
  select.replaceChildren(...offered.map((mode) => {
    const option = document.createElement("option");
    option.value = mode;
    option.textContent = Object.hasOwn(MODE_LABELS, mode) ? MODE_LABELS[mode] : mode;
    return option;
  }));
  if (offered.includes(HYBRID)) select.value = HYBRID;
  $("agent-mode-field").hidden = !offered.some((mode) => mode !== HYBRID);
}

/* The chosen mode; hybrid while the picker is hidden or empty. */
function chosenMode() {
  const select = $("agent-mode");
  return $("agent-mode-field").hidden || !select.value ? HYBRID : select.value;
}

/* The server's turn cap, never restated here (RM-18c). */
function followUpHint(max) {
  const seen = max === 1 ? "the last question and answer" : `the last ${max} questions and answers`;
  return `The Agent can use ${seen} to plan a search. `
    + "Meeting questions can reuse the earlier person, topic and dates. Quick answer is off.";
}

function fromSnapshot(snapshot) {
  return {
    createdAt: snapshot.created_at,
    state: snapshot.state,
    cancellable: snapshot.cancellable,
    cancelRequested: snapshot.cancel_requested,
    result: visibleResult(snapshot.result),
    error: snapshot.error,
    newEvents: snapshot.events || [],
    unreachable: false,
  };
}

function newRecord(snapshot, question, parents = [], mode = HYBRID) {
  return {
    id: snapshot.id,
    question,
    parents,
    previous: turns.get(parents.at(-1))?.record.question,
    mode,
    createdAt: snapshot.created_at,
    state: snapshot.state,
    cancellable: snapshot.cancellable,
    cancelRequested: snapshot.cancel_requested,
    events: snapshot.events || [],
    result: visibleResult(snapshot.result),
    error: snapshot.error,
    gone: false,
    unreachable: false,
    waitingOnIngest: false,
    cancelNote: "",
  };
}

function apply(id, change) {
  const entry = turns.get(id);
  if (!entry) return;
  const before = entry.record;
  /* A SETTLED TURN IS FINAL, for the reason ingest.js gives: an answer already
     in flight when it settled is older than what it shows. */
  if (isSettled(before)) return;
  const { newEvents = [], ...fields } = change;
  const seen = new Set(before.events.map((e) => e.seq));
  const record = {
    ...before,
    ...fields,
    /* Sticky, as in ingest.js: a stale poll never moves "cancelling" back (UI-04). */
    state: "state" in fields ? nextState(before.state, fields.state) : before.state,
    cancelRequested: before.cancelRequested || Boolean(fields.cancelRequested),
    quiet: before.quiet && !("state" in fields),
    events: [...before.events, ...newEvents.filter((e) => !seen.has(e.seq))],
  };
  if (!access.visible()) record.result = null;
  entry.record = record;
  updateTurn(entry.row, record);
  if (isSettled(record)) {
    entry.stop();
    if (!record.gone) markSettled(id, SCOPE);
    syncModelNotice(record);
  }
  syncSubmit();
  const moved = before.state !== record.state || before.gone !== record.gone;
  if (moved && !before.quiet) announce(announcement(record));
  if (record.state === "queued" && "state" in fields) checkIngestAhead(id);
}

/* True when `stamp` is strictly before `than`. Unparseable is never "before": a
   turn only claims to wait for an ingest it can show is ahead. */
function earlier(stamp, than) {
  const a = Date.parse(stamp);
  const b = Date.parse(than);
  return Number.isFinite(a) && Number.isFinite(b) && a < b;
}

/* D4: is an ingest job ahead of this queued ask? Asks in the list never count
   (UI-03), whatever their state. The queue is FIFO
   (`JobRegistry.run_next` pops its left end), so a queued job counts only when it
   was submitted first. Best effort: on any failure the turn keeps the plain
   "queued" line. */
async function checkIngestAhead(id) {
  let listing;
  try {
    listing = await api("/api/jobs");
  } catch (error) {
    return;
  }
  const asked = turns.has(id) ? turns.get(id).record.createdAt : undefined;
  const ahead = (listing.jobs || []).some((job) => job.kind !== ASK_KIND
    && (isActive(job.state) || (job.state === "queued" && earlier(job.created_at, asked))));
  const entry = turns.get(id);
  if (entry && entry.record.state === "queued" && entry.record.waitingOnIngest !== ahead) {
    apply(id, { waitingOnIngest: ahead });
  }
}

function track(record, { immediate }) {
  if (!access.visible()) record.result = null;
  const row = createTurn(record);
  $("agent-turns").prepend(row);
  const entry = { record, row, stop: () => {} };
  turns.set(record.id, entry);
  while (turns.size > MAX_REMEMBERED) {
    const [oldest] = turns.keys();
    drop(oldest);
  }
  syncEmpty();
  syncSubmit();
  if (isSettled(record)) return;
  entry.stop = pollJob(record.id, {
    immediate, generation: access.generation, accepts: job => job.kind === ASK_KIND,
    onUpdate: (snapshot) => apply(record.id, fromSnapshot(snapshot)),
    onGone: () => {
      /* Seen settled before: the ordinary 10-minute eviction (A10), so the turn
         simply goes. Never seen settled: the answer is lost, and the turn says so. */
      const evicted = wasSettled(record.id, SCOPE);
      forget(record.id, SCOPE);
      if (evicted) {
        drop(record.id);
        syncEmpty();
        syncSubmit();
      } else {
        apply(record.id, { gone: true });
      }
    },
    onUnreachable: () => apply(record.id, { unreachable: true }),
  });
  /* A resumed placeholder (`quiet`) is "queued" only until its first poll says
     what it really is; that poll's apply() checks, if it is still queued. */
  if (record.state === "queued" && !record.quiet) checkIngestAhead(record.id);
}

function drop(id) {
  const entry = turns.get(id);
  entry.stop();
  entry.read?.abort();
  entry.row.remove();
  turns.delete(id);
}

// A turn holds only the ids of its parents. Read their answers fresh before
// reusing them. A denied source invalidates any dependent turn in this page.
let access;
let action = 0;
function withdraw(id) {
  // Insertion order is chronological, including restored jobs. Mark every
  // descendant, even when the original turn fell outside the three-turn cap.
  const affected = new Set([id]);
  for (const entry of turns.values()) {
    const { record } = entry;
    if (record.id !== id && !record.parents.some(parent => affected.has(parent))) continue;
    affected.add(record.id);
    entry.read?.abort();
    record.previous = null;
    if (record.state === "succeeded") record.result = visibleResult({ title_withheld: true });
    updateTurn(entry.row, record);
  }
  if (followUp?.parents.some(parent => affected.has(parent))) clearFollowUp();
}

async function recheck(entry, restore = false) {
  if (!access.visible() || !entry || entry.record.state !== "succeeded") return;
  const { record } = entry;
  const signal = beginRead(entry);
  const result = visibleResult(await currentResult(record.id, ASK_KIND, signal));
  if (signal.aborted || !access.visible()) return;
  if (typeof result?.answer !== "string") { withdraw(record.id); return; }
  if (restore) {
    record.result = result;
    record.previous = turns.get(record.parents.at(-1))?.record.question;
    updateTurn(entry.row, record);
  }
  return result;
}

function refresh(active) {
  changed();
  action++;
  if (followUp) clearFollowUp();
  for (const entry of turns.values()) {
    if (entry.record.state !== "succeeded") continue;
    entry.read?.abort();
    entry.record.result = null;
    entry.record.previous = null;
    updateTurn(entry.row, entry.record);
    if (active) recheck(entry, true);
  }
}

async function historyFor(parents) {
  const serial = ++action;
  const rows = await Promise.all(parents.map(async id => {
    const entry = turns.get(id);
    const verified = await recheck(entry);
    if (!verified || !entry.record.question) return;
    if (verified.answer !== entry.record.result?.answer) { withdraw(id); return; }
    return { question: entry.record.question, answer: verified.answer };
  }));
  if (serial !== action || !rows.every(Boolean)) return null;
  return rows;
}

function syncFollowUp() {
  const quick = $("agent-no-loop");
  const last = followUp && turns.get(followUp.id)?.record;
  $("agent-follow-up-text").textContent = last ? `Following up on: ${last.question}` : "";
  $("agent-follow-up").hidden = !followUp;
  quick.disabled = Boolean(followUp);
  if (followUp) quick.checked = false;
  const select = $("agent-mode");
  select.disabled = Boolean(followUp);
  if (followUp) select.value = followUp.mode;
}

async function startFollowUp(id, suggestion) {
  const entry = turns.get(id);
  if (!entry || !canFollowUp(entry.record)) return;
  const max = config?.max_history_turns;
  if (!Number.isInteger(max) || max < 1) return;
  const parents = [...entry.record.parents, id].slice(-max);
  changed();
  const attempt = revision;
  const history = await historyFor(parents);
  if (attempt !== revision || !access.visible()) return;
  if (!history) { unavailable(); return; }
  changed();
  followUp = { id, parents, mode: entry.record.mode || HYBRID };
  syncFollowUp();
  const field = $("agent-question");
  if (suggestion) {
    field.value = suggestion;
    showError("");
  }
  field.focus();
}

function clearFollowUp() {
  changed();
  action++;
  followUp = null;
  syncFollowUp();
}

function resumeRemembered() {
  for (const id of rememberedJobs(SCOPE).reverse()) {
    if (turns.has(id)) continue;
    const record = { ...newRecord({ id, state: "queued", events: [] }, ""),
                     cancellable: false, quiet: true };
    track(record, { immediate: true });
  }
}

/* The check the server repeats, in the same unit: Python's len() counts code
   points, and so does spreading a string. */
function problem(question, limit) {
  const length = [...question].length;
  if (length > limit) {
    return `The question is ${length} characters; the limit is ${limit}.`;
  }
  return "";
}

function modeList(modes) {
  return Array.isArray(modes) ? modes.filter(m => typeof m === "string") : [];
}

function changed() {
  revision++;
  decision = null;
  $("agent-mode-warning").hidden = true;
}

function refuse(message) {
  showError(message);
  $("agent-question").focus();
}

function offerHybrid(mode, modes = [HYBRID]) {
  if (mode === HYBRID) return refuse("This search mode is unavailable. Check again later.");
  decision = { followUp, modes };
  $("agent-mode-warning").hidden = false;
  $("agent-mode-message").textContent =
    "This search mode is unavailable. Switch to Hybrid for notes only, or cancel to keep your choice. "
    + (followUp ? "We’ll check your follow-up history again. " : "")
    + "Press Ask separately to send.";
  $("agent-mode-hybrid").focus();
}

function decide(useHybrid) {
  if (!decision || !access.visible() || decision.followUp !== followUp) return;
  if (useHybrid) {
    if (followUp) followUp = { ...followUp, mode: HYBRID };
    const picker = $("agent-mode");
    fillModes(decision.modes.includes(HYBRID) ? decision.modes : [HYBRID]);
    picker.value = HYBRID;
    picker.dispatchEvent(new Event("change", { bubbles: true }));
    announce("Hybrid selected. Press Ask to send your question.");
  }
  changed();
  $("agent-question").focus();
}

const HISTORY_LOST = "The earlier answer is unavailable. Start a new question.";

async function onSubmit(event) {
  event.preventDefault();
  if (!config?.enabled || !access.visible() || sending || $("agent-submit").disabled) return;
  if (decision) { $("agent-mode-hybrid").focus(); return; }
  const field = $("agent-question");
  const question = field.value.trim();
  showError("");
  if (!question) return refuse("Type a question to ask.");
  changed();
  const pending = followUp;
  const version = access.generation();
  const attempt = revision;
  const mode = pending ? pending.mode : chosenMode();
  const quick = $("agent-no-loop");
  const body = { question, no_loop: quick.checked };
  if (mode !== HYBRID) body.mode = mode;
  const current = () => access.visible() && access.generation() === version
    && attempt === revision && pending === followUp && question === field.value.trim()
    && quick.checked === body.no_loop && (pending || chosenMode() === mode);
  sending = true;
  syncSubmit();
  let posting = false;
  try {
    const fresh = await api("/api/ask/config", { cache: "no-store" });
    if (!current()) return;
    if (fresh?.enabled !== true) return refuse("The Agent is unavailable. Check again later.");
    if (!Number.isInteger(fresh.max_question_chars) || fresh.max_question_chars < 1) {
      return refuse("Could not verify Agent settings. Try again.");
    }
    const error = problem(question, fresh.max_question_chars);
    if (error) return refuse(error);
    const offered = modeList(fresh.modes);
    if (!(offered.length ? offered : [HYBRID]).includes(mode)) return offerHybrid(mode, offered);
    if (pending) {
      if (!Number.isInteger(fresh.max_history_turns)
          || fresh.max_history_turns < pending.parents.length) return refuse(HISTORY_LOST);
      const history = await historyFor(pending.parents);
      if (!history) {
        if (version === access.generation() && access.visible()) refuse(HISTORY_LOST);
        return;
      }
      if (!current()) return;
      body.history = history;
      body.history_job_ids = pending.parents;
    }
    posting = true;
    const snapshot = await submitJob("/api/ask", body, { scope: SCOPE });
    if (snapshot.kind !== ASK_KIND) { unavailable(); return; }
    if (current()) {
      field.value = "";
      clearFollowUp();
    }
    const record = newRecord(snapshot, question, pending?.parents || [], mode);
    const stale = version !== access.generation() && record.state === "succeeded";
    if (stale) record.result = null;
    track(record, { immediate: false });
    if (stale) recheck(turns.get(record.id), true);
    announce(announcement(turns.get(snapshot.id).record));
  } catch (error) {
    if (pending && error.code === "invalid_history") {
      const notify = current();
      access.invalidate();
      if (notify) refuse(HISTORY_LOST);
    } else if (current()) {
      if (error.code === "mode_unavailable") offerHybrid(mode);
      else refuse(posting ? "Could not submit this question. Check it and try again."
        : "Could not verify Agent settings. Try again.");
    }
  } finally {
    sending = false;
    syncSubmit();
  }
}

/* aria-disabled while in flight, for the focus reason ingest.js gives. */
async function onCancel(row, button) {
  const id = row.dataset.jobId;
  if (button.getAttribute("aria-disabled") === "true") return;
  button.setAttribute("aria-disabled", "true");
  try {
    const version = access.generation();
    const snapshot = await cancelJob(id);
    if (version === access.generation() && snapshot.id === id && snapshot.kind === ASK_KIND) {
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

function onTurnsClick(event) {
  const target = event.target.closest("[data-action]");
  if (!target) return;
  const row = target.closest(".turn");
  const id = row.dataset.jobId;
  const entry = turns.get(id);
  if (!entry) return;
  if (target.dataset.action === "open") {
    activateJob(event, target, async () => {
      if (!target.isConnected) return;
      const ref = citationRef(target);
      const resolve = result => linkableId(result?.citations.find(c => c.ref === ref));
      const expected = resolve(entry.record.result);
      const current = await recheck(entry);
      if (!target.isConnected) return;
      if (expected && expected === resolve(current)) return expected;
      withdraw(id);
    });
  } else if (event.type === "click") {
    if (target.dataset.action === "cancel") onCancel(row, target);
    if (target.dataset.action === "retry") recheck(entry, true);
    if (target.dataset.action === "follow-up") startFollowUp(id, target.dataset.question);
  }
}

function onTabShown() {
  if (loading || config?.enabled) return;
  const version = access.generation();
  loading = loadConfig(version).then(() => {
    loading = null;
    if (!access.visible()) return;
    if (version !== access.generation()) onTabShown();
    else resumeRemembered();
  });
}

export function wireAsk() {
  access = onJobChange("agent", refresh);
  buildModelNotice();
  document.querySelector('.tab[data-tab="agent"]').addEventListener("click", onTabShown);
  $("agent-form").addEventListener("submit", onSubmit);
  $("agent-question").addEventListener("input", changed);
  $("agent-no-loop").addEventListener("change", changed);
  $("agent-mode").addEventListener("change", changed);
  $("agent-mode-hybrid").addEventListener("click", () => decide(true));
  $("agent-mode-cancel").addEventListener("click", () => decide(false));
  const examples = $("agent-examples");
  const toggle = $("agent-more-examples");
  const extra = $("agent-extra-questions");
  function expand(open) {
    toggle.ariaExpanded = String(open);
    extra.hidden = !open;
  }
  toggle.addEventListener("click", () => expand(extra.hidden));
  examples.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !extra.hidden) {
      event.stopPropagation(); // Keep the global Escape shortcut from blurring the toggle.
      expand(false);
      toggle.focus();
    }
  });
  examples.addEventListener("focusout", (event) => {
    if (event.relatedTarget && !examples.contains(event.relatedTarget)) expand(false);
  });
  examples.addEventListener("click", (event) => {
    const example = event.target.closest("button[data-question]");
    if (!example) return;
    expand(false);
    clearFollowUp();
    showError("");
    const field = $("agent-question");
    field.value = example.dataset.question;
    field.focus();
    const slot = /\[(person|topic)\]/.exec(field.value);
    if (slot) field.setSelectionRange(slot.index, slot.index + slot[0].length);
    else field.select();
  });
  $("agent-turns").addEventListener("click", onTurnsClick);
  $("agent-turns").addEventListener("auxclick", onTurnsClick);
  $("agent-follow-up-clear").addEventListener("click", () => {
    clearFollowUp();
    $("agent-question").focus();
  });
}
