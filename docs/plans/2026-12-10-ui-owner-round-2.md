# `brain ui` owner round 2: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use team-driven-development to implement this plan task-by-task.

**Spec:** `docs/specs/2026-12-10-ui-owner-round-2-design.md` (tickets U2-01 … U2-33, the graph in §2,
the quality gates in §0.3, PRs in §3).
**Goal:** the owner's identity back (logo, wordmark, favicon); a three-column-plus-rail layout like the
old site's; a graph at full parity with v0.3.0; and every display defect from the owner's review fixed.
Twelve PRs (K to V) after one PR-free audit step: docs, three sequential foundation PRs, six
parallel feature PRs, then two sequential graph follow-ons.
**Release:** 0.4.0 stays on hold. Never tag or release.

## Rules for every task

- Work in a worktree under `.claude/worktrees/`, cut from `second-brain/master` after
  `.claude/scripts/assert-base.sh master` passes in the main checkout; then verify with
  `git merge-base --is-ancestor second-brain/master HEAD`. Never touch the main checkout's modified
  files, another session's worktrees, or `daemon-src`.
- Every shell: `export BRAIN_PROD_DATABASE_URL=postgresql://localhost:1/none BRAIN_SKIP_CANARY=1`.
  Never connect to :55432; never touch `~/brain-vault`, `~/.brain` or `data/postgres`. Test DBs live on
  localhost:5434; drop any you create by exact name. A `brain ui` you run for screenshots uses the
  `brain demo` sandbox (55433) and a throwaway vault. The old Quartz site (:8099) holds real data:
  behaviour reference only, never captured or quoted.
- TDD: write the test, run it, see it fail for the reason the task names, then implement.
- Checks: `ruff check`, `mypy src/`, and the targeted test files, each pytest run under
  `.claude/full-suite.lock` (a strict `mkdir` loop). No local full suite; CI runs it. Browser tests run
  with `-m browser` on the named files only. Kill any process you start by PID.
- The 800-line ceiling binds every new file, JS and CSS included. `ui/render.py` is at 799: extract,
  never grow. `vault/graph.py` is over: growth needs the written reason in both places and a
  `docs/ceiling-table.md` trail hop.
- Rosters: until PR-N, a new `.js` goes in `JS_ORDER` or `JS_OPT_OUT` (with a reason) and a new
  stylesheet in `CSS_ORDER` and the `<link>` list together; from PR-N on the roster is discovered (spec
  §3). Every new static directory gets its own `package-data` glob and `scripts/check_wheel_static.py`
  runs on a built wheel.
- Wave PRs (O, P, Q, R, S, V) edit only the source and test files spec §3 assigns them, plus new test
  files; anything else stops the task and goes to the coordinator.
- CHANGELOG: subsections under `## 0.4.0 - 2026-11-08` with the heading kind spec §3 gives.
- Synthetic data only, everywhere: tests, stubs, screenshots, PR bodies, commit messages.
- Every UI PR meets the five quality gates (spec §0.3) and collects four verdicts at its head SHA: code
  review APPROVED, completion audit AUDIT PASSED, security audit (where §3 says), and DESIGN APPROVED
  from an opus design reviewer (skills `design-review`, `ui-ux-pro-max`) over the gate-2 screenshots.
  Any new commit invalidates all of them.
- Screenshots go to `~/workspace/brain-qa/shots/<pr>/<sha>/` (outside every repository), never into the
  repo, never published anywhere.
- No agent publishes to claude.ai. Every dispatched agent runs on opus, in the foreground.

## Task 0 — U2-15 audit (done 2026-12-10)

- [x] 0.1 Capture script `~/workspace/brain-qa/u2-15/ui_screens.py` (committed later in PR-M as
      `scripts/ui_screens.py`).
- [x] 0.2 `brain demo` (55433) + a 65-note synthetic vault under `~/workspace/brain-qa/u2-15/vault`;
      `brain ui` on 8790, killed by PID afterwards.
