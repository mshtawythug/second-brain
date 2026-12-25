# Graph refresh performance — design (2026-12-10)

> **For agentic workers:** REQUIRED SUB-SKILL: Use team-driven-development to implement this plan
> task-by-task.

Status: draft, tickets assigned. Nothing is committed without the owner's explicit permission.

## 1. Problem

A whole-corpus name correction changed about 330 Krisp documents. `brain vault relink-derived`
then reconciled the graph for every linkable document. Its Step 5.5 ran for about 20 hours and
finished 77 documents before it was stopped. While it ran, the vault watcher waited on the graph
write lock for 18 hours, so vault edits were not synced.

Two separate defects cause this. Each one alone makes the per-document path slow; together they
make it unusable at this corpus size (about 11.5k `Entity` vertices and 8.5k `graph_relationships`
rows on the owner's machine).

### 1.1 Defect A: property-map patterns ignore the AGE property indexes

`AgeBackend` locates vertices with inline property maps, for example
`MATCH (a:Entity {entity_uuid: row.s, tenant_id: $t})`. AGE compiles a property map to an agtype
containment filter (`properties @> {...}`). The property indexes provisioned in
`backends/_age_helpers.py` (`_PROPERTY_INDEXES`) are btree expression indexes on
`agtype_access_operator(properties, '"entity_uuid"')`, which a containment filter cannot use. A
read-only `EXPLAIN` on the live graph shows the difference:

| Form | Plan |
|---|---|
| `MATCH (a:Entity {entity_uuid: 'x', tenant_id: 'default'})` | `Seq Scan on "Entity"`, `Filter: properties @> ...` |
| `MATCH (a:Entity) WHERE a.entity_uuid = 'x' AND a.tenant_id = 'default'` | `Index Scan using idx_entity_entity_uuid` |

`refresh_cooccur_edges` (`backends/age.py`) runs one `UNWIND` over every relationship row with two
such MATCHes per row. That is two sequential scans of the `Entity` table for each of the 8.5k rows,
about 15 minutes per call. The other affected patterns are in `upsert_entities`,
`upsert_mention_edges` and the `Document` lookups. `Document` has no property index at all.

### 1.2 Defect B: relink-derived Step 5.5 rebuilds the tenant's edges once per document

`cli.py` Step 5.5 calls `GraphSyncer.reconcile(conn, doc_id)` once per linkable id. Each call runs
`reconcile_document` without `defer_tenant_refresh`. Each call therefore recomputes the tenant's
aggregates and rematerializes every `CO_OCCURS` edge. `build_graph` (behind
`brain graphrag build --backfill`) already avoids this: it passes `defer_tenant_refresh=True` and
calls `refresh_aggregates` once after the loop. Step 5.5 also prints nothing until it finishes, so a
20-hour stall looks the same as a hang.

## 2. Goals and non-goals

Goals:
- A per-document reconcile on this corpus takes seconds, not minutes. This also fixes the watcher's
  per-edit path, which keeps calling `reconcile` once per document.
- `relink-derived` pays the tenant-wide refresh once per run, and shows progress.
- The end state of the graph is identical to today's for the same inputs.

Non-goals:
- An affected-only incremental `CO_OCCURS` refresh. A full recompute stays (spec §15 of the GraphRAG
  design); it only needs to be fast.
- Cleaning misspelled-name entities out of the graph. That is NA-06 in
  `docs/specs/2026-12-09-name-aliases-design.md`.
- Schema migrations. AGE label indexes are provisioned at runtime by the backend bootstrap, not by
  `src/brain/migrations/`.

## 3. Tickets

| Ticket | Title | Files (expected) | Depends on |
|---|---|---|---|
| GP-01 | Index-aware vertex lookups in `AgeBackend` | `graph_rag/backends/age.py`, `graph_rag/backends/_age_helpers.py`, tests | — |
| GP-02 | Batched, progress-reporting graph step in `relink-derived` | `cli.py` (Step 5.5), `graph_rag/sync.py`, tests | — |
| GP-03 | Ops: re-measure on the owner's machine, finish the graph refresh | none (coordinator + owner) | GP-01, GP-02 merged and the daemon reinstalled |

GP-01 and GP-02 touch disjoint files and run in parallel, each in its own worktree.

### GP-01. Index-aware vertex lookups in `AgeBackend`

**Change.**
1. Rewrite every `MATCH` that locates a vertex by `entity_uuid` / `document_uuid` / `tenant_id` from
   the property-map form to the `WHERE` form (`MATCH (a:Entity) WHERE a.entity_uuid = row.s AND
   a.tenant_id = $t`), so the existing btree indexes apply. This includes the two MATCHes in
   `refresh_cooccur_edges` and the MATCHes in `upsert_entities` and `upsert_mention_edges`.
2. `MERGE` cannot take a `WHERE`. For the `MERGE (e:Entity {...})` and `MERGE (d:Document {...})`
   patterns, measure the two options on the seeded test graph and pick the faster one that keeps the
   MERGE semantics:
   (a) a GIN index on the label's `properties` column, which serves `@>` containment, or
   (b) a `MATCH ... WHERE` existence probe, then `CREATE` only when it is absent. Option (b) is only
   valid under the graph write lock, which every caller already holds. State that in a comment.
   Recommended: (a), because it also covers any property-map pattern that remains.
3. Add `Document.document_uuid` (and `Document.tenant_id`) to the provisioned indexes.
   Provisioning must stay idempotent (`IF NOT EXISTS`) so that the existing prod graph gains the new
   indexes on its next bootstrap, with no manual DDL.
4. Leave the edge-scan patterns (`MATCH ()-[r:CO_OCCURS {tenant_id: $t}]->() DELETE r`, the tenant
   clear) alone unless the measurement shows they matter; they are one pass, not one per row.

**Ceiling.** `age.py` is near the 800-line ceiling (`wc -l`). It must stay under 800. If it would
not, extract a helper into a new module rather than growing the file (see CLAUDE.md "File-size
ceiling").

**Measurement (recorded in the PR description).** Seed the AGE test database with a synthetic graph
of at least 10k `Entity` vertices and 8k relationships. Time `refresh_cooccur_edges` and a
single-document `reconcile_document` before and after. Target: `refresh_cooccur_edges` under 10 s
on that seed. Capture the `EXPLAIN` of each rewritten statement.

**Acceptance.**
- A test runs `EXPLAIN` on the statement text that `refresh_cooccur_edges` sends, and on the
  `upsert_*` statements, against the AGE test graph. It asserts no `Seq Scan on "Entity"` (or on
  `"Document"`). Prove the test can fail: run it against the old property-map text and record that it
  fails (CLAUDE.md "Prove the check can fail").
- Index provisioning is idempotent: running bootstrap twice on a graph that already has the indexes
  is a no-op, and a graph without the new indexes gains them.
- All existing tests pass (`tests/test_graph_backend_age.py`, `tests/test_graphrag_*.py`,
  `tests/test_graphrag_perf_t4_batching.py`), and the graph end state of a reconcile is unchanged.
- `ruff check`, `mypy src/` clean.

### GP-02. Batched, progress-reporting graph step in `relink-derived`

**Change.**
1. Add `GraphSyncer.reconcile_many(conn, document_ids, *, progress=None)` to `graph_rag/sync.py`.
   It keeps `reconcile`'s contract: it never raises, logs and swallows failures, and is a no-op when
   graph sync is disabled or AGE is absent. It reconciles each id with `defer_tenant_refresh=True`
   and the prebuilt directory resolver (as `build_graph` does), then runs `refresh_aggregates` once,
   and only if at least one document did work. When concepts are enabled, it runs the cross-type
   concept collapse once at the end, not once per document. Reuse `build_graph` if it fits without
   contortion; do not duplicate its loop (DRY).
2. Step 5.5 of `relink-derived` (`cli.py`) calls `reconcile_many` with the sorted linkable ids. It
   prints a progress line at least every 25 documents and at the end (`reconciled`, `skipped`,
   elapsed).
3. A failure on one document must not stop the others. Count it, report it in the final line, and
   keep the rest going. This matches the never-raises contract.

**Acceptance.**
- A regression test with a counting fake backend (`tests/graph_fakes.py` pattern) runs Step 5.5 (or
  `reconcile_many`) over N ≥ 3 changed documents. It asserts `refresh_cooccur_edges` is called
  exactly once, not N times. It must fail against the current per-document loop.
- A test asserts the progress output appears (CliRunner output) and that a per-document failure is
  counted and does not abort the step.
- A test asserts that an all-unchanged run (every watermark matches) calls no tenant refresh.
- Existing `tests/test_cli_relink_derived.py` and `tests/test_graphrag_sync_wiring.py` pass.
- `ruff check`, `mypy src/` clean. `cli.py` growth follows the ceiling-table rules (it is already
  over 800; record the reason in the docstring and inline, and update `docs/ceiling-table.md`).

### GP-03. Ops (coordinator + owner)

After GP-01 and GP-02 are reviewed, merged with the owner's permission, and the daemon tool install
is rebuilt (see the daemon-install memory):
1. Time one `brain graphrag refresh` on the live graph. Expect seconds.
2. Run `brain graphrag build --backfill` to cover any documents the interrupted runs did not reach.
3. Re-run `brain vault relink-derived` once to confirm Step 5.5 now completes, with progress.

## 4. Risks

- **AGE planner behaviour inside `UNWIND`.** The `WHERE` form must still use the index when the
  value comes from `row.s`, not a literal. The `EXPLAIN` test covers this specifically.
- **MERGE race.** Option (b) of GP-01 step 2 is only safe under the graph write lock. Option (a)
  has no such caveat.
- **Index build on prod.** A GIN index on 11.5k vertices builds in well under a second, but it
  takes a lock on the label table. Bootstrap runs it before the first write of a process.
- **Two worktrees, one AGE test container.** Every pytest run holds `.claude/full-suite.lock`, so
  the two tickets' test runs never overlap.

## 5. Open questions (recommended answers, applied unless the owner says otherwise)

1. *GIN index or MERGE rewrite?* Recommended GIN (GP-01 step 2a), subject to the measurement.
2. *Should the watcher batch too?* No. After GP-01, a per-edit reconcile is cheap, and the watcher
   handles one file at a time.
3. *Progress interval?* Every 25 documents, plus the final line.
