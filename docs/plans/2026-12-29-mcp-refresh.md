# MCP and Agent execution record

[Design and client contracts](../specs/2026-12-29-mcp-refresh-design.md) · [Agent execution record and team](2026-12-29-agent-retrieval.md)

## Implemented

- [x] Inventory the 52 baseline tools and preserve existing names, required arguments and write permissions.
- [x] Add read-only `brain_meetings` and `brain_todo` through the extension registry. Test input validation, deadlines, bounded result sizes, confidentiality and real database selection.
- [x] Add optional stateless `brain_ask` history and test prior-answer isolation, turn limits and rejection of Quick answer with history.
- [x] Update the read-only allowlist, HTTP and stdio protocol tests, descriptions and configuration guide. Verify exact registration parity, including the previously missing stored community listing.
- [x] Share meeting and checklist selection with the Agent. Keep browser authorization separate. Recheck all direct source IDs before returning or recording opens, including uncited inputs.
- [x] Update Codex memory and the tool guide. Record 54 registered tools, 31 read-only, 25 exposed by default over HTTP and 23 write-capable.

## Verification

The first focused run identified one missing guide entry. After adding `brain_graphrag_communities`, all 519 focused cases passed. Subsequent review added tests for newly private, missing and draft sources, partial task scans, unchanged meeting scope, and anonymous commitments. The dedicated PostgreSQL tests use synthetic fixtures. CLI checks used the worktree executable and a disposable database.

- [x] An earlier integrated check passed with 535 focused cases and 51 browser cases, including the incomplete-task badge.
- [x] The full default pytest run exited successfully with 18,069 passed, 4 skipped and 1,084 deselected. Coverage reached 97.59%. The four skips covered the canonical Compose helper, two optional local golden corpus checks and live Whisper.
- [x] The full run collected tests before the final test-only deadline adjustment. All 12 HTTP bounds tests passed in each of three separate runs afterward. The Agent and search-mode browser suite passed all 67 cases.

The temporary UI preview on port 8766 is separate from the installed service on port 8765. The changes remain uncommitted and undeployed.

No credentials, deployment, schema, installed tool definitions or production records were changed. The integration worktree contains the combined changes. Existing running clients still use the installed registry.

## Deadline regression under load

Two runs under contention exhausted the test's 50 ms budget before planning began. The test now controls only the server module's clock and advances it by 200 ms when the planner runs. It keeps the actual deadline, step checks and error mapping. It requires exactly one planning call, fails on any retrieval and checks both the internal error code and deadline message. No production timeout changed.

After confirming suite exclusivity on the dedicated test database, three consecutive runs of `tests/test_mcp_http_bounds.py` passed all 12 tests each. Ruff, mypy over 397 files and the whitespace check passed.
