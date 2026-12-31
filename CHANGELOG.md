# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Two version axes

This repository ships two independently versioned artifacts, each with its own
git tag scheme:

- **`v*` tags** — the **brain CLI** (the Python package `secondbrain-py`). These
  entries below track that axis. A `v*` tag cuts a GitHub Release and publishes
  the sdist+wheel to PyPI (`.github/workflows/release.yml`).
- **`age-image-*` tags** — the prebuilt **Apache AGE Postgres image**
  (`ghcr.io/mshtawythug/second-brain-age`, tag
  `pg16-v1.5.0-rc0-pgv1.0.0`). Its version string is pinned to the AGE +
  pgvector versions baked into the Dockerfile, not to the CLI version, and it is
  published by `.github/workflows/publish-age-image.yml`. Bumping the CLI does
  not rebuild the image; rebuilding the image does not bump the CLI.

## [Unreleased]

## 0.4.0 - 2026-11-08

<!-- Unbracketed until the `v0.4.0` tag exists: a bracketed heading needs a link definition, and a
link to a tag that has not been pushed 404s (tests/test_repo_hygiene_files.py). Once the tag is
pushed, bracket this heading, add `[0.4.0]: .../releases/tag/v0.4.0` and retarget `[Unreleased]`
to `compare/v0.4.0...HEAD`. -->

### Changed — dependencies

- The CLI supports Typer 0.26 through 0.30. The development tools now
  accept coverage 7.18 and mypy 2.5.
