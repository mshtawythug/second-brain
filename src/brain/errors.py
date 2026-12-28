"""Project-specific exception hierarchy.

Internal helpers that can fail in user-visible ways raise these exceptions so
the CLI and MCP server layers can map them to their respective frameworks
(``typer.Exit`` / ``McpError``) without sharing framework-specific imports.
"""
from __future__ import annotations

import errno
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from .config import DotenvSource


class BrainError(Exception):
    """Base class for all brain-internal exceptions."""


class IdPrefixError(BrainError):
    """Base class for failures resolving a UUID prefix to a document id."""


class IdPrefixTooShort(IdPrefixError):
    """The supplied prefix is shorter than the 6-char minimum."""


class IdPrefixNotHex(IdPrefixError):
    """The supplied prefix contains characters other than hex digits / hyphens."""


class IdPrefixNotFound(IdPrefixError):
    """No document matches the supplied prefix."""

    def __init__(self, prefix: str) -> None:
        super().__init__(f"document not found: {prefix}")
        self.prefix = prefix


class IdPrefixAmbiguous(IdPrefixError):
    """Multiple documents match the supplied prefix."""

    def __init__(self, prefix: str) -> None:
        super().__init__(f"id prefix ambiguous: {prefix}")
        self.prefix = prefix


class DirectoryRefreshError(BrainError):
    """Raised when a Calendar / Contacts refresh fails (gws missing, JSON parse, etc.).

    The message is still never logged: a raise site may put a value in it (an
    ``OSError``'s text, a path). It never quotes gws's stderr, which can echo
    account data (FT-01, :mod:`brain.gws`). ``log_detail`` is the content-free
    part ("gws CLI not found on PATH", "exit 2"), chosen at the raise site, and
    :func:`describe_failure` appends it.
    """

    def __init__(self, message: str, *, log_detail: str = "") -> None:
        super().__init__(message)
        self.log_detail = log_detail


class GwsTimeoutError(DirectoryRefreshError):
    """A ``gws`` call killed at its timeout by :func:`brain.gws.real_gws_runner`.

    A subclass, so every ``except DirectoryRefreshError`` still catches it; ``ingest-gmail``
    tells it apart to stop a run whose ``gws`` keeps timing out (BL-39).
    """


class EmbedError(BrainError):
    """Base class for embedding-backend failures (network / transport / API / shape).

    Every embedder backend raises a subclass: the Ollama-hosted models raise
    :class:`brain.embeddings.OllamaEmbedError` and the Voyage SDK backend raises
    :class:`brain.embeddings.VoyageEmbedError`. Callers that must degrade on an
    embed failure regardless of the active backend (the MCP server's
    ``_wrap_embed_error``, ``brain eval``'s per-query tolerance) ``except
    EmbedError`` once instead of enumerating concrete backends. Inherits
    :class:`BrainError` so the CLI / MCP layers map it without a
    framework-specific import.

    ``transient`` says whether the SAME request may succeed later (a timeout, a
    dropped connection, HTTP 408 / 429 / 5xx). The backend sets it at the raise
    site, because only the backend still holds the cause; ``brain eval``
    degrades a row on a transient failure and aborts on a permanent one. It
    defaults to ``False``: a tolerance needs positive evidence, so an error
    nobody classified aborts loudly rather than reading as "retry". Spec:
    ``docs/specs/2026-10-16-eval-degraded-all-embedders-design.md``.
    """

    def __init__(self, *args: object, transient: bool = False) -> None:
        super().__init__(*args)
        self.transient = transient


class AgeBootstrapError(BrainError):
    """Raised when Apache AGE session/graph bootstrap fails (wave G0).

    Wraps the raw ``psycopg.Error`` from ``LOAD 'age'`` / ``CREATE EXTENSION
    age`` / ``create_graph`` so the public ``brain.db`` bootstrap helpers never
    leak a framework-specific exception to the CLI / MCP layers (repo rule: a
    custom exception inheriting :class:`BrainError`). The originating
    ``psycopg.Error`` is preserved as ``__cause__`` (``raise ... from e``) for
    diagnostics. The autocommit precondition violation in
    :func:`brain.db.bootstrap_age` is a separate, plain :class:`BrainError`
    (caller bug, not a DB failure)."""


