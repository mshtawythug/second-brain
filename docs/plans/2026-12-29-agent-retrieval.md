# Agent retrieval execution record

[Design and question matrix](../specs/2026-12-29-agent-retrieval-design.md) · [MCP execution record](2026-12-29-mcp-refresh.md)

## Work and ownership

Base revision `4aab89a3`. The combined deliverable is in `.claude/worktrees/ask-integration`. Changes remain uncommitted. The installed UI and MCP service have not been replaced. No migration is required.

| Owner | Worktree and branch | Work |
|---|---|---|
| Routing | ask-routing · fix/ask-routing | Intent recognition, capped user context and task retrieval |
| Evidence | ask-evidence · fix/ask-evidence | Event dates, visibility, identity collisions, topic matches and ordering |
| Answers | ask-answers · fix/ask-answers | Scoped passages, citation fallback and MCP history |
| Integration | ask-integration · fix/ask-integration | Shared routing, UI, MCP policy, review fixes and verification |

## Completed

- [x] Reproduce the missed routes and inspect the installed runtime separately from the development checkout.
- [x] Implement meeting selection across available modes and Quick answer. Keep explicit source visibility and mode checks.
- [x] Preserve subject and date windows for connected questions. Resolve a new quoted speaker inside the selected meeting.
- [x] Retrieve timed passages, favor configured self labels and return excerpts for missing support, anonymous action evidence or a detected refusal.
- [x] Add editable Agent examples, source links, task scope and partial results. Recheck every direct input before logging or returning an answer.
- [x] Integrate the four worktrees, inspect the diff and update Codex memory. Keep installed services unchanged.

## Verification

- [x] Read-only replay across 857 eligible transcripts. A direct date question and follow-up took 0.20–0.49 seconds, below the two-second warm target. A scoped summary took 6.4 seconds. The latter reported an uncertain same-day order and cited three points from configured owner turns.
- [x] Real CLI smoke against a disposable PostgreSQL database. A Quick date lookup found the seeded speaker and date. An open task query returned the seeded checklist item with a source link and all-owner scope.
- [x] After review, 79 isolated meeting cases and 98 database-backed Agent, MCP and CLI cases passed. Ruff, mypy over 396 files and diff whitespace checks passed.
- [x] The integrated review passed 535 focused cases and 51 browser cases, including the incomplete-task badge.
- [x] A subsequent repository check flagged `ask.py` above its 800-line limit. Direct meeting and checklist routing moved into `ask_direct.py`. The ceiling script and all 48 ceiling tests passed, followed by Ruff, mypy over 397 files and diff checks.
- [x] The full default pytest run exited successfully with 18,069 passed, 4 skipped and 1,084 deselected. Coverage reached 97.59%. The four skips covered the canonical Compose helper, two optional local golden corpus checks and live Whisper.
- [x] The full run collected tests before the final test-only deadline adjustment. All 12 HTTP bounds tests passed in each of three separate runs afterward. The Agent and search-mode browser suite passed all 67 cases.

The temporary UI preview on port 8766 is separate from the installed service on port 8765. The changes remain uncommitted and undeployed.

The replay measured a local snapshot. Timings can change with corpus size and model load. Unsupported English forms may use the general planner. Numeric date checks do not cover every natural-language time reference. Citation checks cannot establish that a paraphrase is factually correct. The browser suite uses scripted requests, while API tests use PostgreSQL. Continuing to run the installed version leaves these changes inactive.

The post-extraction suite passed 561 focused cases, including import and fallback coverage. The disposable database was removed after checking its name, server, port and zero active connections.

## Approved UI refinement

1. Add an accessible More examples menu with editable person and topic templates. Select the placeholder on insertion and leave submission to the user.
2. Place owner, deadline and comparison questions beside Follow up for eligible meeting answers. Reuse the existing follow-up path, including the chosen mode and prior turns. Exclude withheld or unsupported sources.
3. Test menu behavior, keyboard access, mobile layouts, prior-turn context and negative cases in the browser. Recheck lint, types and the diff, then update this record and Codex memory.

Implemented the disclosure and editable follow-ups. A browser regression exposed the page-level Escape handler blurring the examples toggle. The disclosure now handles Escape locally and restores focus. The static mutation test counts the new visibility toggle. All 67 Agent and search-mode browser cases passed, including mobile touch sizes, keyboard navigation, editing, manual submission, history, mode selection and restricted evidence. The 346 static and meeting tests passed, as did Ruff, mypy, the ceiling check and whitespace checks. Updated the Codex memory index and UI entry. The running preview requires only a page refresh for these static changes.

## Approved local release plan

1. Preserve a private snapshot of the 42 changed and new files. Fast-forward the integration branch from `4aab89a3` to `9a83f2fe` and verify the CLI overlap against both sets of changes.
2. Verify the worktree environment against the updated package constraints. Run Ruff, mypy, the complete default test suite on the dedicated test database, a CLI smoke test and whitespace checks.
3. Once the integrated checks pass, review the exact file list, commit the approved changes and advance local master. Reinstall from that verified revision and validate the local executable and services. Keep the previous installation available for recovery. No remote push is part of this plan.

### Release candidate verification

All 42 paths survived the fast-forward onto `9a83f2fe`. The one overlapping file, `src/brain/cli.py`, retains the upstream Typer range correction and the Agent changes. The existing integration environment satisfies the package, development and browser dependency ranges with Typer 0.29.5.

The refreshed default test run exited successfully in 35 minutes 26 seconds with 18,091 passed, 4 skipped, 1,096 deselected and 97.59% coverage. This run includes the deterministic deadline test. The dedicated local AGE test server ran pgvector 0.8.6. The newer image pin is 1.0.0, which this run did not exercise. The static and meeting selection checks passed 346 cases separately.

The worktree CLI returned the expected source IDs for a synthetic date and task query. Both fixtures were removed afterward. Ruff, mypy, whitespace and source ceiling checks passed. These checks cover the integration revision before local installation.