- [x] 0.3 348 screenshots, 6 widths × 2 themes × 29 surfaces, in
      `~/workspace/brain-qa/shots/u2-15-baseline/`, plus `metrics.json`.
- [x] 0.4 Opus design review (`design-review`): 19 new findings → spec U2-19 … U2-33, with extra detail
      folded into U2-03, U2-10, U2-16, U2-30 and gate 3.

## PR-K — spec and plan (`docs/ui-owner-round-2`)

- [ ] K1 This spec and plan, with task 0's U2-19+ tickets; bidi/control-character scan; PII review.
- [ ] K2 Rule-14 loop on docs (review + audit) until clean; open the PR when the coordinator says.

## PR-L — vendored static (`feat/vendor-static`)

- [ ] L1 `tests/test_ui_vendor.py` (hashes vs SOURCE.txt, rewrite reversal, licences, import
      containment, node determinism) — fails.
- [ ] L2 `scripts/vendor_static.py` (pinned table, sha512 integrity, `.mjs` → `.js`, the three-specifier
      rewrite, Lucide subset → `lucide-icons.js`, SOURCE.txt); run it; commit the outputs.
- [ ] L3 `package-data` globs for `static/vendor/*.js`, `*.txt`; wheel check.
- [ ] L4 `JS_OPT_OUT` entries; offline-URL scan passes (comment-only URLs).
- [ ] L5 Browser: no `/static/vendor/` request at boot (nothing imports it yet).
- [ ] L6 Security audit + rule-14 loop (no UI change, so no design verdict).

## PR-M — foundations (`feat/ui-foundations`)

- [ ] M1 Tests first: every shipped image referenced; `/favicon.ico` route; icon links; one visible logo
      per theme; accessible name "Second Brain"; no overflow at 320 (fail).
- [ ] M2 U2-01: brand link with the PNG pair and wordmark (`index.html:73`), theme-swap CSS on three
      scopes, `<title>`, the three `<link>`s, the `/favicon.ico` route in `app.py`.
- [ ] M3 Semantic tokens in all three theme scopes (`--tier-*`, `--graph-*`, `--source-1..8`) + the
      contrast browser test (3:1 / 4.5:1, both themes).
- [ ] M4 `js/icons.js` + `SOURCE_ICONS`; replace every chrome glyph listed in gate 3 and both
      source-emoji tables; static glyph guard (with a guard-the-guard sample).
- [ ] M5 `js/picker.js` (APG combobox + listbox; `upgradeSelect`; generic sections, filter input,
      counts, a collapsed "Show N more" group, a footer slot) with node + browser tests; all five
      `<select>`s get `data-upgrade="picker"` and are upgraded at boot.
- [ ] M5b CSS-drawn controls: checkboxes used as settings get `role="switch"` (`index.html:269,331`,
      `tree.js:413-431`, `thread.js:121-126`) and a token switch; radios become a segmented control /
      radio cards; task-list boxes styled.
- [ ] M6 No-native-control guard (static + browser, spec gate 3; bare and `window.` `prompt(`/`confirm(`/
      `alert(`); the date inputs and Move are allowed only by `// u2-native-ok: U2-NN` markers on their
      own source lines.
- [ ] M6b U2-20 theme toggle (effective theme, icon, label); U2-23 `--rule-strong` and
      `--flag-draft-ink` applied; U2-29 hover/focus/active for every button family + the search focus
      ring; U2-32 reduced-motion fixes + the transition guard.
- [ ] M7 `static/display_name.js` (`displayTitle`) and `js/dates.js` (`formatDay`), node-tested; the
      tree's private formatter replaced.
- [ ] M8 U2-04: `_discovery_row` date-only; rows render `<time>` via `formatDay`; browser: no time or
      offset text anywhere.
- [ ] M9 U2-17: remove `results.js:109`, `discovery.js:115`; truncation-only `title`; static guard on
      id-valued titles; update `tests/test_ui_browser.py:962`.
