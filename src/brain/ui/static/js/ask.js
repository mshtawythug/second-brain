/* The Agent tab: the question form and its turns (RM-18b; roadmap spec RM-18,
 * decisions A1–A10).
 *
 * LAZY, like ingest.js. Nothing runs at boot except `wireAsk()` attaching
 * listeners. The first time the tab is shown it loads `GET /api/ask/config` and
 * resumes the asks this browser tab submitted before a reload. The fieldset
 * ships DISABLED in index.html and only a config that says asking is allowed
 * enables it, so a read-only or LAN-bound server shows its reason (A6).
 *
 * ORDER-FREE in boot(): it owns #tab-agent, which no renderer touches, and
 * subscribes to nothing.
 *
 * Polling, cancel and the remembered ids are jobs.js, in the "ask" scope so an
 * ask never turns up in the Ingest tab (plan doc D2). A turn is drawn by
 * ask_view.js, which holds the hardening rules: every server string, the model's
 * answer above all, reaches the page as text. `sessionStorage` holds ask ids
 * only, never a question or an answer (plan doc D3).
 *
 * FOLLOW UP (RM-18c, A5). "Follow up" on a turn sets the next ask's `history` to
 * that turn's own history plus its question and answer, the last
 * `config.max_history_turns` of them. Both come from the turn records this page
 * holds in memory, the text it is already showing: nothing is stored or
 * re-fetched, so a reload ends the conversation and no answer outlives its page
 * (A10, RM-18b's D3). A fresh ask sends no `history` at all. Quick answer is off
 * during follow-ups. Direct transcript lookups can inherit a subject and date
 * window from earlier user questions. The server re-checks the shape
 * and applies the cap itself. The context is spent by the submit that sends it,
 * which is also the only thing that can evict the turn it quotes (track() runs
 * after clearFollowUp(); a settled turn is no longer polled, so onGone never
 * drops it), so no follow-up outlives its turn on the page.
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
import { openNote } from "/static/js/inspector.js";
import {
  ASK_KIND, MAX_REMEMBERED, cancelJob, forget, isActive, markSettled, nextState, pollJob,
  rememberedJobs, submitJob, wasSettled,
} from "/static/js/jobs.js";
import {
  UUID_RE, announcement, canFollowUp, createTurn, isSettled, updateTurn, visibleResult,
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
/* The follow-up being set up: { id, history }, or null for a fresh ask. */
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
  $("agent-submit").disabled = busy;
  $("agent-busy").hidden = !busy;
}

async function loadConfig() {
  const notice = $("agent-unavailable");
  try {
    config = await api("/api/ask/config");
  } catch (error) {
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
  const offered = Array.isArray(modes) ? modes.filter((m) => typeof m === "string") : [];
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

function newRecord(snapshot, question, history = [], mode = HYBRID) {
  return {
    id: snapshot.id,
    question,
    history,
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
    immediate,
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
  entry.row.remove();
  turns.delete(id);
}

/* The turns a follow-up of `record` sends: its own, then itself, newest last. */
function historyAfter(record) {
  const max = config && Number.isInteger(config.max_history_turns)
    ? config.max_history_turns : 0;
  if (max < 1) return [];
  const prior = Array.isArray(record.history) ? record.history : [];
  return [...prior, { question: record.question, answer: record.result.answer }].slice(-max);
}

function syncFollowUp() {
  const quick = $("agent-no-loop");
  const last = followUp ? followUp.history[followUp.history.length - 1] : null;
  $("agent-follow-up-text").textContent = last ? `Following up on: ${last.question}` : "";
  $("agent-follow-up").hidden = !followUp;
  quick.disabled = Boolean(followUp);
  if (followUp) quick.checked = false;
  const select = $("agent-mode");
  select.disabled = Boolean(followUp);
  if (followUp) select.value = followUp.mode;
}

function startFollowUp(id, suggestion) {
  const entry = turns.get(id);
  if (!entry || !canFollowUp(entry.record)) return;
  const history = historyAfter(entry.record);
  if (!history.length) return;
  followUp = { id, history, mode: entry.record.mode || HYBRID };
  syncFollowUp();
  const field = $("agent-question");
  if (suggestion) {
    field.value = suggestion;
    showError("");
  }
  field.focus();
}

function clearFollowUp() {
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
function problem(question) {
  if (!question) return "Type a question to ask.";
  const length = [...question].length;
  if (length > config.max_question_chars) {
    return `The question is ${length} characters; the limit is ${config.max_question_chars}.`;
  }
  return "";
}

async function onSubmit(event) {
  event.preventDefault();
  if (!config || !config.enabled) return;
  const question = $("agent-question").value.trim();
  const message = problem(question);
  showError(message);
  if (message) return;
  const submit = $("agent-submit");
  submit.disabled = true;
  /* History only after "Follow up" was pressed: a fresh ask's body is unchanged. */
  const history = followUp ? followUp.history : null;
  const mode = followUp ? followUp.mode : chosenMode();
  const body = { question, no_loop: $("agent-no-loop").checked };
  if (history) body.history = history;
  if (mode !== HYBRID) body.mode = mode;
  try {
    const snapshot = await submitJob("/api/ask", body, { scope: SCOPE });
    $("agent-question").value = "";
    clearFollowUp();
    track(newRecord(snapshot, question, history || [], mode), { immediate: false });
    announce(announcement(turns.get(snapshot.id).record));
  } catch (error) {
    showError(error.message);
  } finally {
    syncSubmit();
  }
}

/* aria-disabled while in flight, for the focus reason ingest.js gives. */
async function onCancel(row, button) {
  const id = row.dataset.jobId;
  if (button.getAttribute("aria-disabled") === "true") return;
  button.setAttribute("aria-disabled", "true");
  try {
    apply(id, fromSnapshot(await cancelJob(id)));
  } catch (error) {
    if (error.status === 409) {
      apply(id, { cancellable: false, cancelNote: error.message });
    } else {
      button.removeAttribute("aria-disabled");
      toast(error.message, "error");
    }
  }
}

/* The cited note's id, read back from the link's own UUID-checked href. */
function linkedId(link) {
  const id = new URL(link.href, location.href).searchParams.get("id");
  return id && UUID_RE.test(id) ? id : null;
}

function onTurnsClick(event) {
  const target = event.target.closest("[data-action]");
  if (!target) return;
  if (target.dataset.action === "cancel") {
    onCancel(target.closest(".turn"), target);
    return;
  }
  if (target.dataset.action === "follow-up") {
    startFollowUp(target.closest(".turn").dataset.jobId, target.dataset.question);
    return;
  }
  /* A citation is a real link, so a modified click opens a new tab. */
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const id = linkedId(target);
  if (!id) return;
  event.preventDefault();
  document.querySelector('.tab[data-tab="notes"]').click();
  openNote(id);
}

function onTabShown() {
  if (!loading) loading = loadConfig().then(resumeRemembered);
}

export function wireAsk() {
  buildModelNotice();
  document.querySelector('.tab[data-tab="agent"]').addEventListener("click", onTabShown);
  $("agent-form").addEventListener("submit", onSubmit);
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
  $("agent-follow-up-clear").addEventListener("click", () => {
    clearFollowUp();
    $("agent-question").focus();
  });
}
