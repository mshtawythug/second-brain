/* The fetch wrapper: token header, JSON content type, error normalization.
 *
 * The token stays in THIS module: `getToken()` hands it to upload.js, the one
 * request that cannot go through `api()` (its body is raw bytes, not JSON), so
 * the fragment is still read, held and stripped in exactly one place. */

import { recoveryText } from "/static/js/note_details.js";
import { el } from "/static/js/dom.js";
import { hasUnsavedDraft, state } from "/static/js/store.js";

/* The token arrives in the URL FRAGMENT, which is never sent to the server,
   never written to an access log, and never leaked in a Referer. We read it,
   hold it in memory, and strip it from the address bar immediately.

   This runs at MODULE EVALUATION time, which is what keeps it ahead of
   store.readUrl(): main.js calls readUrl() from boot(), and boot() cannot run
   until every module in the graph — this one included — has been evaluated. So
   the fragment is already stripped, and `location.search` is intact, exactly as
   when both lived in one file. */
let token = "";
if (location.hash.startsWith("#t=")) {
  token = decodeURIComponent(location.hash.slice(3));
  history.replaceState(null, "", location.pathname + location.search);
}

export function getToken() {
  return token;
}

export async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token) headers["X-Brain-UI-Token"] = token;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  const response = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  return readResponse(response);
}

/* A response's JSON payload, or the normalized error. Shared with upload.js. */
export async function readResponse(response) {

  /* TWO PARSE FAILURES, TWO ANSWERS — and conflating them was a real defect.
     On an ERROR response, a body that is not JSON is expected and tolerated: a
     proxy, a gateway or Starlette itself can answer with HTML or plain text,
     and the error path below falls back to `response.statusText`. That swallow
     is deliberate.
     On a SUCCESSFUL response it is not tolerable. Every route under ui/ returns
     `JSONResponse` — verified, there is no 204 and no empty-body 200 — so a 2xx
     whose body will not parse is a broken server contract, and returning `null`
     made the app pretend it had data. The caller then destructures off `null`
     and throws a raw TypeError ("Cannot read properties of null") from wherever
     it happened to touch the payload, which is arbitrarily far from the cause;
     `loadFacets` swallows it entirely and the filter dropdowns just stay empty.
     Failing here names the actual problem at the point it is detectable. */
  let payload = null;
  let unparseable = false;
  try { payload = await response.json(); } catch (e) { unparseable = true; }
  if (!response.ok) {
    const err = new Error((payload && payload.error && payload.error.message) || response.statusText);
    err.code = (payload && payload.error && payload.error.code) || "http_error";
    err.status = response.status;
    err.payload = payload;
    if (err.status === 403 && err.code === "invalid_token") showTokenNotice();
    throw err;
  }
  if (unparseable) {
    /* Same error SHAPE as the failure above — `code`, `status`, `payload` — so
       every existing caller's `catch (error) { toast(error.message) }` reports
       it without a new branch. */
    const err = new Error(
      `the server answered ${response.status} with a body that is not JSON`
    );
    err.code = "malformed_response";
    err.status = response.status;
    err.payload = null;
    throw err;
  }
  return payload;
}

/* UI-10 (QA B34): WHY EVERY CALL IS 403. The token guards `/api/` only, so the
   shell loads without it, and before this every panel showed a generic error.
   On the first 403 `invalid_token` a page sees, it puts a blocking notice over
   the app saying which of the two cases it is: no token in the URL, or a token
   this server refuses. Once per page; built with textContent only; the token is
   never echoed. The error still propagates: readResponse throws as before. */
const TOKEN_MISSING = [
  "This brain ui server needs its access token. Open the full URL that ",
  ["brain ui"], " printed in the terminal; it ends in ", ["#t=…"], ".",
];
const TOKEN_REFUSED = [
  "The access token in this link is not the one this server is using. Open the URL that ",
  ["brain ui"], " printed when it started; a restarted server mints a new token unless ",
  ["--token"], " was given.",
];
const UNSAVED_EDIT = "Your edit to this note is not saved. A copy is in the box below: select "
  + "it and copy it out before you reopen brain ui with the right link.";
let tokenNoticeShown = false;

/* True once the notice is up. palette.js asks before opening its modal: the
   keyboard shortcut still reaches `document`, and a modal <dialog> opened over
   the notice would make the notice itself inert (round 1 review). */
export function isBlockedByTokenNotice() {
  return tokenNoticeShown;
}

/* The unsaved draft as a read-only box INSIDE the notice (round 3). `.value`,
   never markup: the draft is the user's text, and text like `<img onerror>`
   stays literal. No network call: the draft is already in `state`. */
function unsavedDraftBox() {
  const box = el("textarea", "token-notice-draft");
  box.readOnly = true;
  box.rows = 8;
  box.setAttribute("aria-label", "Your unsaved edit");
  box.value = recoveryText();
  return box;
}

function showTokenNotice() {
  if (tokenNoticeShown) return;
  tokenNoticeShown = true;
  /* A restart that changes the token mid-edit must not strand the edit. Round
     2 kept the live editor out of the inert set, but a re-render of #inspector
     (Cmd+E) then minted children outside it, and app buttons became reachable
     (round-2 security audit). Round 3: the WHOLE app is inert, and an unsaved
     draft is offered in a read-only box inside the notice instead, whether it
     is held in the editor or in Preview (round 4). */
  const unsaved = hasUnsavedDraft();
  const text = el("p", "token-notice-text");
  for (const part of token ? TOKEN_REFUSED : TOKEN_MISSING) {
    text.append(Array.isArray(part) ? el("code", "", part[0]) : part);
  }
  const card = el("div", "token-notice-card");
  card.append(el("h2", "token-notice-title", "Access token needed"), text);
  if (unsaved) card.append(el("p", "token-notice-unsaved", UNSAVED_EDIT), unsavedDraftBox());
  const notice = el("div", "token-notice");
  notice.id = "token-notice";
  notice.setAttribute("role", "alert");
  notice.append(card);
  /* BLOCKING FOR THE KEYBOARD TOO, not only the pointer (round 1 review): any
     open modal closes (it would sit above the notice in the top layer), the
     app behind goes `inert`, and focus moves into the card, so Tab cannot reach
     a control the overlay covers and a screen reader starts at the notice. */
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  for (const child of Array.from(document.body.children)) child.inert = true;
  card.tabIndex = -1;
  document.body.append(notice);
  card.focus();
}
