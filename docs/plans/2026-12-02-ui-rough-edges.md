# `brain ui` rough edges: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use team-driven-development to implement this plan task-by-task.

**Spec:** `docs/specs/2026-12-02-ui-rough-edges-design.md` (tickets UI-01..UI-13).
**Goal:** fix the ten UI rough edges from the 0.4.0 QA re-test, plus two doc follow-ups,
in five PRs, and a pre-existing draft-safety bug found in review (UI-13) in a sixth, PR-F, plus
PR-G (test infrastructure, spec §2.1).
**Release:** 0.4.0 stays on hold. Never tag or release.

## Rules for every task

- Work in a worktree under `.claude/worktrees/`, cut from `second-brain/master` after
  `.claude/scripts/assert-base.sh master` passes in the main checkout; then verify with
  `git merge-base --is-ancestor second-brain/master HEAD`.
- Every shell: `export BRAIN_PROD_DATABASE_URL=postgresql://localhost:1/none BRAIN_SKIP_CANARY=1`.
  Never connect to :55432; never touch `~/brain-vault`, `~/.brain` or `data/postgres`. Test DBs live on
  localhost:5434; drop any you create by exact name. A `brain ui` you run uses a throwaway vault and a
  test DB.
- TDD: write the regression test, run it, see it fail for the reason the ticket names, then fix.
- Checks: `ruff check`, `mypy src/`, and the targeted test files, each pytest run under
  `.claude/full-suite.lock` (a strict `mkdir` loop). No local full suite; CI runs it. Browser tests run
  with `-m browser` on the named files only.
- `docs/ceiling-table.md`: re-derive `find src/brain -name '*.py' | xargs wc -l | sort -rn | head`;
  `cli.py` and `mcp_server.py` end each PR the same size or smaller, and a touched row gets its trail
  hop (promote the trailing descriptive hop, then add one for this change).
- CHANGELOG: subsections under `## 0.4.0 - 2026-11-08` with the heading kind the spec's PR table gives.
- **Rule-14 loop, every PR:** at the head SHA, a code reviewer (`ZERO ISSUES FOUND — APPROVED @ <sha>`)
  and a separate completion auditor (every ticket implemented, matches the spec, required tests exist
  and pass, no regressions, no dead code; `AUDIT PASSED @ <sha>`), plus the security audit where the
  spec's PR table says so. Fix everything any of them finds and re-run all of them; a new commit
  invalidates every verdict. Then CI green, then report READY.
- Commits end with the session trailer; push normally; the PR body ends with the session link. No
  `--no-verify`, amend of pushed commits, force-push or rebase.
- Synthetic data only.

## PR-E: spec, plan, release-spec §9 (docs only)

- [ ] E1. Commit this plan and the spec.
- [ ] E2. UI-11: rewrite `docs/specs/2026-11-25-v0.4.0-release-completion-design.md:119` per the spec.
- [ ] E3. UI-12 is local only (`.claude/` is untracked): `.claude/scripts/assert-base.sh` created and
  proven (pass on HEAD == `second-brain/master`, fail on a missing ref, exit 2 on no args), and
  `/.claude/scripts/` added to `.git/info/exclude`. Nothing to commit.
- [ ] E4. Open the PR; rule-14 loop (code review + completion audit; no security audit for docs).

## PR-A: privacy and API correctness (UI-01, UI-07, UI-08)

- [ ] A1. UI-01 tests: in `tests/test_ui_confidential_titles_gate.py` give the corpus chunks, give the
  gate client a real search function, change the search query to `q=body`, move `/api/search` from `_PROMPTED` to
  `_KNOWN_GATED`, set the size guard to 1 and record the reversed ruling; see it fail on the search
  route. In `tests/test_ui_confidential.py` add the four-combination test and rewrite
  `test_loopback_snippet_is_not_redacted` as the titles-on case.
