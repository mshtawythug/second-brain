/* One turn in the Agent tab: built once, then updated in place (RM-18b).
 *
 * IN PLACE, NOT REBUILT, for the reason ingest_view.js gives: a poll lands every
 * second, and rebuilding would destroy the Cancel button under a keyboard
 * user's focus. The row, its head, step list, phase line and Cancel button are
 * stable while the details can change when the server withdraws an answer.
 *
 * THE HARDENING RULES (ticket RM-18b, F14 §1.1). The answer and the sub-queries
 * are written by a model that read the user's documents, so a note can steer
 * them. Therefore:
 *   1. Every string from the server becomes a TEXT node: `el(..., text)` sets
 *      `textContent`, and `answerNodes` appends `createTextNode` (a failure's
 *      backticked span is a `<code>` with `textContent`, inline_code.js).
 *      This file and ask.js contain no HTML sink at all;
 *      tests/test_ui_static_behaviour.py fails the build if one appears.
 *   2. Citation markers become buttons only for known, visible UUIDs.
 *   3. Buttons carry no document target. Keep only the citation number in a
 *      weak map and revalidate against current server data upon activation.
 *   4. The page's CSP has no `unsafe-inline`, so even a missed sink could not
 *      run inline script; tests/test_ui_security.py pins it.
 *
 * FOLLOW UP (RM-18c). A turn whose answer is on screen, asked from this page,
 * offers a "Follow up" button (`canFollowUp`); ask.js owns what it sends. A turn
 * that was a follow-up says which question it followed, as text.
 *
 * A WITHHELD ANSWER IS SHOWN AS WITHHELD (RM-18a.D1). Unless the server serves
 * confidential bodies, a citation of a non-normal note arrives with no id, title
 * or snippet, and the answer and sub-queries arrive as null because they could
 * paraphrase it. The turn says so and offers no "Open in Notes" link.
 *
 * A TEXT-ONLY RETRIEVAL IS NAMED BY ITS CODE. When the query embed failed the
 * ask still answers, from full-text matching alone. The result carries
 * `fallback` and a content-free `fallback_code` (ui/fallback_payload.py, as
 * /api/search does, U2-24); the turn maps the code to fixed copy
 * (fallback_copy.js, shared with the Notes ledger) and never prints a server
 * string here. An unknown code reads as the transient case.
 */

import { jobAction } from "/static/js/job_access.js";
import { el } from "/static/js/dom.js";
import { ASK_FALLBACK, fallbackCopy } from "/static/js/fallback_copy.js";
import { codeNodes } from "/static/js/inline_code.js";
import { CANCELLING, isActive, isTerminal, timeLabel } from "/static/js/jobs.js";

/* Canonical, as Postgres prints a uuid. Anchored: nothing else may ride along. */
export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/* The marker the ticket fixes: one or two digits in square brackets. */
const MARKER_RE = /\[(\d{1,2})\]/g;

const STEP_TEXT = {
  plan: () => "Planning the search",
  retrieve: (round) => `Retrieving notes${round}`,
  reflect: (round) => `Checking whether that is enough${round}`,
  synthesize: () => "Writing the answer",
};

const WAITING_ON_INGEST = "Waiting for the ingest job to finish";
const QUEUED = "Queued: waiting for the job runner";

const GONE = "This answer is no longer on the server. Asks are kept for ten minutes, "
  + "and a restart clears them. Ask again to get a fresh answer.";

const WITHHELD = "The answer is withheld on this server: it draws on a confidential "
  + "note. Ask from a terminal with brain ask to read it.";

export function isSettled(record) {
  return record.gone || isTerminal(record.state);
}

/* A turn can be followed up only when its question was typed in this page (a
   resumed turn's is not on the wire) and its answer is a string on screen (a
   withheld one is null). Plan doc RM-18c D1. */
export function canFollowUp(record) {
  return record.state === "succeeded" && !record.gone
    && typeof record.question === "string" && record.question !== ""
    && Boolean(record.result) && typeof record.result.answer === "string"
    && record.result.answer !== "";
}

function contextText(record) {
  return record.previous ? `Follow-up to: ${record.previous}` : "";
}

/* The id a citation may link to, or null. Rule 2's id half. */
export function linkableId(citation) {
  if (!citation || citation.withheld) return null;
  const id = citation.document_id;
  return typeof id === "string" && UUID_RE.test(id) ? id : null;
}

const references = new WeakMap();
export function citationRef(button) { return references.get(button); }

function noteLink(ref, text, className) {
  const button = jobAction(className, text);
  references.set(button, ref);
  return button;
}

