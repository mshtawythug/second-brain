# UI completion design, 29 December 2026

**Status** — The owner approved the five stages in order. This document records scope and acceptance before implementation. The baseline is master `ce1ac11432ec9abd630efe9ba6a0d95e7bfa212d`. Subsequent behavior below is proposed until the corresponding evidence is recorded. Release 0.4.0 remains on hold. **No tag, publication or cleanup is authorized by this design.**

## 0. Baseline and working agreement

This supersedes the remaining-work list in the 28 December UI plan audit for sequencing purposes. The audit, the graph-scale research §6 and the follow-up ticket register are local records. The requirements needed to resume are reproduced here without private material. Use these durable references to distinguish shipped work from proposals.

- The [original reader](2026-07-25-brain-ui-design.md) and [consolidation design](2026-08-10-wiki-to-ui-consolidation-design.md) led to the Notes tree, search, reader, two save paths, rendering, navigation, drafts, watcher status, local graph and Related. Quartz was removed in R3. R4 vault changes require a separate request.
- [October roadmap](2026-10-23-roadmap-completion-design.md) delivered Ingest, Agent, search fallback, offline assets, Copy path and local fonts. [First owner round](2026-12-02-ui-rough-edges-design.md) and [second owner round](2026-12-10-ui-owner-round-2-design.md) shipped. The [round-two plan](../plans/2026-12-10-ui-owner-round-2.md) still shows IB2 and FIN1–4 unchecked. Preview, sync #225, docs #209, merge #226, installation and preview retirement were performed. Historical captures and earlier-head reviews cannot substitute for new acceptance.
- #227 restored the logo landing and Notes on accepted browser history traversal. Preserve the narrow list, no-home welcome, hidden rail preference, draft guards and one Back step after repeated Home clicks. Graph and Ingest tab clicks add no history entries.
- #228 added eligible local confidential search and receipt actions. The deployed baseline had 538 matched package files and 99 verified static assets. Master CI passed all five checks. These are historical counts, not constants to enforce on a later build.

The coordinator tracks scope, review ownership and owner decisions. Watcher owns backend behavior, GWS owns browser behavior and Gates owns this specification, graph measurement and integrated evidence. These are roles. Assign an independent reviewer to each change. Isolate writers by worktree and branch. Each stage requires a scoped plan, regression tests, implementation, review, merged SHA and verification before the next stage begins. Research and test planning may proceed early. Record any accepted exception, its decision and the remaining risk. Leave unresolved work unchecked.

## 1. Fix Agent retrieval and answer quality

**A1 — Evidence first.** A stronger lexical match can be older. The synthesis prompt in `src/brain/ask.py` receives titles, excerpts and optional graph context. None establishes the last call by itself. Reproduce with invented records only. Record candidate selection separately from the final answer. The report gives no evidence about any particular private call.

**A2 — Supported question.** Watcher implements shared hybrid ask handling, including no-loop execution, for standalone questions such as “When was my most recent call with Participant A?” Cover last and most recent, call and meeting, and an exact name or email. Require a nonempty, non-draft, visible normal Krisp transcript. Prefer exact speaker evidence. Match the complete normalized name or email. Accept a first name only when the complete first token identifies one participant. Reject a known directory collision. Only when the transcript has no parsed speaker labels may an exact listed participant support a qualified answer about the latest recorded call with that participant listed. Never present a listing as proof of speech. Titles, free mentions, invitees, a calendar event, mail and ingestion timestamps cannot verify the call. Apply visibility before identity resolution and comparison. Exclude inaccessible records without leaking their existence. Never infer identity from a substring or merge namesakes by rank.

Inspect all qualifying evidence within the supported corpus, independent of retrieval order or the top result count. Compare actual event metadata. Normalize offset-aware instants to UTC and preserve date-only precision. Refuse ambiguous timestamps without a timezone, and ignore future calls. A name collision, missing date that could change the winner, unresolved tie or incomplete evidence cannot justify a definitive latest date. Stream the eligible rows with cancellation and deadline checks. Check progress at least every 16 records. The scan limits are 10,000 eligible transcripts, 4 MiB per body and 256 MiB total. Exceeding a limit must yield uncertainty without a claim from a partial scan. For supported questions use one direct retrieval iteration, no subqueries and no model guess. Expose the deterministic path through the existing fallback indicator. A self-contained question in a follow-up takes this same direct path. Do not infer a participant from pronouns or previous turns. Quick answer remains disabled during follow-ups. No new network connector, global ranking change or automatic source refresh.

**A3 — Answer and transport.** Keep existing job states. The agreed additive field on a completed job is optional `result.call_status`. Existing citation fields and numbering remain valid. The following labels describe evidence separately from job completion.