- The full profile and AGE test image use pgvector 1.0.0 with PostgreSQL
  16 and Apache AGE 1.5.0-rc0. Existing databases retain their installed
  extension version until it is updated separately. The base now uses Debian
  Trixie. Review [upgrade considerations](docs/graphrag.md#pgvector-10)
  before switching an existing volume.

### Upgrading from 0.3.0

This upgrade requires separate operator approval. Keep the writers paused through
verification. Review [managed mirror recovery](docs/cli-reference.md#managed-mirror-recovery)
before starting.

1. Stop the writers. `brain-down` stops the vault watcher (`com.brain.watcher`), plus the retired
   `com.brain.build` if a 0.3.0 install still runs it, and nothing else. So also quit any running
   `brain ui` and `brain mcp serve`, and avoid 07:00, when the daily brief (`com.brain.brief`)
   runs. If `com.brain.dropfolders` is installed it runs every 10 minutes, so unload it first with
   `launchctl bootout gui/$UID/com.brain.dropfolders`. Its plist stays, and `brain-up` reloads it.
   `launchctl list | grep com.brain` shows a PID in the first column for a job that is running.
2. After all writers have stopped, take and verify a paired backup of the database
   and vault. Keep both copies together. Check what `brain backup` includes before
   relying on an archive.
3. Install 0.4.0 using `pip install --upgrade secondbrain-py`, or pull a source checkout and reinstall
   it. From a source checkout, also run `bin/brain-skills-sync`: the agent skills changed in this
   release.
4. Confirm the database and embedder configuration before running `brain init`.
   It applies migrations 028 to 033 in order and may also reconcile the embedding
   schema. Migration 033 adds the managed mirror journal and baseline tables.
   Migrations 028 and 032 wait at most 3 s for
   a lock (`lock_timeout`); 032 builds an index on `search_queries.session_id`, which holds back a
   search's log row (not a read) while it builds. **031 sets no `lock_timeout`**. Its new table's
   foreign key takes a `SHARE ROW EXCLUSIVE` lock on `documents`, so it waits behind any open
   writer, and every writer after it waits behind it. That is why the writers stop first.
5. Verify the schema and permissions. Confirm matching versions of the CLI, MCP,
   UI and watcher before resuming. Never mix legacy and journal-aware writers.
   Start again with `brain-up`. It reinstalls the launchd daemons (reloading `com.brain.dropfolders`
   if its plist is there), and its first run removes the `com.brain.build` LaunchAgent (see
   *Removed — the Quartz wiki* below).
6. **The document leg ships off** (`BRAIN_DOC_LEG=false`), and so does the reranker. Turn the leg
   on only after step 4 has applied 031, then fill it with `brain docembed backfill`. The
   engagement stage ships off too (`BRAIN_ENGAGEMENT_ALPHA=0`, `BRAIN_ENGAGEMENT_BETA=0`).
7. Some entries below carry their own upgrade line. Steps 3, 4 and 5 cover the skills, migration
   and launchd ones (for example the `sources/` skill recipes, and 030 and the daemon reinstall in
   RM-19). One is separate and optional: a `brain setup --profile full` install that wants the
   corrected AGE image re-runs setup with the stack stopped (*Fixed — the `full` profile pulled
   the old AGE image*).

### Fixed — a failed `gws` call no longer shows what `gws` printed (FT-01)

- When a Calendar or Contacts refresh's `gws` call failed, its error quoted up to 200 characters of
  `gws`'s own error output, which can echo account details, and a traceback of a failed or timed-out
  call (and of a timed-out brief email) also showed the full command line. The error now names
  only the command words, the exit code and a fixed hint, for example `` `gws calendar events
  list` failed (exit 2); run it by hand to see why; bin/gws-reauth fixes an expired login ``.
  `gws`'s error output is no longer read at all, and no timeout chains the command line. Every
  caller already logged by class only, so this was reachable only through an uncaught error.

### Fixed — the vault watcher logs and counts a note it could not sync (FT-03)

- A note the watcher could not sync (no `title`, malformed frontmatter, refused by the secret
  guard, mirror drift) used to leave no trace: the error went into the sync report and the
  watcher never read it. Each failure is now logged at WARNING, once, by vault path, id and
  title, with a short reason such as `_SyncError[missing title]` or
  `_SyncError[malformed frontmatter] from ScannerError[2:9]`. The log never includes the note's
  text, and an `id` that is not a UUID is logged as `invalid`.
- The watcher logs how many errors its startup sync had, and its shutdown line reads
  `stopped after N events (E errors, S sync errors)`. Both are WARNING when there are errors, so
  they reach the daemon's `err.log`.
- One-shot commands that sync a note (`brain vault sync`, `brain note new`, `brain edit`, the
  daily index) now also print that WARNING line on stderr, next to their own `error:` line.
- A note that is not valid UTF-8 no longer stops `brain vault sync` and the watcher's startup
  sync partway: it is one logged error and the rest of the vault syncs.
- When a live edit or rename introduces invalid UTF-8, the watcher records one sync error,
  clears the cached note and picks up the next valid edit without a worker traceback.

### Fixed — `brain ui`: the note's Table of contents, Related and Linked from cards (U2-03, U2-05, U2-13)

- **Table of contents.** The outline is a rail card with a "Table of contents" disclosure (it
  collapses, and says so with `aria-expanded`). One rail line runs down its left side, and each
  heading is indented by its depth below the note's shallowest heading. The section you are reading
  (the last heading above 30% of the note pane) is marked in accent, as wide as its text and no
  wider. Clicking an entry scrolls to the heading and moves focus to it. A note with no headings
  shows no card; the folder path is in the note header now.
- **Related.** Snippets are plain text: no `##`, `**`, list dashes, `_Source:_` or `[[_ingested/…]]`
  paths, cut at a word with "…". Rows are compact: an icon for the source or note type, the title
  on one line (a slug title such as `q3-planning-notes` reads as words), and two lines of snippet.
  Daily briefs, weekly reviews, People Hub pages, the home note and the daily index stay out
  of Related. Generated weekly reviews also stay out of Recent, tag lists and browse tag counts.
  MCP `brain_related` uses the same exclusions and keeps its existing snippet format.
- **Linked from.** A page that links to the note in two ways (`[[X]]` and `[[folder/X|alias]]`, or
  a link and an embed) is listed once. Two different pages with the same title show their folders.
  A draft shows the tree's draft dot. The rows look like the Related rows.

### Fixed — A repeat setup can recognize a running local installation

An occupied port can now produce a read-only success on a verified,
matching Linux Docker Engine installation. Setup checks the generated
files, local service, mounted data and database before returning. It
refuses uncertain cases before reset or startup. The CLI accepts host
ports from 1 through 65535. See [setup eligibility](docs/cli-reference.md#brain-setup).

### Added — Footnotes, callouts and display math in the note reader

Follow numbered references and return to the original passage by keyboard.
Recognized Markdown callouts show a labelled title. Display equations use
native MathML with a source view and a literal fallback. These features
work locally and preserve Markdown in the editor. The navigation drawers
also keep focus reachable and avoid temporary horizontal overflow when
resizing across desktop breakpoints.

### Changed — Search visibility and Agent mode checks

- Search rechecks access before paging or recording results and retries once
  if classifications disagree. A second failure returns a fixed error.
- If a selected graph mode disappears, Agent offers **Use Hybrid** or
  **Cancel**. Both preserve your question. Press **Ask** separately to submit.
- UI responses include security headers on invalid hosts and unexpected
  server errors. Unknown request fields no longer echo the supplied key.
  Invalid UTF-8 and NUL in editable fields are rejected before changes.

### Changed — Note details and concurrent edits

Edit a note’s title, tags and content type under **Edit** → **Note details**.
Vault tags replace the list. Ingested tags are additions. Review concurrent
changes before saving. A change between code and prose can rebuild chunks
and embeddings even when the text is unchanged. Warnings about invalid
sensitivity omit the raw value and file path.

HTTP clients that change these fields must send `metadata_hash` from the
authorized GET alongside `body_hash`. Text-only updates keep their existing
precondition. See the [UI and API guide](docs/cli-reference.md#brain-ui).

### Fixed — Recovery for managed vault mirrors

Edits to ingested documents now check the managed file before publication.
A changed or missing file blocks ordinary writes. If the database committed
and the file still needs verification, Notes offers a guarded retry where
permitted. Confidentiality upgrades take priority over a conflicting file.
Stop publishing until the file and links have been reconciled.

This change needs migration 033 and coordinated versions of all writers.
Review the [upgrade and recovery steps](docs/cli-reference.md#managed-mirror-recovery)
before installing. The legacy tag flag `--regenerate-file` cannot recover a
missing mirror that may have moved. Orphan cleanup now checks pending
operations and revalidates the file under a lock before removal. A stale
copy needs a distinct matching current mirror.

### Fixed — Changes to an open note

Notes checks for changes when you return to the window or the Notes tab.
Unsaved text stays in the editor through conflicts and access changes.
Save preserves edits made while the request was in progress. Vault saves
check the file again before replacement, including whitespace-only edits.

### Fixed — Access to saved job results

Ingest receipts, Recent jobs and Agent answers recheck source access
before showing saved details or opening a document. Follow-up questions
verify their earlier answers before reuse. If a source becomes unavailable,
the browser removes the affected details and leaves unrelated results usable.

### Changed — Graph link choices and coverage

Large drawings offer **Try List**. The button opens the same filtered
graph as a table and puts keyboard focus on its caption. The note rail
tries direct neighbours first when fitting up to 24 names around the root.

Search for a visible graph title, press Enter and then `f` to explore its
Local graph. Use **Expand neighbours** or `e` to bring in another note’s
links without moving existing notes or changing your Notes selection.
List also offers both actions. **Reset Local** restores the rooted view.

Global and Plain now offer **Links**. Strong shows written links, shared email
threads and same-day participant links. Backbone, the default, adds each note’s
top three shared-participant links. All requests every eligible link. The graph
still has size limits. A message above the graph or list reports cuts. The legend
counts links hidden by the choice separately from links filtered out.

In Global and Plain, use **When** to filter the current graph by date.
Undated notes stay eligible. Resting lines around hubs are dimmer, and
focusing a hub brings its connections forward.

In Global and Plain, turn on **Extra links on focus** under Links to keep
only written links visible at rest. Point to a node, focus it or select it to
show its other connections. The switch keeps the current link scope and
counts. Dense drawings use thinner lines to make active connections stand out.

Plain keeps its monochrome look and now supports search, Tier and Source.
Under Tags, Small shows tags on 2–20 matching notes. All includes singletons
and folds tags on more than 20 notes into counted hubs. Choose **Focus tag**
to see those connections and restrict List to the tag’s notes. Escape clears
focus. Tier and Source wrap below the main controls on tablets and desktops.

The global graph API now groups related notes using links the reader can
access. Each group lists up to two representative notes and counts links
to other groups in the requested view. Global starts in Overview when groups
are available. Plain offers the same grouped view. Expand groups from the
drawing or List, jump to a search match or choose All notes to see the
individual layout.

Overview keeps group names readable at fit and reveals individual titles
as you zoom into expanded groups. Its legend and notices leave the canvas
clear. Plain only shows a tag key when there are visible tag nodes. Fit
also brings large All notes layouts inside narrow screens.

When the drawing omits notes or links, Workbench checks the full graph you
can access with the current filters. It shows exact counts and the selected
note’s five strongest partners. Evidence, Suspicious and Missing without a
selection list up to 40 ranked links. Open either note even if it falls outside
the drawing. If the check fails, retry from the inspector.

### Fixed — Latest recorded calls in Agent and `brain ask`

- In Hybrid mode, asking when the last call with a named participant took
  place now compares eligible Krisp transcript dates. A verified answer
  links to its source. If a name is ambiguous or dates cannot establish
  which call came last, the answer explains the uncertainty.
- Agent distinguishes completed work from a supported answer. A direct
  transcript lookup runs without the chat model and leaves any earlier
  model outage warning visible.

### Fixed — `brain ui`: the Ingest and Agent tabs' layout, wording and states (U2-22, U2-25, U2-30)

- On a wide screen the Ingest tab is centred and at most 80rem wide, and Recent jobs sits directly
  under Jobs instead of far below it. The Agent tab is centred at its reading width.
- An Agent failure shows a command as code and never a raw error code or a stray backtick. When
  the local model is not running, a notice above the form says so and gives the start command,
  and it stays until a question succeeds. The form stays usable, so you can retry at once.
- The Ingest tab's inbox says plainly what to do when no inbox folder is set up: add a manual drop
  folder to `drop-folders.toml` in your brain home, as `docs/guides/drop-folders.md` explains.
  Ingest is disabled in inbox mode until you pick a file, and a hint beside it says why.
- Job times show hours and minutes only (`6:41 PM`), with the day in front for any day but today
  (`Dec 23, 6:41 PM`).
- On a phone, a tablet or any touch screen, the tabs' text fields and switch labels are at least
  44px tall.
- A disabled primary button (Ingest, Ask, Create, Move, Save, Apply) no longer looks almost
  enabled: it drops the accent colour for a sunk ground, a muted label and a dashed edge.
- When the Agent answered from keyword matches only, because the local embedding model was not
  running or meaning-based retrieval is off, the answer says so in plain words. The ask result
  now carries `fallback` and `fallback_code`, as `/api/search` does, and no longer sends the
  CLI's `fallback_reason`, `fallback_transient` and `fallback_note`, which named exception
  classes.

### Added — `brain ui`: a home page, folder and tag links, card lists, and a clearer note header (U2-07, U2-11, U2-26, U2-28)

- The app opens on the vault's `index.md` when there is one, without adding a Back step. With no
  home note it says how to make one. Clicking the logo returns to the same home page.
- Browser Back and Forward now show the destination note even from Graph, Ingest or Agent.
  Cancelling a draft discard keeps the current tab and the unsaved edit.
- Links in a note can point at a folder (`[Projects](projects/)`, `[[projects/]]`), at a tag
  (`[Retro](tags/retro)`) or at the tag index (`[Tags](tags/)`). They open that folder, set that
  tag filter or open the tag picker inside the app. A relative link to a note path
  (`[plan](notes/plan.md)`) opens that note, and names the path in a message when no note is
  there. Folder links have their own colour and folder icon. The renderer never checks whether a
  folder exists, so a link cannot reveal a confidential or draft note.
- The home note's top-level bullet lists show as cards: an emoji, a title and a short
  description, in one, two or three columns by the note's width. A note opts in with
  `cssclasses: cards` in its frontmatter. A card with a link opens it from anywhere on the card.
- The note header shows the folder as a breadcrumb on one line (long paths fold to `…`), one
  meta line (`Note · Vault · Mar 9`, the source only when it differs from the tier), and the tags
  as chips that set the tag filter. "Published" is now a **Draft** switch that says what a draft
  hides. **Move** opens a dialog with a filterable folder list and a new-folder field, in place
  of the browser's prompt.
- Edit keeps your place: the caret goes to the heading you were reading, and Preview returns to
  it. The save state shows only while editing. A failed Copy path shows a message instead of
  widening the button row.
- Headings h4 to h6 have their own sizes: h4 is body size in bold, h5 and h6 are small muted
  capitals.

### Changed — `brain ui`: the list column, its filters and its states (U2-08, U2-09, U2-14, U2-16, U2-18, U2-24, U2-31)

- The filters sit in one row of equal-height controls: Source, Type, Tag and a Date button. The
  Date button opens a calendar with presets (Past week, Past month, Past 3 months, Past year, Any
  time), From and To fields you can type into, and Clear and Apply; it works from the keyboard.
  The active filters show as chips under the row, each removable, with "Clear filters".
- The Tag picker lists tags by how often they are used, with the count beside each, and folds
  the tags used once behind "Show N tags used once". While a search is showing it lists only the
  tags in those results. A hint at its foot names `brain tags suggest-merges` for similar tags.
- With no search, the list shows Recent (the newest daily brief pinned at the top, with "All
  briefs") and the 15 most-used tags with counts, plus "All tags…". Rows carry an icon for their
  kind and no file extension. A tag or a folder opens a view with a heading, the note count and a
  full-size back button; a folder view lists notes newest first and marks drafts.
- Loading shows placeholder rows; no results names the search and, when filters are set, shows
  them with "Clear filters"; an error gives the reason and a Retry button. The result count reads
  "9 notes", and the keyword-only notice is plain words.
- Search results no longer carry phase timings or internal error names, and snippets arrive as
  plain text (a withheld snippet stays empty).
- A folder link in a note opens the folder view even while a search is showing: the search is
  cleared first. The empty second line under the result count is gone.
- Opening a note moves keyboard focus to its title (marked with an accent underline), so a
  keyboard or screen-reader user lands on the note. Focus is left alone when the page opens a
  note on load or from a link to it, when you are typing, and when you moved focus elsewhere
  while the note loaded. With the vault tree shown as a column, Enter on a note keeps focus in
  the tree and the note's title is announced instead. The announcement is cleared once that note
  is no longer open, and a quick second open only announces the note that was opened last.
  Only a click, Enter or Space on the tree itself counts as opening from the tree: a palette pick
  made while the tree has focus moves focus to the note's title like any other open.

### Changed — `brain ui`: the side panel's Graph view card (U2-02 §2.8)

- The **Graph view** card at the top of the note's side panel is drawn the same way as the Graph tab,
  in place of the old ring of circles. It fills the panel's width, and the graph itself is 16rem tall. At rest it names
  every note linked to or from the open note, unless two names would overlap.
- **Search graph…** above the graph lights matching notes; Enter moves to the first match.
- Four buttons open the Graph tab: **Local graph** and **Workbench** around this note, **Global graph
  (plain)** and **Global graph**.
- **Depth 1 · 2 · 3** under the graph shows notes one, two or three links away. Your choice is kept.
- A plain mouse wheel scrolls the side panel; hold ⌘ or Ctrl to zoom the graph.
- At depth 2 and 3 only the busiest notes past the first ring are named, and derived links fade as more
  are drawn, so a busy note's card stays readable.
- The card says when a note has no links, when the vault has none yet (and which command builds them),
  and "+N more not shown" when a note has more neighbours than it can draw. A draft or a confidential
  note says why it has no graph, and nothing is asked of the server for it.

### Added — `brain ui`: the Graph tab's Workbench mode (U2-02 §2.7)

- A **Workbench** mode joins the Graph tab, between Local and Plain. It brings back v0.3.0's graph
  workbench: a column of lenses on the left, the graph in the middle and an inspector on the right.
  Below 900 px wide the three stack, and the inspector scrolls inside a fixed height.
- The inspector starts on the note you have open. Pointing at a note, moving to it with the
  keyboard or tapping it shows that note instead; clicking still opens it. It shows the note's tier
  and source, how many written links point in and out, how many derived relations it has, and its
  issues: no backlinks, no outgoing links, or a relation that rests only on a shared participant.
- **Strong relations** lists up to five partners, written links first and then derived relations
  by strength (v0.3.0 listed the first eight in no order). Each one is a button that shows that note.
- Six lenses light part of the graph and fade the rest: Overview, Incoming, Outgoing, Missing,
  Suspicious and Evidence. A derived relation now counts once, not as incoming or outgoing.
- On a large graph the Workbench draws the same way Global does. A note's circle is at most 48 px
  across (it was 120), and at rest only a handful of the busiest notes are labelled, cut at 20 characters. Derived links fade
  as more of them are drawn. A lens still shows what it is about: its note and the notes it lights
  are named in full, and the links it lights are drawn at full strength. The selected note's name is
  bold and in the accent colour, and no other name is drawn across its ring.
- The Evidence and Suspicious lenses, and Missing with nothing selected, light derived links across
  the whole graph. They now draw only the 40 strongest of those as bolder dashed lines, the
  selected note's own links first, and draw the rest faintly. The line under the lenses counts the faint
  ones ("+N more lit"). The selected note's name also keeps 8 px of space around it, so a lit
  note's name no longer sits right under it.
- Pointing at a very busy note (more than 48 neighbours) in Global, Plain or the Workbench names only
  its best-connected neighbours, with space between them, instead of piling every neighbour's
  name into one block. Pointing at a smaller note is unchanged.

### Added — `brain ui`: a Graph tab with Global, Local and Plain modes (U2-02)

- A **Graph** tab between Notes and Ingest brings back the full-pane graph v0.3.0 had. It has
  three modes. **Global** shows every published note. **Local** shows the notes around the open
  note, one to three links away. **Plain** is the stock view, with tag nodes and visited notes
  greyed. ⌘G / Ctrl+G opens Local around the open note and toggles back; Escape clears the search
  or the focus first, then returns to the previous tab.
- The graph is drawn on a canvas, laid out by the vendored d3-force with v0.3.0's force values,
  and settles before it is first drawn, so nothing drifts at rest. You can drag a node to pin it,
  zoom with the wheel, pinch, buttons or keys (0.25× to 4×), use Fit to frame everything, and
  click a node to open it in the Notes tab (behind the unsaved-draft guard).
- Hub titles are shown in full, other titles are shortened and fade with zoom, and labels that
  would overlap are skipped. In Global, other titles rest at a readable strength (Plain keeps
  v0.3.0's faint labels), and a title that would sit on another note's circle moves above its
  own. In Local mode every direct neighbour is labelled.
- A legend names each colour and says solid lines are written links and dashed lines are derived
  links. Hovering a node lists its derived relations with their real weights, for example
  "3 shared participants · 0.40".
- The toolbar has search over titles and tags (Enter jumps to the best match), tier and source
  chips, "Show unconnected", colour by tier or by source, zoom, Fit, Reload, and a List view: a
  table of the visible notes that works with the keyboard and screen readers. Arrow keys and
  `]` / `[` move between nodes, and Enter opens the focused one.
- New routes: `GET /api/graph` (the whole published graph, capped at 3,000 notes and 15,000
  links, most connected first) and `GET /api/notes/{id}/graph?depth=1..3`. Drafts are never in
  either graph, and a draft note gets "Drafts are not in the graph until published." Confidential
  notes follow the titles setting: hidden by default, counted nowhere, and a derived link to one
  carries no evidence unless bodies are served. A derived link's evidence is reduced to a count
  and a day gap; participant names and thread ids never leave the server.
- Global and Plain stay readable on a large brain (GS-00). Shared-participant links form dense
  clumps, so by default each note keeps only its three strongest. An "All links" switch says how
  many weaker links are hidden and shows them all
  (`?derived=all`; anything other than `backbone` or `all` is 400 `invalid_derived`). Only the
  largest hubs are labelled at rest: 6 to 16 of them, depending on the canvas size. Their labels
  are shortened to 20 characters and fade with zoom. Lines grow fainter as there are more of
  them, and Global's biggest circles are 24 px. Plain hides tag nodes until you pick Small or All
  under Tags, and hides unconnected notes until you turn on "Show unconnected".
- The graph's labels and controls are tidier (GS-00b). The hidden-link count moved from the canvas
  onto the switch, now "All links · N hidden". Hub labels usually keep up to 28 graphemes, cut in
  the middle. When different titles would look alike, their labels can grow to show the word that
  distinguishes them. Identical titles can still share a label. Other labels fade in as you
  zoom instead of all appearing at once, and unrelated hub labels dim while you hover a note. The
  Filters badge counts "All links" and a changed Tags choice. The hover tooltip lists 8 relations,
  then "+N more". On phones that count stays in view, and the legend shows how many links are hidden.
  At ≥1280 px, Global, Local and Workbench keep the tools on the first toolbar row and put Tier and
  Source on a second row just below it. Depth comes first in Local. Plain has larger hub labels.
  Its Tier and Source controls now follow the other modes. Filters fold only at ≤780 px.
  Hub labels are measured at the weight they are drawn at, so they no longer overlap or run off a
  phone's edge.

### Changed — `brain ui`: the page layout and the note's side panel (U2-06, U2-12, U2-19, U2-21, U2-22, U2-27)

- The Notes tab has a column layout that uses the whole window: the vault, the list, the note
  and a new side panel at 1600 px and wider; the list, the note and the side panel from 1280 px;
  the list and the note from 781 px; and one view at a time on a phone. Nothing scrolls sideways
  at any width.
- The note's graph, table of contents, related notes and "Linked from" moved out from under the
  note into the side panel on its right, in that order, each a card with the same heading style.
  The table of contents is headed "Table of contents".
- A top-bar button and ⌘\ (Ctrl+\) hide and show the side panel; the note widens into the freed
  space, and the choice is remembered. Below 1280 px the button opens the panel as a drawer.
  With no note open there is no side-panel column and the button is disabled. ⌘B now hides and
  shows the vault at every width, also remembered at wide widths. Both shortcuts act only on the
  Notes tab and never while a dialog is open.
  Off the Notes tab the two buttons are hidden but keep their place, so the tabs do not shift
  sideways when you switch tabs. The disabled side-panel button no longer announces itself as
  "pressed", and if it had focus when it became disabled, focus moves to the search box.
- The vault and the side panel open as drawers on smaller windows: closed drawers cannot be
  tabbed into, Escape or a click outside closes one and returns focus to its button, choosing a
  note closes it, and on a phone a drawer takes the full width.
- On a phone the app opens on the list; the back button names where you came from ("Results",
  "Recent", or "Back") and returns focus to that row; the top bar takes two rows below 480 px so
  no tab label is cut, and grows rather than covering the page if a status line needs a third.
  Buttons, tabs, fields and tree rows are 44 px tall on touch-sized windows and with a touch
  screen, and at least 24 px with a mouse.
- A single line break inside a paragraph now shows as a line break, so lines such as
  "Role: … / Team: …" no longer run together. The email thread's "only my replies" filter sits in
  the note's header.
- The New note dialog keeps Create disabled until the title has a non-space character, says "A
  title is required", and Enter no longer closes it without creating the note.
- The screenshot script for design review (`scripts/ui_screens.py`) refuses ports 8765 and 8766
  and captures only from a `brain ui` whose `/api/health` reports `"demo": true` (the `brain
  demo` sandbox).

### Fixed — `BRAIN_GWS_DISABLED` reads the same in `brain` and `bin/gws-reauth`

- The two readers of the switch disagreed on whitespace. `brain` stripped Unicode whitespace and
  treated a whitespace-only value as unset (allowed), while `bin/gws-reauth`'s stripping depended
  on the locale, so a value such as a lone no-break space allowed `gws` in one and blocked it in
  the other. Both now follow one rule and fail closed: unset or exactly empty allows `gws`; a
  whitespace-only value, any non-ASCII character, or any control character other than ASCII
  whitespace at the ends disables `gws`; only ASCII whitespace at the ends is ignored. See
  `docs/configuration.md`.

### Fixed — weekly review pages sync into the brain

- `brain review weekly` wrote `reviews/<week>.md` with no `title` in its frontmatter, so vault
  sync and the watcher rejected every weekly review page ("missing or empty 'title' in
  frontmatter") and none was searchable. The page now carries `title: Weekly review · <week>`,
  the same text as its heading. A page written before this fix still lacks the title. Add the
  `title:` line by hand to keep the page as it is; running `brain review weekly --week <week>`
  again also fixes it, but rebuilds the whole page from the current data.
- Now that the page is a document, it never reports itself, the same way a brief page does
  (BF-01, BF-02): it is not a recent capture in `brain brief` (terminal, `--wiki`, delivery, MCP
  `brain_brief`), a watch hit (check, seed, peek and `brain watch hits`; a hit recorded earlier
  is marked notified without being listed), a "New this week" mention, or either end of a
  possible-duplicate pair. In `brain review weekly` it is neither activity, a new capture, nor a
  graph theme's document or weight, so re-running a week does not list its own page. A
  daily brief still counts as weekly activity. It stays out of new captures, graph theme
  documents and theme weights (BF-03). The signal for a weekly review is the path
  `reviews/<YYYY>-W<ww>.md` at the vault root; a note elsewhere with the same name is unaffected.
- The other vault-page writers (the daily brief page, People pages and their index, the daily
  notes index, new notes, and the export mirror) already wrote a title; they are unchanged.

### Fixed — a Krisp ingest into a test or demo database no longer reads your Google Calendar and Contacts (GWS-T1)

- After it ingests, `brain ingest-stdin --source krisp` refreshes the Calendar and Contacts
  directory through `gws`. It now skips that refresh when the database is a scratch one: its name
  ends in `_test`, is a per-worktree test suite database (`second_brain_test_<suffix>`) or is the
  `brain demo` database, and it is not on a production port or named `second_brain`. Production
  behaviour is unchanged. The explicit commands (`ingest-gmail`, `ingest-calendar`,
  `vault directory refresh`, `vault relink-derived`) are unchanged.
- New `BRAIN_GWS_DISABLED=1`: no `gws` process is started at all, for reads, for brief
  delivery or by `bin/gws-reauth`. Each command reports the refusal the way it already reports a
  missing `gws`. A value that is not a boolean also disables `gws`. See `docs/configuration.md`.
- The test suite can no longer reach the installed `gws`: it runs with the switch on and a
  recording stand-in `gws` first on `PATH`. Before, an unfaked `vault relink-derived` in two tests
  read the real Calendar and Contacts.

### Fixed — an ambiguous `person` names no confidential-only candidate over HTTP

- When a `person` filter matches more than one person, the error lists up to five candidate
  names. MCP `brain_watch_add` read them from the whole people directory, so over
  `brain mcp serve --allow-writes` without `--include-confidential` a short probe could name
  someone only confidential notes mention. It now validates `person` the way `brain_search`,
  `brain_recall` and `brain_timeline` already resolve it in that mode: a person no
  non-confidential document names is unknown. The watch then saves the matched person's name
  as the people directory records it, rather than the text typed, so the daily brief and
  `brain_watch_check` find the same person instead of skipping a watch whose partial name also
  fits someone else. (The directory's own spelling, not the capitalised one: capitalising a word
  that starts with the dotless `ı` gives `I`, which no longer matches.) The terminal
  and stdio MCP are unchanged and save the name as typed; the people directory is the owner's
  own.
- MCP `brain_watch_check` resolves a watch's `person` the same way in that mode, so whether it
  reports a watch as skipped no longer depends on someone only confidential notes mention.
- `brain ui` search answers an ambiguous person with a fixed 400 message that names no one.
  Its filters carry no person today, so this is a guard for a future one.

### Fixed — the daily brief no longer reports itself, and is only made for fresh news (BF-01)

- A brief page written to the vault is synced back in as a document, so the next morning's brief
  listed yesterday's brief as its only recent capture, suggested reviewing it, and was published
  every day with nothing new in it. A brief page (any document at
  `daily/<YYYY>/<YYYY-MM-DD>-brief.md` in the vault) now never counts toward a brief:
  - It is not a capture in `brain brief` (terminal, `--json`, `--wiki`, delivery) or MCP
    `brain_brief`, so its title never reaches the model.
  - It is never recorded as a watch hit, lexical or semantic: `brain watch add` does not seed it,
    and `brain watch check`, peek and the check the 07:00 brief runs do not report it. A hit
    recorded on a brief page before this release is no longer listed by `brain watch hits`, the
    brief or MCP `brain_brief`; the next `--wiki` brief marks it notified without listing it. A
    lexical check's "N more matched" count can still include a brief page beyond the 50-result
    cap.
  - It is not a mention for *New this week*, so a draft's title on a page cannot surface a name.
  - It is never one end of a possible-duplicate pair (BF-02). Consecutive pages share most of
    their text, so `brain dedup scan` used to pair them and inflate *Possible duplicates (N)*.
    A scan no longer pairs one. A pair recorded with one before this release, whatever its
    label, is not listed by `brain dedup list`, MCP `brain_dedup_list` or the Ingest tab, and is
    not counted by the brief. It is not purged; an open one is dropped, like any open pair that
    no longer verifies, when either end is next re-signed.
  - It is not listed under "New captures" in `brain review weekly` (terminal, `--json`, `--wiki`
    and MCP `brain_review_weekly`), nor counted as one. On the graph path it is never a theme's
    document or a title given to the theme synthesis, and its links alone never make a theme
    (BF-03).
  - A brief page moved or renamed elsewhere in the vault is treated as an ordinary note.
- Owner ruling: a brief is made only for fresh news, meaning a recent capture or a watch hit. For
  the `--wiki` page and the delivered message, the hits are the ones the owner has not yet been
  sent, including one held over from an earlier run without `--wiki` or from a failed delivery. The
  terminal `brain brief` and MCP `brain_brief` list every hit first seen in the window, sent or not.
  Open todos, pins, new entities, watch notes (such as a skipped watch) and the possible-duplicates
  count are standing state: they are still shown whenever a brief is made, but on their own they
  write no page, send nothing and ask the model nothing. The terminal `brain brief` still prints
  them, and MCP `brain_brief` still returns them.
- Nothing is deleted. Brief pages already in the vault stay there and stay searchable.

### Fixed — `brain ui`: the vault tree reads cleanly and shows what is open (U2-10)

- Every tree row is one line. A long title ends in an ellipsis instead of wrapping onto ragged
  extra lines, and hovering a cut-off row shows its full title. Titles read like the rest of the
  app: no leftover `?size=…` query and no `.pdf`-style extension. Folders whose name starts with
  `_` show without it (`_ingested` reads "ingested"); nothing else about a folder's name changes.
- The tree never scrolls sideways, and the selected row's highlight and focus ring are no longer
  cut off at the tree's edge.
- Opening a note inside a closed folder opens the folders above it, scrolls the note into view
  (clear of the tree's header) and makes it the tree's keyboard stop; you can still close that
  folder again. Following a folder link opens and shows that folder in the tree.
- In the tree, Space now does what Enter does: it opens the focused note, or opens or closes the
  focused folder. On a wide screen, where the tree is its own column, the keyboard stays in the
  tree, so you can step through notes with the arrow keys and Space.
- The folder view's heading, the note's folder breadcrumb and the note's title now name things the
  way the tree does: a folder link to `_ingested/gmail` is headed "ingested / gmail", and a note
  titled `Kickoff.docx` reads "Kickoff". Links and stored titles keep their real names.

### Fixed — `brain ui`: the logo and favicon, and the note fills the window (U2-01, U2-34)

- The top bar shows the logo (a light and a dark version, one per theme) and the "Second Brain"
  wordmark, and links home. The link asks before discarding an unsaved edit, like Back does, and
  does nothing while a question is open or "Replace on disk" is still saving. The page title is
  "Second Brain", the page carries icon links, and `/favicon.ico` no longer 404s.
- The note body, header, summary, withheld notice, metadata and thread filter fill the note
  column at every window width, with no 48ch cap. Wide tables and code still scroll inside their
  own box, with table cells wrapping only between words. Pre-existing: a long URL or path ran
  past the note's edge and the note scrolled sideways; it now wraps.
- Pre-existing: a note that finished loading after you had moved on (to another note, or home)
  could still appear, under an address that did not name it. A late answer is now ignored.

### Fixed — `brain ui`: one icon set, designed controls, readable dates and contrast (U2-04, U2-17, U2-20, U2-23, U2-29, U2-32, U2-35)

- Every glyph used as interface chrome (menu, theme, search, pager arrows, tree chevrons, draft
  dots, note-bar actions, external-link arrows) and both source-emoji tables are replaced by one
  vendored Lucide icon set, drawn as inline SVG. Emoji inside your own notes are untouched.
- Dates in the Notes list and the tag and recent lists read as days ("Mar 9" or "Mar 9, 2025")
  instead of raw ISO timestamps with time and offset. Row tooltips no longer show internal ids;
  a row shows its full title as a tooltip only when the title is cut off.
- The theme button shows the theme it switches to and says so, and follows the system theme when
  you have not chosen one. Control borders and draft, saved and error text meet contrast
  minimums in both themes.
- Buttons, tabs and the search box have designed hover, focus and pressed states. With "reduce
  motion" set in the system, no transition runs.
- The Source, Type, Tag, Ingest type and Agent mode menus are designed pickers with full keyboard
  support. The Source, Type and Tag pickers always have a filter field, however short the list:
  typing narrows it, Enter chooses the first match, and a query that matches nothing says so.
  Settings checkboxes are switches; radio choices are drawn as segmented controls or cards;
  task-list boxes in notes are styled. Controls in a read-only form look disabled.
- A normal reload now shows a new version of the interface: the page, styles and scripts are
  revalidated on every load (`Cache-Control: no-cache`), and an unchanged file costs a 304.
  Before, a browser could keep showing the old page until a hard refresh.

### Changed — Local Notes search and confidential ingest receipts

- On the default writable local server, Notes search includes confidential titles
  and snippets. A lock and **Confidential** mark them. **Hide confidential results**
  removes them from the search and its facet counts. The browser remembers the
  choice for that origin. On eligible servers both switch positions keep
  the query out of search telemetry, including when the switch reruns it.
- A successful local ingest can offer **Open document** on its receipt even
  when the title is withheld. Hiding confidential results removes this action
  on withheld receipts. Recent jobs still hides the title and link.
- These exceptions require a literal loopback IP bind and exclude demo and
  read-only servers. Set `BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=false` explicitly
  to opt out. Ordinary listings, network defaults and direct links are unchanged.

### Fixed — `brain ui`: a vault note's source, and an unknown tag

- `GET /api/notes/{id}` reports `source_kind: "vault"` for an authored vault note, which has no
  source, instead of `null`; the inspector showed "—". An ingested note keeps its own source kind.
  `vault`, not `manual`, because `manual` is a real source kind that these notes do not have.
- `GET /api/tags/{tag}` answers 404 `tag_not_found` when no note the server would list carries
  the tag, as an unknown note or job does, instead of 200 with an empty list. A tag carried only
  by drafts, or only by confidential documents while their titles are hidden, answers the same
  way. The tag view shows "No notes carry this tag." for it rather than an error.

### Changed — an empty daily brief writes no page

- `brain brief --wiki`, and so the 07:00 `com.brain.brief` job, writes no
  `<vault>/daily/<YYYY>/<date>-brief.md` page when the brief is empty. Because no page is written,
  no document appears for it in `brain ui`. Empty means: no recent captures and no watch hits
  (standing state such as todos and pins never counts alone, nor does an earlier brief page; see
  *Fixed — the daily brief no longer reports itself, and is only made for fresh news*). These are
  counted as the page counts them, with confidential documents excluded, so a brief whose only
  content is confidential writes no page either. The command prints the line
  `No page written for <date>: nothing to publish (confidential documents excluded).` and exits
  0. `--json` keeps its shape.
- The decision is made before any model call. An empty brief asks the model for no next steps,
  so invented suggestions can never fill an empty page, and it sends nothing through
  `BRAIN_BRIEF_DELIVERY`. MCP `brain_brief` also skips the model for an empty payload.
- A page whose only content is draft documents is still written, but nothing is delivered, so no
  contentless message goes out at 07:00.
- Existing pages are left alone. A page already written for the same date is not overwritten by
  an empty re-run. **Empty pages written by earlier versions stay in the vault**, and brain never
  deletes vault files, so remove them by hand if you want them gone.

### Fixed — `brain ui` job history and a visible cancelling state (UI-03, UI-04)

- `GET /api/jobs` lists every job the server keeps, newest first, including Agent tab questions.
  Before, a question was never listed, so right after one finished the list was empty. Each
  entry now also carries `title`, `document_id` and `title_withheld`, through the same
  confidential-titles lens as a job detail request without the local receipt option.
  A question is listed anonymously. Its `id`,
  `title` and `document_id` are null, so its answer is still readable only by the id its
  submitter holds. Nothing new is kept: the list is bounded by the existing retention (finished
  ingest jobs for an hour, at most 50; questions for 10 minutes).
- The Ingest tab has a **Recent jobs** list under the job panel, drawn from that history: at most
  20 rows with the kind, state, finish time, title (or "title withheld") and *Open in Notes*. It
  is read when the tab is shown and when one of the tab's jobs finishes; it does not poll. The
  Agent tab no longer counts a listed question as an ingest job it is waiting for.
- A cancelled running job's `state` reads `cancelling` (with `cancel_requested: true`) until it
  stops at its next checkpoint, instead of `running`; `POST /api/jobs/{id}/cancel` answers 202
  with `state: "cancelling"`. It is not a final state: the job still ends `cancelled`, or
  `succeeded` with a `cancel_too_late` event. A client that matches `state == "running"` should
  treat `cancelling` the same way. Both tabs show *Cancelling…* from the state and never put a
  cancelling job back to running on a late poll.

### Added — the `brain ui` Agent tab runs every `brain ask` mode (UI-05)

- The Agent tab has a **Search mode** picker: *Hybrid* (the default), *Auto*, *Fuse* and *Local*,
  the same four modes as `brain ask --mode`. It appears only when the server can run the graph
  modes: the database has Apache AGE and the server serves confidential bodies, since the graph is
  built from every note. A follow-up keeps the mode of the answer it follows.
- `POST /api/ask` takes an optional `mode` (default `hybrid`). An unknown mode is 400
  `invalid_mode` (it was `unknown_field`), and a graph mode on a server that withholds
  confidential bodies is 400 `mode_unavailable`. A graph-mode job on a database that has lost AGE
  fails with `graph_unavailable`, and one whose graph retrieval fails with `graph_failed` ("graph
  retrieval failed", as the CLI and MCP say).
- `GET /api/ask/config`'s `modes` now lists what the server can run now, not the vocabulary, and
  a new `graph_modes_reason` says why the graph modes are missing (`confidential_withheld`,
  `ask_unavailable` when the server cannot ask at all, or `age_unavailable`), or is `null`. A
  server that cannot ask does not query the database to answer it.
- `brain ask`, MCP `brain_ask` and the Agent tab open their connection through one shared seam,
  `brain.ask_connection`. The CLI's and MCP's behaviour and messages are unchanged.

### Fixed — `brain uninstall --remove-vault` deletes the configured vault, and only once you type its path (F16, F41)

- `--remove-vault` always deleted `~/brain-vault`, whatever `BRAIN_VAULT_PATH` said, so a vault
  kept elsewhere survived and whatever sat at `~/brain-vault` was deleted instead. The vault is
  now resolved the way `brain setup` and `brain-install-launchd` resolve it: `BRAIN_VAULT_PATH`
  from the environment, then from `$BRAIN_HOME/.env`, then `~/brain-vault`. It is resolved before
  anything is removed, because uninstall deletes `$BRAIN_HOME/.env` along the way.
- The summary prints the vault's absolute path and where it came from (`BRAIN_VAULT_PATH env`,
  `$BRAIN_HOME/.env` or `default ~/brain-vault`). The vault is deleted only after you type that
  path exactly. `--yes` skips only the `Proceed?` prompt, not this one. With no input (a script,
  `</dev/null`), the prompt reads end-of-file and the uninstall stops with nothing removed. **A
  script that ran `brain uninstall --yes --remove-vault` now stops there.** It has to supply the
  exact path on stdin.
- `--remove-vault` refuses, before anything is removed, a vault path that is a symlink or is not
  a directory. It also refuses your home directory, `$BRAIN_HOME`, or a parent of either; the
  database directory (`$BRAIN_HOME/data/postgres`), anything inside it, or a parent of it; and
  anything at or inside a runtime entry that uninstall removes first (such as
  `$BRAIN_HOME/.shims`). Each check compares directories by identity, not by spelling, and
  checks each guarded path and its parents both as written and with symlinks resolved. So a case
  variant of your home directory, or the real parent of a symlinked `$BRAIN_HOME`, is refused
  too. A vault path that cannot be resolved (a symlink loop) is refused as well, and a plain
  `brain uninstall` shows it as configured instead of failing. A vault that does not exist is
  reported (`vault not found at <path>, nothing to remove`) and skipped without a prompt.
- `brain uninstall` printed `[ok] docker compose down` even when the command failed. It now
  prints `[ok]` only on exit 0, and otherwise a `[warn]` with the exit code and the end of
  compose's error output.

### Fixed — `brain ui`: the confidentiality banner, note timestamps, `--help`, and a missing token (UI-02, UI-06, UI-09, UI-10)

- The startup banner states both confidentiality settings. The bodies line now says *the Agent
  tab answers from them* on a writable loopback server, the one server where that tab runs, and a
  second line explains the listing and search rules. Serving confidential
  bodies on a loopback bind is unchanged.
- A note's `created` and `updated` frontmatter fields use one format: UTC, to the second, with an
  explicit offset (`2026-11-17T05:04:44+00:00`). Before, creating a note wrote naive local time and
  every later write (a move, a rename, a tag or sensitivity change) wrote UTC with microseconds, so
  a note created and then moved held one of each. Existing notes are not rewritten: a note keeps
  its `created`, and only a field a write already touches takes the new format. The ingested
  mirrors' timestamps are unchanged.
- `brain ui --help` reads `Usage: brain ui [OPTIONS]`. It suggested `COMMAND [ARGS]...`, but
  `brain ui` has no subcommands.
- A page opened without the access token, or with one the server refuses, says so: a notice over
  the app tells you to open the full URL `brain ui` printed (it ends in `#t=…`), or, for a refused
  token, that a restarted server mints a new one unless `--token` was given. It never shows the
  token. Before, every panel showed a generic error. The whole app is blocked behind it. If a
  note had an unsaved edit, whether in the editor or switched to Preview, the notice shows a
  copy of it in a read-only box, so you can copy it out before reopening the right link.
- Pre-existing, found in review: the **New note** dialog kept its last answer, so after one note
  was created, a later close of the dialog without choosing Create (as when the access-token
  notice closes it) created another. A dismissed dialog now creates nothing.
- Pre-existing, found in review: opening another note from Preview discarded an unsaved draft
  without asking. The "Discard your unsaved changes?" prompt only checked drafts while the editor
  was open, but switching to Preview (Cmd+E) keeps the draft. It now asks in both modes.

### Fixed — `brain ui`: Back and Forward ask before discarding an unsaved edit (UI-13)

- Pre-existing, found in review: the browser's Back or Forward button threw away an unsaved edit
  without asking, whether the note was in the editor or switched to Preview. It now raises the
  same "Discard your unsaved changes?" prompt as opening another note. **Discard changes** goes
  where the browser went. **Cancel** keeps the note and the edit on screen and puts that note's
  link back in the address bar; any Forward history past it is dropped. A Back or Forward that
  keeps the same note open (only a filter changed) keeps the edit and does not ask. A search typed
  just before Back no longer rewrites the page Back went to.
- While a question is open ("Discard your unsaved changes?", "Replace on disk", "Delete note"),
  Back and Forward only put the address back; the question stays as it was and still works, and a
  second question is never merged into it. Pre-existing: a Back during "Replace on disk" or "Delete
  note" could turn **Discard changes** into a write or a delete.
- "Replace on disk" saves the text as it was when you clicked it, to the note you clicked it on.
  Until its save answers, Back and Forward only put the address back, and opening another note or
  Delete is refused with the notice "Replace on disk is still in progress". Pre-existing: a reply that came back late could ask over another question, or
  save the open note's text over a different one. A failed save keeps your edit, and text typed
  after the click stays in the editor, unsaved.

### Changed — internal: one class per error name, and steadier browser tests and CI

No command's output, message or exit code changes.

- `GraphModeUnavailable` is one class, `brain.errors.GraphModeUnavailable`; `brain.ask_connection`
  raises it and re-exports it (PR #151). `ImageTooLargeError` is one class, defined in
  `brain.ingest.image` as both an `OcrError` and an `ImageError`; `brain.ingest.pdf_image_scan` and
  `brain.ingest.pdf` import it from there, so every earlier `isinstance` check still holds
  (PR #152). A test now fails when two exception classes under `src/brain` share a name.
- The browser tests serve `brain ui`'s static files from one shared test server with a listen
  backlog of 128 (PR #153). The standard library's backlog of 5 (Python 3.11) reset some of the
  module requests a page boot makes when the machine was busy, so the page never booted and the
  test failed for a reason unrelated to what it checked.
- `brain ingest-calendar` measures its "at most 14 days ahead" limit from one function,
  `calendar_today()`, which the tests pin (PR #154). A test run that crossed midnight UTC could
  fail before; the limits themselves are unchanged. CI's browser job may now run for 35 minutes
  instead of 20: its system-package install cannot be cached and has at times taken 11 to 13 minutes.

### Fixed — the reranker's launchd job no longer refuses long passages (RM-14c)

- The `com.brain.reranker` template now starts `llama-server` with `--batch-size 2048
  --ubatch-size 2048`. With llama.cpp's default 512-token physical batch, a token-dense passage
  (ids, versions, symbols) made `llama-server` answer HTTP 500, and that search stayed in hybrid
  order. An installed job picks up the new template at upgrade step 5: `brain-up` re-renders it.
- RM-14c measured the reranker on the owner's corpus: quality rises sharply (nDCG@5 and MRR about
  +0.36), but the added p95 latency is about 2.6–2.8 s against a 1.0 s limit, so it stays off by
  default (`BRAIN_RERANKER=none`). See `docs/plans/2026-11-12-reranker-measurement.md`.

### Fixed — the ingest commands refuse bad input in one line, not a traceback (QA F1, F2, F3, F4, F7, F10, F12)

- An embedding failure during `brain ingest` or `brain ingest-stdin` is now one line naming the
  error class, with exit 1, and nothing is stored. `brain ingest-dir` stops at the first file whose
  embedding times out or cannot reach Ollama. It says where it stopped and exits 1; a re-run skips
  the files already ingested. With `--sync`, a stopped run prunes nothing. Any other embedding error
  fails only that file, and the walk goes on.
- When Postgres is down, every ingest command except `brain ingest-code` (which already printed one
  line) prints `cannot reach the database (<error class>). Is Postgres running? Try: brain doctor`
  and exits 1, instead of a psycopg traceback. The line names no host, port, user, database or
  any other part of `DATABASE_URL`; `brain doctor` shows the target.
- `brain ingest-stdin --metadata` must be a JSON object that Postgres can store: no `NaN`,
  infinite or out-of-range numbers, no NUL characters, and no lone surrogates (text that is not
  UTF-8). A `duration_min` that does not fit the integer column is skipped with a warning,
  from the CLI and the MCP tool alike. `--date` must parse as ISO 8601 or
  RFC 2822 and stay in range in UTC. Either mistake is a usage error (exit 2), caught before stdin
  is read. A bad `--date` used to be stored with only a warning, and an out-of-range one crashed.
- Tags given to `brain ingest`, `ingest-dir`, `ingest-stdin`, `ingest-gmail` and the MCP
  `brain_ingest_stdin` tool are normalized (lowercase, hyphenated, deduplicated), like every other
  tag write. `brain backfill normalize-tags` fixes rows stored before this release.
- `brain ingest` on a file type it does not read prints one line: the types it does read, and a
  pointer to `brain ingest-code` for source code. It exits 2. A malformed PDF or DOCX, including a
  zip that is not a Word document, is one `cannot read` line with the error class, exit 1.
  `brain ingest-dir` reports a file it cannot ingest by error class too, never the error text, and
  so does `brain ingest-gmail` for a thread that fails on the database or on its content.
- `brain reembed --batch-size` and `--limit` must be at least 1 (exit 2). `--batch-size 0` used to
  do nothing, and `--limit -1` reported "would embed -1".

### Added — document-level embeddings as a re-scoring search stage, off by default (RM-20)

- Migration 031 adds `document_embeddings`: one vector per document, from its title and summary
  (or its title and the head of its content). `brain docembed backfill [--stale] [--limit N]`
  writes them; under a hosted embedder confidential documents are skipped, and each batch is
  re-checked just before it is sent. After an embedder or model switch, a plain run says how many
  vectors another embedder wrote and points at `--stale`. `brain init`,
  `brain restore` and the demo size the new column for the active embedder, as they do
  `chunks.embedding`, checking every column before resizing any.
- A new search stage, `doc_leg`, re-scores the rows a search already returned by each document's
  cosine to the query, fused with the search's own rank. It adds no results and leaves a document
  without a vector in its place. It ships **off** (`BRAIN_DOC_LEG=false`, `BRAIN_DOC_LEG_WEIGHT=1.0`)
  and is skipped after a text-only search instead of embedding the query again. While off, every
  surface and `brain eval`'s `config_signature` are unchanged. Measuring it on the owner's corpus
  is a recorded step after RM-14c.
- Known limitation: `brain ui`'s Agent tab wraps the embedder, and a wrapped embedder never
  matches the identity the backfill wrote, so there the leg reports `no_document_vectors` and
  leaves the order alone. It fails safe; the fix is backlog BL-49.

### Fixed — CLI boundaries: limits, `graph --out`, `todo --source`, setup and capture-import errors (F13, F17, F28, F29, F34)

- Every `-n`/`--limit` option now has a minimum. A value below it exits 2 with a usage
  error from Typer. Before:
  - `graphrag communities list -n -1` and `review list -n -1` sent a negative SQL `LIMIT`
    and printed a traceback.
  - `resurface -n 0`, `review scan --limit 0` and `timeline -n 0` already refused the value
    (in the command body or the library). They now refuse it through Typer.
  - Most other options accepted the value silently.
  Where 0 is documented it keeps its meaning: `graphrag entities -n 0` and
  `graphrag entity -n 0` show all, `elicit list -n 0` uses `BRAIN_ELICIT_QUEUE_LIMIT`, and
  `backfill scan-secrets --limit 0` means no limit. Every other option needs at least 1.
- **Two behaviour changes:**
  - `brain todo -n 0` exits 2. Before, it printed one item.
  - `brain graphrag entities -n -1` exits 2. Before, any negative value meant "all".
    `-n 0` still means all.
- `brain graph --out` into a directory that does not exist exits 2 and names the directory,
  before it queries the graph. So does `--out` pointing at a directory. Before, the query
  ran first and then a `FileNotFoundError` traceback was printed. The directory is not
  created for you.
- `brain todo --source` is checked against the known source kinds and exits 2 on an
  unknown one. Before, `--source bogus` printed "(no action items)" and exited 0.
- `brain setup`: a failed `docker compose up -d` exits 1 with the last lines of compose's
  stderr and a hint (is Docker running, is the port free, the command to re-run by hand).
  Before, it raised a `CalledProcessError` traceback. Because stderr is captured, the
  `up -d` progress lines no longer stream; setup prints a "Starting Postgres" line instead.
- `brain capture import`, and `brain ingest-folder` over a capture folder, stop before
  moving any file when the vault has no `_templates/note.md`. They say to run
  `brain vault init`. Before, every file failed with only `(VaultNoteSyncError)`.
  The shared "template not found" error now ends with the same hint, which changes what
  `brain capture` prints on an unscaffolded vault. `brain note new` already checked for
  the template itself, and its output is unchanged. Capture
  titles are unchanged: they come from the share's first words, as `brain capture` titles
  a note.

### Added — engagement-aware ranking stage, off by default (RM-22b)

- A new search stage, `engagement`, ranks a little higher the documents you open and rate
  useful, and a little lower the ones you rate irrelevant. It multiplies each row's reciprocal
  rank by `1 + α·log1p(decayed opens) + β·(useful − irrelevant)`, clamped to 0.8–1.25, and
  re-sorts. Opens halve in weight every 30 days; ratings do not decay. It runs last, after the
  reranker, adds no results, and never changes a result's `score`.
- Two kinds of read never count: one from the current search's own session, and one `brain ask`
  logged for a citation (its session names no search), so the stage cannot feed itself.
- It ships **off** (`BRAIN_ENGAGEMENT_ALPHA=0`, `BRAIN_ENGAGEMENT_BETA=0`; either above zero turns
  it on). While off, every surface and `brain eval`'s `config_signature` are unchanged. Turning it
  on waits for `brain usage --engagement` to report its gate met, for an eval on and off on the
  pipeline RM-14c left (the reranker off), and for `scripts/engagement_explain.sql` (read-only) to
  time its statement at p95 ≤ 20 ms on your data.
- Migration 032 indexes `search_queries.session_id`, which the stage looks up for each read. Without
  it, a synthetic 1,000,000-interaction table took 11.7 s per search at p95.

### Fixed — `brain restore` names the server it restored, keeps `--json` clean, and tidies up (F22, F23, F24, F27)

- After a database restore, the "drop it when satisfied" line named the production container
  (`docker exec second-brain-postgres …`) whatever server the restore ran against, so pasting it
  could reach the wrong server. It now names the container `pg_restore` actually ran in, or, when
  the host's `pg_restore` was used, prints `psql -h <host> -p <port> -U <user>` for `DATABASE_URL`
  with no `docker exec`. Only host, port and user are read from the DSN, so a password is never
  printed, and every value is shell-quoted.
- `restore --json` printed its confirmation prompts on stdout, so the output was not JSON. In
  `--json` mode prompts and warnings now go to stderr, and stdout carries nothing but JSON. The
  typed phrase still cannot be skipped by any flag, so a non-empty restore reads it from stdin as
  before. A declined or interrupted (Ctrl-C) run prints `{"restored": false, "aborted": true}`
  and exits 1. A run that ends in any other error exits non-zero with stdout empty.
- `restore --vault-only` listed the database under "WILL BE OVERWRITTEN". The preview now follows
  the scope, as `--db-only` already did for the vault. **Gate change:** `--vault-only` asks for the
  typed phrase only when the vault is non-empty. It no longer asks because the database is
  non-empty, since the vault-only path never touches the database. A non-empty vault still needs
  the phrase, and `--yes` still cannot supply it.
- A declined, refused or failed restore left the unpacked archive in
  `$BRAIN_HOME/run/restore-<timestamp>/`: a plaintext copy of the dump and vault. It is now
  removed however the command ends, including a refused hostile archive. The removal touches only a
  `restore-<timestamp>` directory directly under `$BRAIN_HOME/run`, never a symlink.

### Fixed — prod safety: `brain demo` cannot be pointed at the production database

- `brain demo --database-url` could seed and query the production `second_brain` database. Its
  guard refused ports 55432 and 5433 only for five literal local host spellings, and read the URL
  with `urlparse`. These all got through: `127.1:55432`, `[::ffff:127.0.0.1]:55432`,
  `localhost.:55432`, a percent-encoded `second%5Fbrain`, the key=value form
  `host=localhost port=55432 dbname=second_brain`, and `?port=55432&dbname=second_brain`.
- The guard now parses the DSN the way libpq does. It refuses a prod port on any host, including
  every entry of a multi-host port list. A port or database the DSN leaves out is taken from
  `PGPORT` / `PGDATABASE` and then libpq's defaults (5432, the user name).
- It also refuses database `second_brain`, a DSN it cannot parse, and a `service=` / `PGSERVICE`
  that would supply the port or database from `pg_service.conf`, where the guard cannot see them.
  A service is allowed when the DSN names every port and the dbname itself, because explicit
  values override the service file. Each refusal happens before any connection is attempted.
- Test safety: the test suite's own guard (`tests/conftest.py`) also refused prod ports only for
  literal local host spellings, and it read `TEST_DATABASE_URL` with `urlparse`, so a key=value
  DSN on 55432 passed. It now refuses a prod port on any host, and parses `TEST_DATABASE_URL`
  with `conninfo_to_dict` (with the `PGPORT` fallback) before anything connects.
  `tests/test_restore_real_pg_tools.py` runs its admin DSN through the same guard.

### Added — `brain tags summarize`, a cited synthesis of one tag (RM-55)

- `brain tags summarize TAG [--limit 20] [--json]` reads the tag's most recent non-draft documents,
  sends their stored summaries (titles where there is none) to the local chat model, and prints a
  short synthesis with `[N]` citations and the documents it cites. The input is capped at 120 tokens
  a document and 3,000 in all; a citation of a document the model was not given is removed.
- The MCP twin, `brain_tags_summarize`, leaves confidential documents out of what it sends the
  model unless `include_confidential`. It is read-only and served by `brain mcp serve` (52 tools, 29
  of them read-only). There the chat gets only what is left of `--call-timeout` after the fetch,
  split across its two attempts, and the tool refuses without calling it once an attempt would get
  less than a second.
- Escape sequences and control characters are removed from the reply and from titles. Ollama down,
  a context overflow and a cut-off reply each give their own fixed sentence (exit 1;
  `INTERNAL_ERROR` over MCP).
- `brain ask`'s `[N]` citation rule moved to `brain.citations`, so both commands share it. A citation
  number is now at most 6 ASCII digits: a longer or non-ASCII-digit marker is removed as dangling
  (a 5,000-digit one no longer raises).

### Fixed — an installed `brain` keeps `brain owner` and `brain eval` files in `$BRAIN_HOME` (F25)

- `brain owner set`, `add` and `remove` wrote `BRAIN_OWNER_PARTICIPANTS` to a `.env` beside the
  installed package (`<venv>/lib/python3.X/.env` for a `pip` or `uv tool` install) instead of your
  config. Outside a source checkout they now write `$BRAIN_HOME/.env` (default `~/.brain/.env`),
  the file `brain setup` creates. When that file is a symlink, its target is updated and the link
  is kept; a dangling link is refused with exit 1 and nothing is written. A source checkout still
  writes the repo `.env`.
- `brain eval`'s default golden corpus, answer corpus and baselines directory pointed at
  `tests/eval/` beside the installed package, so `--record-baseline` wrote into the virtualenv.
  Outside a source checkout they are now `$BRAIN_HOME/eval/golden_corpus.yaml`,
  `$BRAIN_HOME/eval/answer_corpus.yaml` and `$BRAIN_HOME/eval/baselines/`. A source checkout still
  uses `tests/eval/`, so the eval gate (`ci.json`, `golden_corpus.yaml`) is unchanged.
- Upgrading: if you ran `brain owner set`, `add` or `remove` on an installed `brain`, look for
  `<venv>/lib/python3.X/.env`, the directory above `site-packages`. It is still read, and it
  outranks `$BRAIN_HOME/.env`, so `brain owner show` keeps reporting it. Move its
  `BRAIN_OWNER_PARTICIPANTS` line into `$BRAIN_HOME/.env`, then delete it. Until you do,
  each write by `brain owner set`, `add` or `remove` prints a one-line warning on stderr naming
  both files (never the value); a no-op that writes nothing stays quiet. Do it before a
  reinstall: `uv tool install --force` recreates the tool's environment and deletes that file,
  settings and all.

### Added — opt-in query rewriting, `--rewrite` (RM-54)

- `brain search --rewrite` and `brain explain --rewrite` also search up to two paraphrases from the
  chat model for that one run, and fuse the rankings (original 1.0, paraphrases 0.5). Off by default;
  MCP and `brain ui` have no way to ask for it. `brain explain` names the query that found each result.
- Every filter applies to every query. A chat failure means the original search, one line on stderr,
  and exit 0. Paraphrases are cleaned as untrusted output, capped in count and length, and never
  logged or stored; `search_queries` and `brain gaps` keep the original query only.
- The query goes to `OLLAMA_HOST`. With `BRAIN_EMBEDDER=voyage`, Voyage embeds the paraphrases; with
  `BRAIN_RERANKER=voyage`, passages they find can go to Voyage, confidential rows excepted.
  The new fixed-ceiling chat call is declared in `capped_call_budgets()`. No new setting.

### Fixed — `--help` no longer runs the daemon scripts; a bad reranker setting is one line (F18, F19, F20, F37)

- `brain-up`, `brain-down`, `brain-status` and `brain-uninstall-launchd` ignored their arguments,
  so `--help` ran them: `brain-down --help` booted out the watcher and swept its processes, and
  `brain-uninstall-launchd --help` deleted every brain LaunchAgent. `-h`/`--help` now prints the
  usage and exits 0 before the command installs a shim or calls `launchctl`, `pkill` or anything
  else. Any other argument is a usage error (exit 2), where it used to be silently ignored.
- The scripts behind them do the same when run by hand: `$BRAIN_HOME/.shims/brain-{up,down,status}`
  and launchd's `_brain-{watcher,brief,dropfolders}-fg` (and `bin/_brain-watcher-fg` in a checkout).
- `bin/gws-reauth --help` prints its usage. It used to delete `~/.config/gws/token_cache.json`
  first. Arguments for `gws auth login` now go after `--`. Any other argument exits 2 and deletes
  nothing.
- `brain-install-launchd --with-reranker` with no model file, a relative `BRAIN_RERANK_GGUF` or an
  unusable `BRAIN_RERANK_URL` prints one line that names the variable (never its value) and exits
  1, where it printed a `RerankerConfigError` traceback. Nothing is installed when a reranker input
  is unusable. A failed `launchctl bootstrap` stops the install at that agent, and its error is one
  line too (launchctl's own message, joined).

### Fixed — `brain ingest-gmail` cannot hang on, or hold, an unbounded `gws` answer (BL-39)

- Every `messages list` / `messages get` call now runs through the shared `gws` runner with a 60 s
  timeout and a 48 MiB stdout cap read in chunks. It gets no stdin, its stderr is discarded, and its
  whole process group is killed at the timeout, past the cap or on Ctrl-C. A thread whose read
  fails that way fails alone, and the run continues.
- Three timeouts in a row stop the run with exit 1, after the counts so far, and the same rule
  stops `--dry-run`, which lists a timed-out thread as `(timed out)`. A failed message list is one
  line and exit 1, where it was a traceback.
- A SIGTERM or SIGHUP (a closed terminal) during the command now kills a hung `gws` with it.
  `gws` runs in its own session, so before this the signal left it running with no timer.
- A failure names the call and the reason (`timed out after 60s`, `stdout over … bytes`, `exit N`),
  never `gws`'s stderr or the query, which held the sender address.
- The runner moved from `brain.vault.derived_links.gws` to the neutral leaf `brain.gws`, which the
  old path re-exports. A timeout is now its subclass `GwsTimeoutError` of `DirectoryRefreshError`,
  so a Calendar or Contacts refresh WARNING names it `GwsTimeoutError[timed out after …]`. Its
  message no longer ends in the command's arguments (the `--params` JSON), for every caller.

### Fixed — vault mirror filenames no longer contain the source path (F15)

- `brain ingest-code`, `brain ingest-folder` and `brain ingest-github` named a document's
  mirror after the first 8 characters of its external id. For a file path or an
  `owner/repo#N` id those characters contain `/`, so the "filename" became stray nested
  directories: `_ingested/code/2026-11-14-/srv/rep-sample-repo-src-widget-py.md`.
- That part of the filename is now the first 8 hex digits of the id's SHA-256 whenever
  the old part held a character that is not safe in a filename, or started with a dot.
  Ids that were already safe (UUIDs, Slack timestamps, URL hashes) keep exactly the part
  they had.
- A `metadata.date` holding a path separator now falls back to the ingest date instead of
  nesting the file.
- **Existing mirrors keep their paths.** No file is moved, renamed, rewritten or deleted
  by this change:
  - a document that already has a stored `vault_path` keeps it, and so do the wikilinks
    that point at it;
  - a document whose old-style file is already on disk keeps using that file.

  The new name applies only to a document mirrored for the first time.
- **The stray directories that earlier runs created are NOT cleaned up.** An opt-in
  cleanup command is a later ticket.

### Added — `brain examples`, finding a command by example (RM-53)

- `brain examples [TOPIC]` prints curated, synthetic invocations by task: `search`, `ingest`, `graph`,
  `brief-review` and `maintenance`. With no topic it prints all of them. It needs no config or database.
- A test walks the real command tree, so an example naming a missing command or flag fails, and every
  example must be safe to paste: a preview flag or a `# Writes:` comment on anything that writes.
- `scripts/check_wheel_static.py` now also requires `brain/resources/` in the built wheel.

### Added — `brain search --pick`, choosing a result in `fzf` (RM-52)

- `--pick` opens the results in `fzf` 0.29 or newer with a cleaned `brain show` preview, prints the chosen
  document's id on stdout, and records a `clicked` interaction under a session id it also puts on
  the search's `search_queries` row. It works inside `$(...)`. Plain `brain search` is unchanged.
- It refuses before doing any work when stderr is not a terminal or there is no `/dev/tty`, because
  `fzf` can hang there rather than fail. Stdout is only trusted when it matches an offered id.
- Titles and the preview lose escape sequences, control characters and bidi overrides before `fzf`
  sees them. `fzf` passes iTerm2, tmux-wrapped, sixel, kitty and OSC 8 sequences straight to the
  terminal, so an ingested email could otherwise drive it, with no keystroke, as soon as its row is
  highlighted. Plain `brain show` on a terminal still prints documents raw.
- Every `FZF_*` variable is cleared for the child and `SHELL` is `/bin/sh`, so your `fzf` theme does
  not apply here.
- An aborted pick counts as `no_click` in `brain gaps`; plain CLI searches still never do.
- `brain doctor` gains an `fzf` row, a WARN at worst. CI installs `fzf` and runs a real pty test.

### Added — a real text face on the reading surfaces of `brain ui` (RM-50)

- Notes now render in Newsreader (SIL OFL 1.1), served from the package, in a roman and an italic
  of 111 KB together. It also applies wherever `--font-read` was already used: the note title and
  body, the Agent tab's heading, question box, questions and answers, the Ingest heading, and
  Discovery titles. The instrument chrome keeps its system stacks.
- The Content-Security-Policy gains `font-src 'self'` and nothing else. No external origin: fonts,
  licence and provenance live in `ui/static/fonts/`.
- `.woff2` is served as `font/woff2` on every host. Python 3.11 and 3.12 only know the type through
  a host MIME database.
- New `scripts/check_wheel_static.py`, in CI's `lint` job and `bin/brain-ci`: it builds a real wheel
  from a clean copy and fails if any file under `ui/static` is missing from it.

### Added — a read replica on a second machine, and the `replica` doctor row (RM-47)

- `brain restore` now writes `$BRAIN_HOME/state/restored-from.json` after a successful restore:
  the backup's `created_at`, the archive's file name (never its path) and the restore time. The
  file is written atomically, mode 0600, without following symlinks. A failure to write it is
  reported (`restored-from marker NOT recorded`) and never fails a restore that completed.
- `brain doctor` gains a `replica` row that names the backup the machine holds and warns that
  writes there are lost at the next restore. It is absent when the file is. A file that cannot be
  read is a WARN that never echoes its contents and never crashes `brain doctor`. That covers a
  symlink, an oversized file, deep nesting, an out-of-range time and an unknown schema.
- `state/` is gitignored: in a dev checkout `$BRAIN_HOME` is the repository root.
- New guide, [docs/guides/second-machine.md](docs/guides/second-machine.md): one brain reached
  from elsewhere (`brain mcp serve`, `brain ui --lan`), or a one-way read replica refreshed by
  `brain backup` plus `brain restore`. Two-way sync is not supported (RM-47.D1).

### Fixed — `brain restore` of an AGE-enabled brain (found by RM-47's end-to-end run)

- **Restoring an AGE-enabled brain failed at `pg_restore`, and now works.** The dump excludes the
  `ag_catalog` schema but keeps the `age` extension entry. That entry replays as `CREATE EXTENSION
  IF NOT EXISTS age WITH SCHEMA ag_catalog`, which fails on a fresh staging database with `schema
  "ag_catalog" does not exist`.
  - The restore now creates `age` in the staging database first, so the dump's statement is a
    no-op. It does this only when the archive itself carries the `age` extension, which it reads
    from the dump's table of contents (`pg_restore -l`). So an archive without AGE, restored onto
    an AGE-capable server, does not newly need a superuser.
  - Nothing was ever damaged: the failure came before any swap, and the staging database was
    dropped.
  - The restore tests had faked `pg_restore`, which is why they missed it. A new test runs a real
    `pg_dump`→`pg_restore` round trip, both with and without AGE.
- **Existing archives are restorable as they are; no re-backup is needed.** The fix is on the
  restore side only, and `brain backup` is unchanged. It was verified with an archive taken by the
  previous code: the old restore failed on it and the new one restored it.
- **The AGE graph mirror is still not in the archive (by design, F3 §5.2).** The relational graph
  tables restore exactly. Run `brain graphrag build --force` after a restore to rebuild the mirror,
  as `brain restore` prints. Until then `brain doctor` reports graph drift.
- The restore summary's "WILL BE OVERWRITTEN" line now names the database being replaced. It
  used to name the database the archive was taken from, which differs on a read replica.

### Added — MCP over HTTP: `brain mcp serve` and `brain mcp token` (RM-46, PR #118)

- `brain mcp serve` serves the MCP tools over streamable HTTP, for another device on a
  private network. Off until run. Loopback by default (`127.0.0.1:8787`). A non-loopback
  bind needs `--allow-remote` **and** a bearer token, and the host is judged by the address
  it resolves to, once, with `brain ui`'s bind code. The bound sockets are handed to uvicorn.
- **Read-only by default.** The 23 write tools are removed from the server unless
  `--allow-writes`. The read list is an allowlist, so a new tool is withheld until it is
  classified. `brain_gaps` counts as a write tool, because `push=true` writes to the
  elicitation queue.
- **Confidential documents refused by default.** A `tools/call` asking for
  `include_confidential` gets a JSON-RPC error unless the server was started with
  `--include-confidential`. The gate parses strictly: UTF-8, no duplicate keys, no `NaN`,
  no batches, bounded nesting, no content encoding. It replays the bytes unchanged.
- Bearer token in `<brain_home>/mcp_token` (0600, `O_EXCL | O_NOFOLLOW`, atomic rotation),
  read refusing symlinks, FIFOs, other owners and oversized or malformed files. It is
  compared as bytes in constant time, and every auth failure gets the same 401.
  `BRAIN_MCP_TOKEN` and `BRAIN_MCP_TOKEN_PATH` live in the new settings leaf
  `brain/settings/mcp_http.py`. `brain mcp token [--rotate] [--show] [--json] [--path]`
  manages the token.
- `Host` is checked on every path (DNS rebinding), and the SDK gets an explicit
  `TransportSecuritySettings` with no allowed browser origin (403). Limits: a 1 MiB body
  cap (`--max-body-bytes`), an 8 MiB result cap (502), a per-call deadline
  (`--call-timeout`, default 300 s, 504), and at most 16 concurrent requests. Sessions are
  stateless, responses are JSON, and uvicorn runs with no proxy headers, no server header
  and no access log. The request log names a route label, never a path, header, body or
  token. `/healthz` is open; `/readyz` needs the token and carries no corpus statistics.
- HTTP tool calls each open their own database connection, because they run concurrently
  on worker threads. stdio keeps its single persistent connection.
- `brain-mcp` now exits 2 when given arguments, instead of silently starting stdio.
- The `mcp_server` state builder moves to the new leaf `brain/mcp_state.py`
  (`mcp_server._State` stays as an alias); `start_state` is the one startup path.
  `mcp_server.py` shrinks.
- Security round (sec-118), at the PR head after review:
  - only the exact endpoint, `/healthz` and `/readyz` paths are served (404 otherwise), so
    `/mcp%0A`, which starlette's `^/mcp$` route also matches, cannot get past the
    confidential gate; the gate and the result/deadline guard now cover every POST;
  - a connection with no request in flight is closed after 10 s whatever bytes arrive
    (slowloris);
  - work is capped in the app (16 calls, 16 worker threads, orphaned workers counted; 503
    beyond), and every per-call connection carries `statement_timeout` = the call deadline;
  - unexpected tool failures answer `tool <name> failed (<Class>)`, on mcp 2.0 as on 2.3;
  - without `--include-confidential`, a confidential document answers every by-prefix
    lookup as an unknown prefix;
  - `brain_link_proposal` takes `include_confidential` and no longer resolves a
    confidential destination by default, on stdio too (F6).
- Review round (rev-118):
  - `brain mcp token --rotate` says a running server must be restarted, and
    `brain mcp token` says when `BRAIN_MCP_TOKEN` overrides the file;
  - `--no-auth` is refused with `--allow-remote` or `--allowed-host`;
  - a wildcard bind's refusal names `--allowed-host` or the private address;
  - `brain-mcp` checks its arguments before loading config;
  - `--log-level` defaults to `BRAIN_MCP_LOG_LEVEL`;
  - a `brain-maintenance` skill reference (`reference/mcp-http.md`) carries the serve
    and token recipe;
  - global graph search (stdio too) never returns a community with a confidential
    member, as `brain_graphrag_communities` already withheld it;
  - `brain mcp serve` exits 2 if uvicorn lacks the internals its idle deadline uses.
- Security re-check (sec-118b):
  - over HTTP a `person` argument resolves public people only, and `person_keys` (email
    addresses) are dropped from results;
  - `brain_timeline` names only public entities over HTTP;
  - a 504 no longer leaks SDK tasks (the call finishes, discarded, and stays counted);
  - the endpoint answers POST only (405 otherwise);
  - every refusal sends `Connection: close`;
  - the statement-timeout URL rewrite keeps `+` literally.
- Security re-check (sec-118c):
  - over HTTP, `brain_ask` refuses `max_iterations` above `BRAIN_ASK_MAX_ITERATIONS` and
    `limit` above `BRAIN_ASK_DOCS_PER_ITER`, and stops at its next step once
    `--call-timeout` has passed; graph tools refuse `depth` above `BRAIN_GRAPH_DEPTH`;
  - a tool result holding a NamedTuple no longer fails the HTTP result filter.
- Round 5 (sec-118d): without `--include-confidential`, `brain mcp serve` withholds every
  `brain_graphrag_*` tool (they answer "Unknown tool"; read-only serves 22 of 51), and
  `brain_ask` answers in `hybrid` mode only. The entity graph is built from every document,
  confidential ones included, so per-output filtering did not converge. With the flag the
  graph is served as before. `brain_timeline` and `brain_explain` stay served.
- Round 6 (sec-118e):
  - the weekly review's graph themes (CLI, MCP and the emitted page; stdio too) skip a
    community any of whose members a confidential document mentions, as
    `brain_graphrag_communities` and global search already did;
  - over HTTP without `--include-confidential`, `brain_review_weekly` is withheld with the
    graph family, and a test fails on any tool that reads graph tables without a
    recorded keep-or-withhold judgement.
- Round 7 (sec-118f, rev-118 round 6):
  - a gated lens names an entity only if a non-confidential record names it, not merely
    mentions it: the brief's new entities, the review findings and conflict scan (stdio's
    default lens too), and the timeline over HTTP. A curated alias could otherwise carry a
    name found only in confidential mail. The findings gate fails closed: a contradiction
    is served only when its entity, found by key or by id, still exists and passes;
  - `brain_gaps` is withheld too over HTTP without `--include-confidential` (it clusters
    search terms typed under every lens), so `--allow-writes` serves 37 of 51 there;
  - the graph-reach test reads code only (never prose), module SQL constants, every
    `graph_*` table the migrations create, `ag_catalog` and `cypher(`.
- New `http` extra (`pip install 'secondbrain-py[http]'`) pins `mcp>=2.0,<3.0`. The base pin
  still admits 1.x for stdio, and `brain mcp serve` on 1.x exits 2 naming the extra. Guide:
  `docs/guides/mcp-http-transport.md`.

### Added — receipts: Gmail PDF and image attachments (RM-45, PR #117)

- `brain ingest-gmail --with-attachments` appends the text of each thread's PDF, PNG and JPEG
  attachments to the thread document as `## Attachment: <name>` sections, so a receipt is
  found by its contents. Source `gmail` and content type `email_thread`, unchanged; no new
  document per attachment. The flag needs `--label` or `--query` (exit 2 otherwise).
- Caps: 10 MiB per attachment (skipped unfetched past it), 50 per run, 50 pages per PDF,
  50,000 characters per attachment and 200,000 per thread, a 15-minute run deadline, and a
  60 s timeout and stdout cap on each `gws ... attachments get` call. The MIME walk is
  iterative and depth- and width-capped; base64url is checked before and after decoding;
  magic bytes decide the type; files are written to a private directory under fixed names
  (`O_EXCL | O_NOFOLLOW`, mode 0600); encrypted PDFs are skipped. Extraction goes through the
  extractor registry, so RM-32's PDF and RM-33's image bounds apply.
- Every thread such a run writes is `confidential`; a stored `normal` one is escalated and its
  mirror re-fenced. Luhn-valid card numbers standing as their own word become
  `[REDACTED:card-number]`; attachment text is HTML-escaped and its markdown neutralized, so
  it cannot pose as thread structure or pull in links, images or wikilinks. Filenames appear
  only in the section heading, never in metadata or terminal output.
- An unchanged thread is skipped on a re-run without downloading anything; a run without the
  flag skips a thread that holds attachment text instead of dropping it.
- `ingest-gmail` now prints the hosted-embedder egress notice. New:
  `brain/ingest/gmail_attachments.py`, `brain/ingest/attachment_text.py`,
  `brain/cli_gmail_attachments.py`; `ingest/gmail.py` exposes `rendered_messages`.
- Security round (sec-117): each attachment is parsed in a child process
  (`brain/ingest/attachment_worker.py`, `attachment_isolation.py`) under a CPU limit, a memory
  bound (`RLIMIT_AS` where enforced, an RSS watchdog everywhere), a wall-clock timeout and its own
  process group, with stdin `/dev/null` and stderr discarded; any limit hit, and any exception
  from a hostile file (including a full disk on the temp write), is a final `unreadable`, so one
  PDF can no longer stop the run. Re-runs carry every final outcome and its stored section
  (`attachment_carry.py`, hash-checked), so a thread over the 50-per-run cap makes progress and
  later threads are reached; `truncated` is final; a stored section is never dropped. Card
  redaction normalizes first (soft hyphens, zero-width and no-break spaces) and finds a card
  printed before an expiry or more digits. U+2028/U+2029 become newlines before escaping.
  SIGTERM/SIGHUP remove the private directory. At most 100 attachments per thread are recorded.
  `capped_process.run_capped` gains an opt-in `resource_limits`; `real_gws_runner`'s capped read
  (calendar too) now kills its process group, gives `gws` no stdin and keeps no stderr; the PDF
  extractor also wraps pdfplumber's `PdfminerException`.
- Review round 2 (rev-117, sec-117): card redaction uses strict layouts only (an unseparated
  13–19-digit run; 4-digit groups joined by one consistent separator, with at most one wrap;
  Amex 4-6-5, Diners 4-6-4; always Luhn), so itemized amounts and phone numbers are kept, and
  Unicode digits and dash/slash separators are handled. The parse child returns text past the
  cap so redaction happens before the cut, and parses PDFs under pypdf limits lowered to 16 MiB
  (scoped) with a per-page-reference content budget. BL-41 records the parent-side memory poll.

### Added — social bookmarks from your own data archive (RM-44, PR #116)

- `brain ingest-bookmarks --format x-archive <archive-dir>` stores the posts you liked or
  bookmarked on X, from the platform's data-archive export (unzipped). Source `social` (one kind
  for any platform), content type `social_post`, one document per post keyed `x-<post id>`.
  Default sensitivity `normal`. `--since` (the post's written date, decoded from its snowflake
  id), `--max` (2000), `--sensitivity`, `--tag`, `--dry-run`, `--allow-secrets`.
- Only `data/like.js`, `data/bookmark.js` (if present) and their numbered parts are opened, by
  fixed name, through directory descriptors with `O_NOFOLLOW`; each must be one plain file.
  The `window.YTD… =` prefix is matched and the payload is parsed as JSON one element at a
  time, never executed. Size, total, part and entry caps; an unknown shape refuses the run. A
  `.zip` is refused (unzip it first). No network code.
- The stored post URL is built from the id and the handle; the handle is taken from the
  entry's link only after `web_url.normalize_url` and an exact `/<handle>/status/<id>` match,
  so no query string or planted link is stored. Re-runs union `collections` in metadata only.
- `social_post` joins the concept-skip policy (version `v5`); posts are never summarized.
- The escalate-only `--sensitivity` rule for stored documents moved from `cli_ingest_web.py`
  into `brain/cli_sensitivity_rerun.py`, shared by both commands; `ingest-web` behaves as
  before. New: `brain/ingest/social_archive.py`, `brain/ingest/social_posts.py`,
  `brain/cli_ingest_bookmarks.py`, `brain/cli_sensitivity_rerun.py`.
- Security round (sec-116): the title is built from the text after `redact_secrets`, before it
  is cut, so a secret at the start of a post is stored nowhere under `redact`. Each entry is cut
  to its three string fields as it is parsed, and a file with too many JSON objects and arrays
  is refused before parsing, so memory follows the kept text. Ids must be canonical (no leading
  zero); a file that grows while it is read is refused; files are opened `O_NOCTTY`. The title
  gap for every other source is backlog BL-38.

### Added — browser history and bookmarks, allowlist only (RM-41, PR #114)

- `brain ingest-web --browser chrome|safari --since YYYY-MM-DD` stores pages you bookmarked, or
  visited at least `--min-visits` (3) times, on the hosts listed in
  `$BRAIN_HOME/web-allowlist.txt`. With no allowlist, an empty one or a malformed line, the
  command reads nothing and exits 2. Source `web`, content type `web_page`, one document per
  normalized URL, keyed by the URL's SHA-256 (the URL is `metadata.url`). The query string,
  fragment, userinfo and default port are dropped before anything is stored. Default
  sensitivity `normal`.
- The browser's database is copied with its write-ahead log into a private temporary folder and
  the copy is opened `mode=ro`. `immutable=1` was measured to hide every visit still in the WAL,
  so it is not used. The live profile is never opened by SQLite. Safari without Full Disk Access
  exits 1 with one line.
- Re-runs patch only the per-browser metadata (`chrome_visits`, `safari_last_visit`, …): no
  re-chunk, no embed. `--refresh` rebuilds a stored page.
- `--fetch` (opt-in) downloads new pages' text. It allows https only and an allowlisted host at
  every redirect, and every resolved address must be public. The connection goes to the checked
  address, with the name in `Host` and TLS SNI. It stops after 10 s or 1 MiB, and sends no
  cookies, no proxy settings and no `.netrc`.
- Security round (sec-114): the fetch refuses compressed responses and counts raw bytes. The
  deadline is wall-clock over every hop. `public_only` is an explicit deny list that decodes
  the IPv4 inside v4-mapped and NAT64 addresses and refuses 6to4 and Teredo outright. There
  is no connection reuse across hosts, and only text codecs are honoured. Local-use NAT64 is
  refused. After three fetches stuck on servers that never answer, `--fetch` turns itself off for
  the run. Virtual tables are refused like views.
  `;` path parameters are dropped. Allowlist entries must be ASCII names (no addresses in any
  form, no localhost). The store copy reads only regular files and is byte-counted; views and
  long queries are refused. Bookmarks are walked once per node with a node cap. SIGHUP and
  SIGTERM remove the copy, and stale copies are swept. An explicit `--sensitivity confidential`
  raises stored pages.
- `web_page` joins the concept-skip policy (version `v4`). New: `brain/ingest/browser.py`,
  `browser_store.py`, `web_url.py`, `web_fetch.py`, `brain/settings/web_allowlist.py`,
  `brain/cli_ingest_web.py`, and `docs/guides/browser-history.md`.

### Added — `brain ingest-code`: your own files from a local git repository (RM-43, PR #113)

- `brain ingest-code <repo-dir> --author-email E [--author-email E2 …] --since YYYY-MM-DD`
  stores the tracked files that a commit by one of your addresses touched since that day, one
  document each (source `code`, content type `code`), chunked one definition per chunk by the
  RM-42 code chunker. Both scope flags are required (exit 2 without them). `--ext` and a
  subdirectory narrow the run. Each address matches the whole address, case-insensitively.
- Always skipped and counted: git-ignored files (a force-added ignored file included),
  `node_modules`, `.venv`, `vendor`, `dist`, `build` and `third_party` directories, lockfiles,
  minified files, files over 200 KB, binary or non-UTF-8 files, empty files, and anything that is
  not a regular file inside the work tree.
- The secret guard always runs in `reject` mode for this command, whatever `BRAIN_SECRET_GUARD`
  says, and there is no `--allow-secrets`. A refused file is named with its finding kinds and
  line numbers, never the match, and counted on its own summary line.
- `confidential` by default (`--sensitivity normal` for a personal repository). Summaries are off
  unless `--enrich`. `--max-files` (default 2,000) caps the files written a run; unchanged files
  are free, and a re-run updates changed files in place.
- `git` runs by its absolute path with a minimal environment, a timeout and an output cap. The
  scanned repository is treated as untrusted (security review sec-113). Its config cannot make
  `git` run a command: lazy fetch and every transport are off, and hooks, fsmonitor and
  signature display are forced off. Global config is not read (`GIT_CONFIG_GLOBAL=/dev/null`). A
  partial clone, or a `core.worktree` outside the named directory, is refused (exit 1), and
  only files that resolve inside that directory are read. `brain doctor` gains a `git` row (a
  WARN when `git` is not on `PATH`).
- **Concept-skip policy `v2` → `v3`:** `code` joins `CONCEPT_SKIP_CONTENT_TYPES`. As with any
  change to the set, the next `brain graphrag build --backfill` re-reconciles every existing
  `calendar_event` and `screenshot` document once, with an empty extraction and no model call.
- **Fixed (BL-35):** `brain vault sync` re-chunks an edited `_ingested/` mirror through the
  chunker its content type calls for, so an edited `code` mirror keeps its definition-level
  chunks instead of being re-chunked as prose. A `code` mirror also materializes no wiki links:
  a `[[Name]]` in code would otherwise have linked the file to a note titled "Name".
- **Fixed (shared runner, macOS):** a CLI that wrote past its output cap and had already exited
  was reported as failing to start (`PermissionError`), because macOS answers `killpg` on a group
  of unreaped children with `EPERM`. The runner behind `gh`, `osascript`, the voice tools and now
  `git` treats that as a group already gone.

### Added — a code-aware chunker for the `code` content type (RM-42, PR #109)

- Documents with `content_type="code"` are chunked at definition boundaries,
  one definition per chunk. Python is split with the stdlib `ast` module at
  top-level functions and classes; a class over the budget is split by method,
  and the module docstring and imports form a header chunk. Python that does not
  parse (Python 2, syntax errors) and JavaScript/TypeScript, Go, Rust, Java and
  shell use a table of top-level declaration patterns. A comment, attribute or
  decorator block directly above a declaration goes with it. Every chunk starts
  with a `path:start-end symbol` line, and the path is put on one line without
  control characters and capped in length.
- Every code chunk, header included, stays within the prose chunker's ceiling
  (`INGEST_CHUNK_TARGET_TOKENS + INGEST_CHUNK_OVERLAP_TOKENS`). A definition over
  it is packed by blank-line blocks, then lines, then characters.
- Every other content type chunks exactly as before. No extractor produces `code`
  yet (RM-43 adds it), so no stored chunk changes. New leaves are
  `brain/ingest/chunk_dispatch.py` (`chunk_for`) and
  `brain/ingest/code_chunker.py`. `ingest/__init__.py`'s two chunking calls now
  go through `chunk_for`, at net zero lines. The path and language hints are
  read from the document's `metadata` (`path`, `language`). Tree-sitter is not
  used (RM-42.D1).

### Added — share from the phone into the capture inbox (RM-39)

- A "Save to Brain" iOS Shortcut (step by step in `docs/guides/mobile-capture.md`) writes what
  you share, plus an optional comment, as a `.md` file into an iCloud Drive folder. On the Mac,
  that folder is a drop folder with the new `mode = "capture"`. Each file becomes a
  capture-inbox note (`capture/`, tagged `inbox`, titled as `brain capture` titles one), and the
  file is then **deleted**, because the folder is in iCloud. There is no HTTP endpoint and no
  network surface on the Mac (RM-39.D1).
- `brain capture import --dir PATH --since Nd [--dry-run]` imports one capture folder.
  `brain ingest-folder --configured` (and the drop-folder LaunchAgent) runs capture folders with
  the others. Both go through `brain.capture_import.import_file`, so they cannot diverge.
- **The shared file is untrusted.** No YAML parser reads it: only a leading `---` block's
  `sensitivity:` line is honoured, and every other key is dropped. A share can raise the
  folder's level to `confidential`, never lower it. An unknown level, or a block that does not
  close within 40 lines and 4 KiB, means `confidential`. A file over 1 MiB, or one that is not
  UTF-8, is `rejected` and stays in `imported/`. Shared text is not scanned for secrets (as
  with `brain capture`).
- **Content is never lost or written twice.** A failure before the note is written moves the
  file back for the next run. Once the note file exists, an indexing failure is reported
  `written` (the next vault sync indexes it), and the file is deleted rather than retried. The
  same file (name and bytes) is one note: its key is kept as `capture_import` in the note's
  frontmatter.
- A capture folder takes `.md`/`.txt` and defaults to `normal` sensitivity; naming a `kind`
  for it is an error. A capture folder that is the vault, lies inside it or contains it is
  refused (RM-37's `import_sync.is_within` rule, applied both ways), because it would take
  the vault's own notes as shares. A share whose only text is inside its `---` block keeps the
  whole text. An ingest step's `unchanged` is now reported `duplicate` on every drop-folder
  path. Evicted iCloud files and `.icloud` placeholders wait until they download.
  The guide states that shares pass through Apple's iCloud and recommends Advanced Data
  Protection.
- `brain.vault.note_builder.create_vault_note` is now `write_vault_note` followed by
  `index_vault_note`, with no change in behaviour. `write_vault_note` takes an
  `extra_frontmatter` mapping, which can never set a brain-managed field. The note file is now created exclusively
  (`O_EXCL`, retrying `-2`, `-3`… on a taken name), so two concurrent writers can no longer
  overwrite each other, and a failed write leaves no partial file.

### Added — the Ingest tab's inbox folder (RM-40)

- `brain ui`'s Ingest tab gains **From the inbox**: pick, by name, a file already sitting in
  the inbox folder and ingest it. The inbox is the first `drop-folders.toml` entry with
  `kind = "manual"` and `auto = false`, so the `--configured` LaunchAgent never ingests it
  first; it takes the uploadable types (`.md`, `.markdown`, `.txt`, `.pdf`, `.docx`) its entry
  lists. The file is moved into the inbox's `imported/` folder first (RM-33's move-first step,
  through the new `brain.drop_folder.run_one`), ingested from there under source `manual`
  with the folder's sensitivity (confidential unless set), and so appears in the tree.
- `GET /api/ingest/inbox` lists names and sizes only (never a path), and only on a loopback,
  writable server; `POST /api/ingest/inbox {name, ...}` queues a job of kind `ingest.inbox`.
- A new traversal surface, guarded three times: the name must be one plain file name
  (no `/`, `..`, NUL, control character or leading dot) and is checked with `vault/paths.py`'s
  resolve-then-compare rule and `lstat` at submit; the job checks it again before anything
  moves; and the move opens it `O_NOFOLLOW` against the folder's descriptor. A symlink, a
  folder, a pipe, an iCloud-only file or a file over the upload caps is refused, and a file
  swapped after it was listed or submitted is never read.
- Every failure (database, embedder, secret guard, unreadable file, cancel) puts the file
  back in the inbox; a file with no text stays in `imported/`. Job errors name the cause by
  class or fixed code only. Guide: `docs/guides/drop-folders.md#the-ingest-tabs-inbox-rm-40`.
- Hardening from the PR #110 review: the job ingests the exact file the submit checked or
  nothing (its identity, one hard link, and the size cap are checked on the opened file, and
  the hash reads at most the cap plus a byte, so a file that grew or was swapped is refused
  unread); a symlink loop or an inbox that cannot be searched is a 4xx, never a 500; a file
  with a second hard link is refused; the listing reads at most 5,000 entries off the event
  loop and is fetched only when the user picks Inbox mode. A file already in `imported/`
  under the same content-addressed name is held to the same checks before it counts as the
  same file, and the copy used on a volume without hard links is bounded by the cap too. A
  result that cannot be read back after the commit is reported as saved, never as a failure
  that would put the file back in the inbox.

### Added — voice memos, transcribed on this machine (RM-38)

- A drop folder with `kind = "voice"` takes `.m4a`, `.mp3` and `.wav` memos (shared or
  exported from the Voice Memos app; brain never reads the app's own store). Each is
  transcribed locally: macOS's `afinfo` reads its length (10 s timeout), `afconvert` makes a
  16 kHz mono WAV in a private temporary folder (60 s), and `whisper-cli` from whisper.cpp
  (`brew install whisper-cpp`) transcribes it, with a timeout of twice the memo's length plus a
  minute. Only the transcript enters the brain, as a `voice_memo` document under the new
  `voice` source kind (🎙️ in `brain ui`, month headers under `_ingested/voice`), stored
  **confidential** by default on every path; the folder's `sensitivity` or `--sensitivity`
  overrides it. The tools get no stdin, only `PATH`, `HOME`, `LANG` and `TMPDIR` from the
  environment, and their stderr is never read.
- `BRAIN_WHISPER_MODEL` names a whisper.cpp model file; unset means voice memos are off, and
  brain never downloads one. `BRAIN_WHISPER_MAX_MINUTES` (default 60, up to 600) is the longest
  memo transcribed. The converted WAV's size is checked against the cap too, so a file whose
  header understates its length is still caught.
- A memo over the cap, one that is not audio, or any timeout is `rejected` and stays in
  `imported/`; `brain ingest <imported file>` tries it again. Whisper failing on the converted
  audio points at the model or the binary, so the memo is moved back for the next run, with a
  warning naming its `imported/` name and the error class. A memo's transcription runs on its
  own timeout, not the run's 8-minute limit, which only stops new files from starting. With
  voice memos off or `whisper-cli` missing, voice folders are skipped with the fix printed,
  and their files are not moved.
- `brain ingest <memo>.m4a` works too (source `manual`, confidential by default); with voice
  memos off it is a one-line refusal. Audio stays out of `brain ingest-dir`'s default walk and
  is not uploadable in `brain ui`.
- `brain doctor` gains a `voice memos` line, and its `drop folders` line warns when a voice
  folder cannot be transcribed. No real whisper model is run by the test suite; one
  `live_whisper` test runs the real tools when `BRAIN_LIVE_WHISPER_MODEL` names a model.
  Guide: `docs/guides/drop-folders.md#voice-memos-rm-38`.
- Hardening from the PR #107 review:
  - The memo is opened once, without following a symlink, and `afinfo` and `afconvert`
    both read that open file (`/dev/fd/N`). A file swapped in after the check is never read,
    and neither tool sees the memo's name. Before this, a name holding a newline and a fake
    `estimated duration` line could set the duration.
  - `afconvert` runs under a file-size limit of the cap plus a second, so a memo whose
    header understates its length cannot fill the disk. Hitting the limit is `rejected`
    as too long, whether `afconvert` is killed by SIGXFSZ or stops with the WAV cut off.
    A memo of exactly the cap is still transcribed. The stored duration is measured from
    the WAV, not read from the header.
  - Whisper printing more than 4 MiB is `rejected`; it is not retried.
  - A memo whisper fails on three times is `rejected` instead of being retried every run.
    The count is kept per memo content in `$BRAIN_HOME/state/voice-failures.json`, and a
    success clears it. A tool that cannot start is not counted.
  - `whisper-cli` found through a relative `PATH` entry is refused.
  - The model file must be owned by you (or root), not group- or world-writable, and not
    inside a drop folder. Every directory above it must also be owned by you or root and
    not group- or world-writable (a sticky one such as `/tmp` is fine), since whisper
    opens it by path after the check.
    Otherwise voice memos are off, and `brain doctor` says why.
  - In `brain ingest-folder`, stopping a run (Ctrl-C, or SIGTERM from `launchctl bootout`)
    kills whisper's whole process group and deletes the temporary WAV. The Apple Notes
    and GitHub readers share that runner, so a Ctrl-C or an exception there also kills
    their tool's process group; SIGTERM is turned into a clean exit only around
    `ingest-folder`. Image OCR runs `tesseract` through its own runner and is unchanged.
  - A run that was killed outright leaves its temporary folder behind. The next run with a
    voice folder deletes this user's such folders once they are older than 3 hours, or
    longer when `BRAIN_WHISPER_MAX_MINUTES` allows longer runs (about 20 hours at 600).
    A folder another run removes during the sweep is skipped.
  - The failure count is best-effort: if `$BRAIN_HOME/state` cannot be written, the run
    prints a class-only warning and carries on. A memo's count is cleared only once it
    is stored.

### Added — `brain ingest-dir --sync`: an imported directory's deletions are mirrored (RM-37)

- `brain ingest-dir <dir> --sync` lists, after the walk, the documents imported from files under
  `<dir>` that are no longer on disk; `--apply` deletes them through the same path as `brain rm`
  (row, chunks, graph entry, vault mirror). Dry run by default. Only `manual` documents with a
  `source_path` under `<dir>` (by path components) and in this run's extensions are candidates;
  vault notes and stdin documents never are, documents under a nested brain vault are skipped,
  and a file that cannot be checked is kept. On a case- or normalization-insensitive volume a
  case-variant `<dir>` matches only when the file system confirms it is the same directory.
- A file whose folder may be on an unmounted volume is kept, not pruned: its nearest existing
  folder is (or sits below) a mount point, is on another device, is an empty folder below
  `<dir>`, or holds a mount point. `--apply` re-reads each row and skips one that changed since
  the listing (`kept (row changed)`).
- Refusals (exit 1, nothing written): a missing `<dir>`, a `<dir>` inside the brain vault, an
  empty walk while documents were imported from `<dir>`, and, with `--apply`, more than half of
  the documents under `<dir>` and more than 5. `--allow-empty` overrides the last two. The
  mass-deletion refusal is stricter than the ticket and was added at plan approval.
- New leaves `brain/ingest/import_sync.py` (the rules) and `brain/cli_import_sync.py` (the
  output); `cli_ingest.py` gains the three options and the wiring. No migration, no new kind.

### Added — screenshots from a drop folder become searchable (RM-33)

- `brain ingest-folder --dir PATH --since 7d` (one folder) or
  `brain ingest-folder --configured --since 2d` (every folder in
  `$BRAIN_HOME/drop-folders.toml` with `auto = true`). Each new file is moved to
  the folder's `imported/` as `<stem>-<sha8><ext>`, then ingested from there and
  titled by its original name, so two different files that arrive with one name
  stay two documents. The same file dropped twice deletes the drop copy, only
  after its full SHA-256 matches the earlier import, and re-ingests that import:
  nothing is added when its document exists, and a file a crash left in
  `imported/` without one is ingested. A move never overwrites a file, and a
  transient failed ingest returns the file to the folder. A configured folder
  that is missing (an unplugged volume) is skipped with a warning naming its
  entry; the other folders still run. A locked file (Finder's "Locked") is reported
  `failed` and left where it is; it never stops the files after it. Symlinks,
  sub-folders, hidden files (iCloud stubs and in-progress screenshots), iCloud
  files evicted from the disk, and files modified in the last 5 seconds are left
  alone. A run stops after 200 files a folder or 8 minutes, and the rest wait for
  the next run. Without `--dir` or `--configured`, and `--since`, the command exits 2.
  A failure every run would repeat (an unreadable or oversized image, an OCR timeout,
  the secret guard) leaves the file in `imported/`, reported `rejected`, so it is not
  retried every 10 minutes; only a transient failure (the database) moves it back.
  Files are moved by identity, not by name: the folders are held open, and a file
  swapped for a symlink or a pipe mid-run is refused. File names are printed, and
  titles stored, on one line with control characters removed.
- A new image extractor OCRs `.png`, `.jpg` and `.jpeg` with the local
  `tesseract` (RM-32's engine) into a `screenshot` document, stored
  **confidential** by default on every path, `brain ingest x.png` and
  `brain ingest-dir --ext png` included (a screenshot can show anything; the secret
  guard still runs). An explicit `--sensitivity normal` is honoured.
  `brain ingest` of a symlinked or unreadable image is a one-line refusal (exit 1),
  not a traceback. Only Pillow's PNG and JPEG decoders are reachable. A file over 50 MiB,
  an image over 70 million pixels or with a side over 32,767 is refused from its
  header before it is decoded, and `tesseract` reads a grayscale PNG that brain
  re-encodes, never the original file. Images stay out of `brain ingest-dir`'s
  default walk. With OCR off or no `tesseract`, image folders are skipped with
  the fix printed, and their files are not moved.
- A new `screenshot` source kind, with a 📸 glyph in `brain ui` and month
  headers under `_ingested/screenshot`. `screenshot` skips concept extraction.
  That changed the concept-skip set, so its policy version went from `v1` to
  `v2`: the next graph build or backfill re-reconciles every `calendar_event`
  document once, with an empty extraction and no model call.
- `brain-install-launchd --with-dropfolders` installs the opt-in
  `com.brain.dropfolders` LaunchAgent, which runs
  `brain ingest-folder --configured --since 2d` every 10 minutes. Like the
  reranker it is kept by every later install (including `brain-up`'s) and removed
  only by `brain-uninstall-launchd`. `brain doctor` gains a `drop folders` line,
  and its `daemons` line checks the job only once it is installed. Guide:
  `docs/guides/drop-folders.md`.

### Added — Notion pages from Notion's Markdown export (RM-35)

- **`brain ingest-notion <export-path>`** reads a Notion "Export → Markdown & CSV" folder or
  `.zip` and stores each page as a `notion_page` document under the new `notion` source kind. No
  Notion API, no token: the export you chose is the scope. Titles lose Notion's 32-hex id suffix.
- Each page is deduplicated by its page id, parsed from the export's file names, not by its path:
  re-export to a new folder or zip and re-run, and every page updates in place. A file whose
  name carries no id, and every copy of an id that appears twice, is skipped and counted, never
  guessed.
- Images and attachments are skipped and counted; so are nested archives (unzip the outer one and
  pass the inner one). Database rows are ingested, one document per row page, only with
  `--with-databases`; a row's last-edited property dates it. `--since YYYY-MM-DD` keeps pages
  last edited on or after that day (pages without the property are kept and counted).
- `--max` (default 200) caps the pages written a run and prints how many remain, so a large
  workspace drains over several runs; unchanged pages do not count. `--sensitivity`, `--tag`,
  `--no-enrich` and `--allow-secrets` as for the other ingest commands.
- The export is read as untrusted input: a zip is read member by member in memory and never
  extracted; a member name that is absolute or leaves the archive, a symbolic-link, encrypted or
  duplicate member, more than 100,000 entries, or more than 512 MiB of pages and tables refuses
  the whole archive; a page over 8 MiB is skipped. The central directory is found as `zipfile`
  will find it (ZIP64 included) and its entries are counted header by header, in constant memory,
  before `zipfile` parses it; a ZIP64 layout that Python releases with and without the
  CVE-2025-8291 zipfile fix would read differently is refused. A
  folder is walked without following links; hard-linked files are skipped, and a file replaced
  between listing and reading (by a link, a FIFO, a folder or another file) is refused.
- A new page whose text matches an existing document's, and an empty page, are reported by id
  and counted as not stored, never as unchanged or as remaining under `--max`. Files are read
  as UTF-8 with a leading byte-order mark dropped.
- Titles have control and format characters removed and are cut at 300 characters. Output names
  pages by id, never by title, including the secret guard's notices (`refused <id>: N
  finding(s)`).

### Fixed — a duplicated calendar invite no longer rewrites the other event (BL-34)

- `brain ingest-calendar` and `brain ingest-github`: a new event or item whose
  text was identical to an already-stored document (the same meeting on two
  calendars, a duplicated invite) matched that document through the ingest
  pipeline's content-hash dedup. The run then overwrote the OTHER document's
  occurrences, date and attendees (GitHub: state, labels and times), reported
  it "refreshed", and never stored the new one. Now only an item's own row is
  ever refreshed: the new one is reported as `same body as another event: <id>`
  (`… another item: <id>` for GitHub) and counted, and the other document is
  left untouched. A result with no document is reported `empty <id>` instead of
  failing an assertion. The summary line gains these counts only when they are
  non-zero. One rule, `brain.ingest.volatile_patch.settle`, now serves calendar,
  GitHub and Apple Notes.

### Added — `brain ingest-apple-notes`: named Apple Notes folders (RM-36)

- `brain ingest-apple-notes --folder NAME` (repeatable, required; macOS only)
  stores the notes of the named folders as documents of the new `applenotes`
  source, read through `osascript -l JavaScript`. The program sent to Notes is
  fixed and read-only; folder names reach it as JSON data only. Bodies are
  converted from Notes' HTML to Markdown by a stdlib converter (headings,
  lists, checklists, links); attachments are skipped and locked notes are never
  read (they are counted). Notes are stored `confidential` unless
  `--sensitivity normal`. `--since`, `--max` (default 200, the rest reported),
  `--dry-run`, `--tag` and `--no-enrich` are offered. Dedup is by the Notes id;
  a moved note updates only its metadata. Without `--folder` it exits 2; off
  macOS, 1. `/usr/bin/osascript` (never a `PATH` lookup) is stopped after 120 s;
  the converter is linear, nesting and output are capped, and a body over
  2,000,000 characters is skipped. `brain doctor` gains an
  `apple notes` row, and `docs/guides/apple-notes.md` documents macOS's
  Automation permission prompt.
- `brain.ingest.capped_process` holds the timeout-and-stdout-cap runner that
  `gh` (RM-31) used, now shared with the `osascript` reader; `gh`'s behaviour
  and messages are unchanged.
- Shared leaves, behaviour unchanged: `brain.ingest.volatile_patch` (the
  stored-row lookup and the metadata-only refresh that `ingest-calendar`,
  `ingest-github` and `ingest-apple-notes` each carried) and
  `brain.ingest.text_safety.one_line` (moved from `github_docs`, which
  re-exports it).

### Added — image-only PDFs are OCR'd (RM-32)

- A scanned PDF or a photographed receipt used to ingest as an empty document
  ("skipped (empty document)"). When a PDF's text layer averages under 25
  characters a page and a page within the cap carries an image object, `brain` now renders up to
  `BRAIN_OCR_MAX_PAGES` (default 50) pages at 200 dpi and reads them with the
  local `tesseract` binary, 60 seconds at most per page. The text is stored as
  `[page N]` blocks, and `metadata.ocr` records the page count and engine.
  A PDF with a real text layer (25 or more characters a page on average), or
  with no image within the cap, is never OCR'd; a sparse one that carries an
  image is, and the OCR text replaces its text layer. A page renders to at most 70 million
  pixels, counted as pdfium rounds them, with no side over 32,767 (a page that
  fits only below 50 dpi is skipped); a document declaring any one image over
  280 million pixels (masks and annotation appearances included) is not OCR'd,
  checked from the headers before anything is decoded; and one document gets at
  most 10 minutes of OCR, so a forged page size or a long scan cannot exhaust
  memory or hold the `brain ui` job worker.
- New knobs `BRAIN_OCR` (`auto` or `off`), `BRAIN_OCR_LANG` (default `eng`) and
  `BRAIN_OCR_MAX_PAGES`, in `brain/settings/ocr.py`; `brain doctor` gains an
  `ocr` line. Without `tesseract` (`brew install tesseract`), an image-only PDF
  is still skipped as empty, with a one-line hint.
- `pypdfium2` and `Pillow` are now explicit base dependencies. `pdfplumber`
  already required both, so no new package is installed.

### Changed — the `ingest-brain` skill keeps its per-source recipes in `sources/`

- The Gmail, Krisp, Slack, Jira and GitHub recipes moved out of
  `skills/ingest-brain/SKILL.md` into `skills/ingest-brain/sources/<source>.md`,
  with the text unchanged. SKILL.md keeps the routing table (each row links its
  recipe), the shared commands, the context-cost section and the safety rules,
  and is down from 298 lines to 165 of the 300-line ceiling, so later sources
  add a file instead of growing it. `bin/brain-skills-sync` already copies whole
  skill directories; new tests pin that nested files install and that drift in
  one is caught, and the skill-text guards now scan the reference files too.
  Re-run `bin/brain-skills-sync` after pulling.

### Added — your pull requests, issues and READMEs as documents (RM-31)

- `brain ingest-github` reads your code-host activity through the `gh` CLI and
  its own login: only items you authored, are assigned or reviewed. It refuses
  to run without `--repo OWNER/REPO` or `--mine`, and `--since` (exit 2);
  `--repo` narrows to those repositories and never reads other contributors'
  items there. It stops at 500 documents a run, saying so. One document
  per PR, issue and README, deduplicated by `<owner>/<repo>#<n>` and
  `<owner>/<repo>:README` under the new `github` source.
- The body keeps only your own comments; `--with-thread` adds everyone's. State,
  counts and labels live in metadata, so a merged PR is a metadata-only update
  (no re-chunk, no re-embed), and an unchanged item is not read again.
- Items from private or internal repositories, or from a repository whose
  visibility could not be read, are stored `confidential`. No `gh` output or
  stderr is printed or stored: every error names only the command and its exit
  code.
- `brain doctor` has a `github` row (is `gh` on `PATH`?), and the `ingest-brain`
  skill has a recipe for the GitHub MCP connector when `gh` is not installed.
- The ingest secret guard (and the pre-commit hook) now also catches the code
  host's `gho_`, `ghu_`, `ghs_` and `ghr_` tokens, not only `ghp_` and
  `github_pat_`.

### Added — calendar events as documents (RM-30)

- **`brain ingest-calendar --since YYYY-MM-DD --until YYYY-MM-DD`** stores Google Calendar events
  as documents through the `gws` CLI: one `calendar_event` document per event, and one per
  recurring series, under the new `calendar` source kind. Both dates are required; the window is at
  most 92 days and ends at most 14 days ahead. `--calendar` (default `primary`), `--dry-run`,
  `--tag`, `--enrich` (no summary by default) and `--allow-secrets`.
- Meetings without a transcript are now searchable, filterable with `--source calendar` and
  `--person`, and dated by their start time. Attendee addresses are stored only as participants,
  never in the body. One cleaner treats the title, location, description and attendee names: it
  removes every link and address (obfuscated forms included) and drops any line with a dial-in
  number, PIN, passcode or meeting ID. A title keeps the words before the secret, so it stays
  findable by name. A date is told apart from a phone number by being a whole, valid date
  ("2026.10.06" stays; "01.70.37.22.46" is a phone number and goes). The rules prefer privacy to
  recall, so an ordinary line that looks like a dial-in is dropped too. Declined, untitled,
  cancelled, working-location and out-of-office entries are skipped, and private events (or
  Google's legacy `confidential` visibility) are stored as `confidential`. The `gws` read gets a
  120-second timeout and a 16 MiB output cap, and errors are printed by class only.
- A series' occurrence dates live in its metadata, so a re-run that only finds new occurrences
  updates the metadata without re-chunking or re-embedding. Each run is merged into what is
  stored (the latest ten start times known, and the latest date), so backfilling an earlier window
  never moves a series backwards, and an occurrence that is no longer in the calendar stops
  dating the series. A series whose own record cannot be read keeps its stored text.
- The graph's people aspect now resolves a calendar event's attendees
  (`people._doc_participant_keys` reads its participants). Because `brain review weekly` tallies
  its "key people" through the same function, a week's meetings now count their attendees'
  addresses there too, as its Gmail threads already did. That is intended: a meeting is key-people
  signal. Confidential documents stay out, as before.
- `brain ui` shows a calendar glyph for the new kind, and groups `_ingested/calendar` by month.
- **Concept-skip policy.** `graph_rag/extract_policy.py` names the content types whose concept
  aspect is never extracted (`calendar_event` for now). Such a document is reconciled with an
  empty extraction and a policy watermark, so the next `brain graphrag build --backfill` counts it
  as skipped, and its people aspect still runs. Adding a type and bumping
  `CONCEPT_SKIP_POLICY_VERSION` strips that type's earlier concept mentions on the next backfill.

### Added — Jira issues as a source, through an agent recipe (RM-34)

- **A new source kind, `jira`.** `brain ingest-stdin --source jira` is accepted, and the facet
  panel, the source filter and `[[jira:<host>/<KEY>]]` links pick it up. In `brain ui` a Jira row
  gets its own glyph. `_ingested/jira/` has no month headers in the tree, which is intended.
- **The recipe lives in the `ingest-brain` skill, not in code.** The Atlassian MCP connector
  fetches the issues, and the skill pipes each one into `brain ingest-stdin --source jira
  --content-type jira_issue --sensitivity confidential`. There is no Jira API client. The scope is
  in the recipe: by default the JQL is
  `(assignee = currentUser() OR reporter = currentUser()) AND updated >= -30d`, with the
  parentheses. The agent refuses a JQL with no time bound, and project-wide pulls are not part of
  the recipe. Issues ingest as `confidential`, because work-tracker content is the employer's.
  Status and assignee go in metadata, never in the body. Other people's comments go in only on
  request.
- **`brain ingest-stdin --help` lists the accepted kinds from the one definition.** It had listed
  four kinds as a literal, so it would have called `jira` invalid.

### Fixed — the vault watcher no longer loses a delete across a shutdown or a lost connection (RM-26)

- A file deleted (or renamed away) just as the watcher shut down, or while it
  could not reach the database, kept its row until `brain vault sync --prune`:
  the startup sync never prunes. The watcher now writes each such delete to
  `$BRAIN_HOME/state/watcher-owed.jsonl` and applies it at its next start,
  after the startup sync. A path whose file is back on disk is never deleted.
- A delete whose database write landed just before the connection dropped no
  longer leaves the document's graph vertex behind (it used to need
  `brain graphrag remove`). Graph removes the watcher could not apply at
  shutdown are written to the same journal and applied at the next start.
- The journal is mode 0600 and holds vault-relative paths and document ids,
  never content. A line it cannot read is skipped with a warning; the rest is
  applied. Only `brain vault sync --watch` keeps it.

### Added — the local reranker runtime: a guide, a doctor line and an opt-in launchd job (RM-14b)

- **`docs/guides/local-reranker.md`** installs `llama-server` (llama.cpp 0.7.0, from Homebrew)
  and the `bge-reranker-v2-m3` Q8_0 GGUF (635,676,416 bytes, with its sha256). It measured the
  server's resident memory at about 804 MiB, and it covers port 8081 already being in use.
- **`brain-install-launchd --with-reranker`** installs `com.brain.reranker`, a `KeepAlive`
  LaunchAgent that runs `llama-server --embedding --pooling rank --reranking` on
  `127.0.0.1`. Its arguments are fixed in the template; only the model path
  (`BRAIN_RERANK_GGUF`) and the port vary. The port is `BRAIN_RERANK_URL`'s, so the job listens
  where searches look: 8081 by default. The host is always `127.0.0.1`. The flag fails before
  touching anything when the model path is relative or names no file, or when
  `BRAIN_RERANK_URL` is not `http://127.0.0.1:PORT` / `http://localhost:PORT` with PORT in
  1024–65535. On `brain-up`'s flagless run, a value that has since gone bad leaves the installed
  job as it was. That run prints one WARNING naming the variable and installs the other jobs. The agent stays installed: the flagless install `brain-up` runs re-renders it and
  never removes it, and `brain-uninstall-launchd` removes it.
- **`brain doctor`** gains a `reranker` line. With `BRAIN_RERANKER=llamacpp` it calls
  `GET {BRAIN_RERANK_URL}/health` with a 2 s timeout, and it reports `not running` or
  `not ready` as a WARN, never a FAIL. The `daemons` line checks the reranker agent only when
  it is installed.
- Nothing changes until you opt in: `BRAIN_RERANKER` still defaults to `none`, and `brain
  setup` does not offer the reranker.

### Changed — the log-privacy guard covers its three recorded blind spots (RM-28)

- The test guard that keeps exception text out of `src/brain`'s log lines now
  also catches a value derived from an exception and logged after its `except`
  block, an exception stored on an attribute or appended to an attribute's
  container, and a nested `def` or `lambda` (its defaults included) that logs
  the handler's exception. It follows every binding form (`for`, `with … as`,
  comprehensions, `match` captures, `except*`), sees `traceback.format_exc()`
  and `sys.exc_info()`, and fails when an allowlist entry goes stale. Its rules
  moved to `tests/log_privacy_rules.py`, its allowlists to
  `tests/log_privacy_allowlists.py`. It found no new leak in `src/brain`; no
  runtime behaviour changes.
- What it still cannot see is listed in its module docstring; backlog BL-28
  tracks the two big classes, exception text interpolated into a new
  exception's message and exception text echoed to stderr.

### Fixed — the graph build survives a concurrent delete; a reconcile re-checks the participants (RM-27)

- **`brain graphrag build` no longer stops when a document is deleted while it runs.** A document
  deleted after the build listed it but before the build read it is now skipped, and the build
  report (`BuildResult`) counts it as `skipped_deleted`. One deleted later in its reconcile
  (during the model call, or while waiting on the graph write lock) is dropped and counted as
  `skipped`, as before. Before, the whole build stopped with a "not found" error. The
  `brain graphrag build` footer and the MCP build tool do not show `skipped_deleted` yet
  (follow-up BL-26).
- **A reconcile no longer commits people from participants that were just edited.** The graph
  write used to check only that the document's body was unchanged. An edit that changed only the
  participants (a recipient added to a thread) could be overtaken by an older reconcile, which then
  wrote the older people. The write now checks every document input the plan read: the body hash,
  the content type, the source kind, and the participants. If any of them changed, it writes
  nothing, and the next reconcile indexes the edit.
- **The short cross-type collapse window is accepted, not fixed.** For a moment between its two
  steps, a merged concept can show a lower-cased display name. Only the display name is affected,
  and the second step restores it. The reason it is not worth closing is recorded in
  `graph_rag/cross_type.py`.

### Added — `--entity` search filter (RM-24)

- **`brain search --entity "<name>" [--entity-type TYPE]`** returns only documents
  that mention that graph entity (`graph_entity_mentions`, tenant-scoped). The name
  resolves by canonical key (plus the target of any curated alias rule), then by
  display name. Every leg, the total and `--facets` see the filter.
- **MCP `brain_search`** takes `entity` and `entity_type`.
- Not found, ambiguous, the graph off or absent, or an alias file
  (`BRAIN_GRAPH_ALIASES_PATH`) that cannot be loaded: exit 2 / `INVALID_PARAMS`.
  The not-found message points at `brain graphrag entities`; the alias-file
  message names the failure's class only, never the file's text.
- Built on the coordinator's ruling adopting the roadmap spec's §5 U4
  recommendation; no user answer yet.

### Fixed — two terminal error reports no longer quote exception text (RM-29)

- **`brain vault export`** reports a file it could not write as `<path>: <class>`,
  for example `OSError[ENOSPC]` for a full disk. It used to print the exception's
  message.
- **`brain backfill scan-secrets --action redact`** reports a document it could
  not rewrite by the failure's class, in the text report and in `--json`. The
  usual case, a redacted body identical to another document's, reads "redacted
  body collides with another document's content hash"; it used to name the
  other document's id.
- **`brain backfill scan-secrets --action mark-confidential`** and
  **`brain mark-confidential` / `mark-normal`** report a vault file they could
  not update by the failure's class (for example `OSError[ENOSPC]`) instead of
  the exception's message.

### Fixed — a replacement note renamed at once no longer inherits the old note's identity (RM-25)

- When a note was replaced by an unrelated file that had no frontmatter `id`,
  and the file was renamed within one watcher debounce window, the vault
  watcher gave it the old note's id and every backlink pointing at it (H-1,
  the residue PR #52 recorded). An id-less rename destination is now compared
  by content: the word 5-gram shingles of the old row's stored content and of
  the file's body. Below a Jaccard overlap of 0.2 it is a different document,
  so the old row is deleted and the file is indexed fresh with its own id.
- A note with fewer than 8 shingles on either side (short or empty) keeps the
  in-place rename, as before, because an overlap that small means nothing. A
  file that carries an `id` is still decided by the id alone.
- The accepted trade: a long note rewritten almost entirely and renamed within
  one debounce window is treated as new, and loses its backlinks.

### Added — the engagement readout: `brain usage --engagement` (RM-22a)

- **`brain usage --engagement [--json]` says whether there is enough engagement
  data to learn from.** It counts document opens and clicks by surface, the
  distinct documents opened, the `rated useful` and `rated irrelevant` ratings,
  and the share of reads that came from a search session, over `--days`. It
  also reports the `interactions` table's rows and bytes, which the future
  pruning ticket (RM-58) needs.
- **The gate line is always judged over 90 days**, whatever `--days` says. It
  needs 500 reads across 100 distinct documents and 30 explicit ratings. These
  are named constants in `brain.engagement`, with their rationale. The
  interactions-aware ranking stage (RM-22b) is built only once the gate is met.
- Reads include the `opened` row `brain ask` records for each citation in an
  answer. The search-session share tells them apart from reads after a search.
- Counts only: no title, query, document id or agent. `brain usage` without
  the flag is byte-identical to before (a golden test captured before the flag
  landed). `--raw-queries` with `--engagement` exits 2.

### Added — `brain ui`: Copy path (RM-23)

- **The note pane has a Copy path button**, so a note can be opened in any editor.
  On a loopback server it copies the absolute path of the note's file, and
  otherwise its path inside the vault. The status beside it says **Copied**, or
  why the copy failed (a denied clipboard permission, for example).
- **It is absent over `--lan`.** The browser's clipboard API exists only in a
  secure context, and a plain `http://` LAN page is not one.
- **`GET /api/notes/{id}` gains `abs_path`, only on a loopback bind** (the same
  bind classification as the Ingest tab's gate), and never for a note whose body
  is withheld or whose vault file is missing. There is no `obsidian://` link, and
  the server never starts an editor.

### Added — tag rename, merge and suggested merges (RM-21)

- **`brain tags`**: `list [--json]`, `rename OLD NEW`, `merge A B --into C` and
  `suggest-merges [--limit N] [--json]`. `rename` and `merge` are a dry run
  unless `--apply`: they print the mapping and every document and saved search
  they would change.
- `--apply` rewrites every place a tag lives: the document row, its chunks'
  tag text (so `brain search --tag NEW` and a text query for the new tag find
  it at once), the frontmatter of its vault file, and saved searches' `tag` /
  `without_tag` filters. It runs per document, like
  `brain backfill normalize-tags`, so a re-run finishes an interrupted one and
  is otherwise a no-op. `updated_at` is not bumped.
- A vault file that cannot be rewritten (unreadable, broken frontmatter, or a
  path outside the vault) no longer stops the run, in `brain tags` and in
  `brain backfill normalize-tags` alike: it is reported by error class, counted
  in the summary, and the command exits 1 after finishing everything else. The
  database row is already updated, so a re-run does not retry the file: fix it
  by hand. Every `vault_path` is checked to stay inside the vault first.
- `suggest-merges` ranks pairs by close spelling, singular/plural and
  co-occurrence on the same documents, each with its evidence.
- MCP: `brain_tags_list` and `brain_tags_suggest_merges`, read-only, with
  confidential documents left out by default. There is no MCP rename or merge.
- `brain backfill normalize-tags` now runs on the same engine
  (`brain.tag_mapping`); its output is unchanged, byte for byte.

### Added — near-duplicate detection: `brain dedup` (RM-19)

- **`brain dedup scan` finds pairs of near-copies** (a forwarded email, a re-sent
  draft, one file ingested twice by two paths): word 5-gram MinHash signatures,
  verified at an estimated Jaccard similarity of at least 0.85. Documents under
  50 words are skipped, and two documents of one Gmail thread are never paired.
  A scan signs only new and edited documents (`--all` re-signs everything,
  `--limit N` caps a run). No new dependency.
- **It flags; it never refuses, merges or deletes.** `brain dedup list` shows the
  pairs; `dismiss A B` and `confirm A B` label one. A dismissed pair is never
  re-opened by a later scan, an edit that breaks an open pair drops it, and
  deleting a document deletes its pairs.
- The daily brief job runs `brain dedup scan --limit 500` on its own line before
  the brief, so a failed scan never stops it, and the brief gains a read-only
  **Possible duplicates (N)** count. The `--wiki` page and the delivered message
  count only pairs whose two documents are neither confidential nor drafts.
- MCP **`brain_dedup_list`** (read-only) lists a pair only when neither document
  is confidential, unless `include_confidential=true`. The Ingest tab's job result
  fills `possible_duplicates`, with a confidential near-copy's title, id and path
  withheld unless `brain ui` serves confidential titles.
- **Upgrade:** migration 030 (`brain init`), and reinstall the launchd daemons,
  because the brief job's script changed.

### Added — follow-up questions in the Agent tab (RM-18c)

- **Follow up** on an answer in `brain ui`'s Agent tab asks the next question
  with the earlier turns as context, so "and when?" plans searches for the
  thing you were asking about. A chain of follow-ups carries at most the last
  three questions and answers.
- Only the search plan sees the earlier turns. The new answer is written from
  the current question and what the searches find now, so a claim from an
  earlier answer cannot reach it without a citation.
- The earlier turns come from the answers the page is showing. Nothing new is
  stored in the browser: a reload ends the conversation, and only ask ids are
  remembered, as before. A question asked without pressing **Follow up** sends
  no history. A follow-up always plans, so *Quick answer* is off for it.
- `POST /api/ask` accepts `history: [{question, answer}]`. The server checks its
  shape (400 `invalid_history`, `history_turn_too_long`; `history_requires_loop`
  with `no_loop`) and caps it itself, at three turns and 2,000 tokens, oldest
  dropped first. `GET /api/ask/config` reports `max_history_turns`. `brain ask`
  and MCP `brain_ask` are unchanged.

### Added — the brief lists who and what is new this week (RM-17)

- **`brain brief` gains a "New this week" section**: the people, organisations
  and projects whose first mention in a non-draft document was ingested in the
  last 7 days, most-mentioned first, at most 10. It is read from the GraphRAG
  entity tables, so it is absent when `BRAIN_GRAPH_ENABLED=false` or the tables
  do not exist.
- Each surface uses its own lens: the terminal and `--json` list every such
  name; the `--wiki` page, the delivered message and MCP `brain_brief` (by
  default) leave out an entity known only from confidential documents. An
  entity known only from drafts is listed nowhere. `brain_brief` and
  `brain brief --json` carry it as `new_entities`.

### Added — the Agent tab: ask your brain from the browser

`brain ui`'s **Agent** tab is no longer a placeholder (roadmap ticket RM-18b, the
front end of RM-18a's backend, and the model-output hardening pass the UI spec
requires before model text reaches the page).

- Ask a question, optionally as a quick answer with no planning loop, and watch
  each plan, retrieve, reflect and synthesize step as it runs. **Cancel** works
  until the answer is ready; a question waiting behind an ingest job says so.
- The answer cites its notes: each in-range `[n]` marker is a link that opens the
  cited note in the Notes tab, and the citation list beside it gives each note's
  title, source and snippet. A citation withheld by the confidential lens shows
  no title and no link.
- Model output is text, never markup. The answer, the sub-queries and every
  server string are inserted with `textContent`; a marker becomes a link only when
  its number is a returned citation whose id is a canonical UUID; no model string
  becomes an attribute; and the Content-Security-Policy is unchanged (no inline
  script). A static test fails the build if the tab's modules gain any HTML sink.
- The tab remembers the asks it submitted by id only (in their own scope, so they
  never appear in the Ingest tab), and is disabled, with the reason, on a
  `--read-only` or LAN-bound server.

### Added — the daily brief can be delivered to you (RM-16)

- **`BRAIN_BRIEF_DELIVERY`** (`none` by default, `email` or `slack`): once
  `brain brief --wiki` (the 07:00 job) has written the page, it sends the same
  content to the owner, by email through `gws gmail +send` to `BRAIN_USER_EMAIL`
  only, or to a Slack incoming webhook (`BRAIN_BRIEF_SLACK_WEBHOOK_URL`, a secret,
  `https://hooks.slack.com/` only). The subject is always `[brain brief]
  YYYY-MM-DD`.
- What is sent is the published page's payload: confidential documents never
  leave, and by default only titles and counts.
  `BRAIN_BRIEF_DELIVERY_INCLUDE_TODOS=true` adds the todo text and the
  suggestions built from it.
- A delivery problem never fails the brief: one class-only warning, exit 0
  (a `gws` authorization failure names `bin/gws-reauth`). When delivery was
  configured and did not happen, the watch hits stay unnotified, so the next
  brief sends them again.
- `brain doctor` gains a `brief delivery` row (the channel and its
  prerequisite, never the webhook URL).
- `brain ingest-gmail` never ingests your own delivered brief: a fetched message
  is skipped when it is from `BRAIN_USER_EMAIL` and its subject starts with
  `[brain brief]` (after any `Re:` / `Fwd:` / `Fw:`, so your replies and
  forwards of a brief are skipped too). Mail from anyone else with that subject,
  and your other mail, are still ingested. The Gmail query itself is unchanged.
- Draft documents are never delivered (they stay on the local page), and the
  Slack post turns link previews off.

### Added — the Agent tab's backend: ask over HTTP

`brain ui` can now answer a question as a job (roadmap ticket RM-18a, the server
half of the Agent tab; the tab itself is RM-18b, above).

- `POST /api/ask` with `{question, no_loop?}` queues an ask (202) on the Ingest
  tab's single worker, so an ask and an ingest never run at once. It runs the same
  plan, retrieve, reflect and synthesize loop as `brain ask`, in `hybrid` mode.
  `GET /api/ask/config` reports whether asking is available and why not.
- Progress, result and cancel reuse `/api/jobs/{id}`: each step is an event, the
  result is `brain ask --json`'s shape plus each citation's stored sensitivity and
  `elapsed_ms`, and a cancel is honoured at every step, chat call and embed until
  the answer is recorded. A cancelled ask records nothing.
- The whole ask is capped at `BRAIN_ASK_MAX_ITERATIONS` × 3 ×
  `BRAIN_ASK_TIMEOUT_SECONDS` (`timeout`). Failures carry fixed, class-only
  messages (`chat_unavailable`, `context_overflow`, `output_truncated`,
  `synthesis_failed`, `embedder_unavailable`, `database_error`, `internal_error`).
- Privacy: answers draw on confidential documents only where the server serves
  confidential bodies; a citation of a confidential or unknown-level document is
  withheld, with the answer, where it does not. Ask results quote document text,
  so they are never listed by `GET /api/jobs` and are kept for 10 minutes.
- Asking is refused on `--read-only` and over `--host` / `--lan`, like ingest.

### Fixed — a finished UI job outlived its retention

`GET /api/jobs/{id}` and its cancel now drop a job past its retention. Before,
expiry ran only when a job was submitted or the list was read, so a finished job
stayed readable by id for as long as neither happened.

### Added — saved searches, reported in the daily brief (RM-15)

- **`brain watch`** saves a search: `add NAME QUERY` (with `--source`, `--tag`,
  `--person`, `--kind`, `--without-tag`, and `--semantic` to match by meaning),
  `list`, `check [--peek]`, `hits`, `pause`, `resume` and `rm`. A watch reports
  documents that are new, or edited, since its last check, each once.
- **The daily brief** checks every enabled watch first and lists the new hits in a
  **Watch hits** section. The `--wiki` page lists at most 5 per watch, leaves out
  confidential documents, and marks what it found as notified, so the next page
  does not repeat it; the terminal brief and `brain watch hits` still show them.
- **MCP**: `brain_watch_list`, `brain_watch_add`, `brain_watch_check` (peek only:
  an agent never consumes the brief's notifications) and `brain_watch_remove`
  (needs `confirm=true`). `brain_brief` carries `watch_hits`.
- **`BRAIN_WATCH_MIN_COSINE`** (0.45) for semantic watches.
- **Migration 029** (`saved_searches`, `saved_search_hits`): run `brain init`.
  Until it is applied, the brief builds as before, without the section.

### Changed — `brain brief`'s build moved to `brain.brief_publish` (RM-15)

- The two-audience build (terminal payload, gated `--wiki` page) moved out of
  `cli.py` into `brain.brief_publish.build_brief`, unchanged in behaviour.

### Added — the Ingest tab: upload a file

The **Ingest** tab can now upload one file per job (roadmap ticket RM-13, phase 3
of the Ingest tab design): `.md`, `.markdown`, `.txt`, `.pdf` or `.docx`.

- **Upload a file** beside **Paste text**. Choose a file or drop it on the zone,
  which is also a button, so the keyboard path is the same. The file is uploaded
  as soon as it is chosen, shown with **Remove**, and ingested as a job on the same
  panel when you press **Ingest**, with optional tags, sensitivity and title.
- Refused before anything is kept: a type outside the list, a name that reduces to
  nothing, a file over its cap (5 MiB for text and markdown, 25 MiB for PDF and
  Word, 64 MiB staged in total), or bytes that do not match the extension (a PDF
  must start `%PDF-`; a `.docx` must be a zip holding `word/document.xml` and pass
  zip-bomb bounds; text must be UTF-8 without NUL). Caps are enforced on the
  stream, so an oversize body is never held in memory.
- New routes: `POST /api/ingest/uploads` (the raw bytes, `application/octet-stream`,
  name in `X-Brain-Filename`), `POST /api/ingest/file` (queue the job) and
  `DELETE /api/ingest/uploads/{id}`. The upload route is the one place the server
  accepts a body that is not JSON; a test over every mutating route proves it is
  exactly that one route and method. No multipart parser is used.
- Staged files live in a private (`0700`) per-process temporary directory and are
  deleted when their job ends however it ends (a queued job cancelled before it
  ran included), when removed, once 15 minutes old and unsubmitted (checked at the
  next upload or submit), and at shutdown; a dead server's leftovers are swept at
  the next start. Filenames are never logged.
- An uploaded document dedups on its extracted text, not a path: the same file
  uploaded twice is **Already in your brain**, but a file once ingested with
  `brain ingest <path>` becomes a second document.
- `GET /api/ingest/config` now reports the uploadable `extensions` (an explicit
  allow-list, checked against the extractor registry) and their caps. A job
  result carries `original_filename`, withheld with the title for a confidential
  document.

### Added — a cross-encoder reranker stage, off by default (RM-14a)

- **`BRAIN_RERANKER`** (`none` by default, `llamacpp` or `voyage`) adds a
  reranking stage to the search pipeline, so `brain search`, `brain explain`,
  MCP `brain_search` and `brain_explain`, `brain ui`, `brain recall` and `brain
  ask` reorder their top `BRAIN_RERANK_DEPTH` (20) results by a cross-encoder's
  score. With the default nothing changes. Knobs: `BRAIN_RERANK_DEPTH`,
  `BRAIN_RERANK_TIMEOUT_S`, `BRAIN_RERANK_URL` (loopback only),
  `BRAIN_RERANK_MODEL`, `BRAIN_RERANK_MAX_CHARS` (`docs/configuration.md`).
- **`llamacpp`** talks to a local `llama-server` over loopback HTTP; **`voyage`**
  uses the hosted `rerank-3` and never receives a confidential document.
- **`brain search --rerank/--no-rerank`** and **`brain explain --rerank/--no-rerank`**
  override the setting for one run.
- **Never fails a search.** A timeout or an unreachable backend leaves the
  results in hybrid order, exit 0, with one stderr line: `reranker unavailable;
  results are in hybrid order`.
- `score` is not overwritten; `brain explain --json` shows
  `explain.reranker_score`. The footer and `brain ui`'s meta line show the
  `rerank` time.
- **`brain eval`** applies the configured stages itself (it still never falls
  back), adds the reranker's backend, model and depth to `config_signature` only
  while it is on, and records each row's `stage_ms` in `brain eval --json`. A
  query for which the reranker skipped (it timed out) is marked `stages_skipped`
  and treated like a degraded row: `--record-baseline` refuses the run (exit 1),
  and `--fail-below` refuses to judge it (exit 1). The committed `ci.json` is
  unchanged.

### Added — the Ingest tab: paste from the browser

`brain ui`'s **Ingest** tab is no longer a "deferred" placeholder (roadmap ticket
RM-11, phase 2 of the Ingest tab design). It pastes text or markdown into the
brain through the RM-10 backend below.

- A form with a title, the body, tags, the type (`note` or `transcript`), the
  sensitivity (`normal` or `confidential`) and "skip the summary". The size limit
  and the choices come from the server, and an over-size body is refused before
  anything is sent.
- A job panel: queued, then embedding with a progress bar, then the outcome.
  **Added** links to the new document in the Notes tab; a body pasted before says
  **Already in your brain**. It shows the summary and graph status, masked secret
  findings, and the note when a confidential paste stays off a hosted embedder.
  Cancel works until writing starts, and a refused or too-late cancel says so.
- The panel remembers this browser tab's jobs across a reload, without
  re-announcing them. A job the server no longer knows is reported as "outcome
  unknown, re-submitting is safe" only if this tab never saw it finish; a finished
  job the server later evicted (after an hour, or past fifty jobs) just drops off.
- A finished row stays finished: a poll or a cancel answer that was already in
  flight cannot put it back to running or offer Cancel again.
- A confidential document's title is never shown unless
  `BRAIN_UI_SERVE_CONFIDENTIAL_TITLES` is on: the panel says the title is withheld
  and offers no link. It never puts back the title you typed.
- On a `--read-only`, `--host` or `--lan` server the tab is disabled and names the
  reason. Keyboard-only use, both themes and reduced motion (a still progress
  bar) are covered by two new browser suites, `tests/test_ui_browser_ingest.py`
  and `tests/test_ui_browser_ingest_lifecycle.py`.

### Added — MCP `brain_related` and `brain_explain`

Two read-only MCP tools give an agent what `brain ui` and `brain explain` already
show a person (roadmap ticket RM-12).

- `brain_related(id, limit=10, include_confidential=false)` returns the documents
  related to one document, best first: the same ranking, in the same order, as
  `brain ui`'s related-notes panel. Each row is `{id, title, vault_path, source,
  score, snippet}`, and the cosine floor used is echoed as `vector_sim_floor`.
  `limit` may not exceed 20. An empty list means no candidate cleared the
  ranking floors; on a brain of under about 40 documents that often happens
  even when similar documents exist (backlog BL-16).
- `brain_explain(query, limit=10, source, tag, since_days,
  include_confidential=false)` returns, for each result, the same `explain`
  object `brain explain --json` prints (FTS and vector ranks, each leg's RRF
  contribution, the recency boost, the best chunk, the filters applied), without
  snippets. It carries the `fallback*` and `stages` keys `brain_search` does.
  `limit` may not exceed `BRAIN_SEARCH_MAX_LIMIT`, and `since_days` must be at
  least 1.
- Both leave confidential documents out unless `include_confidential` is true,
  like every MCP retrieval tool. `brain_related` also refuses (`INVALID_PARAMS`)
  to list the neighbours of a confidential document without that opt-in, because
  that list would describe what is withheld.
- They are the first tools in `src/brain/mcp_tools/`, so `mcp_server.py` did not
  grow. `brain explain --json` now builds its `explain` object with the
  projection the MCP tool uses; its output is unchanged.

### Added — the Ingest tab's backend: background jobs and paste ingest

`brain ui` can now ingest pasted text over HTTP (roadmap ticket RM-10, phase 1 of
the Ingest tab design). The browser panel is the next ticket, RM-11.

- `POST /api/ingest/paste` takes a title, a body, tags, a content type (`note` or
  `transcript`), a sensitivity (`normal` or `confidential`) and `enrich`. It
  answers 202 with a job. The document is an ordinary ingested-tier document from
  source `manual`, written through the same pipeline as `brain ingest*`. It is
  deduplicated by content: pasting the same body again reports "skipped" with the
  existing document's id. It never syncs the graph; the vault watcher does that.
- `GET /api/jobs`, `GET /api/jobs/{id}?after=<seq>` and
  `POST /api/jobs/{id}/cancel` let a client poll a job's progress and cancel it.
  A cancel accepted before writing starts always writes nothing. Once writing
  has started, cancel answers 409. A result whose document is confidential has
  its title, vault path and document id withheld unless
  `BRAIN_UI_SERVE_CONFIDENTIAL_TITLES` is on, the same rule the tree follows. That covers a paste that lands, as a
  duplicate, on an existing confidential document. The job list carries no
  results at all.
- `GET /api/ingest/config` says whether this server may ingest and why not, and
  `GET /api/health` gains `ingest_enabled`. Ingest is offered only on a loopback,
  writable server: `--read-only` refuses it, and so does any `--host` / `--lan`
  bind (403 `ingest_requires_loopback`).
- Jobs run one at a time on a background thread, with at most four waiting.
  They are kept in memory only: after a restart, re-submitting is always safe,
  because identical content is a no-op. Paste bodies are capped at 2 MiB, and
  the cap is enforced while the request streams in.
- `brain.ingest.outcome.classify` is now the one place that turns an ingest
  result into "ingested / updated / skipped / empty / mirror repaired". The
  CLI's wording is unchanged.

### Added — one search pipeline for every search surface

`brain search`, `brain explain`, MCP `brain_search`, `brain ui`'s search,
`brain recall` and the retrieval behind `brain ask` now all search through one
function, `brain.search_pipeline.run_search` (roadmap ticket RM-09). It runs the
search, the text-only fallback, and then any configured ranking stages, in that
order, so a later stage (a reranker, a document-level leg) is wired in one place
and reaches every surface at once. No stage ships yet, so results are unchanged.
`brain search --json --meta` and MCP `brain_search` gain one always-present key,
`stages`, after the four `fallback*` keys: `[]` today, and one
`{name, applied, skipped_reason, ms}` object per stage once one is configured. A
stage that fails is reported as skipped (class name only) and costs that stage,
never the search. The bare `--json` list, `brain explain --json` and the
`brain ui` response are unchanged. A new test fails if any other module calls
the search directly.

### Added — feature settings leaves, where new knobs go

New configuration knobs now live in small per-feature modules under
`brain.settings` instead of `config.py`, which is over the 800-line ceiling
(roadmap ticket RM-08). A leaf is a frozen dataclass and one loader that reads
`os.environ` after `Config.load()` has published the `.env` chain into it, so
a leaf knob is set in the same `.env` files as every other knob. The shared
parsers in `brain.settings._env` (`env_bool`, `env_choice`, `env_int`,
`env_float`, `env_str`) treat an unset or blank variable as the default, and
refuse a bad value with a `ConfigError` that names the variable and never quotes
the value, so a secret cannot leak through an error message. No existing knob
moved, and nothing changes for any current setting. How to add a knob is in
`docs/configuration.md`, "Adding a knob: feature settings leaves".

### Added — an extractor registry, and one definition of the source kinds

File extractors now register in a new leaf module, `brain.ingest.dispatch`,
instead of a table inside `ingest/__init__.py`, which is over the 800-line
ceiling (roadmap ticket RM-07). An `ExtractorSpec` names its extensions, loads
its extractor and its parser's error types lazily, and can stay out of
`brain ingest-dir`'s default walk (`in_directory_walks=False`), so a later image
or audio extractor does not change what an existing `ingest-dir` run picks up.
`brain.ingest` still exports `extract_path` and `supported_extensions`.
`brain.vault.links` now re-exports `brain.source_kinds.VALID_SOURCE_KINDS`
instead of keeping its own copy, so a new source kind is defined in one place.
Nothing changes for any existing file type or source kind: the same five
extensions map to the same four extractors, in the same order, with the same
error messages. How to add either is in `CONTRIBUTING.md`, "Adding a file
extractor or a source kind".

### Fixed — `ingest_document`'s docstring says when the summary is written

It said the auto-summary was written "inside the same transaction". It has run
after the commit, as its own autocommit `UPDATE`, since Wave perf-T3 (backlog
BL-12). Documentation only.

### Added — registration seams for new CLI commands and MCP tools

New commands and MCP tools can now be added without editing `cli.py` or
`mcp_server.py`, both of which are over the 800-line ceiling (roadmap ticket
RM-06; the smallest scope of backlog BL-2, whose full split is RM-48). A new
command module adds one entry to `cli_registry.EXTENSION_REGISTRARS`, which
`cli.py` runs once after its last built-in registration. A new MCP tool is a
module in the new `brain.mcp_tools` package: it receives the server's helpers
as a `ToolContext` through `register(app, ctx)` instead of importing
`brain.mcp_server`, and a module refuses to be bound to a second, different
context. `python -m brain.mcp_server` now serves the imported module, so an
extension tool reads the state `main()` set. No command or tool is added,
renamed or changed: the CLI command tree (110 command paths, with their options)
and the MCP tool list (42 tools, with their schemas) are identical before and
after. How to add either is in `CONTRIBUTING.md`, "Adding a command or an MCP
tool".

### Added — the offline test resolves every CSS `url()` in `brain ui`

A new test module, `tests/test_ui_static_css_urls.py`, checks every `url()` in
every shipped stylesheet, as `tests/test_ui_static_assets.py` already checked
`index.html`'s `href`/`src` (roadmap ticket RM-05, backlog BL-3). The test
fails, naming the stylesheet and the target, when a target does not exist, is
empty or query-only (has no path), names a directory, leaves `static/` (through
`..`, a root path outside `/static/`, another origin or a symlink), or names a
file that no `package-data` glob ships. `url()`s inside comments are ignored,
`data:` and `#fragment` targets pass (including a `data:` SVG that nests its own
`url(%23id)`), and a `url(` the test cannot parse fails instead of going
unchecked. Test only: no `brain` command changes.

### Added — CI fails when the file-size ceiling table and the tree disagree

`scripts/check_ceiling_table.py` compares CLAUDE.md's file-size ceiling table
with the modules under `src/brain/` that are over 800 lines (roadmap ticket
RM-04, backlog BL-1). It exits 1, naming the file and what to do, when a file
crosses 800 lines without a row, when a row's file is deleted or back under the
ceiling, or when a row is malformed (no Lines cell, a Lines cell without
`wc -l src/brain/<path>` or naming the wrong file, a duplicate row); it exits 2
when the table's header row is missing or appears more than once, or when
`CLAUDE.md` or `src/brain/` is missing. It runs as a step in `ci.yml`'s `lint`
job and in `bin/brain-ci`'s lint stage, and `tests/test_bin_brain_ci.py` now
fails when a lint step exists in one of the two and not the other. Development
tooling only: no `brain` command changes.

### Changed — `brain ui` search falls back to text-only matching, with a notice

When the query embedding cannot be computed, the Notes tab in `brain ui` now
shows full-text matches instead of an error, with a notice above the results
saying they are text-only and why (by failure class only), and the meta line
still reads `fts-only` (roadmap ticket RM-03). `GET /api/search` answers 200
with the four always-present `fallback*` keys `brain search --json --meta` and
MCP `brain_search` carry (`null` on a normal search); it used to answer `503
embedding_unavailable`. The next search retries the embedder, and the page size
is the same with and without a fallback.

### Changed — `brain ask` answers from text-only retrieval when the embedder is down

`brain ask` and MCP `brain_ask` no longer fail when the query embedding cannot
be computed: they retrieve through the same text-only fallback `brain search`
uses, and still answer (roadmap ticket RM-02). The answer text is never edited.
The CLI prints `Retrieval: text-only (semantic ranking unavailable)` under it
and the one-line notice on stderr (exit code 0). `--json` and `brain_ask` carry
the four always-present `fallback*` keys (`null` on a normal run), separate
from `fallback_used`, which still means the planning loop was skipped or degraded.
`brain eval --answer` does not fall back: an embed failure still stops it with
exit 1, as in every `brain eval` mode.

Fixed in the same change: every other `ask` failure is now one fixed
`ask: <sentence>` line and exit 1 (MCP: `INTERNAL_ERROR` with the same
sentence). Ollama down, a prompt over the chat model's context window, an answer
cut off at its output budget, a synthesis error and a graph-leg failure each get
their own sentence. None of them prints the exception's message any more (the
old CLI text did), and a graph mode's own embed failure, which used to escape
as a traceback, is mapped too.

### Changed — `brain recall` falls back to text-only when the embedder is down

`brain recall` and MCP `brain_recall` no longer fail when the query embedding
cannot be computed: they pack passages from full-text matching alone, through
the same fallback `brain search` uses (roadmap ticket RM-01). The context
block's header ends `, text-only`, so an agent pasting the block can see the
ranking was lexical only. The CLI also prints the one-line notice on stderr
(exit code 0). `--json` and `brain_recall` carry the four always-present
`fallback*` keys (`null` on a normal run). A database error still fails as
before.

Fixed in the same change: the whole block now honours `--budget` for a long
query too. The header echoes the query, and the fixed reserve held back for it
could not cover a long one. The query the header echoes is now cut to 16 tokens,
with a trailing `…`. The JSON `query` field keeps the full text, and a shorter
query is echoed exactly as before.

### Changed — search falls back to text-only when the embedder is down

`brain search`, `brain explain` and MCP `brain_search` no longer fail when the
query embedding cannot be computed (Ollama down, a timeout, a Voyage error, a
model not pulled, a bad API key). They answer from full-text matching alone and
say so: a one-line stderr notice on the CLI (exit code 0), and four new,
always-present keys on `brain search --json --meta` and `brain_search` —
`fallback` (`"fts_only"` or `null`), `fallback_reason` (the failure's class,
never its message), `fallback_transient` and `fallback_note`. A permanent
failure falls back too; its notice says a retry will not fix it and points at
`brain doctor`, except for a query longer than the embedder's context window
(`OllamaEmbedContextOverflow`), whose notice says to shorten the query.
Non-embedding errors (a database failure) still fail as before. The bare
`brain search --json` list keeps its shape. `brain eval` does **not** fall
back, so its degraded-run semantics are unchanged. `brain ui` is unchanged
too (rulings and follow-ups in
`docs/plans/2026-10-23-search-fts-fallback.md`); `brain recall` and `brain ask`
now fall back as well (entries above).

### Removed — the Quartz wiki (wiki-to-ui phase 9, R3)

`brain ui` is the reading surface; the rendered Quartz wiki, dormant since the
previous release, is deleted. The vault is untouched and still readable in
Obsidian or any editor, which is also what to use while Postgres is down (the
wiki-as-fallback option, RA-8, was declined).

- **Commands removed:** `brain vault render`, `brain wiki install`,
  `brain setup --skip-wiki` / `--wiki-port` (the `full` profile no longer offers
  a wiki or preflights Caddy/Quartz), `brain-rebuild --only quartz` and
  `--clean-cache` (both now exit 2; `--wiki-only` still exits 2 and names
  `--only mirror`), and `brain-monitor probe`.
- **`brain-up` no longer builds, serves or opens a wiki.** `BRAIN_WIKI_BUILD`,
  `BRAIN_OPEN_BROWSER`, `BRAIN_NO_OVERLAY`, `BRAIN_WIKI_PORT`,
  `BRAIN_WIKI_KEEP_BUILDS`, `BRAIN_WIKI_RELOAD` and `BRAIN_WIKI_BUILD_TIMEOUT_S`
  are no longer read. `brain-status` and `brain-monitor` report only the
  vault-sync watcher. `brain doctor` drops its `wiki build` and `quartz/npx`
  lines; a non-zero daemon exit is now reported the same way whatever its code.
- **Unchanged:** the vault mirror (`brain-rebuild --only mirror`), the People
  Hub pages, `brain vault relink-derived`, `brain daily`, `brain brief --wiki`
  (it writes to `<vault>/daily/`), and the `com.brain.watcher` /
  `com.brain.brief` daemons. `brain-install-launchd` still removes a leftover
  `com.brain.build`, and `brain doctor` still warns while one is installed.
- **Leftovers you can delete by hand.** Nothing on your machine is removed for
  you: `<vault>/.quartz/` (the Quartz workspace and its builds),
  `$BRAIN_HOME/Caddyfile` and any `caddy` you started to serve it, and
  `$BRAIN_HOME/build/`. The vault watcher keeps skipping `.quartz/` until it is
  gone, and `brain backup` leaves it out (see Fixed).

### Changed — the brain sizes its own Ollama context window

- **Every Ollama chat call now sends `options.num_ctx`** (new knob
  `BRAIN_OLLAMA_NUM_CTX`, default `8192`) instead of inheriting the server's
  `OLLAMA_CONTEXT_LENGTH`. On a server tuned to 65536, each brain-loaded
  `llama3.1:8b` runner used to allocate a 4,352 MiB (~4.25 GiB) KV cache
  (q8_0); at 8192 it is 544 MiB, **3,808 MiB (~3.7 GiB) less wired memory**,
  for prompts that never
  exceeded ~4k tokens. Embeddings have their own window (next section).
- **The first brain call after upgrading reloads the resident chat model once.**
  Another tool that uses the same model without its own `num_ctx` reloads it
  back, so the two alternate reloads while both are active.
- **A prompt that does not fit is now an error, never a silent truncation.**
  The brain sends `truncate: false` / `shift: false`, so an over-window prompt
  raises `OllamaContextOverflow`. With `BRAIN_OLLAMA_NUM_CTX` unset, the window
  grows past 8192 only as far as a raised `BRAIN_ENRICH_MAX_INPUT_TOKENS` /
  `BRAIN_AUDIO_MAX_INPUT_TOKENS` needs. An explicit value too small for those
  caps or the GraphRAG extract chunk fails at startup, naming the knob to raise.

### Changed — the embedder sizes its own Ollama context window

- **Every Ollama `/api/embed` call now sends `options.num_ctx`** (a new knob,
  `BRAIN_OLLAMA_EMBED_NUM_CTX`, default `2048`) and `truncate: false`. Before,
  the embedder inherited the server's `OLLAMA_CONTEXT_LENGTH`. The knob is
  separate from `BRAIN_OLLAMA_NUM_CTX` because the embedder is a different
  model with its own runner.
- **The default `arctic` backend loses no capacity and saves no memory.**
  It is a non-causal model with no KV cache, and `2048` is already its
  effective per-input limit, because Ollama's embedding batch size is 2048.
- **`qwen3` gains the most.** On a server whose `OLLAMA_CONTEXT_LENGTH` is
  ≥ 40,960, qwen3-embedding:8b used to load at its trained 40,960 window, a
  q8_0 KV cache of about 3 GiB. At `2048` the cache is about 153 MiB.
- **An input that does not fit is now an error, never a silent prefix.** The
  brain raises `OllamaEmbedContextOverflow`, which is an `OllamaEmbedError`, so
  existing handlers still catch it. The message names the knob. `brain eval`
  treats it as permanent: the run stops with exit `1` and that message instead
  of scoring the query `0.0` (see Fixed). Every stored
  chunk fits at `2048`: the measured maximum is 1,689 model tokens. A value
  below `1400` (the 700-token chunk ceiling ×2) fails at startup.
- **The first embed after upgrading reloads the embedding model once.** That
  takes seconds for arctic. Stored vectors are unchanged, so no re-embed is
  needed.

### Changed — the wiki is dormant (R2)

- **The next `brain-up` after upgrading removes the `com.brain.build`
  LaunchAgent.** `brain-up` runs `brain-install-launchd` on every start, and it
  now installs only `com.brain.watcher` (vault sync) and `com.brain.brief`,
  booting out and deleting a leftover `com.brain.build`. Nothing rebuilds the
  wiki in the background any more; Caddy keeps serving its last build.
  **The way back:** `brain-rebuild --only quartz` rebuilds the wiki once, and
  `BRAIN_WIKI_BUILD=1 brain-up` runs the old overlay + cold-start build. To get
  the rebuild daemon itself back, run `brain wiki install`, then
  `brain-install-launchd` from a release before this one. This release's next
  `brain-up` removes it again, so keeping the daemon means staying on the
  earlier release; on this release, rebuild on request with
  `brain-rebuild --only quartz`.
- **`brain-rebuild`:** the `wiki` stage is split. `mirror` (vault export,
  sync-summaries, prune-orphans) runs by default; the Quartz overlay and build
  are the opt-in `quartz` stage (`--only quartz`). `--wiki-only` is removed (it
  exits 2 and names `--only mirror` / `--only quartz`), and `--clean-cache` now
  requires `--only quartz`.
- **`brain-up`** builds the wiki only with `BRAIN_WIKI_BUILD=1`. Its banner and
  `brain-status` say the wiki is dormant, and `brain-monitor probe` explains why
  there is no rebuild to time.
- **`brain setup`** offers the launchd daemons whether or not the wiki is
  installed, since they are the vault-sync watcher and the daily brief. The
  offer is still default-No interactively and never made under
  `--non-interactive`. Setup no longer installs the `_brain-build-fg` shim.
- **`brain doctor`:**
  - the `wiki build` line reports the wiki dormant and never fails on its age
    (it used to FAIL after 3 days);
  - a new `vault watcher` line warns when the vault-sync watcher is not
    installed (macOS) or not running (elsewhere), because external edits will
    not reach search until `brain vault sync`. Off macOS, a process list that
    cannot be read (`ps` failed) is a separate "status unknown" warning, not
    "not running", and its remedy is to check with `ps` and start
    `brain vault sync --watch` only if none is running — the watcher may be
    up, and nothing stops a second one from starting;
  - a new `retired daemon` line warns while a `com.brain.build` plist is still
    installed.
- **`brain ui`:** the Publish tab is gone.

### Changed — `brain ui` is the reading surface; the wiki is demoted

- **`brain-up` no longer opens the wiki in a browser.** `BRAIN_OPEN_BROWSER`
  now defaults to `0` (it was `1`); set it to `1` to get the old behaviour.
  The banner leads with `read: brain ui`, and the wiki line is labelled legacy.
  The wiki kept building and serving — nothing was removed. (R2, above, then
  made it dormant.)
- **`brain setup`'s closing report** names `brain ui` ahead of the legacy wiki
  URL, and the MCP `brain_capture` description points at the `brain ui` tree
  instead of the Quartz UI.

### Added

- **`brain ui` reports the vault-sync watcher in its top bar.** When
  `brain vault sync --watch` is not running it says "Watcher not running —
  external edits will not appear in search" ("Watcher off" on a narrow
  screen), and "Watcher status unknown" when the process list cannot be read.
  It says nothing while the watcher runs. The page asks
  `GET /api/watcher` — one enum, no process details, behind the same token
  and Host checks as every other `/api/` route — at load, every minute while the tab
  is visible, and when you return to it. On macOS it can differ from
  `brain doctor`, which checks the `com.brain.watcher` plist rather than the
  process; see `docs/vault-and-wiki.md`.
- **`brain ui --lan`** — read from a phone or tablet on the same network. It
  binds this machine's LAN address and uses `--token` if given, otherwise mints
  one, then prints the URL to open. It cannot be combined with `--host`, and
  `brain ui` still never binds a non-loopback address without a token. Guide:
  `docs/guides/brain-ui-on-your-phone.md`.
- **A startup notice on wildcard binds** (`--host 0.0.0.0` or `::`): a browser
  on another device is refused, because a wildcard bind accepts only loopback
  Host names. The notice also says the token, not the bind, keeps other
  clients out: a program can send a loopback Host header by hand. The docs
  previously recommended `--host 0.0.0.0 --token` for remote reading, which
  never worked from another device's browser.
- **`--host` is judged by the address it will actually bind**, not by how it
  is spelled or named. An IP address is checked numerically (no DNS); a
  hostname is resolved ONCE, judged by EVERY address it resolves to, and the
  server binds exactly those addresses — the name is never looked up again,
  so a second DNS answer cannot move the bind away from what was judged. Any
  unspecified address makes it a wildcard (with the notice, and the URL of the
  wildcard's own loopback). `localhost` is the only loopback NAME, and only
  when every address it resolves to is loopback — so a name that points at
  `0.0.0.0` gets the notice, `localhost` mapped elsewhere needs a token like
  any other bind, and any OTHER name needs a token even when it resolves to
  `127.0.0.1` (`127.0.0.1.nip.io`, `ip6-localhost`, `localhost.` with its
  trailing dot): whoever controls that name's DNS could re-point it at the
  server and pass its Host check. Every spelling of the wildcard gets the
  notice and every loopback address literal is loopback (`127.0.0.2` and
  `::1` included).
  Spellings that bound something unexpected are refused, each with a usage
  error that says why:
  - an empty value, or leading/trailing whitespace: asyncio bound `0.0.0.0`
    and `::` together for `""`, with no notice;
  - any IPv6 zone (`%…`), link-local included: a browser cannot open a zoned
    URL, and an empty zone (`::%`) was read as the wildcard `::`;
  - a numeric spelling the system reads differently from its canonical form,
    such as `0`, `127.1` and `010.0.0.1`. The system reads `0` as `0.0.0.0`,
    and platforms disagree on `010.0.0.1` (8.0.0.1 or 10.0.0.1). The error
    names what the system would have bound;
  - an IPv4-mapped address such as `::ffff:127.0.0.1`, which the IPv6-only
    socket cannot bind;
  - a link-local IPv6 address without a zone (`fe80::1`): it binds only with
    a zone, and zones are refused;
  - a non-ASCII value (`localhoſt`, the Kelvin sign), and a name with an empty
    or over-long label (`.`, `a..b`, 64 characters), which escaped as a raw
    traceback;
  - anything that is neither an address nor a hostname, such as
    `127.0.0.1:8080`, `http://127.0.0.1` or `0.0.0.0/0` (a port goes in
    `--port`);
  - brackets that are unbalanced, repeated, or around anything but an IPv6
    literal: `[::1` used to fail later as "port already in use", and
    `[127.0.0.1]` is not URL syntax.
  This class of bug was first reported as closed after review round 8; it was
  not, because each fix refused one more SPELLING. Classifying by the resolved
  address closes it.
- **`brain eval` golden-corpus entries can pin `after:` / `before:` dates**
  (`YYYY-MM-DD`) in place of `since_days:`. They are `hybrid_search`'s own
  bounds on `coalesce(sent_at, ingested_at)`: `after` inclusive, `before`
  exclusive, both at UTC midnight. A `since_days` window moves with the clock,
  so a `recency` query drifted whenever a competing document was ingested (a
  daily brief, on most days) and `--fail-below` exited 3 with no change to
  search; a closed range in the past does not move. `load_corpus` refuses
  `after` without `before`, `after >= before`, a value that is not a plain
  date, and either bound mixed with `since_days`. Existing corpora keep
  `since_days` until you convert them, and converting one needs a baseline
  re-record. How to choose the dates: `tests/eval/baselines/README.md` (2).

### Fixed — the `full` profile pulled the old AGE image

- **`brain setup --profile full` named the AGE image tag `pgv0.8.2`.** The
  0.3.0 bump moved the image to `pgvector/pgvector:0.8.6-pg16` but left the
  old tag in the compose template that `brain setup` renders into
  `$BRAIN_HOME/docker-compose.yml`. That tag still exists on GHCR, so a full
  install pulled the 0.8.2 image. If the pull failed, the local build compiled
  0.8.6 and labelled it `pgv0.8.2`. The template now names
  `pg16-v1.5.0-rc0-pgv1.0.0`, matching the Dockerfile. `bin/brain-graphrag-gif`
  had the same stale tag and is fixed too.
- **What this does to an existing full install.** Nothing changes until you
  re-run `brain setup --profile full`. Run it with the stack stopped: while
  Postgres is up, the port preflight stops setup before it writes anything.
  The re-run rewrites `$BRAIN_HOME/docker-compose.yml`, then runs
  `docker compose pull` and `up -d` itself. So in that same run it pulls the
  1.0.0 image and recreates the Postgres container. The major version stays
  PostgreSQL 16. Check collation compatibility before reusing the data directory. The `vector`
  extension in each database keeps its installed version until you run
  `ALTER EXTENSION vector UPDATE;` there. Check with
  `SELECT extversion FROM pg_extension WHERE extname = 'vector';`.
- This supersedes the 0.3.0 note that "existing local deployments keep running
  their current image until you rebuild deliberately". It still holds for a
  deployment whose compose file `brain setup` does not render, such as a
  repo-root `docker-compose.override.yml`.

### Fixed

- **`brain backup` archived the leftover Quartz workspace.** Every full backup
  carried `<vault>/.quartz/`, the deleted wiki's `node_modules`, builds and
  cache, which on an upgraded vault is about 11 GB that nothing reads.
  `brain restore` paid that cost twice, because it takes a pre-restore backup
  first. The backup now leaves out `<vault>/.quartz/` without walking into it,
  and says so in its report. It skips only that top-level directory: other
  dotted directories, such as `.obsidian/` and a vault `.git/`, are user data
  and are still backed up. `vault_file_count` counts what the archive holds.
  A restore still renames the existing vault aside whole, so a `.quartz/` on
  disk moves with it and is never deleted.
- **`brain-up` repointed the background daemons at `~/brain-vault`.**
  `brain-install-launchd`, which every `brain-up` runs, wrote the launchd
  plists with `~/brain-vault` no matter what vault was configured. It ignored
  both an exported `BRAIN_VAULT_PATH` and the one in `$BRAIN_HOME/.env`. So an
  install with a custom vault got correct daemons from `brain setup`, and the
  next `brain-up` switched the vault-sync watcher and the daily brief to the
  default. It now resolves the vault the way `brain setup` does: an exported
  `BRAIN_VAULT_PATH`, then `$BRAIN_HOME/.env`, then `~/brain-vault`.
- **`BRAIN_MCP_LOG_LEVEL` was ignored when set in a `.env`.** `brain-mcp`
  configured logging before it loaded the config, and loading the config is
  what applies the `.env` files. So the knob worked only from the real process
  environment, such as Claude Desktop's `env` block, and never from the repo
  `.env` or `$BRAIN_HOME/.env`. The config now loads first. A value in the
  process environment still beats the `.env`. A missing `DATABASE_URL` still
  stops the server with the same error on stderr.
- **Re-running `brain setup` ignored `BRAIN_VAULT_PATH` and `VOYAGE_API_KEY`
  in an existing `$BRAIN_HOME/.env`.** Setup read both from the process
  environment only. Without `--vault`, a re-run fell back to `~/brain-vault`
  and used it for the wiki install and the launchd daemons, even though the
  `.env` named another vault. With `--embedder voyage` it refused under
  `--non-interactive`, or asked for the key again and added a second copy to
  the `.env`. Setup now falls back to `$BRAIN_HOME/.env` for both. `--vault`
  and a value in the process environment still win. This also applies to
  `--reset` without `--vault`: the fresh config keeps the vault the old `.env`
  named, because reset deletes `$BRAIN_HOME` but never the vault.
- **`brain eval --record-baseline` could save a poisoned baseline and exit 0.**
  When a query's embed call failed (an Ollama timeout while another process
  held a large model), the runner scored that query `0.0` and carried on, and
  recording wrote the `0.0` as a real score. Every later `--fail-below` run
  would then have compared against it. Such a row is now marked `degraded`, and
  recording refuses: it writes nothing, leaves any existing baseline untouched,
  names how many queries were degraded (not which), and exits `1`. Under
  `--diff`, degraded queries the baseline also has are left out of the deltas
  and listed as `degraded_queries`. `--fail-below` exits `1` instead of judging
  a diff with any `degraded_queries`, because a fully degraded run would
  otherwise compare nothing and pass. Every run with a degraded query warns on
  stderr with the count, and ad-hoc runs still exit `0`. Exit codes
  `1`/`2`/`3` keep their meanings. See `tests/eval/baselines/README.md`.
- **`brain eval` under `BRAIN_EMBEDDER=voyage` lost the whole run to one rate
  limit.** The degraded-row tolerance above caught only Ollama's embed error, so
  a Voyage timeout, rate limit or 5xx escaped as a traceback. Each backend now
  marks its embed failures *transient* (a timeout, a dropped connection, HTTP
  408/429/5xx) or *permanent*, and a transient failure on any backend degrades
  its row and gets the same recording and `--fail-below` refusals.
- **`brain eval` treated a missing Ollama model like a timeout.** An HTTP 404
  (model not pulled) degraded every row, exited `0` and advised a retry. A
  permanent embed failure — a model not pulled, a bad Voyage API key, an
  unusable response — now stops the run with exit `1` and a message naming the
  error, before any report or baseline is written.
- **`brain eval --answer` printed a traceback when the embedder failed.** It
  now exits `1` with a one-line message, as it already did when the chat model
  was unavailable.
- **A tokened `brain ui` opened a page that could not load anything.** The
  opened URL lacked the `#t=` fragment, and the panel printed it only for
  non-loopback binds. Both now carry the token, percent-encoded — a `%` in a
  token used to stop the page from booting.
- **`brain ui --host ::` refused every request**, its own machine's included,
  and died at startup with "no free port found": the port probe was IPv4-only,
  and the IPv6 wildcard's Host allowlist held a value no browser sends. `::`
  now gets the same loopback-only Host allowlist as `0.0.0.0` and serves
  `http://[::1]:<port>/`. It stays IPv6-only, so IPv4 clients — including
  `127.0.0.1` — cannot connect to it. `--host [::]` and `--host [::1]` now bind
  instead of failing in `getaddrinfo`.
- **A wildcard bind printed and opened `http://0.0.0.0:<port>/`** (refused with
  400) and expected a write Origin no browser sends. It now prints and opens
  the loopback URL, and accepts writes from it.
- **`brain ui --host <an IPv6 address>` works.** Before, the port probe was
  IPv4-only and refused the bind; an IPv6 address now gets a Host allowlist in
  the bracketed, canonical form the browser sends (`[fd00::5]`), so its own URL
  is served and every other Host is refused. Non-canonical spellings such as
  `0:0:0:0:0:0:0:1` are normalised (that one is loopback).
- **A non-ASCII `--token` made every API call fail with 500**
  (`secrets.compare_digest` raises on a non-ASCII string). `brain ui` now
  refuses a token that is not printable ASCII, or that has leading or trailing
  whitespace, with a usage error; the server also compares the token as bytes.
- **A host without IPv6 support** no longer prints a traceback for
  `--host ::`; it exits with a message naming the missing address family.
- **Every bind failure was reported as a busy port.** `brain ui` said "port
  … already in use" or "no free port found" whatever the cause. Now only a
  port in use is busy: an address this machine does not own, a name that does
  not resolve, and a privileged port below 1024 each get their own message.
- **The free port could be taken before the server bound it.** `brain ui`
  probed the port, released it, and let the server bind it again; another
  process could take it in between. The check is now the bind: the sockets it
  opens are the ones served, and a port in use is reported by `brain ui`
  itself rather than by the web server's startup error.
- **A wildcard bind could hand the token to another program.** On macOS,
  `brain ui --host 0.0.0.0` (or `::`) bound its port even when another
  program already listened on that port's loopback address, and the
  loopback URL it printed and opened — token included — reached that
  program instead — and a program could take that loopback port after
  `brain ui` had bound it, too. A wildcard bind no longer shares its port in
  either order: it will not bind over another program's loopback listener
  (`brain ui` moves to the next free port, or with `--no-auto-port` says the
  port is in use), and it also holds its own loopback address, so nothing can
  bind there afterwards — except in the instant between those two binds, a
  window of microseconds that remains open. One side effect, on every
  platform: restarting a wildcard bind while the last run's connections are
  still closing may land on the next port.
- **`brain ui --port` outside 1–65535 printed a traceback**, as did an
  auto-port search walking past 65535; `--port 0` bound a different random
  port on each address. Each is now a usage error, and the search stops at
  65535 with a message.
- **`brain ui --host LOCALHOST` refused its own URL with 400** — as did any
  mixed-case hostname. A browser lower-cases the host it sends and the Host
  check is case-sensitive, so the allowlist and URL kept a spelling no browser
  uses. Hostnames are now lower-cased at the CLI.
- **A golden-corpus `since_days` could run a window other than the one
  written.** `brain eval` converted it with `int()`, so `true` ran as 1 day and
  `40.7` and `'40'` as 40; `0` passed through as no window at all, and a
  negative value as a window starting in the future. `since_days` must now be
  a positive integer. **A corpus carrying `true`, `40.7`, `'40'`, `0` or a
  negative value now exits 1** with the query number, instead of loading.
  `forty` and `[40]`, which used to escape as a traceback, exit 1 the same way.
- **An unquoted impossible date anywhere in a golden corpus crashed
  `brain eval` with a traceback.** PyYAML builds an unquoted `2026-02-30` as a
  date inside `yaml.safe_load`, in any field (`notes:` included), and raises a
  bare `ValueError` that `load_corpus` did not catch. It now exits 1 with a
  corpus parse error naming the file. A quoted `"2026-02-30"` stays a string
  and, in `after:` / `before:`, is refused as not a calendar date.
- **Related documents missed candidates by meaning.** The vector half of the
  related-docs ranking (the `brain ui` related panel and `related.json`) asked
  the index for 50 nearest chunks and got at most 40. Draft, vault-less and
  confidential chunks were dropped only after that, so they used up slots. On a
  21k-chunk corpus that left 25–39 candidates where 50 existed. It now runs the
  same scoped HNSW scan as `brain search`'s vector leg and filters before
  counting, and it found all 50 for every document sampled. Related lists can
  change, mostly in their lower half.
- **`brain connect` embedding scores were documented as exact and were not.**
  The nearest-neighbour scan ran at pgvector's default `ef_search` of 40 and
  agreed with an exhaustive scan for 106 of 200 sampled documents. It now runs
  at 1000 (199 of 200), and a scan that comes back short falls back to the
  exhaustive query rather than being taken as complete. Suggestions from the
  next `brain connect refresh` can differ, mostly near the tail.

### Dependencies

- **`starlette>=1.7`** (was `>=0.47`). Earlier releases parse the IPv6 Host
  `[::1]:8765` as `[` and refuse it, which breaks `brain ui --host ::`.
  Measured: 1.6.0 fails the two `::` security tests; 1.7.0 and 1.8.0 pass.

## [0.3.0] - 2026-08-07

### Fixed — configuration resolution and the background daemons

- **`brain` now works from any directory.** Configuration is resolved through a
  dotenv chain whose last link is `$BRAIN_HOME/.env`, but nothing ever created
  that file, so a `brain` invoked outside the source checkout found no
  configuration at all. `brain setup` and `brain init` now provision it: a real
  file on a fresh install, or — in a development checkout — a symlink to the
  repository's `.env`, so credentials are not duplicated onto disk twice and
  cannot drift. Both paths are idempotent and never clobber an existing file.
- **The error message named the wrong cause.** A missing configuration file
  reported `DATABASE_URL is not set (see .env.example)`, which sends people to
  debug a database that is working fine. It now prints every path that was
  searched with its resolution state, distinguishes "no configuration found"
  from "configuration loaded but this key is absent", and reports a dangling
  symlink as such rather than as a missing file.
- **The launchd daemons failed silently for twelve days.** launchd starts agents
  with a minimal environment and no useful working directory, so all three hit
  the same dead configuration chain. The generated property lists now export
  `BRAIN_HOME` and set an explicit `WorkingDirectory`, and the daemon entry
  points resolve configuration explicitly rather than inheriting it. The
  interpreter the plists pin is now overridable via `BRAIN_PY`, matching the
  contract `brain.bin._launcher` already documented.
- **The daemons opt out of the working-directory `.env` walk-up**
  (`BRAIN_IGNORE_CWD_DOTENV`). That leg climbs to the filesystem root, so a
  stray `.env` in any ancestor directory could silently repoint a daemon at a
  different database. The walk-up remains the default for interactive use.
- **A failed configuration load no longer publishes a stale wiki.** The build
  caught the failure, logged a warning, and carried on — republishing from the
  vault mirror with no database refresh, so the site looked healthy while
  serving twelve-day-old content. It now aborts before the blue/green swap, so
  the last good build stays live, and exits with a distinct status (`3`) meaning
  "misconfigured, a human must act" as opposed to `1`, "the build broke, a retry
  may help". The watcher logs such faults once rather than per file event.
- **Log files are now size-capped.** A crash-looping watcher produced a 496 MB
  error log with no rotation of any kind; on a smaller disk that fills the
  volume. Rotation covers the standard-error path that launchd writes to
  directly, not only Python's logging handlers.

### Fixed — `brain doctor` can now see the failure it missed

- Three new checks, all of which stayed silent through the outage above: whether
  `$BRAIN_HOME/.env` resolves *and* loads (distinguishing missing, unreadable,
  dangling-symlink and present-but-incomplete); whether each installed LaunchAgent
  is loaded and last exited zero; and whether the newest *completed* wiki build is
  recent. A signal-killed daemon that also left the wiki stale is reported as a
  failure rather than a routine restart, and these conditions move the exit code
  instead of printing a red line and exiting `0`. A fourth check warns when the
  daemons and the CLI import different installations of the package.
- **`chunks stats` reported a row count three orders of magnitude wrong.** It
  read `pg_stat_user_tables`, whose counters PostgreSQL discards on crash
  recovery, and so announced "never analyzed" for a table whose planner
  statistics were present and current. It now reads the crash-durable catalogs.
- **The vault-drift remedy could destroy data.** A mirror file whose front-matter
  id did not match any document was classed as an orphan without checking whether
  the *path* belonged to a live row — so `brain vault prune-orphans --apply`
  would have deleted the only mirror of a real document. Clobbered mirrors are now
  a distinct category with `brain vault export --force` as the remedy.

### Fixed — safety of the tooling itself

- **The secret-scanning pre-commit hook could be walked past.** The false-positive
  allowlist contained the standard PEM header line that opens every RSA private
  key. Because the hook extracts matches rather than merely detecting them, a
  genuine key reduced to exactly that header, which was then subtracted as an
  allowlisted false positive — so a real private key would have committed
  silently. `EC` and `OPENSSH` headers were unaffected, since only the RSA form
  was listed. (This changelog entry deliberately does not reproduce the header:
  the repaired gate correctly rejects it, and the first draft of this very entry
  was blocked for containing it.)
- **Four privacy tests never ran.** Their guard compared a Typer `CommandInfo.name`
  that is `None` for commands registered without an explicit name, so the
  predicate was permanently false — including the only executed check that
  `brain usage --json` withholds raw search-query strings. The contract itself
  held; its verification was absent.
- Schema migrations now serialise on an advisory lock taken inside
  `run_migrations`, so concurrent runners — `brain init`, `brain demo`, a restore,
  or a test session — can no longer interleave a read-then-apply sequence against
  the same database.
- The two competing Quartz build timeouts (300 s from one entry point, 600 s from
  another) are unified into one overridable constant.

### Added

- **Continuous-integration quality gate** (`.github/workflows/ci.yml`) — every
  pull request and every push to `main`/`master` now runs `ruff check`,
  `mypy src/`, and the full `pytest` suite (with its 85% coverage floor) against
  the pinned Apache AGE Postgres test instance. Two jobs: a Docker-free
  lint/types job that fails fast, and the test job. The README's **CI** badge now
  reports this gate; previously it reported the marker-gated eval harness, which
  runs neither the linter, the type checker, nor the coverage floor.
- `SECURITY.md` — supported versions, private vulnerability reporting through
  GitHub's Security tab (no email address published), response expectations, and
  the security model of a local-first tool: the loopback-bound local database,
  the **unauthenticated** optional wiki port, the stdio MCP server, and what does
  and does not leave the machine per embedder backend.
- `.github/dependabot.yml` — weekly grouped updates for the Python dependencies
  in `pyproject.toml` and for GitHub Actions, monthly for the Apache AGE base
  image. Nothing auto-merges; every Dependabot PR runs the new CI gate.
- Daily repository-traffic snapshot workflow and its committed history
  (`.github/workflows/traffic-stats.yml`), plus live PyPI version, PyPI download,
  and GitHub star badges in the README.

### Changed

- **`mcp` now supports both major versions: `mcp>=1.2,<3.0`** (was `>=1.0,<2.0`).
  mcp 2.0 renamed the two names this project imports, so a compatibility layer
  resolves them at import time; 1.2.0, 1.29.0 and 2.0.0 are all exercised. Note
  the floor moved up: `mcp.server.fastmcp` did not exist before 1.2.0, so the old
  `>=1.0` claimed support for versions where `brain-mcp` could not import.
- The bundled Apache AGE image now builds on `pgvector/pgvector:0.8.6-pg16`.
  Existing local deployments keep running their current image until you rebuild
  deliberately — see `docs/graphrag.md`.

- **The `typer` dependency is now bounded on both sides: `typer>=0.16,<0.28`**
  (previously unbounded above). This is a user-visible install constraint: in a
  shared environment, an upper bound can conflict with another package that
  requires a newer Typer, and `pip install --upgrade typer` past the cap will no
  longer resolve alongside this release. The bound exists because Typer renders
  the entire CLI surface — Typer 0.26 vendored Click wholesale, which changed
  the exit code and traceback behaviour of a hand-raised usage error, and Typer
  below 0.16 pairs with a current Click in a combination that fails the CLI
  test suite. Both ends are exercised in CI; the cap is a requirement that the
  next minor be tested before users get it, not a claim that it is broken.
  Users who need a Typer outside this range should stay on 0.2.1 until the cap
  moves.

### Fixed

- `brain vault render` now invokes `npx --no -- quartz build`. Without `--no`,
  a workspace where npm cannot resolve `quartz` locally made npx fall back to
  installing a package of that name from the registry and building the vault
  with it — and such a workspace still passed the setup check, so the
  substitution of an unpinned package for the overlaid local Quartz was
  silent. It now exits non-zero instead. The `--` separator keeps npx from
  swallowing Quartz's own flags.
- `brain vault render` no longer derives its output directory from the current
  working directory. The default was `./dist`, so running the command from an
  unrelated project wrote a complete Quartz site into that project's source tree
  (and a scheduled run, which has no meaningful cwd, would do it every time).
  The default is now `<quartz-dir>/dist` — i.e. `<vault>/.quartz/dist` — derived
  from the configured vault, so the site lands in the same place from any
  directory. An explicit `--to` still overrides it and still keeps ordinary
  cwd-relative semantics. Because the Quartz build deletes its output directory
  before emitting, render now also refuses an output path that contains the
  vault, the Quartz workspace, or the current directory; in particular `--to .`
  (previously accepted, and equivalent to wiping the working directory) is
  rejected.
- The repository-traffic snapshot is now genuinely best-effort: it rebases before
  pushing and picks the latest entry by date, so a transient API failure or a
  concurrent push no longer fails the workflow.

## [0.2.1] - 2026-07-20

### Fixed

- **`brain init` on a `pip`/`pipx` install** — the SQL migrations were not
  packaged into the wheel, so a non-editable install had no migrations to apply
  and `brain init` could not build the schema. The migrations now live inside the
  `brain` package (`src/brain/migrations/`) and ship with the wheel. This is the
  fix that makes a clean `pipx install secondbrain-py` usable at all.
- `brain init` now fails loudly when no migrations are packaged, instead of
  silently reporting success against an empty schema.

### Changed

- **Distribution renamed to `secondbrain-py`** (was `second-brain`). PyPI's
  anti-typosquat rule blocks `second-brain` — its separator-collapsed form
  collides with the unrelated existing `secondbrain` project — so the published
  package name is now `secondbrain-py`. The import package stays `brain` and the
  human CLI stays `brain`; only the distribution name and the uvx convenience
  alias changed.
- The uvx alias is now `uvx secondbrain-py` (was `uvx second-brain`), matching the
  renamed distribution and the MCP-registry `server.json` package identifier.
- PyPI Trusted Publishing is now enabled in `release.yml`, so `v*` tags publish
  the sdist+wheel to PyPI (`pipx install secondbrain-py`). A `workflow_dispatch`
  trigger allows re-running a publish manually.

No functional changes to the CLI, search, ingest, or graph behavior.

## [0.2.0] - 2026-07-19

### Added

- `brain demo` taste test — a zero-config, throwaway sample corpus so a new user
  can try hybrid search in seconds before wiring up their own data.
- `BRAIN_EMBEDDER=none` FTS-only mode — run without any embedding backend
  (no Ollama / no API key), full-text search only, for the lightest install.
- `brain setup --profile minimal|standard|full` — tiered setup that provisions
  only what each profile needs.
- Prebuilt multi-arch (linux/amd64 + linux/arm64) Apache AGE Postgres image on
  GHCR, so fresh installs pull instead of compiling AGE from C source (slow and
  fragile on Apple Silicon). The compose files keep a local `build:` fallback.
- README restructure and docs split for a clearer first-run path.

### Fixed

- Install one-liner: broken placeholder/tag reference (the advertised
  `v0.2.0` install path now resolves).
- launchd default-install behavior.
- Caddy preflight abort.

## 0.1.0

Initial public release. Unbracketed on purpose: no `v0.1.0` tag was ever cut, so
there is no release page to link to, and a bracketed heading with no definition
renders as the literal text `[0.1.0]`.

### Added

- Hybrid search over Postgres + pgvector (Reciprocal Rank Fusion of full-text
  rank and vector cosine similarity, with recency weighting and metadata
  filters).
- GraphRAG entity-graph layer (people, orgs, and concepts in Apache AGE) for
  themes, patterns, and connections across interactions.
- Obsidian-style vault of wiki-linked notes, publishable as a browsable Quartz
  wiki.
- `brain-mcp` MCP server for querying the brain from any MCP-compatible client.

[Unreleased]: https://github.com/mshtawythug/second-brain/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/mshtawythug/second-brain/releases/tag/v0.3.0
[0.2.1]: https://github.com/mshtawythug/second-brain/releases/tag/v0.2.1
[0.2.0]: https://github.com/mshtawythug/second-brain/releases/tag/v0.2.0