- [ ] A2. UI-01 fix: `routes_search.py:81` predicate; correct the `_confidential_hits` / `_redact`
  docstrings, `context.py:155-157`, `tests/test_ui_confidential.py`'s module docstring table
  (`:23`, `:33`), and the `brain ui` paragraphs in `docs/cli-reference.md` and
  `docs/configuration.md:715`.
- [ ] A3. UI-07 test then fix: `notes_service.py:156`; browser test for the inspector line.
- [ ] A4. UI-08 tests (route cases; replace `test_an_unused_tag_is_an_empty_list_not_an_error`; the gate
  helper accepts a 404 `tag_not_found` on the tag route as "hides") then the fix:
  `routes_discovery.tag_documents` 404 `tag_not_found` (standard envelope); `discovery.js` empty state; browser test.
- [ ] A5. CHANGELOG (`### Changed — brain ui search hides confidential documents unless titles are
  served`; `### Fixed —` for UI-07, UI-08).
- [ ] A6. Checks, PR, CI, rule-14 loop with the security audit.

## PR-B: jobs (UI-03, UI-04)

- [ ] B1. UI-04 test: a cancelled running job reads `state: "cancelling"` (202 and next GET), then
  `cancelled`; a queued cancel still goes straight to `cancelled`.
- [ ] B2. UI-04 fix: `snapshot_payload` derives `cancelling`; JS and CSS treat it as running
  (`grep -n '"running"\|data-state' src/brain/ui/static/js/*.js src/brain/ui/static/css/*.css`);
  `apply()` never reverts `cancelling` to `running`; harness stubs emit `cancelling`; browser tests.
- [ ] B3. UI-03 tests: rewrite the A10 listing tests (`test_ui_ask_routes.py`,
  `test_ui_ask_wire_contract.py`, `ui_ask_harness.py` `LISTED_KEYS` / `listed_job`); asks listed with
  `id: null` and null title / document id; ingest entries carry lensed `title` / `document_id` /
  `title_withheld`; one listed key set for every kind.
- [ ] B4. UI-03 fix: `list_jobs`, the A10 comments; the Recent jobs list in the Ingest tab;
  `ask.js` ingest-ahead filter; browser tests (list rows; no false "waiting for the ingest job").
- [ ] B5. Docs (`docs/cli-reference.md` jobs paragraphs) and CHANGELOG.
- [ ] B6. Checks, PR, CI, rule-14 loop with the security audit.

## PR-C: ask modes (UI-05)

- [ ] C1. `tests/test_ask_connection.py` (hybrid autocommit and no backend; graph mode bootstrapped on
  5434; AGE unavailable via `monkeypatch` raises `GraphModeUnavailable`); see it fail (module missing).
- [ ] C2. `brain/ask_connection.py` with `open_hybrid` / `open_graph`; move CLI `ask` (connect for both)
  and MCP `brain_ask` (`_mcp_conn` for hybrid, a fresh connect for graph) onto it, dropping their own
  autocommit lines; their existing tests pass unchanged; add the unavailable-message tests for both and
  the MCP "hybrid still uses `_mcp_conn`" test. `cli.py` and `mcp_server.py` shrink; update their
  ceiling-table rows.
- [ ] C3. UI tests: `parse_ask` modes and errors, the config route's `modes` / `graph_modes_reason`
  (`CONFIG_KEYS` in `ui_ask_harness.py`), the runner passing `mode` and a backend, `graph_unavailable`.
- [ ] C4. UI fix: `ASK_MODES`, `AskSpec.mode`, `parse_ask` and the `_ASK_FIELDS` comment, `ask_config`,
  the runner through `ask_connection(spec.mode, open_hybrid=ctx.connect, open_graph=ctx.connect)`; the
  pin test becomes a set equality.
- [ ] C5. Front end: the mode select; a follow-up keeps its turn's mode; browser test.
- [ ] C6. Docs and CHANGELOG.
- [ ] C7. Checks, PR, CI, rule-14 loop with the security audit.

## PR-D: small fixes (UI-02, UI-06, UI-09, UI-10)

