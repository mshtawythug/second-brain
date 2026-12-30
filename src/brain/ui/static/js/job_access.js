/* Retained job actions have no document href. A fresh server snapshot must
   authorize each use, even after the draft dialog or a restored page. */
import { api } from "/static/js/api.js";
import { el, toast } from "/static/js/dom.js";
import { openNote } from "/static/js/inspector.js";
import { JOB_ID_RE } from "/static/js/jobs.js";
import { onCorpusRevision, state, subscribe } from "/static/js/store.js";

export function jobAction(css, text, action = "open") {
  const button = el("button", css, text);
  button.type = "button";
  button.dataset.action = action;
  return button;
}

export function onJobChange(tab, refresh) {
  let previous = document.body.dataset.tab;
  let generation = 0;
  const visible = () => document.body.dataset.tab === tab && !document.hidden;
  function invalidate(origin) {
    generation++;
    refresh(visible(), origin);
  }
  for (const button of document.querySelectorAll(".tab")) {
    button.addEventListener("click", () => {
      const next = document.body.dataset.tab;
      if (previous !== next && (previous === tab || next === tab)) invalidate();
      previous = next;
    });
  }
  window.addEventListener("pagehide", () => { generation++; refresh(false); });
  window.addEventListener("pageshow", e => { if (e.persisted) invalidate(); });
  document.addEventListener("visibilitychange", () => invalidate());
  onCorpusRevision(invalidate);
  let health = state.health;
  subscribe(() => {
    if (health !== state.health) { health = state.health; invalidate(); }
  });
  return { visible, invalidate, generation: () => generation };
}

export function beginRead(owner) {
  owner.read?.abort();
  owner.read = new AbortController();
  return owner.read.signal;
}

export async function currentResult(id, kind, signal, scoped = false) {
  if (!JOB_ID_RE.test(id)) return null;
  const query = scoped ? "?include_confidential=1" : "";
  try {
    const snapshot = await api(`/api/jobs/${id}${query}`, { signal, cache: "no-store" });
    if (!signal.aborted && snapshot.id === id && snapshot.kind === kind
        && snapshot.state === "succeeded") return snapshot.result || null;
  } catch (error) { /* A missing or unreadable receipt cannot authorize a link. */ }
  return null;
}

export async function activateJob(event, button, check) {
  if (event.button !== 0 && event.button !== 1) return;
  event.preventDefault();
  if (!button.isConnected || button.getAttribute("aria-disabled") === "true") return;
  button.setAttribute("aria-disabled", "true");
  let popup;
  try {
    if (event.button === 1 || event.metaKey || event.ctrlKey || event.shiftKey) {
      popup = window.open("about:blank", "_blank");
      if (!popup) {
        toast("Allow pop-ups or open the document in this tab.", "error");
        return;
      }
      popup.opener = null;
    }
    if (popup) {
      const id = await check();
      if (id && !popup.closed) {
        popup.location.replace("/?id=" + encodeURIComponent(id));
        popup = null;
      }
    } else {
      await openNote(null, { resolveJob: check });
    }
  } finally {
    if (popup && !popup.closed) popup.close();
    button.removeAttribute("aria-disabled");
  }
}

export function unavailable() {
  toast("This result could not be verified. Reopen the tab to check again.", "error");
}

export function validDocument(id) {
  return typeof id === "string" && /^(?:[a-f0-9]{32}|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})$/i.test(id);
}


export function isIngest(kind) {
  return ["ingest.paste", "ingest.file", "ingest.inbox"].includes(kind);
}