class GraphBackendError(BrainError):
    """Raised when an Apache AGE graph-backend operation fails (wave G0-4).

    Wraps the raw ``psycopg.Error`` from a generated Cypher / catalog call so
    the :mod:`brain.graph_rag.backends` layer never leaks a framework-specific
    exception (repo rule: a custom exception inheriting :class:`BrainError`).
    The originating ``psycopg.Error`` is preserved as ``__cause__``
    (``raise ... from e``) for diagnostics.

    Also raised for caller-side precondition violations surfaced before the DB
    round-trip — an invalid graph name, a non-positive traversal depth /
    frontier cap, an out-of-range edge-weight floor, a cross-tenant payload, or
    an unparseable ``agtype`` result. Those are caller bugs (analogous to the
    autocommit precondition in :func:`brain.db.bootstrap_age`), not DB
    failures, but share the type so callers can ``except GraphBackendError``
    once.
    """


class GraphReconcileError(BrainError):
    """Raised on a precondition failure in the GraphRAG reconcile layer (wave G1).

    Surfaced by :mod:`brain.graph_rag.reconcile` before any graph write when the
    caller asks to reconcile a document that does not exist (so there is no
    ``documents.content_hash`` to anchor the per-aspect ``graph_index_state``
    watermark). A caller bug — analogous to the cross-tenant payload guard in
    :class:`GraphBackendError` — so it fails fast rather than silently writing a
    half-formed graph. Inherits :class:`BrainError` so the CLI / MCP layers can
    map it without a framework-specific import.
    """


class CooccurrenceError(BrainError):
    """Raised on invalid co-occurrence inputs (wave G1, GraphRAG).

    Surfaced by :mod:`brain.graph_rag.cooccur` before any DB round-trip when a
    derive-time parameter is degenerate — a non-positive sliding window (no pair
    could ever co-occur) or a non-positive max-entities cap. These are caller
    bugs (a misconfigured ``BRAIN_GRAPH_COOCCUR_WINDOW`` /
    ``BRAIN_GRAPH_MAX_ENTITIES_PER_DOC``), so they fail fast rather than silently
    producing an empty / wrong contribution set.
    """


class WeightingError(BrainError):
    """Raised on edge-weight inputs that cannot yield a normalized lift (wave G1).

    Surfaced by :mod:`brain.graph_rag.weighting` when the supplied counts are
    impossible for a real co-occurrence — a co-document count below 1 (no edge),
    a marginal document count below 1, a co-document count exceeding the rarer
    endpoint's marginal (you cannot co-occur in more documents than the rarer
    entity appears in), or a generic-document-frequency ratio outside ``(0, 1]``.
    The normalized lift is provably in ``(0, 1]`` once these are satisfied, so
    the DB ``CHECK (weight > 0 AND weight <= 1)`` can never be violated.
    """


class GraphTenantError(BrainError):
    """Raised when a graph operation resolves to an empty ``tenant_id`` (wave G2).

    GraphRAG is multi-tenant (spec §9 D9): every relational source-of-truth row,
    AGE vertex/edge property, and generated query is scoped by ``tenant_id``,
    which the schema declares ``TEXT NOT NULL``.
    :func:`brain.graph_rag.tenancy.resolve_tenant` raises this before any DB
    round-trip when neither an explicit ``--tenant`` override nor the configured
    ``BRAIN_GRAPH_TENANT`` default yields a non-empty id. A caller bug (analogous
    to the cross-tenant payload guard on :class:`GraphBackendError`), so it fails
    fast rather than scoping a query to an empty tenant.
    """


class GroupingError(BrainError):
    """Raised on invalid scoped-subgraph grouping parameters (wave G2).

    Surfaced by :mod:`brain.graph_rag.grouping` before any work when a
    grouping knob is degenerate — a ``min_edge_weight`` / ``bridge_keep_weight``
    outside ``[0.0, 1.0]`` or a non-positive ``theme_limit``. These are caller
    bugs (a misconfigured ``BRAIN_GRAPH_MIN_EDGE_WEIGHT`` /
    ``BRAIN_GRAPH_THEME_LIMIT``), so they fail fast rather than silently
    producing an empty / wrong theme set. The grouping itself is pure logic,
    never touching the DB, so this is the only failure mode.
    """


