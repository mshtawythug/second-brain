# `brain ui` owner round 2: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use team-driven-development to implement this plan task-by-task.

**Spec:** `docs/specs/2026-12-10-ui-owner-round-2-design.md` (tickets U2-01 … U2-35, the graph in §2,
the quality gates in §0.3, PRs in §3, owner additions after the merge in §0.6).
**Goal:** the owner's identity back (logo, wordmark, favicon); a three-column-plus-rail layout like the
old site's; a graph at full parity with v0.3.0; and every display defect from the owner's review fixed.
Thirteen PRs (K to W) after one PR-free audit step: docs and a quick-wins PR to master, then, into the
integration branch `feat/ui-round-2` (spec §0.5), three sequential foundation PRs, six parallel feature
PRs and two sequential graph follow-ons; one final PR takes the integration branch to master.
**Release:** 0.4.0 stays on hold. Never tag or release.

## Rules for every task

- Work in a worktree under `.claude/worktrees/`. PR-W: cut from `second-brain/master`; PRs L … U: cut
  from `feat/ui-round-2` (spec §0.5). For master, after
  `.claude/scripts/assert-base.sh master` passes in the main checkout; then verify with
  `git merge-base --is-ancestor second-brain/master HEAD`. Never touch the main checkout's modified
  files, another session's worktrees, or `daemon-src`.