- [ ] D1. UI-09 test through the real `brain.cli.app` (usage line, `brain ui extra` exit 2), then the
  plain-command registration; fix the fixtures in `ui_cli_support.py` and `test_cli_help_rendering.py`
  and the `ui_app` imports in `test_cli_ui.py`.
- [ ] D2. UI-02 test (the panel's bodies and titles lines on each bind, writable and read-only
  loopback), then `_panel(serve_titles: bool = False)` and the doc wording (cli-reference twice,
  README, configuration).
- [ ] D3. UI-06 tests (`tests/test_vault_timestamps.py`; the create-then-move regression; one per
  writer; update the tests that pin an old format), then `brain/vault/timestamps.py` and the writers,
  including `mcp_server.py`'s three (same size or smaller; its ceiling-table trail hop). List every
  reader of `created` / `updated` in the PR body with why it is safe.
- [ ] D4. UI-10 browser tests (no token, wrong token, 200, non-token 403), then the notice in
  `readResponse`; docs.
- [ ] D5. CHANGELOG.
- [ ] D6. Checks, PR, CI, rule-14 loop with the security audit.

## PR-F: draft safety on Back/Forward (UI-13)

- [ ] F1. `tests/test_ui_browser_draft_history.py` (new; `test_ui_browser_api.py` is near the
  ceiling): edit-mode and Preview drafts, Back raises the prompt, Cancel keeps the draft and the URL
  names the shown note, Discard navigates and drops it; Forward with Cancel; no draft and a read-only
  note raise no prompt; an entry that keeps the same note keeps the draft; a second Back while the
  prompt is open. Add it to `ci.yml`'s browser roster in byte order. See it fail on master.
- [ ] F2. Fix `onPopState` (`main.js`): ask through the exported `confirmDiscardDraft` before
  `readUrl()`; Cancel calls `syncUrl()` (a push); an entry that keeps the same note is not reopened
  while it holds a draft. List every other `note: null` dispatch and why it is safe.
- [ ] F3. Prove each guard by mutation in a scratch copy; the table goes in the PR body.
- [ ] F4. Spec UI-13 and the §2 row; CHANGELOG `### Fixed —` under 0.4.0, named as pre-existing.
- [ ] F5. Checks, PR, CI, rule-14 loop (no security audit).

## PR-G: shared static test server (spec §2.1)

- [ ] G1. `tests/test_ui_static_server.py` (default suite): 64 connects queued before the first
  `accept()` all establish and are served. See it fail against a plain `ThreadingHTTPServer`.
- [ ] G2. `tests/ui_static_server.py` (`StaticServer`, `LISTEN_BACKLOG = 128`, `serve_static_tree()`).
- [ ] G3. Move every `static_origin` fixture onto it; re-derive the set with
  `grep -ln "ThreadingHTTPServer" tests/`, which then names only the helper and its test.
- [ ] G4. After #149 and #150 merge: merge master in (never a rebase), move `ui_draft_harness.py`
  and `ui_ingest_harness.py`'s `_StaticServer` onto the helper, re-run G3's grep.
- [ ] G4a. `tests/ui_boot.py`'s `wait_for_boot()`, from the draft harness's inline wait; the tabs
  suite uses it instead of `networkidle`.
- [ ] G4b. Measure before opening: the five boot-timeout tests alone, alternating master/PR-G pairs,
  instrumented for the cause. Keep the `getfqdn` skip only if a measurement justifies it (it did not:
  dropped). The spec §2.1 claim states what was measured.
- [ ] G5. Checks: `ruff check`, `mypy src/`, the new test, the full `tests/test_ui_browser*.py` run;
  no CHANGELOG line of its own (test infrastructure only); since 2026-12-10 the 0.4.0
  "Changed — internal" entry notes it with #151–#154. PR, CI, rule-14 loop (no security audit).

## After the last merge

- [ ] Update the auto-memory files the changes touch: `cli.md` (`brain ui` panel and usage),
  `types.md` (`AskSpec.mode`, `GraphModeUnavailable`, `frontmatter_timestamp`), `search.md` if the UI
  search lens is recorded there.