class GraphModeUnavailable(BrainError):
    """Raised when a graph mode was asked for and cannot run in this database.

    Today (UI-05, PR-H): :func:`brain.ask_connection.ask_connection` raises it when
    a graph ask mode needs Apache AGE and the image does not ship it. ``brain ask``
    maps it to its "AGE unavailable" exit, MCP ``brain_ask`` to its AGE error, and
    the ``brain ui`` Agent tab to job error ``graph_unavailable``. None of them
    shows the class name or the message.

    History: G2 raised it from :func:`brain.graph_rag.router.route` for an explicit
    ``--mode global`` before global retrieval landed (spec §17b decision 4); G3-e
    stopped that and kept the class defined (spec §17c Q6). PR-H made it the one
    class of this name: the seam's own namesake was deleted. The name has no
    ``Error`` suffix; ``tests/log_privacy_rules.py`` lists it in
    ``EXCEPTION_CLASS_NAMES`` so the annotation rule still sees it.
    """


class InteractionError(BrainError):
    """Raised on invalid interaction inputs (unknown action / source).

    The DB-level ``CHECK`` constraints on ``interactions.action`` and
    ``interactions.source`` are the authoritative gate; this Python-side
    error gives Typer / MCP a clean message before the SQL round-trip
    when the enum value is obviously wrong (e.g., typo at the call site).
    """


class PersonAmbiguous(BrainError):
    """Multiple persons match a ``--person`` argument; caller must disambiguate."""

    def __init__(self, query: str, candidates: list[str]) -> None:
        candidate_list = ", ".join(candidates[:5])
        super().__init__(
            f"--person {query!r} matched {len(candidates)} people "
            f"(candidates: {candidate_list}). Use a more specific name."
        )
        self.query = query
        self.candidates = candidates


class PersonNotFound(BrainError):
    """No person matched the ``--person`` argument."""

    def __init__(self, query: str) -> None:
        super().__init__(f"--person {query!r} matched no one in the directory")
        self.query = query


class EntityFilterError(BrainError):
    """A ``--entity`` search filter that cannot be applied (RM-24).

    The CLI maps it to ``typer.BadParameter`` (exit 2) and MCP ``brain_search``
    to ``INVALID_PARAMS``. Raised directly for an unknown ``--entity-type`` or an
    ``--entity-type`` with no ``--entity``.
    """


class EntityGraphUnavailable(EntityFilterError):
    """``--entity`` was given but the graph is disabled or its tables are absent."""


class EntityNotFound(EntityFilterError):
    """No graph entity matched the ``--entity`` argument."""

    def __init__(self, query: str) -> None:
        super().__init__(
            f"--entity {query!r} matched no graph entity; "
            "list them with `brain graphrag entities`"
        )
        self.query = query


class EntityAmbiguous(EntityFilterError):
    """The ``--entity`` argument matched entities of several types."""

    def __init__(self, query: str, entity_types: list[str]) -> None:
        super().__init__(
            f"--entity {query!r} matched entities of {len(entity_types)} types "
            f"({', '.join(entity_types)}). Pass --entity-type to choose one."
        )
        self.query = query
        self.entity_types = entity_types


class ElicitError(BrainError):
    """Base class for tacit-knowledge elicitation failures."""


class ConnectError(BrainError):
    """Raised on invalid inputs in the ``brain connect`` auto-link layer (Plan 07).

    Surfaced by :mod:`brain.connect` before any DB round-trip when a scoring /
    refresh parameter is degenerate — a non-positive candidate limit or
    per-doc cap, or a confidence threshold outside ``(0.0, 1.0]``. These are
    caller bugs (a misconfigured ``BRAIN_CONNECT_*`` knob), so they fail fast
    rather than silently producing an empty / wrong suggestion set. Also raised
    when a suggestion-id prefix cannot be resolved to a single
    ``link_suggestions`` row. Inherits :class:`BrainError` so the CLI / MCP
    layers map it without a framework-specific import.
    """


