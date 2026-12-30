# GS-12 — Fewer lines at rest in Global and Plain

Approved plan based on the [completion design](../specs/2026-12-29-ui-completion-design.md), [GS-09 amendment](../specs/2026-12-10-ui-owner-round-2-design.md), GS-10 tag policy and GS-04 detail plan. Research used the GS-04 candidate e31e3459. Implementation starts from the isolated GS-04 merge f642d38a. This is a rendering change for Global and Plain, both Overview and All notes. No server, retrieval, membership, ranking, authorization, force, route, List-default or storage change.

## Reader behavior

* Keep **Links** as one group. Keep Strong, Backbone (default) and All as the three scopes. Add an independent switch labelled **Extra links on focus**, initially off in each mode. Visible help when active explains “Written links stay visible. Hover, focus or select a node to show its other links.” Extra means derived links and Plain tag memberships. Keep the switch in memory per mode, including through expansion and filters. Default-off preserves the current link policy. The fourth mutually exclusive chip considered during research would either change the selected scope or need a hidden secondary scope. A separate display setting preserves all three choices and needs no fetch.
* Use the existing native switch helper and a real label inside the Links group. Tab, Space, focus ring, pressed-state chips and accessible description must work together. Keep the scope chips hidden if the existing choice is unavailable. Offer the switch for any available derived type, including graphs without shared participants, or enabled tag memberships. Retain an active switch even if the relevant edges vanish, so it can be reset. Never infer hidden document counts. Keep Show unconnected, current loading and error handling, and an accurate active filter badge.
* Test the inline fit first. At 1280–1439 px the three-chip row already uses reduced spacing. If needed move the entire Links group beside Tier and Source, retaining two deliberate desktop rows on the baseline, allowing growing source sets to wrap. Preserve tools on the first row. On smaller screens use the existing filter wrapper and phone disclosure. Allow internal wrapping without splitting the switch label or reducing targets. A fallback is a compact accessible disclosure in Links with the same switch and active indication. Avoid an extra toolbar, clipped controls, reduced canvas height on toggle and modal interaction.
* Switching display only requests a new paint and updates the scope explanation. Preserve the selected scope and its omission and cap warnings, keyboard position, hover and selection, visited state, expanded groups, query, filters, zoom, anchors and running layout. Do not rebuild projections per pointer movement. No tooltip- or cursor-distance heuristic. No bundling or new persistence. Workbench, Local, the note rail and non-canvas List retain their current policies. GS-13 owns the future List suggestion.

## Which links are drawn

* Operate on the current authorized, filtered and projected drawing. Use existing graph identifiers, never fetch extra links on interaction. At rest show wiki and embed only. Do not drop documents or isolates, change degree, move points, alter connection counts, recompute communities or treat a hidden stroke as a disconnected node. Explain a derived-only graph with zero lines at rest and keep both switch and List available.
* A current hover takes priority, then keyboard focus, then deliberate selection. Reveal only that endpoint’s incident derived and ordinary tag links in either direction. Light its incident written links too. Moving off restores the keyboard or selected node, clearing the last active state restores written-only. Continue to dim unrelated written links as appropriate. Search results alone never reveal a whole derived layer. Navigating to a single match counts as focus even with an active query. Preserve keyboard open, group expansion, tag navigation, Escape, touch selection and pointer behavior. Test simultaneous states. Never maintain a stale active ID across filtering, redraw or an outgoing fetch.
* Plain keeps tag controls (Off, Small and All), monochrome and solid lines. For a hub above 20 filtered uses, keep the stricter GS-10 exception, only deliberate focus or selection of the hub can reveal all its spokes. Incidental hover does not expand a large hub. Test 20 and 21 uses, change filters across the threshold, and keep small-tag, collapsed-hub and tag-membership counts distinct.
* In overview_model.js today a crossing pair collapses into one counted group edge. Preserve that single edge, unordered key and total count. Also tally written and derived contributions when building it, once per qualifying directed link, after filters. Keep separate oriented tag memberships, the collapsed flag and internal links absent from the crossing set. At rest a mixed crossing draws once for its written contribution, a derived-only crossing draws zero times. On active incidence a mixed crossing stays one segment, highlighted with the full underlying count. A derived-only crossing uses derived styling in Global. Do not duplicate a stroke to represent both kinds. Existing note-to-note edges retain multiplicity, direction, rules and evidence. Test mixed, reversed, repeated, within-group, one-side expanded, fully expanded, filtered and isolated cases independently.
* Distinguish source links, grouped contributions, tag memberships, visible segments, links hidden by scope, filtered links and cap exclusions. Preserve the meaning of current counts and label them as totals if necessary. During focus-only mode use the legend to explain which classes draw at rest, including ordinary and grouped links. No per-frame live-region chatter. For tests and measurements expose actual emitted alpha, width, class, constituent counts and painted segment total via the local debug snapshot. An omitted stroke has no alpha or width. Never report a grouped segment count as a document-link count.

