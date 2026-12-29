# Plain graph controls and tag hubs (GS-10 and GS-11)

The [completion design](../specs/2026-12-29-ui-completion-design.md) and
[GS-09 amendment](../specs/2026-12-10-ui-owner-round-2-design.md) govern this change.

1. Start with failing model, browser and layout checks for Plain search, Tier,
   Source, filter badge, List, narrow disclosure, keyboard and touch. Cover
   tag counts 0, 1, 2, 20 and 21, repeats on one note, missing sources, filter
   changes across the cap, unconnected notes and a graph with no tags.
2. Share the Global search and chip rules. Keep Plain monochrome, visited
   styling, undashed lines, no Colour by and the current link modes. Count a
   tag once per delivered note after Tier and Source, before hiding orphans.
   Search dims without removing notes. Off shows no tags, Small shows 2–20,
   All includes singletons and hubs above 20.
3. In All, show a tag hub and its filtered count above 20. Reveal its spokes
   only on deliberate focus or selection. Keep tag membership for reachability
   and a filtered List. Keep large hubs outside simulation forces and keep
   note positions stable through chip changes. No force tuning. Separate
   document links and tag memberships in counts.
4. Exercise responsive layouts, both themes and existing modes with synthetic
   data. Compare the 2,200-note fixture and report its actual tag distribution.
   The historical 1,700 resting spoke target was corpus-specific. No private
   corpus measurement. Only the isolated read-only demo may supply captures.
5. Update the graph contract, user reference and changelog. Verify staged
   archives with Ruff, mypy, ceiling checks, focused model and Chromium tests,
   then obtain independent code, safety, design and completion reviews and
   green CI on the published revision before merge.