class DemoError(BrainError):
    """Raised when the ``brain demo`` sandbox cannot be provisioned / torn down.

    Wraps Docker-CLI subprocess failures (daemon down, binary missing, timeout)
    into a single actionable message that carries Docker's own stderr, so the
    CLI layer maps it to a clean ``typer.Exit`` instead of leaking a raw
    traceback. Inherits :class:`BrainError` so the demo CLI's existing
    ``except BrainError`` catch handles it.
    """


class ReviewError(BrainError):
    """Raised when a ``brain review scan`` pass fails partway through (Plan 03).

    The conflict scan calls the local Ollama enricher once per surviving
    document pair; if Ollama becomes unreachable mid-scan
    (:class:`OllamaUnavailable`), the findings produced before the failure are
    already persisted (the connection is committed before this is raised), and
    the scan stops with this partial-result error rather than silently
    discarding work. ``findings`` carries the review findings written so far;
    ``processed`` / ``total`` report how many entity candidates were adjudicated
    before the failure so the CLI can print
    "partial scan (N of M entities processed)". Inherits :class:`BrainError` so
    the CLI / MCP layers map it without a framework-specific import.
    """

    def __init__(
        self,
        message: str,
        *,
        findings: Sequence[object] | None = None,
        processed: int = 0,
        total: int = 0,
    ) -> None:
        super().__init__(message)
        self.findings: list[object] = list(findings or [])
        self.processed = processed
        self.total = total


class VaultNoteSyncError(BrainError):
    """Raised when authoring a vault note fails to resolve or index.

    Carries the per-file ``(path, reason)`` pairs (the same shape as
    :class:`~brain.vault.sync.SyncReport.errors`) so the CLI can print each
    one and exit non-zero — preserving ``brain note new``'s historical
    behavior — while a library caller (the elicit session loop) can inspect
    ``.errors`` programmatically.
    """

    def __init__(self, errors: Sequence[tuple[Path, str]]) -> None:
        joined = "; ".join(f"{path}: {reason}" for path, reason in errors)
        super().__init__(f"vault note sync failed: {joined}")
        self.errors: list[tuple[Path, str]] = list(errors)


class EnrichmentError(BrainError):
    """Raised when a per-document enrichment call fails unrecoverably.

    "Unrecoverable" means the caller must NOT retry within this transaction
    (e.g., the model returned malformed JSON twice in a row). The Q1-D
    post-ingest hook catches this, logs a warning, and lets the ingest
    commit with ``documents.summary`` still NULL — ``brain enrich --backfill``
    can pick the row up later.
    """


class OllamaUnavailable(EnrichmentError):
    """The Ollama server is unreachable / returned a connection error / 5xx.

    Distinct subclass of :class:`EnrichmentError` so the ingest hook can
    ``except OllamaUnavailable`` specifically — the message it logs guides
    the user to ``brain enrich --backfill`` once Ollama is back, while the
    ``brain enrich --backfill`` CLI surfaces it as a clear "is Ollama
    running?" error on the first row.
    """


class OllamaContextOverflow(EnrichmentError):
    """Ollama refused a prompt larger than the requested ``num_ctx``.

    The chat transport sends ``truncate: false`` / ``shift: false`` so an
    over-window prompt is an HTTP error instead of a silent truncation; this is
    that error. Permanent for the request, so it is deliberately NOT an
    :class:`OllamaUnavailable` (which callers treat as "server down, stop
    everything"): a GraphRAG extraction skips the one chunk, an ingest hook
    leaves that one summary NULL. The fix is a larger ``BRAIN_OLLAMA_NUM_CTX``
    or a smaller input.
    """


