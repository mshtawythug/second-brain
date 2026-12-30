# MCP live retrieval repairs

## Scope and safeguards

- Reproduce undated meetings, empty dedicated checklist storage and missing Codex registration. Use synthetic tests and read-only live checks. Do not mutate source records, infer dates from ingestion, or send content to external models.
- In meeting_evidence, meeting_answer, ask_direct and the meetings adapter, return useful dated candidates with an explicit incomplete warning if matching transcripts lack dates. Preserve strict recency, ambiguity, authorization and scan limits. Keep UI warnings and CLI output consistent.
- In action_lookup, todo adapters and Agent, include explicit checkboxes from eligible published notes, skip examples and code, and distinguish transcript action sections with unknown completion from confirmed open tasks. Bound scans, deduplicate, link each result, respect date, visibility and closed filters. Avoid implying personal ownership.
- Register the installed local brain-mcp command in Codex, preserving all existing settings. Verify discovery in a fresh client and test actual read calls. Keep the UI servers stopped.
- Cover dates, follow-ups, tasks, authorization, limits, missing data and negative cases with focused regression tests, PostgreSQL fixtures, stdio calls and browser/API checks. Repeat live probes, correct failures and run ruff check, mypy src/, pytest and CLI smoke. Record results, limitations, docs and Codex memory. Reinstall the verified package locally with rollback, preserving dependencies and settings. Integrate the latest graph changes from the shared branch, repeat the full verification gates and commit only the repair files before publishing.

## Implementation and verification

- The new failing tests reproduced missing dated candidates through PostgreSQL, MCP, CLI and the UI, including a real browser. The updated selector returns bounded examples only after checking participant ambiguity. Dated examples carry an explicit warning. Both the strict standalone latest-call API and named date queries still decline to choose a winner from incomplete evidence.
- Manual checkboxes and Krisp action notes share one scan. Optional transcript suggestions use a separate scan and limit. The UI preserves links to the actual note, marks unknown completion and withholds unavailable evidence.
- The integration worktree passed 480 focused meeting, MCP, CLI and UI tests. The task worktree passed 156 focused tests. The integrated UI API test verified both manual and transcript source IDs and their completion labels. CLI smoke on the dedicated test database returned both kinds with `brain todo --include-suggestions --json` and reported an unverified date when evidence was insufficient.
- Integration stdio verification used a read-only connection to the local corpus. Three cycles of ten calls each passed in 1.81–1.95 seconds per cycle, including exact-date cross-checks, meeting lists, dated candidates, follow-ups, topic filters, task and suggestion counts and source links. Checks distinguished closed items from unknown suggestions and confirmed invalid requests, date windows and recovery. No corpus content was recorded.
- A fresh Codex client discovered 54 tools after registration. Existing sessions need to reload the tool list. Both UI servers remain stopped.
- Dependency consistency, Ruff, mypy, the module ceiling check and whitespace checks passed. All 64 Agent browser tests passed, covering linked partial dates, withheld or malformed evidence, manual task links and the unknown-completion badge. Full pytest exited successfully with 18,103 passed, four skips, 1,106 deselected and 97.58% coverage. Skips covered the canonical Compose helper, two optional golden corpus checks and live Whisper.

## Local installation

Installed the integration wheel locally with all 91 dependency versions unchanged. A fresh Codex client discovered 54 tools and confirmed the `brain_todo.include_suggestions` and `brain_ask.history` parameters. Three installed cycles of ten calls passed in 1.87–2.10 seconds each, along with eight boundary and negative checks. Both UI servers remain stopped.

The local wheel was built before the graph changes were integrated. The uv tool receipt still points to the previous `daemon-src` revision, so `uv tool upgrade` could overwrite this build.

## Publication verification

The full suite with the graph changes through `8bff6919` passed 18,120 tests with four skips, 1,140 deselected and 97.59% coverage. A subsequent fast-forward to `a395c32d` changed only unrelated graph files. The repair diff was identical. All 637 targeted tests passed on the combined tree, covering the five updated graph test modules, MCP, Ask, CLI and UI behavior. CLI smoke, Ruff, mypy, whitespace and module ceiling checks also passed.
