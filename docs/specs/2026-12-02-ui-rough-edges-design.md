# `brain ui` rough edges from the 0.4.0 QA re-test

**Status:** reviewed draft. 2026-12-02.
**Source:** the QA report's "Re-test @ 73936957" → "UI rough edges" list (local only, never published:
`~/workspace/brain-qa/REPORT.md`, rows B34, B35, B36, A20, D18). The owner said "fix all" on 2026-12-02.
**Release:** 0.4.0 stays ON HOLD. Nothing here tags or releases. CHANGELOG entries go under
`## 0.4.0 - 2026-11-08` (the release is unreleased, and its spec,
`docs/specs/2026-11-25-v0.4.0-release-completion-design.md` §7, holds it for this UI work).
**Base:** every `file:line` below is at master `bb2e1e64`. Line numbers drift; each PR re-derives them.

## 0. Rules that hold for every ticket

- TDD: each ticket's first commit is a failing regression test (CLAUDE.md rule 12).
- A change the reader can see in the browser gets a browser test (`tests/test_ui_browser*.py`, the
  `browser` marker, run by CI's `browser` job). A ticket that changes no front-end code says why it has
  none. The routed-API harness stubs (`tests/ui_ask_harness.py`, `tests/ui_ingest_harness.py`) are
  updated wherever a wire shape changes.
- Synthetic data only (rule 15). No test, fixture or doc names a real person, company or document.
- The 800-line ceiling (`docs/ceiling-table.md`): a new module lands under 800; a file under 800 stays
  under it; a file already over it (`cli.py`, `mcp_server.py`) ends each PR the same size or smaller,
  and a touched row gets its trail hop.
- Confidentiality changes follow the two-flag model in `brain/ui/context.py:140-161`:
  `serve_confidential_bodies` ("may this session read a confidential note it asked for"; true on a
  loopback bind, otherwise only with `--include-confidential`) and `serve_confidential_titles` ("may a
  listing name one"; default false, `BRAIN_UI_SERVE_CONFIDENTIAL_TITLES`). `server.py:422,428` sets them
  independently.
- Every PR runs the repo's rule-14 loop: a code review and a separate completion audit (plus a security
  audit where the PR table says so), repeated at the head SHA until both pass with zero issues.

## 1. Tickets

**Amendment, 2026-12-28 (UI-01, UI-02 and UI-03).** The original decisions below
remain the default for API requests without an explicit search or receipt option.
The owner subsequently requested two exceptions on a writable, non-demo server
bound to a literal loopback IP with body access. An explicit false titles setting
disables them. Unset or blank keeps ordinary title listings private.

- The Notes tab requests confidential hits by default when the server advertises
  `private_search_available`. Mark confidential results with a lock and text.
  **Hide confidential results** must also exclude them from ranking and counts.
  Skip search telemetry in both positions so a switch cannot log a private
  query when the browser reruns it.
- Only the individual successful confidential ingest receipt may recover the
  document ID to offer **Open document** while the title remains withheld.
  Hide the action when confidential results are hidden. Recent jobs, nested
  duplicates and other listings keep their previous rules.
- The startup panel must distinguish local search from ordinary title listings.
  The [UI reference](../cli-reference.md#brain-ui) describes the request fields
  and the scope of the browser preference.

### UI-01. Search names a confidential title that every listing hides (QA item 1, B35)

**Root cause.** `routes_search.py:81-82` filters confidential rows only on the bodies flag:

```python
exclude_confidential = not ctx.serve_confidential_bodies
sensitivity_filter = DEFAULT_SENSITIVITY if exclude_confidential else None
```

On a loopback bind the bodies flag is true, so a confidential hit comes back with its title even when
`serve_confidential_titles` is false. This was a recorded ruling, not an accident: the gate test
exempts the route as "PROMPTED" (`tests/test_ui_confidential_titles_gate.py:225-232`), and
`context.py:155-157` says a typed search keeps using the bodies flag. The owner has now reversed that
ruling: search hides confidential titles the same way the listings do.

**Fix.** One predicate at the route:

```python
exclude_confidential = not (ctx.serve_confidential_bodies and ctx.serve_confidential_titles)
```

A confidential document reaches a search result only when the server may both name it and serve its
body. When either flag is off the row is **excluded**, as the listing routes exclude it (they pass
`exclude_confidential=strict` into the SQL, e.g. `routes_tree.py:28-31`), not kept with a blank title.
Exclusion is what closes the match-membership oracle the route's own comment describes
(`routes_search.py:63-79`), and the facet counts already share `sensitivity_filter` (`_facets_for`), so
they stay consistent with the rows. `_confidential_hits` / `_redact` stay, as pure defence in depth:
with this predicate a confidential row reaches them only if the sensitivity filter is bypassed. Their
docstrings say exactly that.

**Decision: exclude, not redact (2026-12-02).** The instruction was "make search do exactly what the
listing routes do for the same lens: keep a redacted row where they keep one, drop it only where they
drop it". Checked: every listing route that can name a confidential document **drops the row** under
the strict titles lens. None keeps it with a placeholder title. `routes_tree.py:28-31`
(`iter_tree_rows(exclude_confidential=strict)`, `ui/queries.py:114` choosing `_TREE_SQL`),
`routes_discovery.py:65-69,101-105,124-134` (recent, tag index, tag page), `routes_meta.py:154-163`
(the facets' tag buckets; its source and content-type counts are unlensed by that route's own
ruling), `routes_links.py:95-109`, `routes_graph.py:102-118` and `routes_related.py:107-125` each pass
`exclude_confidential=strict` into SQL that leaves the row out. The one surface that keeps an entry
and withholds its title is the job list (`routes_jobs.py:46-87`, `title_withheld`), and it lists the
user's own submissions, not documents. So matching the listings means excluding, and the design
stands. The lens is the same one every listing uses, `strict = not ctx.serve_confidential_titles`,
computed inline at each route (there is no shared helper to call; adding one for a single boolean
expression is not worth a module). Search ANDs it with the bodies lens it already had, exactly as the
related-notes rail already does (`routes_related.py:107`,
`strict = not (ctx.serve_confidential_titles and ctx.serve_confidential_bodies)`), because a hit's
snippet is body text: the bodies lens alone still decides the snippet, and a row whose title may
be shown but whose body may not (titles on, bodies off) stays excluded, as it is today, to keep the
match-membership oracle closed. The cost is stated plainly below: under the default, the Agent tab and
a direct note link still reach confidential documents, and the terminal's `brain search` finds them,
but the UI's search box does not.

**Docs and comments in the same PR.** `context.py:155-157`, the `_PROMPTED` comment in the gate test,
`tests/test_ui_confidential.py`'s module docstring table (`:23`, `:33`), and `docs/cli-reference.md`'s
`brain ui` section and `docs/configuration.md:715` (the `brain ui` row of the CLI/MCP table) say that
search follows the titles flag too. `/api/notes/{id}` stays PROMPTED: a reader who opened a note by id
is not being told it exists.

**Behaviour change, stated in the CHANGELOG.** With the default `BRAIN_UI_SERVE_CONFIDENTIAL_TITLES`
off, `brain ui`'s search no longer finds confidential documents at all. `brain search` at the terminal
is unchanged (the CLI is inside the trust boundary, `docs/configuration.md:700-724`).

**Tests.**
- `tests/test_ui_confidential_titles_gate.py`, made able to see the change:
  - the corpus gets chunks: `_make_doc` (`:52-80`) inserts `documents` rows only, and both legs of
    `hybrid_search` and `compute_facets` read `FROM chunks` (`search.py:565-568`, `facets.py:111-113`),
    so without chunks no search can match anything. Each document gets a `chunks` row with its content
    (`body of {title}`) and an embedding from the `fake_embedder` fixture at the column's dimension (or
    the corpus is built with `create_vault_note`, as `tests/test_ui_confidential.py` does). Chunks may
    make further routes (for example related notes) able to name the sealed document; that is
    intended, and the gate then checks them too;
  - the gate client's `search_fn` (`:169`, `lambda *a, **k: []`) becomes a real search function, so
    result rows are checked and not only facets;
  - `_QUERY_STRINGS["/api/search"]` (`:217`, `q=severance`) becomes a query both fixture documents
    match (their content is `body of {title}`, so `q=body`), so the anti-vacuity test
    (`:456-483`) sees the ordinary document on the search route;
  - `/api/search` moves from `_PROMPTED` to `_KNOWN_GATED`, the size guard (`:423`,
    `assert len(_PROMPTED) == 2`) becomes `== 1`, and the `_PROMPTED` comment records the reversed
    ruling with its date.
  With those changes the "every unprompted surface hides it or none of them do" test covers search
  under both flag values. The regression proof: it fails on master's `routes_search.py`.
- `tests/test_ui_confidential.py` (it already runs the real `hybrid_search`): the four combinations of
  the two flags. Only titles-on and bodies-on returns the confidential row, and the facet counts never
  include it otherwise. `test_loopback_snippet_is_not_redacted` (`:462-469`, a `serving` client with
  only the bodies flag) is rewritten as the titles-on-and-bodies-on case; under the new predicate its
  current form raises `KeyError`.
- No browser test: no front-end code changes; the Notes tab renders whatever rows the API returns.

### UI-02. The banner and docs on confidential bodies (QA item 2, B34, D18)

**Owner decision (2026-12-02): keep serving confidential bodies by default on a loopback bind.** Only
the wording changes.

**Root cause.** The startup panel says `Confidential  bodies served (loopback bind)`
(`cli_ui.py:113`). That is true but incomplete: on a writable loopback server the Agent tab also
answers from confidential documents (`ask_service.py:299-300`, A7), and the panel says nothing about
titles, which a second, separate flag governs.

**Fix.** The panel prints two lines for the confidentiality mode on every bind:
- the existing bodies line, extended with "the Agent tab answers from them" **only** on a loopback bind
  that is not `--read-only`. The Agent tab needs `ingest_enabled`, which is `loopback and not
  read_only` (`server.py:445`, `ask_service.py:358-370`), so on a network bind or loopback alias with
  `--include-confidential`, or on a read-only loopback server, the tab is refused and the phrase would
  be false;
- a titles line: `titles hidden from listings and search (BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=false)`
  or `titles shown in listings and search (BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=true)`.

`_panel` gains `serve_titles: bool = False` (fail-closed default, from `cfg.ui_serve_confidential_titles`
at the call site), and the existing call in `tests/test_cli_ui.py:127-136` is updated. Docs: the
`brain ui` section of `docs/cli-reference.md` ("Confidential bodies follow the bind"),
`docs/cli-reference.md:609-616` and README.md:208 (the same egress paragraph, twice), and the `brain ui`
row of `docs/configuration.md:715` state both flags and when the Agent tab answers from confidential
documents.

**Tests.** `tests/test_cli_ui.py`: the two lines for loopback (writable and `--read-only`), network
bind, network + `--include-confidential`, and loopback alias with and without
`--include-confidential`, each with titles on and off. No browser test: the panel is terminal output.

**Decision (2026-12-02, PR-D): a third titles wording.** With titles on and bodies withheld (a
network bind or loopback alias without `--include-confidential`), `titles shown in listings and
search` would be false after UI-01: search names a confidential document only when titles AND
bodies are both served, and the related-notes rail applies the same AND (`routes_related.py`). That
case prints `titles shown in listings; search and related notes leave them out while bodies are
withheld (BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=true)` (related notes named in PR #148 round 1). The
other two wordings are as above. Round 1 also has `_start` pass the built context's own gates
(`serve_confidential_bodies`, `serve_confidential_titles`, and `ask_unavailable_reason(context) is
None` for the Agent clause) instead of re-deriving them from the bind and the config.
`docs/configuration.md:715` (the `brain ui` table row) is edited by PR-A, so PR-D states both
settings and the Agent tab in a paragraph after the table instead of in that row.

### UI-03. Finished jobs vanish from `/api/jobs` (QA item 3, D18)

**Root cause.** The registry already keeps finished jobs: 50 of them for an hour
(`ingest_limits.py:16-17`, `jobs.py` `_evict_locked`), and asks for 10 minutes
(`ask_service.py:66`). But `list_jobs` drops every ask (`routes_jobs.py:246`, `if s.kind != ASK_KIND`,
roadmap decision A10), so right after an ask succeeds the list is `[]`, which is what QA saw. And the
front end never renders the list as history: the Ingest panel shows only the ids this browser tab
submitted (`static/js/jobs.js`, "REMEMBERED IDS"), and the only reader of `GET /api/jobs` is the Agent
tab's "is an ingest ahead of me" check (`static/js/ask.js:191-205`). The server has a history and the
UI shows none of it.

**Fix (API).** `GET /api/jobs` lists every retained job, asks included, newest first, in **one listed
shape for every kind**: today's listed keys plus `title`, `document_id` and `title_withheld`.
- An ingest-kind entry takes the three from its result through the existing lens (`lensed_result`,
  `routes_jobs.py:46-87`), so a confidential document's title and id are withheld exactly as
  `GET /api/jobs/{id}` withholds them. `title` and `document_id` are null and `title_withheld` false
  while the job has no result.
- An ask entry has **`id: null`**, `title: null`, `document_id: null`, `title_withheld: false`, and the
  state, timestamps and error. A10's property is kept: an ask's result is readable only by the id its
  submitter holds, because the list never discloses that id. The A10 comment (`ask_service.py:64-65`)
  and the `list_jobs` docstring say asks are listed as anonymous entries.
- The bound is the registry's existing retention (50 jobs, one hour; asks 10 minutes). No new knob.

**Fix (UI).** The Ingest tab gets a **Recent jobs** list under the job panel, rendered from
`GET /api/jobs`: one row per entry, newest first, at most `MAX_REMEMBERED` (20), with the kind label,
state, finish time, the title (or "title withheld") and *Open in Notes* when `document_id` is present.
Ask rows read "Agent question" with no link. It refreshes when the tab is shown and when a job this tab
tracks settles; no new polling loop. `ask.js`'s ingest-ahead check filters to non-ask kinds
(`job.kind !== "ask"`), because asks now appear in the list and an earlier ask is not an ingest. Titles
are rendered with `textContent`, never as markup.

**Tests.**
- Rewritten, because they pin A10's old listing: `tests/test_ui_ask_routes.py:487-501`
  (`test_ask_jobs_are_left_out_of_the_job_list`), `tests/test_ui_ask_wire_contract.py:161-181` (the
  `(listed,) = …` unpack and `LISTED_KEYS`), and `tests/ui_ask_harness.py:55,91` (`LISTED_KEYS`,
  `listed_job`). New assertions: an ask is listed with `id: null` and null title/document id; every
  entry has exactly the new listed key set; an ingest entry's title is lensed (withheld when titles are
  off, present when on); eviction still applies.
- `tests/test_ui_confidential_titles_gate.py` keeps covering `/api/jobs` with its sealed paste job.
- Browser tests (routed API): the list renders a succeeded ingest with its title and link, a withheld
  title with no link, and an ask row with no link; and the Agent tab does not report "waiting for the
  ingest job" when only an ask is ahead.

### UI-04. Cancel has no intermediate state (QA item 4, B36, D18)

**Root cause.** A cancel of a running job sets `cancel_requested` (`jobs.py` `cancel`) and the wire
`state` stays `running` (`routes_jobs.py:174`) until the runner reaches its next checkpoint. The front
end already shows "Cancelling…" from the flag (`ask_view.js:135`, `ingest_view.js:89`), but an API
client sees only `running`.

**Fix.** The internal `JobState` (`jobs.py:49`) is unchanged: the registry's state machine and its
tests stay as they are. The wire `state` gains one derived value: `snapshot_payload` emits
`"cancelling"` when the snapshot is `running` and `cancel_requested` is true. `cancel_requested` stays
on the wire. `cancelling` is not terminal: polling continues, and the job still ends `cancelled`, or
`succeeded` with a `cancel_too_late` event (`jobs.py:26-29`). `POST /api/jobs/{id}/cancel` answers 202
with `state: "cancelling"` (its status code is still chosen from the internal state,
`routes_jobs.py:277`).

Front-end consumers (re-derive with `grep -n '"running"\|data-state' src/brain/ui/static/js/*.js
src/brain/ui/static/css/*.css`):
- every test for `running` treats `cancelling` as running: `ingest_view.js:79,138,192`,
  `ask_view.js:154,212`, `ask.js:199`;
- the CSS that styles `[data-state="running"]` (`static/css/ask.css:200`, `static/css/ingest.css:287`;
  the elements take `record.state` via `ingest_view.js:125` and `ask_view.js:188`) styles `cancelling`
  too;
- the stale-poll guard in `apply()` (`ingest.js:198-228` and its twin in `ask.js`) never moves a row
  from `cancelling` back to `running`, so a poll sent before the cancel neither undoes the state nor
  re-announces "job running";
- "Cancelling…" is shown from the state, with the flag kept as a fallback.

`docs/cli-reference.md` lists the new state value.

**Tests.** A route test: cancel a running job (a runner blocked on an event, as the existing cancel
tests do) and assert `state == "cancelling"` on the 202 and on the next `GET`, then `cancelled` after
the checkpoint; a queued job's cancel still goes straight to `cancelled`. The harness stubs that emit
`running` plus `cancel_requested` (`tests/ui_ask_harness.py:209-217`, `tests/ui_ingest_harness.py:225-226`)
emit `cancelling`. Browser tests: a routed `cancelling` snapshot shows "Cancelling…", offers no Cancel
button and keeps polling; a stale `running` poll after it does not revert the row.

### UI-05. The Agent tab offers only `hybrid` (QA item 5, D18)

**Root cause.** `ask_service.py:74-77` pins `ASK_MODES = ("hybrid",)` (v1 decision A9), the runner
always passes `mode=HYBRID_MODE` (`ask_service.py:295`), and `parse_ask` rejects any field outside
`{"question", "no_loop", "history"}` (`routes_ask.py:45`), so `"mode":"fuse"` is a 400
`unknown_field`. `brain ask` takes four modes (`ask.py:42`, `ASK_MODES = {"hybrid", "auto", "fuse",
"local"}`); MCP `brain_ask` too.

**Why the CLI path is not simply called.** A graph mode needs AGE loaded, an autocommit connection, an
AGE check and a bootstrapped `AgeBackend` (whose `bootstrap` requires autocommit:
`graph_rag/backends/age.py:175`). The CLI does that inline (`cli.py:5096-5130`), and MCP repeats it in
`brain_ask`'s graph branch (`connect_age`, `conn.autocommit = True`, `_require_age_or_mcp_error`,
`AgeBackend().bootstrap`). A third copy in the UI is what DRY forbids.