- [ ] M10 Server shared pieces: core `brain/generated_pages.py` (parenthesised fragment on
      `d.vault_path`, `%%` doubling) used by `_DISCOVERABLE` (related candidates adopt it in PR-O);
      `brain/snippet_text.py` `plain_snippet` + `tests/test_snippet_text.py` (95%); the newest-brief read
      (literal `d.draft = FALSE`, two frozen variants; tests skip a newer draft and a newer confidential
      brief); `content_type` on discovery rows; `vault_path` on `BacklinkRow` (+ `vault/graph.py`
      growth record and ceiling trail hop); `doc_date` on `fetch_document`'s row; F6 audit rows; fix the
      `brief.py:340-342` docstring.
- [ ] M11 Spacing `px` guard over new CSS.
- [ ] M12 Commit `scripts/ui_screens.py`; capture gate-2 screenshots; CHANGELOG "Fixed".
- [ ] M13 Security audit + four-verdict loop.

## PR-N — layout shell (`feat/ui-layout-shell`): U2-12 shell, U2-06, U2-19, U2-21, U2-22, U2-27

- [ ] N1 Browser tests (`test_ui_browser_layout.py`): column counts/positions at the eight widths;
      rail-above-the-fold at 1440/1920/2560; overflow at all widths, all tabs, both themes (fail).
- [ ] N2 Split `components.css` into `tree.css`, `ledger.css`, `note.css` (pure move; `CSS_ORDER` and
      `<link>`s together; screenshots before/after identical in layout).
- [ ] N3 Grid areas and breakpoints (1600 / 1280 / 780); `--measure` 60ch; note column `minmax(0,1fr)`
      and centred; overflow-wrap on title/body/frontmatter/cards; `.result` minmax.
- [ ] N4 `<aside class="note-aside">`; `placeInspectorBlock` host = aside; split `marginalia.js` into the
      TOC block and a new `js/backlinks.js` (today both live in one `aside.marginalia`,
      `marginalia.js:120-126,150-152`), behaviour unchanged; `INSPECTOR_BLOCKS` = Graph view, TOC,
      Related, Linked from; update the host-append count in `check_resize_is_not_inert` with the reason.
- [ ] N5 Rail cards: shared `.rail-card` and heading style (U2-06); sticky rail with its own scroll.
- [ ] N6 Rail toggle button beside the theme toggle + `⌘\` / `Ctrl+\`; `brain-ui-aside` persistence;
      `aria-pressed`; drawer below 1280 with focus return; ⌘B hides the tree at every width
      (`brain-ui-tree`). Shortcut-clash static test.
- [ ] N7 `breaks: True` in `build_renderer` (render test); thread-filter moved into `.note-head`.
- [ ] N8 Seams (spec §3): `#filter-row` container in `index.html`; `js/filters.js` and `js/landing.js`
      extracted from `main.js` (behaviour unchanged, tests prove it); `store.js` `folder` param,
      `corpusRevision()` with `bumpCorpusRevision()` wired at note create/delete/move (`inspector.js`) and
      terminal ingest jobs (`jobs.js`), `syncUrl({replace: true})`, `requestUi`/`onUiRequest`.
- [ ] N8a The filter row rendered by `js/filters.js` into `#filter-row` (markup moved out of
      `index.html`, behaviour unchanged).
- [ ] N8c U2-19 drawers (inert when closed, Escape, `aria-expanded`, scrim, close on pick, full width
      ≤780, toggles hidden off their tab); U2-21 `data-view="list"` at boot + back label by origin;
      U2-22 the coarse-width block for shared chrome; U2-27 new-note dialog.
- [ ] N8b Discovered roster: modules under `static/js/` rostered by location; `.js` directly under
      `static/` and everything under `static/vendor/` opted out by location with written reasons;
      `CSS_ORDER` parsed from `index.html` `<link>` order and checked against `css/` minus `CSS_OPT_OUT`;
      prove each check can fail (an unlisted file, a missing link).