class ChatOutputTruncated(EnrichmentError):
    """A JSON-mode chat reply was cut off at ``num_predict`` on both attempts.

    Raised by :func:`brain.chat.chat_json_with_client` instead of a plain
    :class:`EnrichmentError` when the FINAL attempt's decode failure was a
    truncation (an unterminated string, or the decoder running out of input) --
    the retry at a doubled budget was cut off too. A subclass, so every
    ``except EnrichmentError`` caller is unaffected; a caller that can recover
    catches it specifically (GraphRAG concept extraction splits the chunk and,
    at the split bound, salvages the complete entities from the prefix).
    ``partial`` is the last reply's raw text: it is derived from document
    content, so it is deliberately NOT part of ``str(self)`` and must never be
    logged.
    """

    def __init__(self, message: str, *, partial: str, num_predict: int) -> None:
        super().__init__(message)
        self.partial = partial
        self.num_predict = num_predict


def _content_free_detail(exc: BaseException) -> str | None:
    """Detail that cannot carry the text ``exc`` failed on, or None.

    In order of preference:

    - a raise-site ``log_detail`` string;
    - an ``OSError``'s symbolic errno (``ENOSPC``; the path and strerror are dropped);
    - a YAML error's ``problem_mark`` as 1-based ``line:col`` (the quoted line is dropped).
    """
    detail = getattr(exc, "log_detail", None)
    if isinstance(detail, str) and detail:
        return detail
    if isinstance(exc, OSError) and isinstance(exc.errno, int):
        return errno.errorcode.get(exc.errno, f"errno {exc.errno}")
    mark = getattr(exc, "problem_mark", None)
    line, column = getattr(mark, "line", None), getattr(mark, "column", None)
    if isinstance(line, int) and isinstance(column, int):
        return f"{line + 1}:{column + 1}"
    return None


def _label(exc: BaseException) -> str:
    detail = _content_free_detail(exc)
    name = type(exc).__name__
    return f"{name}[{detail}]" if detail else name


def describe_failure(exc: BaseException) -> str:
    """A content-free description of ``exc`` for a log line: its class, and its cause's.

    Exception MESSAGES can carry document-derived text -- a chat error embeds the
    model's reply (``{parsed!r}``), a psycopg error's DETAIL can quote row values
    such as an entity name, a YAML error parsed from a string quotes the offending
    line -- and CLAUDE.md forbids document content in a WARNING log. Class names
    cannot carry it, and still say what went wrong
    (``EnrichmentError from JSONDecodeError``).

    Each class gets the content-free detail an operator needs
    (:func:`_content_free_detail`): ``OSError[ENOSPC]``, ``ScannerError[2:9]``,
    ``DirectoryRefreshError[exit 2]``.
    """
    cause = exc.__cause__
    return f"{_label(exc)} from {_label(cause)}" if cause is not None else _label(exc)


class AudioError(BrainError):
    """Raised when ``brain audio`` script generation fails unrecoverably (Plan 04).

    Covers the audio-overview script path: the graph layer is disabled, no
    themes / communities surfaced for the requested person / topic, or the
    script generator could not coax a structurally valid two-host dialogue out
    of the model after its retry. Inherits :class:`BrainError` so the CLI maps
    it to a clean red error + exit 1 without a framework-specific import. An
    Ollama transport failure surfaces as :class:`OllamaUnavailable` (a separate
    branch) rather than this error.
    """


class TtsError(BrainError):
    """Raised when a text-to-speech backend fails (Plan 04, Wave B).

    Surfaced by :func:`brain.audio.make_tts_backend` for an unrecognized
    ``--tts`` spec (caller bug) and by :class:`brain.audio.ShellTtsBackend`
    when the user-supplied synthesis command is missing, exits non-zero, or
    times out. The script ``.json`` / ``.md`` artifacts are always written
    BEFORE synthesis, so they survive a TTS failure. Inherits
    :class:`BrainError` so the CLI maps it to a clean red error + exit 1.
    """


class IngestAmbiguousSource(BrainError):
    """Raised when multiple documents share a single ``(source_kind, source_external_id)`` key.

    This normally cannot happen — ``sources(kind, external_id)`` is UNIQUE
    (migration 001), so one source row maps to exactly one document for
    Krisp/Slack stdin ingests. The edge case arises when ``brain rm`` deletes
    the document row but leaves the orphaned ``sources`` row behind, and two
    concurrent ingests then both INSERT against that orphaned row. The result
    is two ``documents`` rows sharing one source; the next re-ingest via
    ``(kind, external_id)`` raises this error so the user can resolve the
    duplicate manually rather than having ``--force`` silently pick one.
    """