/* The answer as nodes: text, with each valid `[n]` marker made a link. Rule 2. */
export function answerNodes(answer, citations) {
  const byRef = new Map();
  for (const citation of citations || []) {
    if (Number.isInteger(citation.ref)) byRef.set(citation.ref, citation);
  }
  const text = String(answer);
  const nodes = [];
  let last = 0;
  for (const match of text.matchAll(MARKER_RE)) {
    const id = linkableId(byRef.get(Number(match[1])));
    if (!id) continue;
    if (match.index > last) nodes.push(document.createTextNode(text.slice(last, match.index)));
    nodes.push(noteLink(Number(match[1]), match[0], "turn-cite"));
    last = match.index + match[0].length;
  }
  if (last < text.length) nodes.push(document.createTextNode(text.slice(last)));
  return nodes;
}

/* Own keys only: `in` would also accept "toString" or "constructor" from
   Object.prototype, and then call it as a step's text. */
function isStep(phase) {
  return typeof phase === "string" && Object.hasOwn(STEP_TEXT, phase);
}

function lastStep(record) {
  return record.events
    .filter((e) => isStep(e.phase))
    .reduce((latest, e) => (!latest || e.seq > latest.seq ? e : latest), null);
}

export function stepText(event) {
  const multi = event.total > 1 && event.done;
  const round = multi ? ` (round ${event.done} of ${event.total})` : "";
  return STEP_TEXT[event.phase](round);
}

function phaseText(record) {
  if (isSettled(record)) return "";
  /* From the state (UI-04), with the flag as the fallback a 202 always carried. */
  if (record.state === CANCELLING || record.cancelRequested) return "Cancelling…";
  if (record.state === "queued") return record.waitingOnIngest ? WAITING_ON_INGEST : QUEUED;
  const step = lastStep(record);
  return step ? stepText(step) : "Starting";
}

function headline(record) {
  if (record.gone) return "Answer unavailable";
  if (record.state === "cancelled") return "Cancelled.";
  if (record.state === "failed") return "Failed";
  return "";
}

/* A transcript date depends on a single usable [1]. Drop a broken claim
   before either displaying it or putting it into follow-up history. The
   server owns authorization. A withheld turn wins over a stale success flag. */
export function visibleResult(result) {
  if (!result) return result;
  if (result.title_withheld) return { title_withheld: true, answer: null, citations: [] };
  const sources = Array.isArray(result.citations) ? result.citations : [];
  const refs = sources.filter(Boolean);
  const restricted = refs.some((ref) => ref.withheld || ref.sensitivity !== "normal");
  if (typeof result.answer !== "string"
      || ((result.call_status || result.meeting_evidence) && restricted)) {
    return { ...result, answer: null, sub_queries: [],
      citations: refs.filter((ref) => ref.withheld) };
  }
  if (!result.call_status) return { ...result, citations: refs };
  const source = sources[0];
  if (result.call_status === "verified" && sources.length === 1 && source?.ref === 1
      && source.source_kind === "krisp" && linkableId(source)
      && result.answer.includes("[1]")) return result;
  if (result.call_status === "unverified" && result.incomplete === true) {
    const markers = result.answer.match(/\[\d+\]/g) || [];
    if (result.meeting_evidence === true && Array.isArray(result.citations)
        && markers.length === sources.length && sources.every((ref, index) =>
          ref?.ref === index + 1 && ref.source_kind === "krisp" && linkableId(ref)
          && markers[index] === `[${index + 1}]`)) return result;
  } else if (["ambiguous", "unverified"].includes(result.call_status) && !refs.length) {
    return { ...result, citations: [] };
  }
  return { ...result, call_status: "unverified", incomplete: false, citations: [], sub_queries: [],
    answer: "I couldn’t verify the call from the source provided." };
}

/* The job state drives polling. The badge and live region describe what the
   reader actually received. Never infer evidence from an answer's prose. */
function answerStatus(result) {
  if (typeof result?.answer !== "string") {
    return { label: "Withheld", message: "Agent: answer withheld." };
  }
  if (result.call_status === "ambiguous") {
    return { label: "Clarify name", message: "Agent: clarify the participant’s name." };
  }
  const cited = result.citations.some((ref) =>
    Number.isInteger(ref.ref) && ref.ref > 0 && linkableId(ref));
  if (result.call_status === "verified" && cited) {
    return { label: "Call found", message: "Agent: dated transcript found.", supported: true };
  }
  if (result.call_status === "unverified" && result.incomplete && result.meeting_evidence) {
    return { label: "Partial results", message: "Agent: meeting dates incomplete." };
  }
  if (result.call_status) {
    return { label: "Unverified", message: "Agent: no call could be verified." };
  }
  if (result.action_items) {
    if (result.incomplete) {
      return { label: "Partial results", message: "Agent: task results incomplete.", supported: cited };
    }
    if (result.meeting_suggestions && cited) {
      return { label: "Meeting suggestions", message: "Agent: completion status unknown." };
    }
    return { label: cited ? "Recorded tasks" : "No matches",
      message: "Agent: task search complete.", supported: cited };
  }
  if (result.meeting_evidence && cited && result.used_chat === false) {
    return { label: "Transcript evidence", message: "Agent: transcript evidence found.", supported: true };
  }
  if (cited) {
    return { label: "Cited", message: "Agent: answer ready with citations.", supported: true };
  }
  return { label: "Uncited", message: "Agent: no sources cited." };
}