- [ ] N9 Update `test_ui_browser_inspector_blocks.py`, `test_ui_browser_reading.py` to the rail.
- [ ] N10 Screenshots; CHANGELOG "Changed"; four-verdict loop.

## PR-O — rail content (`feat/ui-rail-content`): U2-13, U2-05, U2-03

- [ ] O1 TOC card (U2-13): disclosure, single rail line, monotone indentation, fit-content highlight,
      current-section observer, focus to heading; breadcrumbs out of the outline. Port the reading
      suite's TOC cases.
- [ ] O2 Related candidates exclude generated pages (`brain/generated_pages.py`) in SQL (MCP and CLI
      Related change with it, deliberately); candidate-SQL tests (strict and permissive); `brain connect`
      is out of scope (spec §4).
- [ ] O3 `compute_related` keeps its 240-char slice and adds `snippet_truncated`; `routes_related` applies
      `plain_snippet` and shows "…" when either cut; update `test_ui_routes_related.py:295`,
      `test_related_compute.py:215`; MCP test unchanged except the additive field.
- [ ] O4 Compact related rows (icon, display title, 2-line clamp, 32vh list, 10 rows).
- [ ] O5 U2-03: `_backlink_payload` dedupes by document id and passes `vault_path` (added in PR-M);
      counts consistent; folder suffix on title collisions; drafts keep their badge; backlinks rows
      styled like Related rows; route + browser tests.
- [ ] O6 Screenshots; CHANGELOG "Fixed"; security audit + four-verdict loop.

## PR-P — middle column (`feat/ui-middle-column`): U2-16, U2-08, U2-09, U2-14, U2-18, U2-24, U2-31

- [ ] P1 Tag picker configuration through `picker.js`'s API (filter input, counts, facets refill,
      one-offs); `picker.js` itself is not edited.
- [ ] P2 `js/date_range.js` (presets, typed From/To, APG date-grid dialog), node + browser tests.
- [ ] P3 Filter row (`filters.js`): Source / Type / Tag pickers + Date; active-filter chips; one row at
      ≥21rem; URL params round-trip; delete the date-input entries from the PR-M allowlist.
- [ ] P4 Tag picker refills from search facets; fix the `routes_meta.py:127-130` docstring; one-off
      toggle and the `brain tags suggest-merges` hint (U2-18).
- [ ] P5 Recent rows (U2-14): type icons, display titles, `formatDay`; the pinned newest-brief row and
      "All briefs".
- [ ] P6 `js/folder_view.js`: the ledger folder view driven by `state.folder` (gated tree data, drafts
      badged, "No notes in this folder" when empty); answer `onUiRequest("tag-picker")`.
- [ ] P7 Top tags (15, two weights, counts) + "All tags…"; caption removed.
- [ ] P8 Designed states (skeleton, empty, no results with chips + Clear, error + Retry);
      `scroll-padding-top` from `--search-head-h`; `.disc-row` separator selector fix.
- [ ] P9 Search ledger snippets through `plain_snippet` (closes Q16).
- [ ] P9b U2-24: `routes_search` ships a `fallback` code instead of the notice text; plain copy, no timings;
      `plain_snippet` replaces `snippet` in place before `_redact` (test: confidential hit under
      titles-shown/bodies-withheld keeps an empty snippet). U2-31 tag view heading.
- [ ] P10 Screenshots; CHANGELOG "Changed"; four-verdict loop.

## PR-Q — tree (`feat/ui-tree`): U2-10

- [ ] Q1 Browser tests: one-line rows, truncation-only `title`, no rail overflow, focus ring inside, the
      open note revealed inside a collapsed folder, a followed folder link revealed (fail). (Collapsed
      default and count badges already exist; keep their tests green.)
- [ ] Q2 `displayTitle` labels, ellipsis, inset focus ring, `overflow-x: hidden`, reveal of the open note
      and of `state.folder`, leading `_` dropped from folder names.