- GWS-T1 merged (#163): every shell also exports `BRAIN_GWS_DISABLED=1`; the test suite forces it on
  and shadows `gws` (tests/conftest.py).
- Every shell: `export BRAIN_PROD_DATABASE_URL=postgresql://localhost:1/none BRAIN_SKIP_CANARY=1
  BRAIN_GWS_DISABLED=1`. Never
  connect to :55432, with one named exception: ops-merge launches the owner's two `brain ui` instances
  (:8765 master: `env -u BRAIN_PROD_DATABASE_URL -u BRAIN_SKIP_CANARY nohup ~/.local/bin/brain ui
  --no-auto-port --no-open`, log `~/.brain/logs/ui.log`; :8766 read-only preview, run from `~`: `env -u
  BRAIN_PROD_DATABASE_URL -u BRAIN_SKIP_CANARY BRAIN_HOME=$HOME/.brain BRAIN_IGNORE_CWD_DOTENV=1 nohup
  <preview venv>/bin/brain ui --read-only --port 8766 --no-auto-port --no-open`, log
  `~/.brain/logs/ui-preview.log`) exactly as spec §0.5's launch contract
  says, under the owner's 2026-12-24 approval (no `--host`, `--lan` or `--include-confidential`; no
  watcher, daemon, `brain init` or migration; their search telemetry still writes to prod, as the
  owner's own use does); the same exception lets ops-merge write exactly `~/.brain/logs/ui.log` and
  `~/.brain/logs/ui-preview.log` and nothing else under `~/.brain`. Otherwise never touch
  `~/brain-vault`, `~/.brain` or `data/postgres`. Test DBs live on localhost:5434; drop any you create
  by exact name. A `brain ui` you run for screenshots uses the `brain demo` sandbox (55433) and a
  throwaway vault. The old Quartz site (:8099) holds real data: behaviour reference only, never captured
  or quoted.
- TDD: write the test, run it, see it fail for the reason the task names, then implement.
- Checks: `ruff check`, `mypy src/`, and the targeted test files, each pytest run under
  `.claude/full-suite.lock` (a strict `mkdir` loop). No local full suite; CI runs it. Browser tests run
  with `-m browser` on the named files only. Kill any process you start by PID.
- The 800-line ceiling binds every new file, JS and CSS included. `ui/render.py` is at 799: extract,
  never grow. `vault/graph.py` and `brain/queries.py` are over: growth needs the written reason in both
  places and a `docs/ceiling-table.md` trail hop.
- Rosters: until PR-N, a new `.js` goes in `JS_ORDER` or `JS_OPT_OUT` (with a reason) and a new
  stylesheet in `CSS_ORDER` and the `<link>` list together; from PR-N on the roster is discovered (spec
  §3). Every new static directory gets its own `package-data` glob and `scripts/check_wheel_static.py`
  runs on a built wheel.
- Wave PRs (O, P, Q, R, S, V) edit only the source and test files spec §3 assigns them, plus new test
  files; anything else stops the task and goes to the coordinator.
- CHANGELOG: subsections under `## 0.4.0 - 2026-11-08` with the heading kind spec §3 gives.
- Synthetic data only, everywhere: tests, stubs, screenshots, PR bodies, commit messages.
- Every UI PR meets the five quality gates (spec §0.3). Verdicts per spec §0.5: PR-W and the final
  integration → master PR collect four (code review APPROVED, completion audit AUDIT PASSED, security,
  DESIGN APPROVED from an opus design reviewer with `design-review`/`ui-ux-pro-max`); a PR into
  `feat/ui-round-2` collects a code review (which checks its plan tasks and tests are done) and a
  security verdict, with its gate-2 screenshots. The security verdict's scope follows spec §3's Sec
  column (§0.5): "security audit" = the full audit (Sec yes); "security review" = the lighter
  client-only review (Sec no); any PR touching a `.py` under `src/brain/` also gets the full audit for
  those files (spec §0.5). Any new commit invalidates them. "Four-verdict loop"
  below means the gate §0.5 sets for that PR.
- Screenshots go to `~/workspace/brain-qa/shots/<pr>/<sha>/` (outside every repository), never into the
  repo, never published anywhere.
- No agent publishes to claude.ai. Every dispatched agent runs on opus, in the foreground.

## Task 0 — U2-15 audit (done 2026-12-10)

- [x] 0.1 Capture script `~/workspace/brain-qa/u2-15/ui_screens.py` (since lost; PR-M writes
      `scripts/ui_screens.py` anew, M12).
- [x] 0.2 `brain demo` (55433) + a 65-note synthetic vault under `~/workspace/brain-qa/u2-15/vault`;
      `brain ui` on 8790, killed by PID afterwards.
- [x] 0.3 348 screenshots, 6 widths × 2 themes × 29 surfaces, in
      `~/workspace/brain-qa/shots/u2-15-baseline/`, plus `metrics.json`. (Gone from disk by 2026-12-24,
      with the task-0 script; the findings stand as written in the spec.)
- [x] 0.4 Opus design review (`design-review`): 19 new findings → spec U2-19 … U2-33, with extra detail
      folded into U2-03, U2-10, U2-16, U2-30 and gate 3.

## PR-K — spec and plan (`docs/ui-owner-round-2`, merged as #156 → `4bb4aeac`)

- [x] K1 This spec and plan, with task 0's U2-19+ tickets; bidi/control-character scan; PII review.
- [x] K2 Rule-14 loop on docs (review + audit) until clean; open the PR when the coordinator says.
- [x] K3 Draft 7 (2026-12-24): the third round's audit, security and review findings; the owner approval
      gate (spec §0.4); the owner's U2-34 (note body fills the window), assigned to PR-W by draft 11.

## PR-W — quick wins (`feat/ui-quick-wins`, merged as #158 → `10727e57`): U2-01, U2-34 (spec §0.5)

- [x] W1 U2-01 tests first: every shipped image referenced; `/favicon.ico` route; icon links; one visible
      logo per theme; accessible name "Second Brain"; no overflow at 320 (fail).
- [x] W2 U2-01: brand link with the PNG pair and wordmark (`index.html:73`), theme-swap CSS on three
      scopes, `<title>`, the three `<link>`s, the `/favicon.ico` route in `app.py`.
- [x] W3 U2-34 on today's layout. Tests first (fail today): browser (`test_ui_browser_note_fill.py`), at
      all eight gate-1 widths, `.note-body` and `.note-head` widths equal `#inspector`'s content width
      (clientWidth minus computed padding) within 1 px; static: no `max-width` other than `100%`/`none`
      on `.note-body`, `.note-head`, `.lede`, `.withheld`, `.frontmatter` or `.thread-filter` in any
      stylesheet of `CSS_ORDER` (`test_ui_note_fill_static.py`; proven to fail on `components.css:266`).
      Then remove the caps (`components.css:266`, `:430`; `reading.css:72`) and any centring; update the
      table comment (`components.css:284`); `--measure` stays 48ch for Ingest, Agent and `.disc-note`.
- [x] W4 Screenshots with `~/workspace/brain-qa/scripts/pr_w_screens.py` (outside the repo; demo
      sandbox; task 0's script is gone), adding 2560 for the note surface, both themes; it records both
      widths at 1440 and 2560 and the PR body quotes them; CHANGELOG "Fixed"; CI 5/5 and the four
      verdicts: code review, completion audit, security audit, design review.

## IB — integration branch (spec §0.5; ops-merge)

- [x] IB1 After PR-K (#156) merges to master (PR-W is already in, `10727e57`): cut `feat/ui-round-2` from
      `second-brain/master` and push it; confirm CI runs on a PR into it. (Done: CI ran on #159.)
- [ ] IB2 Start the :8766 preview exactly per spec §0.5's launch contract (`env -u
      BRAIN_PROD_DATABASE_URL -u BRAIN_SKIP_CANARY BRAIN_HOME=$HOME/.brain BRAIN_IGNORE_CWD_DOTENV=1
      nohup <preview venv>/bin/brain ui --read-only --port 8766 --no-auto-port --no-open`, run from `~`,
      from the integration worktree's venv (never with a `.env` in it: spec §0.6 D2), loopback, log
      `~/.brain/logs/ui-preview.log`; no `--host`, `--lan`, `--include-confidential`; no watcher,
      daemon, `brain init` or migration). After every merge into `feat/ui-round-2`: update that
      worktree, reinstall its venv, restart the preview (kill the old one by PID), check it answers on
      127.0.0.1:8766, and ping the owner with what changed. While the owner's 2026-12-24 hold on
      prod-side actions is in force (spec §0.6 item 7), the restart is queued as owed and runs when it
      lifts. (A standing duty until FIN4 stops the preview, so this box stays open until then.)

## PR-L — vendored static (`feat/vendor-static`, merged as #159 → `1356b7d8`): U2-02 §2.9

- [x] L1 `tests/test_ui_vendor.py` (upstream hashes and integrities as literals, hashes vs SOURCE.txt,
      rewrite reversal, licences, import containment, banned network/eval APIs, Lucide element/attribute
      allowlist, node determinism) — fails.
- [x] L2 `scripts/vendor_static.py` (pinned table, sha512 integrity, `.mjs` → `.js`, the three-specifier
      rewrite, the complete Lucide list of spec §2.9 → `lucide-icons.js`, failing on a missing name;
      `--verify` mode; SOURCE.txt); run it; commit the outputs.
- [x] L3 `package-data` globs for `static/vendor/*.js`, `*.txt`; wheel check.
- [x] L4 `JS_OPT_OUT` entries; offline-URL scan passes (comment-only URLs).
- [x] L5 Browser: no `/static/vendor/` request at boot (nothing imports it yet).
- [x] L6 Security audit + rule-14 loop (no UI change, so no design verdict).

## PR-M — foundations (`feat/ui-foundations`, merged as #160 → `3be071f4`): U2-04, U2-17, U2-20, U2-23, U2-29, U2-32, U2-35; shared pieces of U2-03, U2-05, U2-11, U2-14

- [x] M1 (U2-01 moved to PR-W, tasks W1-W2.)
- [x] M3 Semantic tokens in all three theme scopes (`--tier-*`, `--graph-*`, `--source-1..8`,
      `--source-other`, `--rule-strong`, `--flag-draft-ink`, `--flag-ok-ink`, `--flag-danger-ink`) + the
      contrast browser test (3:1 on `--paper`/`--paper-raised`; the three inks 4.5:1 on `--paper`,
      `--paper-raised` and `--paper-sunk`; both themes).
- [x] M4 `js/icons.js` + `SOURCE_ICONS` + `CONTENT_TYPE_ICONS`; replace every chrome glyph listed in gate 3 and both
      source-emoji tables; static glyph guard (with a guard-the-guard sample).
- [x] M5 `js/picker.js` (APG combobox + listbox; `upgradeSelect`; generic sections, filter input,
      counts, a collapsed "Show N more" group, a footer slot) with node + browser tests; all five
      `<select>`s get `data-upgrade="picker"` and are upgraded at boot. Always-on filter (spec U2-08
      amendment, §0.6): the Notes pickers declare it in markup with
      `data-filter-noun="sources|types|tags"` on `#f-source`, `#f-type` and `#f-tag`; `picker.js` then
      always shows the filter (placeholder "Filter <noun>…", empty state "No <noun> match") and ignores
      `config.filter`; every other picker keeps the automatic threshold (a filter above 8 options). A
      test pins both: the three Notes pickers show the filter with fewer than 8 options, and a short
      Ingest/Agent picker does not. With a query, Enter chooses the first match, never the pinned reset
      row. Browser tests: `tests/test_ui_browser_filter_search.py`.
- [x] M5b CSS-drawn controls: checkboxes used as settings get `role="switch"` (`index.html:269,331`,
      `tree.js:413-431`, `thread.js:121-126`) and a token switch; radios become a segmented control /
      radio cards; task-list boxes styled.
- [x] M6 No-native-control guard (static + browser, spec gate 3; bare and `window.` `prompt(`/`confirm(`/
      `alert(`; `type="date"` in HTML and set from JS); the date inputs and Move are allowed only by
      `u2-native-ok` markers on their own source lines, both comment forms (`<!-- … -->` on
      `index.html:120-121`, `// …` on the `prompt(` line in `inspector.js`); prove the guard fails on an
      unmarked date input and on an unmarked `prompt(`.
- [x] M6b U2-20 theme toggle (effective theme, icon, label) with the emulated OS-dark/light browser
      test (one click flips; the icon is `sun` while dark shows and `moon` while light does; the label
      names the action); U2-23 `--rule-strong` on control borders and the three flag inks on every flag
      text (`components.css:61,76,253,254,257,409`, `ingest.css:294-296,370-371`, `ask.css:216-218`),
      plus the static test (control borders use `--rule-strong`; dividers keep `--rule`: `--hair`
      declared once at `tokens.css:124` as `1px solid var(--rule)`, no scope redefining it, and
      `--rule-strong` only in control-border declarations,
      proven to fail on a sample divider using it; no declaration whose property is exactly `color`
      takes a bare `--flag-*`, `.dot-draft` allowlisted, a `border-color: var(--flag-ok)` fixture
      passes, proven to fail on `components.css:254`; the divider browser checks land in N5 and P8);
      U2-29 hover/focus/active for
      every button family + the search focus ring, with the three-state static test and the browser
      check that `.search-box:focus-within` shows the 2 px ring; U2-32 every transition moved into a `no-preference` block in its own file
      (`discovery.css`, `ingest.css`, `graph.css`, `marginalia.css`, `related.css`), the undo-only
      `reduce` overrides deleted, the transition guard (non-`none` values only) proven to fail, and the
      reduced-motion browser check.
- [x] M7 `static/display_name.js` (`displayTitle`) and `js/dates.js` (`formatDay`), node-tested; the
      tree's private formatter replaced. `displayTitle` leaves a date-like stem (`/^[\d_-]+$/`) as
      written: node cases in `tests/test_ui_display_name.py` for `2026-12-09` and `2026_12_09`
      (unchanged) and `2026-12-09-brief` (reads as words), each proven to fail without the rule (spec
      U2-05(d)).
- [x] M8 U2-04: `_discovery_row` date-only; rows render `<time>` via `formatDay`; browser: no time or
      offset text anywhere.
- [x] M9 U2-17: remove `results.js:109`, `discovery.js:115`; truncation-only `title`; static guard on
      id-valued titles; update `tests/test_ui_browser.py:962`.
- [x] M10 Server shared pieces: core `brain/generated_pages.py` (parenthesised fragment on `d.vault_path`,
      `%%` doubling) used by the shared base `_DISCOVERABLE_ANY_SENSITIVITY`, so `_DISCOVERABLE` and every
      permissive variant inherit it (related candidates adopt it in PR-O); `brain/snippet_text.py`
      `plain_snippet` + `tests/test_snippet_text.py` (95%); the newest-brief read (literal `d.draft = FALSE`,
      two frozen variants; tests skip a newer draft and a newer confidential brief, shipped as a `brief` field
      on `/api/recent` in PR-P); `content_type` on discovery rows; `vault_path` and `draft` on `BacklinkRow`
      and `GraphNode`, both `= None` (never defaulting to "not a draft"), filled for authored and derived rows
      (+ `vault/graph.py` growth record and trail hop); tests: no `backlinks_for` row has `draft` `None`, and
      `graph_format.to_json`'s node keys stay `id`, `title`, `kind`; `doc_date` on `fetch_document`'s row (+
      `brain/queries.py` growth record and trail hop); F6 audit rows; fix the `brief.py:340-342` docstring.
- [x] M11 Spacing `px` guard over new CSS.
- [x] M10b One brief signal (spec §0.6 item 8). **Moved out of PR-M to PR-M2** (team-lead,
      2026-12-25): a small PR into `feat/ui-round-2`, opened by the merge train right after #161 merges
      to master and master is merged into `feat/ui-round-2`, not folded into PR-N. It follows BF-01's
      final, stricter rule (no brief without at least one non-brief recent capture or a new watch hit;
      todos, pins, entities and duplicates render only beside one). Gate: CI 5/5, code review, security
      review. ~~`generated_pages` becomes the single brief signal~~ **Done in PR-M2: `brain.brief_page`
      is the single signal** (`BRIEF_PAGE_VAULT_PATH_RE` / `IS_BRIEF_PAGE_SQL`, BF-01's anchored
      `^daily/YYYY/YYYY-MM-DD-brief.md$`); `generated_pages.DAILY_BRIEF_SQL` is now an alias of
      `IS_BRIEF_PAGE_SQL` and `NOT_GENERATED_PAGE_SQL` composes it, so browse and `newest_brief`
      tightened to the anchored pattern. `activity.recent_captures` and the watch reads already
      composed `brief_page` (unchanged). `tests/test_brief_signal_parity.py` pins both uses to one
      answer (Postgres and Python `re`, NULL included), proven to fail with either pattern changed.
- [x] M12 Write `scripts/ui_screens.py` (task 0's copy is gone; PR-W's local
      `~/workspace/brain-qa/scripts/pr_w_screens.py` may seed it); capture gate-2 screenshots; CHANGELOG
      "Fixed".
- [x] M12b U2-35 (owner, 2026-12-24): `Cache-Control: no-cache` on `/`, `/static/**` and `/favicon.ico`
      through the `StaticFiles` subclass (validators kept, 304 on `/` and `/favicon.ico` too; not
      `no-store`); `tests/test_ui_cache_freshness.py` (header on `/`, `/static/index.html`, a CSS and a JS
      file, the favicon; 304 revalidation; API keeps `no-store`), each proven to fail.
- [x] M13 Security audit + four-verdict loop.

## PR-N — layout shell (`feat/ui-layout-shell`, merged as #169 → `9365e906`): U2-12 shell, U2-06, U2-19, U2-21, U2-22, U2-27; keeps U2-34

- [x] N1 Browser tests (`test_ui_browser_layout.py`): column counts/positions at the eight widths;
      rail-above-the-fold at 1280/1440/1920/2560; overflow at all widths, all tabs, both themes (fail).
- [x] N2 Split `components.css` into `tree.css`, `ledger.css`, `note.css` (pure move; `CSS_ORDER` and
      `<link>`s together; screenshots before/after identical in layout).
- [x] N3 Grid areas and breakpoints (1600 / 1280 / 780); note column `minmax(0,1fr)`; overflow-wrap on
      title/body/frontmatter/cards; `.result` minmax.
- [x] N3b Keep U2-34 (PR-W) green on the new grid: N2 moves its rules into `note.css` with no cap or
      centring; the static guard keeps scanning every `CSS_ORDER` sheet; the width test keeps all eight
      widths, rail shown (≥1280) or drawer closed (<1280), and `test_ui_browser_note_fill.py` gains the
      rail-hidden case at 1280/1440/1920/2560 (equal widths, wider than shown). Keep PR-W's
      `overflow-wrap: anywhere` on `.note-head`, `.note-body` and `.withheld` through the move: the static
      `test_every_note_view_block_wraps_a_long_token` and the long-URL fixture stay green. Keep
      `overflow-wrap: normal` on `.note-body table` (`pre` needs no rule: `white-space: pre`): the
      short-header 6-column table test at 320/375 stays green, and a new static check pins the table's
      `normal` declaration (proven to fail with it removed).
- [x] N4 `<aside class="note-aside">`; `placeInspectorBlock` host = aside; split `marginalia.js` into the
      TOC block and a new `js/backlinks.js` (today both live in one `aside.marginalia`,
      `marginalia.js:120-126,150-152`), behaviour unchanged; `INSPECTOR_BLOCKS` = Graph view, TOC,
      Related, Linked from; update the host-append count in `check_resize_is_not_inert` with the reason.
- [x] N5 Rail cards: shared `.rail-card` and heading style (U2-06); sticky rail with its own scroll.
      Tests: every rail card heading has the same computed style; the TOC heading is "Table of contents"
      (U2-06); a rail card's computed border colour equals `--rule`'s (U2-23 divider check).
- [x] N6 Rail toggle button beside the theme toggle + `⌘\` / `Ctrl+\`; `brain-ui-aside` persistence;
      `aria-pressed`; drawer below 1280 with focus return; ⌘B hides the tree at every width
      (`brain-ui-tree`). Tests: shortcut-clash static test; browser (U2-12): the toggle and `⌘\` hide and
      show the rail, the state survives a reload, `aria-pressed` follows it, below 1280 they open and close
      the drawer and focus returns to the toggle, ⌘B hides and shows the tree at 1920, 1440 and 1024.
- [x] N7 `breaks: True` in `build_renderer` (render test); thread-filter moved into `.note-head`.
- [x] N8 Seams (spec §3): `#filter-row` container in `index.html`; `js/filters.js` and `js/landing.js`
      extracted from `main.js` (behaviour unchanged, tests prove it); `store.js` `folder` param,
      `corpusRevision()` with `bumpCorpusRevision()` wired inside `bumpNoteRevision` (saves), at note
      create (`main.js:90-110`), delete and move (`inspector.js`) and terminal ingest jobs (`jobs.js`);
      `syncUrl({replace: true})`; `requestUi`/`onUiRequest` (frozen name set, `Map`, no payload).
- [x] N8a The filter row rendered by `js/filters.js` into `#filter-row` (markup moved out of
      `index.html`, behaviour unchanged; the date inputs' `u2-native-ok` marker moves with them); the
      controls re-seed from state on every dispatch (test: a `dispatch` of `filters.tag` updates the Tag
      control).
- [x] N8c U2-19 drawers (inert when closed, Escape, `aria-expanded`, scrim, close on pick, full width
      ≤780, toggles hidden off their tab); U2-21 `data-view="list"` at boot + back label by origin;
      U2-22 the coarse-width block for shared chrome; U2-27 new-note dialog. Tests: U2-19 closed drawer
      out of the tab order, Escape closes and returns focus, scrim click closes; U2-21 the two-row top
      bar at ≤480 (badge `nowrap`; tabs share the second row); at 320 and 375, read-only, the badge is
      one line box tall and every tab label lies inside the strip's visible box; U2-21 at 320, 375 and
      768 the boot view is the
      list at ≤780 and the back label names the origin; U2-22 the gate-1 target sizes for shared chrome (≥44 px at 375/768/1024 and at 1280 with a coarse
      pointer; ≥24×24 at 1280 with a fine pointer);
      U2-19 at 375/768/1024 choosing a note closes the tree drawer and `aria-expanded` follows the
      state; U2-27 Create disabled with an empty and with a spaces-only title, the "A title is required"
      hint shown, Enter does not submit, the "Folder (optional)" label and the "e.g. projects"
      placeholder.
- [x] N8b Discovered roster: modules under `static/js/` rostered by location; `.js` directly under
      `static/` and everything under `static/vendor/` opted out by location with written reasons;
      `CSS_ORDER` parsed from `index.html` `<link>` order and checked against `css/` minus `CSS_OPT_OUT`;
      prove each check can fail (an unlisted file, a missing link).
- [x] N9 Update `test_ui_browser_inspector_blocks.py`, `test_ui_browser_reading.py`,
      `test_ui_browser_related.py` (`:421`, `:461`, `:487`) and `ui_graph_harness.py` `CANONICAL_BLOCKS`
      (`:344`) to the rail order and the split marginalia.
- [x] N9b PRM-D1 (spec §0.6 item 8): `scripts/ui_screens.py` refuses ports 8765 and 8766 and captures
      only when the server reports the demo database (55433, or a demo marker in `/api/health`). Tests:
      each refusal, and the demo case passing, each proven to fail with its check removed.
- [x] N10 Screenshots; CHANGELOG "Changed"; security review + full audit of the touched .py files (the
      renderer) + four-verdict loop.

## PR-O — rail content (`feat/ui-rail-content`, merged as #174 → `92cfe88e`): U2-13, U2-05, U2-03

- [x] O1 TOC card (U2-13): disclosure, single rail line, monotone indentation, fit-content highlight,
      current-section observer, focus to heading; breadcrumbs out of the outline. Port the reading
      suite's TOC cases. Tests (browser, U2-13): the highlight is no wider than its link text plus
      padding; the current section changes on scroll, one at a time; the disclosure collapses and
      `aria-expanded` follows; a click scrolls the body and focuses the heading; indentation is
      monotone in level.
- [x] O2 Related candidates exclude generated pages (`brain/generated_pages.py`) in SQL (MCP and CLI
      Related change with it, deliberately); candidate-SQL tests (strict and permissive); `brain connect`
      is out of scope (spec §4).
- [x] O3 `compute_related` keeps its 240-char slice and adds `snippet_markdown` (the unsliced chunk;
      amended in PR-O #174, see spec U2-05(a)); `routes_related` applies `plain_snippet` to it and shows
      "…" when it cut; route tests: the snippet is plain (no markdown syntax,
      no wikilink path) and flagged truncated when it cut, not flagged when it did not; update
      `test_ui_routes_related.py:295`; `test_related_compute.py` gains a `snippet_markdown` test
      (line breaks kept); the MCP test unchanged (MCP lists its fields explicitly).
- [x] O4 Compact related rows (icon, display title, 2-line clamp, 32vh list, 10 rows). Tests (browser):
      2-line clamp, icon per source, no overflow at the 1280 rail width.
- [x] O5 U2-03: `_backlink_payload` dedupes by document id and passes `vault_path` and `draft` (added in PR-M);
      counts consistent; folder suffix on title collisions; drafts keep their badge; backlinks rows
      styled like Related rows; route + browser tests, including a route test that no shipped row has
      `draft` `None` (spec U2-03).
- [x] O6 Screenshots; CHANGELOG "Fixed"; security audit (incl. PRM-D2: the draft and sensitivity gates
      for `BacklinkRow`'s `vault_path`/`draft`, which first reach a route here, in `/links`) +
      four-verdict loop. (`GraphNode`'s `vault_path`/`draft` first reach a route in PR-S; see S10.)

## PR-P — middle column (`feat/ui-middle-column`, merged as #170 → `6d79e12d`): U2-16, U2-08, U2-09, U2-14, U2-18, U2-24, U2-31, U2-22 (tag view back button)

- [x] P1 Tag picker configuration through `picker.js`'s API (filter input, counts, facets refill,
      one-offs); `picker.js` itself is not edited; keep `data-filter-noun` on `#f-source`, `#f-type` and
      `#f-tag` if those selects move, so the always-on filter input is never turned off
      (placeholder "Filter tags…", empty state "No tags match"). Tests (browser, U2-08): picker opens
      from the Tag control and from `requestUi("tag-picker")`, filters as typed, shows counts sorted by
      count, keyboard-operable, its list scrolls inside the popover (scroll containment).
- [x] P2 `js/date_range.js` (presets, typed From/To, APG date-grid dialog). Tests (U2-09): node,
      parse/validate (valid, invalid, reversed, leap day); browser, presets set the `after`/`before`
      params, a typed range applies, the grid keyboard path (arrows, PageUp/PageDown, Enter, Escape
      returns focus), Clear clears.
- [x] P3 Filter row (`filters.js`): Source / Type / Tag pickers + Date; active-filter chips; one row at
      ≥21rem; URL params round-trip; delete the date inputs' `u2-native-ok` marker in `filters.js`. Tests
      (browser, U2-08/U2-09): one row at 1280 and 1920, the `tag`, `after` and `before` URL params
      round-trip, no `input[type=date]` in the DOM. Source and Type pickers keep the always-on filter
      ("Filter sources…", "Filter types…"; "No sources match", "No types match"). Test (browser, U2-08
      amendment): keep `tests/test_ui_browser_filter_search.py` (added in M5) green for Source, Type and
      Tag, including the Enter-picks-first-match case; extend it if the selects move. Even row
      (spec U2-09 design note): every control in the row (three pickers, Date button) is the same height,
      ≥44 px; browser test at 375, 768 and 1024 that their heights are equal.
- [x] P4 Tag picker refills from search facets; fix the `routes_meta.py:127-130` docstring; one-off
      toggle and the `brain tags suggest-merges` hint (U2-18). Tests (browser): after a search the picker's
      counts are the response's facets, not the corpus counts (U2-08); one-offs hidden by default behind
      "Show N tags used once", the hint shown (U2-18).
- [x] P5 Recent rows (U2-14): type icons, display titles, `formatDay`; the pinned newest-brief row (the
      `brief` field on `/api/recent`, `routes_discovery.py`) and "All briefs". Tests: route, the `brief`
      field is the newest browseable brief (a newer draft brief never; a newer confidential brief not
      under the strict lens) and no generated page is among the rows; browser, at most one brief row,
      icons vary by type, no file extension in any title, "All briefs" opens the `daily/` folder view.
- [x] P6 `js/folder_view.js`: the ledger folder view driven by `state.folder` (gated tree data, drafts
      badged, "No notes in this folder" when empty); answer `onUiRequest("tag-picker")`. Tests (browser,
      U2-07): with `state.folder` set, the ledger lists that folder's notes newest first, drafts badged;
      an empty folder shows the message.
- [x] P7 Top tags (15, two weights, counts) + "All tags…"; caption removed. Tests (browser, U2-16):
      15 tags at most, counts visible, no caption; the idle composition (search, filter row, ≤12 recent
      rows + the brief row, ≤15 tags, "All tags…"); the keyboard path through the column in order.
- [x] P8 Designed states (skeleton, empty, no results with chips + Clear, error + Retry);
      `scroll-padding-top` from `--search-head-h`; `.disc-row` separator selector fix. Tests (browser,
      U2-08/U2-16): each state rendered; a focused row is never under the sticky bar; recent rows have
      separators whose computed border colour equals `--rule`'s (U2-23 divider check).
- [x] P9 Search ledger snippets through `plain_snippet` (closes Q16).
- [x] P9b U2-24: `routes_search` replaces the `fallback_json` spread with `fallback` + `fallback_code`
      and drops `timing_ms` from `meta` (no `timing_with_stages` call); delete `timing_with_stages`
      (`format_search.py:349-368`) and its three tests (`test_format_search_stages.py:59-78`); rewrite the
      UI tests in `test_rerank_surfaces.py`, `test_engagement_surfaces.py`, `test_doc_leg_surfaces.py`
      to keep their ranking assertions and assert no `timing_ms`; in `test_ui_search_fallback.py` drop
      `:170`'s timing assertion (keep `fts_only`) and `:387`'s payload timing line (`:384`'s
      `duration_ms` covers it), both asserting no `timing_ms`; `results.js` stops reading timings.
      Route tests: code on transient and permanent failures, `fallback_reason`/`fallback_note` absent, no
      class name in the JSON; with a stage on and off, no key named `timing_ms`, `embed`, `sql`,
      `total`, `rerank`, `engagement` or `doc_leg` at any depth (exact match; `facets`, `embed_cached`
      and `total_documents` stay); `meta`'s key set pinned.
      Browser: plain notice copy, the meta line exactly the count with no timings. `plain_snippet`
      replaces `snippet` in place before `_redact` (test: confidential hit under titles-shown/bodies-
      withheld keeps an empty snippet). U2-31 tag view heading (browser: `h2` with tag and count; back
      button ≥44 px at 375/1024).
- [x] P10 Screenshots; CHANGELOG "Changed"; security audit + four-verdict loop. (PRM-D2 does not
      apply: PR-P adds no route that carries `vault_path`/`draft` from `BacklinkRow` or `GraphNode`.)

## PR-Q — tree (`feat/ui-tree`, merged as #173 → `1f03f0fb`): U2-10

- [x] Q1 Browser tests: one-line rows, truncation-only `title`, no rail overflow, focus ring inside, the
      open note revealed inside a collapsed folder, a followed folder link revealed (fail). (Collapsed
      default and count badges already exist; keep their tests green.)
- [x] Q2 `displayTitle` labels, ellipsis, inset focus ring, `overflow-x: hidden`.
- [x] Q3 Reveal the open note and the folder in `state.folder` (expand ancestors, scroll into view,
      roving tab stop); a leading `_` dropped from folder names, nothing else changed (test:
      `_ingested` → "ingested").
- [x] Q4 Screenshots; CHANGELOG "Fixed"; security review + full audit of the touched .py files
      (`ui/tree.py`; `test_ui_tree_confidential.py` unchanged and green) + four-verdict loop.

## PR-R — note page (`feat/ui-note-page`, merged as #171 → `91537c70`): U2-07, U2-11, U2-26, U2-28

- [x] R1 Move the existing link code from `render.py` into `ui/render_links.py` (frees room; `render.py`
      is at 799): `classify_link_kind`, `LINK_KIND_ATTR`, `_render_link_open`, `_scheme_is_allowed`,
      `_is_tag_url`, `_starts_with_any` and the prefix constants (`render_links` imports nothing from
      `render`); classify `//host`
      targets as external; add folder / tag-index / tag kinds with
      percent-encoded, HTML-escaped hrefs, only for scheme-less, non-`//` targets that passed
      `_scheme_is_allowed`; folders never resolved server-side. Tests: `"`, `<`, `&`, `#`, `?`, `%`, `..`,
      `javascript:`, `//host` in folder and tag targets; point `test_ui_render_link_kinds.py:20` at
      `render_links` and extend it; add `folder` to `test_ui_browser_lede.py` `LINK_KINDS` (`:126`).
- [x] R2 `ui/render_cards.py` (home note, or a **vault-tier** note with `cssclasses: cards`; decided in
      `notes_service.py` and passed as `cards: bool`; the value never written into markup; link vs
      static cards; Token-built; emoji by `unicodedata` category, no new dependency) with
      `test_ui_render_cards.py` (scopes, ingested note cannot opt in, lead kinds, ZWJ emoji, XSS strings).
- [x] R3 `js/links.js` delegated click handler: same-origin, same-path URLs only; `id` must look like a
      UUID or hex prefix; sets `id` / `folder` / the `tag` filter; `?view=tags` → `requestUi("tag-picker")`;
      URL values reach the page only via `textContent`; never navigates away. Tests (browser, U2-07):
      landing opens `index.md` with no extra history entry, Back leaves the app, each link kind does its
      thing (a folder link sets the folder state; the listing itself is P6's), cards show 1/2/3 columns
      by width, a link card is one tab stop and a static card none.
- [x] R4 `js/landing.js`: open `index.md` via `syncUrl({replace: true})`; designed no-home welcome.
- [x] R5 Card CSS in `note.css` (container-query 1/2/3, stretched link, static cards inert).
- [x] R6 U2-11 header in a new `js/note_header.js`: folder breadcrumb, meta line with `date =
      coalesce(doc_date, ingested_at)` (payload field added in `notes_service.py`), tag chips → filter,
      Draft switch; update `test_ui_browser_copy_path.py:307`; breadcrumb separators bound to the
      segment before them, middle segments truncated with "…". Tests (browser, U2-11): at 320 and 375, a
      four-deep synthetic path's breadcrumb is one line and no line starts with a separator; with segment
      names long enough to overflow at 320 and 375, a middle segment renders as "…" and the first and
      last render in full; move PR-W's
      breadcrumb-segment `overflow-wrap: anywhere` to the header breadcrumb and update `WRAPPING_BLOCKS`
      in `test_ui_note_fill_static.py` to its selector (the long-URL fixture still shows no overflow);
      the meta text for a vault note and an ingested note (source shown only when it differs from the
      tier); a tag chip click sets the tag filter; the Draft switch has `role="switch"`, `aria-checked`
      and its hint when on; `test_ui_note_source_kind.py` stays green unchanged.
- [x] R7 U2-11 Move dialog in a new `js/move_dialog.js` replaces the bare `prompt(`; delete its
      `u2-native-ok` marker in `inspector.js`. Tests: pick and move, focus return, Escape without a
      request, a 4xx keeps the dialog open, no `prompt` call.
- [x] R7b U2-26 edit keeps reading position (nearest heading), save state only in edit, copy failure
      toast; U2-28 h4-h6. Tests: U2-26 the caret at the last heading above the viewport (the start with
      none) and the position kept across edit and back, no save state in read mode, a failed copy shows
      the toast text and the button row does not shift; U2-28 h1→h4 sizes strictly decreasing, h5/h6
      uppercase 0.8rem in `--ink-muted`, margins from `--s-*`.
- [x] R8 Screenshots; CHANGELOG "Added"; security audit + four-verdict loop.

## PR-S — Graph tab (`feat/ui-graph-tab`, merged as #172 → `acec9df2`): U2-02 §2.3-§2.6

- [x] S1 `graph_data(exclude_drafts=)` with tests (BFS never crosses a draft); growth record + ceiling
      trail hop; F6 audit row, with the permissive variant's titles-lens reason.
- [x] S2 New `ui/queries_graph.py`: `graph_node_attributes` (literal `d.draft = FALSE` in both frozen
      variants, `sensitivity` server-side only), `corpus_flags` (corpus-level gated `EXISTS`, both
      endpoints gated), `root_state` (`(sensitivity, draft)`, one statement), `graph_snapshot`
      (REPEATABLE READ, READ ONLY on the autocommit connection via `conn.transaction()` + `SET
      TRANSACTION` first; raises a named error unless `conn.info.transaction_status` is `IDLE`);
      `ui/queries.py` untouched; amend the layering docstring in `ui/__init__.py`; F6 rows. Tests: an
      isolated note still reports `corpus_linked` true when the vault has links; links only between
      withheld documents report `corpus_linked` false under the strict lens;
      `current_setting('transaction_isolation')` is `repeatable read` inside `graph_snapshot` and
      autocommit is restored after; entering `graph_snapshot` inside an open transaction raises the
      named error.
- [x] S3 `ui/graph_payload.py` (dedupe, direction, degree for cap order, distance, folder, caps, the G14
      evidence allowlist, evidence dropped on a confidential endpoint unless bodies are served, reachability
      recomputed after the attribute drop) with `test_ui_graph_payload.py`, including the mutation-checked
      evidence test and the withheld-bridge test; route test: no `sensitivity` key or value anywhere in
      either response, at every depth, under both lenses.
- [x] S4 `GET /api/graph` + `?depth=` on the rooted route (new shape only when `depth` is present; the
      ring's old shape otherwise until PR-U; 400 `invalid_depth`, 403 `graph_draft`; `exclude_drafts=True`
      and the draft-root 403 on both shapes; `corpus_linked` from `queries_graph.corpus_flags` on both
      shapes, so no graph route reads `queries.corpus_has_links`; all reads in one REPEATABLE READ
      transaction);
      `test_ui_routes_graph.py` incl. depth-3 traversal through a confidential and a draft node on both
      shapes; both routes in `_KNOWN_GATED` and `"depth=3"` in `_QUERY_STRINGS` (plus a bare case until
      PR-U); no-build import rule; the G14 test (unknown key, dates, type checks, both lenses,
      mutation-checked); `docs/ceiling-table.md` and `docs/audits/f6-residue-audit.md` rows.
- [x] S5 `static/graph_model.js` + `tests/test_ui_graph_model.py` (node): configs, filters, degree,
      radius, recency, colour, labelPlan (incl. collision culling), search, keyboard, visited.
- [x] S6 `js/graph_canvas.js` + `js/graph_input.js` (canvas, DPR, ResizeObserver, pre-settle 300 ticks,
      time-slicing, draw on demand, theme re-read, hit-testing, drag/zoom/pan, reduced motion).
- [x] S7 `js/graph_tab.js` + the Graph tab in `index.html` / `main.js` / `test_ui_tabs_static.py`;
      modes Global / Local / Plain; toolbar, chips, legend, tooltip, search, visited, ⌘G, Escape, list
      view, degraded states (§2.12), refetch on `corpusRevision()`.
- [x] S8 `tests/test_ui_browser_graph_tab.py` covering the parity rows marked BT, and every 2.11a row
      marked Ported or Superseded that belongs to these modes; including the G14 tooltip: one line per
      derived relation in the §2.14 wording for each rule ("Same email thread · 1.00", "Same day with a
      shared participant · 0.70", "3 shared participants · 0.40"), and under titles shown with bodies
      withheld the rule name alone for an edge with a confidential endpoint.
- [x] S9 `scripts/measure_graph_view.py`; record the §2.13 numbers in the PR body; CI fps floor test.
- [x] S10 Screenshots; CHANGELOG "Added"; security audit (incl. PRM-D2: the draft and sensitivity gates
      for `GraphNode`'s `vault_path`/`draft`, which first reach a route here, through the Graph tab's
      `folder` key and its draft exclusion) + four-verdict loop.

## PR-V — Ingest and Agent (`feat/ui-ingest-agent`, merged as #177 → `69751b78`): U2-25, U2-30, U2-22 (their sheets)

- [x] V1 Browser tests: Ingest layout at 1440/1920/2560 (Recent jobs directly under Jobs; pane width
      ≤ 80rem, equal at 1920/2560, centred), the Agent pane 46rem and centred, 44 px targets, the Agent
      failure copy (`<code>`, no raw code), the Inbox empty-state sentence (the spec's exact text:
      names `drop-folders.toml` and the guide, no `kind =` or `auto =`), disabled Ingest without a selection, job time format (no seconds today,
      `formatDay` beyond), the model-down notice persists until an ask succeeds (fail).
- [x] V2 U2-25 layout (`ingest.css`, `ask.css`); U2-22 coarse block in both sheets.
- [x] V3 U2-30: backticks → `<code>` nodes, no raw codes, the persistent model-down notice; inbox empty
      copy; Ingest disabled until a pick; job times.
- [x] V4 Screenshots; CHANGELOG "Fixed"; security review + full audit of the touched .py files
      (`ask_errors.py`) + four-verdict loop.

## PR-T — Workbench (`feat/ui-graph-workbench`, merged as #189 → `0fd1d10e`): U2-02 §2.7

- [x] T1 `graph_model.js` diagnostics + lenses (GM tests: derived counted once, Suspicious = weight < 0.5).
      (As built, the lens code lives in `static/workbench_model.js`.)
- [x] T2 Workbench mode registered in `graph_tab.js`; styles in `graph_view.css`; `js/workbench.js`: lens rail, inspector, metrics, NEEDS REVIEW, ranked STRONG RELATIONS, hover
      and focus select; stacks below 900 px.
- [x] T3 `tests/test_ui_browser_workbench.py` (parity rows marked BW).
- [x] T4 Screenshots; CHANGELOG "Added"; security review + four-verdict loop.

## PR-U — rail graph card, ring retired (`feat/ui-graph-rail`, merged as #208 → `7e1cdba2`): U2-02 §2.8, §2.10 (after PR-T and all of wave 2)

- [x] U1 `js/graph_rail.js` (opens tab modes only via `openGraph(mode, rootId)`; `main.js` import swapped): the rail card (full rail width, a 16rem drawing area per the spec §2.8 ruling as amended in PR-U (was 22rem tall);
      search, four buttons, depth control persisted, legend, ⌘/Ctrl+wheel zoom, states);
      `tests/test_ui_browser_graph_rail.py`: depth-1 labels at rest (≥8 of 12 visible at 1440, the rest
      culled only by overlap), every §2.11b row marked BR.
- [x] U2 Port the ring suites per §2.10; keep `ui_graph_harness.py` with its stub on the new shape;
      rewrite the ring selectors in `test_ui_browser_related.py:421-490` and the ring parts of
      `test_ui_routes_graph.py`; drop the gate test's bare-request case.
- [x] U3 Delete `graph_layout.py`, `GRAPH_CAP`, the route's old shape (and default `depth` to 1),
      `js/graph.js`, `css/graph.css`, `tests/ui_graph_geometry.py`, `tests/test_ui_graph_layout.py`, the
      ring suites; move `ui_graph_harness.py`'s stub to the new shape. The PR body lists every removed
      test function as ported (new name) or retired (reason).
- [x] U4 Screenshots; CHANGELOG "Changed"; security audit + four-verdict loop.

## FIN — `feat/ui-round-2` → master (spec §0.5)

- [ ] FIN1 After PR-U merges: merge master into `feat/ui-round-2` if it moved (never rebase); open the
      integration → master PR with a body listing every merged PR and its verdicts.
- [ ] FIN2 Screenshots from the demo sandbox at 375, 1024, 1440, 1920 and 2560 in both themes, every
      surface, under `~/workspace/brain-qa/shots/fin/<sha>/`.
- [ ] FIN3 CI 5/5 and the four verdicts at the exact head SHA: code review, a completion audit against
      the whole plan, security audit, design review. Any new commit re-runs them.
- [ ] FIN4 Merge; reinstall :8765 from master per the launch contract; stop the :8766 preview by PID;
      ping the owner that the round is on :8765 for their approval (§0.4). No tag, no release. Under
      the owner's hold (spec §0.6 item 7) the merge goes ahead and the reinstall and restarts are owed.

## Outside the round (spec §0.6)

- [x] GS-00 (#183, `26abd23e`) and GS-00b (#200, `7756ca64`) landed on the integration branch.
  See spec §2.3 for the derived-link backbone, §2.6 for the label budget and toolbar, and §2.7 for
  Workbench. At ≥1280 px Global, Local and Workbench keep tools on the first row. Tier and Source
  sit on the second, with Depth first in Local. Plain keeps one row at ≥781 px.
- BF-01 brief self-reference (spec §0.6 item 3): a separate PR to master, #161 on
  `fix/brief-skip-self-reference` (teammate brief-skip); not part of `feat/ui-round-2`, not blocking it.
  - As merged (`c3b8c4db`), `recent_captures` keeps `exclude_briefs: bool = False`; the brief, its
    only caller, passes `True`. The watch reads skip brief pages unconditionally.
  - [x] BF1 Tests first, each proven to fail and mutation-checked: prior briefs never count as captures;
        `is_empty` is the single decider, and a duplicates count or an open todo alone keeps it empty
        (standing state; corrected 2026-12-26, see spec §0.6 item 3); no stored brief is edited or
        deleted.
  - [x] BF2 The fix, then the E2E proof on the test DB or the `brain demo` sandbox (never prod), quoted
        in the PR body: only a prior brief → no page; a real capture plus a prior brief → a page listing
        only the real capture, with no "review Brain Brief" suggestion; duplicates only → no page; an
        open todo only → no page (corrected 2026-12-26, see spec §0.6 item 3). CHANGELOG
        `## 0.4.0 - 2026-11-08` "Fixed".
  - [x] BF3 The gate and merge to master completed in #161. The fix reached this branch through
        #166. The later daemon reinstall and :8765 restart at `1fdefc4b` include #161.
- PR-L's deferred notes D1 (redirects in `scripts/vendor_static.py`) and D2 (no `.env` in the preview
  worktree; IB2 ops rule): post-release backlog unless a later PR touches the file. D1 is closed:
  fixed early in #196 (`b41306f1`, `vendor_static` refuses redirects) and completed in #204
  (`432bf0c8`, a clean 3xx refusal and loopback-only tests), with follow-ups #211 (`e8b1383a`) and
  #214 (`526c2695`). #217 (`9761919a`) covers malformed redirects and unsupported SVG codecs.
  D2 stays an ops rule.
- Held for the release discussion: the 55 skipped worktrees, old `data/postgres` copies, every open
  Dependabot PR (currently #157, #144, #134; #71 closed), BL-57 … BL-98, the GraphRAG docs fix.
- The temporary hold in spec §0.6 item 7 has ended for the approved service refreshes.
  IB2 continues through FIN4. Release approval is separate.
- BF-03 (spec §0.6 item 8; formerly BF-02, renamed because #167's BF-02 is the dedup fix):
  `review weekly`'s "New captures" lists brief pages; fixed with the shared brief signal.
  - [x] B1 Tests first (RED, then mutation-checked): `iter_ingested_docs(exclude_briefs=True)`
        drops only an anchored brief page; `build_weekly_report` never lists one in `ingested`
        (the flipped `test_the_weekly_review_reader_still_sees_brief_pages`).
  - [x] B2 `iter_ingested_docs` gains `exclude_briefs` composing `IS_BRIEF_PAGE_SQL`; the weekly
        report passes `True`. The graph path's `weekly_active_communities` and
        `_community_window_docs` compose it too (code review M1(b)), tested through
        `build_weekly_report` with a fake enricher, RED first and mutation-checked.
  - [x] B3 Gate: CI 5/5, code review, completion audit, security audit; merged into
        `feat/ui-round-2` (#198, `af92dcfc`).
  - [x] B4 Security review P1 (follow-up PR): `_community_window_docs` called directly over a
        confidential x brief x no-vault-path matrix, so its own confidential gate has a test that
        fails when the gate is removed (it was masked by the community gate) (#201, `62eea910`).
- GWS-T1 (spec §0.6 item 9): a separate PR to master on `fix/gws-kill-switch`, after #161.
  - [x] G1 Tests first: a recording fake runner proves `BRAIN_GWS_DISABLED=1` stops every spawn
        before launch. `real_gws_runner` raises `DirectoryRefreshError` and `brief_delivery.run_gws`
        raises `DeliveryError`. Malformed values fail closed. The tests were mutation-checked.
  - [x] G2 The switch; the implicit krisp refresh is skipped only on a positively identified scratch
        database that is also not prod (test both halves: a scratch name on prod, and a non-scratch
        test DB, each still refresh).
  - [x] G3 Gate: CI 5/5, code review, completion audit, full security audit; merge to master; add
        `BRAIN_GWS_DISABLED=1` to the team shell prelude. (merged to master as #163 → `addc845d`,
        2026-12-26; reached `feat/ui-round-2` through #207; `BRAIN_GWS_DISABLED=1` is in the team shell
        prelude)

The last master sync was #225 (`950188cc`), bringing master through #223 (`fc5a1ab4`) into
the integration branch. Spec §0.6 items 10–12 record the follow-ups. FIN1 remains open until
the integration PR is filed.

## Order and parallelism

Task 0 → PR-K ∥ PR-W (both to master) → `feat/ui-round-2` cut → PR-L → PR-M → PR-N → wave 2 (PR-O ∥ PR-P
∥ PR-Q ∥ PR-R ∥ PR-S ∥ PR-V, built in parallel worktrees, each with its own test DB). PR-T starts
when PR-S has merged and may overlap the rest of wave 2. PR-U starts when PR-T and every wave-2 PR have
merged.
Wave PRs edit only the files spec §3's ownership tables assign them (plus their own new test files,
`CHANGELOG.md`, and their own rows in `docs/ceiling-table.md` and `docs/audits/f6-residue-audit.md`); a needed change to any other file stops the task and goes to the coordinator. Each PR's worktree is cut from `feat/ui-round-2` after its predecessors merge
into it. The owner follows along on the read-only :8766 preview and approves the whole UI after the
final integration → master PR, before any version is cut.