**Fix (shared seam).** A new leaf module `brain/ask_connection.py` (under 100 lines) owns "a connection
and a graph backend for an ask in this mode":

```python
from brain.errors import GraphModeUnavailable  # AGE is not in this database image
# (PR-H: the seam defines no class of its own; it raises and re-exports this one)

@contextmanager
def ask_connection(
    mode: str,
    *,
    open_hybrid: Callable[[], AbstractContextManager[Connection]],
    open_graph: Callable[[], AbstractContextManager[Connection]],
) -> Iterator[tuple[Connection, GraphBackend | None]]:
    # hybrid: with open_hybrid() as conn: conn.autocommit = True; yield conn, None
    # graph:  with open_graph() as conn: load_age(conn); conn.autocommit = True;
    #         if not age_extension_available(conn): raise GraphModeUnavailable
    #         backend = AgeBackend(); backend.bootstrap(conn); yield conn, backend
```

Two openers, because the callers differ by mode: MCP's hybrid branch uses the persistent DB-08
connection (`_mcp_conn`, `mcp_server.py:544-560`), which must keep serving hybrid asks and must not
have `LOAD 'age'` run on it, while its graph branch opens a fresh connection. The CLI passes
`connect(url)` for both; MCP passes `_mcp_conn(state)` for hybrid and `connect(url)` for graph; the UI
passes `ctx.connect` for both (already autocommit, `server.py:380-400`). `load_age` rolls back its
probe, so setting autocommit after it is safe. The CLI's `ask` and MCP's `brain_ask` move onto the seam
and drop their own `conn.autocommit = True` lines, and each maps `GraphModeUnavailable` to its existing
message (`_require_age_or_exit`'s sentence and exit 1; `_require_age_or_mcp_error`'s `INTERNAL_ERROR`),
so their behaviour does not change. Both files shrink. Imports inside the module are lazy where
`brain.ui.app`'s import budget needs it (`tests/test_import_cycles.py`).