- [ ] Q3 Reveal the open note (expand ancestors, scroll into view, roving tab stop); `_` folder names
      shown without the underscore.
- [ ] Q4 Screenshots; CHANGELOG "Fixed"; four-verdict loop.

## PR-R — note page (`feat/ui-note-page`): U2-07, U2-11, U2-26, U2-28

- [ ] R1 Move the existing link code (`classify_link_kind`, `_render_link_open`) from `render.py` into
      `ui/render_links.py` (frees room; `render.py` is at 799); add folder / tag-index / tag kinds with
      percent-encoded, HTML-escaped hrefs, only for scheme-less, non-`//` targets that passed
      `_scheme_is_allowed`; folders never resolved server-side. Tests: `"`, `<`, `&`, `#`, `?`, `%`, `..`,
      `javascript:` in folder and tag targets; extend `test_ui_render_link_kinds.py`.
- [ ] R2 `ui/render_cards.py` (home note, or a **vault-tier** note with `cssclasses: cards`; decided in
      `notes_service.py` and passed as `cards: bool`; the value never written into markup; link vs
      static cards; Token-built; emoji by `unicodedata` category, no new dependency) with
      `test_ui_render_cards.py` (scopes, ingested note cannot opt in, lead kinds, ZWJ emoji, XSS strings).
- [ ] R3 `js/links.js` delegated click handler: same-origin, same-path URLs only; `id` must look like a
      UUID or hex prefix; sets `id` / `folder` / the `tag` filter; `?view=tags` → `requestUi("tag-picker")`;
      URL values reach the page only via `textContent`; never navigates away.
- [ ] R4 `js/landing.js`: open `index.md` via `syncUrl({replace: true})`; designed no-home welcome.
- [ ] R5 Card CSS in `note.css` (container-query 1/2/3, stretched link, static cards inert).
- [ ] R6 U2-11 header: folder breadcrumb, meta line with `date = coalesce(doc_date, ingested_at)` (payload
      field added in `notes_service.py`), tag chips → filter, Draft switch; update
      `test_ui_browser_copy_path.py:307`.
- [ ] R7 Move dialog replaces `window.prompt`; delete its allowlist entry.
- [ ] R7b U2-26 edit keeps reading position, save state only in edit, copy failure toast; U2-28 h4-h6.
- [ ] R8 Screenshots; CHANGELOG "Added"; security audit + four-verdict loop.

## PR-S — Graph tab (`feat/ui-graph-tab`): U2-02 §2.3-§2.6

- [ ] S1 `graph_data(exclude_drafts=)` with tests (BFS never crosses a draft); growth record + ceiling
      trail hop; F6 audit row.
- [ ] S2 New `ui/queries_graph.py`: `graph_node_attributes` (literal `d.draft = FALSE` in both frozen
      variants) and gated `corpus_linked`/`derived_built`; amend the layering docstring in
      `ui/__init__.py`; `document_sensitivity` (`ui/queries.py:697`) gains `draft`; F6 rows; tests.
- [ ] S3 `ui/graph_payload.py` (dedupe, direction, degree for cap order, distance, folder, caps, the G14
      evidence allowlist) with `test_ui_graph_payload.py`, including the mutation-checked evidence test.
- [ ] S4 `GET /api/graph` + `?depth=` on the rooted route (new shape only when `depth` is present; the
      ring's old shape otherwise until PR-U; 400 `invalid_depth`, 403 `graph_draft`; `exclude_drafts=True`
      on both routes); `test_ui_routes_graph.py` incl. depth-3 traversal through a confidential and a draft
      node; both routes in `_KNOWN_GATED`; no-build import rule; the G14 test (unknown key, dates,
      type checks, mutation-checked).
- [ ] S5 `static/graph_model.js` + `tests/test_ui_graph_model.py` (node): configs, filters, degree,
      radius, recency, colour, labelPlan (incl. collision culling), search, keyboard, visited.