| Evidence | Backend answer | Browser behavior owned by GWS |
|---|---|---|
| `verified` | ISO date in prose, [1] and one valid supporting citation | Show “Call found” only with a usable source. Link to the cited note. Preserve the date as given. |
| `ambiguous` | Fixed explanation without citations or identity enumeration | Show “Clarify name” and suggest a more specific name or email. |
| `unverified` | Fixed no-evidence explanation, no citation | Show “Unverified” and suggest checking the transcript or refining the question. |
| Field absent | Preserve general answers, history and mode semantics | Show “Cited” or “Uncited” according to usable evidence. Preserve fallback warnings. |
| Answer withheld | Withhold answer and protected metadata | Show “Withheld” without title, path, ID or a revealing link. Withholding takes precedence. |

Do not render a broken citation as proof. Use text rendering for model and source strings. Preserve stale poll protection, cancellation, actual error states and follow-up behavior. Keep ordinary CLI, MCP and UI answers compatible. Explicitly test whether graph modes or follow-ups bypass this narrow resolver and document their limits. No claim of exhaustive answers across unsupported providers or modes.

**A4 — Exit tests.** Use fake providers and synthetic PostgreSQL fixtures. A newer weaker transcript beats an older stronger one even beyond the search limit. Reverse ordering, add a misleading namesake and an unrelated later meeting, then remove dates or speaker evidence. Test time offsets spanning midnight, ties, hidden evidence, malformed metadata, cancellation and empty results. Check exact answer date, source identity and refusal independently. Browser tests cover each status, withheld and malformed replies, ordinary answers, follow-ups, failed jobs, a stale response, keyboard activation and narrow layouts. Relevant seams include `src/brain/ui/ask_service.py` and `tests/test_ui_browser_agent.py`.

## 2. Complete graph-scale measurement and optimization