class DraftSkipped(BrainError):
    """Reserved for future opt-in draft-skip paths.

    .. deprecated::
        No longer raised by the default Gmail ingest path (wave Q1-A,
        2026-05-11). All Gmail drafts are now ingested with
        ``documents.draft = TRUE`` so the wiki quarantine (P1.6,
        ``contentIndex.ts:397``) hides them from Quartz while
        ``brain search`` / ``brain show`` still surface them. This class
        is kept so future callers (e.g. a ``--skip-drafts`` flag) can
        raise it without a schema change.
    """


# ---------------------------------------------------------------------------
# Pre-landed scaffolding (Task 0B, docs/plans/2026-07-25-agent-memory-safety-ui).
#
# Nothing raises these yet. They are declared up-front in Wave 0 so this module
# has exactly ONE writer for the whole release: five parallel worktrees would
# otherwise all need to append here and would collide on every merge. A later
# wave that finds an exception missing escalates to the coordinator rather than
# editing this block.
# ---------------------------------------------------------------------------


class HookInstallError(BrainError):
    """Raised when installing the Claude Code session-end capture hook fails (F1)."""


class SettingsFormatError(BrainError):
    """Raised when a Claude Code ``settings.json`` is malformed or unmergeable (F1)."""


class AgentIdInvalid(BrainError):
    """Raised when an agent id fails the ``BRAIN_AGENT_ID`` pattern (F10).

    The pattern itself lives at :data:`brain.config.AGENT_ID_PATTERN`; the
    Wave-4 ``brain.agent.normalize_agent_id`` validates against that same
    constant and raises this when a caller-supplied id does not match.
    """


class BackupError(BrainError):
    """Base class for ``brain backup`` / ``brain restore`` failures (F3)."""


class PgToolUnavailable(BackupError):
    """No usable ``pg_dump`` / ``pg_restore`` was found (F3).

    Either the binary is missing entirely, or the only one on ``PATH`` has a
    major version older than the server's -- which produces a silently truncated
    dump, so it is refused rather than used.
    """


class RestoreIncompatible(BackupError):
    """The archive cannot be restored into this brain (F3); carries the preflight issues.

    ``issues`` holds the ``brain.backup.PreflightIssue`` records explaining why
    (embedder mismatch, embedding-dim mismatch, migration drift, ...). It is
    typed ``tuple[object, ...]`` rather than the concrete element type because
    :mod:`brain.backup` does not exist until Wave 1 and this module must stay
    importable without it -- the same widening used by
    :attr:`ReviewError.findings`. The CLI maps this to exit code 3.
    """

    def __init__(
        self, message: str, *, issues: Sequence[object] | None = None
    ) -> None:
        super().__init__(message)
        self.issues: tuple[object, ...] = tuple(issues or ())


class RestoreAborted(BackupError):
    """A restore stopped partway through (F3); carries the manual-recovery SQL.

    ``recovery_sql`` is the statement (or statements) that undo a half-applied
    database swap, so the message the CLI prints is directly runnable. An empty
    string means the failure happened before any destructive step and there is
    nothing to undo.
    """

    def __init__(self, message: str, *, recovery_sql: str = "") -> None:
        super().__init__(message)
        self.recovery_sql = recovery_sql


class SecretGuardError(BrainError):
    """Raised when the ingest secret guard rejects content (F4).

    Only fires under ``BRAIN_SECRET_GUARD=reject``; the ``warn`` and ``redact``
    modes handle a detection without raising, and ``off`` never scans.
    """


class SensitivityError(BrainError):
    """Raised on an invalid document sensitivity level or classification failure (F6)."""


class VaultPathEscape(BrainError):
    """Raised when a vault-relative path resolves outside the vault root (F8)."""


class MigrationLockTimeout(BrainError):
    """Raised when the migration mutex could not be taken before the deadline.

    Means another process is migrating (or resetting) the SAME database right
    now. Waiting it out is the fix; the alternative — proceeding anyway — is the
    interleaved DDL that produced ``relation "sources" already exists`` and
    ``column "kind" of relation "documents" already exists`` against the shared
    test database on 2026-08-07.
    """