- [ ] S6 `js/graph_canvas.js` + `js/graph_input.js` (canvas, DPR, ResizeObserver, pre-settle 300 ticks,
      time-slicing, draw on demand, theme re-read, hit-testing, drag/zoom/pan, reduced motion).
- [ ] S7 `js/graph_tab.js` + the Graph tab in `index.html` / `main.js` / `test_ui_tabs_static.py`;
      modes Global / Local / Plain; toolbar, chips, legend, tooltip, search, visited, ⌘G, Escape, list
      view, degraded states (§2.12), refetch on `corpusRevision()`.
- [ ] S8 `tests/test_ui_browser_graph_tab.py` covering the parity rows marked BT, and every 2.11a row
      marked Ported or Superseded that belongs to these modes.
- [ ] S9 `scripts/measure_graph_view.py`; record the §2.13 numbers in the PR body; CI fps floor test.
- [ ] S10 Screenshots; CHANGELOG "Added"; security audit + four-verdict loop.

## PR-V — Ingest and Agent (`feat/ui-ingest-agent`): U2-25, U2-30, U2-22 (their sheets)

- [ ] V1 Browser tests: Ingest layout at 1440/1920/2560, Agent centred, 44 px targets, copy, disabled
      Ingest without a selection, job time format (fail).
- [ ] V2 U2-25 layout (`ingest.css`, `ask.css`); U2-22 coarse block in both sheets.
- [ ] V3 U2-30: backticks → `<code>` nodes, no raw codes, the persistent model-down notice; inbox empty
      copy; Ingest disabled until a pick; job times.
- [ ] V5 Screenshots; CHANGELOG "Fixed"; four-verdict loop.

## PR-T — Workbench (`feat/ui-graph-workbench`): U2-02 §2.7

- [ ] T1 `graph_model.js` diagnostics + lenses (GM tests: derived counted once, Suspicious = weight < 0.5).
- [ ] T2 Workbench mode registered in `graph_tab.js`; styles in `graph_view.css`; `js/workbench.js`: lens rail, inspector, metrics, NEEDS REVIEW, ranked STRONG RELATIONS, hover
      and focus select; stacks below 900 px.
- [ ] T3 `tests/test_ui_browser_workbench.py` (parity rows marked BW).
- [ ] T4 Screenshots; CHANGELOG "Added"; four-verdict loop.

## PR-U — rail graph card, ring retired (`feat/ui-graph-rail`): U2-02 §2.8, §2.10 (after PR-T)

- [ ] U1 `js/graph_rail.js` (opens tab modes only via `openGraph(mode, rootId)`; `main.js` import swapped): the rail card (250 px, search, four buttons, depth control persisted,
      legend, ⌘/Ctrl+wheel zoom, states); `tests/test_ui_browser_graph_rail.py`.
- [ ] U2 Port the ring suites per §2.10; keep `ui_graph_harness.py` with its stub on the new shape.
- [ ] U3 Delete `graph_layout.py`, `GRAPH_CAP`, the route's old shape (and default `depth` to 1),
      `js/graph.js`, `css/graph.css`, `tests/ui_graph_geometry.py`, `tests/test_ui_graph_layout.py`, the
      ring suites; move `ui_graph_harness.py`'s stub to the new shape. The PR body lists every removed
      test function as ported (new name) or retired (reason).
- [ ] U4 Screenshots; CHANGELOG "Changed"; security audit + four-verdict loop.

## Order and parallelism

Task 0 → PR-K → PR-L → PR-M → PR-N → (PR-O ∥ PR-P ∥ PR-Q ∥ PR-R ∥ PR-S ∥ PR-V) → PR-T → PR-U.
Wave PRs edit only the files spec §3's ownership tables assign them (plus their own new test files and
`CHANGELOG.md`); a needed change to any other file stops the task and goes to the coordinator. Each PR's worktree is cut from master after its predecessors merge. The
owner reviews the whole UI at the end, before any version is cut.
