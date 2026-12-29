# Verify pgvector 1.0 and Typer 0.30 together

The owner approved #233 and #234 on master 4aab89a3. Keep PostgreSQL 16, the Apache AGE commit, the Typer floor and all development ceilings unchanged. No local database upgrade, migration or publication is part of verification.

1. Verify both one-line bot diffs and upstream release sources. Check the PG16 image platforms and default changes. Inspect product vector queries for ordered distance filters and implicit scan assumptions.
2. Reproduce stale image guards. Align the image tag, labels, compose files, consumers, docs and packaging checks. Preserve pull-first fallback and confirm the new image builds and runs through CI. Check the installed extension and scoped scan restoration, including fresh sessions. Distinguish the old iterative scan default from 1.0 strict order without weakening either assertion. Document Trixie collation and operator upgrade considerations.
3. Exercise the CLI on Typer 0.29.5 and each available 0.30 patch with the existing help, error, validation, limit, usage and smoke checks. Preserve the exact minimum, callback and exit guards. Keep the upper bound exclusive at 0.31.
4. Use isolated archives and the shared lock. Check Ruff, mypy, file ceilings, focused CLI, packaging and synthetic HNSW tests, wheel contents and mutations. CI covers the full suite and fresh AGE image. Require exact-head reviews, green checks and green master after #232. Verify installation and automatic multi-architecture publication after merge, then confirm closure of both superseded proposals.
