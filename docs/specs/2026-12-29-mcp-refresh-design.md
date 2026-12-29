# MCP refresh and Agent parity

[Execution record](../plans/2026-12-29-mcp-refresh.md) · [Agent evidence](2026-12-29-agent-retrieval-design.md)

## Scope and authorization

The baseline registry had 52 tools. Two new read-only extension tools bring the total to 54, with 31 classified read-only and 23 write-capable. The default HTTP configuration offers 25 after withholding graph-derived tools. Existing names, required parameters, deadlines, mode restrictions and write authorization remain in force. The two new tools always require published normal-sensitivity sources, even on a server that can serve confidential records. Neither requires chat or embeddings.

## Client contracts

| Tool | Inputs and defaults | Outputs and limits |
|---|---|---|
| `brain_meetings` | Optional person up to 120 characters, topic up to 240, inclusive ISO days since and until, order latest or earliest, limit 1 by default | Status and up to 10 meetings with document ID, title, date, matched participant, speaker and truncated flags. Clip titles at 300 and participants at 120 characters. |
| `brain_todo` | Open tasks by default, include_closed for both states, since_days from 1 to 36,500 by ingestion time, limit 20 by default | Up to 50 items with parent document ID and title, ingested_at, state and text. Check incomplete even for empty results. |
| `brain_ask` | Required question, existing options and optional history of up to three question and answer objects, oldest first | Answer with numbered citations and fallback metadata. Check call_status for single dates and unresolved evidence. No server-side conversation state. |

The server row ceiling also applies to both new tools. Meeting selection uses the same chronological rules as the Agent. For one requested event, return uncertainty on a tie. Multi-event browsing can return same-day events without asserting their relative order. No raw transcript body is returned.

The task reader considers at most 256 notes in descending ingestion order. Skip bodies over 32 KiB and clip titles at 200 characters and item text at 500. Any skipped or clipped content, or an exhausted row or item budget with more results, sets `incomplete`. Recorded tasks have no inferred owner or due date.

`brain_ask` validates nonblank UTF-8 questions up to 2,000 characters and prior answers up to 8,000. Reject malformed shapes, extra keys, more than three prior turns and nonempty history with `no_loop` before opening a database connection. The shared prompt budget caps history at 2,000 tokens. Follow-ups resolve from earlier user questions, then retrieve current evidence. Prior answers supply no facts.

## UI and verification

The Agent uses shared functions directly and keeps its own authorization checks. Editable examples cover meetings, decisions and open tasks. Links open the cited note, and incomplete task results remain distinguishable from an empty complete search. Administrative MCP mutations remain outside the UI scope.

Compare the exact names in the configuration guide with registered tools. Exercise stdio, HTTP discovery, read-only and hidden-confidential modes, invalid arguments, response ceilings, deadlines, real PostgreSQL fixtures and browser rendering. Regression tests should also verify cross-call isolation and changed source visibility before an answer is returned.