class McpTransportError(BrainError):
    """``brain mcp serve`` refused to start; the message says why and how to fix it (RM-46)."""


class McpTokenError(McpTransportError):
    """The MCP bearer-token file is missing, unsafe or malformed (RM-46)."""


# ---------------------------------------------------------------------------
# Config-resolution diagnostics (not exceptions — message rendering).
#
# Rendered from :func:`brain.config.dotenv_chain` so this message and the
# `brain doctor` $BRAIN_HOME/.env check are derived from ONE resolution pass and
# can never disagree. ``DotenvSource`` is imported under TYPE_CHECKING only:
# :mod:`brain.config` imports this module at runtime, so a runtime import back
# would be a cycle. The chain is passed in as an argument instead.
# ---------------------------------------------------------------------------


def _dotenv_state_label(source: DotenvSource) -> str:
    """Human-readable per-path state: what was there, and was it usable?

    A dangling symlink is called out explicitly — ``exists`` is False for one
    (it follows the link), but "missing" would send the user off to create a
    file that IS already there, just pointing at a target that moved. That is
    the failure mode a dev checkout hits when it is relocated.
    """
    if source.loaded:
        return "found, loaded"
    if source.exists:
        return "found, NOT readable"
    if source.path.is_symlink():
        try:
            target = os.readlink(source.path)
        except OSError:  # pragma: no cover - readlink on a link we just saw
            target = "?"
        return f"BROKEN symlink -> {target}"
    return "missing"


def missing_database_url_message(
    sources: Sequence[DotenvSource], *, brain_home_dotenv: Path
) -> str:
    """Explain a missing ``DATABASE_URL`` in terms of the chain that was searched.

    Two genuinely different faults get two different messages:

    * Nothing usable was loaded — no config file exists anywhere (or the one
      that does is a broken link / unreadable). The fix is to create or repair
      a file, so the message points at ``brain setup``.
    * Something WAS loaded but does not define the key. The fix is to edit a
      file that already exists, and the message must not read as
      "no config found" or it sends the user hunting for the wrong problem.

    Every candidate is listed with its real absolute path and per-path state so
    the reader can see which link of the chain is dead.
    """
    width = max((len(str(s.path)) for s in sources), default=0)
    listing = "\n".join(
        f"  {str(s.path):<{width}}  ({_dotenv_state_label(s)})" for s in sources
    )
    loaded = [s for s in sources if s.loaded]
    if not loaded:
        # A path that is THERE but unusable (broken link, directory, bad
        # permissions) must not be described as "not found" — the remedy is to
        # repair it, not to create a second one.
        broken = [s for s in sources if not s.exists and s.path.is_symlink()]
        present_but_unusable = [s for s in sources if s.exists] + broken
        header = (
            "No usable .env file was found:"
            if present_but_unusable
            else "No .env file was found in any of:"
        )
        # `brain setup` NEVER clobbers an existing path (see
        # brain.setup.provision_brain_home_dotenv), so on a dangling link it is
        # a no-op and "run brain setup" would be a wrong remedy that reproduces
        # the identical error. The link must be removed first. Wording is kept
        # byte-identical to `brain doctor`'s remedy for the same state so the
        # two surfaces cannot drift.
        remedy = (
            f"{broken[0].path} is a symlink whose target no longer exists.\n"
            f"Fix: rm {broken[0].path} && brain setup"
            if broken
            else f"Run `brain setup` to create {brain_home_dotenv} "
            "(or export DATABASE_URL)."
        )
        return f"DATABASE_URL is not set.\n{header}\n{listing}\n{remedy}"
    loaded_paths = ", ".join(str(s.path) for s in loaded)
    return (
        "DATABASE_URL is not set.\n"
        ".env files searched (highest precedence first):\n"
        f"{listing}\n"
        f"Config WAS found and loaded from: {loaded_paths}\n"
        "— it just does not define DATABASE_URL. Add a `DATABASE_URL=...` line "
        f"to {loaded[0].path} (see .env.example), or export DATABASE_URL."
    )

