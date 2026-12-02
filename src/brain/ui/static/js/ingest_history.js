/* The Ingest tab's Recent jobs list: the server's job history (UI-03).
 *
 * WHAT IT SHOWS. `GET /api/jobs` lists every job the server still keeps (fifty
 * finished jobs for an hour; an ask for ten minutes), newest first, in one
 * shape for every kind. The job panel above (ingest.js) shows only the jobs this
 * browser tab submitted; this list is every job the server kept, whichever tab
 * submitted it. At most MAX_REMEMBERED rows.
 *
 * WHAT IT NEVER SHOWS. An ask is listed anonymously (A10): no id, no title, so
 * its row reads "Agent question" and links nowhere. An ingest whose title the
 * server withholds (confidential titles off) says "title withheld" and links
 * nowhere either; the server has already nulled its title and document id.
 *
 * NO POLLING LOOP OF ITS OWN. ingest.js calls `refreshHistory()` when the tab is
 * shown and when a job it tracks settles. Calls that land while a request is in
 * flight are coalesced into one more request after it, so answers never arrive
 * out of order and a burst of settling jobs costs two requests, not one each.
 *
 * NOT A LIVE REGION, like the job list: #ingest-announce speaks the state
 * changes this tab cares about, and a refreshed history would re-read every row.
 *
 * EVERY SERVER STRING IS TEXT: `el(..., text)` sets textContent. The one
 * attribute set from server data is the note link's href, encoded.
 */

import { $, el } from "/static/js/dom.js";
import { api } from "/static/js/api.js";
import { MAX_REMEMBERED } from "/static/js/jobs.js";
import { kindLabel } from "/static/js/ingest_view.js";

const ASK_KIND = "ask";
const EMPTY = "No recent jobs on this server.";

let inFlight = null;
let again = false;

function timeLabel(stamp) {
  const when = new Date(stamp);
  return stamp && !Number.isNaN(when.getTime()) ? when.toLocaleTimeString() : "";
}

/* "Finished 10:00:09" once a job ended, else when it was submitted. */
function timeNode(job) {
  const stamp = job.finished_at || job.created_at;
  const label = timeLabel(stamp);
  if (!label) return null;
  const node = el("time", "history-time", `${job.finished_at ? "Finished" : "Submitted"} ${label}`);
  node.dateTime = stamp;
  return node;
}

function titleNode(job) {
  if (job.kind === ASK_KIND) return null;
  if (job.title_withheld) return el("span", "history-title history-withheld", "title withheld");
  return job.title ? el("span", "history-title", job.title) : null;
}

function openLink(job) {
  if (job.kind === ASK_KIND || job.title_withheld || typeof job.document_id !== "string"
      || !job.document_id) return null;
  const link = el("a", "history-open", "Open in Notes");
  link.href = `/?id=${encodeURIComponent(job.document_id)}`;
  link.dataset.action = "open";
  link.dataset.id = job.document_id;
  return link;
}

function row(job) {
  const item = el("li", "history-row");
  const kind = job.kind === ASK_KIND ? "Agent question" : kindLabel(String(job.kind));
  const state = el("span", "history-state", String(job.state));
  state.dataset.state = String(job.state);
  item.append(el("span", "history-kind", kind), " ", state);
  for (const node of [timeNode(job), titleNode(job), openLink(job)]) {
    if (node) item.append(" ", node);
  }
  return item;
}

function render(jobs) {
  const list = $("ingest-history");
  /* A refresh rebuilds the rows; keep keyboard focus on the link it was on. */
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.id : null;
  list.replaceChildren(...jobs.slice(0, MAX_REMEMBERED).map(row));
  const empty = $("ingest-history-empty");
  empty.textContent = EMPTY;
  empty.hidden = list.children.length > 0;
  if (focused) {
    const links = [...list.querySelectorAll("a.history-open")];
    const match = links.find((link) => link.dataset.id === focused);
    if (match) match.focus();
  }
}

function showFailure() {
  $("ingest-history").replaceChildren();
  const empty = $("ingest-history-empty");
  empty.textContent = "The recent jobs could not be loaded.";
  empty.hidden = false;
}

async function load() {
  let listing;
  try {
    listing = await api("/api/jobs");
  } catch (error) {
    showFailure();
    return;
  }
  render(Array.isArray(listing.jobs) ? listing.jobs : []);
}

/* Re-read the list now, or once more after the request in flight. */
export function refreshHistory() {
  if (inFlight) {
    again = true;
    return;
  }
  inFlight = load().finally(() => {
    inFlight = null;
    if (again) {
      again = false;
      refreshHistory();
    }
  });
}
