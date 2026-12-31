# BL-62 — safe recognition of a running setup

Approved after Stage 4 at `8459829d`. The F21 finding was demonstrated with a
simulated occupied port. The setup failure was the same for an existing install
and a foreign endpoint. Simply passing preflight would run Compose, setup writes
and database initialization again. This plan permits only a read-only result.
It grants no permission to install, upgrade, restore, publish or change services.

## Boundary

1. Characterize an exact rerun with recording fakes. Keep free-port setup,
   including normal preflight and typed reset confirmation. Check for an
   occupied port before reset, reading a vault from dotenv or invoking Docker.
   Only the occupied-address error can lead to recognition. Refuse reset,
   dry runs on a busy port, invalid ports and runtime/config overrides.
2. Match one trusted setup home to the rendered Compose and dotenv templates,
   exact vault and profile options, executable shims and expected PostgreSQL
   bind mount. Add a profile comment only when generating a new dotenv file.
   Stock templates can otherwise be identical across two profiles. Never add
   a marker to existing files. Require independent unambiguous evidence for
   any legacy match. Never follow a symlink to prove ownership.
3. Support a local Linux Docker Engine on the trusted system Unix socket.
   Require matching project, service, sole container ID, image, running and
   healthy state, exact publication and data mount. Use bounded non-shell
   commands with a fixed environment. Reject remote/default overrides, custom
   daemons, uncertain paths or missing evidence. Never execute a Compose file
   during recognition or send secrets to a host listener.
4. Query PostgreSQL only through that verified container ID and its local Unix
   socket, without a password or startup scripts. Check database, role,
   read-only session, data location, expected application relations, privileges
   and exact packaged migration names. Use fixed SQL, compare data outside
   SQL and recheck runtime and configuration identity. Refuse unsupported
   profiles, stale or future schemas and ambiguous results with fixed advice.
5. Return a distinct already-configured message. Both refusal and recognition
   stop before any setup changes, including pull/up, shims, .env, initialization,
   migrations, optional downloads and daemons. Keep feedback free of paths,
   credentials and raw runtime errors. Explain the separate upgrade path.
6. Record the marker, eligibility and limits in the CLI reference and changelog.
   Update the Stage 4 and F21 disposition in the completion register. Preserve
   the deployment, migration and release holds.

## Verification

Use synthetic temporary files and recording doubles for all sockets, engine,
process, credentials, models, database and install actions. Reproduce the
original failure first. Cover generated free-port output, matched reruns,
symlinks, partial/malformed files, conflicting profiles, invalid paths, wrong
mounts and ports, duplicate services, wrong database and schema, loss of
permissions, timeouts and replacement between inspections. Compare temporary
manifests and assert no downstream action. Mutate ownership, revalidation and
the early return in disposable archives. No live probes or service changes.

Use isolated staged archives under the approved test lock with the disk guard
and disabled workspace integration. Run Ruff, mypy, the ceiling check,
targeted fake-only pytest and CLI help. Verify the wheel independently and
require exact written code, safety and completion reviews, clean GitHub checks
on the PR and its current base, and post-merge checks. F21 is static and
simulated only. Final acceptance still requires candidate selection and a
separate recommendation.