**G0 — Shipped scope.** GS-00 (#183) and GS-00b (#200) delivered the backbone, rooted star, cap ordering, All links, hub label budget, tag controls and layout fixes. Preserve Global and Plain as equal priorities, and test Local, Workbench, List and the note rail for regressions. The [round-two design §§2.3, 2.13 and G15](2026-12-10-ui-owner-round-2-design.md) records legacy benchmarks. The table gives historical results and targets, not current measurements.

| Synthetic random graph | Historical ready | Ready target | Historical pan | Pan target |
|---|---:|---:|---:|---:|
| 1,500 nodes and 6,000 edges | 2.38 s | ≤1.0 s | 58.7 fps | ≥55 fps |
| 3,000 nodes and 15,000 edges | 4.95 s | ≤2.5 s | 29.4 fps | ≥30 fps |

Keep the software-rendered CI floor of 20 fps over two seconds on the smaller case distinct from local targets. Historical server median was 130 ms against a 500 ms target. The accepted 28 ms layout slices replaced the original 8 ms aspiration. No worker was built. Measure first and distinguish CPU layout, server fetch and render costs. A missed target requires a recorded disposition before claiming completion.

### G1. GS-08 baseline before optimization

The client script now accepts `python scripts/measure_graph_view.py --shape clique --docs 2200`. Omit both flags for the existing random sizes. Both Global and Plain start with fresh profiles, hidden unconnected notes and default filters. Each measures Backbone, then the switch to All. GS-01 also measures Strong after All. The client uses `tests/ui_graph_tab_harness.py` and mocked API responses built by the real payload code. The server probe uses the same `tests/graph_clique_fixture.py` seed and document count. Run `scripts/measure_graph_server.py --shape clique --docs 2200` **only in a disposable, migrated test database**. It truncates the fixture tables. Never seed a live database.

**Measured baseline.** Runtime `e701544a`, measurement tree `e0ac43b2` before this documentation update. Synthetic seed 7, 2,200 documents, 1,069 connected, 1,131 isolated, peak degree 285. The two large tags have 605 and 597 documents. Another 120 tags have 2–20 documents and 101 occur once. The generator formed 36,243 shared pairs, reduced to 35,670 distinct participant edges (98.2% of edges) plus 642 written links. The shape and request tests are in `tests/test_graph_clique_fixture.py` and `tests/test_measure_graph_view.py`.

| Links | Payload edges | Omitted by mode | Truncated by cap | Drawn docs / missing connected | Bytes | Server median (range) |
|---|---:|---:|---:|---:|---:|---:|
| Backbone | 3,024 | 33,288 | 0 | 1,069 / 0 | 1,050,972 | 480 ms (390–584) |
| All | 15,000 | 0 | 21,312 | 1,051 / 18 | 3,206,647 | 502 ms (478–784) |

Both modes receive 2,200 document records and draw every delivered edge with zero tag spokes. Counts compare visible document IDs with the original connected set. The 18 absent documents in All lose their incident edges at the cap. They remain in the payload. The depth-three hub probe returned 400 documents in both cases, with 1,023 edges in Backbone (615 ms median) and 4,000 in All (481 ms). The legacy server probe returned 3,000 documents and 15,000 edges in 235 ms median. The server figures cover seven requests per route, including JSON serialization.

| Client case | Ready median (range), seconds | Pan median (range), fps |
|---|---:|---:|
| Global Backbone | 3.499 (3.485–3.505) | 55.6 (55.3–57.5) |
| Global All | 3.998 (3.992–4.041) | 20.1 (19.9–20.2) |
| Plain Backbone | 3.486 (3.474–3.514) | 57.4 (55.9–59.0) |
| Plain All | 3.825 (3.814–3.863) | 29.3 (29.3–30.1) |
| Random 1,500 / 6,000 | 2.75 (2.69–2.77) | 57.1 (52.4–57.6) |
| Random 3,000 / 15,000 | 5.33 (5.29–5.35) | 23.7 (21.8–24.0) |

Each browser case ran three times at 1440×900 in headless Chromium 161 on arm64 macOS with Python 3.12.13. Pan measures canvas draws over two seconds. Ready includes client work through the 300-tick layout with a stubbed fetch. It excludes live database latency and does not establish time to first paint. The host was busy (one-minute load averages 75–80). Repeat both probes under comparable conditions for each optimization and retain the run counts and ranges.

**Open budgets.** Backbone meets the edge, connected-document and median server targets but misses the 1 s ready target. All and the Backbone hub exceed the 500 ms comparison point. Both legacy random cases miss ready targets and the larger misses the pan floor. Address reachability and disclosure in GS-01 and FT-02. Measure readiness again after GS-02 through GS-04 before reconsidering the frozen forces. These results establish the baseline only.

**Server preflight (GS-01).** Before opening the disposable database, reject random runs
with fewer than six documents, negative counts or more than n(n−1) directed or n(n−1)/2
undirected pairs. Clique runs require 2–3,000 documents and a generated R2 hub. Test rejection
with a connection trap. Keep the test-database identity guard independent of shape validation.

**FT-02 decision, 29 December.** Separate the immediate scope warning from full-scope scoring.
On the synthetic seed-7 clique, two in-process Starlette prototypes scored 36,312 authorized
edges against the uncapped JavaScript model. Across five trials the bounded Evidence top 40
took a median 26 ms and returned 7,223 bytes. Eight keyset pages of up to 5,000 edges took
152.8 ms overall (first page 14.2 ms) and 6,489,762 bytes. Additional peak allocations were
0.12 and 26.58 MiB respectively. The capped graph changed all 40 results. Both prototypes
matched the uncapped oracle, including cap ±1, filtered and selected cases and a strong last key.
These measurements exclude database and browser costs.

Use bounded server scoring for the follow-up. Apply all visibility and evidence gates before
counts, selection and ranking. Match filter, lens and tie semantics. Return exact counts and
up to 40 rows with an accessible alternative for results outside the drawing. Cancel stale work
and invalidate results on data, permission, lens, filter, selection or navigation changes.
Verify strict and permissive cases, drafts, stale snapshots, zero matches and node and edge caps.
Measure end-to-end server and browser costs before claiming a speedup.

### G2. Ordered work after the baseline

The following are research targets and decision points. Each row depends on the preceding applicable work. Reconcile the detailed spec and wire keys before changing them. Keep the access checks, deterministic tie breaks, existing URLs and keyboard alternatives. Never fetch additional protected titles merely to name a region.

| Ticket and dependency | Proposed change and acceptance |
|---|---|
| GS-09 alongside GS-01 | Amend the graph contract for link modes, counts, communities, filters, selection and keyboard behavior. Review and merge the amendment before GS-03. |
| GS-01 after GS-08 | Retain Backbone by default and All. Add Strong for written and stronger derived relationships. Replace the two-state switch with one Links control. Preserve the three-edge backbone budget per node and strongest-first cap. Target ≤4,000 default edges on the fixture, zero connected nodes lost, ready ≤1 s and graph response ≤500 ms. Test high-degree ties and rooted behavior. |
| FT-02 alongside GS-01 | `GLOBAL_EDGE_CAP` in `src/brain/ui/graph_payload.py` is 15,000. All can still truncate Workbench inputs. Show a clear scope warning and distinguish filtered, omitted and capped counts. Compare bounded server-side scoring with paged retrieval before selecting an approach. Test strongest results beyond the first page and exact cap boundaries. Never claim whole-graph coverage from partial data. |
| GS-10 and GS-11 | For Plain, collapse tag hubs above 20 uses and reveal spokes on deliberate focus or expansion. Test counts 20 and 21, keyboard access and the tag-free state. Add search, Tier and Source in Plain, preserving existing controls. Test filter combinations and wrapping. |
| GS-02 after GS-01 | Compute deterministic document communities over the authorized backbone. Skip rooted payloads. Aim for 15–40 communities, largest below 25% of connected nodes, ≤60 ms added server time and <250 ms fixture computation in CI. Measure before considering caching. |
| GS-03 after GS-02 and GS-09 | Add a labeled Overview with reversible expand and collapse in both modes. Preserve selection and a navigable List. Target ≤0.5 s after fetch to paint and ≤0.5 s to expand the largest community. Maintain ≥20 fps expanded in CI. Verify labels are understandable on demo data. |
| GS-04 after GS-03 | Use zoom-dependent detail. At fit, at least 80% of community labels remain visible without overlapping member labels. Recheck clipping at 2,200 nodes. |
| GS-12 after GS-04 | Offer written links at rest with derived and tag edges on focus, hover or selection. Include keyboard behavior. Scale widths by density and canvas area. Compare sparse and dense layouts, contrast and counted edges. |
| GS-05 and GS-06 | Add recency filters and hub-edge dimming without repositioning unaffected nodes. Test the 90-day boundary, absent timestamps and restoring filters. Reach a search match’s neighborhood in at most two keystrokes after typing and support in-place expansion. |
| GS-13 | When filtered drawn edges exceed 5,000 or nodes exceed 1,500, suggest List. Test below, equal and above each threshold. The action focuses the table caption. Keep graph as default. |
| FT-04 | In the rail, prioritize direct neighbors over two-hop hubs within the label budget. Verify depth one and two on a crowded fixture and demo, including resize, hover and keyboard. Do not change layout forces. |
| GS-07 and GS-R1 | Layout seeding is deferred pending measurements and explicit reconsideration of frozen forces. If reopened, measure fully expanded ready time against 1.5 s. WebGL remains an unscheduled contingency. |

**G3 — Exit.** Attach the baseline, per-change measurements, screenshots on demo only and written interpretation of misses. Check stable focus, visible selection, no silent data loss, contrast in both themes, reduced motion, touch and narrow layouts. The original synthetic targets are comparison points. Do not convert unmeasured claims into passing gates.

## 3. Address editing and privacy gaps

Watcher owns server and watcher invariants. GWS owns editor, receipt and status behavior. Coordinate the wire contract and test both ends. Use [consolidation §8](2026-08-10-wiki-to-ui-consolidation-design.md), [first-round follow-ups](2026-12-02-ui-rough-edges-design.md) and the [current UI reference](../cli-reference.md#brain-ui) together. Reproduce each gap on a synthetic fixture before selecting a remedy.

### P1. Current sensitivity on every retained disclosure

A job snapshot may live for an hour. `src/brain/ui/routes_jobs.py` can disclose a title or ID recorded while a document was normal after it becomes confidential. Re-read current authorized sensitivity before serializing job detail, the list, resumed history and individual receipt links. Apply the same rule to nested duplicate candidates and any retained citations that could expose a protected source. Recheck all response paths including cancellation, polling, cached browser rows and delayed replies. Use one parameterized, bounded lookup for a list. Keep original snapshots immutable. Treat absent, deleted, unclassified or failed lookups as withheld. A previously withheld result must not acquire stale metadata simply because a document became less restricted.

- Preserve #228. Eligibility requires a literal loopback IP, writable non-demo server, body access and no explicit false title setting. The default keeps ordinary title listings private. An authorized successful confidential ingest may return just its opaque navigation ID on the explicitly scoped individual receipt. It must never recover a withheld title, path, original filename or nested duplicate identity. Preserve explicit title opt-in behavior, token checks and the existing network, read-only, demo and hostname defaults.
- In Notes, **Hide confidential results** filters before ranking, counts and paging. Scope changes clear stale facets, snippets, sessions and receipt actions. Abort late responses and recheck the current selection before navigation. Both eligible switch positions suppress search telemetry, including automatic replays. Preserve same-origin tab synchronization, storage failure fallback, delayed health behavior and ordinary unscoped requests. The switch is a display preference. It leaves open notes, Agent, direct links, another browser’s preference and query terms in history outside its protection.
- Exercise a normal ingest followed by reclassification through a database change and a synthetic vault sync. Check both job endpoints with omitted, 0, 1, malformed and repeated scope values. Repeat for file, paste, inbox, expired and unknown jobs, duplicates, deleted documents, an unavailable lookup and a second tab. Test normal-to-confidential and the reverse. No hidden fields in JSON, DOM, links, logs or client storage. Keep eligible receipts usable and Recent jobs redacted. Do not promise retraction from a response already delivered.

### E1. External changes and drafts

Window focus currently refreshes watcher status. Add an independent check for the selected note on focus and on return to a visible tab (C3). Coalesce requests. Bind every response to a selection generation, including two opens of the same ID. Discard outdated successes and errors. Refresh a clean note with its outline, links and local graph while preserving position where practical. Keep dirty text and cursor untouched, display the conflict and offer explicit reload or review. Handle deletion, move, permission changes, network errors, watcher delay and a stopped watcher without exposing inaccessible content or repainting a different note. Explain when manual sync is needed. Never imply that a healthy watcher proves the displayed note is current.

Vault-authored files remain authoritative. Check the current on-disk body hash for writes and preserve unrelated frontmatter. A conflict returns 409 and retains the draft. Recheck during a concurrent edit between the hash read, frontmatter merge and write. Document any residual race with independent external writers. An update timestamp is provenance, not an edit token. Require a fresh snapshot and explicit confirmation before Replace. Test canceled navigation, same-ID traversal, a held confirmation, failed Replace, browser Back and Forward, reload warnings and dirty drafts across tabs. Conflict recovery in memory does not establish crash recovery or a side-by-side diff. Record a specific decision before adding persistent draft storage, especially for confidential notes.

### E2. Ingested mirrors and metadata

C7 requires one tested rule. Sync can import hand-edited mirror bodies while UI saves regenerate the mirror from a database row. Reproduce both directions with `tests/test_vault_sync_code_mirror.py` and `src/brain/ui/notes_service.py`. Proposed rule for review is to detect divergence before regeneration, preserve the external edit and require explicit reconciliation before overwriting it. Decide and document whether a hand edit becomes an authorized import or a protected conflict. Do not silently redefine ownership or change existing vault files in bulk. Exercise watcher import, simultaneous UI save, tag-only change, re-ingest, rename, regeneration failure and recovery. Prevent partial body, title or tag commits and silent loss of a newer body.

The current reader uses tags as filters and displays the type as text. Existing-note UI saves send body and hash. The API supports editing tags and content type. Provide explicit edit-mode controls or record an owner disposition for these parity gaps. Preserve header filtering. Test validation, unchanged metadata, permissions and concurrent edits. Moving still confirms the destination folder and Delete still requires a typed title. Verify a canceled operation leaves disk, row and draft intact. Never operate on real notes during tests.

### P2. Residual safety and reliability checks

- Suppress counts and facets that could distinguish protected records after a sensitivity filter fails. Check empty, hidden-only and mixed result sets and normal search fallback.
- Check sticky follow-up modes, mode availability before submission and again on the server, safe AGE bootstrap failure, bounded errors and unknown field names. Avoid reflecting arbitrary submitted keys. Distinguish unavailable mode, an empty answer and a failed request.
- Confirm both label and content gates on error paths. Exercise hostile text in models, markup and URLs. Preserve no-store behavior and security headers. Track missing headers on bad-host and unhandled errors as BL-51.
- Replace fragile fixed waits with observable readiness where touched. A palette test must first prove boot and a successful open before checking a negative shortcut case. A timeout is not proof of correct behavior. Test out-of-order same-note responses explicitly.
- Exit requires independent privacy review of both current policy and retained data, plus real-browser coverage for the changed user flows. File remaining risks with a named owner and severity.

## 4. Complete remaining rendering improvements

**R1 — Reader parity.** Tables, strikethrough, task lists and syntax highlighting shipped. Breadcrumbs and folder browsing shipped. Preserve them with mixed Markdown fixtures. The outline depends on headings. Retain the narrow drawer and desktop rail behavior without fabricating an outline for plain text.

**R2 — Unresolved Markdown.** The earlier Q19 recommendation narrowed scope. No formal waiver was verified for semantic footnotes, callouts or block math. Resolve each explicitly by delivery or a documented owner decision. Proposed tests cover repeated and missing footnote references, unique IDs, keyboard return links, nested or unknown callouts, multiline expressions, malformed delimiters, horizontal overflow and literal code fences. Preserve authored source in the editor. Use a safe local renderer, escaped fallback, bounded input and offline assets. No arbitrary HTML or script execution, remote requests, dynamic evaluation or unreviewed dependencies. Mermaid remains escaped code.

**R3 — Deferred reader features.** Link hover previews, a general reader mode with reading time and embedded notes remain distinct deferred proposals. Before implementation settle whether each is in scope. A preview needs the same permissions as opening a note, pointer and keyboard equivalents, cancellation and a touch fallback. Reading time needs a stated counting rule. Embeds require bounded depth and size, cycle detection, current access checks, invalidation after policy changes and safe missing-target behavior. Never reveal restricted existence via a title or preview. Do not change canonical note URLs or execute embedded content.

**Stage 4 decisions.** The [reader plan](../plans/2026-12-30-stage4-reader.md) retains mixed Markdown, navigation and editor parity under R1. R2 covers semantic footnotes with one return link per reference, five static blockquote callouts and bounded native MathML for top-level display blocks. See the [reader syntax and limits](../cli-reference.md#brain-ui). Unsupported blocks retain visible source. No inline math, diagram execution or downloaded rendering library is included. R3 remains deferred. Hover previews require an access and cancellation policy, reading time needs an agreed counting rule, and embedded notes need cycle limits and current authorization. R4 includes the drawer transition and focus fix at the desktop boundaries.

**R4 — Acceptance.** Compare rendered structure, accessible names, focus order, anchor navigation, resize and contrast in both themes. Exercise phone, tablet, desktop, long unbroken strings, repeated headings and disabled scripts or unavailable assets where relevant. Assert no external network requests, no scriptable attributes or unsafe schemes and no content loss on edit/save/reopen. Document any outstanding parity decision explicitly.

## 5. Run final release acceptance

**F1 — Choose and record one candidate.** After stages 1–4, reconcile every open row against merged changes and owner dispositions. Record the candidate master SHA, included PRs, exact version, tested package, changelog coverage and date decision. See the [release plan](../plans/2026-11-25-v0.4.0-release-completion.md) and [release checklist §§6–9](2026-11-25-v0.4.0-release-completion-design.md). Historical QA at `73936957` reported 21 of 22 scenarios and 24 of 25 findings fixed. These denominators describe different things. C02/F21 maps to BL-62, the setup rerun that encounters its own occupied database port.

**F2 — Isolated retest.** Build a wheel from the candidate archive, install into a fresh environment, compare packaged files with source, rerun isolation proofs and preflight, then exercise affected release rows with synthetic data. Reproduce BL-62 using disposable local resources. Distinguish a verified existing instance from an unrelated listener and reject unsafe reuse. Never probe a real data store to complete a scenario. Keep historical static-only checks static. Record passed, failed, blocked and intentionally skipped cases separately. Fix regressions through reviewed PRs and repeat affected checks on the new candidate. Any unresolved failure needs an explicit disposition.

**F3 — Integrated experience.** Recheck the five stages as one journey. Open an invented note, search and hide private hits, navigate by receipt, edit externally with a pending draft, resolve a conflict, follow a cross-reference, inspect graph limits, return via history and verify a dated Agent answer and refusal. Include the no-home, unlinked, absent headings, offline, read-only, demo and unauthorized variants. Collect exact measurements and reviewed demo evidence. Confirm clean installation and startup on an isolated candidate. Only an authorized merged runtime change may proceed to the normal installation refresh. Recheck all five master checks after merge.

**F4 — Decision boundary.** Summarize current risks, measured performance, unresolved scope, CI and the changelog in a release recommendation. Stop there. Version 0.4.0 still requires an explicit owner “go tag” on a chosen SHA. Tagging, package publication, publication verification and subsequent changelog comparison links belong to a separately authorized release. A green build or approval to merge code does not grant that authority.

## 6. Other work and exclusions

| Area | Disposition |
|---|---|
| BF-01, BF-02, BF-03 | #161, #167, #198 and #201 cover brief self-reference, dedup and weekly exclusions. #224 excludes generated weekly reviews from browsing and Related. Keep the eligible daily brief pin. Existing pages, stored community summaries, graph extraction and deliberately opened brief activity including tag themes remain outside those corrections. |
| FT-01, FT-03, FT-06 | #206, #216 and #222 handled safe failure messages, sync error visibility and invalid UTF-8. Preserve them. Vendor redirect hardening continued through #217. Preview isolation is an operating rule. |
| FT-05 | #218 increased CI time and #220 documented the proposal. Splitting pytest and combining coverage with one 85% floor remains separate CI work. Do not lower coverage or duplicate tests across shards. |
| Earlier roadmap | Rows 48, 49, 51 and 61 closed by decision. Rows 56–60 retain their triggers. Document embeddings need measurement, engagement needs evidence and latency approval, and reranking missed latency targets. No automatic model or retrieval rollout. |
| Older backlog | Track BL-16 small-corpus Related, BL-18/32 PDF isolation and limits, BL-19 upload idle timeouts and BL-22 model-output guard coverage in the [backlog register](../plans/2026-10-23-backlog-reconciliation.md). P2 covers BL-51 error headers. Recheck relevance when touching those areas. These remain separate unless a demonstrated regression blocks acceptance. |
| Release holds | BL-57–98 are historical entries with mixed status. Reconcile before scheduling. Dependency PRs #134, #144 and #157 were open at baseline, #71 closed. GraphRAG documentation, old database copies, skipped worktrees and machine housekeeping require separate disposition. No removal, dependency upgrade, database migration or service installation follows from this list. |

## 7. Verification, safety and evidence

These gates apply to every stage. Follow the repository rules and handoff 7 §§6–10. Preserve any stricter current owner direction.

1. Verify remote master, branch, worktree and disk before heavy work. Keep at least 25 GiB free. Never modify the bare checkout, another writer’s tree or user data. Use isolated branches, explicit commits or staged trees and fresh archive directories. Unset inherited Git directory overrides. No force push, hook bypass, history rewrite or direct master commit.
2. Every shell sets `BRAIN_PROD_DATABASE_URL=postgresql://localhost:1/none`, `BRAIN_SKIP_CANARY=1` and `BRAIN_GWS_DISABLED=1`. Keep the GWS stand-in first on PATH across subprocesses. Confirm the isolation fixture in the archive. Use the shared locked runner one run at a time. A stand-in call fails the run. Use disposable test databases ending in `_test` on port 5434, throwaway home and vault, fake providers and bounded timeouts. Never read production records, test against the live UI, reuse real settings, touch production storage, reset containers or contact personal services.
3. Only the verified demo sandbox on 55433 may supply screenshots. Verify PID, loopback port, demo marker, read-only state and temporary vault before capture. Never capture a live or non-demo UI. Use synthetic DOM assertions for writable flows. Measure 375, 1024, 1280, 1440, 1680, 1920 and 2560 px in both themes where applicable. Record intentional skips, keyboard, touch and zoom behavior.
4. For changes, establish a focused red case first. Run Ruff, mypy on source, the ceiling check, focused pytest and applicable CLI/browser tests on the exact staged archive before commit. Run documentation contracts for affected text. Local full-suite runs are prohibited by this handoff. The full suite runs in CI. Never infer success from passes at another SHA or waive an assertion failure as load noise.
5. Commit and push only with owner authority. Preserve the handoff session trailer on commits and required final line on PR bodies. Keep logs and screenshots out of tracked files. Record only sanitized evidence. Require five successful checks on the exact PR head and current master, a clean merge state and written code, security, completion and applicable design verdicts at that same head. Design requires independent measurements. Recheck after any revision. Merge only with an exact head match.
6. Verify the merge SHA, parents and tree. For approved runtime changes the service owner checks package integrity, installed asset parity and process health after refresh. Do not restart unrelated services. Confirm all five checks on the merged master. Update the Codex topic memories and index, distinguishing staged, merged and deployed states. No tagging.

## 8. Progress and resume points

Update this register with stable PR numbers, tested SHAs, review evidence, measured exceptions and the next unresolved ID. An unchecked box records work or a decision still owed. A proposal is not a shipped feature.

- [x] Baseline through #228 identified at `ce1ac114`. Historical outcomes are above.
- [x] S0 — The coordinator recorded the five-stage order and this specification for inclusion in the stage-one integration.
- [x] S1 — A1–A4 merged in #229 at `e701544a` after reviews and five passing checks on `95cef060`. The installed package, static assets and service health matched. See `tests/test_ask_latest_call.py` and `tests/test_ui_browser_agent.py`.
- [x] S2a — GS-08 merged in #230 at `29b3418e`. G1 records the paired baseline on the S1 runtime and the missed budgets.
- [x] S2b.1 — GS-01, GS-09 and the FT-02 warning and comparison shipped in #232 (`b1061842`). The 2,200-note test kept all 1,069 linked notes with 3,024 Backbone links. Readiness still took 3.483 s in Global and 3.517 s in Plain. The two integrated server medians were 534 and 510 ms. Keep both performance targets open. Include the icon legend in the GS-04 fit check.
- [x] S2b.2 — The [FT-02 scorer](../plans/2026-12-29-workbench-results.md) merged in #236 at `aff9b544` after review and five checks on `e661ec72`. Capped synthetic graphs verified off-canvas results and counts. Coordinated exception while the separate MCP-only changes are reconciled: use isolated package and static asset checks for subsequent graph work. Keep shared installation and live service verification on hold and open for final acceptance.
- [x] S2b.3 — [Plain controls and tag hubs](../plans/2026-12-29-plain-graph-controls.md) merged in #237 at `8bff6919`. The isolated package matched all 549 files. In three synthetic runs the median switch to Small took 3.741 s and drew 1,122 membership links. All took 3.925 s and drew 1,223 of 2,425 until focus. Keep layout speed open.
- [x] S2b.4 — Verify [GS-02 document communities](../plans/2026-12-29-document-communities.md) through review, CI and isolated package acceptance. The seeded fixture produced 36 groups. Strong and All missed the 60 ms incremental target. Keep dense random graphs and cold starts in subsequent measurements. #238 passed isolated package acceptance on a395c32d. The shared installation remains on hold.
- [x] S2b.5 — Verify [GS-03 Overview](../plans/2026-12-29-graph-overview.md) on the client. #239 passed isolated verification on b05bec72. The synthetic 2,200-note fixture reached a median 32.2 ms after fetch, 16.0 ms to expand and 59.5 fps with the largest group open. Global showed only 11 of 36 unobscured group labels at 375 px and 27 at 1440 px.
- [x] S2b.6 — Verify [GS-04 graph detail](../plans/2026-12-29-graph-detail.md). #240 passed isolated verification on f642d38a. The 80% floor at fit held across width and font checks on Python 3.11 and 3.12 after adding a compact label variant. Keep shared deployment and live verification open for final acceptance.
- [x] S2b.7 — Verify [GS-12 edge density](../plans/2026-12-29-graph-edge-density.md). #241 passed isolated verification on bc73218a. The focus-only display preserves camera, scope and tag limits. Dense background lines remain deliberately faint.
- [x] S2b.8 — Verify [GS-05 graph recency](../plans/2026-12-29-graph-recency-and-local-expansion.md). #242 passed isolated verification on c6d785f9. Date and hub checks passed, including two-row controls at 1280 px on the revised head.
- [x] S2b.9 — Verify [GS-06 Local navigation](../plans/2026-12-29-graph-recency-and-local-expansion.md). #243 passed isolated package checks at 0e1b0a10. Title jump, Focus target, union budgets, camera and pin stability, stale data and refusal checks passed.
- [x] S2b.10 — Verify [GS-13 List guidance and FT-04 rail labels](../plans/2026-12-30-graph-list-and-rail.md) on the merged package. #244 at `10b7b51c` passed isolated installation and shared package-only checks. All 561 source files, 112 static assets and the root page matched in isolation. The 09 UTC matched demo set increased direct names from 240 to 306 and reduced names touching other discs from 91 to 65. At 1440 px with 18 direct neighbours and depth one, names rose from 11 to 17. Five names touched other discs in both versions, text contacts rose from 6 to 7, and halo contacts fell from 12 to 9. At depth three the separate 11 UTC comparison found 10 to 15 names, five to seven affected labels, 8 to 11 text contacts and 10 to 14 halo contacts. This local increase is accepted and remains visible in the release record.
- [x] S2b — G2 and G3 complete through FT-02 (#236) and FT-04 (#244). The 2,200-note grouped test reached 30.9 ms from response to paint, 31.6 ms to expand the largest group and 59.3 fps fully expanded. The dense 3,000-note flat control still took 4.8 s. Keep GS-07 deferred, the earlier server and startup performance misses open, and live service and release checks on hold. Resume at [P1](../plans/2026-12-30-current-job-disclosures.md).
- [x] S3.1 — [P1 retained job access](../plans/2026-12-30-current-job-disclosures.md) shipped in #245 at `94efe88f`. All five checks passed before and after merge. Isolated installation matched 564 package files, 113 static assets and the root page. Shared deployment remains on hold. Access checks cannot retract delivered content or detect every change reversed between observations.
- [x] S3.2 — [E1 external changes and drafts](../plans/2026-12-30-external-changes-and-drafts.md) shipped in #246 at `299ac009`. All five checks passed before and after merge. Isolated verification matched 567 package files, 115 static assets and the root page. The package-only refresh passed. No service restart or live migration was performed.
- [x] S3.3 — [E2a managed mirrors](../plans/2026-12-30-ingested-mirrors-and-metadata.md) shipped in #247 at `9912d0e4` after independent migration review. All five checks passed before and after merge. Isolated verification matched 573 package files, 116 static assets and the root page. Live installation and migration 033 stay on hold pending coordinated approval.
- [x] S3.4 — [E2b note metadata](../plans/2026-12-30-e2b-note-metadata.md) merged in #248 at `92cf7645`. The isolated package matched all 576 files, 118 static assets and the root page. Live adoption remains on hold pending a coordinated migration 033 upgrade.
- [x] S3 — [P2 safety and reliability](../plans/2026-12-30-ui-residual-safety.md) merged in #249 at `a8e98acf`. Five required checks passed before and after merge. The isolated package matched 576 files, 118 static assets and the root page. Live adoption and migration 033 remain on hold.
- [x] S4 — [Reader parity and drawer behavior](../plans/2026-12-30-stage4-reader.md) shipped in #250 at `8459829d`. R1, R2 and R4 passed independent review. R3 remains deferred as described above. Five required checks passed before and after merge. The isolated wheel matched 578 package files, 118 static assets and the root page.
- [ ] F21 — Review [BL-62 setup recognition](../plans/2026-12-30-setup-reuse.md) before selecting the F1 candidate. Static and simulated checks only. The historical live-installation result remains unverified. No adoption or migration approval is implied.
- [ ] S5 — Coordinator and independent QA complete F1–F4. Record a recommendation only. The release hold remains.

On resume, check the actual master and installed revision first. Compare the last evidenced row with current code and tests. Reconcile missing evidence before starting the next dependency. Do not infer completion from a branch name, old checkbox or successful synthetic demonstration alone.
