/* The job client: submit, poll, cancel, and the ids this tab submitted.
 *
 * KIND-AGNOSTIC on purpose (Ingest spec §8): nothing here knows what an ingest
 * is. The Agent tab (RM-18b) reuses it for `ask` jobs, in its own scope. The one
 * kind it names, ASK_KIND, is shared by the modules that read the listing.
 *
 * POLLING, NOT A STREAM (D2, §4.3). Each poll is `GET /api/jobs/{id}?after=<seq>`,
 * the client keeps the last seq it saw, so the
 * server keeps no per-client state. Once a second while a job runs; every three
 * seconds once it is older than thirty, and whenever the page is hidden. It
 * stops at a terminal state.
 *
 * REMEMBERED IDS live in sessionStorage, so a reload (or a server restart behind
 * it) can still say what became of a job. Read and written inside `try`: a
 * private window or blocked storage just means the panel starts empty. They are
 * what a tab's job PANEL shows: only its own submissions. The server's history,
 * `GET /api/jobs` (every retained job, an ask without its id: UI-03), is drawn
 * separately by ingest_history.js and read by ask.js's ingest-ahead check.
 *
 * SCOPED, so two tabs' ids never mix (RM-18b). Every store function takes an
 * optional `scope`: the Ingest tab passes none and keeps the original keys; the
 * Agent tab passes "ask". Without it the Ingest tab, which resumes every id it
 * finds, drew a reloaded ask as an ingest row.
 *
 * SETTLED IDS are remembered too, separately. The server evicts a finished job
 * after an hour or past fifty, and a 404 for a job this tab already SAW finish is
 * that ordinary eviction, not a lost outcome: the caller drops it silently. Only
 * a 404 for a job never seen settled means "the server restarted under it".
 */

import { api } from "/static/js/api.js";
import { formatDay } from "/static/js/dates.js";
import { bumpCorpusRevision } from "/static/js/store.js";

export const POLL_FAST_MS = 1000;
export const POLL_SLOW_MS = 3000;
export const SLOW_AFTER_MS = 30000;
/* The client renders the 20 most recent jobs (Ingest spec R7). */
export const MAX_REMEMBERED = 20;

const STORE_KEY = "brain-ui-jobs";
const SETTLED_KEY = "brain-ui-jobs-settled";

/* A job id as the server mints it: `uuid.uuid4().hex` in brain/ui/jobs.py. */
export const JOB_ID_RE = /^[0-9a-f]{32}$/;

/* Scopes whose remembered ids are checked against the server's format on every
   read: sessionStorage is writable by anything running in this origin, and the
   Agent tab polls and renders whatever it resumes. */
const STRICT_SCOPES = new Set(["ask"]);

/* The sessionStorage key for `base` in `scope`; no scope is the original key. */
function scoped(base, scope) {
  return scope ? `${base}:${scope}` : base;
}
const TERMINAL = new Set(["succeeded", "failed", "cancelled"]);

export function isTerminal(state) {
  return TERMINAL.has(state);
}

/* CANCELLING IS RUNNING (UI-04). The server reports `cancelling` while an
   accepted cancel winds down: the job is still running until its next
   checkpoint, and it is not terminal, so polling carries on. Every test for a
   running job goes through here. */
export const CANCELLING = "cancelling";

export function isActive(state) {
  return state === "running" || state === CANCELLING;
}

/* The kind an Agent-tab question is listed under (`brain.ui.ask_service.ASK_KIND`).
   The one kind name this module knows: ask.js and ingest_history.js both read the
   listing, and an ask entry there is anonymous (UI-03). */
export const ASK_KIND = "ask";

/* `6:41 PM`: hours and minutes, never seconds, one fixed form (U2-30). */
function clock(when) {
  const hours = when.getHours();
  const minutes = String(when.getMinutes()).padStart(2, "0");
  return `${hours % 12 || 12}:${minutes} ${hours < 12 ? "AM" : "PM"}`;
}