## Synthetic count reference

An isolated read of the default seeded clique fixture on e31e3459 returned these document-link counts before projection and filters. No tag memberships are included. In the flat drawing with all eligible notes, the active switch should yield only the written column at rest for each scope. Strong has no eligible derived rule in this fixture, so add a separate same-day and shared-thread control.

| Documents | Written | Derived in Strong | Derived in Backbone | Derived in All after cap |
| ---: | ---: | ---: | ---: | ---: |
| 1,100 | 327 | 0 | 1,118 | 9,690 |
| 2,200 | 642 | 0 | 2,382 | 14,358 |

## Width, opacity and contrast

* In graph_model.js and graph_canvas.js use actual drawable segment count N after projection, tag suppression and focus policy, and canvas area A in local CSS pixels. Count each emitted segment once regardless of represented multiplicity. Compute once per drawing, no layout reads in the paint loop. For valid inputs try B = max(1, floor(1500 × A / (1440 × 810))) and f = sqrt(B / N). Keep original dimensions for absent or invalid area, and avoid division for empty drawings. At reference area B is 1,500, giving width factors 1 at 1,500 and 0.5 at 6,000 and above. Test continuity around cutoffs and smaller and larger canvases. Pixel ratio and zoom alone do not change density.
* Use width × clamp(f, 0.5, 1) for non-active strokes. Use the existing opacity rule with this area-adjusted budget where density alpha is enabled, clamped at 0.08 before dimming. Preserve Global’s written opacity and derived dashes and Plain’s solid style. Active incident links keep the undiminished accent, current emphasis and top-layer visibility. Keep all other views’ alpha, widths and lenses unchanged. Use named theme tokens and stable batch grouping. Preserve GS-04 label halos over lines.
* Compare computed and rendered colors in both themes on sparse and dense fixtures. Measure accent and focus contrast against the actual paper at full strength, target at least 3:1, and verify legible text at 4.5:1 for normal controls. Inspect thin/dashed segments, anti-aliasing, active overlays and intentional low-opacity backgrounds separately. Record contrast and visible line density before and after at 375 and 1440. Check that thinning plus opacity does not erase the only written path or bury a highlighted connection. Tune with measured evidence if needed. Never claim that faint background edges meet a text contrast threshold.

## Execution and acceptance