/* One sentence for the live region per state change. */
export function announcement(record) {
  if (record.gone) return "Agent: the answer is no longer available.";
  if (record.state === "succeeded") return answerStatus(record.result).message;
  if (record.state === "failed") return "Agent: the question failed.";
  if (record.state === "cancelled") return "Agent: cancelled.";
  if (record.state === CANCELLING) return "Agent: cancelling.";
  if (isActive(record.state)) return "Agent: working on it.";
  return "Agent: question queued.";
}

export function createTurn(record) {
  const row = el("li", "turn");
  row.dataset.jobId = record.id;
  row.tabIndex = -1;          // focus lands here when its Cancel button goes away
  const head = el("div", "turn-head");
  const question = el("p", "turn-question");
  question.id = `turn-${record.id}-question`;   // a job id, never model text
  head.append(question, el("span", "turn-state"));
  const phase = el("p", "turn-phase");
  phase.id = `turn-${record.id}-phase`;
  row.append(head, el("p", "turn-context"), el("ol", "turn-steps"), phase,
             el("div", "turn-detail"));
  updateTurn(row, record);
  return row;
}

export function updateTurn(row, record) {
  const settled = isSettled(record);
  /* The question is known only in the page that asked it; a turn resumed after
     a reload is labelled by its submit time (it is not on the wire). */
  row.querySelector(".turn-question").textContent = record.question
    || `Asked at ${timeLabel(record.createdAt) || "an earlier visit"}`;
  row.querySelector(".turn-context").textContent = contextText(record);
  const state = row.querySelector(".turn-state");
  state.dataset.state = record.gone ? "unknown" : record.state;
  const outcome = state.dataset.state === "succeeded" ? answerStatus(record.result) : null;
  state.textContent = outcome ? outcome.label : state.dataset.state;
  state.classList.toggle("turn-supported", Boolean(outcome?.supported));
  syncSteps(row, record);
  row.querySelector(".turn-phase").textContent = phaseText(record);
  syncProgress(row, record, settled);
  syncCancel(row, record, settled);
  const detail = row.querySelector(".turn-detail");
  detail.replaceChildren(...detailNodes(record));
  detail.dataset.terminal = String(settled);
}

/* One line per step event, appended once: the progress the goal asks to watch. */
function syncSteps(row, record) {
  const list = row.querySelector(".turn-steps");
  const shown = new Set([...list.children].map((li) => li.dataset.seq));
  for (const event of record.events) {
    if (!isStep(event.phase) || shown.has(String(event.seq))) continue;
    const item = el("li", "turn-step", stepText(event));
    item.dataset.seq = String(event.seq);
    list.append(item);
  }
}

function syncProgress(row, record, settled) {
  let bar = row.querySelector("progress");
  if (settled || !isActive(record.state)) {
    if (bar) bar.remove();
    return;
  }
  if (!bar) {
    bar = document.createElement("progress");
    bar.className = "turn-progress";
    bar.setAttribute("aria-labelledby", `turn-${record.id}-phase`);
    row.querySelector(".turn-phase").after(bar);
  }
}

function syncCancel(row, record, settled) {
  let button = row.querySelector("button.turn-cancel");
  const offered = !settled && record.cancellable && !record.cancelRequested
    && record.state !== CANCELLING;
  if (!offered) {
    if (button) {
      const hadFocus = document.activeElement === button;
      button.remove();
      if (hadFocus) row.focus();
    }
    return;
  }
  if (!button) {
    button = el("button", "ghost-btn turn-cancel", "Cancel");
    button.type = "button";
    button.dataset.action = "cancel";
    button.setAttribute("aria-describedby", `turn-${record.id}-phase`);
    row.querySelector(".turn-head").append(button);
  }
}