`age_extension_available` (`db.py:387`) answers "installable", not "installed". As on the CLI today, a
graph ask on an image where `brain init` never created the extension runs `AgeBackend.bootstrap`'s DDL;
the UI inherits that behaviour rather than adding a second rule.

**Fix (UI).**
- `ask_service.ASK_MODES` becomes the four modes, `hybrid` first. It stays a local literal because
  importing `brain.ask` loads `httpx` (`ask_service.py:74-76`); the existing pin test changes from
  "equals `HYBRID_MODE`" to `set(ui.ASK_MODES) == brain.ask.ASK_MODES`.
- `parse_ask` accepts an optional `mode` (default `hybrid`); an unknown value is 400 `invalid_mode`.
  `_ASK_FIELDS` gains `mode`, and its comment (`routes_ask.py:43-44`, "a client that believes it chose a
  mode is told it did not") is rewritten. `AskSpec` gains `mode: str = "hybrid"`.
- Graph modes follow MCP's confidentiality rule (`brain_ask` refuses them under `hide_confidential`
  because the graph is derived from every document): when `ctx.serve_confidential_bodies` is false, a
  graph mode is 400 `mode_unavailable`. Today the Agent tab runs only on a writable loopback bind, where
  that flag is always true, so this is defence in depth.
- `GET /api/ask/config` already returns `modes` (`routes_ask.py:58`); its meaning changes from "the
  vocabulary" to "what this server offers now": all four when AGE is installable in the database and
  bodies may be served, else `["hybrid"]`. A new key `graph_modes_reason` is `null`, `age_unavailable`,
  `confidential_withheld` or `ask_unavailable` (the fourth value and the order they are checked in
  were added by the PR #150 review; see Decisions below). The probe is `age_extension_available` on
  one short connection; a probe failure reports `["hybrid"]` with `age_unavailable` rather than
  failing the route.
  `tests/ui_ask_harness.py:65-69` (`CONFIG_KEYS`) gains the key.
- The runner opens its connection with `ask_connection(spec.mode, open_hybrid=ctx.connect,
  open_graph=ctx.connect)` and passes `mode` and `backend` to `ask`. `GraphModeUnavailable` maps to job
  error `graph_unavailable` with a fixed message (the image may have changed after the config was read).
- The tab gets a mode `<select>` beside *Quick answer*, filled from `config.modes`, hidden when only
  `hybrid` is offered. A follow-up keeps the mode of the turn it follows. `docs/cli-reference.md`'s
  Agent-tab and `POST /api/ask` paragraphs list the modes, `graph_modes_reason` and the new error codes.

**Tests.** `tests/test_ask_connection.py` (new): hybrid yields an autocommit connection and no backend;
a graph mode yields a bootstrapped backend on the test database (port 5434 runs the AGE image, as the
existing `--mode local` tests rely on: `tests/test_cli_ask_fallback.py:245`,
`tests/test_mcp_ask_fallback.py:166`); a graph mode where AGE is unavailable raises
`GraphModeUnavailable`, simulated with `monkeypatch` on the seam's `age_extension_available` lookup
(a standard test double, allowed by CLAUDE.md rule 13), since the test database has AGE. The existing
CLI and MCP ask tests pass unchanged (they prove the refactor kept behaviour); add one CLI and one MCP
test that the unavailable case still gives the old message, and one MCP test that a hybrid ask still
uses `_mcp_conn`. UI: `parse_ask` accepts each mode and rejects `"bogus"`; a graph mode with bodies
withheld is 400; the config route's three `graph_modes_reason` values; a `fuse` job passes `mode="fuse"`
and a backend to `ask`; `graph_unavailable`. A browser test: the select appears with four modes from a
routed config, is hidden with one, and the submitted body carries the chosen mode.

**Decisions (2026-12-03, PR-C; "fix all, stop asking", the conservative option each time).**
- A hybrid ask sends no `mode` key; only a graph mode is sent. The body of a hybrid ask stays what
  RM-18b sent, which `test_a_fresh_ask_sends_no_history` pins.
- While a follow-up is set up the select shows its turn's mode and is disabled, as *Quick answer* is;
  **New question** frees it.
- `offered_modes` checks the bodies flag first and opens no connection when it withholds them; it
  probes AGE on every config read (no cache) while asking is enabled.
- (PR #150 review) When the server cannot ask (`ask_unavailable_reason` set: `read_only`,
  `requires_loopback`, `jobs_unavailable`), `offered_modes` opens no connection and returns
  `["hybrid"]` with a new, documented `graph_modes_reason` value, `ask_unavailable`. Not `null`
  (the contract reads `null` as "every mode offered") and not `age_unavailable` (nothing was
  probed, so that would be a false claim); the config's `reason` says why. Order:
  `confidential_withheld`, then `ask_unavailable`, then the probe. The probe's
  `except psycopg.Error` is not widened. Found because `test_ui_security`'s pinned-CSP read of
  `/api/ask/config`, whose connection raises on SQL, got a 500.
- (PR #150 review) A graph-mode `GraphBackendError` / `GraphTenantError` maps to a new job error,
  `graph_failed`, whose message is `describe_ask_failure`'s "graph retrieval failed (<class>)",
  the CLI's and MCP's sentence, instead of `internal_error`. Small and the same wording, so fixed
  here rather than deferred.
- (PR #150 review) `ask.js` keeps both mode fallbacks, each now pinned by a browser test:
  `fillModes` selects `hybrid` wherever the config lists it (the server lists it first, the tab
  does not rely on that), and a follow-up sends its record's mode, not the select's value (the
  select is disabled during a follow-up, so the two agree on every user path; the record stays the
  source of truth, the select only shows it).
- `ask_connection.HYBRID_MODE` is a local literal, pinned equal to `brain.ask.HYBRID_MODE` by test, so
  `brain.ask` does not gain an import. The CLI's and MCP's AGE-absent text each moves into one helper
  (`_exit_age_unavailable`, `_age_unavailable_error`) shared with `_require_age_or_exit` /
  `_require_age_or_mcp_error`, so the text exists once per surface.
- `graph_unavailable`'s fixed message: "The graph modes need Apache AGE, which this database does not
  have. Ask again in hybrid mode."
- Same PR, test-only: six job/ask browser tests stop depending on the poll clock
  (`cancel_linger=None` plus `release()`, a held next poll, a job the test finishes, requests counted
  in the route handler). The Agent and Ingest harnesses' static server also gets a listen backlog of
  128 (stdlib: 5): on a loaded machine a page's burst of about fifty requests overflowed it, the kernel
  reset a module request, `boot()` never ran, and unrelated tests timed out. The other browser files
  run their own static servers with the stdlib backlog and can still flake that way under heavy load;
  left for a follow-up rather than widened into this PR.

### UI-06. Mixed timestamp formats in note frontmatter (QA item 6, B36)

**Root cause.** Two formats are written into the same two fields:
- Note creation stamps `created` and `updated` with `now.isoformat(timespec="seconds")`
  (`vault/note_builder.py:104,111-112`), and callers pass a naive local `now` (`cli.py:7158`,
  `mcp_server.py:2521`), giving `2026-11-16T21:04:44`.
- Every later bump writes `datetime.now(UTC).isoformat()` (`vault/rename.py:647`,
  `vault/frontmatter.py:195,240`), giving `2026-11-17T05:04:44.123456+00:00`.
- `vault/daily_index.py:213` writes a third: UTC, seconds, with an offset.

So a note created and then moved in the UI carries one of each.

**Fix.** One formatter, in a new leaf `brain/vault/timestamps.py`:

```python
def frontmatter_timestamp(now: datetime | None = None) -> str:
    """UTC, seconds precision, explicit offset: '2026-11-17T05:04:44+00:00'."""
```

A naive `now` is taken as local time (`now.astimezone(UTC)`); `None` means `datetime.now(UTC)`. Every
writer of a `created` or `updated` frontmatter field calls it: `note_builder.py` (both fields), the
three bump sites above, `daily_index.py`, and the MCP note writers (`mcp_server.py:2521-2522`,
`:2643-2644`, `:4782-4783`); the PR re-derives the full set with
`grep -rn '"created"\]\|"updated"\]\|isoformat(timespec' src/brain`. The `{{datetime}}` template variable
(`note_builder.py:85`) is body text, not a managed field, and is unchanged.

**Readers.** `dump_frontmatter` writes with `yaml.safe_dump`, which quotes a timestamp-like string, so a
value brain wrote loads back as `str`. Only an unquoted, hand-written value loads as a `datetime`, naive
or aware. The PR lists every reader of `created` / `updated` (at least `daily_index.py:175`) and why
each is safe with both forms.

**Out of scope, on purpose.** The ingested-tier mirror export (`vault/export.py:338-340`) writes
`ingested_at.isoformat()` and is not changed: it is derived from the database, and changing its format
would rewrite every mirror on the next sync. **No existing note is rewritten**: a note keeps whatever
`created` it has, and only the field a write already touches takes the new format.

**Tests.** `tests/test_vault_timestamps.py` (new): naive local, aware non-UTC and aware UTC inputs, and
microseconds dropped. A regression test for the QA sequence: build a note, apply a rename/move, and
assert `created` and `updated` have the same format. One test per writer that its field matches the
format. Existing tests that pin an old format (likely in `tests/test_daily_index.py`,
`tests/test_mcp_vault_tools.py`, `tests/test_vault_frontmatter.py`, `tests/test_editor.py`; re-derive)
are updated and listed in the PR. No browser test: frontmatter is file content.

### UI-07. `/api/notes/{id}` returns `source_kind: null` for vault notes (QA item 7, B35)

**Root cause.** `notes_service.py:156` copies `row.source_kind`, which is NULL for a vault-tier note:
authored notes have no `sources` row. The inspector shows it as "—" (`static/js/inspector.js:215`).
The terminal shows the same NULL as "manual" (`format.py:57`), which is QA F32 / BL-76; `manual` is a
real source kind, and the `--source manual` filter does not match these notes.

**Fix.** The note payload reports `source_kind: "vault"` when the stored kind is NULL and the note's
tier is `vault`; an ingested note keeps its stored kind, and an ingested row with no source (if any)
stays `null`. `vault` is chosen over `manual` so the UI does not repeat BL-76: no source filter claims
these notes as `manual`. It matches the glyph the front end already draws for them
(`static/js/results.js:18,34`, `vault: "🌱"`). Search and discovery rows are out of scope: they carry
no tier, and the front end already renders their NULL with the vault glyph. BL-76 (the CLI) stays in
the backlog.

**Tests.** A route test: a vault note reports `vault`, an ingested note its real kind. A browser test:
the inspector's meta line shows `vault` for a routed vault note.

### UI-08. `/api/tags/<unknown>` is 200 `[]` (QA item 8, B35)

**Root cause.** `routes_discovery.tag_documents` (`routes_discovery.py:111-138`) returns
`{"tag", "documents": [], "count": 0}` when nothing matches; an unknown note or job is a 404
(`note_not_found`, `job_unknown`).

**Fix.** An empty result is 404 `tag_not_found` in the standard error envelope
(`{"error": {"code", "message"}}`, `errors.py:31-38`); the envelope is not extended. "Unknown" means "no
document this server would list carries it", decided on the same lensed query the 200 uses, **not** on
the whole corpus: a tag carried only by confidential documents is a 404 under the strict titles lens,
exactly like a tag that does not exist, so the status code is not an oracle for confidential tags. The
tag view (`static/js/discovery.js:232-244`) today puts the error message in its `loadError` paragraph;
on a 404 `tag_not_found` it shows the empty state "No notes carry this tag." under the tag it
requested instead, and keeps `loadError` for real failures.

**Tests.**
- Route tests: unknown tag 404; a tag only on drafts 404; a confidential-only tag 404 with the titles
  flag off and 200 with it on; a known tag 200. `tests/test_ui_routes_discovery.py:392-398`
  (`test_an_unused_tag_is_an_empty_list_not_an_error`) pins the old ruling and is replaced.
- `tests/test_ui_confidential_titles_gate.py`: `_names_the_sealed_document` asserts 200 for every route
  (`:309`); `/api/tags/sealed-topic` under the strict lens now answers 404. The helper treats a 404
  `tag_not_found` on `/api/tags/{tag}` as "hides", with the reason written beside it (the 404 is the
  hiding), and any other non-200 still fails.
- A browser test: a routed 404 `tag_not_found` shows the empty-state text and no error line.

### UI-09. `brain ui --help` suggests subcommands (QA item 9, B34)

**Root cause.** `brain ui` is a Typer sub-app with `invoke_without_command=True` and only a callback
(`cli_ui.py:53-60,162`, registered at `cli_ui.py:388`), so Click renders a group's usage line:
`brain ui [OPTIONS] COMMAND [ARGS]...`. It has no subcommands; the group exists only to leave room for a
future `brain ui open`.

**Fix.** Register `brain ui` as a plain command (`app.command("ui")`), dropping the sub-app. YAGNI: a
future subcommand can bring the group back. The test fixtures that build `root = typer.Typer();
register_ui_commands(root)` (`tests/ui_cli_support.py:78-79`, `tests/test_cli_help_rendering.py:51-53`)
break, because Typer collapses an app with a single command (`invoke(root, ["ui", …])` exits 2,
"unexpected extra argument(s) (ui)"); they gain a no-op root `@root.callback()` or use the real
`brain.cli.app`. `tests/test_cli_ui.py:71-73` imports `ui_app`; those tests move to the registered
command. If this proves wider than the fixtures, the fallback is to keep the sub-app and pass
`subcommand_metavar=""`; the PR says which and why.

**Tests.** Through the real `brain.cli.app` (so the program name is `brain`): the `--help` usage line is
exactly `Usage: brain ui [OPTIONS]`, and `brain ui extra` is a usage error (exit 2). No browser test.

### UI-10. The token-mode shell does not explain a 403 (QA item 10, B34)

**Root cause.** The token guards `/api/` only (`security.py:188-203`); the shell at `/` loads without
it by design. The token arrives as the `#t=` fragment (`static/js/api.js:16-20`). When the fragment is
missing or wrong, every API call answers 403 `invalid_token`, and the shell shows only generic errors.

**Fix.** `readResponse` in `api.js` (shared by `api()` and `upload.js`, `api.js:41`) recognises a 403
with code `invalid_token` and, once per page, shows a blocking notice (a `role="alert"` panel over the
app, built with `textContent`):
- no token held: "This brain ui server needs its access token. Open the full URL that `brain ui`
  printed in the terminal; it ends in `#t=…`."
- a token held and refused: "The access token in this link is not the one this server is using. Open
  the URL that `brain ui` printed when it started; a restarted server mints a new token unless
  `--token` was given."
The token is never echoed. The error still propagates to the caller, so nothing else changes.
`docs/cli-reference.md` and `docs/guides/brain-ui-on-your-phone.md` mention the notice.

**Tests.** Browser tests with a routed API that answers 403 `invalid_token`: no fragment shows the
first text, a wrong fragment the second, a 200 API shows neither, and a non-token 403 (`read_only`)
shows neither.

**Decision (2026-12-02, PR #148 rounds 1 to 4): blocking, and an unsaved edit is copied into
the notice.** The notice blocks the keyboard as well as the pointer: open dialogs close, the
whole app behind it is `inert`, focus moves into it, and the palette does not open over it. A
restart that changes the token mid-edit must not strand the user's text. Round 2 kept the live
editor out of the inert set, but a re-render of `#inspector` (Cmd+E) then created children
outside it and app buttons became reachable (round-2 security audit and code review). So round
3 inerts the whole app, and when `hasUnsavedDraft()` (in `store.js`) is true the notice holds
a `readonly` `<textarea>` filled with the draft through `.value` (never markup, no network
call), under: "Your edit to this note is not saved. A copy is in the box below: select it and
copy it out before you reopen brain ui with the right link." Round 4: the check is not gated on
edit mode, because Cmd+E to Preview keeps the draft (`hasUnsavedEdit()`, which required
`state.editing`, is replaced). The same check now drives the A7 discard prompt, which skipped a
draft held in Preview (pre-existing).

### UI-11. Release-completion spec §9 mislabels BL-57 and BL-58 (follow-up a)

`docs/specs/2026-11-25-v0.4.0-release-completion-design.md:119` says "RM-14c reranker adoption
(latency) and RM-22b engagement adoption (data gate): BL-57, BL-58". Per the backlog
(`docs/plans/2026-10-23-backlog-reconciliation.md:258-259`; BL-57 filed by #131 and amended by #141, BL-58 filed by #133): BL-58 is the reranker's
uncapped query length (an HTTP 500 past 2048 tokens), and BL-57 is that `brain explain` does not show
the engagement multiplier. The reranker is closed, not adopted for latency (BL-5, line 207). Turning
engagement on waits for three things (line 333): RM-22a's data gate (`brain usage --engagement`), an
eval with the stage on and off, and the owner's p95 ≤ 20 ms timing check. The line is rewritten to say
exactly that, and §7's hold note points at this spec.

### UI-12. `.claude/scripts/assert-base.sh` (follow-up b)

The team-driven-development skill calls `.claude/scripts/assert-base.sh <base>`, which did not exist.
`.claude/` is not tracked (`git ls-files .claude` is empty) and not ignored either: `.gitignore:16`
ignores only `.claude/worktrees/`, and the `**/.claude/...` entries are lines in the main checkout's
local `.git/info/exclude`, so the directory shows as untracked once it holds a file. The script is created locally, `chmod +x`, and not committed;
`/.claude/scripts/` is added to the main checkout's `.git/info/exclude` so a stray `git add -A` cannot
pick it up (commits stage files by explicit path regardless). It fails unless HEAD equals
`<remote>/<base>` (remote `origin`, else the repo's only remote, here `second-brain`), fails when that
ref is missing, and exits 2 on bad usage. Done on 2026-12-02; nothing ships.

### UI-13. Back/Forward discards an unsaved draft without asking (found in PR #148 review)

**Root cause** (lines at master `c42cc477`). `onPopState` (`static/js/main.js:147`) runs `readUrl()`,
then `dispatch({ note: null })` (`:153`), then `openNote(state.selectedId)` (`:154`). `openNote` asks
through `confirmDiscardDraft` (`inspector.js:54`, `:405`), which asks only when `hasUnsavedDraft()`
(`store.js:116-122`) is true, and that needs `state.note`. The clear at `:153` makes it false, so
browser Back or Forward threw an unsaved draft away without the "Discard your unsaved changes?"
prompt, in edit mode and in Preview. An entry that kept the same note (only a filter differed)
reopened it and lost the draft too. Pre-existing; PR #148 fixed the sibling paths and deferred this
one.

**Fix.** `onPopState` asks first, before `readUrl()` changes the state, through the same
`confirmDiscardDraft` (now exported); there is no second prompt. It asks only when there is a draft
and the URL's `id` differs from the shown note's.
- **Discard changes:** it proceeds as before (read the URL, clear, open the note, re-run the search).
- **An entry that keeps the same note** is not a "leave": with a draft, the note is not reopened and
  the draft stays, with no prompt. The search and controls still follow the URL.
- **A pending keystroke URL write is dropped first.** `onPopState` starts with
  `cancelPendingUrlWrite()` (`store.js`). Typing in the search box schedules a 200 ms
  `replaceState`; fired while the prompt holds Back, it wrote the shown note's URL over the entry
  Back moved to, so Discard reopened the same note and went nowhere (review round 1, F2; kept under
  ruling 6).

**Review round 2 (R2-1, R2-2) and the team lead's binding rulings (2026-12-03).** "Replace on disk"
(`overwriteOnDisk`) opens its confirm only after a GET for the fresh `body_hash`, a round trip with
nothing modal up. Round 1 had Back close an open Replace or Delete as a Cancel and reuse one pending
discard prompt. Round 2 found the late Replace dialog then took over the discard prompt with both
close listeners bound (**Replace on disk** wrote the draft and discarded it; the draft was lost on a
409), or opened for a note no longer shown and sent that note's draft to the old id. The reviewer
suggested re-checking after the GET; the rulings below replace that, and the round-1 dismiss-and-
reuse behaviour with it. Both races were on master too.
1. **The shared confirm dialog owns its listener lifecycle.** Every open goes through `openConfirm`
   (`askConfirm` for a promise of the answer): its own `AbortController`, every listener bound to
   its signal, and the close aborts it, so a stale Replace, Delete or discard handler can never fire
   under another label. The discard prompt, `overwriteOnDisk` and `deleteNote` all use it. While a
   dialog is open (until its queued close event has run), a new open is **refused**, never merged,
   relabelled or reused; a refused ask answers false, so nothing proceeds on a question not asked.
   Reading taken: refused rather than queued, the more conservative of the two.
2. **A popstate while any confirm dialog is open is a no-op that restores the URL** with
   `restoreUrl()` (`store.js`, an immediate `pushState` of the shown note's URL). It never touches
   the open dialog, which still works. A second Back while the discard prompt is open is the same
   no-op, so `onPopState` captures the entry it moved to before asking, and a Discard puts that
   entry back (`replaceState`) before reading it. Reading taken: "any confirm dialog" is
   `#confirm-dialog`; the New-note dialog and the palette are not confirms and are unchanged.
3. **`overwriteOnDisk` snapshots `{ noteId, body }` at the click**, and the PUT sends only that
   snapshot; it never reads `state.draftBody` later. If the open note's id is no longer the
   snapshot's, it aborts with a toast and no PUT; it checks before the confirm opens and again
   before the PUT. Reading taken: the base `body_hash` is not in the snapshot, because the PUT must
   carry the fresh one from the GET (the base is the hash the server just refused). Text typed
   after the click is neither sent nor lost: see 5.
4. **A Replace in flight makes the app busy**, from the click through the GET and the confirm to the
   PUT's answer (`replaceIsInFlight()`). A popstate while busy only restores the URL, as in 2.
   Reading taken (conservative): opening another note (`openNote`) and Delete are refused while
   busy, with a toast, and a second Replace click is ignored, so the note being replaced cannot
   change or vanish under it. The button carries `aria-busy` for the whole flight.
5. **The draft is cleared only after the PUT succeeds.** On failure it stays and the error shows.
   On success it is cleared only when it still equals the snapshot; otherwise the editor keeps the
   newer text marked unsaved, and the toast says the clicked-time text was saved. This replaces the
   phase-4 read at PUT time, which kept late keystrokes but sent whichever note's draft was open;
   `test_typing_DURING_the_overwrite_round_trip_is_kept_and_not_reported_saved`
   (`tests/test_ui_browser.py`) pins the new contract.
6. **The pending debounced search-query `replaceState` is still cancelled on popstate**, held or not.

`deleteNote` has no late open of its own (it opens in the click's task, with no await before
`showModal`); its exposures were a Replace GET still out when it opened, now refused under 4, and
its listeners outliving a cancel, now aborted under 1.

**Decision (2026-12-03): Cancel restores the URL with `history.pushState`.** The browser has already
moved the URL when `popstate` fires, but `state` still describes what is on screen, so Cancel calls
`syncUrl()`; the ids differ, which makes it a navigation, so it pushes the shown note's URL. The
note, the draft and the editor mode stay. The address bar then names what is shown, and a Back from
there asks again. The cost is that the Forward entries past that point are dropped. A
`history.go()` correction was rejected: the app keeps no history index, so it cannot tell a Back
from a Forward, nor how many entries the user moved.

**The other `note: null` dispatches are safe.** `openNote` clears after a failed fetch, after its
own prompt has passed. `deleteNote` clears in its close handler, after a delete the user confirmed by
typing the title. `store.js`'s initial `state` is the third.

**Tests.** `tests/test_ui_browser_draft_history.py` (new, in CI's browser roster): an edit-mode
draft, then Back raises the prompt; Cancel keeps the note and the draft and the URL names that note;
Discard shows the previous note and the draft is gone; the same two from Preview; Forward with a
draft asks and Cancel restores the URL, and Discard lands on the Forward target; no draft means Back
navigates with no prompt; a read-only note (payload without `body`) raises no prompt; an entry that
keeps the same note keeps the draft with no prompt and no re-fetch, and without a draft re-fetches
it and leaves the editor (A1); a second Back while the prompt is open only restores the URL, then
Discard lands on the first Back's target, or Cancel keeps the note and a later Back asks afresh; a
second ask while the prompt is open is refused; Back during the Replace or the Delete dialog (the
Delete one on a note with and without a draft) sends nothing, restores the URL, and the dialog still
works; a cancelled Delete never fires under a later
dialog; typing then Back inside the debounce window, then Discard, lands on the Back target (F2).
`tests/test_ui_browser_draft_replace.py` (new, in the roster) holds the Replace GET or PUT at the
route and releases it on cue: Back during a loading Replace or while its PUT is out only restores
the URL, with no navigation and no draft loss, and the Replace still asks; a failed PUT keeps the
draft; a late `openNote` that changes the note during the GET or under the open dialog gets no
dialog and no PUT; Delete and opening a note are refused during the flight; a second click is
ignored. The shared harness is `tests/ui_draft_harness.py`. Every "nothing was sent" is a count
after a fetch barrier, and every answer and Back waits for its `close` or `popstate` event, not a
sleep.

## 2. PRs

Ordered; each PR after the first starts from fresh master after the previous merges, or merges master
in if it was started earlier (never a rebase). CHANGELOG lines are the only expected conflict.

| PR | Tickets | Main files | Security audit | CHANGELOG |
|---|---|---|---|---|
| PR-E (docs) | this spec, its plan, UI-11 (UI-12 is local only) | `docs/specs/…`, `docs/plans/…` | n.a. | none |
| PR-A privacy and API | UI-01, UI-07, UI-08 | `routes_search.py`, `context.py`, `notes_service.py`, `routes_discovery.py`, `discovery.js`, gate test (`inspector.js` only in a browser test) | yes | `Changed` (UI-01), `Fixed` (UI-07, UI-08) |
| PR-B jobs | UI-03, UI-04 | `routes_jobs.py`, `ask_service.py` (comment), `jobs.js`, `ingest.js`, `ingest_view.js`, `ask.js`, `ask_view.js`, `index.html`, CSS, harness stubs | yes | `Fixed` |
| PR-C ask modes | UI-05 | new `ask_connection.py`, `cli.py`, `mcp_server.py`, `ask_service.py`, `routes_ask.py`, `ask.js`, `ask.css`, `index.html` | yes | `Added` |
| PR-D small fixes | UI-02, UI-06, UI-09, UI-10 | `cli_ui.py`, new `vault/timestamps.py`, vault and MCP writers, `api.js`, docs | yes (UI-02 confidential wording, UI-10 token path) | `Fixed` |
| PR-F draft safety | UI-13 | `main.js`, `inspector.js`, `store.js`, new browser tests and harness, `ci.yml` roster | n.a. | `Fixed` |
| PR-G test server | none (test infrastructure, §2.1) | new `tests/ui_static_server.py` and `tests/ui_boot.py`, every browser suite's and harness's `static_origin` fixture, the tabs suite's boot wait | n.a. | `Changed — internal` (added 2026-12-10) |

UI-02 sits in PR-D, not PR-A, because UI-09 also edits `cli_ui.py`, and its wording describes search
after UI-01, so it lands after PR-A.

### 2.1 PR-G: shared static test server

**Decision (2026-12-03, team lead): PR-G belongs in this program, not the deferred list.** Reason:
local browser runs unreliable under load (listen queue 5). A page boot asks for about fifty modules,
sheets and fonts at once, and every browser suite and harness built its own
`ThreadingHTTPServer(("127.0.0.1", 0), ...)` for the static UI with the stdlib's listen backlog of 5 (on Python 3.11, which CI uses).
On a loaded machine the server thread is slow to `accept()`, the kernel resets the overflow
(`net::ERR_CONNECTION_RESET`, once `ERR_SOCKET_NOT_CONNECTED`), a module never loads, `boot()` never
runs, and the test times out in setup.

**Measured (2026-12-09, master `77772b33` against PR-G merged with it at `d7e2d9b5`, a draft that still
carried the reverse-DNS bind skip dropped below; a 10-core macOS host at a 1-minute load average of 18
to 37 from unrelated work).** Five tests a reviewer found timing out at page
boot even when run alone, each run alone in its own pytest process, in four alternating master/PR-G
pairs:

| Test (run alone) | master failed | PR-G failed |
|---|---|---|
| `test_ui_browser_copy_path.py::test_a_clipboard_failure_is_reported_in_the_status` | 1/4 | 0/4 |
| `test_ui_browser_watcher.py::test_a_failed_check_keeps_the_last_answer` | 2/4 | 0/4 |
| `test_ui_browser_graph_labels.py::test_a_label_is_cut_at_the_cap_by_whole_characters[astral-native]` | 3/4 | 0/4 |
| `test_ui_browser_inspector_blocks.py::test_blocks_keep_one_order_whatever_order_their_fetches_land[related-graph-links]` | 2/4 | 0/4 |
| `test_ui_browser_reading.py::test_the_rail_shows_the_document_title_not_the_authored_link_text` | 1/4 | 0/4 |
| **Total** | **9/20** | **0/20** |

Re-measured at PR-G's head `980ae108` (without the bind skip) by the PR's reviewer: the same five tests,
two alternating pairs at a load average of 11 to 28, counting every parameter case: master failed 7 of 30
runs, PR-G 0 of 30 (the five ids collect 15 cases; two pairs make 30 runs a side).

The cause, from instrumented runs (server accept and serve times, every page request and failure, and
the page state at the timeout): every one of 10 failing master runs had at least one static request
fail 55 to 169 ms after `goto` started, before any wait (`ERR_CONNECTION_RESET` in 9, `ERR_SOCKET_NOT_CONNECTED`
in 1); every passing run had none. The page then sat with an empty tree for the whole 8 s (or 5 s)
wait: the fixed waits were not too tight, the boot was dead. Passing runs boot in well under a second.
Every request the server accepted was served in at most 11 ms, so neither the handler nor the `boot()`
fetch burst is slow once accepted.

- One helper, `tests/ui_static_server.py`: `StaticServer` (a `ThreadingHTTPServer` with
  `request_queue_size = LISTEN_BACKLOG = 128`, macOS's default `kern.ipc.somaxconn` clamp) and
  `serve_static_tree()`, which every `static_origin` fixture now uses. Same directory, handler, port 0,
  daemon thread and shutdown as the copies it replaces.
- **Dropped: skipping `HTTPServer`'s `socket.getfqdn()` on bind.** An earlier draft of PR-G overrode
  `server_bind` on a recorded 20 s reverse-DNS hang. It could not be reproduced: `server_bind` took
  0.004 to 0.016 s in all 15 instrumented master runs, failing ones included, a reviewer timed it at
  0.00 to 0.02 s in every failing run, and 50 calls of `getfqdn("127.0.0.1")` took at most 13 ms, all
  under the load above. No measurement justifies it, so the override and its test are gone.
- Regression tests, default suite, no browser: `tests/test_ui_static_server.py` queues 64 connects
  before the first `accept()` and needs all 64 established, then served. Against a plain
  `ThreadingHTTPServer` on macOS 59 of the 64 connects are reset.
- One boot wait, `tests/ui_boot.py`'s `wait_for_boot()`: the tree rail has drawn and the source filter
  has more than its placeholder, which `boot()` reaches only after `loadTree` and `loadFacets`. The
  draft harness (#149) had it inline; `tests/test_ui_browser_tabs.py` waited for `networkidle`. The tabs
  are wired synchronously when `main.js` evaluates, before the `load` event `goto()` already waits for,
  so its failure (the Ingest tab still showing `tab-notes`) was a module fetch reset by the listen
  backlog: `main.js` never ran. The wait does not make the clicks work; it turns a dead boot into a
  clear boot timeout instead of a misleading pane assertion. Both now call it;
  the stubs carry one source bucket so the filter can grow.
- Out of the move: `tests/test_ui_browser_fonts.py` serves the real app under uvicorn, and
  `tests/test_brief_delivery.py`'s `HTTPServer` is a one-request webhook sink; neither serves a page's
  static burst.
- #149's `tests/ui_draft_harness.py` (which serves `test_ui_browser_draft_history.py` and
  `test_ui_browser_draft_replace.py`) and #150's `_StaticServer` in `tests/ui_ingest_harness.py` carried
  their own copy; master was merged into PR-G's branch and both moved onto `serve_static_tree()`.
  `grep -ln "ThreadingHTTPServer\|HTTPServer(" tests/` now names only the helper, its test and
  `test_brief_delivery.py`.

## 3. Out of scope

- Changing the loopback default for confidential bodies (owner decision, item 2).
- BL-76 (the CLI's `--source manual` filter) and source kinds on search and discovery rows.
- Rewriting existing notes' timestamps; the mirror export's timestamp format.
- Any tag or release.
- Deferred (2026-12-02, PR #146 security audit): after a bypassed search sensitivity filter, which is a
  bug that logs a warning, a titles-off search still reveals one bit, null counts vs 0, for whether a
  confidential document matched; closing it needs the counts recomputed outside the bypassed
  search_fn.
- Deferred (2026-12-03, PR #150 review, UI-05): after a graph-mode follow-up is sent, the select
  stays on that mode for the next fresh question rather than returning to `hybrid`; and the job
  runner does not re-check `require_mode` (the bodies flag is fixed for the server's life, so the
  submit-time check is the only one that can differ today).
- Deferred (2026-12-03, PR #150 round 3 review, UI-05), each with its reason:
  - A UI graph job whose `load_age` raises `AgeBootstrapError` maps to job error `internal_error`,
    not `graph_unavailable`. Reaching it takes a race: `/api/ask/config` already hides the graph
    modes when AGE is unavailable, so the image would have to lose AGE between the config read and
    the job.
  - A runner-side `require_mode` re-check, as defence in depth (restating the bullet above). The
    context the runner reads is frozen (the bodies flag is fixed for the server's life), so the
    submit-time check cannot be contradicted today.
  - `unknown_field` (`parse_ask` in `routes_ask.py`, and `ingest_schemas.py`) echoes the client-sent
    key names in its JSON message. Pre-existing; it reflects the client's own input back in JSON,
    never HTML, so the risk is low. Backlog.
  - Done in PR-H (2026-12-09), no longer deferred: `brain.errors.GraphModeUnavailable` (old, never
    raised) shared its name with the new `brain.ask_connection.GraphModeUnavailable`. See the PR-H
    note below.
  - Pinning `aria-describedby="agent-mode-hint"` in a browser assertion: not deferred after all;
    round 3 added it to `test_the_select_lists_the_offered_modes_and_sends_the_chosen_one`.
- **PR-H (2026-12-09): one `GraphModeUnavailable` class.** The two classes meant the same thing,
  "this graph mode cannot run here": G2 raised the old one for an explicit `global` before global
  retrieval landed, and UI-05 raises the new one when a graph ask mode needs Apache AGE and the image
  lacks it. So the seam's class was deleted and `brain.errors.GraphModeUnavailable` is the one
  class, now raised by `brain.ask_connection`. `ask_connection` re-exports it in `__all__`, so the
  CLI, MCP and UI imports are unchanged and `cli.py` and `mcp_server.py`, both over the 800-line
  ceiling, do not grow. No wire-visible name changed: every caller maps the error to fixed text or
  job code `graph_unavailable` and never prints the class name; it is noted in the CHANGELOG's
  0.4.0 "Changed — internal" entry (added 2026-12-10). The
  name has no `Error` suffix; the naming rule (`tests/log_privacy_rules.py`) already lists it in
  `EXCEPTION_CLASS_NAMES`, so the log-privacy annotation rule still sees it, and the legacy name is
  kept because `brain.errors` and `router.py` keep it defined for wire stability (spec §17c Q6 of
  the GraphRAG design). A new guard, N1 in `tests/test_log_privacy_rules.py`, fails when two
  `src/brain` exception classes share a name.
- **Residue found 2026-12-09 by PR-H's N1 guard, done in PR-I: two `ImageTooLargeError`
  classes.** `brain.ingest.image.ImageTooLargeError` (an `ImageError`, a `ValueError`) and
  `brain.ingest.pdf_image_scan.ImageTooLargeError` (an `OcrError`) were unrelated. Both names reach
  output (`brain ingest-folder` prints `rejected <file> (ImageTooLargeError…`, and the PDF OCR skip
  logs the class name), so renaming either would have been user-visible. PR-I unified them instead
  of renaming; see the PR-I note below.
- **PR-I (2026-12-09): one `ImageTooLargeError` class.** The two definitions were compatible: both
  take one fixed, content-free message, carry no attribute of their own (no raise site passes
  `log_detail`), and mean "an image is over the decode bound, or cannot be sized". So the class is
  defined once, in `brain/ingest/image.py`, as `ImageTooLargeError(OcrError, ImageError)`;
  `pdf_image_scan.py` and `pdf.py` import it from there. Keeping both bases keeps every former `isinstance` true, and the
  catch sites were audited for the bases each side gains: the pre-scan's error is caught by name
  in `pdf.py` (`_ocr_fallback`) before it can reach any `ValueError` handler, and inside the scan
  `except ImageTooLargeError: raise` precedes the `ValueError` handler; every caller of
  `extract_image` (`cli_ingest_folder`, `cli_extract`, the attachment worker, the UI ingest service,
  `cli_ingest`) catches `ImageError`, `ValueError` or `Exception` before or alongside any `BrainError`
  handler, so no failure changes route. `OcrError` comes first in the bases so its `__init__` sets
  `log_detail` (empty, so `describe_failure` still prints the bare class name). No output changes;
  it is noted in the CHANGELOG's 0.4.0 "Changed — internal" entry (added 2026-12-10). N1's
  `SHARED_EXCEPTION_NAMES` allowlist was removed with its only
  entry: N1's self-check builds its own fixture and never needed it, so N1 now asserts that no name
  is shared. Regression test:
  `tests/test_pdf_image_scan.py::test_the_image_extractor_and_the_pdf_pre_scan_raise_one_class`.
- **PR-J (2026-12-09): test-infrastructure follow-ups.** No output changes; it is noted in
  the CHANGELOG's 0.4.0 "Changed — internal" entry (added 2026-12-10).
  - CI: the `browser` job's `timeout-minutes` goes from 20 to 35. The chromium cache already
    existed, but it holds only the binaries, so the apt `playwright install-deps` step runs on
    every job (it has at times taken 11 to 13 min); 20 was cancelled twice. `tests/test_ci_workflow.py` now pins
    the floor at 35.
  - Ctrl+P after `networkidle` (`_load_against`, `tests/test_ui_browser_api.py:305-307`): no change.
    The palette's keydown listener is added in `wirePalette()` (`palette.js:230`), which `boot()`
    calls at `main.js:244`, before its first `await` (`main.js:288`); `boot()` runs during module
    evaluation (`main.js:306`) and no module in `js/` has a top-level `await`, so the listener
    exists before `load`, which `goto()` waits for. The wait is left as it was.
    Residue, deferred:
    if `boot()` throws before `main.js:244`, Ctrl+P opens nothing, so `palette_open is False` still
    passes.
  - Calendar midnight bug: `brain.cli_ingest_calendar.calendar_today()` is now the command's one
    clock, replaced in tests like `calendar_gws_runner`. `tests/test_cli_ingest_calendar.py` fixes
    `_TODAY` at 2026-10-30 and an autouse fixture gives the command the same day, so `_WINDOW` and
    the 14-day check agree by construction. Regression tests:
    `tests/test_cli_ingest_calendar_clock.py`, which fail if the command reads the wall clock.
  - `tests/ui_draft_harness.py`: its four mypy `no-any-return` errors are fixed by annotating the
    value before it is returned, as `_url_id` already did. Type-only.
  - `tests/ui_boot.py` docstring (two nits from the PR #153 audit): the tree rail's child is its
    top-level branch list (`ul[role=group]`, `tree.js:217`, `:288-289`) or its empty hint
    (`tree.js:209`), not a `treeitem`; and "the check runs in its own task" is replaced by the
    contract alone: Playwright polls until the tree and facets have rendered, and by then `boot()`
    has completed.
- **Known residue, deferred 2026-12-02 (found by the PR #147 security audit): the jobs titles lens
  reads a result's sensitivity frozen at job time.** A document reclassified confidential within
  the retention window (one hour) keeps its title and id in `GET /api/jobs/{id}` and in the
  Recent jobs list (`GET /api/jobs`), because `lensed_result` (`routes_jobs.py`) consults only the
  `sensitivity` the job recorded. It predates UI-03, which only adds the list as a second reader of
  the same lens. The reclassification paths are `src/brain/queries.py:662`
  (`set_document_sensitivity`'s `UPDATE documents SET sensitivity`) and
  `src/brain/vault/sync.py:1492` (a vault sync rewriting `sensitivity`).
- **Deferred 2026-12-03 (PR #149 review round 2):** `openNote` has no guard against a late response.
  Two opens in flight resolve in network order, so an older one can land last and replace the note
  the user opened after it, draft included. It predates PR #149; the Replace snapshot check (ruling
  3) means it cannot make a Replace write one note's text over another.
- **Deferred 2026-12-03 (PR #149 review round 2):** the browser helper `_settle` (and the other
  4-second waits in `tests/ui_draft_harness.py`) times out at load averages of 75 and above, so a
  setup step fails; the same test passes when rerun alone.