1. Before edits record the accepted GS-04 baseline. Start with failing tests for mixed groups, reveal precedence and width and alpha boundaries in the pure model, then keyboard, touch, scoped fetch and wrap regressions in Chromium. Use the actual GS-04 static imports, graph_links.js, graph_tab.js, graph_canvas.js, graph_debug.js, graph_view.css and overview_model.js. Extract focused helpers for file ceilings and update Node staging, CI browser selection, contracts, user guide and completion checklist. Proposed split is pure projection and paint policy, separate UI integration, and independent review.
2. Independently count every painted edge against authorized delivered rows for each scope in both modes, Overview and All notes. Verify the active incident derived count equals the available filtered degree in the flat view. In grouped views compare segment and constituent totals separately. Include sparse and dense, empty, tags-only, derived-only, mixed and capped fixtures. A 1,304-written-link synthetic control can verify the historical count without assuming any live corpus has that size. Use the canonical 2,200 fixture as primary, with the 1,100 and random 3,000 controls. Compare the same projected geometry before and after the switch, with no requests, mode changes, simulation restarts or sticky hover. Kill mutations removing the direction, group, area, tag or keyboard condition.
3. Cover 320, 375, 780, 781, 1024, 1279, 1280, 1366, 1439, 1440, 1680 and 1920 px with both themes, coarse and fine pointers, reduced motion and 1× and 2× pixel ratios. Verify group coverage ≥80% at fit, no toolbar overflow, 44 px touch targets where required, no accidental third row on the desktop baseline, no hidden focus and no legend occlusion regression. Synthetic geometry and canvas statistics only. Any screenshots require the guarded read-only isolated demo with origin and ownership verification.
4. Run paired warm measurements at least three times. Report medians and ranges for fetch, response to first paint, largest expansion, switching, high-degree hover or keyboard reveal and fully expanded pan at fit and closer zoom. Preserve grouped ready and expansion ≤500 ms, expanded pan ≥20 fps on the primary fixture. Compare the 1 s Backbone and 500 ms response budgets and disclose inherited misses separately. Confirm zero additional network requests on display changes. Report perf and visual tradeoffs rather than modifying frozen forces.
5. Work only in isolated authorized worktrees after GS-04 merged verification and plan approval. Use staged archives, disabled external integrations and the shared lock. Check lint, types, ceiling, targeted pytest and browser suites, including static icon and button states, privacy, tag, Workbench and mode regression coverage. Require exact-head code, security, completion and design verdicts plus green current PR and master checks. Preserve the shared installation hold, isolated wheel verification and no-tag rule.

## Implementation notes and preliminary checks

The switch stays inside Links on the second desktop row. On a 1280 px
screen with wide text the inline alternative needed three rows. The active
explanation and the inactive hint share a grid cell so a change between them
does not shrink the drawing. Closing Filters on a phone restores the fitted
view after a resize. Keep a reader’s manual pan and zoom on height changes.

Three paired warm Chromium trials used the same seeded 2,200-note fixture,
Global Overview, 1440 × 920 CSS pixels, reduced motion and stubbed responses.
The baseline was the accepted GS-04 implementation. Candidate timings below
precede the final correction to fit after closing Filters on a phone.
The first measurement starts at Graph tab activation. The second starts at
the end of the response. Both include two frame callbacks. Pan rates count
canvas draws during a continuous drag after Expand all.

| Measurement | Baseline median (range) | Candidate median (range) |
| --- | ---: | ---: |
| Tab to ready, ms | 166.4 (165.2–167.0) | 178.9 (167.9–180.4) |
| Stub transport, ms | 20 (18–20) | 21 (21–24) |
| Response to ready, ms | 40 (37–43) | 41 (38–44) |
| Turn on display switch, ms | — | 33.0 (32.9–33.8) |
| Keyboard reveal, ms | 32.5 (31.3–32.7) | 31.9 (31.3–32.7) |
| Expand largest, ms | 38.5 (37.7–38.6) | 37.3 (35.6–37.9) |
| Pan at fit, fps | 59.4 (59.3–59.4) | 59.3 off, 59.5 on (constant) |
| Pan at twice fit, fps | 29.7 (constant) | 29.7 off (constant), 59.2 on (59.1–59.2) |

At 375 and 1440 px, grouped Backbone went from 478 segments representing
1,539 underlying links to 11 representing 11 written links. Keyboard focus
on the largest group showed 43 segments representing 133 links. In All notes,
the 3,024 Backbone, 642 Strong and 15,000 capped All links each yielded 642
written lines at rest. The first focus yielded 661, 642 and 731 respectively.
No change to the draw policy bypasses server caps. The All drawing still
loses 18 linked notes in this fixture. The switch adds no network request.
The timing comparison measures client overhead only. Server budgets, cold
starts and the slow individual-note layout remain separate checks.

The accent against paper measured 4.84:1 in light and 7.78:1 in dark.
A centered 0.75 px active stroke on the same background measured 3.11:1 and
4.82:1 at the sampled pixel. The switch label measured 6.10:1 and 6.92:1.
Pixel coverage varies with alignment, angle and device scale. Thin inactive
strokes intentionally fade into the background. Keep List as a text alternative.
