# `brain ui` owner round 2: identity, layout, graph parity, and the display defects

**Status:** draft 6: draft 3 approved by the coordinator; the U2-15 audit's findings (U2-19 … U2-33) and
PR-V; then two rounds of PR-K review, completion audit and security audit fixes. 2026-12-10. Draft 7,
2026-12-24: the third round's completion-audit, security and spec-review findings, the owner approval
gate (§0.4) and the owner's new request U2-34 (the note body fills the window). Draft 8, 2026-12-24: the
fourth round's findings (U2-34 widths, acceptance for U2-20 … U2-32, test coverage). Draft 9,
2026-12-24: every flag colour used as text gets a text-safe ink (U2-23); every acceptance clause of
U2-20 … U2-32 has a named test. Draft 10, 2026-12-24: the UI search route stops sending phase timings
(U2-24); the remaining coverage gaps (U2-21, U2-23 dividers, U2-30 copy). Draft 11, 2026-12-24: the
owner's faster-delivery ruling (§0.5): PR-W quick wins, an integration branch, lighter per-PR gates.
Draft 12, 2026-12-24: review fixes on U2-23/U2-24, PR-W's test names, the lost task-0 artefacts, and the
narrow top bar and breadcrumb (U2-21, U2-11). Draft 13, 2026-12-24: U2-34 records PR-W's long-token
wrapping and its actual capture script; U2-11's breadcrumb keeps that wrapping. Draft 14, 2026-12-24:
tables keep whole words and scroll (PR-W `54df9218`; draft 15 corrects `pre`); the security-review scope
and the preview launch contract in §0.5; PR-W's four verdicts; audit fixes (capture script, citations,
breadcrumb truncation test). Draft 15, 2026-12-24: PR-W merged (#158 → `10727e57`); only `.note-body
table` declares `overflow-wrap: normal` (`fa06e9eb` removed the `pre` rule); the full audit covers any
touched `src/brain/**/*.py`; the launch contract names commands, environment and logs. Draft 16,
2026-12-24: PR-L merged (#159 → `1356b7d8`); the owner's request U2-35 (cache freshness) joins PR-M.
**Source:** the owner's review of `brain ui`, relayed by the coordinator: one-line ideas, screenshots of
the live UI and of the old Quartz site, and direct questions. The owner's screenshots show real
people and documents; **every example in this spec is synthetic** (rule 15). The owner's standing
instruction is "stop asking, fix all": every judgment call takes the recommended option and is
recorded as a ruling, without asking. The owner reviews the **finished round** on their own machine
after the last PR merges, and approves that final state (§0.4).
**Release:** 0.4.0 stays ON HOLD (it is held for this UI round). Nothing here tags or releases.
CHANGELOG entries go under `## 0.4.0 - 2026-11-08`, as round 1's did.
**Base:** every `file:line` is at master `d7ad7c4f` (no `src/brain/ui` change since `2b8f762e`) unless it says `v0.3.0:`. Line numbers drift; each
PR re-derives them. `v0.3.0:` paths are relative to `src/brain/quartz_overrides/` at tag `v0.3.0`,
read with `git show v0.3.0:<path>`; abbreviations: **GI** = `quartz/components/scripts/graph.inline.ts`,
**GT** = `quartz/components/Graph.tsx`, **GS** = `quartz/styles/graph.scss`, **QL** = `quartz.layout.ts`,
**CI** = `quartz/plugins/emitters/contentIndex.ts`, **TK** = `quartz/styles/brain/_tokens.scss`.
**Related:** `docs/specs/2026-08-10-wiki-to-ui-consolidation-design.md` (the "consolidation spec"):
§2.1-§2.5 (constraints), §6 (graph), §7 (identity), §12 Q2/Q3/Q6.
**Merged** to master as #156 (`4bb4aeac`), 2026-12-24; later changes go by PR into `feat/ui-round-2`.
Owner additions after the merge are collected in §0.6 (U2-35, the searchable-picker amendment, BF-01,
PR-L's deferred security notes, items held for the release discussion).

## Contents

- §0 Rules for every ticket, the **quality gates** (§0.3), the **owner approval gate** (§0.4) and
  **delivery** (§0.5)
- §0.6 Owner additions after the spec merged (2026-12-24)
- §1 Tickets: U2-01 … U2-35 (U2-15 is the audit that opened the round; U2-19 … U2-33 are its findings;
  U2-34 and U2-35 are the owner's requests of 2026-12-24)
- §2 The graph in full (U2-02): design and the **parity table**
- §3 PRs and order
- §4 Out of scope

## 0. Rules for every ticket

### 0.1 Process

- TDD: each ticket's first commit is a failing test naming the defect (CLAUDE.md rule 12).
- Synthetic data only, everywhere: tests, stubs, fixtures, screenshots, PR bodies, commits. Screens are
  captured from the `brain demo` sandbox (Postgres 55433) with a throwaway vault, never live data.
  The old Quartz site (`127.0.0.1:8099`, the main checkout's `dist/`) holds real data: it is a
  behaviour reference only, and nothing from it is copied, captured or quoted.
- Browser suites serve the real package with `tests/ui_static_server.py` (`serve_static_tree()`) and
  wait with `tests/ui_boot.py` (`wait_for_boot(page)`); their `/api/facets` stub carries at least one
  source bucket.
- The 800-line ceiling binds every new file, JS and CSS included. Files near it: `src/brain/ui/render.py`
  is **799** lines, so any growth there is extracted into a new module in the same PR;
  `src/brain/vault/graph.py` is **955** and `src/brain/queries.py` **1,685** (both already in
  `docs/ceiling-table.md`), so growth there needs the written reason in both places and a trail hop;
  `ui/queries.py` (707) and `js/inspector.js` (625) are kept under 800 by new modules
  (`ui/queries_graph.py`, `js/note_header.js`, `js/move_dialog.js`).
- Confidentiality: the two-flag model, `src/brain/ui/context.py:141` (`serve_confidential_bodies`) and
  `:164` (`serve_confidential_titles`, default false). A listing surface computes
  `strict = not ctx.serve_confidential_titles` inline (`routes_tree.py:28`). Drafts are quarantined
  from listing surfaces (`ui/queries.py` `_DISCOVERABLE_ANY_SENSITIVITY`, `:316-321`). A new `documents`
  read that filters `draft` carries a sensitivity predicate or a written reason
  (`docs/audits/f6-residue-audit.md`).
- No graph or UI surface may trigger a build (consolidation §6.5, §2.3).
- The static tree stays offline and CSP-clean: no `http(s)://` outside a comment line
  (`tests/test_ui_static_assets.py:291-318`), no inline script or style (`index.html:8-14`), one
  `innerHTML` sink (`inspector.js:288`, `check_single_innerhtml`), every shipped file matched by a
  `package-data` glob whose `*` stops at `/` (`pyproject.toml:797-826`).
- Rosters: until PR-N, a new `.js` goes in `JS_ORDER` or `JS_OPT_OUT` with a reason
  (`tests/test_ui_static_behaviour.py:210,234`) and a new stylesheet in `CSS_ORDER` and the `<link>` list
  together (`index.html:42-55`). From PR-N on the roster is **discovered** (§3): a module under
  `static/js/` is in the roster by being there; a `.js` directly under `static/` (pure, node-executed,
  like `tree_nav.js`) and everything under `static/vendor/` are opted out **by location**, each location
  with its written reason; `CSS_ORDER` is read from the `<link>` list.
- Every PR runs the rule-14 loop at its head SHA. Which verdicts a PR collects is set by §0.5.

### 0.2 How rulings are recorded

Each ticket ends with a **Rulings** list: the question, the choice, and why. The choice is always the
recommended option. A PR that finds a ruling wrong amends this spec in the same PR and says so.

Rulings that **reverse** earlier decisions, recorded here once:

- **Q3 (consolidation §12) is reversed by the owner.** Q3 shipped "sidebar local graph +
  click-to-navigate + hover-highlight only. The rest deferred." The owner: "The Graph view had a million
  things… it was very useful." The target is now **full parity** with the v0.3.0 graph (§2).
- **Q6 is reversed by the same instruction.** The Graph Diagnostic Workbench was one of the sidebar's
  four buttons; it is in scope (§2.7).
- **Phase-5 ruling R2 ("the server owns the geometry") is superseded** (§2, G4).
- **Consolidation §7.3's wordmark ("brain")** is reversed to the old "Second Brain" (U2-01).
- **The reading measure on the note body is reversed by the owner** (2026-12-24, U2-34): "I want the
  document view to fill the whole window no matter the screen size." Draft 6's U2-12 ruling (body centred
  at a 60ch `--measure`) and the 48ch cap shipped today are both superseded for the note view.

### 0.3 Quality gates (binding on every UI PR)

The owner: "ensure the view works on different size screens and won't look like AI slop." Five gates.
A UI PR is not READY until all five hold.

**Gate 1 — Responsive.** The layout is defined at 320, 375, 768, 1024, 1280, 1440, 1920 and 2560 px:

| Width | Tree (left) | Ledger (middle) | Note | Right rail |
|---|---|---|---|---|
| ≥1600 (1920, 2560) | column, 15-20rem | column, 21-28rem | column; the body fills it (U2-34) | column, 20rem |
| 1280-1599 (1280, 1440) | drawer (☰ / ⌘B) | column | column | column, 18rem |
| 781-1279 (1024) | drawer | column | column | drawer from the right (rail toggle / ⌘\\) |
| ≤780 (320, 375, 768) | drawer, full width | list view | note view (`body[data-view]`, today's two-view stack) | drawer, full width |

Rules: no horizontal overflow at any width on any surface (a browser
test asserts `document.scrollingElement.scrollWidth <= clientWidth` and the same for every scroll
container, on Notes, Graph, Ingest and Agent, at all eight widths, both themes); touch targets at ≤1279 px or on a coarse pointer
(`@media (max-width: 1279px), (pointer: coarse)`): icon buttons 44×44, tabs, buttons, fields, tree rows and
picker options 44 px tall, switches, radios and checkboxes a 44 px label hit area (ruling: at ≥1280 px
with a fine pointer, dense desktop controls may be 28-32 px, above WCAG 2.2's 24 px minimum, 2.5.8); drawers trap nothing (Escape closes, focus returns to the toggle);
every canvas resizes with a `ResizeObserver` and refits; the ledger reaches 21rem minimum and the note
never goes below 32ch before a column drops to a drawer.

**Gate 2 — Visual regression.** Each UI PR captures Playwright screenshots of every surface it touches
at 375, 1024, 1440 and 1920 px, in both themes, from the `brain demo` sandbox only, by a script
(`scripts/ui_screens.py`, added in PR-M). **Ruling: not committed as golden baselines.** Pixel goldens
diverge between macOS and the Linux CI runner (fonts, antialiasing: the label-fit work measured exactly
this, `graph.js` `MAX_LABELLED_NEIGHBOURS` comment), so a committed golden either flakes or gets loose
enough to prove nothing; and screenshots bloat the repo. They are local review artefacts written to
`~/workspace/brain-qa/shots/<pr>/<sha>/` (outside every repository), listed in the PR body by file
name, and read by the gate-4 reviewer. Layout properties that can be asserted (overflow, column
counts, positions, contrast) are asserted in browser tests instead.

**Gate 3 — Design quality.** Follow `~/.claude/rules/ecc/web/design-quality.md` and `css/tokens.css`.

*Visual direction (every PR follows this paragraph).* "Instrument & Page", carried from the consolidation
spec §7.1 and made coherent: a quiet, near-monochrome **instrument** (top bar, tree, ledger, rail cards,
graph chrome) in the system sans, with machine-shaped values (paths, dates, counts, ids never shown) in
mono; framing one **page**, the note, set in the packaged Newsreader serif and filling the note column
at every width (the owner's ruling, U2-34).
Depth comes from hairlines and raised or sunken grounds, not drop shadows (only modals cast one).
Colour is **semantic and shared**: `--accent` (verdigris) means "interactive / you are here", and is the
current-note colour in the graph; `--tier-vault` (terracotta, the logo's anchor node) and
`--tier-ingested` (sage) mark tier the same way in the graph, the tree icons, the chips and the result
rows; flags (draft amber, danger oxide, ok green) keep their current meanings. Icons come from one set,
drawn as inline SVG. The owner's own emoji inside note content are content and stay as written.

Concrete rules:
- **Type pairing, recorded:** Newsreader (reading: note title, body, home cards, Agent answers) + system
  sans (chrome) + system mono (metadata values). No fourth face.
- **Spacing** from `--s-1 … --s-7` only; no ad-hoc px except hairlines and icon sizes. A guard test
  greps new CSS for `px` values outside an allowlist (`1px`, icon sizes, media queries).
- **Semantic colour** tokens added in all three theme scopes: `--tier-vault`, `--tier-ingested`,
  `--graph-edge`, `--graph-edge-derived`, `--graph-dim`, `--source-1 … --source-8`, `--source-other`
  (U2-23's `--rule-strong` and three flag inks join them in the same scopes). Each node/icon
  colour clears 3:1 against `--paper` and `--paper-raised`, and each text colour 4.5:1, in both themes
  (browser test, canvas-resolved, the `tests/test_ui_browser.py:646` method).
- **Designed states:** every interactive element has hover, `:focus-visible` and active styles; focus
  rings are inset where the container clips (the tree's clipped ring, U2-10).
- **No default-browser controls.** Inventory (completed by the U2-15 audit) and replacement. Every
  replacement is **progressive enhancement of the real control**, so the markup in `index.html` keeps its
  form semantics and no feature PR has to edit `index.html` to restyle a control:
  - all five `<select>`s — Source, Type, Tag (`index.html:117-119`), the Ingest content type (`:224`)
    and the Agent mode (`:339`) — carry `data-upgrade="picker"`; `js/picker.js` (PR-M) hides each one
    and renders the designed picker bound to it (the `<select>` stays the value holder, so form code and
    URL round-trips are unchanged);
  - the two `<input type="date">` (`index.html:120-121`) → the designed date-range picker
    (`js/date_range.js`, U2-09): no native date input anywhere;
  - every checkbox used as a setting — "Show ingested" (`tree.js:413-431`), "Only my replies"
    (`thread.js:121-126`), and the two in `index.html` (`:269`, `:331`) — becomes a switch: the native
    checkbox gains `role="switch"` and is drawn by CSS (`appearance: none`, a token track and thumb,
    designed focus and checked states); no new JS;
  - native radios (`index.html:199-207`, `ingest.js:93`, `ingest_inbox.js:49`) keep their semantics and
    are drawn by CSS as a segmented control or as radio cards (`appearance: none`, a token-drawn mark);
  - the bare `prompt(` for Move (`inspector.js:346`) → a `<dialog>` with a folder picker, built in JS by
    a new `js/move_dialog.js` (U2-11; PR-R does not edit `index.html`);
  - task-list checkboxes in rendered notes → styled with `appearance: none` and a token-drawn box and
    check, still `disabled` and still real checkboxes for assistive tech;
  - every remaining `<button>`/`<input>`/`<textarea>` gets token styles (no UA bevel, `color-scheme` set
    per theme).
  A static test fails on a `<select` without `data-upgrade="picker"`, on `type="date"`, on any call of
  `prompt(`, `confirm(` or `alert(` (bare or `window.`-qualified; today's only one is the bare `prompt(`
  at `inspector.js:346`), and on a checkbox or radio without the designed-control class;
  a browser test fails on any visible native `select`, date input, or UA-styled checkbox/radio at every
  gate-1 width. The static test also catches `type = "date"` / `.type = 'date'` set from JS. PR-M lands all of it
  except the date inputs and Move. Those two are allowed by a **marker comment on their own source line**,
  which the guard honours in both comment forms: during PR-M `<!-- u2-native-ok: U2-09 -->` on each date
  input in `index.html:120-121` and `// u2-native-ok: U2-11` on the `prompt(` line in `inspector.js`; PR-N
  carries the date marker into `filters.js` with the markup; PR-P and PR-R delete the marker in their own
  file when they replace the control, so no wave PR edits the guard's test file.
- **One icon set:** a vendored subset of Lucide (ISC), as inline SVG built by `js/icons.js`
  (`createElementNS`, no fetch, no `innerHTML`) and as inline `<svg>` in `index.html` for static chrome.
  It replaces every glyph used as UI chrome (inventory: `index.html:72` ☰, `:89` ☾, `:111` ⌕,
  `:154,156` ‹ ›; `tree.js:304` ▾ ▸, `:377` ●; `inspector.js:16-17,164,197,203,209,591`;
  `discovery.js:193`; `reading.css:154` ↗) and the duplicated source-emoji tables (`results.js:18-27`,
  `discovery.js:52-61`) with one `SOURCE_ICONS` map in `js/icons.js`, plus a `CONTENT_TYPE_ICONS` map (note, daily, meeting,
  person) that U2-14 uses (both maps ship in PR-M, so no wave PR edits `icons.js`). The complete Lucide
  subset for this round is listed in §2.9. Licence and provenance in
  `static/vendor/SOURCE.txt` (shared with d3, §2.9; vendored in PR-L, swept in PR-M). A static test
  fails on any of the listed glyphs
  reappearing in chrome.

**Gate 4 — Design review verdict.** A fourth verdict per UI PR from an opus design reviewer using the
open-design `design-review` and `ui-ux-pro-max` skills. It reads the gate-2 screenshot set against
gates 1, 3 and 5 and the visual-direction paragraph, and must end `DESIGN APPROVED @ <sha>`. It is collected on PR-W and on the final integration → master
PR (§0.5); PRs into the integration branch carry their gate-2 screenshot set but no separate design
verdict. Any new commit invalidates every verdict of that PR.

**Gate 5 — Accessibility.** Every new control has a keyboard path and a visible focus; no keyboard trap;
`prefers-reduced-motion: reduce` turns off graph animation and every transition; every canvas has a text
alternative (the graph's list view, §2.6); live regions announce state changes once; ARIA patterns are
the APG ones (combobox, listbox, disclosure, toolbar, tabs).

**The baseline these gates are measured against is U2-15** (the full visual audit), which runs first.

### 0.4 Owner approval gate

The owner, 2026-12-10: "merge all PRs, don't wait for me. I will approve the last version before we cut
a new version."
- **Per PR:** no owner verdict. A PR merges once the verdicts §0.5 sets for it pass at its exact head
  SHA and CI is green on every check (5/5).
- **Continuous preview (amended 2026-12-24):** the owner sees changes as they land: PR-W on master
  (`brain ui` :8765), and every merge into the integration branch on a read-only preview (:8766, §0.5).
- **End of round:** after the integration → master PR merges, the owner reviews the finished UI on
  their own machine.
- **Until then nothing ships:** no tag, no PyPI publish and no version bump until the owner approves
  that final state. 0.4.0 stays on hold.
- **Owner feedback** at that review becomes new tickets, which run the same verdict loop.

### 0.5 Delivery (owner ruling, 2026-12-24)

The owner: "Quick-wins PR first. Also find better ways to do this quickly, like a feature branch (merge
train)." This supersedes the 2026-12-10 rulings "four verdicts on every UI PR, each merging to master" and
"build one PR at a time while another project is busy" (that ruling is withdrawn).
- **PR-W "quick wins" → master**, built off master in parallel with PR-K: U2-01 (logo, wordmark, favicon)
  and U2-34 (the note body fills the window, on today's layout), moved out of PR-M and PR-N. Gate: CI 5/5
  and the four verdicts (code review, completion audit, security audit, design review, gate 4).
- **Integration branch `feat/ui-round-2`**, cut from master after PR-K and PR-W merge. PRs L, M, N, O,
  P, Q, R, S, V, T and U target it. Per-PR gate: CI 5/5, a code review that also checks that PR's plan
  tasks and tests are done, a security verdict scoped by §3's Sec column (below), and the PR's gate-2
  screenshots from the demo sandbox; no separate design verdict or completion audit. Conflicts are
  resolved by merging the integration branch in, never by rebasing.
- **Wave 2 in parallel:** after PR-N merges into the integration branch, O, P, Q, R, S and V are built at
  the same time, each in its own worktree with its own test database.
- **Security review scope (every PR into the integration branch gets one).** §3's Sec column sets its
  depth. **yes** = the full security audit: the PR adds or changes a read path, route or payload, so the
  auditor checks egress, the draft and sensitivity gates and the F6 rows. **no** = the lighter security
  review: a client-only change with no new data, checked for XSS and DOM injection (every `innerHTML`,
  attribute and URL built from data) and for no new request. Either verdict is required to merge.
  **Server files always get the full audit:** any PR, whatever its Sec column, that touches a `.py` file
  under `src/brain/` gets the full security audit for those files, confirming no change to SQL, the read
  path, the confidential gate or the payload, and that the existing confidential tests pass unchanged.
  This covers PR-N (the renderer's `breaks`), PR-Q (`ui/tree.py`, with `test_ui_tree_confidential.py`)
  and PR-V (`ask_errors.py`).
- **Owner preview and UI launch contract.** Two `brain ui` instances serve the owner's real data:
  - :8765, master, from the installed tool, with the owner's normal environment and `.env` (no
    test-guard variables): `env -u BRAIN_PROD_DATABASE_URL -u BRAIN_SKIP_CANARY nohup
    ~/.local/bin/brain ui --no-auto-port --no-open` (the default port, 8765), logging to
    `~/.brain/logs/ui.log`.
  - :8766, the preview, from the integration-branch worktree's venv, same environment, run from `~`:
    `env -u BRAIN_PROD_DATABASE_URL -u BRAIN_SKIP_CANARY BRAIN_HOME=$HOME/.brain
    BRAIN_IGNORE_CWD_DOTENV=1 nohup <preview venv>/bin/brain ui --read-only --port 8766
    --no-auto-port --no-open`, logging to `~/.brain/logs/ui-preview.log`; restarted after every merge
    into `feat/ui-round-2`. The two variables are required: an editable install otherwise takes the
    checkout as `BRAIN_HOME` and exits with "DATABASE_URL is not set".
  - Both bind the loopback default host. Forbidden on either: `--host`, `--lan` and
    `--include-confidential`; `ui_serve_confidential_titles` (`BRAIN_UI_SERVE_CONFIDENTIAL_TITLES`)
    stays at its default. On loopback the two-flag model then applies unchanged: bodies are served as
    the CLI shows them, and confidential titles stay hidden on unprompted listing surfaces.
  - **Operator:** ops-merge, under the owner's approval of 2026-12-24 ("You run and reinstall for me
    automatically"). This is a named exception to the agents' :55432 rule, for launching these two
    `brain ui` commands only; no other agent and no other command connects to :55432. The same
    exception covers writing exactly two files under `~/.brain`: `~/.brain/logs/ui.log` and
    `~/.brain/logs/ui-preview.log`. Nothing else under `~/.brain` is touched.
  - Neither launch starts a watcher or a daemon, runs `brain init`, or applies migrations; the preview
    venv is used for `brain ui` only.
  - `--read-only` blocks every HTTP write and turns off Ingest, but it is not "writes nothing": with
    search logging on, both instances write a search-telemetry row per UI search to the prod database
    (`routes_search.py:145-153`), the same as the owner's normal use of :8765.
- **Final gate:** one integration → master PR with the full four verdicts (code review, a completion
  audit against the whole plan, security, design review over screenshots at 375, 1024, 1440, 1920 and
  2560 in both themes) and CI 5/5. Then the owner approves before any release (§0.4).

### 0.6 Owner additions after the spec merged (2026-12-24)

The owner, after #156 merged: "ensure your plans and specs are all up to date so we don't drop anything."
Everything raised since the merge is recorded here, with its home ticket, PR and plan task.

1. **U2-35 Cache freshness (new ticket, PR-M).** The owner did not see the merged logo until a hard
   refresh: `/` and the static files went out with `ETag`/`Last-Modified` but no `Cache-Control`, so the
   browser reused a stale `index.html` heuristically, and `/` was a plain `FileResponse` that never
   answered 304. `/`, `/static/**` and `/favicon.ico` are served through one `StaticFiles` subclass that
   adds `Cache-Control: no-cache` and keeps the validators, so all three answer 304 on a matching
   `If-None-Match`; the API keeps `no-store`. Ticket U2-35 in §1; plan M12b. PR-M's server `.py` change
   gets the full security audit under §0.5's rule for touched `.py` files.
2. **Searchable pickers (amends U2-08 and U2-09, PR-M + PR-P).** The Source, Type **and** Tag pickers
   each always show a filter input, filter as you type and show a "No … match" empty state. The owner
   called out Tags in particular ("way too many values"). Ruling: the always-on filter applies to the
   three Notes filter pickers (`#f-source`, `#f-type`, `#f-tag`), whatever their option count; every
   other picker (Ingest, Agent) keeps the automatic threshold (a filter input above 8 options). The
   Notes pickers declare it in markup (`data-filter-noun`), PR-M's `picker.js` honours it (M5), and PR-P
   keeps it (P1, P3). Amendment in U2-08 below.
3. **BF-01 Brief self-reference (not a UI ticket; recorded so nothing is dropped).** The daily brief
   listed only the previous brief as its recent capture, so each day wrote a brief about the last brief.
   Fix: prior briefs never count as captures, and a brief with nothing new is not generated (the
   standing count of duplicate candidates alone is not news). A separate PR to **master** on
   `fix/brief-skip-self-reference` (#161); it does not block this round. As merged (`c3b8c4db`),
   `activity.recent_captures` keeps the keyword `exclude_briefs: bool = False`, and the brief, its only
   caller, passes `True`; the watch reads skip brief pages unconditionally.
   - *Acceptance:* prior briefs never count as captures; a brief with nothing new is not generated, and
     a duplicates count alone is not news; the brief's `is_empty` is the single decider of "nothing
     new"; existing briefs are untouched (checked: the run neither edits nor deletes any stored brief).
   - *E2E proof, on the test DB or the `brain demo` sandbox, never prod (four scenarios):* (1) only a
     prior brief since the last run → no page; (2) a real capture plus a prior brief → a page that lists
     only the real capture and has no "review Brain Brief" suggestion; (3) duplicates only → no page;
     (4) an open todo only → no page. Corrected 2026-12-26: scenario (4) first read "→ a page", but
     the merged rule (item 8's stricter rule; `brain/brief.py:158`, `is_empty`) counts only a recent
     capture or a new watch hit as news. An open todo, a pin or a watch note is standing state, and
     standing state alone publishes no page (`tests/test_brief_self_reference.py`,
     `test_standing_state_alone_publishes_no_brief`).
   - *CHANGELOG:* `## 0.4.0 - 2026-11-08`, "Fixed".
   - *Gate:* a `.py` change to master, so CI 5/5, code review, completion audit and the **full**
     security audit (§0.5). Plan BF1-BF3.
4. **PR-L merged** as #159 → `1356b7d8` into `feat/ui-round-2` (§3, plan L1-L6 ticked). That PR also
   confirmed IB1's check: CI runs on PRs into the integration branch.
5. **Deferred security notes from PR-L's audit (non-blocking).** Target: the post-release backlog, unless
   a later PR touches the file first, in which case that PR fixes it.
   - **D1.** `scripts/vendor_static.py` follows HTTP redirects (`urllib`), and its host check applies to
     the first URL only. Harmless, because every file is checked against its pinned sha512; a
     no-redirect opener (or a check on `response.geturl()`) would make "registry only" exact.
     **Closed:** fixed in #196 (`b41306f1`; `vendor_static` refuses redirects) and #204 (`432bf0c8`; a
     clean 3xx refusal and loopback-only tests), with follow-ups #211 (`e8b1383a`; clean fetch
     failures, the URI header, a proxy fallback test) and #214 (`526c2695`; the header read by
     presence, escaped reasons, a hermetic proxy test, a race-free dead port).
   - **D2.** A `.env` in the preview worktree would override `~/.brain/.env` (config layer 2): the
     wrong database, not a leak. Ops rule: never create a `.env` in the preview worktree (plan IB2).
6. **Held for the release discussion (not round-2 work).** These wait for the owner's go after the
   round: the 55 skipped worktrees, the old `data/postgres` copies, every open Dependabot PR (currently
   #157, #144 and #134; #71 has since closed), backlog items BL-57 … BL-98, and the GraphRAG docs fix.
   Nothing in this round acts on them.
7. **The owner's temporary hold on prod-side actions (2026-12-24).** While the owner's own data clean-up
   runs: no watcher kickstart, no daemon reinstall, no :8765 or :8766 restart, and no ops access to
   :55432, `~/brain-vault` or `~/.brain`. Merges continue; each merge's post-merge steps (IB2's preview
   restart, a daemon reinstall, FIN4's reinstall and restart) are queued as **owed** and run when the
   owner lifts the hold. The owner subsequently authorized the daemon and UI refreshes for this
   round. The separate release gate in §0.4 still applies.
8. **Follow-ups from the PR-M and BF-01 reviews.**
   - **PRM-D1 (security, PR-N).** `scripts/ui_screens.py` checks only for loopback, so it cannot tell the
     demo sandbox from the owner's real :8765 or :8766, a risk of screenshots of real data. Fix in PR-N:
     the script refuses ports 8765 and 8766 and requires the server to report the demo database (the
     `brain demo` sandbox on 55433, or a demo marker in `/api/health`) before it captures anything. Plan
     N9b.
   - **PRM-D2 (security, PR-O and PR-S).** PR-M projects `vault_path` and `draft` on `BacklinkRow` and
     `GraphNode` with no route sending them yet. The security audit of the PR where each type's fields
     first reach a route confirms the draft and sensitivity gates. Corrected 2026-12-26: this first
     named PR-O and PR-P. `BacklinkRow`'s fields reach a route in PR-O (`/links`, confirmed in PR-O's
     security audit). `GraphNode`'s reach one in PR-S (the Graph tab routes, as the derived `folder`
     key and the draft exclusion; confirmed in PR-S's). PR-P added no route that carries either.
     Plan O6 and S10.
   - **One brief signal (PR-M2).** BF-01 (#161) and PR-M's `generated_pages.py` both identify daily
     briefs. Decided 2026-12-25: #161 merges first, with its own anchored pattern (as merged it keeps
     `exclude_briefs`, default `False`; the brief passes `True`). Moved 2026-12-25 (team-lead): PR-M merges without this; a small follow-up PR,
     PR-M2, opened right after #161 merges to master and master is merged into `feat/ui-round-2`,
     follows BF-01's final, stricter rule (no brief without at least one non-brief recent capture or
     a new watch hit). In PR-M2, `brain.brief_page` (BF-01's anchored pattern
     `^daily/YYYY/YYYY-MM-DD-brief.md$`, `IS_BRIEF_PAGE_SQL`) is the single brief signal:
     `generated_pages.DAILY_BRIEF_SQL` composes it (an alias, not a second pattern), so browse and
     the newest-brief read tighten to the anchored pattern; `activity.recent_captures` and the watch
     reads already compose it; and a parity test pins the uses to one answer. Plan M10b.
   - **BF-03 (fixed 2026-12-26, owner-visible; called BF-02 until 2026-12-26, when master's #167
     shipped a different BF-02, `brain dedup` never pairs a brief page).** `brain review weekly`'s
     "New captures" used its own query and listed daily brief pages, the same class of bug as BF-01.
     Fixed with the shared brief signal, no new predicate: `activity.iter_ingested_docs` gains
     `exclude_briefs` (default `False`, composing `brief_page.IS_BRIEF_PAGE_SQL` exactly as
     `recent_captures` does) and `review.weekly.build_weekly_report` passes `True`, which covers
     the terminal, `--json`, `--wiki` and MCP `brain_review_weekly`. The graph path's two window
     reads compose the same predicate: `weekly_active_communities` (a brief's edges never make a
     community "active") and `_community_window_docs` (a brief is never a theme's representative
     document, so its title never reaches the theme synthesis). The test that pinned the old
     behaviour (`test_the_weekly_review_reader_still_sees_brief_pages`) is flipped to assert
     exclusion through `build_weekly_report`. Not changed: a community's STORED summary (written by
     `brain graphrag communities build` from all its members' documents, not this week's), the
     activity window (documents the owner opened, which can include a brief they read, and on the
     no-graph path the tag-cluster themes built from it), and graph extraction itself, which still
     records a brief's mentions.
9. **GWS-T1 Google Workspace kill switch (owner-adjacent fix to master, not a UI ticket).** `brain
   ingest-stdin --source krisp` triggers a `gws` calendar and people directory refresh against the
   owner's real Google account even in test and E2E runs (seen in BF-01's fourth scenario; it failed with
   exit 2 and wrote nothing). Existing behaviour, rated MEDIUM by the security review. Its own small PR
   to master on `fix/gws-kill-switch`, after #161:
   - MUST: a kill switch `BRAIN_GWS_DISABLED=1` inside `real_gws_runner` (and `brief_delivery.run_gws`)
     that blocks launch before any process spawns. The former raises `DirectoryRefreshError`
     and the latter `DeliveryError`. Malformed values fail closed. This covers the Krisp hook,
     `ingest-gmail`/calendar, directory refresh and receipts.
   - MUST: a regression test with a recording fake runner, mutation-checked (removing the switch fails
     it).
   - SHOULD: the implicit krisp refresh is skipped only when the database is positively identified as a
     scratch database **and** is not prod; anything else keeps today's behaviour.
   - Gate: CI 5/5, code review, completion audit and the **full** security audit (a `.py` change).
   - **Interim team rule, until it merges:** no test, E2E or demo run spawns `gws`; every agent shell
     sets `BRAIN_GWS_DISABLED=1` in its prelude once the switch exists.
     Merged as #163 → `addc845d` (2026-12-26); the interim rule is now the `BRAIN_GWS_DISABLED=1`
     prelude.

10. **Graph and vendor follow-ups.** GS-00 (#183, `26abd23e`) and GS-00b (#200, `7756ca64`)
    cover the backbone, label budget and graph controls (§§2.3, 2.6 and 2.7). #219 (`48473259`)
    tests Escape on the rail after #208. The vendor fixes in #214 (`526c2695`) and #217
    (`9761919a`) extend D1 to cover header handling, malformed redirect targets and SVG errors.
11. **First sync and review pages.** #221 (`43c79782`) brought in #205 (weekly review pages),
    #212 (matching `BRAIN_GWS_DISABLED` parsing in Python and `bin/gws-reauth`) and #218 (CI timeout).
    #215 (`b87fcce1`) recognizes the `second_brain_test_` prefix in scratch database names.
    #224 (`962525c9`) excludes generated weekly reviews from Recent, tag browsing and both
    Related candidate queries. Removing the brief filter made the existing weekly review test
    fail when a brief appeared among a theme’s documents.
12. **Final master sync.** #225 (`950188cc`) brought master through `fc5a1ab4` into the integration
    branch. It includes #213 (switch parity tests), #216 (vault sync error reporting), #220 (CI
    follow-up wording), #206 (safe GWS failure messages), #222 (invalid UTF-8 in the watcher cache)
    and #223 (GWS isolation for the fzf subprocess test). Tests that rebuild the environment keep
    `BRAIN_GWS_DISABLED=1` and put the session stand-in first on PATH.

## 1. Tickets

Each ticket: problem, evidence, design, rulings, acceptance, tests, PR. Tests named "browser" carry the
`browser` marker.

### U2-15. Full visual audit (runs first, no PR)

**Problem.** The owner: "we have so many display issues", and the screenshots are a sample.
**Design.** Before any code PR opens, an opus reviewer (skills `design-review`, `ui-ux-pro-max`) walks
every surface (Notes, Graph once it exists, Ingest, Agent; the inspector in read, edit, withheld and
conflict states; the new-note, delete and confirm dialogs; the palette; every empty, loading, error and
no-results state; the tree with ingested on and off) at 1280, 1440, 1920 and 2560 px in both themes,
against the `brain demo` sandbox and a throwaway vault, using a capture script built as task 0 of the
plan, outside any PR (since lost, see the note below; PR-M writes `scripts/ui_screens.py` anew). Every
finding not already a ticket here becomes **U2-19 onward** in this spec, with the same shape, before
PR-K merges.
**Acceptance.** Done 2026-12-10: 348 screenshots (29 surfaces × 375/768/1280/1440/1920/2560 × light/dark)
under `~/workspace/brain-qa/shots/u2-15-baseline/` with `metrics.json` (overflow, sub-44 px controls,
console errors), from a synthetic sandbox (the `brain demo` corpus on 55433 plus a 65-note synthetic
vault). 19 new findings became **U2-19 … U2-33**; detail on existing tickets was folded into U2-03,
U2-10, U2-16, U2-30 and gate 3. Not capturable on the sandbox, so covered by each PR's own tests: the
Related rail with rows (the demo's hash vectors give no neighbours), the withheld and conflict states,
the token notice, the error toast, and widths 320 and 1024 (in gate 1, outside the capture set).
**Note (2026-12-24):** the task-0 baseline shots, `metrics.json` and capture script
(`~/workspace/brain-qa/shots/u2-15-baseline/`, `~/workspace/brain-qa/u2-15/`) no longer exist on disk.
The U2-15 findings stand as written in this spec; later PRs capture with the in-repo
`scripts/ui_screens.py` that PR-M adds.

### U2-01. The logo, the wordmark and the favicon

**Problem.** "Where is my logo?" Nothing shows it, and `/favicon.ico` 404s on every load.
**Evidence.**
- `src/brain/ui/static/` ships `brain-logo.svg`, `brain-logo-light.png` (145,578 B),
  `brain-logo-dark.png` (150,550 B), `favicon.ico` (48×48) and `icon.png` (byte-identical to the light
  PNG). Nothing references any of them: the brand is `<span class="brand">brain</span>`
  (`index.html:73`), and `<head>` (`:1-67`) has no icon link. They were copied in `3b165273`; the Quartz
  site that showed them was deleted in `885b5a6d`.
- `GET /favicon.ico` has no route (`app.py:210-276`) so the browser's default request 404s.
- The old title (`v0.3.0:quartz/components/PageTitle.tsx:6-70`): an `<h2 class="page-title">` link to the
  root holding two `<img>` (`/static/brain-logo-light.png`, `…-dark.png`, `width/height=48`, styled
  3rem, `alt=""`, `aria-hidden="true"`) and the wordmark `"Second Brain"` (`quartz.config.ts:44`),
  `inline-flex`, gap 0.55rem. The theme swap was pure CSS on `:root[saved-theme="dark"]` (`:59-69`).
- `brain ui`'s theme is `data-theme` on `<html>`, set or removed by `theme.js:8-20`; tokens in
  `tokens.css:68-127` (light), `:133-149` (OS dark), `:150-164` (forced dark).

**Design.**
- The brand becomes `<a class="brand" href="/">` holding `<img class="brand-logo brand-logo-light"
  src="/static/brain-logo-light.png" width="32" height="32" alt="" aria-hidden="true">`, the matching
  `-dark` image, and `<span class="brand-word">Second Brain</span>`. CSS swaps them on all three theme
  scopes: dark hidden by default; shown (and light hidden) under `:root[data-theme="dark"]` and under
  `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) … }`. `href="/"` goes through
  the draft-safety guard (the link is intercepted and routed like any other navigation, UI-13's rules).
- `<head>` gains `<link rel="icon" href="/static/favicon.ico" sizes="48x48">`,
  `<link rel="icon" href="/static/brain-logo.svg" type="image/svg+xml">` and
  `<link rel="apple-touch-icon" href="/static/icon.png">`; `<title>` becomes "Second Brain".
- `app.py` gains `Route("/favicon.ico", …)` serving the packaged file (a `FileResponse` from
  `static_dir()`), so tools that ignore the link stop logging 404s.
- At ≤780 px the wordmark is visually hidden with the clip pattern (`components.css:545-548`), keeping
  the brand's accessible name.

**Rulings.**
- *Mechanism: match the old site* (PNG pair, CSS swap), as the owner asked. The first draft's inline-SVG
  recolouring is withdrawn: it would have been a re-interpretation of the owner's logo. Cost: both PNGs
  download (a `display:none` image still loads), ~296 KB once, then cached; accepted for a local app.
- *Size 32 px*, not the old 48: the top bar is 2.75rem (44 px) tall and stays so.
- *Wordmark "Second Brain"*, the old one, recommended by the coordinator: it is the product's name in
  everything the owner used daily. The CLI stays `brain`.
- *The brand links home* (`/`, which lands on the home note, U2-07), like the old title.
- *All five branding files stay* and every one is now referenced.

**Acceptance.** (1) The logo and "Second Brain" show in light, forced-dark and OS-dark; exactly one image
is visible per theme. (2) The three icon links and `/favicon.ico` return 200 `image/*`; no console error
on load. (3) Every shipped image is referenced by `index.html`. (4) The brand's accessible name is
"Second Brain" at 1280 and 375 px; no horizontal scroll at 320 px. (5) `scripts/check_wheel_static.py`
passes.

**Tests.** Static: `test_every_shipped_image_is_referenced` in `test_ui_static_assets.py` (+ a guard on a
synthetic orphan). Route: `/favicon.ico` and the three `/static/…` icons. Browser
(`test_ui_browser_brand.py`): one visible logo per theme (computed `display`), accessible name, no
overflow at 320, no 404 in the console.

**PR.** PR-W (quick wins, §0.5; moved from PR-M).

### U2-03. "Linked from" shows the same title twice

**Problem.** On a person note, "Linked from" lists two different people's pages each twice, adjacent.
**Cause.** `backlinks_for` returns one row per `links` row, not per source document: `links` is UNIQUE
on `(src, dst, link_text, link_kind)` (`migrations/003_vault_model.sql:25`), so a page that links the
same note in two forms (`[[Synthetic Person]]` and `[[people/Synthetic Person|Sam]]`, or a link plus an
embed) yields two rows. The SQL (`vault/graph.py:83-87`) orders `LOWER(d.title), l.link_text, l.id`
(`:103-106`), which puts them next to each other, and `marginalia.js:160-181` renders each row. Derived
edges are a separate, rule-sorted block (`graph.py:381-400`) and canonical-ordered pairs
(`vault/derived_links/pass_runner.py:195` `_canonical_pair`), so they cannot produce adjacent duplicates. Two distinct documents
with one title (the same person under two folders) is possible in code but needs two vault notes.
**Audit detail (U2-15).** The rows also have no styling at all: `marginalia.css` has no backlinks rule, so
they are browser-default underlined links with disc bullets. The rail card gives them the Related rows'
style (title, folder, no bullets).
**Design.** Dedupe in the route payload, not in `backlinks_for` (its `fetch_limit` prefix guarantee,
`graph.py:340-365`, serves MCP and CLI): `routes_links._backlink_payload` (`routes_links.py:43-59`)
collapses rows by document id, keeping the authored kind when any row is authored and listing the
distinct link texts. Each row needs the document's `vault_path` and `draft`, which `BacklinkRow` lacks
(`vault/graph.py:229-251`). **PR-M** adds both fields and fills them in both blocks: the authored rows
(`_BACKLINKS_SELECT`, `:83-87`) and the derived rows, which are built from `_derived_partners` →
`GraphNode(id, title, kind)` (`:381-399`, `:876-889`; the derived SELECT at `:127`), so `GraphNode` gains
the two columns too (growth record + ceiling trail hop for `vault/graph.py`). Both new fields default to
`None` on both dataclasses (`vault_path: str | None = None`, `draft: bool | None = None`): `None` means "not filled",
never "published", so a construction site that forgets them cannot pass a draft off as published, and a
route test fails if any shipped row has `draft` `None`. The existing serialisers keep projecting their
keys explicitly (`vault/graph_format.py:90` `to_json` writes `id`, `title`, `kind`; MCP's backlinks
projection in `mcp_server.py` names its keys), so neither field reaches `brain graph --format json` or
MCP; a test pins `to_json`'s node keys. PR-O only reads them. When two kept rows still share a title, the client
shows each one's parent folder as a muted suffix. Keep `counts` consistent with the deduped list
(`routes_links.py:120`).
**Rulings.** Dedupe by document (a reader asks "who links here", not "how many link rows"); disambiguate
same-title documents by folder rather than hiding either. Draft documents linking here keep appearing,
with the draft badge the tree uses (pre-existing behaviour of `backlinks_for`; nothing new disclosed).
**Acceptance.** One row per linking document; same-title documents distinguishable; counts match;
titles gate unchanged (`routes_links.py:95`).
**Tests.** Route: two link rows from one source → one entry; two documents with one title → two entries
with `vault_path`; strict lens unchanged. Browser: the folder suffix appears only on a title collision.
Keep `test_the_rail_shows_the_document_title_not_the_authored_link_text`
(`test_ui_browser_reading.py:563`).
**PR.** PR-O.

### U2-04. Raw ISO timestamps in the middle column

**Problem.** Rows show `YYYY-MM-DD` then `HH:MM:SS.ffffff+00:00` on a second line.
**Cause.** `_discovery_row` emits `display_date.isoformat()` of a `timestamptz`
(`ui/queries.py:463`, from `coalesce(d.doc_date, d.ingested_at)`, `:333,337`); `discovery.js:125` prints
it verbatim into `.disc-meta`, which has no `white-space` rule (`discovery.css:117-121`). The recent rail
and the tag view share `documentRow` (`discovery.js:146,209`). Search is already right
(`schemas.result_date`, `schemas.py:609-634`). The tree formats `Mon D` client-side (`tree.js:101-114`).
**Design.** Server: `_discovery_row` emits the date only, as `result_date` does. Client: one formatter,
`js/dates.js` `formatDay(iso)`, the tree's format (`Dec 9`), plus the year when it is not the current
year (`Dec 9, 2025`), rendered in `<time datetime="YYYY-MM-DD">`. Results, discovery, tree, related and
the graph card all use it; `tree.js`'s private formatter is replaced by it. The tree payload keeps its
full timestamp (`tree.js:180-181` sorts on it).
**Rulings.** Match the tree (the coordinator's instruction), not the old site's relative dates; one
formatter for the whole app.
**Acceptance.** No time-of-day or offset is visible anywhere in the UI; every date is one line.
**Tests.** Query: date-only. Node-executed unit test for `formatDay` (same year, other year, invalid →
empty). Browser: no `T`/`+00:00` text in any row.
**PR.** PR-M (foundations).

### U2-05. The Related rail

**Problems.** (a) Snippets are raw markdown (`##`, `**`, `- `, `_Source:_`, raw
`[[_ingested/manual/…|alias]]`), cut mid-word with no ellipsis, and overflow horizontally. (b) Daily
"Brain Brief" digests show as related to unrelated notes. (c) The old rail was compact: an icon per
type, a title, a 2-line clean snippet. (d) Some titles render as raw slugs (`cheatsheet-numbers`).
**Causes.**
- (a) `related.py:409` `snippet = _collapse_whitespace(raw_snippet)[:SNIPPET_LENGTH]`; the route flags
  truncation only against the config cap, which "does not fire" by default (`routes_related.py:48-50,77`),
  so `related.js:169` never adds "…". `.related-snippet` has no `overflow-wrap` (`related.css:78-83`) and
  `.inspector` has no `grid-template-columns` (`layout.css:49`), so its implicit `auto` column grows to a
  long token. **Search does not strip markdown either**: consolidation Q16's server-side snippet
  rendering was never built (`search.py:766-775` slices raw content; the ledger hides it with a 2-line
  clamp, `components.css:192-196`).
- (b) `brief.write_brief_to_vault` writes `daily/<YYYY>/<date>-brief.md` with `title: "Brain Brief ·
  <date>"`, `tags: [brief, daily]` (`brief.py:337-356`). Its docstring says it is "NOT ingested into
  Postgres" (`:340-342`); that is false, because vault sync walks every `.md` (`vault/sync.py:560-586`)
  and stores it as a vault note. Its body is a list of other titles, so it matches everything. Related
  candidates are filtered only on draft, path, self and confidentiality
  (`related_candidates.py:101-104,137-140`); People Hub pages are not excluded either.
- (d) Stored titles: markdown ingest uses the first heading else the file stem (`ingest/markdown.py:29`;
  likewise `text.py:11`, `pdf.py:247`, `docx.py:35`). A data shape, shown the same in every surface.

**Design.**
- (a) New pure module `src/brain/snippet_text.py`: `plain_snippet(markdown, max_chars) -> tuple[str,
  bool]` walks markdown-it's token stream (already a dependency): keeps inline text and code text, turns
  a wikilink into its alias (else the target's last segment), drops heading/list/emphasis/quote markers,
  collapses whitespace, cuts on a word boundary and appends "…" when it cut. `compute_related` **keeps** its
  `[:SNIPPET_LENGTH]` slice (`related.py:428`) for MCP's `snippet`, and gains two additive fields:
  `snippet_markdown` (the winning chunk with its line breaks, unsliced) and `content_type` (for the row
  icon). MCP `brain_related` lists its fields explicitly (`mcp_tools/related.py:136`), so neither reaches
  MCP; `routes_related` applies `plain_snippet(snippet_markdown, min(SNIPPET_LENGTH, snippet_max_chars))`
  and sends its "…" and `snippet_truncated` flag. *Amended in PR-O (#174):* the first design applied
  `plain_snippet` to the 240-char slice and added `snippet_truncated` to `compute_related`, but that slice
  is already whitespace-collapsed, so line-start markers (`## `, `- `) arrive mid-line and survive the
  markdown parse; the unsliced chunk keeps them at line starts. The search ledger adopts the
  same helper in `routes_search` (closing Q16): it **replaces `snippet` in place on the already-gated
  value** (never on refetched chunk content, never in a new field), and `_redact` still runs last, so a
  confidential hit under "titles shown, bodies withheld" keeps an empty snippet. Output is text, rendered
  with `textContent`.
- (b) One shared SQL fragment for **generated pages**, defined once in a new **core** module,
  `src/brain/generated_pages.py` (so `brain.related_candidates`, used by MCP, never imports
  the `brain.ui` package), parenthesised and written against `d.vault_path`, reused by
  `related_candidates.py` and the **shared base** `_DISCOVERABLE_ANY_SENSITIVITY` (`ui/queries.py:316-322`),
  so the strict `_DISCOVERABLE` and every permissive variant (`_RECENT_SQL_ANY`, `:351`; the tag reads,
  `:359`, `:444`) inherit it. Side effect, intended: the tag counts and the tag view lose tags that only
  generated pages carry (`brief`, `daily`). The fragment: `vault_path NOT LIKE 'people/%%'`, `vault_path <>
  'index.md'`, `NOT (generated_pages.DAILY_BRIEF_SQL)`, `NOT (brief_page.IS_REVIEW_PAGE_SQL)`,
  `vault_path <> 'daily/index.md'`. Weekly reviews match only the root-level
  `reviews/YYYY-Www.md` path. Since PR-M2, `DAILY_BRIEF_SQL` is
  `brief_page.IS_BRIEF_PAGE_SQL`, the anchored `daily/YYYY/YYYY-MM-DD-brief.md` (§0.6 item 8). Related candidates exclude generated pages
  inside the SQL, so `LIMIT CANDIDATE_LIMIT` still counts correctly. Because the candidates are shared, the
  exclusion also applies to MCP `brain_related`.
  `brain connect` has its own candidate SQL (`connect.py`, 1,089 lines, in the
  ceiling table) and is **out of scope** (§4). Fix the false docstring at `brief.py:340-342`.
- (c) Compact rows (the old `RelatedDocs`, `v0.3.0:quartz/components/RelatedDocs.tsx:19-34`,
  `quartz/styles/brain/_related_docs.scss:82-130`): a 2-column grid (icon 1.25rem, `minmax(0,1fr)`), the source
  icon from the one icon set, the display title (600 weight, one line, ellipsis), the snippet clamped to 2
  lines; the list scrolls within `max-height: 32vh`; up to 10 rows.
- (d) Display titles everywhere go through one pure function, `static/display_name.js`
  `displayTitle(title, vaultPath)`: strips a trailing `?query`; strips a known document extension (`.md
  .txt .pdf .docx .doc .pptx .xlsx .csv .png .jpg .jpeg .gif .webp .heic`); and when the title has no
  spaces, contains `-` or `_`, and equals the path's file stem, replaces the separators with spaces. A
  date-like stem, made only of digits and separators (`/^[\d_-]+$/`, such as a daily note's
  `2026-12-09`), is left as written, never turned into "2026 12 09": it is a date, not a slug. A stem
  with words in it, such as `2026-12-09-brief`, is still a slug and reads as words (PR-M design review,
  2026-12-24). Stored titles are never rewritten (U2-18's rule: no data change
  without an owner command).
**Rulings.** Plain-text snippets server-side (Q16's own ruling, finally implemented). Exclude generated
pages (digests, People Hub, home) from Related candidates rather than down-weighting: they relate to
everything by construction. Display-only title cleanup.
**Acceptance.** No markdown syntax, wikilink path or underscore emphasis in any snippet; every cut ends in
"…" at a word boundary; no horizontal overflow; no generated page among related candidates; slug titles
read as words.
**Tests.** Unit (`test_snippet_text.py`, 95% target): each markdown construct, wikilink alias and
fallback, word-boundary cut, no cut → no ellipsis. Candidate SQL: each generated-page shape excluded,
strict and permissive. Node: `displayTitle` cases (`tests/test_ui_display_name.py`), including an
ISO-date stem that stays as written (`2026-12-09`, `2026_12_09`), not "2026 12 09", while
`2026-12-09-brief` still reads as words (design review, 2026-12-24). Route: snippet plain and flagged;
update `test_ui_routes_related.py:295` (pins the old raw slice); `test_related_compute.py:215` needs no
change (the slice stays and its assertion is a substring). Browser: 2-line clamp, icon per source, no
overflow at 1280 rail width.
**PR.** `plain_snippet` and the generated-page fragment land in PR-M (foundations, shared by three
PRs); the Related rows and route in PR-O; the search ledger adopts `plain_snippet` in PR-P.

### U2-06. Stray grey "Notes" / "Related" lines above a huge "Linked from"

**Cause.** They are the note's own `## Notes` / `## Related` headings, listed by the outline: the block
order is `.note-head`, `.note-body`, `aside.marginalia` (breadcrumbs, then `nav.toc` with one muted link
per heading, `marginalia.js:203-226`, `marginalia.css:109-121`, then `nav.backlinks-rail` with
`h2.rail-heading` "Linked from", `marginalia.js:155-158`), then the graph, then related (`dom.js:44`).
"Linked from" is large because no rule targets `.marginalia .rail-heading`: `.rail-heading` is styled
only under `.related-rail` (`related.css:31-38`), so the h2 takes the browser's 1.5em.
**Design.** Superseded by the rail (U2-12/U2-13): each block becomes a rail card with one shared heading
style (`.rail-card > h2`, small caps-style uppercase 0.7rem, 600, `--ink-muted`), the outline gets its own
"Table of contents" heading, and the breadcrumbs move into the note header (U2-11).
**Acceptance.** Every rail block has a visible heading of one style; heading text from the note never
appears unlabelled.
**Tests.** Browser: the four rail headings share computed font-size/weight; the TOC block has a heading.
**Rulings.** Fold the fix into the rail-card style rather than patch the stray `h2`: every rail block gets one heading treatment.
**PR.** PR-N.

### U2-07. Home: the landing note, folder links, card grids

**Problems.** (a) `brain ui` opens on "Select a note from the vault, or search." The old site opened on
`index.md`. (b) Folder-style links in the home note (`_ingested/`, `daily/`, `tags/`) are dead.
(c) The old home rendered its sections ("Doors", "Topic clusters") as card grids; the new one renders
plain bullets. (d) The favicon 404 (moved to U2-01).
**Evidence.**
- (a) `index.html:161`, `inspector.js:147`; `boot()` opens a note only `if (state.selectedId)`
  (`main.js:302`). There is no path→id API, but `/api/tree` (already gated) carries every note's `path`
  and `id` (`ui/tree.py:25-45`) and has loaded before that line (`main.js:300`).
- (b) `render.py:184-208` `classify_link_kind`: tag (prefix or infix `tags/`), external, `_ingested/` →
  ingested, else wiki; `_render_link_open` (`:295-312`) keeps a relative href. A folder wikilink
  (`[[daily/]]`) resolves to nothing; a markdown folder link keeps `href="daily/"`. No click handler
  intercepts links in `.note-body`, so a click navigates the browser to `/daily/` and gets the app's JSON
  404; even `?id=` links reload the page.
- (c) **How v0.3.0 did it:** CSS only, keyed on the home page's slug: `v0.3.0:quartz/styles/brain/_home.scss:51-56`
  `body[data-slug="index"] article.popover-hint > ul, article > ul` turned every top-level list on the
  home page into a grid (1 → 2 cols at 768 px → 3 at 1024, `:61-74`); each `li` a card (`:77-98`) whose
  first `<a>` is the title, with `a::before { position:absolute; inset:0 }` making the card one target
  (`:111-126`). The icon was the emoji the owner typed before the link (`- 🧠 [[target|Label]] — …`); no
  code derived it. Folder links resolved to Quartz's generated folder and tag pages
  (`quartz.config.ts:276-277`).
**Design.**
- (a) After `loadTree`, with no `id` in the URL, open the note whose path is `index.md` **without
  writing history** (a `replaceState` variant of `openNote`, and without switching `body[data-view]` to
  "note" on narrow screens). No `index.md` → the inspector shows a designed welcome: "No home note yet.
  Create `index.md` at the top of your vault and it opens here." with the "+ New" action.
- (b) Links get real targets:
  - `render.py` (via a new module, `ui/render_links.py`, to keep `render.py` ≤800) classifies a
    wikilink or relative link ending in `/` as **folder** (`data-brain-link-kind="folder"`,
    `href="?folder=daily"`), `tags/` as the **tag index** (`href="?view=tags"`) and `tags/<t>` as a
    **tag** (`href="?tag=<t>"`). Hrefs are built by percent-encoding the value
    (`urllib.parse.quote(value, safe="")`) and then HTML-escaping the whole attribute; a link is classified
    folder or tag only when its target has no scheme, is not protocol-relative (`//`), and has passed
    `_scheme_is_allowed`. `render_links.py` also classifies a protocol-relative `//host/…` target as
    **external**: today `_scheme_is_allowed` accepts it as relative (`render.py:211-224`) and
    `classify_link_kind` falls through to `wiki` (`:184-208`), so an ingested email could dress an
    off-site link as an internal one. (Scheme case is already handled: `_starts_with_any` lowercases,
    `:155-158`, pinned by `test_ui_render_link_kinds.py:66-67`.) Folders are **never resolved server-side** (an existence check against ungated
    `documents` would reveal a folder holding only confidential or draft notes): the folder view, built
    from the already-gated tree, says "No notes in this folder" when empty. Other unresolved wikilinks keep
    today's rendering, `<a class="wikilink wikilink--unresolved">` with no `href` (`render.py:285-289`).
  - `js/links.js` delegates clicks in `.note-body`, acting only on same-origin, same-path URLs: `?id=`
    (accepted only if it looks like a UUID or hex prefix, and encoded in the fetch) → `openNote` (no
    reload); `?folder=` → sets `state.folder`, which the ledger's **folder view** renders (notes under
    that path from the gated tree data, newest first, drafts with the tree's draft badge; PR-P) and the
    tree reveals and expands (PR-Q); `?tag=` → the existing **tag filter** (the `tag` URL key,
    `store.js:19`); `?view=tags` → `requestUi("tag-picker")`, a small request channel PR-N adds to
    `store.js`, which PR-P's filter row answers by opening the tag picker (`requestUi` accepts only names
    from a frozen set, today just `"tag-picker"`, keeps handlers in a `Map`, and carries no payload;
    `links.js` ignores every other `view` value and never passes a URL value to it). Setting the tag
    filter from a link or a header chip is a plain `dispatch` of `filters.tag`; PR-N's `filters.js`
    subscribes to the store and re-seeds its controls from state on every dispatch (today they are
    seeded only at boot and on popstate, `seedControls`, `main.js:139-144`), so PR-R never touches the
    filter code. Values from the URL reach the
    page only through `textContent`. `folder` joins the URL's navigational params (`store.js`, added by
    PR-N), so Back works and the view is shareable. The handler only sets state; the folder view itself
    renders in the ledger (`js/folder_view.js`, PR-P); the tree's reveal is PR-Q's.
- (c) **Card lists** — the old home page's sections (in the owner's words "Doors", "Topic clusters", "How to
  find things", "Authoring") rendered as card grids; the new UI renders plain bullets. One generic
  mechanism, `ui/render_cards.py` (a markdown-it core rule, called from `build_renderer` with one line,
  since `render.py` is at 799):
  - **Where it applies:** to every top-level bullet list of the **home note** (`index.md` — exactly the
    old scope, `body[data-slug="index"] article > ul`), and to every top-level bullet list of any
    **vault-tier** note whose frontmatter `cssclasses` contains `cards` (Obsidian's own per-note class
    property, so the same note looks alike in Obsidian with a snippet and here). Ingested content is
    untrusted and never opts in. The `cssclasses` value is only compared, never written into markup.
    The decision is made in `notes_service.py` (`:253-257`, the only caller of `render_markdown`, owned
    by PR-R), which knows the path, tier and frontmatter, and passes `cards: bool` to `render_markdown`. Nowhere else: an ordinary note's
    "**Decision** — text" list must stay a list.
  - **Item anatomy**, parsed from the item's first paragraph tokens: an optional leading emoji
    (a leading run of code points whose `unicodedata.category` is `So` or `Sk`, joined by ZWJ (U+200D) or
    followed by VS16 (U+FE0F); no new dependency) → `card-icon`; then a **lead** — a link
    (wiki or markdown), **bold** text, or `code`, else the text before the first separator → `card-title`;
    then an optional separator (`—`, `–`, ` - `, `:`) and the rest → `card-desc`. Nested lists and further
    paragraphs inside the item render below as card content.
  - **Link cards vs static cards:** when the lead is a link, the card is that link stretched over the card
    (`::after { inset: 0 }`, the old technique, `v0.3.0:quartz/styles/brain/_home.scss:111-126`), one tab stop, designed
    hover / `:focus-within` / active; any other links inside it sit above the stretch (`z-index: 1`, as
    the old tag chips did). When the lead is not a link, the card is **static**: no pointer cursor, no
    hover lift — the old site gave such cards a pointer with no target, a defect not ported.
  - Built from markdown-it `Token` objects (no raw HTML; `html: False` unchanged), through the single
    sink; titles and descriptions stay text.
  - CSS (`note.css`): a container-query grid on the note column, 1 / 2 / 3 columns below 30rem / 30-48rem /
    at or above 48rem (the old 1/2/3 at 768/1024 viewport, re-expressed against the column because the
    rail and ledger take viewport width); cards on `--paper-raised`, hairline, `--radius`, `--s-4`
    padding; the icon at 1.5rem in its own row; title in Newsreader 600; description `--ink-muted`,
    clamped to 3 lines.
**Rulings.** Landing = `index.md`, history untouched; no-home fallback is a designed welcome, not a
random note. Folder links open a folder view in the ledger and reveal the folder in the tree (the old
folder pages' job, without a second page type). Card scope = the home note (the old behaviour, so all
four sections become cards with no edit to the owner's file) plus an opt-in through Obsidian's standard
`cssclasses: [cards]`; not pattern-matched across every note (false positives in meeting notes). Icons
come only from the owner's own emoji. "Topic clusters" stays owner-authored: it is the owner's
curation, and generating it from hubs would overwrite their words.
**Acceptance.** Fresh load with no `?id` shows the home note, Back does not return to an empty page;
every folder/tag link in a note does something visible; no relative link navigates the browser away;
on the home note every top-level list renders as 1/2/3-column cards with the owner's emoji (link
cards one tab stop each, static cards inert); the same list in an ordinary note is unchanged unless the
note opts in.
**Tests.** Unit (`test_ui_render_cards.py`, `test_ui_render_links.py`): home vs opt-in vs ordinary note,
link / bold / code / plain leads, emoji optional (ZWJ sequence), separator variants, nested content, XSS strings in titles/descriptions stay text, the
link-kind table extended (`test_ui_render_link_kinds.py`). Browser: landing, Back, each link kind,
a followed folder link sets the folder state (the folder view's listing is tested in PR-P, U2-16's
ledger), card grid columns at three widths, keyboard focus on a card (one tab stop per link card, none on
a static card), no navigation away.
**PR.** PR-R.

### U2-08. Tags: the tag wall and the tag filter

**Problems.** The middle column's "TAGS" section is an alphabetical wall of ~300 identical chips; the
Tag filter is a native select holding every tag; scrolled rows hide under the filter bar.
**Causes.** Caption `discovery.js:173-174`; order `ORDER BY t` (`queries.py:438,447`); no limit anywhere
(`browseable_tag_counts` `min_doc_count=1`, `:615`; route `routes_discovery.py:103-109`; loop
`discovery.js:175-187`); identical chip style (`discovery.css:135-149`). The filter: `fillSelect`
appends one option per tag (`main.js:72-88`) from `_TAG_COUNTS_SQL` (`queries.py:411-418`, no limit),
inside a `9rem` cap (`components.css:145-150`). The search response's match-scoped facets are never read
(`routes_search.py:144,165`; the "UI prefers those" docstring at `routes_meta.py:127-130` is false).
Hidden rows: `.search-head` is sticky with a variable height (`components.css:121-126`) and `.ledger` has
no `scroll-padding-top`. Side bug: `.disc-row:last-child` (`discovery.css:91`) matches every row, so the
recent list has no separators.
**Design.** One shared **picker** component, `js/picker.js` (created in PR-M, §0.3 gate 3; APG combobox + listbox, single or
multi-select): a button showing the current value; a popover with a filter input ("Filter tags…"), the
options sorted by count descending with the count right-aligned in mono, a scroll-contained list
(`max-height: min(60vh, 24rem)`), keyboard (type to filter, arrows, Enter, Escape), and an empty
"No tags match" state. The Tag filter uses it; after a search it refills from the response's facets so
the counts describe the results. The middle column's tag block is U2-16's "Top tags". Fix the
separator selector and add `scroll-padding-top` from a measured `--search-head-h`.
**Rulings.** One picker for tags, source and type (U2-09) rather than three widgets; counts kept;
top tags first.
**Acceptance.** The Tag filter opens a searchable, contained list; no tag wall anywhere; no row ever
hidden under the filter bar by keyboard navigation.
**Tests.** Browser: filter narrows, keyboard path, scroll containment, counts sorted, facets refill after
a search, separators present; the URL `tag` param still round-trips (`main.js:67-70` `FILTERS`).
**Amendment (owner, 2026-12-24, §0.6 item 2): every filter picker is searchable.** The Source, Type and
Tag pickers (`#f-source`, `#f-type`, `#f-tag`) each have a filter input that is **always present**
(never hidden below some option count), with the placeholders "Filter sources…", "Filter types…" and
"Filter tags…"; typing narrows the options as you type; when nothing matches, the list shows "No sources
match", "No types match" or "No tags match". The owner called out Tags ("way too many values").
*Ruling:* the always-on input is for these three Notes pickers only; every other picker (Ingest, Agent)
keeps the automatic threshold, a filter input above 8 options. The three selects declare it in markup
with `data-filter-noun="sources"`, `"types"` and `"tags"`; `picker.js` (PR-M) then always shows the
filter and ignores `config.filter`; PR-P configures the three pickers and keeps the attribute. With a
query, Enter chooses the first match, never the pinned reset row.
*Acceptance:* each of the three pickers opens with its filter input focused or focusable, typing
narrows its list, and a non-matching string shows its "No … match" state.
*Test (browser, `tests/test_ui_browser_filter_search.py`, added in PR-M with the picker and kept green
by PR-P; shown to fail before the change):* for Source, Type and Tag in turn, open the
picker, assert the filter input is present with its placeholder, type a synthetic substring and
assert only matching options remain, then type a string that matches nothing and assert the empty
state's text; with a query, Enter picks the first match.
**PR.** PR-P (the generic always-on filter input lands in PR-M's `picker.js`).

### U2-09. The filter bar

**Problem.** Two unlabelled native date inputs (`mm/dd/yyyy`) wrap onto their own row.
**Cause.** `.filters` wraps with `max-width: 9rem` per control and 11px mono (`components.css:141-150`)
inside a ledger of at most 480 px (`clamp(21rem, 27vw, 30rem)`, `tokens.css:120`), so the dates (`index.html:120-121`, `aria-label`
only) fall to a second row.
**Design.** One row: **Source**, **Type**, **Tag** pickers (U2-08; each searchable per U2-08's
amendment) and a **Date** button. The Date
button opens `js/date_range.js`, a designed popover with **no native date input**:
- presets first ("Past week", "Past month", "Past 3 months", "Past year", "Any time");
- two labelled text fields, "From" and "To" (`<label>` visible, `inputmode="numeric"`, placeholder
  `YYYY-MM-DD`, parsed and validated on blur: an invalid or reversed range shows an inline error and is
  not applied);
- a month grid per the APG Date Picker Dialog pattern (`role="grid"`, arrows by day, PageUp/PageDown by
  month, Home/End by week, Enter picks, the first pick sets From and the second To, Escape closes and
  returns focus), with today, the range and the hovered day drawn from tokens;
- Clear and Apply.
The button shows the active range ("Since Nov 1", "Nov 1 – Dec 9") or "Date". Active filters show as
removable chips under the row only when set.
**Rulings.** A hand-built range picker, because the gate bans native date inputs (the coordinator's
"no native selects or date inputs"); typed fields stay, so keyboard users never need the grid; presets
first because they are what a "since" filter is mostly used for.
**Acceptance.** The bar is one row at every ledger width ≥21rem; every control has a visible label or
value; the URL `after`/`before` params round-trip.
**Tests.** Node: `date_range` parse/validate (valid, invalid, reversed, leap day). Browser: one row at
1280 and 1920 (bounding boxes share a top), labels, presets set the params, typed range applies, grid
keyboard path (arrows, PageUp/PageDown, Enter, Escape returns focus), Clear clears, no
`input[type=date]` in the DOM.
**Design note (PR-M design review, 2026-12-25).** At 1024 px and below the picker buttons are 44 px tall
but the native date fields only about 22 px, so the row is uneven. In PR-P every control in the row (the
three picker buttons and the Date button) has the same height, at least 44 px; browser test at 375, 768
and 1024: the controls' bounding-box heights are equal.
**PR.** PR-P.

### U2-10. The tree: raw names, wrapping, clipped highlight, attachment-text folders

**Problems.** Entries like `10300?size=medium` and long filenames with extensions wrapping onto 2-3
lines with ragged indentation; one folder of ~116 attachment-text items swamps the tree with "Show
ingested" off; the selected row's highlight and focus ring overrun and are clipped on the right.
**Causes.**
- Names: the tree shows `documents.title` (`ui/tree.py:151`, the file name when it has none), which is whatever frontmatter `title` the
  sync read (`vault/sync.py:628-630`).
- Wrapping/clipping: `.tree-label` is full-width `flex` (`components.css:97-104`); the title span has no
  `min-width: 0` or `overflow-wrap`, so an unbreakable name overflows the selection background; `.rail`
  is `overflow-y: auto` (`layout.css:35`), which makes `overflow-x` auto too; the global focus ring
  (`base.css:45-49`, offset 2px) is clipped at the rail's edge and under the sticky `.rail-head`. Each
  level adds `padding-left: var(--s-3)` (`components.css:95,116`) and a wrapped title aligns after the
  day prefix (`tree.js:382-386`).
- The folder: "Show ingested" prunes on `tier === "ingested"` (`tree.js:148-165`), and vault sync makes
  **every** `.md` outside `_ingested/` a vault-tier note (`vault/sync.py:582`); only `_templates/`,
  `_attachments/` and dot-directories are skipped (`:551-580`). None of brain's own ingesters writes such
  notes into an ordinary folder (Gmail attachment text becomes sections of the email,
  `ingest/attachment_text.py:240`; mirrors go under `_ingested/`), so these are vault files written by
  another tool into the owner's vault.
**Design.**
- Labels go through `displayTitle` (U2-05) and render on **one line with an ellipsis**
  (`min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap` on the title span),
  with the full title in the row's `title` attribute **only when it is truncated** (measured on render
  and on resize). Focus rings on tree rows are inset (`outline-offset: -2px`, as `.disc-row` does,
  `discovery.css:95-98`); `.rail { overflow-x: hidden }`.
- **Correction from the U2-15 audit:** folders already start collapsed (`state.expanded` begins empty,
  `store.js:33,129`) and already carry count badges (`vault_count`, `tree.js:122-143`). The missing piece:
  with a note open inside a collapsed folder, the note is never revealed and the roving tab stop lands
  on the collapsed folder. Fix: opening a note expands its ancestor folders (persisted like any other
  expansion), scrolls its row into view, and makes it the roving tab stop. A folder whose name starts
  with `_` shows without the underscore (`_ingested` → "ingested"); the path is unchanged.
- No heuristic hides the owner's vault files. The tree's existing exclusion rules stay as they are.
- **Keyboard (follow-up, 2026-12-25):** Space does what Enter does (the APG tree's "Enter or Space"): it opens the focused note or toggles the focused folder, at every width, and a held Space opens once. Where the tree is a column (≥1600 px) focus stays on the tree item, so the arrows and Space step through notes; in the drawer, opening a note closes it, as Enter does. (Ruling, design review of #188: an earlier draft left Space at its default in the drawer, where it scrolled the focused row out of sight.)
**Rulings.** Truncate, not hanging-indent wrap (a scannable tree needs one row per item; the tooltip and
⌘P recover the full title). Do not invent a tier for files brain did not write: the existing badge
and collapsed default already keep a large folder to one row; revealing the open note fixes the rest.
Folder names are the owner's own and show as stored, except that a leading `_` is dropped, with no other change of
case or spelling (`_ingested` → "ingested"); the large attachment-text folder gets no special name and stays in the default tree. The
tree also reveals and expands the folder in `state.folder` when a folder link is followed (U2-07). If the owner names the tool, a
path-based rule can follow as its own ticket.
**Acceptance.** Every tree row is one line; no row, highlight or focus ring is clipped or overflows; no
`?query` or extension in a label; a large folder is one collapsed row with a count.
**Tests.** Node: `displayTitle`. Browser: the open note revealed inside a collapsed folder; a followed
folder link reveals that folder; `_ingested` shows as "ingested"; one-line rows (height equal across a long and short title),
`title` attribute only on truncated rows, rail `scrollWidth <= clientWidth`, focus ring inside the rail;
the existing collapsed default and count badges stay green.
**PR.** PR-Q.

### U2-11. The note header meta line

**Problem.** It shows the raw path, then "type note · vault · vault", then tags as `[tag] [tag]`, and a
"Published" button that reads as either a state or an action.
**Causes.** All in `inspector.js`: the path `:217`; the template `type ${content_type} · ${tier} ·
${source_kind}` `:218-220`, where a vault note's `source_kind` is the substituted `"vault"`
(`notes_service.py:76,129-137,175`, deliberate since UI-07 and pinned by
`tests/test_ui_browser_copy_path.py:307`); tags `:221`; the button `:197-200`, which posts
`{draft: !note.draft}` (`:333-343` → `notes_service.set_draft`, `:585-604`).
**Date shown.** The note payload carries only `ingested_at` (`notes_service.py:177`), which vault sync
resets on every update (`vault/sync.py:1493`). **PR-M** adds `doc_date` to `brain.queries.fetch_document`'s
row; PR-R's payload ships `date = coalesce(doc_date, ingested_at)`, the same date every listing row shows.
**Design.** The header becomes: a **folder breadcrumb** (each segment a link to the folder view,
U2-07; the file name is not repeated, the title is), then one meta line `Note · Vault · Dec 9`
(content type, tier, date; the source only when it differs from the tier, with its icon), then **tags
as chips** that apply the tag filter on click. The draft control becomes a labelled switch, "Draft",
`role="switch"` with `aria-checked`, and a one-line hint when on ("Hidden from Recent, Related and the
graph"). Copy-path stays as an icon button with its existing behaviour.
**Move.** The bare `prompt(` in `moveNote` (`inspector.js:344-355`) becomes a `<dialog>` built in JS by a
new `js/move_dialog.js` (PR-R does not edit `index.html`): heading "Move note", a folder picker
(`picker.js`, listing the folders of the gated tree data, plus a "New folder…" text field), Cancel and
Move. Escape and Cancel close it and return focus to the Move button; a server error stays inside the
dialog as text; success closes it, toasts "Moved", reopens the note and bumps the corpus revision. The
header itself moves to a new `js/note_header.js`, so `inspector.js` (625 lines) stays under 800.
**Rulings.** Show the source only when it adds information; a switch, not a stateful-label button. Move
is a dialog with a picker, not a free-text prompt: a typed path is how notes end up in misspelled
folders, and the picker lists only folders the reader can already see.
**Acceptance.** No repeated tier, no bracket tags, no raw path; the draft control's state is unambiguous
to sight and to a screen reader. Move never uses a browser prompt: the dialog lists only folders the
reader can already see, Escape and Cancel return focus to the Move button, and a server error stays in
the dialog. At 320 and 375 px the folder breadcrumb never starts a line with a separator: each "/" stays
on the line of the segment before it (the separator is part of that segment's non-breaking unit), and a
path too long for the header truncates its middle segments with "…" rather than wrapping (the PR-W
design review found today's breadcrumb wrapping with a leading "/" at 375). A single segment wider than
the header still wraps inside itself (`overflow-wrap: anywhere`, from PR-W; U2-34's long-token guard).
**Tests.** Browser: at 320 and 375, with a synthetic note four folders deep, no breadcrumb line starts
with a separator (each separator's box shares a line with the segment before it) and the breadcrumb is
one line; with synthetic segment names long enough to overflow the header at 320 and 375, the rendered
breadcrumb contains "…" in place of a middle segment while the first and last segments render in full;
meta text for a vault note and an ingested note; tag chip click sets the filter; switch semantics;
update `test_ui_browser_copy_path.py:307`. Move: open, pick a folder, move, focus returns to the Move
button; Escape closes without a request; a 4xx keeps the dialog open with its message; no `prompt` call
(the guard's marker removed). `test_ui_note_source_kind.py` (payload) stays.
**PR.** PR-R.

### U2-12. The page layout and the right rail

**Problems.** The body is ~480 px with ~1,000 px empty to its right at wide widths; elsewhere content
overflows the right edge; Related, Linked from, the graph and the outline sit **below** the note ("Why
are the Related and Linked From at the bottom of the page?"); soft line breaks collapse
("Role: … Team: … Org: …" runs into one paragraph). The owner wants the old site's right column back,
and its show/hide button.
**Causes.**
- Width: the shell is `var(--rail-w) var(--ledger-w) 1fr` (`layout.css:15`), rail and ledger cap at
  320/480 px (`tokens.css:119-120`), and `.note-body` is `max-width: var(--measure)` = 48ch ≈ 489 px
  (`tokens.css:112`, `components.css:262-267`), left-aligned. There is no breakpoint above 1100 px.
- Overflow: `.inspector` sets only `grid-template-rows: auto 1fr` (`layout.css:49`), so its one implicit
  `auto` column takes the min-content of its widest child; `.related-rail`, `.marginalia`,
  `.frontmatter`, `.note-title` and `.note-body` lack `overflow-wrap`/`min-width: 0`; `.result`'s `1fr`
  is `minmax(auto,1fr)` (`components.css:177-191`).
- Stacking: `graph.js:6-12` ("PLACED AFTER THE NOTE in `#inspector`") — the inspector grid's two rows
  belong to the head and the body, so every block lands on implicit rows below; `dom.js:44`
  (`INSPECTOR_BLOCKS = ["marginalia","local-graph","related-rail"]`) and `placeInspectorBlock`
  (`dom.js:51-63`) insert them as direct children of `#inspector`.
- Soft breaks: `build_renderer` uses `MarkdownIt("commonmark", {"html": False, …})` (`render.py:651-661`)
  with no `breaks`, so a single newline is a space.
- Side bug: `thread.js:124-126` inserts `.thread-filter` before `.note-body` directly in `#inspector`,
  taking the `1fr` row.
- ⌘B does nothing at ≥1100 px (`.rail.is-open` matters only inside the 1100 px query,
  `components.css:539`).
**The old right column** (`v0.3.0:quartz.layout.ts:119-288`, confirmed in the served DOM): top to bottom
**Graph** (local, depth 1, `:125-277`), **Table of Contents** (`:285`, deliberately above Related so a
long list cannot squash it, `:278-284`), **Related** (`:286`), **Backlinks** (`:287`). Side panels 320 px;
desktop grid `320px auto 320px` at ≥1200 px; the right column is sticky and scrolls as a whole
(`v0.3.0:quartz/styles/brain/_sidebar.scss:393-468`); every block `flex: 0 0 auto`; TOC capped at 40vh; blocks are
cards. Graph, Related and Backlinks were not collapsible; the TOC was, starting expanded and not saved.
The show/hide button was stock Quartz `ReaderMode` (`quartz.layout.ts:114`): a book icon, 32×32, beside
the theme toggle; it faded **both** side panels to `opacity: 0` (hover revealed them), kept the columns'
width, had no shortcut and was not persisted.
**Design.**
- **Grid.** `.shell` gets named areas and the four-column layout of gate 1: `tree | ledger | note |
  aside` at ≥1600 px; `ledger | note | aside` at 1280-1599 (tree a drawer); `ledger | note` at 781-1279
  (tree and aside drawers); one view at ≤780. `--rail-w` 15-20rem, `--ledger-w` 21-28rem,
  `--aside-w` 18-20rem.
- **The note column.** `.inspector { grid-template-columns: minmax(0, 1fr) }`; the head, the body and
  every other block of the note view **fill the column** (U2-34, the owner's ruling of 2026-12-24, which
  supersedes draft 6's "centred at a 60ch `--measure`"; `--measure` keeps its 48ch for Ingest and
  Agent). `overflow-wrap: anywhere; min-width: 0` on the text blocks (`.note-title`, `.note-body`,
  `.frontmatter` and every rail card), never on tables, which keep `overflow-wrap: normal` and scroll in
  their own box; `pre` never wraps (`white-space: pre`) and scrolls (`overflow-x: auto`) (U2-34);
  `.result { grid-template-columns: var(--gutter-w) minmax(0,1fr) }`.
- **The right rail.** A new `<aside class="note-aside" aria-label="About this note">`, a sibling of
  `#inspector` inside the note area (not inside the inspector's grid). `placeInspectorBlock` takes the
  aside as its host. Today the TOC and Linked from are **one** block: `renderMarginalia` builds
  `aside.marginalia` with the breadcrumbs and TOC (`marginalia.js:120-126`) and appends the backlinks into
  the same aside (`:150-152`); PR-N splits it into two blocks (`toc` and `backlinks`, the latter moved to a
  new `js/backlinks.js`, behaviour unchanged) so that `INSPECTOR_BLOCKS` becomes the rail order **Graph
  view, Table of contents, Related,
  Linked from** (the old order, Backlinks at the bottom as before). It is `position: sticky; top: 0;
  height: calc(100dvh - topbar)`, scrolls as a whole with `overscroll-behavior: contain`; each block is a
  `.rail-card` (hairline border, `--paper-raised`, `--radius`, `--s-3` padding, the shared heading
  style). Collapse, mirroring the old site: the TOC is collapsible (a disclosure button with
  `aria-expanded`, starts expanded, not persisted); Graph view, Related and Linked from are not; TOC
  `max-height: 40vh` and Related's list `32vh` scroll inside their cards. The renderer still wipes and
  redraws per dispatch; the aside's children are what `renderGraph`, `renderMarginalia`, `renderRelated`
  and the TOC redraw. `check_resize_is_not_inert`'s host-append count
  (`check_resize_is_not_inert`, `tests/test_ui_static_behaviour.py:761` onward) is updated with the reason.
- **Below 1280 px** the aside is a right-hand drawer opened by the same toggle; **at ≤780** it is a
  full-width drawer, and a note's blocks are also reachable there (nothing stacks under the body any
  more, so there is one place to find them at every width).
- **The rail toggle.** A top-bar icon button (Lucide `panel-right`) beside the theme toggle,
  `aria-pressed`, `aria-controls="note-aside"`, label "Show or hide the side panel (⌘\\)", a visible
  pressed state. Shortcut **⌘\\ / Ctrl+\\** (unbound in Chrome, Firefox and Safari; ⌘⇧B is Chrome's
  bookmarks bar; Option-combinations change `event.key` on macOS). State persisted in `localStorage`
  `brain-ui-aside` (`"shown"|"hidden"`, a UI preference, no note data). Hidden at ≥1280: the column is
  removed and the note column, and the body with it, widens into the freed space. Below 1280 the button
  opens and closes the
  drawer instead. **⌘B becomes symmetric**: it hides and shows the tree column at every width,
  persisted as `brain-ui-tree`.
- **Soft line breaks.** `breaks: True` in `build_renderer`, for every note. It makes markdown-it emit its
  own fixed `<br>` for a soft break; `html: False` still escapes raw tags; the one sink is unchanged.
- Fix the thread-filter placement (into `.note-head`).
**Rulings.**
- Rail order and collapse **mirror v0.3.0** (Graph, TOC, Related, Backlinks; only the TOC collapses),
  with Linked from styled as the other cards. Cards use a hairline and a raised ground, not the old
  `--shadow-sm` (this app's rule: shadows only on modals).
- The toggle hides **only the right rail** (the owner's description), is **persisted** and has a
  **shortcut** — deliberate departures from stock ReaderMode, which hid both rails, transiently.
- Breakpoints as gate 1; four columns need ≥1600 px because this app has a ledger the old site did not.
- *Superseded by the owner (U2-34):* draft 6 ruled the body centred at a 60ch `--measure`. The owner's
  review at 2560 px asked for the body to fill the window; the note view now has no measure cap.
- `breaks: True` everywhere, matching Obsidian's default rendering of the owner's own notes; hard-wrapped
  prose renders with breaks there too, so the two agree.
**Acceptance.**
1. At 1280, 1440, 1920 and 2560 px with a note open, **Graph view, Table of contents, Related and Linked from
   are all visible in the right rail without scrolling the page**, beside the body (top of the rail
   within the first viewport; the rail's own scroll reaches the rest).
2. The note body fills the note column at every gate-1 width (U2-34); at 1280 px and wider, with the rail
   hidden, it widens into the freed space (below 1280 the rail is a drawer and frees nothing).
3. No horizontal overflow on any surface at any gate-1 width.
4. The toggle and ⌘\\ hide and show the rail, persist across reload, and open the drawer below 1280;
   ⌘B hides the tree at every width.
5. A single newline in a paragraph renders as a line break.
**Tests.** Static: `INSPECTOR_BLOCKS` order; the shortcut table has no clash (`keys.js:11-27`,
`palette.js:182`); render test for `breaks`. Browser (`test_ui_browser_layout.py`): column counts and
positions at all eight widths; rail-above-the-fold assertion at 1280/1440/1920/2560; overflow at all widths
and both themes; toggle, shortcut, persistence, `aria-pressed`, drawer focus return; ⌘B (TOC collapse is tested in PR-O, U2-13);
`test_ui_browser_inspector_blocks.py`, `test_ui_browser_reading.py:313-480`, `test_ui_browser_related.py`
(`:421`, `:461`, `:487`) and `tests/ui_graph_harness.py`'s `CANONICAL_BLOCKS` (`:344`) updated to the rail
order and the split marginalia; and `tests/test_ui_browser_note_fill.py`, the U2-34 width, long-token
and table tests, kept green.
**PR.** PR-N (the layout shell: grid, aside, rail cards, toggle, ⌘B, overflow, `breaks`; it keeps
U2-34's full-width body, from PR-W, and its guard and tests green on the new grid). The
blocks inside the rail are filled by PR-O (TOC, Related, Linked from) and PR-U (Graph view card); until
PR-U merges the current local graph sits in the Graph view slot.

### U2-13. The outline becomes the rail's Table of contents

**Problem.** The heading outline renders below the body under a "<folder> <filename.md>" label; the
active-heading highlight overruns the column; indentation and left-bar markers are inconsistent.
**Causes.** Headings come from `render.extract_headings` (`render.py:738`) and `marginalia.renderToc`
(`marginalia.js:203-226`). The label is the breadcrumbs, path segments including the `.md` leaf
(`marginalia.js:93-95,194-201`), separated by a `--rule`-coloured slash that is nearly invisible
(`marginalia.css:60-64`). The active link is `display: block` with a background and left border
(`marginalia.css:109-121,139-143`), so a short heading paints a full-width bar; indentation is
`calc((level-2) * --s-3)` (`:93-107`), which clamps level 1 to level 2's; the bar sits on each indented
`<a>`, so it steps inward per level.
**Design.** The rail's "Table of contents" card (U2-12), mirroring the old component: a disclosure
header (`aria-expanded`, a chevron that rotates under no-preference motion), an `ol` whose **single**
rail line is a left border on the list, indentation `max(0, level - minLevel) * 0.75rem`, links
`width: fit-content; max-width: 100%`, wrapping with `overflow-wrap: anywhere`. The **current section**
(the last heading whose top is above 30% of the note scroller's height, tracked with an
`IntersectionObserver`) is highlighted with `--accent` text and a 2px accent mark on the rail line at
that row; nothing else changes. Clicking scrolls the body (as today) and moves focus to the heading.
Breadcrumbs leave the outline (they go to the header, U2-11).
**Rulings.** "Current section" highlight (the coordinator's wording), not the old "read so far" fading;
TOC not persisted (mirror).
**Acceptance.** The outline is only in the rail; indentation is monotone in level; the highlight never
exceeds its text; one current section at a time.
**Tests.** Browser: geometry (highlight width ≤ link text width + padding), current section changes on
scroll, collapse, click scroll; port `test_ui_browser_reading.py`'s TOC cases.
**PR.** PR-O (rail content; the empty rail and its card styles come from PR-N).

### U2-14. "Recently captured"

**Problems.** Raw timestamps (U2-04); titles keep extensions ("Kickoff (1).docx"); every vault row has
the same sprout; digests dominate.
**Causes.** `sourceIconFor` falls back to the vault sprout for a null `source_kind`, which every vault
note has (LEFT JOIN, `queries.py:337-340,451-464`; `discovery.js:50-63`). The title is stored verbatim
(`queries.py:337`); extensions come from caller-supplied titles (`ingest-stdin --title`, MCP capture).
Ordering is `coalesce(doc_date, ingested_at) DESC` (`queries.py:333,344`), and vault sync sets
`ingested_at = NOW()` on every update (`vault/sync.py:1493`), so each regenerated brief jumps to the top;
`_DISCOVERABLE` excludes only `index.md` and `people/%` (`:316-321`).
**Design.** The discovery rows carry no `content_type` (`_DISCOVERY_SELECT`, `ui/queries.py:337-341`;
`_discovery_row`, `:457-464`): **PR-M** adds it. Rows: type icon from the one set (by source kind, and for vault notes by content type:
note, daily, meeting, person), `displayTitle`, `formatDay`. Generated pages are excluded by the shared
fragment (U2-05(b)), and **daily briefs are grouped**: one pinned first row, "Daily brief · Dec 9", for the newest brief (a separate one-row read, landing in PR-M and shipped on the existing `/api/recent`
(`routes_discovery.py`, PR-P) as a `brief` field, so no new route, built from `_DISCOVERABLE_ANY_SENSITIVITY`'s
base predicates — the literal `d.draft = FALSE`, `vault_path IS NOT NULL`, `ingested_at IS NOT NULL` —
plus `generated_pages.DAILY_BRIEF_SQL` (= `brief_page.IS_BRIEF_PAGE_SQL`, the anchored
`daily/YYYY/YYYY-MM-DD-brief.md`, since PR-M2) and the strict/permissive sensitivity variant chosen by
`strict = not ctx.serve_confidential_titles`; an F6 audit row records it), linking to it, with "All
briefs" opening the `daily/` folder view.
**Rulings.** Group, not interleave: the newest brief is useful, the history belongs to its folder.
Vault-edit recency stays (an edited note is legitimately recent).
**Acceptance.** At most one brief row; no extension in a title; icons vary by type; one-line dates.
**Tests.** Query: generated pages excluded; the newest-brief read skips a newer draft brief and a newer
confidential brief (strict) in favour of the newest browseable one. Browser: one brief row, icons per
type, no extensions.
**PR.** PR-P.

### U2-16. The middle column, redesigned

**Problem.** "It looks very sloppy, Tags looks messy." It stacks: search, three native selects, two
unlabelled dates, "Recently captured" (raw dates, one icon, digest-dominated), then a wall of ~300 tags
captioned "Counts are the documents you can browse to."
**Evidence.** `index.html:108-158` (`.ledger`, sticky `.search-head` `:109-131`, `#discovery` `:139`,
`#results` `:140`, `#pager` `:153-157`); states: discovery "Loading…" (`discovery.js:141,156`), "Nothing
captured yet." (`:143`), "No tags yet." (`:161`), "Could not load the recent rail." (`:226-228,262`);
search "searching…" (`results.js:46`), errors (`:49`), meta (`:65,77`), no results
(`ledger_status.js:40-55`).
**Design.** One purpose: **find a note.** Top to bottom:
1. Search field (Lucide `search` icon, the `⌘K` hint as a styled `kbd`).
2. The filter row (U2-09) and removable active-filter chips.
3. The main list: results when searching; otherwise **Recent** (U2-14). Rows: type icon, display title,
   one-line snippet or folder, `formatDay` in the mono gutter.
4. **Top tags** (idle only): the 15 most-used tags as compact chips in two weights (the top third
   heavier), each with its count, then "All tags…" opening the picker (U2-08). The caption is removed.
States are designed: loading is a 3-row skeleton (no layout shift), empty corpus gives one sentence and
the "+ New" / Ingest actions, no results gives the query, the active filters as removable chips and
"Clear filters", errors give the reason and a Retry button. Audit detail: the no-results row today has no
padding (`components.css:209`) and says "Try fewer filters" even when none is set (`ledger_status.js:55`);
the hint is shown only when a filter is active.
**Rulings.** Keep a small Top-tags block in the idle column rather than moving tags into the filter only:
browsing by tag is a real entry point, and 15 chips are a summary, not a wall.
**Acceptance.** Idle column shows at most: search, filter row, ≤12 recent rows + the brief row, ≤15 tags
and "All tags…"; every state above is designed; nothing native-looking.
**Tests.** Browser: idle composition, each state, keyboard path through the column, gate-1 overflow.
**PR.** PR-P.

### U2-17. Internal ids in tooltips

**Problem.** Hovering a row shows a native tooltip with the document UUID.
**Cause.** Exactly two sites assign an id to `title`: `results.js:109` (`row.title = result.id`) and
`discovery.js:115` (`row.title = doc.id`). (Every other `title` use holds a path or a title:
`inspector.js:95`, `graph.js:386-389`, `render.py:289`.)
**Design.** Remove both. A row gets a `title` only when its display title is truncated, holding the full
title. A static test fails on any `.title =` / `setAttribute("title", …)` whose right-hand side ends in
`.id` or names an `id` variable, across `static/`.
**Acceptance.** No UUID is visible anywhere in the UI, hover included.
**Tests.** Static guard (with a guard-the-guard sample); update `tests/test_ui_browser.py:962`, which
asserts the id tooltip.
**Rulings.** No id anywhere in the UI, hover included; the id stays reachable through Copy path and the URL.
**PR.** PR-M (foundations).

### U2-18. Tag hygiene (display, and an owner-run report)

**Problem.** Near-duplicates (`1-1`, `1-on-1`, `1on1`) and many one-offs.
**Evidence.** `brain.tags.normalize_tag` (`tags.py:19-40`) strips, casefolds, collapses
whitespace/underscores to `-` and trims; `normalize_tags` (`:43-56`) dedupes. **Merge tooling already
exists:** `brain tags suggest-merges [--limit] [--json]` (`cli_tags.py:214`, backed by
`tag_mapping.suggest_merges`, `tag_mapping.py:503`: spelling ratio ≥0.85, singular/plural, co-occurrence
Jaccard ≥0.8), and `brain tags merge … --into X [--apply]` / `rename … [--apply]` (dry run by default).
**Design.** No new command. The tag picker (U2-08) sorts by count, hides tags used once behind "Show N
tags used once", and its footer says, as text, "Similar tags? Run `brain tags suggest-merges`." The UI
does **not** group synonyms: it shows the tags that are stored.
**Rulings.** Never auto-rewrite; point the owner at the existing dry-run-first tools.
**Acceptance.** One-offs are out of the default picker list; the hint is present; no write path from the
UI.
**Tests.** Browser: one-off toggle, hint text. No data-changing code.
**PR.** PR-P.

### U2-19. The tree drawer (≤1100 px)

**Problem (U2-15 F1, F2).** The closed drawer stays in the tab order off-screen, so focus goes invisible
(Tab after the theme button lands on "+ New" at x = −84 px); Escape does not close it and focus drops to
`<body>`; ☰ has no `aria-expanded`/`aria-controls`; no scrim or outside-click close; picking a note leaves
the drawer covering it; it is 15rem wide even at 375 px; ☰ shows on Ingest and Agent, where it toggles a
hidden rail.
**Cause.** The drawer is hidden by `transform` only (`components.css:534-539`); `keys.js:27` only blurs on
Escape; `index.html:71-72`; `main.js:218-220`; nothing in `tree.js` closes it on selection.
**Design.** One drawer behaviour for both drawers (tree and the U2-12 right rail), in the PR-N shell:
closed drawers are `inert` (removed when opening, restored after the close transition); Escape closes the
open drawer and returns focus to its toggle; toggles carry `aria-expanded` and `aria-controls`; a scrim
(`--paper` at 60%) closes on click; choosing a note closes the tree drawer; full width at ≤780; the ☰ and
rail toggles are hidden on tabs without those panes.
**Acceptance.** No focusable element is off-screen at any width; Escape and the scrim close; focus returns.
**Tests.** Browser at 375/768/1024: tab order never reaches a closed drawer; Escape/scrim/selection close;
`aria-expanded` follows state.
**Rulings.** One drawer behaviour for both drawers; `inert` rather than `visibility` alone, so the closed drawer is out of the accessibility tree as well as the tab order.
**PR.** PR-N.

### U2-20. The theme toggle

**Problem (F3).** With the OS dark and nothing stored, the first click does nothing (it sets `dark` over
dark); the glyph is always ☾; no pressed state or label naming the action.
**Cause.** `main.js:222-227` reads only the `data-theme` attribute, which is null under OS dark.
**Design.** Compute the effective theme (`data-theme`, else `matchMedia('(prefers-color-scheme: dark)')`);
toggle against it; the icon shows the theme you would switch to (Lucide `sun`/`moon`); `aria-label`
"Switch to light theme"/"Switch to dark theme".
**Acceptance.** With the OS dark or light and nothing stored, one click always flips the rendered theme;
the icon shows the theme a click switches to, and the label names that action.
**Tests.** Browser with emulated OS dark and light, nothing stored: one click always flips the rendered
theme; the icon is Lucide `sun` while dark is showing and `moon` while light is (it names the target
theme), before and after the click; the `aria-label` names the action.
**Rulings.** The icon names the theme you would switch to (the common convention), and the label says the action.
**PR.** PR-M.

### U2-21. First load on narrow screens

**Problem (F4).** At ≤780 px the first load shows both panes: a 66 px "Select a note…" strip under the list
clips the ledger; "← Results" says Results even when the note was opened from Recent or Home.
**Cause.** `<body>` has no `data-view` until `inspector.js:59` sets one, so `body[data-view="list"]
.inspector` (`components.css:556`) never matches at boot; the label is fixed at `inspector.js:164`.
**Design.** `<body data-view="list">` in the markup; the back control is labelled by origin ("← Results",
"← Recent", "← Home", else "← Back").
**The narrow top bar (PR-W design review, 2026-12-24).** At ≤375 px the READ-ONLY badge wraps to two
lines and the tab strip clips "Agent" to "A" (the strip scrolls). At ≤480 px the top bar becomes two
rows: the brand, the badge and the icon toggles on the first, and the tab strip on the second, full
width, with the tabs sharing it equally; the badge is `white-space: nowrap`.
**Acceptance.** At ≤780 px the first load shows the list only, with no strip of the note pane; the back
control names where the note was opened from. At 320 and 375 px the READ-ONLY badge is one line and every
tab label is fully visible.
**Tests.** Browser at 320, 375 and 768: boot shows the list only (no part of the note pane in the
viewport); back label per origin. At 320 and 375, read-only: the badge's height is one line box, and
every tab's label box lies inside the strip's visible box (no clipped label, no horizontal scroll of the
strip).
**Rulings.** Start in the list view on narrow screens: the owner's first action on a phone is finding a note.
A second top-bar row at ≤480 px rather than icon-only tabs: the tab names stay readable.
**PR.** PR-N.

### U2-22. Touch targets at ≤1279 px

**Problem (F5).** Controls under 44 px everywhere at ≤1279: ☰ 29×28, ☾ 30×28, tabs and "+ New" 26-28 tall,
filter controls 21-23, tree rows 22, note-bar buttons 28, "← All tags" 52×23, Refresh 25, Ask/Ingest
buttons and fields 36, radios and checkboxes 13×13.
**Cause.** No coarse-width sizing block (`components.css:531-567`, `ingest.css:385-396`, `ask.css:334`).
**Design.** One `@media (max-width: 1279px), (pointer: coarse)` block per owning stylesheet setting
`min-block-size: 44px; min-inline-size: 44px` on icon buttons and `min-block-size: 44px` on tabs, buttons,
fields, tree rows and picker options; switches, radios and checkboxes get a 44 px label hit area.
**Acceptance.** At ≤1279 px or on a coarse pointer every icon button is at least 44×44 px; tabs, buttons,
fields, tree rows and picker options are at least 44 px tall; every switch, radio and checkbox has a
label hit area at least 44 px tall. At ≥1280 px with a fine pointer every control is at least 24×24 px.
**Tests.** Browser (gate 1), per tab, at 375/768/1024 and at 1280 with an emulated coarse pointer: icon
buttons ≥44×44; tabs, buttons, fields, tree rows and picker options ≥44 px tall; each switch, radio and
checkbox label's box ≥44 px tall. At 1280 with a fine pointer, every control ≥24×24.
**Rulings.** 44 px at ≤1279 px or on a coarse pointer (gate 1's ruling); dense desktop sizes stay at ≥1280 with a fine pointer.
**PR.** PR-N (shared chrome in `components.css`, `tree.css`, `ledger.css`, `note.css`), PR-V (Ingest and
Agent sheets), PR-P (the tag view's back button, U2-31).

### U2-23. Contrast: control borders and flag text

**Problem (F6, F7).** Borders of the search box, filters, ghost buttons, modal inputs and Ingest/Agent
fields are `--rule`: 1.34:1 on paper in light, 1.24-1.35:1 in dark, under the 3:1 non-text minimum (WCAG
1.4.11). Amber flag text (`--flag-draft`) is 3.22:1 on paper and 3.36:1 on raised in light, under 4.5:1
("read-only", the watcher warning, "● Unsaved", unknown job/turn states). Green and oxide are used as
text too (`--flag-ok`: "Saved", succeeded job and turn states; `--flag-danger`: the conflict state, a
blocked link, failed job and turn states) and nothing measures them as text.
**Cause.** `--hair` = `--rule` (`tokens.css:84,124`) used as control borders (`components.css:54,129,147,
437,457`); flag text at `components.css:61,76,253,254,257,409`, `ingest.css:294-296,370-371`,
`ask.css:216-218`.
**Design.** `--rule-strong` (≥3:1 on paper and raised) in all three theme scopes for **control** borders;
`--rule` stays for dividers. Every flag colour used as **text** gets an ink token in all three theme
scopes: `--flag-draft-ink`, `--flag-ok-ink` and `--flag-danger-ink`, each ≥4.5:1 against every ground
flag text sits on (`--paper`, `--paper-raised`, `--paper-sunk`) in light and dark. Where the flag colour
already measures ≥4.5:1 the ink token may equal it, but the token still exists, so every text rule names
an ink and the test has one thing to measure. Every `color:` that takes a flag colour switches to its
ink (PR-M edits the cited lines in `components.css`, `ingest.css` and `ask.css`); the plain `--flag-*`
values stay for borders, dots and fills (`.dot-draft`, a non-text glyph, and `.danger-btn`'s fill, whose
text is `--paper`). The gate-3 contrast test covers every new token in both themes.
**Rulings.** New tokens instead of darkening `--rule` or the flags: dividers should stay quiet, only
controls need 3:1; and a flag's dot or border needs only 3:1, its text 4.5:1, so text gets its own ink.
Extended to green and oxide (not only amber) so the acceptance holds for every flag text.
**Acceptance.** Every control border clears 3:1 against `--paper` and `--paper-raised`, and every flag
text (amber, green, oxide) clears 4.5:1 against `--paper`, `--paper-raised` and `--paper-sunk`, in light
and dark; dividers keep the quieter `--rule`.
**Tests.** Browser (the `test_ui_browser.py:646` method), light and dark: `--rule-strong` ≥3:1 on
`--paper` and `--paper-raised`; `--flag-draft-ink`, `--flag-ok-ink` and `--flag-danger-ink` each ≥4.5:1
on `--paper`, `--paper-raised` and `--paper-sunk`. Static, over every stylesheet: control borders use
`--rule-strong`; dividers keep `--rule` (`--hair` is declared once, at `tokens.css:124`, as
`1px solid var(--rule)`, and no scope redefines it; `--rule-strong` appears only in border declarations
of the control
selectors, so a divider such as a rail card's border or a list separator that takes it fails; proven to
fail on a sample divider rule using it); no declaration whose property is exactly `color` takes a bare
`--flag-draft`, `--flag-ok` or `--flag-danger` (only their `-ink` forms), with `.dot-draft` allowlisted
by name as a non-text glyph. The property is matched exactly, so `border-color: var(--flag-ok)` (kept at
`ingest.css:294-296`, `ask.css:216-218`) and `background: var(--flag-danger)` pass: a fixture with
`border-color: var(--flag-ok)` passes, and the check is proven to fail on today's `components.css:254`.
Browser, where each divider first exists: a rail card's computed border colour equals `--rule`'s (PR-N,
which creates `.rail-card`); a recent-row separator's equals `--rule`'s (PR-P, whose P8 restores the
separators).
**PR.** PR-M (tokens, inks, the static checks); PR-N and PR-P add the two divider browser checks.

### U2-24. Search notices and meta leak internals

**Problem (F8).** The text-only notice reads "embedding backend unavailable (OllamaEmbedError from
ConnectError); showing text-only (FTS) matches…", and the meta line shows debug timings ("9 notes ·
0.0 s / rank 0.0 · fts-only").
**Cause.** The server's notice text (`search_fallback.py:88-92`) is shown verbatim; timings at
`results.js:62-77`.
**Design.** The UI route `routes_search` stops spreading `fallback_json` (`routes_search.py:202`, which sends
`fallback_reason` such as "OllamaEmbedError from ConnectError" and the `fallback_note` text) and ships
`fallback` (the mode or null) plus `fallback_code`, `"transient"` or `"permanent"` from
`fallback.transient`, through a route-local projection (the CLI and MCP keep `fallback_json` unchanged;
no exception names reach the browser); `results.js` maps the code to plain copy: "Showing keyword matches — the local embedding model
isn't running, so meaning-based ranking is off." No exception names. The meta line shows only the count
("9 notes"). **The phase timings leave the response, not only the display:** today the route builds
`meta` with `timing_with_stages(search_meta_json(…), searched.stages)` (`routes_search.py:162-166`) and
spreads it into the JSON, so `timing_ms` (`embed`, `sql`, `facets`, `total`, plus any stage such as
`rerank`, `engagement`, `doc_leg`; `format_search.py:337-342,349-368`) reaches the browser, where only
`results.js:62-77` reads it. The route-local projection drops `timing_ms` from `meta` (every other key
stays). `timing_with_stages` then has no caller (its only one is this route) and is deleted with its
three tests in `tests/test_format_search_stages.py` (`:59-78`; the footer tests there stay). The UI
tests of the three stage surfaces, which assert a stage's time in `timing_ms`
(`test_rerank_surfaces.py:227-248`, `test_engagement_surfaces.py:227-249`,
`test_doc_leg_surfaces.py:207-229`), keep their ranking assertions and assert instead that no
`timing_ms` key ships. Phase timings stay available where a developer looks for them: `brain search
--json --meta` and MCP `brain_search` keep `timing_ms` (`search_meta_json` is unchanged). The UI does not
log phase timings today and adds no new log: the existing telemetry row keeps its total `duration_ms`
when search logging is on (`routes_search.py:145-153`). The test stubs that still carry `timing_ms` need
no edit: the client ignores it. Two more UI-route tests read `timing_ms` and change with it:
`tests/test_ui_search_fallback.py:170` drops its `timing_ms` assertion (the `fts_only` check at `:169`
still proves the mode) and `:387` drops its payload timing line (the telemetry `duration_ms` check at
`:384` proves the wait was counted); both assert no `timing_ms` key.
**Acceptance.** No exception or class name and no phase timing reaches the browser; the text-only notice
is plain copy; the meta line shows only the count.
**Tests.** Route: `fallback_code` present on a transient and a permanent failure; `fallback_reason` and
`fallback_note` absent; no exception class name anywhere in the JSON; with a stage on and off, no
key named `timing_ms`, `embed`, `sql`, `total`, `rerank`, `engagement` or `doc_leg` at any depth (exact
key match). Checked against master's response builder: those names occur only inside `timing_ms`
(`routes_search.py:172-207`; `format_search.py:332-346`; `ranking_payload`, `schemas.py:150-176`;
`search_result_payload`, `schemas.py:637-648`; `fallback_json`, `search_fallback.py:109-129`). The
top-level `facets` key is facet data and stays (`format_search.py:345`), and `embed_cached` and
`total_documents` are other keys, so exact matching leaves them alone. `meta`'s top-level key set is
pinned to the expected non-timing keys. Browser: notice text has no class names;
the meta line's text is exactly the count ("9 notes"), with no timings.
**Rulings.** Drop the phase timings from the UI response entirely (a developer aid; the CLI's `--json
--meta` and MCP keep them; the UI adds no log line for them); the notice ships as a code so no exception
text reaches the browser.
**PR.** PR-P.

### U2-25. Ingest and Agent page layout

**Problem (F9).** On Ingest, "Recent jobs" sits ~340 px below "Jobs" because the form spans both right-hand
rows, and at 1920 the jobs column is ~1,150 px wide around ~300 px of content; the Agent pane is capped at
46rem and left-aligned, leaving two-thirds of a wide screen empty.
**Cause.** `ingest.css:33-40` (areas `"form jobs" "form history"`); `ask.css:34-39`.
**Design.** Ingest: form left, one right column holding Jobs then Recent jobs (`grid-template-rows: auto
1fr` inside it), the whole pane capped at 80rem and centred. Agent: centred at its 46rem measure.
**Acceptance.** At 1440, 1920 and 2560 px Recent jobs sits directly under Jobs, the Ingest pane is at
most 80rem wide and centred, and the Agent pane is centred at its 46rem measure; no horizontal overflow.
**Tests.** Browser at 1440/1920/2560: Recent jobs' top edge directly under Jobs; the Ingest pane's width
≤ 80rem (equal to it at 1920 and 2560) and centred; the Agent pane's width equal to 46rem and centred;
gate-1 overflow.
**Rulings.** Centre and cap both panes; do not stretch forms across a 2560 px screen.
**PR.** PR-V.

### U2-26. Editor and note-bar polish

**Problem (F10, F11).** Edit (⌘E) jumps the editor to the end of the note; "● Saved" shows in read mode; a
failed Copy path shows "Copy failed (NotAllowedError)" inline and shifts the button row.
**Cause.** `inspector.js:234-245` focuses the textarea with the caret at the end; `:188-190`
(`SAVE_LABELS`, `:15-18`); `:101-103`.
**Design.** Entering edit keeps the reading position: the caret goes to the start of the block at the top
of the viewport (the renderer emits no source-line map, so the mapping is by heading: the last heading above the
viewport top — headings carry slug ids, `render.py:111-160` — is matched to the n-th source line with
that heading text and level; with no heading above, the start), with `focus({preventScroll: true})`. The save state shows only in edit mode. Copy failures go
to a toast: "Couldn't copy — your browser blocked clipboard access."
**Acceptance.** Entering edit keeps the reader at the same heading (the start when there is none); the
save state shows only in edit mode; a failed copy shows the toast and the button row does not move.
**Tests.** Browser: on ⌘E the caret lands at the source line of the last heading above the viewport and
that heading stays in view; with no heading above, the caret is at the start; no save state in read
mode; a failed copy shows the toast text and the button row's bounding boxes do not change.
**Rulings.** Map the reading position by the nearest heading above the viewport (the renderer has no source map; a heading is the stable anchor both views share); no position is invented when there is no heading.
**PR.** PR-R.

### U2-27. The new-note dialog

**Problem (F12).** Create with an empty title closes the dialog silently and does nothing; the Folder
placeholder "projects" reads like a filled value.
**Cause.** `main.js:95-96`; `index.html:380-381`.
**Design.** Create is disabled until the title has a non-space character (as the delete confirm already
does), with a hint "A title is required"; the folder field's placeholder becomes "e.g. projects" in
`--ink-faint` (its "Folder (optional)" label already exists, `index.html:380`).
**Acceptance.** Create cannot be submitted while the title is empty or only spaces, and the hint says
why; the folder placeholder reads as an example ("e.g. projects").
**Tests.** Browser: Create is disabled with an empty title and with a spaces-only title, and the hint
"A title is required" is shown; Enter does not submit either; the "Folder (optional)" label and the
"e.g. projects" placeholder.
**Rulings.** Disable, don't silently close: the delete confirm already sets the pattern.
**PR.** PR-N (the dialog lives in `index.html` and `main.js`, which no wave-2 PR but PR-S edits).

### U2-28. Heading scale h4-h6

**Problem (F13).** h4-h6 in notes are unstyled: body-sized with the browser's 1.33em margins.
**Cause.** `components.css:268` styles only h1-h3.
**Design.** Extend the note heading scale and rhythm to h4-h6 (h4 at body size, 600; h5/h6 small caps-style
uppercase 0.8rem, `--ink-muted`), margins from the `--s-*` scale.
**Rulings.** Extend the existing scale rather than cap headings at h3: authored notes use h4.
**Acceptance.** Note heading sizes strictly decrease from h1 to h4; h5 and h6 are uppercase 0.8rem in
`--ink-muted`; every heading margin is an `--s-*` value.
**Tests.** Browser: computed font-size strictly decreases h1→h4; h5/h6 are uppercase 0.8rem and their
computed colour equals `--ink-muted`'s; margins are `--s-*` values.
**PR.** PR-R (`note.css`).

### U2-29. Designed interaction states

**Problem (F14, F15).** No `:active` style anywhere; `.accent-btn` and `.danger-btn` have no hover;
`.icon-btn` hover is colour only; the search field's focus is a 1 px border change because `#q {
outline: none }` (`components.css:132,134`) overrides the app's own focus rule (`base.css:44-49`).
**Design.** Hover, `:focus-visible` and `:active` for every button family from tokens (raised ground on
hover, a 1 px inset on active, the 2 px accent ring on focus); `.search-box:focus-within` gets the same
ring. A static test: every button class has all three states.
**Rulings.** States come from tokens and are tested per button family; no per-component one-offs.
**Acceptance.** Every button family has designed hover, `:focus-visible` and `:active` states from
tokens; the search field shows the 2 px accent ring when focused.
**Tests.** Static: every button class has hover, `:focus-visible` and `:active` rules; `#q { outline: none }`
gone. Browser: `.search-box:focus-within` shows the 2 px ring.
**PR.** PR-M.

### U2-30. Agent and Ingest copy and states

**Problems (F16, F17; U2-04 audit detail).** The Agent failure text shows literal backticks and the raw
code `chat_unavailable`, and the form stays enabled while the model server is unreachable. The Inbox empty
state is config jargon (`drop-folders.toml (kind = "manual", auto = false)`) with no pointer, and Ingest
stays enabled with nothing picked. Job times show seconds and the browser's locale form ("Finished
6:41:43 PM").
**Cause.** `ask_errors.py:39`; `ask_view.js:247-249`; the empty copy in `ingest_inbox.js`; submit not tied
to a selection (`ingest.js`); `jobs.js:77-78`, `ingest_history.js:41`.
**Design.** Agent: messages split on backticks into text and `<code>` nodes (text only, no HTML); the code
is not shown; after a `chat_unavailable` failure the tab keeps a notice above the form ("The local model
isn't running." plus the start command from `ask_errors.OLLAMA_UNAVAILABLE`, `ask_errors.py:37-39`) until
an ask succeeds. No pre-flight probe and no disabled form — `GET /api/ask/config`
(`routes_ask.py:52-70`) reports configuration, not liveness, and a liveness probe would ping the model
server on every tab show; retrying is the user's next action, so the form stays enabled. Inbox (`ingest_inbox.js:31-32`): "No inbox folder is set up yet. Add a manual drop folder to
`drop-folders.toml` in your brain home — `docs/guides/drop-folders.md` explains it." (plain sentence,
the doc named as a path; the exact anchor is verified in the PR), and Ingest disabled until a file is
selected.
Job times: today "6:41 PM" (no seconds), otherwise `formatDay` plus the time; event times are the one place
a time of day is shown (U2-04's rule is for document dates).
**Acceptance.** No literal backtick or raw error code appears in Agent text; after a `chat_unavailable`
failure the notice stays until an ask succeeds; the Inbox empty state is a plain sentence naming the
config file and the guide; Ingest is disabled with nothing picked; job times show no seconds, and
`formatDay` plus the time beyond today.
**Tests.** Browser: code rendered as `<code>`, no raw code; the notice persists until a success; the
Inbox empty state is the plain sentence naming `drop-folders.toml` and `docs/guides/drop-folders.md`, with
no `kind =` or `auto =` text; Ingest disabled without a selection; job times without seconds today and
with `formatDay` beyond today.
**Rulings.** No liveness pre-flight (above). Job times drop seconds and use `formatDay` beyond today. The
Inbox copy names the config file and the guide, not the TOML keys' internals. Ingest is disabled, not
hidden, with nothing picked.
**PR.** PR-V.

### U2-31. The tag view header

**Problem (F18).** The tag view's header is "#1-1" in 11 px mono beside a 52×23 "← All tags".
**Cause.** `discovery.js:195-197`; `discovery.css:39,168`.
**Design.** A real heading: the tag as the view title (the title size of the ledger, with a tag icon), the
document count, and a full-size back button (44 px at ≤1279).
**Rulings.** The tag view is a real view with a heading, not a filter chip.
**Acceptance.** The tag view opens under an `h2` naming the tag and its document count, with a full-size
back button (44 px at ≤1279 px).
**Tests.** Browser: the heading is an `h2` with the tag and count; the back button ≥44 px at 375/1024.
**PR.** PR-P.

### U2-32. Reduced motion

**Problem (F19).** Transitions sit outside the `prefers-reduced-motion: no-preference` opt-in (the rule at
`components.css:569-572`): `discovery.css:88,147`, `ingest.css:152`, `graph.css:97,117`,
`marginalia.css:119`, `related.css:59`. All but discovery's are neutralised afterwards by a `reduce` block
(`ingest.css:398-399`, `graph.css:214-217`, `marginalia.css:145-146`, `related.css:94-95`).
**Design.** PR-M moves every one inside a `no-preference` block in its own file and deletes the
`reduce` overrides that only undid them (`graph.css` goes in PR-U anyway; it moves too, for one rule
everywhere). A static test: every `transition`/`animation` declaration under `static/css/` whose value is
not `none` sits inside a `prefers-reduced-motion: no-preference` block; `none` is allowed anywhere.
**Rulings.** Every motion is opt-in under `prefers-reduced-motion: no-preference`, enforced by a static test rather than by review.
**Acceptance.** Every non-`none` `transition` and `animation` sits inside a `prefers-reduced-motion:
no-preference` block; with reduced motion emulated nothing on the page transitions.
**Tests.** The static test above, proven to fail on a moved-out transition. Browser: with reduced motion
emulated, a hovered Related row and a discovery row change colour with no transition (computed
`transition-duration` 0s).
**PR.** PR-M.

### U2-33. The watcher status is machine-wide (closed: no change this round)

**Finding (U2-15 aside).** With the sandbox vault served, the top bar showed no watcher warning, because
a watcher for a different vault was running on the same computer.
**Cause.** `brain.doctor_watcher.watcher_state` (`doctor_watcher.py:71-86`) matches any `brain vault sync
… --watch` process; the command line need not name a vault (`--vault` is optional, `cli.py:6249`). The running state renders nothing by design
(`watcher_status.js:8-9,21`, pinned by `test_a_running_watcher_says_nothing`,
`tests/test_ui_watcher_status.py:87-91`, per the 2026-10-15 watcher-status spec §4).
**Ruling.** No change this round. Telling vaults apart needs the watcher to publish which vault it
watches (a heartbeat file), a daemon change outside this UI round; it only matters with two vaults on one
computer. The silent-while-running rule stands. Recorded in §4.

### U2-34. The note body fills the window (owner, 2026-12-24)

**Problem.** The owner: "I want the document view to fill the whole window no matter the screen size."
On a 2560 px screen the note body is a narrow column and the rest of the note pane is empty. Turning off
the `max-width` rule on `.note-body` in the browser's developer tools made the body fill the pane, which
is what the owner wants. (The owner's screenshots show real notes; nothing from them is reproduced here.)
**Evidence.** `.note-body { max-width: var(--measure) }` (today's `components.css:262-267`, in
`note.css` after PR-N's split) with `--measure: 48ch`, about 489 px at 18 px (`tokens.css:104-112`). Two
more blocks of the note view carry the same cap: `.withheld` (today's `components.css:425-431`, in
`note.css` after the split) and the summary `.lede` (`reading.css:65-73`).
Draft 6 of this spec kept the cap and widened it to 60ch, centred (U2-12); at 2560 px that still leaves
most of the note column empty.
**Design.** In the note view nothing is capped at a measure. `.note-head` (title, breadcrumb, meta),
`.note-body`, `.lede`, `.withheld`, `.frontmatter` and the thread filter take the full content width of
the note column (`.inspector`, `grid-template-columns: minmax(0, 1fr)`, U2-12) at every width from 320 px
to 2560 px and beyond, inside the pane's existing padding: no `max-width`, no `margin-inline: auto`
centring. At 1280 px and wider, hiding the rail (U2-12's toggle) widens the note column and the body
with it; below 1280 the rail is a drawer, so hiding it changes nothing. Wide content
keeps its own rules: tables scroll inside their box (today's `components.css:278-292`, `note.css` after
the split; its comment, which cites the 48ch cap, is updated), `pre` scrolls, images stay at `max-width: 100%`. U2-07's card grid is a
container query on the column, so it reaches three columns at a narrower window; nothing else about it
changes. `--measure` stays at 48ch for the surfaces outside the note view that use it: the Ingest head
and form (`ingest.css:43,60`), the Agent pane (`ask.css:49,251`), whose centring U2-25 keeps, and the
discovery caption `.disc-note` (`discovery.css:49-55`).
**Rulings.**
- *Owner ruling, 2026-12-24: the note body fills the note column at every width.* It supersedes U2-12's
  draft-6 ruling ("centred at 60ch") and today's 48ch cap for the note view. The owner chose fill over a
  typographic measure after seeing the capped body at 2560 px; recorded, not re-asked (§0, "fix all").
- *Only the note view changes.* Ingest and Agent keep their caps: they are forms and answers, not the
  page the owner asked about.
- *No width setting this round.* The rail toggle already gives the note more room; a measure toggle, if
  the owner wants one later, is a new ticket.
**Acceptance.** With a note open, at every gate-1 width (320, 375, 768, 1024, 1280, 1440, 1920, 2560 px),
`.note-body`'s rendered width equals the note column's content width within 1 px, with the rail shown at
1280 and wider and with the drawer closed below 1280. At 1280, 1440, 1920 and 2560 the same holds with the
rail hidden, and the body is wider then. No horizontal overflow (gate 1).
**Tests.** Browser (`tests/test_ui_browser_note_fill.py`, the name PR-W shipped, on the suite's stub
server per §0.1, looping over the eight gate-1 widths; it also covers `.frontmatter`, `.lede`,
`.withheld` and `.thread-filter`): `.note-body`'s and `.note-head`'s `getBoundingClientRect().width`
each equal `#inspector`'s content width (`clientWidth` minus its computed horizontal padding) within 1
px, rail shown (≥1280) or drawer closed (<1280); at 1280, 1440, 1920 and 2560 also with the rail hidden,
where the width is the larger. Static (`tests/test_ui_note_fill_static.py`): no rule in any stylesheet
of `CSS_ORDER` whose selector targets `.note-body`, `.note-head`, `.lede`, `.withheld`, `.frontmatter`
or `.thread-filter` sets a `max-width` other than `100%` or `none`; scanning every sheet means the
`components.css` split cannot hide a cap (proven to fail on today's `components.css:266`, `note.css`
after the split). Demo sandbox: the capture script (in PR-W,
`~/workspace/brain-qa/scripts/pr_w_screens.py`, a local script outside the repo, since task 0's no
longer exists; the in-repo `scripts/ui_screens.py` from PR-M on) records both widths for the note
surface at 1440 and 2560 in its `metrics.json`; the gate-2 shots add 2560 to gate 2's four widths for
the note surface, both themes; the PR body quotes the measured widths.
**Long tokens (PR-W design review @ 3b55ddd4).** With no cap, an unbreakable token (a long URL, path or
hash) ran past the pane and scrolled `#inspector` sideways. PR-W sets `overflow-wrap: anywhere` on
`.note-head` (the title, meta and lede inherit it), `.note-body`, `.withheld` and the breadcrumb segment
(`.marginalia .breadcrumbs li`). Guards, kept green by every later PR: the static
`test_ui_note_fill_static.py::test_every_note_view_block_wraps_a_long_token` (its `WRAPPING_BLOCKS` must
equal the rules that carry it) and the long-URL fixture in `test_ui_browser_note_fill.py` (title, vault
path, summary and withheld text with a 668-character synthetic URL; no horizontal overflow at the eight
widths). PR-N keeps the declarations when N2 moves the rules into `note.css`; PR-R moves the breadcrumb
segment's declaration to the header breadcrumb (U2-11) and updates `WRAPPING_BLOCKS` to its new selector.
**Tables keep whole words (PR-W `54df9218`; `pre` rule removed in `fa06e9eb`).** `anywhere` counts its
break points in min-content sizing, so table cells that inherited it from `.note-body` shrank to about
one character: the table squeezed to fit instead of scrolling, and words split mid-letter. PR-W sets
`overflow-wrap: normal` on `.note-body table` (which is `display: block; overflow-x: auto; max-width:
100%`, so it scrolls in its own box; master `components.css:321-326`). Cells wrap at spaces only. `pre`
declares no `overflow-wrap`: `white-space: pre` already keeps its lines whole and `overflow-x: auto`
scrolls them (`fa06e9eb` dropped the dead rule). The rule: `anywhere` on text blocks; tables declare
`normal`. Guard:
`test_ui_browser_note_fill.py::test_a_short_header_table_scrolls_in_its_box_with_whole_words`, a
6-column table with short headers (Date, Owner, Status, Room, Notes, Next) and two words per cell, at
320 and 375: the table scrolls inside its box, no word splits, and the page does not scroll sideways.
PR-N keeps the table's `normal` declaration when it moves the rules into `note.css`, and adds a static
check that `.note-body table` declares `overflow-wrap: normal` (proven to fail with it removed).
**PR.** PR-W (quick wins, §0.5; moved from PR-N), on today's layout: the body fills `#inspector` at the
eight widths and the static guard lands there. The rail-shown/hidden clauses need the rail, so **PR-N**
adds them and keeps the guard and the width test green as it moves the rules into `note.css` and
restructures the grid.

### U2-35. Cache freshness: a normal reload shows each merge (owner, 2026-12-24)

**Problem.** The owner did not see the merged logo (PR-W) until a hard refresh.
**Evidence.** `brain ui` sent `ETag` and `Last-Modified` on `index.html` and the static files but no
`Cache-Control`, so the browser was free to reuse a stale copy heuristically, without asking the
server. `/` was a plain `FileResponse` (`ui/app.py`), so it never answered 304 either.
**Design.** `index.html` (at `/` and `/static/index.html`), the stylesheets, the scripts and every other
file under `/static/`, and `/favicon.ico` carry `Cache-Control: no-cache`: the browser keeps its copy
but revalidates it on every load. `ETag` and `Last-Modified` stay, so an unchanged file costs a 304
with no body. Not `no-store`, which would re-download every file on every load. `/` and `/favicon.ico`
are served through the same `StaticFiles` subclass as `/static/`, so they answer 304 too. The API keeps
its own `no-store`. The CSP and the other security headers are unchanged.
**Acceptance.** Route tests (`tests/test_ui_cache_freshness.py`): the header on `/`,
`/static/index.html`, a CSS file, a JS file and `/favicon.ico`; the validators kept; a request with the
current `ETag` in `If-None-Match` gets 304 with an empty body and the header; a changed `ETag` gets 200;
the security headers survive; the API keeps `no-store`. Each proven to fail with the production line
removed or changed.
**PR.** PR-M (a server `.py` change, so PR-M gets the full security audit, §0.5).

### U2-02. The graph — full parity with v0.3.0

The design is §2. Problem in the owner's words: "Where did my graphs go? This is completely unusable. I
used to have a great one." And, of the current local ring: "This is not usable or useful, the old one
was." What the owner sees today on a person note: only the centre node is labelled; ~14 unlabelled
neighbour circles, some solid and some dashed, with no legend; edges between neighbours crossing through
the centre (a starburst); a small square centred in a wide, empty panel; nothing signals it can be
touched. The redesign must be useful at a glance: labels with collision handling, a meaningful encoding
with a legend, bigger, and pan/zoom/drag. **Rulings.** §2.14 (G1-G14). **Tests.** §2.11 (the parity tables' test column) and the tests named in
§2.3-§2.10. **PR.** PR-L (vendoring), PR-S (server + Graph tab), PR-T (Workbench), PR-U (rail card, ring
retired).

## 2. The graph (U2-02)

### 2.1 Evidence

- **What shipped instead** (Q2/Q3): `routes_graph.py:72-127` (`graph_data(root, depth=1, …)` at `:112`,
  then `graph_layout.layout(…, cap=24)` at `:126`); `graph_layout.py` places neighbours on one ring
  (`RING_RADIUS = 110` on 320 px); `graph.js` (560 lines) draws it as SVG and labels at most 4
  neighbours (`MAX_LABELLED_NEIGHBOURS`, `:93`). Its payload has no rule, weight, source, date or tags.
- **The data exists.** `vault/graph.py:630` `graph_data(conn, root=, depth=, include_ingested=,
  include_derived=, exclude_confidential=)`: whole graph or undirected BFS (`_bfs_frontier`, `:917`),
  three queries, a confidential node and every edge touching it withheld. **It has no draft filter**
  (the old index dropped drafts and confidential documents entirely, `v0.3.0:CI:417-420`).
  `GraphEdge` carries `rule`, `weight`, `evidence` for derived edges (`graph.py:176-211`; migration 005:
  `rule ∈ shared_thread | shared_participant | same_day_participant`, `weight` 0-1).
- **Upstream d3-force** (npm, 2026-12-10): `d3-force@3.0.1` + `d3-quadtree`, `d3-dispatch`, `d3-timer`
  `3.0.2`, all ISC, each **one self-contained ES module** (`dist/<name>.mjs`; 17,460 / 11,163 / 2,812 /
  3,738 bytes). Only `d3-force.mjs` imports (three bare specifiers, lines 2-4); URLs appear only on `//`
  comment lines. Its jiggle uses a seeded LCG (`lcg()`, overridable by `randomSource`), so a layout is
  repeatable. Consolidation §6.3's "~10 ES modules" predates this packaging.
- **Corrections to the remembered old graph** (from the source, not memory): hubs were not a colour,
  only bigger with full bright labels; "orange" was the **vault tier**, "green" the **ingested tier**,
  the current page indigo (`GI:1149-1170`, `TK:115-116,174-175`). Source colours existed in tokens
  (`TK:124-127`) but tier always won, so they never showed. Derived-edge **weight was never produced**
  (`CI:131-134`), so the Workbench's Suspicious lens and the tooltip's weight were dead; weights are real
  now. Tag nodes appeared only in the stock view.

### 2.2 Architecture

```
GET /api/graph                       ─┐                                 ┌ js/graph_tab.js   (the Graph tab: four modes)
GET /api/notes/{id}/graph?depth=1..3 ─┴ graph_payload.build_payload ─▶  ┤ js/graph_rail.js  (the rail's Graph view card)
   graph_data(exclude_drafts, exclude_confidential)                     └ js/workbench.js   (Workbench mode)
   + queries_graph.graph_node_attributes
                       static/graph_model.js   pure: view configs, filters, colour, radius, labels,
                                               search, diagnostics, lenses, keyboard (node-tested)
                       js/graph_canvas.js + js/graph_input.js   Canvas 2D renderer, camera, input
                       static/vendor/d3-force.js (+ d3-quadtree, d3-dispatch, d3-timer)
```

### 2.3 Server

- **`graph_data` gains `exclude_drafts: bool = False`**, applied as the literal `draft = FALSE` (the F6
  grep pattern; the fetch has no table alias) in the one document fetch beside the confidential predicate (`graph.py` doc fetch, after `:742`), so the BFS never traverses a draft and the
  existing edge reconciliation drops its edges. Growth reason recorded inline and in the docstring;
  ceiling-table trail hop; the F6 audit row for this statement updated (it carries the sensitivity
  predicate in the same statement when `exclude_confidential`; the permissive variant's recorded reason
  is the titles lens: titles shown means confidential nodes are listable by the owner's choice).
- **`ui/queries_graph.py`** (new; the graph reads, so `ui/queries.py` — 707 lines, also grown by PR-M —
  stays under 800 and no wave PR edits it; the layering rule in `ui/__init__.py:14-22` is amended to
  "`queries` and `queries_graph` hold every SELECT the UI needs"):
  `graph_node_attributes(conn, ids, *, exclude_confidential)` — one statement, `id, vault_path,
  sources.kind, tags, coalesce(doc_date, ingested_at), content_type, sensitivity` (sensitivity stays
  server-side; it drives G14's confidential-endpoint rule), with the literal `d.draft = FALSE`
  in both frozen variants (the strict one adds `AND d.sensitivity <> 'confidential'`; F6 row, the
  permissive variant's reason is the titles lens); a node with no row is dropped with its edges (fail
  closed). `corpus_flags(conn, *, exclude_confidential)` → `(corpus_linked, derived_built)`: corpus-level
  `EXISTS` reads over the link tables whose **both endpoints** pass the same draft and sensitivity gates
  (so they cannot say that links exist only among withheld documents, and an isolated note's rooted
  payload still knows whether the vault has links), replacing the ungated `corpus_has_links` for these
  routes. From PR-S on **both** shapes of the rooted route (the new one and, until PR-U, the ring's old
  one) take `corpus_linked` from `corpus_flags`; the ungated `queries.corpus_has_links` is no longer read by
  any graph route. Tests: links that exist only between withheld documents (a confidential note and a draft, under
  the strict lens) give `corpus_linked` false; one link between two browseable notes gives true, also in
  an isolated note's rooted payload. `root_state(conn, id)` → `(sensitivity, draft)` in one statement,
  for the rooted route's
  confidential and draft 403s; `ui/queries.document_sensitivity` (`:697`, also used by
  `routes_related.py:114`) is left untouched. The three `queries_graph` reads (`graph_node_attributes`, `corpus_flags`, `root_state`)
  plus `graph_data` run in **one transaction at REPEATABLE READ**, so the graph, the attributes and the flags see one snapshot. The UI connection is
  autocommit (`server.py:402`), so the snapshot is opened explicitly: `queries_graph.graph_snapshot(conn)`
  is a context manager that enters `conn.transaction()` (psycopg's explicit `BEGIN` on an autocommit
  connection) and runs `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY` as the transaction's
  first statement (Postgres refuses it after any query). It never changes `conn.autocommit` or
  `conn.isolation_level`. On entry it checks `conn.info.transaction_status ==
  psycopg.pq.TransactionStatus.IDLE` and raises a named `BrainError` subclass otherwise: inside an open
  transaction `conn.transaction()` would become a SAVEPOINT and the `SET TRANSACTION` would fail or do
  nothing. Tests: inside `graph_snapshot`, `SELECT current_setting('transaction_isolation')` returns
  `repeatable read`; after it the connection is autocommit again; entered inside an open transaction it
  raises that error, with nothing run.
- **`ui/graph_payload.py`** (new, pure): dedupes edges on `(src, dst, kind, rule)`; keeps wiki/embed
  **directed** (the Workbench needs incoming vs outgoing) and derived **canonical** (`src < dst`, as
  stored); computes server-side degree (distinct neighbours, after every gate) **only to order the cap**;
  rooted BFS `distance`; `folder` (first path segment, `/` at root); caps: global 3,000 nodes / 15,000
  edges, rooted 400 / 4,000, nodes kept most-connected (rooted: nearest) first, edges dropped
  lowest-weight derived first; counts reported. After dropping nodes with no attribute row, a rooted
  payload **recomputes reachability and `distance` from the root over the surviving edges** (within
  `depth`) and drops anything no longer reachable, so a node reached only through a withheld bridge never
  ships. **R2 backbone (GS-00, owner-directed):** R2 `shared_participant` is pairwise, so one participant
  in many documents makes a clique. With `derived="backbone"` (the default) an R2 edge ships only when it
  is in the top 3 of **either** endpoint's R2 edges, ranked by `shared_count` (descending), then the
  other end's degree (ascending), then the edge key. A rooted payload keeps **every** edge incident to
  the root (a star). Ranking uses the wire-visible `shared_count` (0 when G14 withholds the evidence), so
  the backbone cannot leak a withheld count. R1 and R3 are not thinned.
  **GS-01.** Strong keeps written wiki and embed links and exactly two derived rules,
  `shared_thread` and `same_day_participant`, matching the fence policy. All admits every
  authorized edge. Each mode preserves the rooted star before caps. Apply the mode before
  rooted breadth-first search at depths 1–3, then recompute degree for cap ordering.
  `derived_mode` identifies the mode. `hidden_derived` counts mode omissions between shipped
  nodes only. `truncated_nodes` counts omitted nodes in scope. `truncated_edges` counts all
  missing post-mode edges in scope, including those lost to the node cap.
  **GS-02.** In unrooted graphs only, partition the delivered documents using
  the authorized Backbone restricted to these IDs, before the edge cap.
  Identical document sets on the same snapshot share membership across modes.
  Group IDs start at zero. A structural neighbor with zero affinity still counts
  toward hub degree. A document with only zero-weight neighbors gets its own group.
  Documents without neighbors have null membership. Count each shipped crossing
  once at each end. Distinct written directions, link kinds and derived rules
  count separately. Suppress empty counts. The client must recalculate visible
  totals and hubs after filtering. See the [grouping plan](../plans/2026-12-29-document-communities.md).
  Local uses Backbone. **Workbench requests `?derived=all`** and ranks only the delivered view
  under its current filters. A limit warning qualifies both diagnostics and rankings (§2.7).
  At ≥1280 px,
  the toolbar reserves the second row for Tier and Source in Global, Local and Workbench. Local
  places Depth first (§2.6). The edge cap drops the lowest-weight derived edge first, then the lowest `shared_count`,
  never by UUID. Derived `evidence` is reduced to an allowlisted summary (G14): `shared_count` and `day_delta`
  only, and dropped entirely from an edge with a confidential endpoint unless `serve_confidential_bodies`
  is also on. `sensitivity` is read server-side only: a route test walks both responses at every depth,
  under both lenses, and finds no `sensitivity` key and no sensitivity value.
- **Routes** (`routes_graph.py`): `GET /api/graph` → `graph_data(include_ingested=True,
  include_derived=True, exclude_drafts=True, exclude_confidential=strict)` (whole graph including
  orphans of both tiers: the old index included every non-draft document, and "Show unconnected" is a
  client chip); never 403. `GET /api/notes/{id}/graph?depth=N` → `graph_data(root=…, depth=N,
  exclude_drafts=True, exclude_confidential=strict)`: `depth` ∈ 1..3 (else 400 `invalid_depth`).
  **GS-01.** Both routes take `?derived=backbone|strong|all` (default `backbone`). The value is matched exactly
  against that allowlist, so anything else, including a repeated `derived`, is 400 `invalid_derived`
  on both shapes. The legacy ring
  shape validates it and then ignores it.
  **Between PR-S and PR-U the route serves both shapes:** with `depth` present it returns the new wire
  shape; without it, the ring's current `x/y/r` payload (`routes_graph.py:55-68,126`) for `js/graph.js`,
  which stays in the rail until PR-U. **Both shapes** call `graph_data(..., exclude_drafts=True)` and
  apply the draft-root 403 from PR-S on, so the ring also stops showing drafts. PR-S's security audit covers the new parameter and shape; PR-U
  removes the old shape, makes `depth` default to 1, and its audit covers that removal. Existing gates
  kept (prefix resolution, confidential-root 403 `graph_withheld`, the
  404 race, `db_guard`); a **draft root** is 403 `graph_draft` and the client says "Drafts are not in the
  graph until published." `app.py` adds the route.
- **Wire shape:**

```json
{"scope": "all", "root": null, "depth": null,
 "nodes": [{"id": "…", "title": "Synthetic note", "tier": "vault", "source": null,
            "content_type": "note", "folder": "projects", "tags": ["planning"],
            "date": "2026-11-02", "distance": null, "community": 0}],
 "communities": [{"id": 0, "size": 18, "hub_ids": ["…", "…"],
                  "edge_counts": [{"to": 1, "n": 2}]}],
 "edges": [{"src": "…", "dst": "…", "kind": "wiki"},
           {"src": "…", "dst": "…", "kind": "derived", "rule": "shared_participant", "weight": 0.4,
            "evidence": {"shared_count": 3}}],
 "total_nodes": 1284, "truncated_nodes": 0, "truncated_edges": 0,
 "corpus_linked": true, "derived_built": true,
 "derived_mode": "backbone", "hidden_derived": 8572}
```

- **Confidentiality and drafts.** Both routes: `strict = not ctx.serve_confidential_titles`, passed to
  `graph_data` and to `graph_node_attributes`. Every count (`total_nodes`, truncation, the cap order's
  degree, `distance`) is computed after the confidential and draft gates, so none can count a withheld
  document. Tags ship only for documents in the gated set. `/api/graph` joins
  `tests/test_ui_confidential_titles_gate.py` as an unprompted surface, and both graph routes are in its
  `_KNOWN_GATED`. Because the gate test requests each route bare unless `_QUERY_STRINGS` (`:245`) says otherwise, PR-S
  adds `"/api/notes/{id_prefix}/graph": "depth=3"` there and keeps a bare-request case for the old shape
  until PR-U. Route tests pin traversal at depth 3: open → confidential → far and open → draft → far, with
  `far` absent, on both shapes; a test where the attribute read omits a depth-1 bridge node asserts the
  node behind it is dropped; the draft-root check is `root_state`, one statement. No route imports
  `brain.maintenance`, `brain.graph_rag`, `brain.connect` or any sync (import-rule test).

### 2.4 Client

- **Vendored layout engine** (`static/vendor/`, PR-L, §2.9).
- **`static/graph_model.js`** (pure, DOM-free, node-executed by `tests/test_ui_graph_model.py` as
  `test_ui_tree_nav.py` runs `tree_nav.js`): `VIEW_CONFIGS` (§2.5), `normalise`, `visible` (chips, orphan
  hiding after filters, tag nodes), `degree` (client-side, **post-filter**, as the old graph computed it),
  `radius`, `nodeColour`, `labelPlan` (truncation, hub boost, opacity by zoom, greedy collision culling),
  `search` (title + tags substring, match set, jump target), `diagnostics` and `lensActive` (§2.7),
  `neighbourInDirection` / `cycleNeighbour` (keyboard). It takes the visited set as an argument;
  `graph_tab.js` reads and writes `localStorage`, so the model stays DOM- and storage-free.
- **`js/graph_canvas.js` + `js/graph_input.js`**: `createGraphView(host, {view, onOpen, onHover,
  onSelect})` → `{setData, setFilters, setSearch, setLens, focusNode, fit, zoomBy, pause, resume,
  destroy}`. One `<canvas>` at `devicePixelRatio`, `ResizeObserver` → resize and refit. Simulation per
  the view config; **pre-settle 300 ticks before the first paint, recentre, then stop** (the old
  behaviour, `GI:1054,1067-1087,1099`): nothing drifts while idle; dragging pins the node and
  re-energises. Ticks are time-sliced (≤8 ms per frame; PR-S measured 28 ms, §2.13) with "Laying out…" in the status line. Draw on
  demand: edges batched per style (wiki/embed solid; derived dashed `[4,3]`), nodes per colour, labels
  with a `--paper` halo. Colours read from CSS custom properties, re-read on theme change (`data-theme`
  `MutationObserver` + `matchMedia`). Hit-testing by `simulation.find`, throttled to animation frames.
  Paused while hidden.
- **`js/graph_tab.js`** — the Graph tab (§2.6); exports `openGraph(mode, rootId)` for the rail card and ⌘G.
  `keys.js` reaches it only through `import("/static/js/graph_tab.js")` on the first ⌘G, so nothing
  graph-related loads at boot; `keys.js`'s global `/` focuses the search field of the **active** tab
  (the graph's search on the Graph tab), so the two never clash. **`js/graph_rail.js`** — the rail card (§2.8).
  **`js/workbench.js`** — Workbench mode (§2.7). **`js/graph.js`** — retired with the ring (§2.10).

### 2.5 View configurations (ported from v0.3.0)

| Setting | Rail "Graph view" (`QL:125-166`, `GT:177-195`) | Local (`GT:385-454`) | Global (`QL:167-252`) | Workbench (`QL:253-276`, `GT:356-377`) | Plain ("stock", `GI:396,518-543`) |
|---|---|---|---|---|---|
| Depth | 1 (control: 1-3) | 1 (control: 1-3) | all | all | all |
| Scale | 1.1 | 1.1 | 0.9 | 0.9 | 0.9 |
| Repel / centre / link distance | 0.5 / 0.3 / 30 | 3.0 / 0.05 / 240 | 4.5 / 0.05 / 280 | 4.5 / 0.05 / 280 | 4.5 / 0.05 / 280 |
| Radial force | no | no | yes (`0.8·min(w,h)/2`, 0.2) | yes | yes |
| Hide unconnected (default) | no | yes | yes | no | **yes** (GS-00) |
| Recency sizing | yes | yes | no | no | no |
| Search / chips | search | search + chips | search + chips | search + chips | none |
| Radius multiplier / exponent / ceiling | 1 / 0.5 / 10 | 2.5 / 0.85 / 25 | 2 / 0.85 / **12** (GS-00) | 2 / 0.85 / **12** (WB-scale) | 1 / 0.5 / 10 |
| Hub threshold (incident links) | 6 | 6 | 12 | 8 | — |
| Hub label multiplier | **1.3** (PR-U) | 1.7 | **1.3** (GS-00) | **1.3** (WB-scale) | **1.3** (GS-00) |
| Label max length | 30 | 10 | 20 | **20** (WB-scale) | 20 |
| Font size / opacity scale | **0.9** (PR-U) / 1 | 1.0 / 6 | 1.0 / 6 | 1.0 / 6 | 0.6 / 1 |
| Wiki edge alpha | 1 | 0.3 | 0.25 | 0.25 | 1 |
| Hub label budget (GS-00) | **yes** (PR-U) | no | yes | **yes** (WB-scale) | yes |
| Density-scaled edge alpha (GS-00) | **derived edges** (PR-U) | no | derived edges | **derived edges** (WB-scale) | every edge |
| Tag nodes (GS-00) | — | — | — | — | Off by default (chip: Off · Small · All) |

**WB-scale** marks the Workbench-at-scale follow-up to GS-00 (§2.7), which gives the Workbench Global's
values. Its density alpha is on derived edges only. On the clique fixture the written links are 327 of
10,017, and they are the links the owner wrote.

**PR-U** marks the rail card's owner-scale ruling (the coordinator's "apply the GS-00 budget rules so the
rail card stays calm at owner scale"). The hub budget, derived density and 1.3x hub names are the
Workbench's (a 1.7x hub name spanned half the 272 px card on the demo sandbox). Direct
neighbours take the first available slots at rest (§2.8). The hub budget governs
which farther hubs compete for the remaining space.
v0.3.0's 0.6 font is 7.2 px, which cannot be read in the card, so the rail draws at 0.9 (10.8 px). Its
initial fit may zoom up to **2.0** (`RAIL_FIT_MAX_ZOOM`), not 1.0: at 1.0 a 13-note graph was 120 px across
in a 250 px canvas. Its discs stop growing at zoom 1.0 (`discZoomMax`), so the fit spreads the notes
without swelling their discs over their neighbours' names. It keeps 14 px free over and under the fitted
nodes (`fitLabelRoom`), so no name is cut by the canvas's top or bottom edge. **The rail centres on the
open note** (`anchorRoot`): the root alone feels a `forceX`/`forceY` of 0.5 towards the layout centre, so
at depth 2-3 its own neighbours keep the inner ring. Every other view keeps the 1.0 fit cap, discs that
scale with the zoom, no label room and no root anchor.

Forces: charge `−100·repel` (`forceManyBody`), `forceCenter(centre)`, `forceLink.distance(linkDistance)`,
`forceCollide(radius)` ×3 iterations, optional `forceRadial` (`GI:1036-1043`). Zoom extent [0.25, 4]
(`GI:1844-1889`). Initial fit: 12% padding, never zoomed past 1.0 (`GI:1904-1933`; the rail card: 2.0, PR-U).
Node radius `clamp(2 + degree^exp, 2·mult, ceiling·mult)`, times the recency multiplier
`1 + clamp(1 − days/365, 0, 1)` where on (missing/invalid date → 1.0; future → 2.0) (`GI:245-268,1172-1200`).

### 2.6 The Graph tab (global, local, plain; and the "fullscreen" surface)

- A **"Graph" tab** between Notes and Ingest (`index.html:74-78`; `main.js:127`'s list; three places in
  `tests/test_ui_tabs_static.py`). `#tab-graph` is a `section.graph-pane` with its own
  `.graph-pane[hidden] { display: none }` (the `.shell[hidden]` trap, `layout.css:19-33`).
  `graph_tab.js` is dynamic-imported on first show, so nothing graph-related or vendored loads at boot.
- **Four modes**, which are the old four buttons' views: **Global**, **Local** (around a note, depth
  1-3), **Workbench** (§2.7) and **Plain** (the stock view). A segmented control in the toolbar switches
  them; the rail card's buttons open the tab in a given mode. **Escape** in the tab first clears search or
  focus, then returns to the previous tab (the old modals closed on Escape). **⌘G / Ctrl+G** opens the
  Graph tab in Local mode around the open note, and toggles back (the old shortcut, `GI:2229-2242`; it
  shadows the browser's find-next, as the old site did).
- **Toolbar:** search ("Search graph…"), Tier chips (All / Vault / Ingested), Source chips (All, then each
  source present in the payload, by count; the old fixed four are a subset), "Show unconnected", Colour by
  (Tier | Source), zoom −/+, Fit, List, Reload; the mode control; in Local, the depth control. Chip rules
  as old (`GI:188-224,588-653,764-832`): clicking a value toggles it, "All" resets the row, an empty
  set means no filter, a node missing the field passes, chips apply before orphan hiding; selections
  live for the session (module state, as old).
- **Colour** (old, `GI:1149-1170`): the current/root note `--accent`; tag nodes `--ink-muted` ring; else
  by **tier** — `--tier-vault`, `--tier-ingested` — or, in "Colour by Source", `--source-N` per source
  (≥3:1 each); in Plain, visited notes `--ink-muted` and everything else `--graph-dim`. A **legend** (DOM
  text, top-left of the canvas) names every colour in use and explains **solid = written link, dashed =
  derived link** — the missing explanation the owner flagged.
- **Labels** (old, `GI:159-177,1212-1232,1404-1467,1572-1634`): hubs (incident links ≥ the view's
  threshold) show the full title, larger, at full opacity; others are cut at the view's max length with
  "…" and faded by zoom (`opacity = max((k·opacityScale − 1)/3.75, 0)`), and at rest a non-hub label is
  further dimmed: to 0.15 of that in Plain (`GI:1420-1444`), and to **0.6** of that in Global and
  Workbench. Hover shows the title up to the canvas width. **Ruling (coordinator, 2026-12-25, design review M1):** v0.3.0's
  0.15 left non-hub labels at about 1.2:1 against the paper, so only hubs could be read and the rest
  looked like a rendering artefact in dark. The owner wants the graph *useful*: parity covers features,
  not unreadable labels. Global and Workbench rest at 0.6 (≥3:1), never below 0.5 while the zoom
  opacity allows it (so the phone's fitted zoom still reads, #179 design review), and collision
  culling still thins them; Plain, the stock view, keeps 0.15. **Ruling (the owner's "only the
  centre is labelled"):** in Local and in the rail,
  direct names that fit at rest are at full opacity. The rail also follows the 24-name
  limit in §2.8.
  **GS-00 label budget (Global, Plain and, since WB-scale, the Workbench; owner-directed):** only the top-k hubs by degree are labelled
  at rest, k = clamp(⌊canvas w·h / 90,000⌋, 6, 16), from those at or above the view's hub threshold
  (Plain: degree ≥ 1), ties by id. A resting non-hub label is cut at the view's max length (20
  graphemes) with "…". A budgeted hub's resting label normally keeps up to 28 graphemes, cut in the
  middle. Identical titles can share a label. When different titles collide, the cut extends
  one grapheme past the longest prefix a hub shares with its nearest title, to the end of
  the word that tells them apart, and a middle-cut tail under 4 graphemes becomes an end cut; the
  length grows past 28 only for a longer shared prefix (GS-00b MINOR-5, design MINOR-B, code H1). The
  collision set is the whole drawn graph's budget, not what is on screen, and the result is reused
  while the hubs and titles are unchanged. A hub label is measured at the weight it is drawn at. The
  full title, subject to the canvas width, shows for the hovered node, focused node and root. Under a Workbench lens it
  shows for the lens's selection and for the notes the lens lights, not for the root. The lens names
  at most k of the notes it lights, in the subject's relation order (`lensOrder`, degree as the
  tie-break and fallback), and none of the notes it dims (§2.7). A budgeted hub label is 1.3× in
  Global and the Workbench and 1.5× in Plain (GS-00b NIT-5). It fades with zoom like the others,
  floored at 0.7, and drops to a quarter of that while another node is hovered or focused, unless it
  is one of that node's neighbours (GS-00b NIT-1). A resting non-hub label in a budgeted view fades in
  across zoom opacity 0.40–0.50: none below, half its resting alpha at 0.45, all of it from 0.50
  (GS-00b NIT-6; Global's resting alpha is then at least 0.45, about 3:1 on the paper; Plain keeps its
  0.15 dim). So at fit only the budgeted hubs are labelled; the hovered node's neighbours are lit at 1
  whether or not they are hubs. Past `HOVER_CAP_FROM` = 48 lit neighbours (3 × the largest k;
  fixed, so a resize does not change which names show) the hovered or focused node's neighbours
  are named like a lens's lit notes: at most k, best connected first, and 4 px of vertical air
  between them when more than k are on screen (NIT-A, GS-00b design review: hovering the
  Workbench's largest hub stacked every neighbour that fitted into one block). Below 48 a hover is
  unchanged, with no cap and no air: every neighbour that fits is named. That is what hover is for,
  and a 20-link hub never crowded (PR #203 design review M1, m1). An unbudgeted view (rail, Local)
  is unchanged.
  **Density-scaled edge alpha:** an edge's alpha is base × clamp(√(1,500 / drawn edges), 0.08 / base, 1).
  In Global and the Workbench this applies to derived edges only; in Plain, to every edge. An edge a
  Workbench lens lights is drawn at its full alpha, unscaled (§2.7).
  **Links (GS-01).** Global and Plain each remember Strong, Backbone (default) or All within
  the tab session. Offer the control for shared-participant links, possible omissions under
  caps when derived links exist, or a nondefault choice. Keep URLs unchanged. Re-fetch and lay out a changed dataset, retaining applicable focus, search and
  filters. Keep positions for an unchanged dataset. The link legend sits above the canvas or List. It explains
  the mode and counts links hidden by Strong or Backbone separately from links filtered out,
  even with Filters folded. An empty Strong view with hidden links suggests Backbone and
  keeps Show unconnected available. Count a nondefault mode in the Filters badge. At 780 px and below, fold filters.
  At 400 px and below a lit badge replaces the chevron and leading icon. At 1280 px and above
  reserve row two for Tier and Source in Global, Local and Workbench, with Depth first in Local.
  At 781–1279 px wrap filter groups below the tools where needed. Plain keeps one row at 781 px
  and above, stacking group labels at 781–959 px. A Backbone
  payload is reused for an all-links view only when it hid nothing and no node or edge was cut by a
  cap. The hover tooltip lists at most 8 relations, then "+N more" (GS-00b NIT-2).
  The count stays inside the visible canvas on phones. If the list is too tall, the tooltip
  shortens each relation to two lines, then one if needed.
  Placement below the circle (`y + r + 3`), or centred inside a hub that fits it. **Collision culling**
  (new): labels are placed in priority order (hovered > root > neighbours of hovered > hubs by degree >
  the rest) and a label overlapping a placed one is skipped for that frame. A label that would sit across
  another node's disc moves above its own node when that slot is clear; otherwise it is skipped, except
  the hovered/focused node, the root, the hovered node's neighbours, the labelled depth-1 neighbours and
  hubs, which keep the slot below (PR-S design review m6, n1-n3).
- **Hover** (old, `GI:1255-1298,1469-1495`): the node and its neighbours stay; others fade to 0.2; active
  links take `--accent`, inactive go to 20% of their alpha. A **tooltip** (DOM, text only, +12 px from
  the pointer, max 260 px) lists the node's derived relations, one per line: "Other title — 3 shared
  participants · 0.40" (G14) (`GI:1311-1355`); it now has real weights. BT pins the line for each rule
  and, under titles shown with bodies withheld, the rule name alone for an edge with a confidential
  endpoint.
- **Click** opens the note in the Notes tab (through the lazy `inspector.js` import, so the unsaved-draft
  guard applies); a press longer than 500 ms or moving ≥4 px is a drag, never an open (`GI:1797-1842`).
  On touch, a tap selects (tooltip + card) and "Open note" opens.
- **Search** (old, `GI:575-587,1692-1794`): 100 ms debounce, case-insensitive substring over title **and
  tags**; matches full opacity, others 0.2; an edge stays lit only if both ends match; Enter jumps (centres,
  zooms to 2×, focuses) to the title match with the lowest substring index (tag-only matches are not
  jump targets); the count is announced ("4 matches"); cleared on note navigation.
- **Visited** (old, `GI:137-146,2085`): opened note ids in `localStorage` `brain-ui-graph-visited`
  (newest 500 ids, no titles), used by Plain mode's colouring.
- **Plain mode**: every brain extension off (`GI:518-543`): tier colours, dashes, recency and chips
  off; radius `2 + √degree` clamped [2, 10]. **GS-00 (owner-directed):** orphan hiding is **on** behind
  "Show unconnected" (default off), and tag nodes (`tag:<name>`, label `#tag`, `--paper` fill with an
  `--ink-muted` ring) are **off** by default, behind a **Tags** chip: Off · Small (tags used by 2-20
  notes; the chip's tooltip says so) · All. Tags change the layout universe, so a change re-lays out with kept positions.
- **Accessibility** (gate 5): the canvas host is one tab stop (`tabindex="0"`,
  `aria-roledescription="graph"`, an `aria-label` with node and link counts, `aria-describedby` the key
  help). Arrows move to the neighbour nearest that direction (else the nearest node in that half-plane);
  `]` / `[` cycle neighbours by title; Enter opens; `+` / `-` zoom; `0` fits; `/` focuses search; each
  move announces "title, tier, N links" once. The focused node gets a 3 px `--accent` ring. Tab leaves.
  **List** opens the text alternative: a table of the visible nodes (title button → opens the note,
  folder, tier, source, links, date), sorted by links, 50 rows at a time, following every filter.
- **Reduced motion:** no eased camera moves, no label tweens; drag moves only the dragged node (no
  re-energise). The pre-settle already means nothing moves at rest.
- **Freshness:** `store.js` gains `corpusRevision()`, bumped by `bumpNoteRevision` (so every save), note
  create (`main.js:90-110`), delete and move (`inspector.js`), and a settled ingest job (`jobs.js`), all
  wired by PR-N; the tab refetches on show when it changed; Reload always refetches;
  surviving nodes keep their positions.

### 2.7 The Workbench (Graph tab, Workbench mode)

Ported from `GI:334-385,880-1000,924-961`; `GS:332-490`.

- Layout: lens rail (9.5rem) | canvas | inspector (18rem); stacks below 900 px. Stacked, the inspector
  takes its natural height and scrolls with the tab, its four metrics on one row (PR-T design review m1:
  a 14rem cap made a scroller inside the scrolling tab, mostly filled by the metric boxes); the stacked
  canvas keeps `max(22rem, 60svh)`, so the graph holds the first screen (round 2, m6). Grounds from
  tokens (the old inspector's hard-coded `#202124` is replaced).
- **Selection:** starts on the open note; **hover selects** (as old), keyboard focus selects, click opens.
- **Diagnostics** (per render, on the post-filter graph): incoming / outgoing counts from **wiki and embed
  edges by direction**; a **derived** count (derived edges are undirected in storage, so they are counted
  once, not as in- or outgoing — a recorded deviation from v0.3.0, which counted them in the fence's
  direction); issues: "no backlinks" (incoming 0), "no outgoing links" (outgoing 0, except tag nodes),
  "low-confidence derived relation" (any derived edge with weight < 0.5 — dead in v0.3.0, live now).
  Weights are fixed per rule (`vault/derived_links/rules.py`: shared thread 1.0, same-day participant
  0.7, shared participant 0.4), so in practice this flags notes **linked only by a shared participant**;
  the issue label says so: "low-confidence relation (shared participant only)".
- **Lenses** (the rail, with the old hint text): Overview ("All useful relations": selected + neighbours),
  Incoming ("Who points here"), Outgoing ("What this references"), Missing ("Thin or unlinked nodes":
  incoming 0 or outgoing 0), Suspicious ("Low-confidence edges"), Evidence ("Derived relations": nodes with
  a derived edge; all derived links lit). Inactive nodes 0.2, inactive links 20%, inactive labels faded.
- **Inspector:** title; `tier / source`; a 2×2 metric grid (incoming, outgoing, derived, issues);
  **NEEDS REVIEW** (the issue labels, or "No obvious graph issues from available data."); **STRONG
  RELATIONS** (top 5) — ranked: written links first, then derived by weight descending (v0.3.0 listed the
  first 8 neighbours unranked; a recorded improvement); among written links, linked both ways before one
  way, then the partner with more links, then title, and "+N more" when the list is cut (PR-T design
  review M2: by title alone, five daily notes crowded out the hubs). Each relation a button that selects
  it, with the tooltip's line for a derived one (the rule alone when evidence is withheld). Empty
  states as old ("Select a node to inspect relations.").
- **Recorded departures (PR-T).** Incoming and Outgoing keep the selected node lit (v0.3.0 dimmed it,
  which hid the subject of the question). Suspicious lights only the low-confidence links (v0.3.0 lit
  the selected node's links, which said nothing about confidence). Missing with nothing selected lights
  only links between two missing nodes (v0.3.0 left every link lit). At ≤599 px the lens hints are not
  drawn; each button keeps its hint as `aria-description`. The notes a lens lights are labelled at full
  strength and placed first; the ones it dims are placed last and faded (PR-T design review M1). Under a
  lens the selection (its ring) is labelled in full even when the lens does not light it, and the open
  note follows the lens like any other note (round 2, m7). A lens that narrows to nothing says so in one
  line under the rail (design review m2), in a live region that stays rendered so the change is
  announced; Missing, Suspicious and Evidence count the selection too, so that line never contradicts a
  lit selection (code review round 2). A relation button moves the keyboard to the new note's title.
- **At scale (WB-scale, the GS-00 follow-up).** The Workbench takes Global's GS-00 settings (§2.5): a
  24 px radius ceiling, 1.3× hub labels, the hub label budget with 20-grapheme truncation and the zoom
  fade, and density-scaled alpha on derived edges.
  - A lens still says what it is about. Its selection (or the open note, with no lens) and the notes it
    lights keep their full titles at full strength, ranked above the budget.
  - The lens names at most k = clamp(⌊canvas w·h / 90,000⌋, 6, 16) of the notes it lights, in the subject's
    relation order (`lensOrder`, degree as the tie-break and fallback; see below).
    Without this cap a hub selected in Overview stacked 21 full titles over the cluster. A lit note past
    the cap is named on hover or focus. The selection and hover/focus are never capped.
  - A note the lens dims gets no label. It was placed faded to about 0.03, which was noise: 61 labels at
    2560. This replaces "inactive labels faded" above for the Workbench.
  - **The subject stands out (PR #193 design review MAJOR-1).**
    - Its disc and ring (plus 6 px) are a hard keep-out for every other label, exempt labels and hubs
      included. The hovered or focused node's disc is a keep-out too, in every view.
    - A label whose below slot crosses a keep-out moves above. If the slot above crosses one too, the
      label is culled.
    - The subject's label is bold (700), one step (1.15×) over a hub label, and in `--accent`, the
      ring's colour. That is at least 4.5:1 on the paper halo in both themes (browser-tested).
  - **The lit notes named** follow the subject's relation order: the inspector's STRONG RELATIONS
    order (written links first, both ways before one way, then derived by weight), passed by
    workbench.js as `lensOrder`. Degree breaks ties and is the fallback.
  - **Spacing and width.** When a lens lights more notes than it may name, full-title lens labels
    (the subject and the lit notes) keep 4 px of vertical air between them. A lens that can name
    every lit note adds no air, so each one is still named (PR-T M1). A full lens, subject or
    hovered title wider than the canvas less 4 px is cut at the end with "…". An oversized
    resting hub label is cut at the start to preserve its distinguishing tail. The hover
    tooltip lists derived relations only.
  - **The lens edge cap (the lens-cap follow-up, team-lead ruling).** Evidence and Suspicious (with
    or without a selection) and Missing with nothing selected light derived links across the whole
    graph; drawn at the full 0.4 they brought the derived hairball back. Those lenses now keep at most
    `LENS_EDGE_BUDGET` = 40 of the derived links they light. The 40 are ranked: the selection's own
    links first, then weight, then the better-connected pair (the sum of the two ends' links in view),
    then a stable key, so the same links win whatever order they arrive in. The ranking is computed
    once per shown graph and lens; a new selection (hover) only re-picks.
    - The kept links are drawn in their own style (`STRONG_EDGE`): 1.5 px, a [6, 3] dash, alpha
      0.9, the derived-link colour (never the accent, which is hover's), stroked over the rest. A
      full-alpha 0.5 px dash did not stand out of the faint ones (PR #199 design review MAJOR).
    - The rest stay lit (not dimmed) at the density alpha. Written links are never capped.
    - The live status line under the rail counts them: "Strongest 40 derived links shown; +N more
      lit." Stacked (below 900 px) its row is held even when empty, so choosing a capped lens does not
      move the canvas.
    - Missing with a selection lights only the selection's links and is not capped, nor are Overview,
      Incoming and Outgoing (all about the selection), as the ruling says.
    - **Recorded departures from the ruling:** (1) Suspicious is capped with a selection too: it lights
      the same graph-wide set either way, and the selection's links rank first. (2) The budget is a
      fixed 40, not scaled to the canvas, so the count read out does not change when the window does.
    - With every clique link at weight 0.4, the pair tie-break decides the 40.
  - **The subject's clear space.** The lens subject's label keeps `SUBJECT_LABEL_AIR` = 8 px clear on
    every side. A lit name, bold hub names included, that would sit closer is not drawn there (PR
    #193 design nit: a lit hub's bold name stacked 4 px under the subject's).
  - The edges a dimming lens lights are drawn at their full alpha with no density factor. Dimmed edges
    are density-scaled, then faded to 20%.
  - A lens that dims nothing (Overview with no selection) leaves every edge density-scaled, as in
    Global.

### 2.8 The rail's "Graph view" card (the old sidebar)

- Top of the right rail (U2-12), full rail width (18-20rem), with a **drawing area 16rem tall** (the card
  about 26rem; PR-U's design review: a 22rem card left a 194 px canvas) — **ruling:** taller than the
  old `.graph-outer`'s 250 px (`GS:246-253`) to leave more space for direct names at rest.
  The "bigger" the owner asked for is the full-pane Local mode, one button or ⌘G away. The card,
  in the Rail view config (§2.5): local graph of the open note, labels with hub boost and collision
  culling, recency sizing, the legend (compact: two tier dots and solid/dashed), drag, ⌘/Ctrl+wheel or
  pinch zoom (a plain wheel scrolls the rail — a wheel that zooms inside a scrolling column is a trap),
  hover highlight + tooltip, click to open.
- **"Search graph…"** above the canvas (old `GI:575-587`, sidebar: search, no chips).
- **The four buttons** (old `GT:263-351`, top-right of the card, icon buttons 28 px at ≥1280 with a fine pointer,
  44 px at ≤1279 px or on a coarse pointer): **Local graph** (Graph tab, Local, around this note), **Workbench**, **Global graph
  (plain)**, **Global graph** — each with a label tooltip and `aria-label`, Lucide icons
  (`maximize-2`, `scan-search`, `grid-3x3`, `globe`).
- Test (BR): at rest at 1440, every depth-1 neighbour of a 12-neighbour synthetic note has a visible label
  unless culled by an overlap, and at least 8 are visible.
- A **depth control** (1 | 2 | 3, default 1, persisted in `brain-ui-graph-depth`) under the canvas — new.
- States: loading (nothing, as today), no links in the corpus ("No links in this vault yet — run `brain
  vault sync`." and, when derived is unbuilt in the tab, "Derived links come from `brain vault
  relink-derived`."), isolated note (the card shows the lone node and "No links to or from this note"),
  confidential root under the strict lens ("The graph is hidden for confidential notes on this server.",
  never asked, mirrored by `graphRefusedHere`), draft root ("Drafts are not in the graph until
  published."), failure (silent, the `perNoteFetch` rule). One `perNoteFetch` per depth
  (`endpoint: "graph?depth=N"`); `note_fetch.js` is unchanged. None offers to run a build.

### 2.9 Vendoring (PR-L)

- `scripts/vendor_static.py` (maintainer tool, stdlib only, run by hand): a pinned table (package,
  version, tarball URL, npm sha512 integrity) for `d3-force`, `d3-quadtree`, `d3-dispatch`, `d3-timer`
  and `lucide-static@1.89.0` (the icon subset; pinned, so the list below is checked against one
  version); downloads, verifies, extracts `dist/<name>.mjs` + `LICENSE`
  (d3) and the listed icon SVGs (Lucide), rewrites **only** the three bare specifiers in `d3-force.mjs`
  to `/static/vendor/<name>.js`, and writes `static/vendor/<name>.js`, `<name>.LICENSE.txt`,
  `static/vendor/lucide-icons.js` (path data as a frozen object, generated) and `SOURCE.txt` (versions,
  URLs, integrities, upstream and shipped SHA-256, the exact rewrite, licences, update steps —
  `static/fonts/SOURCE.txt`'s model).
- `.js`, not `.mjs` (proven `text/javascript` across the suite). `pyproject.toml`: `"static/vendor/*.js"`,
  `"static/vendor/*.txt"` with the nested-directory comment. PR-L puts the vendor files in `JS_OPT_OUT`
  ("vendored upstream code, byte-checked by `tests/test_ui_vendor.py`") and PR-M puts `display_name.js` there
  with `tree_nav.js`'s reason (pure, node-executed); PR-N's discovered roster turns both into location
  rules (§3), so `graph_model.js` (PR-S) needs no roster edit.
- `tests/test_ui_vendor.py`: the upstream SHA-256s and npm integrities are **literals in the test** (so editing a
  vendored file and `SOURCE.txt` together still fails); `scripts/vendor_static.py --verify` re-downloads and
  compares; the vendored files contain none of `fetch`, `XMLHttpRequest`, `WebSocket`, `eval`,
  `Function(`, `importScripts`, `sendBeacon`; `lucide-icons.js` holds only a fixed set of SVG elements and
  attributes, enforced by the generator and by `icons.js`; vendored files do not rely on the offline
  scan's `www.w3.org` exemption. Also: SHA-256s match `SOURCE.txt`; undoing the recorded rewrite reproduces the
  upstream SHA-256 (the rewrite is the only change); licences present; vendor imports stay inside
  `/static/vendor/`; under node, a seeded 4-node simulation gives identical positions twice.
- **The Lucide subset (complete for this round).** Chrome: `menu`, `sun`, `moon`, `search`, `x`, `plus`,
  `chevron-left`, `chevron-right`, `chevron-down`, `circle-dot`, `panel-left`, `panel-right`, `copy`,
  `arrow-left`, `arrow-up-right`, `folder`, `folder-open`, `folder-input`, `trash-2`, `tag`, `tags`,
  `calendar-range`, `info`, `circle-alert`, `circle-check`, `loader-circle`. Content types: `file-text`,
  `calendar-days`, `mic`, `user`. Sources (one per kind in today's two emoji tables): `mic` (krisp, voice),
  `message-square`, `mail`, `calendar`, `pen-line`, `sprout`, `ticket`, `git-pull-request`, `sticky-note`,
  `notebook`, `camera`, `code`, `globe`, `bookmark`, `file` (fallback). Rail cards: `waypoints`, `list-tree`,
  `link`, `arrow-down-left`. Graph: `zoom-in`, `zoom-out`, `maximize`, `list`, `refresh-cw`, `maximize-2`,
  `scan-search`, `grid-3x3`. Ingest and Agent: `upload`, `inbox`, `history`, `send`. The generator fails
  when a listed name is missing from the pinned version. A wave PR that needs an icon not on this list
  stops and tells the coordinator (§3), because the vendored files and the test's hash literals are
  PR-L's.
- No vendor file is reachable at boot (browser test: no `/static/vendor/` request before the Graph tab or
  a note with a rail graph is shown; the icon module is the exception and is small, ~10 KB).

### 2.10 Retiring the ring (PR-U)

`graph_layout.py`, `routes_graph.GRAPH_CAP`, `tests/test_ui_graph_layout.py`, `tests/ui_graph_geometry.py`
and the ring's browser suites (`test_ui_browser_graph.py`, `…_graph_layout.py`, `…_graph_labels.py`,
`…_graph_refit.py`) go. PR-U's body lists **every** test function in them as **ported** (new name) or
**retired** (reason). **Ported, not retired** (each keeps a test in its new home): block order (now the rail
order) and the pre-save response guard (`test_ui_browser_inspector_blocks.py`,
`test_ui_browser_refresh.py`); the confidential-root 403 and its client mirror; the 404 race; typed 400s;
the 503; the `corpus_linked` notice; truncation counted after the gate; the no-build import rule; hover
lighting only incident edges; titles reaching the DOM/canvas as text. `ui_graph_harness.py` is
imported by `test_ui_browser_related.py:31`, `test_ui_browser_refresh.py:26` and
`test_ui_browser_inspector_blocks.py:29` (plus the ring suites and `ui_graph_geometry.py:45`; the
mentions in `test_ui_browser_tabs.py`, `ui_ingest_harness.py` and `ui_draft_harness.py` are docstrings);
it is kept with its stub moved to the new wire shape. PR-U also rewrites the ring selectors in
`test_ui_browser_related.py:421-490` (`#inspector > figure.local-graph … svg`, `r.endswith("/graph")`) and
the ring parts of `test_ui_routes_graph.py` (the `graph_layout`/`RING_RADIUS` imports `:24,27`, the x/y/r
shape `:184-238`, the module list `:458`).

### 2.11 Parity table

Every v0.3.0 graph feature → its old home → the new design → the test that pins it. Test files:
**GM** `test_ui_graph_model.py` (node), **GP** `test_ui_graph_payload.py`, **RG** `test_ui_routes_graph.py`,
**BT** `test_ui_browser_graph_tab.py`, **BR** `test_ui_browser_graph_rail.py`, **BW**
`test_ui_browser_workbench.py`, **VN** `test_ui_vendor.py`.


**2.11a Function by function** (`v0.3.0:quartz/components/scripts/graph.inline.ts`, every named function
and handler, in file order). Status: **Ported** (same behaviour, new home), **Superseded** (the
owner-visible behaviour is kept by a different mechanism, named), **Dropped** (with the owner-visible
reason).

| GI lines | Function | Status | New home / reason |
|---|---|---|---|
| 138-146 | `getVisited`, `addToVisited` | Ported | `graph_model.visited()`; `localStorage brain-ui-graph-visited`, newest 500 ids |
| 160 | `shortLabel` | Ported | `labelPlan()` truncation, grapheme-safe (`Intl.Segmenter`) |
| 245-268 | `recencyMultiplier`, `parseMtime` | Ported | `recency()`; parses the payload's ISO `date` |
| 273 | `escapeHtml` | Superseded | no HTML strings exist: canvas `fillText` and DOM `textContent` |
| 289 | `formatDerivedMeta` | Ported | `derivedLine()`: rule phrase + weight + evidence summary (G14) |
| 300 | `drawDashedLine` | Superseded | Canvas `setLineDash([4, 3])` |
| 334-385 | `computeGraphDiagnostics` | Ported | `diagnostics()` (derived counted once, §2.7) |
| 387-1993 | `renderGraph` (the 1,600-line body) | Superseded | split into `graph_tab.js` (data, controls), `graph_model.js` (rules), `graph_canvas.js` (draw), `graph_input.js` (input); the rows below are its parts |
| 395-430 | chip re-render guard, `rerenderForChipChange` | Superseded | filters apply in place on one live view; there is no teardown to race |
| 430-470 | config destructuring | Ported | `VIEW_CONFIGS` (§2.5) |
| 540-660 | controls: search input, chip rows, "Show unconnected" | Ported | Graph tab toolbar; rail card search |
| 608-653 | chip click handlers | Ported | toolbar chips, same toggle/All/empty-set rules |
| 655-700 | `fetchData` of `contentIndex.json`, link records | Superseded | `GET /api/graph`, `GET /api/notes/{id}/graph?depth=` (§2.3) |
| 697-710 | tag nodes and tag edges (`showTags`) | Ported | Plain mode, built client-side from node `tags` |
| 713-732 | depth BFS | Superseded | server-side rooted BFS (`graph_data` `_bfs_frontier`), `distance` on the wire |
| 733-832 | filter pass: tag nodes, chips, orphans | Ported | `visible()`, same order (orphans last) |
| 798-809 | hide by frontmatter | **Dropped** | no v0.3.0 view enabled it, so the owner never saw it; the data (`hideByFrontmatter` keys) is not on the wire |
| 876 | `titleFor` | Ported | model lookup |
| 880-922 | `renderWorkbenchShell` | Ported | `workbench.js` shell (§2.7) |
| 924-961 | `updateWorkbenchInspector` | Ported | inspector, relations ranked (§2.7) |
| 963-1000 | `applyWorkbenchMode` | Ported | `lensActive()` |
| 1036-1043 | force set-up | Ported | same forces and strengths |
| 1054-1099 | pre-settle 300 ticks, recentre, stop | Ported | time-sliced, same end state |
| 1134 | `cssVar` | Ported | colours read from custom properties, re-read on theme change |
| 1149-1170 | `color` | Ported | `nodeColour()` + "Colour by Source" |
| 1172-1200 | `nodeRadius` | Ported | `radius()` |
| 1202 | `unscaledLabelSize` | Ported | cached `measureText` |
| 1212-1232 | `placeNodeLabel` | Ported | `labelPlan()` placement + collision culling (new) |
| 1255-1298 | `updateHoverInfo` | Ported | hover state, same fades |
| 1328-1355 | `showTooltipForNode`, `hideTooltip` | Ported | DOM tooltip, text only |
| 1360-1690 | `renderLinks`, `renderLabels`, `renderNodes`, `renderPixiFromD3` | Superseded | Canvas draw passes, same visual rules, drawn on demand |
| 1692-1794 | `applySearchHighlight`, input and Enter handlers | Ported | `search()` + toolbar/rail inputs |
| 1803-1830 | `dragstarted`, `dragged`, `dragended` | Ported | pointer events in `graph_input.js` |
| 1844-1889 | d3-zoom set-up | Superseded | hand-written wheel/pinch/keys zoom, same extent (G3) |
| 1904-1933 | initial fit | Ported | `fit()` |
| 1938 | `animate` | Superseded | draw on demand; no continuous animation loop at rest |
| 1994 | `cleanup` | Ported | `destroy()` |
| 2055-2080 | `cleanupLocalGraphs`, `…Global…`, `…LocalFullscreen…`, `…Workbench…` | Superseded | one view instance per surface, each with `destroy()` |
| 2080-2090 | nav handler: mark visited, clear search | Ported | on `openNote` |
| 2092 | `renderLocalGraph` | Ported | rail Graph view card (§2.8) |
| 2106 | `handleThemeChange` | Ported | theme observer |
| 2121, 2142 | `renderGlobalGraph(stockMode)`, `hideGlobalGraph` | Superseded | Graph tab Global and Plain modes; Escape returns |
| 2167, 2187 | `renderLocalFullscreenGraph`, `hideLocalFullscreenGraph` | Superseded | Graph tab Local mode around the open note: the same full-pane graph with search and chips; Escape returns to the note |
| 2198, 2218 | `renderWorkbenchGraph`, `hideWorkbenchGraph` | Superseded | Graph tab Workbench mode |
| 2229 | `shortcutHandler` (⌘/Ctrl+G) | Ported | toggles the Graph tab in Local mode |
| 2248-2292 | the four icon click handlers | Ported | the rail card's four buttons |

One function is dropped (hide-by-frontmatter, never enabled). `Graph.tsx` and `graph.scss` features are
in 2.11b.

**2.11b Feature by feature** (including `Graph.tsx`, `graph.scss`, `quartz.layout.ts`):

| # | Feature | v0.3.0 | New design | Test | Status |
|---|---|---|---|---|---|
| 1 | Force simulation | `GI:41-57,1036-1043` (d3 + PixiJS) | Vendored d3-force, Canvas 2D (§2.4, §2.9) | VN determinism; BT draws | Ported (PixiJS → Canvas 2D) |
| 2 | Per-view force parameters | `QL:125-276`, `GT:177-454` | `VIEW_CONFIGS` (§2.5) | GM configs pinned | Ported |
| 3 | Pre-settle 300 ticks, recentre, stop | `GI:1054,1067-1087,1099` | Same, time-sliced (§2.4) | BT no frames at rest | Ported |
| 4 | Initial fit, 12% padding, ≤1.0 | `GI:1904-1933` | Same + Fit button, `0` key | BT fit bounds | Ported |
| 5 | Zoom/pan, extent [0.25, 4] | `GI:1844-1889` | Wheel, pinch, buttons, keys; same extent | BT zoom clamp | Ported (rail: ⌘/Ctrl+wheel; a plain wheel scrolls the rail) |
| 6 | Drag pins and re-energises | `GI:1797-1842` | Same; reduced motion: no re-energise | BT drag; BT reduced motion | Ported |
| 7 | Click navigates (<500 ms) | `GI:1797-1842` | Opens in Notes via the draft guard; 500 ms and 4 px | BT click vs drag | Ported |
| 8 | Degree radius with exponent, clamp, multiplier | `GI:1172-1200` | `radius()` per view (§2.5) | GM radius bounds | Ported |
| 9 | Recency multiplier (1-year linear) | `GI:245-268` | Same, rail and local views | GM recency cases | Ported |
| 10 | Hub definition per view | `GI:171,1568-1575`, `GT:132-137` | Same thresholds | GM hub sets | Ported |
| 11 | Hub labels: full, larger, bright | `GI:1434-1440,1884` | Same | GM `labelPlan` | Ported |
| 12 | Label truncation per view | `GI:159-163,1572,1612-1634` | Same lengths, grapheme-safe | GM truncation | Ported |
| 13 | Label placement (below, or inside a hub) | `GI:177,1212-1232` | Same | GM placement | Ported |
| 14 | Label opacity by zoom, resting non-hub dim 0.15 | `GI:1575-1590,1404-1467,1420-1444` | Same in Plain; Global/Workbench rest at 0.6 (ruling 2026-12-25, §2.6: 0.15 was unreadable); rail and Local prioritize depth-1 neighbours at rest (ruling, §2.6) | GM opacity | Ported (Global/Workbench/rail/Local superseded by the §2.6 rulings) |
| 15 | Label collision avoidance | — (a §6.3 gap) | Greedy priority culling | GM no overlaps | New |
| 16 | Hover focus: neighbours kept, others 0.2 | `GI:1255-1298,1469-1495,1604-1640` | Same, `--accent` active links | BT hover pixels | Ported |
| 17 | Wiki edge solid, alpha per view | `GI:1360-1393` | Same | GM edge styles | Ported |
| 18 | Derived edge dashed [4,3], 0.5 px, 0.4 | `GI:1963-1985,296-332` | Same | GM edge styles | Ported |
| 19 | Derived tooltip on node hover (rule, weight) | `GI:1311-1355,289-294` | Same, text-only, real weights | BT tooltip text | Ported |
| 20 | Tag nodes (stock only) | `GI:697-710,1593-1603` | Plain mode | GM tag nodes; BT plain | Ported |
| 21 | Local depth BFS / global | `GI:713-732` | Rooted route depth 1-3; `/api/graph` | RG depth; GP distance | Ported |
| 22 | In-graph search, title + tags, 100 ms | `GI:575-587,1692-1794` | Same + announced count | GM search; BT search | Ported |
| 23 | Search Enter jumps | `GI:1750-1786` | Same, centres and focuses | BT jump | Ported |
| 24 | Search survives chips; cleared on navigation | `GI:2090` | Same | BT search persistence | Ported |
| 25 | Tier chips All/vault/ingested | `GI:188-216,588-633,764-792` | Same | GM filters; BT chips | Ported |
| 26 | Source chips | same | From the payload's sources; colours `--source-1…8` go to the 8 most frequent sources in the payload, the rest share `--source-other` and the legend says "Other" | GM; BT | Ported |
| 27 | "Show unconnected" (degree 0 after filters) | `GI:218-224,565-568,634-653,815-832` | Same, default per view | GM orphans | Ported |
| 28 | Chip state survives navigation | module state | Same (session) | BT | Ported |
| 29 | Hide by frontmatter | `GI:798-809` (unused) | **Not ported** (unused in every view) | — | **Dropped**: no v0.3.0 view enabled it (`QL` sets no `hideByFrontmatter`), so the owner never saw it |
| 30 | Visited tracking | `GI:137-146,2085` | `brain-ui-graph-visited`, 500 ids | BT plain colour | Ported |
| 31 | Stock view | `GI:396,518-543` | Plain mode | BT plain | Ported |
| 32 | Tier colours, current indigo | `GI:1149-1170`, `TK:115-116,174-175` | `--accent` current, `--tier-*`, + legend | BT contrast; BT legend | Ported |
| 33 | Source colours (unreachable then) | `TK:124-127` | "Colour by Source" | BT | Ported |
| 34 | Draft and confidential excluded | `CI:417-420` | `exclude_drafts`, titles lens; counts after gates | RG; gate test | Ported |
| 35 | ⌘/Ctrl+G local fullscreen | `GI:2229-2242` | Graph tab, Local mode | BT shortcut | Ported |
| 36 | Escape closes | upstream `util.ts` | Escape returns to the previous tab | BT escape | Superseded: Escape returns to the previous tab |
| 37 | Fullscreen modals | `GS:281-330`, `GI:2121-2227` | The Graph tab (full pane) | BT | Superseded by the Graph tab (full pane) |
| 38 | Sidebar Graph View panel, 250 px | `GT:254-257`, `GS:246-253` | Rail card (§2.8) | BR | Ported |
| 39 | Sidebar search | `QL:149-157` | Rail card search | BR | Ported |
| 40 | Four view buttons | `GT:263-351` | Rail card buttons → tab modes | BR | Ported |
| 41 | Theme change re-renders | `GI:2106-2113` | Colours re-read on theme change | BT both themes | Ported |
| 42 | Resize re-render (≥2 px, 120 ms) | `GI:1519-1544` | `ResizeObserver` resize and refit | BT resize | Ported |
| 43 | Re-render guard on chip clicks | `GI:186,238,410-430` | Not needed (no re-render on chip; filters are incremental) | GM | Superseded: filters apply in place, nothing re-renders |
| 44 | Workbench shell (rail, canvas, inspector) | `GI:880-922`, `GS:332-490` | §2.7 | BW layout | Ported |
| 45 | Workbench diagnostics | `GI:334-385` | §2.7 (derived counted once) | GM diagnostics | Ported |
| 46 | Six lenses | `GI:886-893,963-1000` | §2.7 (Suspicious live) | GM lenses; BW | Ported |
| 47 | Workbench inspector, metrics, NEEDS REVIEW, STRONG RELATIONS | `GI:924-961` | §2.7 (ranked) | BW | Ported |
| 48 | Hover selects in Workbench | `GI:869,1604-1607` | Same + keyboard focus selects | BW | Ported |
| 49 | Workbench stacks <900 px | `GS:332-490` | Same | BW at 768 | Ported |
| — | New | — | Keyboard traversal, list view, depth control, colour-by-source, legend, reduced motion, honest states | BT/BR a11y | New |

### 2.12 Degraded states

| State | Graph tab | Rail card |
|---|---|---|
| Loading | "Loading the graph…", toolbar disabled | nothing |
| Laying out | "Laying out…" | same, inline |
| No links anywhere (`corpus_linked` false) | the nodes as dots + "Nothing in this brain is linked yet. Wiki links appear when vault notes are synced (`brain vault sync`); derived links come from `brain vault relink-derived`." | "No links in this vault yet — run `brain vault sync`." |
| No derived links (`derived_built` false) | the graph + "Derived links have not been built (`brain vault relink-derived`)."; Evidence lens and derived chip disabled | the graph |
| Empty corpus | "Nothing to draw yet. Add a note or ingest something." | no card |
| Over the cap | "Showing 3,000 of 5,210 notes, most connected first." | "+N more not shown" |
| Everything filtered out | "No notes match these filters." + Reset | — |
| Confidential root, strict | — (omitted from the global graph) | "The graph is hidden for confidential notes on this server." |
| Draft root | — | "Drafts are not in the graph until published." |
| Database down (503) | "The graph could not be loaded: the database is unavailable." + Retry | silent |
| Malformed payload | "The graph could not be drawn." + Retry | silent |
| No canvas | the list view, opened, + a sentence | Linked from carries the links |

All text via `textContent`; none offers to run a build.

### 2.13 Performance budget

Measured, never estimated. CI (headless Chromium, software raster): pan/drag ≥20 fps over 2 s at 1,500
nodes / 6,000 edges (a floor that catches an O(n²) regression). Owner's Mac, recorded in the PR body by
`scripts/measure_graph_view.py` on synthetic payloads: layout (300 ticks) ≤1.0 s at 1,500 nodes and ≤2.5 s
at 3,000 / 15,000; pan/zoom/drag ≥55 fps at 1,500 and ≥30 fps at 3,000; `/api/graph` ≤500 ms server time
on a generated 3,000-document test DB. If a local target fails, the next step is moving the layout ticks
into a module Worker (`worker-src` falls back to `script-src 'self'`); it is not built unless a
measurement fails, and the coordinator is told first.

**Measured in PR-S (2026-12-25, this Mac, headless Chromium, load 3-6).** `scripts/measure_graph_view.py`:
layout to ready 2.38 s at 1,500 / 6,000 and 4.95 s at 3,000 / 15,000; pan 58.7 fps and 29.4 fps
(re-measured after the review round-1 fixes, `319b91eb` plus the round-2 label change).
`scripts/measure_graph_server.py`: `/api/graph` 130 ms median at 3,000 / 15,000 / 1,500 derived,
the rooted depth-3 route 100 ms. The layout targets are missed, and the cost is d3-force's own
300 ticks under the G5-frozen v0.3.0 forces (a bare 300-tick run takes 2.3 s at 1,500 nodes,
`forceCollide` ×3 about 0.8 s of it). A Worker would not shorten that total, so it is not built.
**Ruling (recorded deviation):** the ticks run in 28 ms slices instead of ≤8 ms (3.76 s → 2.4 s at
1,500); nothing is drawn while the layout runs, and the page stays at about 30 fps. If the owner
finds the layout slow, a follow-up ticket moves the ticks into a Worker or relaxes the collide
iterations (a G5 change), and the coordinator decides which.

### 2.14 Rulings (U2-02)

- **G1 Primitive:** vendor d3-force (four files, ~35 KB). A hand-rolled Barnes–Hut at 3,000 nodes is
  riskier; PixiJS is not needed for the budget.
- **G2 Canvas 2D** for every graph surface, one renderer.
- **G3 Pan/zoom/drag hand-written** on pointer events; `d3-zoom`/`d3-drag` would pull `d3-selection`,
  `d3-transition`, `d3-interpolate`, `d3-color`, `d3-ease`.
- **G4 Layout in the browser** (R2 superseded); repeatable via the seeded LCG and the server's stable
  node order.
- **G5 Parity values are the old ones** (§2.5), as constants in `graph_model.js`, adjusted only where a
  measurement in the PR shows Canvas needs it, with the change recorded.
- **G6 Drafts excluded** from both graphs (old behaviour and the quarantine rule); a draft root gets a
  notice, not a graph.
- **G7 Global scope:** every non-draft, gated document, both tiers, orphans included (hidden by the chip
  default); caps 3,000/15,000 global, 400/4,000 rooted.
- **G8 Confidential:** titles lens, absent not redacted, 403 kept for a confidential root, every count
  after the gates.
- **G9 Fullscreen = the Graph tab** with four modes; the rail card's four buttons and ⌘G open it. The
  old local-fullscreen and global modals are superseded, not dropped: same scope, same controls, full
  pane instead of a 10vw-inset overlay, Escape returns to the note.
- **G10 Workbench in scope** (Q6 reversed); derived counted once; Suspicious live; strong relations
  ranked.
- **G11 Dropped:** hide-by-frontmatter only (no v0.3.0 view enabled it, so the owner never saw it).
  Superseded, not dropped: the chip re-render guard (no re-render to guard), PixiJS, d3-zoom, the
  continuous animation loop (2.11a).
- **G14 Derived evidence: an allowlisted summary ships; the raw payload never does.** The Evidence lens
  does not need the payload: in v0.3.0 it lit `kind === "derived"` edges (`GI:975,993`), and it does the
  same here. The tooltip and the Workbench's relations do gain from a reason, so each derived edge
  carries `evidence: {shared_count?, day_delta?}` built by an **allowlist** in `graph_payload.py`. The
  payload's other keys stay server-side: `participant` (`rules.py:92,131-136`) is a person identifier
  from a document's metadata — on a listing surface that is a disclosure the titles lens was never
  judged for, and it is an arbitrary representative (`sorted(shared)[0]`) anyway; `thread_id` is an
  opaque Gmail id with no reader value; `krisp_date`/`gmail_date` duplicate the nodes' own dates. F6:
  an edge ships only when both endpoints passed the draft and confidential gates, so the summary is
  derived only from browseable documents. Under "titles shown, bodies withheld" a confidential endpoint
  is listable, but a count taken from its participants is body-level metadata: an edge with a
  confidential endpoint ships with no `evidence` unless `serve_confidential_bodies` is also on (the
  Related rule), and its tooltip shows the rule name only. A GP test pins both lenses. Tooltip lines: "Same email thread · 1.00", "Same day with a
  shared participant · 0.70", "3 shared participants · 0.40". A test feeds a payload holding
  `participant`, `thread_id`, `krisp_date`, `gmail_date` and an unknown key (`subject: "SYNTH-SECRET"`)
  with synthetic values and asserts none of those keys or values appears in the response; kept values are
  type-checked (`shared_count` a non-negative int, `day_delta` an int in 0..1; booleans and strings
  dropped). A denylist cannot pass it, and it is mutation-checked (dropping the allowlist must fail it).
- **G12 ⌘G kept** from v0.3.0 (shadows find-next, as it did).
- **G15 GS-00 graph stopgap (owner-directed, 2026-12-25; overrides G5 for the values named).** On the
  real corpus the owner found Global and Plain unusable: R2 cliques (90%+ of edges), labels everywhere,
  60 px hub discs, and Plain swamped by tag nodes. Recorded changes: the R2 backbone by default with
  `?derived=all` behind the former switch (now Links, §2.3). The cap ranks by `shared_count` before
  UUID. Keep the hub label budget, truncation and 1.3× fading hub labels; density-scaled edge alpha; Global's
  radius ceiling 30 → 12 (24 px); Plain's tag nodes off by default with a Tags chip, and orphans hidden
  by default (§2.5, §2.6). PR-T #189 shipped the Workbench without the budget. The Workbench-at-scale
  follow-up adopted the budget, the ceiling and density alpha there, and kept full titles and
  full-strength edges for what a lens lights (§2.7). The Workbench always reads
  `?derived=all`, so its diagnostics never count the backbone (§2.3). GS-00b (2026-12-26) applies the
  design review's carried follow-ups in §2.6; MINOR-2 (density by canvas area) stays with GS-12, which
  owns density, and NIT-4 (the fit clipping at 2,200) with GS-04. MINOR-6 and the wide toolbar follow-up use two
  deliberate rows at ≥1280 px in Global, Local and Workbench (§2.6). Research:
  `graph-scale-research.md` rev 2 (owner's plans folder, not in the repo).
- **GS-09 amendment, 2026-12-29.** The following decisions amend the named sections.
  GS-01 ships Links and the scope warning. Other changes below require their own implementation
  and acceptance checks in [the completion design](2026-12-29-ui-completion-design.md#g2-ordered-work-after-the-baseline).
  - **§2.6, GS-12.** Global and Plain keep an independent, default-off
    **Extra links on focus** switch inside Links, remembered separately per mode until reload.
    Keep Links together beside Tier and Source on the second desktop row. Keep eligible
    scope controls available independently. When enabled, draw written links at rest,
    including one stroke for each group crossing that includes written links. Show the
    active node’s incident derived and tag links in both directions, with hover taking
    precedence over keyboard focus and selection. Large tag hubs still require deliberate
    focus or selection. Keep counts, caps, filters, positions and List unchanged.
    In both display states, given canvas area A in CSS pixels and N painted segments,
    use B = max(1, floor(1500 × A / (1440 × 810))). For N > 0 scale inactive widths by
    sqrt(B/N) clamped to 0.5–1. Use B for density alpha on Global derived links and
    all Plain links, with the existing 0.08 floor before dimming. Keep active links at
    full strength above inactive strokes. Workbench, Local and the note rail retain
    their previous policies.
  - **§2.3, GS-02.** Only unrooted payloads (`scope=all`) acquire document communities.
    Run seeded Louvain (seed 1, resolution 1) on the authorized Backbone among shipped nodes,
    in stable key order. Use written weight 1 and derived weight scaled for R2 by
    `min(shared_count, 5) / 5` using only visible evidence. Assign identifiers by descending
    group size then smallest member ID. Each node gets integer `community` or null for isolates.
    Each entry of `communities` has `id`, `size`, `hub_ids` (top two by degree with ID ties)
    and `edge_counts` of `{to, n}`. Skip rooted graphs. No extra titles, GraphRAG or model calls.
    Measure first and consider caching only above 100 ms.
  - **§§2.5–2.6, GS-03–06.** Global opens in Overview. Offer Overview with the same
    group labels in Plain. Use the 95th percentile of degree
    clamped to 6–20 for hubs. Draw community labels from the visible hub title and remaining
    count. Aggregate filtered edges with counts. Offer All notes, Expand all, Collapse all and
    List disclosures by group size. Remember expansions in session. Enter expands a focused
    group. Backspace or Shift+Enter collapses a member's group and returns focus. Announce
    group size and connections. Preserve unaffected positions and honor reduced motion.
    Hide member labels at fit and progressively reveal detail on zoom. The **When** filter offers Any,
    30 d, 90 d and 1 y in both modes. Use inclusive local dates before orphan filtering and
    keep undated nodes. Dim resting hub edges by half until focus or hover.
    Enter on a search match expands its group and centers it. Focus (`f`) opens Local.
    Expand neighbours (`e`) merges a depth-one Backbone star with deduplication and minimum
    distances up to 400 notes. Announce the limit, offer a new Local view and preserve
    existing refusal handling. Provide buttons for keyboard actions.
  - **§2.7, FT-02.** Display cap counts persistently above canvas or List. Keep them separate
    from chip exclusions and lens label overflow. Use local scores on a complete graph.
    On capped All graphs, [score the full authorized view](../plans/2026-12-29-workbench-results.md)
    after the same filters. Keep the drawing cap and highlight only the intersection.
    Count every match. List up to 40 ranked links for Evidence, Suspicious and unselected
    Missing. Prefer the selected star. Allow opening either endpoint even off the canvas.
    The inspector lists up to five distinct partners. On failed or stale reads, remove
    prior scores, label the drawing partial and offer retry. Refresh once on a stale graph.
    Later Overview selections report group size and internal and external counts separately
    from per-note strongest relations.
  - **§2.8, FT-04.** At rest, reserve up to 24 successful non-root labels for direct links
    first, then eligible farther hubs and other eligible names. A skipped label costs
    no slot. Try above as well as below, keeping halos clear of other names and
    protecting the root and focus rings. Keep hover, keyboard, resize and layout forces.
  - **§§2.11b and 2.14, GS-10–13.** The historical stock graph omitted R2. Backbone and
    the three modes in §2.3 define the new Global parity reference. Plain retains its stock
    appearance and gains search, Tier and Source. Tags start off. Above 20 uses, disclose
    spokes on deliberate focus or expansion. Offer written links at rest with derived and tag
    links on focus, selection or hover. Scale widths by density and canvas area. Suggest List
    above 5,000 resting lines or 1,500 nodes in the filtered projection.
    Try List opens the table and focuses its caption. Transient highlights leave
    these counts unchanged. G15 records the G5 exceptions. GS-07 force
    changes stay deferred until measured and explicitly reconsidered.
  - **§2.13, GS-08.** The 2,200-document clique fixture is primary. Keep random controls.
    Report server, ready and pan measurements separately with run counts and ranges.
- **G13 GraphRAG entity-graph view: not this round.** Entities come from documents, so an entity node
  can disclose a confidential document's content under the strict lens and needs its own F6 analysis;
  it has its own availability (`BRAIN_GRAPH_ENABLED`, the AGE image) and degraded states; the Agent
  tab's graph modes already reach it. The renderer takes any `{nodes, edges}`, so it can be a later
  ticket. Consolidation §6.4 A6 re-confirmed.

## 3. PRs and order

Letters continue round 1's (PR-J merged as #154). Three phases: **audit** (no code), **foundations**
(sequential; they own the shared files), then **features** (parallel, each owning disjoint files), with
PR-W ahead of them on master. Branches and gates follow §0.5: PR-K and PR-W merge to master; L … U merge
into `feat/ui-round-2`, which reaches master in one final PR. "Sec" sets the security verdict's scope
(§0.5): **yes** = the full security audit; **no** = the lighter security review. Every PR gets one or
the other, and any PR that touches a `.py` under `src/brain/` gets the full audit for those files
(§0.5).

| PR | Branch | Scope | After | Sec | CHANGELOG |
|---|---|---|---|---|---|
| — | (task 0, no PR) | U2-15 audit; findings → U2-19+ in this spec | — | — | — |
| PR-K | `docs/ui-owner-round-2` (merged as #156 → `4bb4aeac`) | this spec and plan, with the audit's findings | task 0 | yes (rulings) | none |
| PR-W | `feat/ui-quick-wins` (merged as #158 → `10727e57`) | U2-01, U2-34 (quick wins, §0.5) | — (parallel with PR-K) | yes | Fixed |
| **Foundations** | | | | | |
| PR-L | `feat/vendor-static` (merged as #159 → `1356b7d8`) | §2.9: d3-force ×4 + the Lucide subset, `scripts/vendor_static.py`, `static/vendor/`, globs, `test_ui_vendor.py` | PR-K, PR-W (first PR into `feat/ui-round-2`) | yes | none |
| PR-M | `feat/ui-foundations` | U2-04, U2-17, U2-35 (cache freshness), U2-20, U2-23, U2-29, U2-32; semantic tokens (gate 3); `js/icons.js` + the glyph sweep; `js/picker.js` (upgrades all five `<select>`s; generic sections, filter input, counts, a collapsed "Show N more" group and a footer slot, so PR-P only configures it); CSS-drawn switches, radios and task-list boxes; `display_name.js`, `dates.js`; **server shared pieces**: `brain/generated_pages.py` + its use in the shared base `_DISCOVERABLE_ANY_SENSITIVITY` (so `_DISCOVERABLE` and every permissive variant inherit it), `brain/snippet_text.py`, the newest-brief read, `content_type` on discovery rows, `vault_path` and `draft` on `BacklinkRow` and `GraphNode` (`vault/graph.py`,
growth record + trail hop), `doc_date` on `fetch_document`'s row (`brain/queries.py`, 1,685 lines and in
the ceiling table: growth record + trail hop); the U2-32 motion moves; `scripts/ui_screens.py`; the no-native-control guard | PR-L | yes (shared SQL, new reads, U2-35's headers) | Fixed |
| PR-N | `feat/ui-layout-shell` | U2-12 shell, U2-06, U2-19, U2-21, U2-22 (shared chrome), U2-27: grid + breakpoints (keeping U2-34's full-width body and its tests green), overflow fixes, `<aside>` + rail cards, the `marginalia.js` split into TOC and `backlinks.js`, rail toggle ⌘\ + ⌘B, drawers, `breaks`; splits `components.css` into `tree.css`, `ledger.css`, `note.css`; the seams wave 2 needs (below); the discovered roster | PR-M | no | Changed |
| **Features** (parallel after PR-N: O, P, Q, R, S, V) | | | | | |
| PR-O | `feat/ui-rail-content` | U2-13 TOC card, U2-05 Related, U2-03 Linked from | PR-N | yes (candidates SQL) | Fixed |
| PR-P | `feat/ui-middle-column` | U2-16, U2-08, U2-09, U2-14, U2-18, U2-24, U2-31, U2-22 (the tag view's back button); tag picker configuration, date range, folder view; search snippets via `plain_snippet` | PR-N | yes (snippet redaction order) | Changed |
| PR-Q | `feat/ui-tree` | U2-10 (incl. revealing the open note and a followed folder) | PR-N | no | Fixed |
| PR-R | `feat/ui-note-page` | U2-07, U2-11 (incl. the Move dialog), U2-26, U2-28 | PR-N | yes (renderer, links) | Added |
| PR-S | `feat/ui-graph-tab` | U2-02 §2.3-§2.6: server, model, renderer, Graph tab (Global / Local / Plain) | PR-N | yes (new listing route, `?depth`) | Added |
| PR-V | `feat/ui-ingest-agent` | U2-25, U2-30, U2-22 (Ingest and Agent sheets) | PR-N | no | Fixed |
| **Graph follow-ons** (sequential after PR-S) | | | | | |
| PR-T | `feat/ui-graph-workbench` | U2-02 §2.7 Workbench | PR-S (may overlap the rest of wave 2) | no | Added |
| PR-U | `feat/ui-graph-rail` | U2-02 §2.8 rail Graph view card (its Workbench button needs PR-T); §2.10 ring retired | PR-T and every wave-2 PR | yes (old route shape removed, `depth` default) | Changed |

`feat/ui-round-2` was cut from master after #156 merged, and IB1's check is confirmed: CI ran on #159
(PR-L) into the integration branch.

Order: task 0 → K ∥ W (both to master) → L → M → N → wave 2 (O ∥ P ∥ Q ∥ R ∥ S ∥ V, built in parallel). PR-T starts when PR-S has merged and may
overlap the rest of wave 2 (it owns only files PR-S created). PR-U starts when PR-T **and every wave-2 PR**
have merged (it edits `test_ui_browser_related.py`, PR-O's in the wave, and `test_ui_routes_graph.py`,
PR-S's).

**File ownership in the parallel wave.** A wave PR edits only the files listed for it: source files,
the existing test files listed beside them, and new test files of its own. Every other file belongs to
the foundations (L, M, N, run in sequence), which leave the seams the wave needs. In particular the
cross-cutting test modules (`test_ui_static_behaviour.py`, `test_ui_static_assets.py`,
`test_ui_browser.py`, `test_ui_routes.py`, `test_ui_security.py`) are foundation-owned: a wave PR adds a
new test file instead. A wave PR that finds it must change any other file stops and tells the
coordinator.

Seams the foundations create so that no two wave PRs share a file:
- `js/filters.js` renders the filter row into `#filter-row` (PR-N moves the markup and the filter code,
  `main.js:67-88` and the `FILTERS` loops at `:141` and `:209`, out of `index.html` and `main.js`
  unchanged): PR-P never touches `index.html` or `main.js`.
- `js/landing.js` (the no-`id` branch of `boot()`, after `main.js:300-302`, moved by PR-N): PR-R never
  touches `main.js`.
- `store.js` (PR-N) gains `folder`, `corpusRevision()` with `bumpCorpusRevision()` wired at every write
  site (inside `bumpNoteRevision`, so every save; note create in `main.js:90-110`; delete and move in
  `inspector.js`; ingest jobs reaching a terminal state in `jobs.js`, `TERMINAL` at `:54`), `syncUrl({replace: true})` (today `syncUrl` always pushes when the id changes,
  `store.js:209-216`), and `requestUi(name)` / `onUiRequest(name, fn)`, a tiny request channel with a frozen
  name set and no payload (PR-R's links ask for `"tag-picker"`, PR-P answers). PR-N's `filters.js`
  re-seeds its controls from state on every dispatch, so a link or chip sets the tag filter with a plain
  `dispatch`. No wave PR touches `store.js`, `inspector.js`'s write
  paths are wired before PR-R takes the file, and PR-S never touches `inspector.js` or `jobs.js`.
- PR-N splits `marginalia.js` into the TOC block and a new `js/backlinks.js`, both then owned by PR-O.
- The rail toggle and ⌘B in `keys.js` (PR-N); in wave 2 only PR-S edits `keys.js` (⌘G, `/`).
- Every native control restyle (picker upgrade, switches, radios) lands in PR-M, so no wave PR edits
  `index.html` for a control; the remaining two controls carry `// u2-native-ok` markers in their own
  files (gate 3). The new-note dialog fix (U2-27) and the drawers (U2-19) land in PR-N.
- The stylesheet split: `components.css` keeps only the top bar, palette and shared chrome; `tree.css`,
  `ledger.css`, `note.css` are new. In wave 2 only PR-S adds a `<link>` (`graph_view.css`); later only
  PR-U (`graph_rail.css`); PR-T's styles go in `graph_view.css`.
- **The roster becomes discovered** (the structural fix the roster's own comment calls for,
  `tests/test_ui_static_behaviour.py:200-209`): modules under `static/js/` are rostered by being there;
  `.js` directly under `static/` (pure, node-executed: `tree_nav.js`, `display_name.js`,
  `graph_model.js`) and everything under `static/vendor/` are opted out **by location**, each location
  with its written reason; `CSS_ORDER` is read from `index.html`'s `<link>` order and checked against
  `css/` minus `CSS_OPT_OUT`. No wave PR edits that test file for a new module.
- Server shared pieces (generated-page fragment, snippet helper, new columns, newest-brief read) land
  in PR-M, so no wave PR edits `ui/queries.py`; `vault/graph.py` is edited by PR-S alone
  (`exclude_drafts`), and PR-S puts its graph reads in a new `ui/queries_graph.py`.

Wave 2 (O, P, Q, R, S, V, after PR-N):

| PR | Owns: source | Owns: existing tests |
|---|---|---|
| PR-O | `js/marginalia.js`, `js/backlinks.js`, `css/marginalia.css`, `js/related.js`, `css/related.css`, `routes_related.py`, `routes_links.py`, `related.py`, `related_candidates.py` | `test_ui_routes_related.py`, `test_related_compute.py`, `test_mcp_related.py`, `test_ui_browser_related.py`, `test_ui_routes_links.py`, `test_ui_browser_reading.py` |
| PR-P | `js/discovery.js`, `css/discovery.css`, `js/results.js`, `js/ledger_status.js`, `js/pager.js`, `js/filters.js`, new `js/date_range.js`, `js/folder_view.js`, `css/ledger.css`, `routes_search.py`, `routes_meta.py`, `routes_discovery.py`, `format_search.py` (deletes `timing_with_stages`) (configures the tag picker through `picker.js`'s API; never edits `picker.js`) | `test_ui_routes_discovery.py`, `test_ui_browser_discovery.py`, `test_ui_search_fallback.py`, `test_ui_browser_search_fallback.py`, `test_ui_ledger_status.py`, `test_ui_pager.py`, `test_ui_browser_pager.py`, `test_ui_facets_tag_counts.py`, `test_ui_routes_pagination.py`, `test_format_search_stages.py`, `test_rerank_surfaces.py`, `test_engagement_surfaces.py`, `test_doc_leg_surfaces.py` |
| PR-Q | `js/tree.js`, `css/tree.css`, `css/explorer.css`, `ui/tree.py` | `test_ui_tree.py`, `test_ui_tree_nav.py`, `test_ui_tree_confidential.py` |
| PR-R | `js/inspector.js`, `css/note.css`, `css/reading.css`, `js/thread.js`, `css/thread.css`, `js/landing.js`, new `js/links.js`, `js/note_header.js`, `js/move_dialog.js`, `ui/notes_service.py`, `ui/render.py`, new `ui/render_links.py`, `ui/render_cards.py` | `test_ui_render.py`, `test_ui_render_link_kinds.py`, `test_ui_render_email_thread.py`, `test_ui_browser_copy_path.py`, `test_ui_note_source_kind.py`, `test_ui_notes_helpers.py`, `test_ui_browser_lede.py` (its `LINK_KINDS`, `:126`, gains `folder`) |
| PR-S | `routes_graph.py`, `vault/graph.py`, new `ui/queries_graph.py`, `ui/__init__.py` (layering docstring), `app.py`, `index.html`, `js/main.js`, `js/keys.js`, new `ui/graph_payload.py`, `static/graph_model.js`, `js/graph_canvas.js`, `js/graph_input.js`, `js/graph_tab.js`, new `js/graph_list.js` (the List view, split out so `graph_tab.js` stays under 800), `css/graph_view.css` | `test_ui_routes_graph.py`, `test_ui_confidential_titles_gate.py`, `test_ui_tabs_static.py`, `test_ui_browser_tabs.py` |
| PR-V | `css/ingest.css`, `css/ask.css`, `js/ingest.js`, `js/ingest_view.js`, `js/ingest_file.js`, `js/ingest_inbox.js`, `js/ingest_history.js`, `js/upload.js`, `js/ask.js`, `js/ask_view.js`, `js/jobs.js`, `ask_errors.py` | `test_ui_browser_agent.py`, `test_ui_browser_ingest.py`, `test_ui_browser_ingest_inbox.py`, `test_ui_ask_service.py`, `test_ui_ask_routes.py` |

`render.py` is at 799 lines: PR-R first moves the existing link code into `render_links.py`: `classify_link_kind`,
`LINK_KIND_ATTR`, `_render_link_open` (`render.py:184-208,295-312`) together with what they need —
`_scheme_is_allowed` (`:211`), `_is_tag_url`, `_starts_with_any` and the prefix constants — and `render_links` imports
nothing from `render` (`render` imports from `render_links`), so there is no cycle; `test_ui_render_link_kinds.py:20` imports from `render_links`. That frees the room for the
`cards` parameter and the one-line cards hook.

PR-T then PR-U (after PR-S, in sequence):

| PR | Owns |
|---|---|
| PR-T | `js/graph_tab.js` (registers the Workbench mode), `static/graph_model.js` (diagnostics and lenses; moved to `static/workbench_model.js` by the Workbench-at-scale follow-up when graph_model.js reached its ceiling), `js/graph_canvas.js` (the lens hook: node and link rules, the ring, lens-aware labels), `css/graph_view.css`, new `js/workbench.js`, `.github/workflows/ci.yml` (the browser list), new test files, and the edited `tests/test_ui_browser_graph_tab.py` / `tests/test_ui_browser_graph_tab_states.py` (a fourth mode) |
| PR-U | `index.html` (one `<link>`), `js/main.js` (`wireGraph` import → `graph_rail.js`), `js/dom.js`, `routes_graph.py` (old shape and `GRAPH_CAP` removed), new `js/graph_rail.js`, `css/graph_rail.css`; deletes `js/graph.js`, `css/graph.css`, `ui/graph_layout.py`, `tests/test_ui_graph_layout.py`, `tests/ui_graph_geometry.py` and the ring browser suites; edits `tests/ui_graph_harness.py` (stub on the new shape), `test_ui_browser_inspector_blocks.py`, `test_ui_browser_refresh.py`, `test_ui_browser_related.py` (ring selectors, `:421-490`), `test_ui_routes_graph.py` (ring parts), `test_ui_confidential_titles_gate.py` (drops the bare-request case; keeps `depth=3`). It opens Graph tab modes through `openGraph(mode, rootId)` and never edits `graph_tab.js` |

Checked pairwise: within wave 2 no source or test file appears twice; T and U run in sequence.
`index.html`, `layout.css`, `components.css`, `main.js` and `store.js` have at most one owner in the wave
(`layout.css`, `components.css` and `store.js` have none). **The one file every PR shares is
`CHANGELOG.md`** (plus the two docs below). Its conflicts are prose-only and resolved by merging master into the branch, never by
rebasing. Two more docs are shared the same way, each PR editing only its own rows:
`docs/ceiling-table.md` (trail hops) and `docs/audits/f6-residue-audit.md` (statement rows).

## 4. Out of scope

- A GraphRAG entity-graph view (G13).
- Hide-by-frontmatter in the graph (G11).
- `brain connect` excluding generated pages from its own candidate SQL (`connect.py`, 1,089 lines, in
  the ceiling table; a CLI subsystem with its own candidate legs). Same defect as U2-05(b), its own
  ticket.
- Scoping the watcher status to the served vault (U2-33, closed: needs the watcher to publish its vault).
- Rewriting stored titles or tags (display-only cleanup; tag changes only by the owner's own
  `brain tags merge … --apply`).
- Committed screenshot goldens (gate 2).
- Tab state in the URL other than the new `folder` param (the tabs are a working surface, not a
  shareable place; a URL that reopens the Ingest tab would replay nothing useful).
- Response compression; server-side layout caching (a local, single-user server: the §2.13 budget is met
  without them, and a layout cache would have to be invalidated on every gate change).
