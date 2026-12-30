# GS-02 document communities

Stage 2 follows GS-10/11 (#237), verified in an isolated package at `8bff6919`. The approved GS-09 amendment to the round-two design (§2.3) controls when older research differs. The UI completion design G2 sets the measurements. The FT-02 scorer and its revision must keep their existing behavior.

## Boundaries

- Compute document groups for unrooted Graph payloads. Keep the same node and edge order, caps and root exception. Omit both new fields on rooted views. Never compute communities for the Workbench score response. No new route, parameter, SQL, migration, write, model call, GraphRAG access, build, cache, dependency or client layout change.
- Work in a dedicated branch from verified master after the earlier work ships. Recheck the new Plain filters and graph contracts first. Add a pure src/brain/ui/graph_communities.py module and call it from graph_payload.py after gating and cap selection. Keep routes_graph.py as the access boundary. Extend test_ui_routes_graph.py import checks, graph payload and route tests, a dedicated test_ui_graph_communities.py, and the synthetic measurement script if needed. Keep the community helper under 200 lines when practical.
- Use the original authorized, deduplicated Backbone restricted to the IDs actually delivered. Use the same Backbone tie rules in every link mode. Reuse already computed Backbone where possible. Benchmark a bounded heap against the existing per-node sort. Require equivalent selection, including root stars, ties and protected counts. A Strong or All view may draw different links. Its grouping must agree for identical authorized inputs and delivered IDs. Only the delivered mode links contribute to the reported counts. Never present the group itself as proof of a direct link.
- Do not permit hidden endpoints to participate in ranking, degree, weights, membership, hub selection, group IDs or counts. Use only the evidence the current caller can see. The wire-level shared count is zero if absent, invalid or withheld. Changing only withheld data cannot alter the result.

## Algorithm and response

1. Map sorted document IDs to stable integers. Collapse directions into an undirected weighted pair by summing canonical contributions in sorted order. Each distinct wiki or embed direction counts 1. A derived link contributes its rule weight. For shared participants multiply the weight by min(visible shared count, 5) / 5. An unavailable or nonpositive weight contributes zero. Ignore self-loops. Distinct neighbors determine hub degree.
2. Run NetworkX Louvain with seed 1 and resolution 1 only on the positive-weight subgraph. Add vertices and pairs in sorted order. An endpoint with structural Backbone neighbors but only zero-weight incident links forms a deterministic singleton. A document with no structural Backbone neighbors has null membership. Never invoke Louvain on an empty or zero-weight graph.
3. Order groups by descending size then smallest member ID. Assign consecutive integer IDs starting at zero. Include community on each delivered node and a communities list ordered by ID. Entries contain id, size, hub_ids (top two by distinct Backbone degree descending, then ascending ID) and edge_counts. Expose only IDs already delivered. No generated label, title, evidence, sensitivity, membership list or raw source data in the summary.
4. For each canonical shipped link whose endpoints belong to distinct non-null communities A and B, increment A to B once and B to A once. Keep separate directions, wiki and embed variants and different derived rules when the graph ships them separately. A duplicate canonical tuple is already one link. Skip within-group links and null membership. Sort nonzero {to, n} entries by destination. Summing all counts counts each crossing twice. These are pre-filter totals for the shipped drawing.
5. GS-03 must recompute visible members, representative hubs, group sizes and crossing counts from the current filtered drawing. Never reuse an unfiltered total or hidden hub title as a filtered label. Suppress empty groups. Preserve isolated notes when Show unconnected allows them, and keep tag spokes outside document community membership. Reuse the same grouping in Global and Plain. No GS-03 implementation here.

## Verification and handoff

- Begin with failing regressions for the wire shape, two synthetic cliques and a bridge, repeated and reciprocal links, tie and order invariance, empty and all-zero graphs, isolates, forced node and edge caps and identical memberships across modes. Run across hash seeds and shuffled insertion orders. Assert hub and summary counts, no hidden IDs and exact rooted and Workbench score parity.
- Exercise strict titles, authorized titles with withheld bodies, permissive visibility and drafts on real disposable test Postgres. Mutate only withheld evidence and hidden neighbors and compare the full visible response. Prove guard tests fail on private mutations. Include import guard anti-vacuity, no GraphRAG or writer dependencies, and no extra API requests. Check the GS-10/11 changes for interactions.
- Use the seed-7 2,200-document fixture and authorized read-only demo for distribution checks. Aim for 15–40 groups and largest below 25% of connected nodes. Separate module timing from endpoint delta for each mode, especially capped All, against a matching baseline. Target below 250 ms in the fixture check and at most 60 ms extra endpoint time. Measure cold and warm cost, count and size distribution, payload bytes and response medians. If above 100 ms, investigate before any caching proposal. Do not introduce caching without separate review. Retain random controls and the paired Global and Plain measurements. Report misses explicitly.
- Use the staged archive test gate, shared lock, GWS stand-in, production guard and disk check. Use synthetic data only with isolated test database names ending in _test on port 5434. No production access. If needed, capture only guarded read-only demo on 55433. Require Ruff, mypy, ceiling, focused tests, no personal data, exact commit and PR trailers, independent verdicts, master and PR checks, clean merge, isolated package verification and post-merge CI. Shared deployment and memory updates remain on hold. No release tag.

## Synthetic measurements

The pre-change runtime is #237 at `8bff6919`. Both archives used Python 3.12.13, NetworkX 3.7, the same machine, separate disposable migrated databases and the real Starlette route. Each unrooted clique case used one first request followed by seven timed requests including JSON serialization. The root and random controls used seven requests each. The fixture uses seed 7 and 2,200 documents. The dense random control uses 3,000 documents, 15,000 written links and 1,500 derived links.

| Request | Previous median (range), ms | New median (range), ms | Change, ms | Previous → new bytes |
|---|---:|---:|---:|---:|
| Backbone | 338 (330–349) | 356 (346–396) | +18 | 1,050,972 → 1,105,384 |
| Strong | 262 (255–282) | 352 (346–363) | +90 | 622,210 → 661,973 |
| All | 395 (362–415) | 463 (450–494) | +68 | 3,206,725 → 3,266,319 |
| Rooted depth three | 346 (342–360) | 320 (314–322) | −26 | 275,277 → 275,277 |
| Random Backbone | 154 (151–179) | 557 (529–569) | +403 | 2,187,849 → 2,234,982 |

The first Backbone request took 459 ms versus 347 ms before the change. It includes loading the grouping module. Only Backbone met the incremental 60 ms target on the clique. Strong and All also need a separate Backbone selection. A bounded top-three heap preserves the original rank including edge-key ties. The random control yielded 14 groups and a largest group of 440. Its denser partition remains above the 500 ms server budget.

The 1,069 connected documents on the clique yielded 36 groups of 13–45 members, largest 4.21%. Hash seeds 1, 23 and 539 with shuffled inputs gave identical assignments, hubs and per-mode counts. Warm grouping alone took 43.4–44.4 ms across the three medians of nine samples, range 42.9–58.9 ms. The CI test checks a 250 ms median CPU budget for grouping. Count each crossing once for this table by halving the sum of the symmetric counts.

| Mode | Delivered links | Crossings | Distinct group pairs |
|---|---:|---:|---:|
| Backbone | 3,024 | 1,539 | 478 |
| Strong | 642 | 11 | 11 |
| All | 15,000 | 13,465 | 616 |

### Follow-up for dense graphs

This change retains no graph or response cache. Investigate a separate bounded, per-server in-memory cache for repeated requests only if a reviewed benchmark justifies it. A candidate could store a single anonymous partition of integer vertex positions, with a hard memory limit and no document IDs, titles, source names or evidence. The server would still authorize every request, reconstruct the visible weighted pairs and check the exact canonical input, membership order, algorithm version and visibility scope before reuse. Invalidate on corpus or policy change. Never share between security contexts. Recompute shipped counts every time. Reject the proposal if timing reveals hidden activity, memory grows without bound, invalidation is incomplete or the measured gains are small. Recheck latency on cold reads separately.