/* The local calendar day of `when` as `YYYY-MM-DD`, for dates.js. */
function localDay(when) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}`;
}

/* A job timestamp for its row (U2-30): `6:41 PM` today, `Dec 9, 6:41 PM` on
   another day (dates.js formatDay, which adds the year outside `now`'s), or ""
   when it is missing or unparseable. An event time is the one place the app
   shows a time of day; U2-04's date-only rule is for documents. */
export function timeLabel(stamp, now = new Date()) {
  const when = new Date(stamp);
  if (!stamp || Number.isNaN(when.getTime())) return "";
  const day = localDay(when);
  return day === localDay(now) ? clock(when) : `${formatDay(day, now)}, ${clock(when)}`;
}

/* The state a row moves to. Sticky like the cancel flag: a poll sent before the
   cancel still says "running", and must not move a cancelling row back. */
export function nextState(before, after) {
  return before === CANCELLING && after === "running" ? CANCELLING : after;
}

/* How long to wait before the next poll: pure, so a test can execute it. */
export function pollDelay(elapsedMs, hidden) {
  return hidden || elapsedMs > SLOW_AFTER_MS ? POLL_SLOW_MS : POLL_FAST_MS;
}

function readIds(key, scope) {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(key) || "[]");
    if (!Array.isArray(parsed)) return [];
    const strict = STRICT_SCOPES.has(scope);
    return parsed.filter((id) => typeof id === "string" && (!strict || JOB_ID_RE.test(id)));
  } catch (e) {
    return [];
  }
}

function storeIds(key, ids) {
  try { sessionStorage.setItem(key, JSON.stringify(ids)); } catch (e) { /* ignore */ }
}

export function rememberedJobs(scope) {
  return readIds(scoped(STORE_KEY, scope), scope);
}

function remember(id, scope) {
  const ids = [id, ...rememberedJobs(scope).filter((other) => other !== id)];
  storeIds(scoped(STORE_KEY, scope), ids.slice(0, MAX_REMEMBERED));
}

export function forget(id, scope) {
  storeIds(scoped(STORE_KEY, scope), rememberedJobs(scope).filter((other) => other !== id));
  const settled = scoped(SETTLED_KEY, scope);
  storeIds(settled, readIds(settled, scope).filter((other) => other !== id));
}

/* Record that this tab saw job `id` reach a terminal state. */
export function markSettled(id, scope) {
  const key = scoped(SETTLED_KEY, scope);
  const ids = readIds(key, scope);
  if (!ids.includes(id)) storeIds(key, [id, ...ids].slice(0, MAX_REMEMBERED));
}

export function wasSettled(id, scope) {
  return readIds(scoped(SETTLED_KEY, scope), scope).includes(id);
}

/* POST a job and remember its id in `scope`. Resolves to the server's snapshot. */
export async function submitJob(path, body, { scope } = {}) {
  const snapshot = await api(path, { method: "POST", body });
  remember(snapshot.id, scope);
  return snapshot;
}

/* POST a cancel. `{}` because the server refuses a mutation without a JSON body. */
export function cancelJob(id) {
  return api(`/api/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST", body: {} });
}

/* Poll one job until it is terminal or gone. Returns a function that stops it.
 *
 * `onUpdate(snapshot)` gets every answer; its `events` hold only the ones newer
 * than the last seq seen. `onGone(error)` is a 404: the server no longer has the
 * job (evicted, or it restarted), and polling stops. `onUnreachable(error)` is
 * any other failure; polling carries on at the slow rate. */
export function pollJob(id, {
  onUpdate, onGone, onUnreachable, immediate = false, generation = () => 0, accepts = () => true,
}) {
  const started = Date.now();
  let after = 0;
  let timer = null;
  let stopped = false;

  const schedule = (delay) => {
    if (!stopped) timer = setTimeout(tick, delay);
  };

  async function tick() {
    const startedAt = generation();
    let snapshot;
    try {
      snapshot = await api(`/api/jobs/${encodeURIComponent(id)}?after=${after}`, { cache: "no-store" });
    } catch (error) {
      if (stopped) return;
      if (generation() !== startedAt) { schedule(POLL_FAST_MS); return; }
      if (error.status === 404) {
        stopped = true;
        onGone(error);
        return;
      }
      onUnreachable(error);
      schedule(POLL_SLOW_MS);
      return;
    }
    if (stopped) return;
    if (generation() !== startedAt) {
      schedule(POLL_FAST_MS);
      return;
    }
    if (snapshot?.id !== id || !accepts(snapshot)) {
      onUnreachable();
      schedule(POLL_SLOW_MS);
      return;
    }
    for (const event of snapshot.events || []) after = Math.max(after, event.seq);
    onUpdate(snapshot);
    if (isTerminal(snapshot.state)) {
      stopped = true;
      /* A settled job may have changed the corpus (PR-N seam). */
      if (snapshot.kind !== ASK_KIND) bumpCorpusRevision(id);
      return;
    }
    schedule(pollDelay(Date.now() - started, document.visibilityState === "hidden"));
  }

  schedule(immediate ? 0 : pollDelay(0, document.visibilityState === "hidden"));
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}
