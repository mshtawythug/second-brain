# Agent retrieval and evidence

[Execution record](../plans/2026-12-29-agent-retrieval.md) · [MCP contracts](2026-12-29-mcp-refresh-design.md)

## Outcome

A question about a recorded meeting should return a supported answer, dated passages with a precise limitation, or a targeted clarification. A relevance score alone cannot establish recency. The Agent UI, CLI and MCP use the same selectors. Existing backend requirements and confidentiality controls apply before any direct answer, including Quick answer.

## Question matrix

| Example | Selection | Expected evidence |
|---|---|---|
| When did I last talk to Quill? | Most recent matching conversation | Date and matching speaker label or listed attendee |
| When was the last transcript from? | Preserve a connected subject and date window, otherwise search all eligible transcripts | Date with scope, no winner if tied |
| When was that meeting? | Reuse the previous meeting constraints | Recompute against visible records |
| What did I talk about in my last ZRX meeting? | Latest substantive topic match | Relevant timed turns, qualify uncertain self identity |
| What did Wren say? | For a follow-up, match the speaker within the selected meeting | Verbatim passages with timestamps |
| Who was there? | Observed speaker labels | Named speakers only, up to 32 |
| What did we decide? Who owns it? When is it due? | Preserve meeting scope and prioritize decision or commitment cues | Report only stated owners and dates |
| What is blocked? What changed since the previous meeting? | Prioritize blocker cues or compare two dated meetings | Distinguish current and prior claims |
| List my last 5 meetings | Date-ordered transcript list | Dates and links, qualify same-day ordering |
| What are my open tasks from the past 7 days? | Recorded checklist items by note ingestion time | All owners including unassigned items, partial results labeled |
| Find the note about the rollout. What is the retention policy? | General search | Ranked passages and source links |

## Selection and conversation

`ask_direct.direct_result` handles meeting and checklist questions before the general planner. `meeting_intent.resolve_intent` recognizes bounded English questions. The frozen `MeetingQuery` holds intent, person, topic, order, limit, inclusive start and end dates, and an optional `quote_speaker`. The last field keeps the speaker to quote separate from the participant selecting a previous meeting. An explicit subject replaces the old one. A disconnected user question breaks inheritance. Date windows include ISO days, ranges, and common UTC calendar periods. The router replays only capped user questions. Earlier answers can inform general planning but cannot establish facts. Quick answer excludes history.

`meeting_evidence.find_meetings` returns a status and frozen `Meeting` records. The status is verified, ambiguous or unverified. The internal records hold document ID, title, formatted date, body, matched participant, speaker flag and a flag for a same-day title match. The original `latest_call` interface remains available.

- Read published normal-sensitivity Krisp transcripts. The snapshot must fit 10,000 records, 4 MiB per body and 256 MiB total. Check cancellation during the scan.
- Match current speaker labels before using participant metadata. Respect stale-label guards, directory collisions and competing surnames. A short label supports a label match. It cannot prove identity across recordings.
- A topic must appear in the title or at least two timed turns. Sort by event date, normalize zoned times to UTC and disregard future events. Missing dates and unresolved ties block a single date or comparison.
- A browsing list may contain tied events with an ordering caveat. For a summary only, a unique title match on a day with uncertain order may be summarized with an explicit limitation.
- Standalone task requests read published normal-sensitivity Krisp checklist notes. Show up to ten items and disclose all-owner scope, ingestion-based windows and incomplete scans. Meeting-scoped commitments use transcript passages.

## Answer and privacy contract

`meeting_answer.answer_meetings` returns an `AskResult`. Date, list, speakers and quote requests skip chat. Synthesis uses up to eight distinct passages of at most 400 characters each, with source labels and timestamps where present. Personal summaries prefer configured owner labels and disclose uncertainty if none match. Anonymous action evidence falls back to passages. A missing citation, out-of-range reference, uncited point, detected refusal or incomplete comparison falls back to dated excerpts. These checks validate citation structure and coverage. They cannot prove semantic entailment.

The CLI, UI and MCP recheck every selected direct source for existence, normal sensitivity and published status before recording one open per cited document and returning the result. Internal source IDs include uncited inputs and stay off the wire. The UI withholds invalidated evidence from display and follow-ups. Transcript bodies never enter result metadata or interaction logs.

Other questions keep hybrid and optional graph retrieval. Reject duplicate planned queries and model-invented numeric year or date constraints, then use the original question if no usable plan remains. The guard does not recognize every written date. Unsupported phrasing can take the general search path. No schema or model change is required.

## Acceptance

Synthetic regressions cover the matrix, subject switches, fabricated history, stale labels, drafts, deleted or confidential inputs, late passages, tied dates and unsupported answers. A direct date lookup requires zero chat or embedding requests. Measure warm local latency against a two-second target. Check CLI JSON, Agent links and badges, HTTP policy and MCP discovery. Record actual runs and limitations in the execution record.

## Editable examples and meeting follow-ups

More examples offers Last conversation and Meeting recap. Each inserts a natural question and selects the person or topic placeholder. Eligible meeting turns offer Who owns it?, When is it due? and What changed? beside Follow up. The comparison expands to “What changed since the previous meeting?” The user can edit every suggestion. Choosing one never submits a job. Contextual suggestions use the existing follow-up limits and preserve the source turn’s retrieval mode.


The disclosure uses a native button with an expanded state and a labeled group. Tab reaches both options. Escape closes the group and returns focus to its trigger. On narrow screens, buttons wrap and keep a minimum touch height of 44 CSS pixels at the default text size.

Offer suggestions only when the turn has a visible question, a visible answer, direct meeting evidence and linkable citations from one transcript. Hide them for tasks, withheld or unresolved sources, unrelated answers, restored jobs without local context, multiple transcripts and while Quick answer is checked. The ordinary Follow up control stays available on eligible turns. Starting a fresh example clears the prior follow-up.