function detailNodes(record) {
  const nodes = [];
  const text = headline(record);
  if (text) nodes.push(el("p", "turn-outcome", text));
  if (record.gone) nodes.push(el("p", "turn-message", GONE));
  if (record.state === "failed" && record.error) {
    /* U2-30: a backticked command is a <code> node, and the error's code is for
       ask.js's model-down notice, never shown. */
    const message = el("p", "turn-message");
    message.append(...codeNodes(String(record.error.message || "")));
    nodes.push(message);
  }
  if (record.state === "succeeded" && record.result) nodes.push(...resultNodes(record.result));
  if (canFollowUp(record)) {
    const button = el("button", "ghost-btn turn-follow-up", "Follow up");
    button.type = "button";
    button.dataset.action = "follow-up";
    button.setAttribute("aria-describedby", `turn-${record.id}-question`);
    const actions = el("div", "turn-actions");
    actions.append(button);
    const result = record.result;
    const meeting = result.call_status === "verified"
      || (result.meeting_evidence && !result.action_items && !result.call_status);
    const refs = result.citations;
    if (meeting && refs.length && refs.every((ref) =>
      ref.source_kind === "krisp" && linkableId(ref) && ref.document_id === refs[0].document_id)) {
      for (const label of ["Who owns it?", "When is it due?", "What changed?"]) {
        const shortcut = el("button", "ghost-btn turn-suggestion", label);
        shortcut.type = "button";
        shortcut.dataset.action = "follow-up";
        shortcut.dataset.question = label === "What changed?"
          ? "What changed since the previous meeting?" : label;
        shortcut.setAttribute("aria-describedby", `turn-${record.id}-question`);
        actions.append(shortcut);
      }
    }
    nodes.push(actions);
  }
  if (record.unreachable && !isSettled(record)) {
    nodes.push(el("p", "turn-note", "Cannot reach the server; still trying."));
  }
  if (record.cancelNote) nodes.push(el("p", "turn-note", record.cancelNote));
  if (!isSettled(record)) {
    nodes.push(el("p", "turn-hint",
      "A question can take a minute or more, and an ingest waits behind it."));
  }
  return nodes;
}

function resultNodes(result) {
  if (result.title_withheld) return [
    el("p", "turn-withheld", "This answer is withheld. Its sources could not be verified."),
    jobAction("ghost-btn turn-retry", "Check again", "retry"),
  ];
  const nodes = [];
  if (result.fallback) {
    const notice = el("p", "turn-notice");
    notice.append(...codeNodes(fallbackCopy(ASK_FALLBACK, result.fallback_code)));
    nodes.push(notice);
  }
  if (typeof result.answer === "string") {
    const answer = el("p", "turn-answer");
    answer.append(...answerNodes(result.answer, result.citations));
    nodes.push(answer);
  } else {
    nodes.push(el("p", "turn-withheld", WITHHELD));
  }
  const citations = result.citations || [];
  if (citations.length) nodes.push(citationList(citations));
  // A fact about the answer, not a warning: plain, so the amber rule stays
  // the turn's one caveat (the text-only notice) when both apply.
  else if (typeof result.answer === "string") {
    const hint = result.call_status === "unverified"
      ? "Try the participant’s full name or check that the transcript has a date."
      : "No note was cited.";
    nodes.push(el("p", "turn-uncited", hint));
  }
  if (Array.isArray(result.sub_queries) && result.sub_queries.length) {
    nodes.push(subQueryList(result.sub_queries));
  }
  nodes.push(el("p", "turn-facts", factsText(result)));
  return nodes;
}

function citationList(citations) {
  const list = el("ol", "turn-citations");
  for (const citation of citations) {
    const item = el("li", "turn-citation");
    item.append(el("span", "turn-ref", `[${citation.ref}]`), " ");
    const id = linkableId(citation);
    if (citation.withheld) {
      item.append(el("span", "turn-cite-withheld",
        "A confidential note (withheld on this server)"));
    } else {
      item.append(el("span", "turn-cite-title", citation.title || "(untitled)"));
      if (citation.source_kind) item.append(" ", el("span", "turn-cite-kind", citation.source_kind));
      if (id) item.append(" ", noteLink(citation.ref, "Open in Notes", "turn-open"));
      if (citation.snippet) item.append(el("p", "turn-snippet", citation.snippet));
    }
    list.append(item);
  }
  return list;
}

function subQueryList(subQueries) {
  const wrap = el("div", "turn-subqueries");
  wrap.append(el("p", "turn-label", "Searched for"));
  const list = el("ul", "");
  for (const query of subQueries) list.append(el("li", "", String(query)));
  wrap.append(list);
  return wrap;
}

function factsText(result) {
  const parts = [];
  if (Number.isFinite(result.elapsed_ms)) parts.push(`${(result.elapsed_ms / 1000).toFixed(1)} s`);
  if (Number.isInteger(result.iterations_used)) {
    parts.push(result.iterations_used === 1 ? "1 round" : `${result.iterations_used} rounds`);
  }
  if (result.fallback_used) parts.push("no planning loop");
  return parts.join(" · ");
}
