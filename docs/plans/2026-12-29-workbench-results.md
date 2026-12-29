# FT-02 full-scope graph scoring

The owner approved this work as part of Stage 2. Implement it after GS-01. The [scope comparison and budgets](../specs/2026-12-29-ui-completion-design.md#g1-gs-08-baseline-before-optimization) explain why Workbench needs full-scope scoring even when the canvas omits notes or links.

## Transport

A capped, unrooted All response adds `revision`, a 64-character lowercase hexadecimal digest over the deterministic, authorized graph and visibility policy. Exclude every withheld endpoint, draft and withheld evidence field from the digest. Include the ordered delivered node IDs, effective display attributes, flags and caps, and all visible edges in stable order. A change confined to excluded data cannot affect it. Never accept a digest as authorization. Every request rechecks current visibility inside the existing repeatable-read graph snapshot.

Use the existing UI API helper and security middleware. GET /api/graph/workbench is a pure read behind the normal Host, token and no-store policy, including read-only and demo. No writes, telemetry, cache or custom headers. Do not send titles, document IDs, source values or search text in request URLs. Only request results for capped All Workbench. Keep uncapped local scoring for complete payloads.

| Query parameter | Contract |
|---|---|
| revision | Required as above |
| lens | Exactly one of overview, incoming, outgoing, evidence, suspicious, missing |
| show_unconnected | Required 0 or 1 |
| selected | Optional zero-based row in original delivered nodes |
| tier | Repeatable, distinct vault and ingested |
| source | Repeatable, distinct zero-based rows in original delivered nodes, each representing a distinct nonempty source. The single sentinel missing means only null-source notes pass. |

Indices are canonical decimal ASCII 0–2999 and refer to the original normalized payload before chips, search or orphan hiding. Omission means no selection or no restriction respectively. Reject unknown arguments, invalid and repeated scalar values and duplicate filters with generic 400 invalid_workbench. Reject stale, changed policy or no-longer-capped snapshots with generic 409 stale_graph before dereferencing positions. Never echo input. Keep source selections that survive a refresh. If all selected sources disappear, use source=missing until explicit reset. Apply tiers and sources including the null-source exception, then orphan suppression unless the corpus has no links. Drop filtered selections. Search highlights do not filter. Workbench has no tag spokes.

## Response

Return the normal success envelope. Counts describe the full authorized filtered view unless explicitly scoped to the drawing.

| Field | Contract |
|---|---|
| revision, lens, selected | Echo validated revision, lens and surviving selected index or null |
| visible_nodes, visible_edges | Exact counts after filters before drawing caps |
| matches | Exact matching note count, null for an undimmed lens. Exclude the selection on Overview, Incoming and Outgoing |
| lit_nodes | Original delivered indices lit by the lens. Null means undimmed. Empty array means none on the delivered nodes |
| ranked_count | Number of eligible derived edges before the 40-row budget, null for unbudgeted lenses |
| ranked | Up to 40 derived wire edges with src_title and dst_title. Apply identical evidence gates as /api/graph. Empty when unbudgeted |
| diagnostics | Null without selection. Otherwise incoming, outgoing, derived, low (boolean), more (partners past top five), relations |
| diagnostics.relations | Up to five distinct partners with id, title, kind written or derived. Add mutual on written. Derived adds rule, weight and evidence only when allowed |

Use the client model as oracle. Rank Evidence, Suspicious and unselected Missing by selected incidence, descending weight, descending total incident counts then stable edge key. Written links and the selected Missing star have no derived budget. Written partners outrank derived, mutual before one-way then descending incident counts. Derived partners use descending strongest weight. Break partner ties with NFC Unicode scalar order then ID in both Workbench implementations. Display visible canvas intersections only. Label exact counts separately from drawing omissions and provide accessible ranked results even when absent from the drawing.

## Implementation and gates

1. Write red Python, Node and browser tests for the contract. Server ownership covers graph_payload, routes_graph, app route registration, pure scoring and query helpers and server tests. Client ownership covers graph_model, graph_tab, workbench, workbench_model, UI tests and styles. Integration owner updates docs, changelog, route inventory and ceiling table if necessary.
2. Preserve the existing unrooted read, published gates and G14 wire policy. Keep scoring bounded using a heap and per-node counters. Offload blocking reads, cancel on disconnect, enforce statement timeouts and check cancellation during computation. Coalesce rapid selection and abort stale requests. Revalidate responses before rendering and clear old state on selection, filters, graph revision, lens, permissions or navigation. Qualify loading, cancellation, failures and partial scope. Refresh once on stale revision. Avoid loops and layout changes on hover.
3. Cover malformed input, stale snapshots, no hidden changes, strict and permissive policy combinations, draft and evidence redaction, no-store, token and read-only. Verify exact results for zero matches, cap ±1, node truncation, Unicode ties, null sources, filtered selected notes and high-weight late links. Compare full oracle and capped outputs. Probe real disposable server and synthetic browser timings, response sizes, memory and cancellation. Verify staged archives under shared lock and report residual misses.


## Client delivery sequence

1. Write failing transport, lens and keyboard tests with synthetic payloads. Cover both complete and capped graphs. Include a high-ranked edge absent from the drawing and a filter change while a delayed response is pending.
2. Normalize the opaque revision and preserve delivery order for the entire request. Use the authenticated API helper and cancel obsolete requests on a lens change, filter change, selection, graph reload or navigation. Keep visible errors and the retry path independent of the graph request. Require a fresh graph after stale snapshots and stop after one automatic refresh.
3. Preserve local scoring for complete responses. On partial drawings validate the server result against the request and current graph before showing any titles or counts. Separate exact counts, the 40-edge lens budget and the canvas limits. Keep the inspector, selection and off-canvas rankings keyboard accessible. Never infer absence from a capped drawing.
4. Exercise all lenses, filters, both color themes, narrow and wide screens, keyboard-only navigation, malformed and delayed responses, cancellation and no-store behavior. Keep generated strings inert. Verify no request URLs carry titles, identifiers, source names or search terms.
5. Combine independently staged server and client changes on one verified base. Run lint, type checks, the ceiling check, synthetic timing probes and focused model, API and browser tests on the staged tree. Retain exact-head review, CI, merge and installed-service checks. Do not tag.
