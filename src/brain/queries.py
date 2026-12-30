"""Shared read-side SQL helpers used by both the CLI and the MCP server.

This module exists to avoid duplicating identical SELECTs and prefix-resolution
logic across two callers. The helpers raise plain :mod:`brain.errors`
exceptions so each caller can map them to its own framework's error type.

Over the 800-line ceiling (CLAUDE.md). It is a flat collection of read helpers,
cohesive and low-coupling, so splitting it buys nothing. No live count is quoted
here on purpose -- re-derive with ``wc -l src/brain/queries.py``.

**Why it grew on master (+16 vs e6d6e47):** ``list_documents``' ORDER BY was not
a total order, so a bounded fetch was not a prefix of the unbounded one; the
added lines are the tiebreaker plus the comment explaining why it is
load-bearing.

**Why it grew on the ``brain ui`` branch (+9):** nine lines inside
:func:`resolve_person_to_keys`, all comment -- it now passes
``exclude_confidential=False`` to :func:`brain.people.aggregate_people`, whose
default turned fail-closed for the published People Hub. The flag is inert for
this caller (identities come from ``directory_entries``, not from the doc scan),
and the comment exists to say so -- an inherited fail-closed default in a
query-filter resolver would be a policy decision nobody made. (Since RM-46 it
passes ``public_only`` instead, and the flag is live; see the next paragraph.)

**Why it grew for RM-46 (+5, ``e569ccb2``):** ``resolve_person_to_keys`` takes
``public_only``, so over HTTP a person no non-confidential document names is
unknown; the reason is inline there. (This pointer was owed since then.)

**Why it grew for the watch round trip:** :class:`PersonMatch` carries
``directory_name``, the untitled directory key; its docstring says why.

**Why it grew in PR-M (U2-11):** ``doc_date`` on :class:`DocumentRow`, filled by
:func:`fetch_document`, so the note header can show the same date every listing
row shows instead of the sync-reset ``ingested_at``. Reasoned inline at the field.

E2a keeps guarded sensitivity upgrades with their one shared writer. See set_document_sensitivity.

These reasons are recorded here and inline at their points of growth, as the
ceiling rule requires.
"""
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
import yaml
from psycopg import sql

from .embedding_targets import (
    embedding_index_name,
    validate_embedding_target,
)
from .errors import (
    IdPrefixAmbiguous,
    IdPrefixNotFound,
    IdPrefixNotHex,
    IdPrefixTooShort,
    PersonAmbiguous,
    PersonNotFound,
)
from .ingest import Embedder
from .sensitivity import DEFAULT_SENSITIVITY, normalize_level

# libyaml's C loader parses the flat scalar frontmatter mappings ~11x faster
# than the pure-Python SafeLoader while returning identical values; fall back to
# the pure-Python loader when the C extension is unavailable so mirror-drift
# behavior is unchanged on those builds.
try:
    from yaml import CSafeLoader as _FrontmatterLoader
except ImportError:  # pragma: no cover - libyaml ships in supported envs
    from yaml import SafeLoader as _FrontmatterLoader  # type: ignore[assignment]

# pgvector 0.8.x caps HNSW (and IVFFlat) at 2000 dims for ``vector`` and 4000
# for ``halfvec``. Backends with native dims at or below this limit get an
# HNSW cosine index at finalize time; higher-dim backends (Qwen3 at 4096)
# use sequential scan, acceptable at personal-corpus scale.
_PGVECTOR_HNSW_DIM_CAP = 2000

# UUID prefixes consist solely of hex digits and hyphens; anything else is
# rejected before reaching SQL so user-supplied `_` / `%` cannot act as LIKE
# wildcards.
_UUID_PREFIX_RE = re.compile(r"[0-9a-f-]+")
_MIN_PREFIX_LEN = 6


@dataclass
class DocumentRow:
    """A document row joined with its source kind, used by show + list views."""

    id: str
    title: str
    content_type: str
    tags: list[str]
    source_kind: str | None
    ingested_at: datetime | None
    # Show-only fields. Populated by :func:`fetch_document`; ``None`` after
    # :func:`list_documents` (which returns the lighter projection).
    content: str | None = None
    source_path: str | None = None
    # Wave Q1-D — per-document auto-summary. Populated by
    # :func:`fetch_document` (so ``brain show`` + MCP ``brain_show`` can
    # surface it); :func:`list_documents` leaves them at ``None`` to keep
    # the listing projection cheap.
    summary: str | None = None
    summary_model: str | None = None
    summary_at: datetime | None = None
    # F6 trust boundary (migration 026). Defaulted so every existing
    # ``DocumentRow(...)`` construction — including projections that do not
    # select the column — keeps compiling unchanged. Populated by
    # :func:`fetch_document` and :func:`list_documents`.
    sensitivity: str = DEFAULT_SENSITIVITY
    # Ceiling growth (PR-M, U2-11): the generated ``coalesce(sent_at,
    # ingested_at)`` column (migration 021), the date the discovery rows rank and
    # show. ``ingested_at`` alone is reset by every vault sync, so a note header
    # built on it disagreed with the list that led to it. Populated by
    # :func:`fetch_document` only.
    doc_date: datetime | None = None


def resolve_document_prefix(conn: psycopg.Connection[Any], prefix: str) -> str:
    """Resolve a UUID prefix (min 6 chars) to a full document id.

    Raises :class:`IdPrefixTooShort`, :class:`IdPrefixNotHex`,
    :class:`IdPrefixNotFound`, or :class:`IdPrefixAmbiguous` so the caller can
    map to its framework's user-facing error type.
    """
    if len(prefix) < _MIN_PREFIX_LEN:
        raise IdPrefixTooShort("id prefix must be at least 6 characters")
    if not _UUID_PREFIX_RE.fullmatch(prefix):
        raise IdPrefixNotHex(
            "id prefix must contain only hex digits and hyphens"
        )
    rows = conn.execute(
        "SELECT id::text FROM documents WHERE id::text LIKE %s",
        (prefix + "%",),
    ).fetchall()
    if not rows:
        raise IdPrefixNotFound(prefix)
    if len(rows) > 1:
        raise IdPrefixAmbiguous(prefix)
    return str(rows[0][0])


@dataclass(frozen=True)
class PersonMatch:
    """Resolved person → participant-key list for SQL array-overlap filtering.

    ``keys`` is the lower-cased list of every identifier (display name +
    emails + their ``"Display <email>"`` combination forms) that should
    overlap with a doc's ``documents.participants`` array to count as a
    match. Q1-C uses this to power ``--person`` on ``brain search`` /
    ``brain explain`` / MCP ``brain_search``.

    ``directory_name`` is the matched record's own directory key, before
    title-casing. Grew (see the module docstring): ``str.title()`` does not
    round-trip every name (a word starting ``ı`` becomes ``I``), so a caller
    that saves the person to resolve again later (an HTTP-added watch) saves
    this, which always resolves back to the same person.
    """

    display_name: str
    keys: list[str]
    directory_name: str


def _canonicalize_display_name(name: str) -> str:
    """Reduce a display name to a comparison-only canonical form.

    Treats common identity-equivalent variants as the same person:
    ``"person-x person-j"`` and ``"person-x.person-j"`` and ``"person-j"`` and
    ``"person-x  person-j"`` all canonicalize to ``"person-j person-j"``. Used
    inside :func:`resolve_person_to_keys` to dedupe step-3 substring hits
    that point at one logical person stored under several formattings —
    common when directory entries come from both Gmail header names and
    Krisp speaker labels for the same individual.

    The canonical form is NOT used for storage or display — only for
    grouping aggregate_people records inside the resolver. Mirror writes
    keep the original casing.
    """
    folded = name.strip().casefold()
    # Treat dots / underscores / hyphens as word separators so
    # "person-x.person-j" canonicalizes to "person-j person-j".
    for sep in (".", "_", "-"):
        folded = folded.replace(sep, " ")
    # Collapse runs of whitespace (incl. NBSP) to a single space.
    return " ".join(folded.split())


def _expand_person_keys(display_name: str, emails: list[str]) -> list[str]:
    """Build the SQL-overlap key list for one person.

    ``documents.participants`` is a free-form ``TEXT[]`` written by ingest
    extractors. Gmail emits a mix of bare emails (``alice@x.com``) and
    ``"Display <email>"`` combination strings; Krisp emits display names
    only. To match all three forms with a single GIN-friendly ``&&``
    overlap predicate, we expand each person's identity into every form
    they might have been recorded under and let the array operator do
    the union.

    Returns the deduplicated list, sorted for determinism so tests +
    explain payloads stay byte-stable across runs.
    """
    keys: set[str] = set()
    name = (display_name or "").strip().lower()
    if name:
        keys.add(name)
    lowered_emails: list[str] = []
    for raw in emails:
        if not raw:
            continue
        normalized = raw.strip().lower()
        if not normalized:
            continue
        keys.add(normalized)
        lowered_emails.append(normalized)
    # ``Display <email>`` combination form — Gmail emits this for any
    # header where the sender / recipient had a display-name component.
    if name:
        for email in lowered_emails:
            keys.add(f"{name} <{email}>")
    return sorted(keys)


def _expand_keys_with_directory_variants(
    conn: psycopg.Connection[Any], *, display_name: str, emails: list[str]
) -> list[str]:
    """Expand person keys across every RAW directory display-name variant.

    :func:`brain.people.aggregate_people` collapses separator /
    ordering variants of one person (``jane.doe`` vs ``Jane Doe``) into a
    single canonical record, so the resolver only ever sees the canonical
    display name. Docs, however, store ``participants`` under whichever RAW
    variant their source emitted — Gmail dot-form headers vs Krisp space-form
    speaker labels. A variant whose combo key is never emitted makes its docs
    silently invisible to ``--person`` (Wave A.2, Codex Q1 HIGH). Re-fetch the
    raw variants (linked by shared email or identical canonical key) and union
    the expansion over all of them.
    """
    from .person_name import normalize_person_name

    keys: set[str] = set(_expand_person_keys(display_name, emails))
    base = normalize_person_name(display_name)
    canonical_key = base.canonical_key if base is not None else None
    email_set = {e.strip().lower() for e in emails if e and e.strip()}
    rows = conn.execute(
        "SELECT DISTINCT display_name, email FROM directory_entries "
        "WHERE display_name <> ''"
    ).fetchall()
    for raw_name, raw_email in rows:
        linked = (raw_email or "").strip().lower() in email_set
        if not linked and canonical_key is not None:
            normalized = normalize_person_name(raw_name)
            linked = normalized is not None and normalized.canonical_key == canonical_key
        if linked:
            keys.update(_expand_person_keys(raw_name, emails))
    return sorted(keys)


def resolve_person_to_keys(
    conn: psycopg.Connection[Any], name_or_email: str, *, public_only: bool = False
) -> PersonMatch:
    """Resolve a ``--person`` argument to a participant-key set.

    Resolution order (mirrors ``brain people <name>``):

    1. Exact email match (case-insensitive) against any
       ``directory_entries.email``.
    2. Exact display-name match against ``directory_entries.display_name``
       (case-folded).
    3. Case-insensitive substring on ``display_name``; alpha-first
       tiebreak when multiple records match.

    Per plan §3.b D16, the resolver calls
    :func:`brain.people.aggregate_people` with
    ``min_docs=0`` and ``owner_keys=frozenset()`` so query-time
    ``--person`` filters see every known person — including the corpus
    owner and curated-but-low-doc-count entries that the People Hub UI
    threshold would filter out. The UI's display rules should not gate
    a query filter.

    Raises:
        PersonAmbiguous: Multiple persons matched at step (2) or (3).
            The ``candidates`` attribute carries the top-5 display names
            for caller-side disambiguation messages.
        PersonNotFound: No match at any step.
    """
    # Late import: keeps ``brain.queries`` import-cheap for non-search
    # code paths (the aggregation layer pulls in the vault subtree).
    from .people import aggregate_people, humanize_display_name

    needle = name_or_email.strip().casefold()
    if not needle:
        raise PersonNotFound(name_or_email)

    # ``exclude_confidential`` is passed explicitly, never inherited: this
    # resolver maps a ``--person`` argument onto an IDENTITY, and identities
    # come from ``directory_entries``, not from the doc scan, so on the local
    # surfaces (``public_only=False``) the flag cannot narrow the answer and
    # display rules must not gate a query filter. Over HTTP (``public_only``)
    # it is live: it narrows each record's ``docs`` to non-confidential ones,
    # which the filter below reads. Inheriting a fail-closed default here
    # would be a silent policy decision; this states the policy instead.
    # (Until 2026-12-25 this said the flag was always False and inert.)
    records = aggregate_people(
        conn, owner_keys=frozenset(), min_docs=0, exclude_confidential=public_only
    )
    if public_only:
        # RM-46 (sec-118b N1): over HTTP without --include-confidential, a person
        # no non-confidential document names is UNKNOWN, so neither a unique
        # match nor an ambiguity's candidate list can enumerate them.
        records = [rec for rec in records if rec.docs]

    # Step 1 — exact email match.
    for rec in records:
        for email in rec.all_emails:
            if email.casefold() == needle:
                return PersonMatch(
                    display_name=humanize_display_name(rec.display_name),
                    directory_name=rec.display_name,
                    keys=_expand_keys_with_directory_variants(
                        conn, display_name=rec.display_name, emails=rec.all_emails
                    ),
                )

    def _merge_or_ambiguous(hits: list[Any]) -> PersonMatch | None:
        """Group hits by canonical display name. Single canonical group →
        merge all hit records' keys into one PersonMatch. Multiple canonical
        groups → raise PersonAmbiguous with the deduplicated candidate set.
        Returns None when ``hits`` is empty so callers fall through.

        This is what distinguishes "person-x person-j" + "person-x.person-j" (same
        canonical, one logical person, MERGE) from "John Smith" + "John
        Smith Jr" (different canonicals, two people, AMBIGUOUS).
        """
        if not hits:
            return None
        grouped: dict[str, list[Any]] = {}
        for rec in hits:
            grouped.setdefault(_canonicalize_display_name(rec.display_name), []).append(rec)
        if len(grouped) == 1:
            members = next(iter(grouped.values()))
            merged_emails: list[str] = []
            seen: set[str] = set()
            for rec in members:
                for email in rec.all_emails:
                    if email and email.lower() not in seen:
                        seen.add(email.lower())
                        merged_emails.append(email)
            # Prefer the humanized display name from the alphabetically-first
            # record so output stays deterministic across runs.
            canonical_rec = sorted(members, key=lambda r: r.display_name)[0]
            return PersonMatch(
                display_name=humanize_display_name(canonical_rec.display_name),
                directory_name=canonical_rec.display_name,
                keys=_expand_keys_with_directory_variants(
                    conn,
                    display_name=canonical_rec.display_name,
                    emails=merged_emails,
                ),
            )
        raise PersonAmbiguous(
            name_or_email,
            sorted(humanize_display_name(members[0].display_name) for members in grouped.values()),
        )

    # Step 2 — canonical-name exact match. Compares the canonical form of
    # each record against the canonical form of the needle so equivalents
    # like ``"person-x person-j"`` / ``"person-x.person-j"`` / ``"person-j"``
    # all match the query ``"person-j person-j"`` at this strict-identity tier.
    canonical_needle = _canonicalize_display_name(name_or_email)
    exact_name_hits = [
        rec
        for rec in records
        if _canonicalize_display_name(rec.display_name) == canonical_needle
    ]
    if (match := _merge_or_ambiguous(exact_name_hits)) is not None:
        return match

    # Step 3 — canonical-name substring match. Same canonicalization rules
    # so a query like ``"person-j"`` catches both ``"person-x person-j"`` and
    # ``"person-x.person-j"`` (both canonicalize to ``"person-j person-j"``, both
    # contain ``"person-j"``). The merge pass then collapses them into one
    # PersonMatch.
    substring_hits = [
        rec
        for rec in records
        if canonical_needle in _canonicalize_display_name(rec.display_name)
    ]
    if (match := _merge_or_ambiguous(substring_hits)) is not None:
        return match

    raise PersonNotFound(name_or_email)


def fetch_document(conn: psycopg.Connection[Any], document_id: str) -> DocumentRow | None:
    """Return the full document row for ``document_id`` (or ``None`` if missing).

    Includes the document body, ``source_path``, and the Q1-D summary
    triple; pair with :func:`resolve_document_prefix` when the caller has
    a prefix instead.
    """
    row = conn.execute(
        """
        SELECT d.id::text, d.title, d.content, d.content_type, d.tags,
               d.source_path, d.ingested_at, s.kind,
               d.summary, d.summary_model, d.summary_at, d.sensitivity,
               d.doc_date
        FROM documents d
        LEFT JOIN sources s ON s.id = d.source_id
        WHERE d.id = %s
        """,
        (document_id,),
    ).fetchone()
    if row is None:
        return None
    return DocumentRow(
        id=row[0],
        title=row[1],
        content=row[2],
        content_type=row[3],
        tags=list(row[4] or []),
        source_path=row[5],
        ingested_at=row[6],
        source_kind=row[7],
        summary=row[8],
        summary_model=row[9],
        summary_at=row[10],
        # F6: selected here so MCP ``brain_show`` can decide whether to withhold
        # the body it just read. A consumer that must gate on sensitivity has to
        # receive it in the SAME fetch as the content, or the gate races the read.
        sensitivity=row[11],
        doc_date=row[12],
    )


def fetch_document_summary(
    conn: psycopg.Connection[Any], document_id: str
) -> tuple[str, str | None] | None:
    """Return ``(title, summary)`` for ``document_id`` (or ``None`` if missing).

    The summary-only projection used by the Plan 04 audio bundle path. It
    deliberately selects ``title`` + ``summary`` ONLY — never ``content`` — so a
    full document body can never be loaded into the LLM script prompt (the audio
    privacy contract). :func:`fetch_document` always selects ``d.content`` and so
    is never called from the audio bundle path.

    ``summary`` is ``None`` for a not-yet-enriched document; the caller falls
    back to the title alone in that case.
    """
    row = conn.execute(
        "SELECT title, summary FROM documents WHERE id = %s",
        (document_id,),
    ).fetchone()
    if row is None:
        return None
    return (row[0], row[1])


@dataclass(frozen=True)
class UnenrichedDocument:
    """One row from :func:`iter_unenriched_documents` — the backfill driver.

    Carries just enough state for :class:`brain.enrichment.OllamaEnricher`
    to summarize the doc and for the caller to write the result back. The
    backfill loop reads this in batches via keyset pagination so memory
    stays bounded on a large corpus.
    """

    id: str
    title: str
    content: str


def iter_unenriched_documents(
    conn: psycopg.Connection[Any],
    *,
    batch_size: int = 32,
    current_model: str | None = None,
) -> Iterator[list[UnenrichedDocument]]:
    """Yield batches of documents that need enrichment.

    Uses keyset pagination over ``documents.id`` (same shape as
    :func:`iter_chunks_missing_embedding`) so the in-memory footprint stays
    bounded regardless of corpus size.

    Eligibility:

    - ``current_model is None`` (default) → rows with ``summary IS NULL``
      only. Backed by the partial index ``idx_documents_summary_null``.
    - ``current_model is not None`` → rows with ``summary IS NULL`` OR
      ``summary_model IS DISTINCT FROM current_model``. Lets the backfill
      loop re-enrich after a ``BRAIN_ENRICH_MODEL`` upgrade: an existing
      summary generated by the OLD model is considered stale relative to
      the NEW model, so the new model's improvements propagate to the
      whole corpus. The ``IS DISTINCT FROM`` (vs ``<>``) is critical —
      it matches NULL-summary rows whose ``summary_model`` is also NULL
      without an explicit NULL check.

    The iterator does NOT do any LLM work itself — the backfill loop in
    :func:`brain.cli.enrich` is what calls the enricher and writes
    ``summary`` / ``summary_model`` / ``summary_at`` back. That keeps this
    helper pure / test-friendly.
    """
    if current_model is None:
        base_where = "summary IS NULL"
        params_base: tuple[Any, ...] = ()
    else:
        base_where = (
            "(summary IS NULL OR summary_model IS DISTINCT FROM %s)"
        )
        params_base = (current_model,)

    last_id: str | None = None
    while True:
        if last_id is None:
            rows = conn.execute(
                f"SELECT id::text, title, content FROM documents "
                f"WHERE {base_where} "
                f"ORDER BY id LIMIT %s",
                (*params_base, batch_size),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT id::text, title, content FROM documents "
                f"WHERE {base_where} AND id > %s::uuid "
                f"ORDER BY id LIMIT %s",
                (*params_base, last_id, batch_size),
            ).fetchall()
        if not rows:
            return
        last_id = str(rows[-1][0])
        yield [
            UnenrichedDocument(id=str(r[0]), title=str(r[1]), content=str(r[2]))
            for r in rows
        ]


def count_unenriched_documents(
    conn: psycopg.Connection[Any], *, current_model: str | None = None
) -> int:
    """Return the number of documents that need enrichment.

    Mirrors the eligibility rules of :func:`iter_unenriched_documents`:
    ``current_model is None`` counts ``summary IS NULL`` rows only;
    ``current_model is not None`` also counts rows whose ``summary_model``
    differs from the supplied model (model-upgrade staleness).
    """
    if current_model is None:
        row = conn.execute(
            "SELECT count(*) FROM documents WHERE summary IS NULL"
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT count(*) FROM documents "
            "WHERE summary IS NULL "
            "OR summary_model IS DISTINCT FROM %s",
            (current_model,),
        ).fetchone()
    assert row is not None
    return int(row[0])


def list_existing_tags(
    conn: psycopg.Connection[Any], *, min_doc_count: int = 1
) -> list[str]:
    """Return every tag currently on documents, normalized + alpha-sorted.

    Used by ``brain tag --auto`` to feed the LLM the existing tag vocabulary
    so it preferentially proposes from it. Drafts are NOT excluded — they
    can still contribute to vocabulary. Stable alpha sort makes test
    fixtures byte-stable.

    ``min_doc_count`` is the inclusive lower bound on how many docs must
    already carry a tag for it to count. Q1-D ships with the default
    ``min_doc_count=1`` (every tag counts); a future caller can require an
    established tag (``min_doc_count > 1``) without a schema change.
    """
    rows = conn.execute(
        """
        SELECT t, COUNT(*) AS n
        FROM documents, unnest(tags) AS t
        GROUP BY t
        HAVING COUNT(*) >= %s
        ORDER BY t
        """,
        (min_doc_count,),
    ).fetchall()
    return [str(r[0]) for r in rows]


def list_documents(
    conn: psycopg.Connection[Any],
    *,
    source: str | None = None,
    tag: str | None = None,
    sensitivity: str | None = None,
    limit: int = 20,
) -> list[DocumentRow]:
    """Return up to ``limit`` documents (most-recently-ingested first).

    Ties on ``ingested_at`` break on ``id`` so the ordering is total and a
    smaller ``limit`` always yields a prefix of a larger one.

    Optional ``source``, ``tag``, and ``sensitivity`` filters mirror
    ``brain list``. The returned rows omit the document body (``content``) and
    ``source_path`` to keep the projection cheap.

    ``sensitivity`` (F6) defaults to ``None`` = both tiers, so an unfiltered
    ``brain list`` is unchanged. The column itself is always selected and
    returned, because ``brain list``'s job is to show the user what state their
    corpus is in — a tier you cannot see is a tier you will forget you set.
    """
    where = ["TRUE"]
    params: list[Any] = []
    if source:
        where.append("s.kind = %s")
        params.append(source)
    if tag:
        where.append("%s = ANY(d.tags)")
        params.append(tag)
    if sensitivity is not None:
        # Validated against the closed literal set BEFORE it reaches SQL, and
        # then bound as a parameter regardless. Belt and braces: the CHECK
        # constraint would reject a bad value on write, but a bad value on READ
        # would otherwise silently return zero rows and read as "nothing is
        # marked" — the most misleading possible answer to this question.
        where.append("d.sensitivity = %s")
        params.append(normalize_level(sensitivity))
    sql = f"""
        SELECT d.id::text, d.title, d.content_type, d.tags, s.kind, d.ingested_at,
               d.sensitivity
        FROM documents d
        LEFT JOIN sources s ON s.id = d.source_id
        WHERE {" AND ".join(where)}
        -- ``d.id`` makes this sort TOTAL. ``ingested_at`` alone ties freely:
        -- a directory ingest writes many rows inside one transaction and
        -- ``now()`` is the transaction timestamp, so a whole batch shares one
        -- value. Under a tie PostgreSQL may order a bounded (top-N) plan
        -- differently from the unbounded one, so paging with different
        -- ``limit`` values could show the same doc twice or skip one.
        ORDER BY d.ingested_at DESC, d.id
        LIMIT %s
    """
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    return [
        DocumentRow(
            id=r[0],
            title=r[1],
            content_type=r[2],
            tags=list(r[3] or []),
            source_kind=r[4],
            ingested_at=r[5],
            sensitivity=r[6],
        )
        for r in rows
    ]


def set_document_sensitivity(
    conn: psycopg.Connection[Any], *, document_id: str, level: str, vault_root: Path | None = None,
) -> bool:
    """Set ``documents.sensitivity``; return ``True`` iff the row actually changed.

    The boolean return is what makes the CLI's idempotent no-op message
    (``"<id> is already confidential"``) truthful without a second round-trip:
    the ``sensitivity <> %s`` guard means an already-at-that-level row matches
    zero rows, so ``rowcount == 0`` distinguishes "no change needed" from
    "changed" — and never from "not found", which the caller has already
    established via :func:`resolve_document_prefix`.

    ``updated_at=NOW()`` is deliberate and is a cross-wave obligation from F9:
    changing a document's trust tier IS a change to the user's knowledge about
    that document, so ``--updated-after`` must surface it. Contrast the
    maintenance jobs (enrichment backfill, tag normalization), which
    deliberately do NOT bump it.

    A direct ``UPDATE`` rather than a 15th ``update_document`` parameter (spec
    Q5): sensitivity never triggers re-chunking or re-embedding, so routing it
    through that 300-line function would add branch surface for no behavioural
    gain. Managed files publish through the journal. Callers still propagate
    changes to authored notes and to fences on linked documents.

    Raises :class:`~brain.errors.SensitivityError` on an invalid level, before
    any SQL runs.
    """
    # E2a ceiling exception. This shared writer must enforce the same
    # transaction and escalation policy for single and bulk operations.
    validated = normalize_level(level)
    from .vault import mirror_journal as journal
    from .vault import mirrors

    statement = (
        "UPDATE documents SET sensitivity=%s, updated_at=NOW() "
        "WHERE id=%s AND sensitivity <> %s"
    )
    parameters = (validated, document_id, validated)
    try:
        with mirrors.transaction(conn, document_id, vault_root, managed_only=True) as publication:
            changed = conn.execute(statement, parameters).rowcount > 0
            if publication and changed:
                publication.stage(document_id)
            return changed
    except journal.Unavailable:
        raise
    except journal.MirrorError:
        if validated != "confidential":
            raise
        # A conflicting mirror must not prevent protection. Never force it onto
        # disk, retire an old claim or automatically clear a disclosure warning.
        with journal.guard(conn, document_id, protecting=True):
            conn.execute(statement, parameters)
        if vault_root is not None:
            from contextlib import suppress

            from .vault.derived_links.fence import refresh_fences_naming

            # The caller must stop publishing even if every partner was scrubbed.
            with suppress(journal.MirrorError, OSError, psycopg.Error):
                refresh_fences_naming(conn, document_id, vault_path=vault_root)
        raise journal.ProtectionPending() from None


@dataclass
class StatusCounts:
    """Aggregate counts for ``brain status`` / ``brain_status``.

    Each caller (CLI vs MCP) formats this into its own response shape.
    """

    documents: int
    chunks: int
    sources: int
    last_ingest: datetime | None
    by_kind: list[tuple[str, int]]


def summary_counts(conn: psycopg.Connection[Any]) -> StatusCounts:
    """Aggregate counts for ``status`` / ``brain_status``. Single round-trip via CTE.

    Replaces five sequential SELECTs with one CTE query so ``brain status``
    and the MCP ``brain_status`` tool each pay one network round-trip instead
    of five. The return type (:class:`StatusCounts`) is unchanged.
    """
    row = conn.execute(
        """
        WITH
          doc_stats AS (
            SELECT count(*)            AS doc_count,
                   max(ingested_at)    AS last_ingest
            FROM documents
          ),
          chunk_count AS (
            SELECT count(*) AS n FROM chunks
          ),
          source_count AS (
            SELECT count(*) AS n FROM sources
          ),
          by_kind AS (
            SELECT coalesce(s.kind, 'manual') AS kind,
                   count(*)                    AS n
            FROM documents d
            LEFT JOIN sources s ON s.id = d.source_id
            GROUP BY 1
          )
        SELECT
          (SELECT doc_count   FROM doc_stats),
          (SELECT last_ingest FROM doc_stats),
          (SELECT n           FROM chunk_count),
          (SELECT n           FROM source_count),
          (SELECT json_agg(json_build_array(kind, n) ORDER BY n DESC)
           FROM by_kind)
        """
    ).fetchone()
    assert row is not None  # constant-expression SELECT always yields one row
    doc_count, last_ingest, chunk_count, source_count, by_kind_json = row
    by_kind: list[tuple[str, int]] = (
        [(str(item[0]), int(item[1])) for item in by_kind_json]
        if by_kind_json is not None
        else []
    )
    return StatusCounts(
        documents=int(doc_count),
        chunks=int(chunk_count),
        sources=int(source_count),
        last_ingest=last_ingest,
        by_kind=by_kind,
    )


@dataclass
class NullEmbeddingChunk:
    """A chunk whose embedding is NULL and needs backfill."""

    id: str
    content: str


#: SQL fragment excluding chunks whose parent document is not ``normal``.
#: A literal — no caller value is interpolated — so it is safe to splice into
#: statement text. Correlated EXISTS rather than a JOIN so the surrounding
#: keyset pagination over ``chunks.id`` keeps its simple single-table shape.
_NORMAL_DOC_ONLY = (
    "EXISTS (SELECT 1 FROM documents d "
    "WHERE d.id = chunks.document_id AND d.sensitivity = 'normal')"
)


def _chunk_embedding_conditions(
    *, include_embedded: bool, exclude_confidential: bool
) -> list[str]:
    """Assemble the chunk-selection conditions shared by the two reembed helpers.

    Extracted so the iterator and the counter can never disagree about which
    rows are in scope. They previously duplicated the clause as three separate
    hand-spliced strings, which is exactly the shape that drifts once a third
    condition appears — and a counter that disagrees with its iterator shows up
    as a progress bar that never reaches its total.

    Every element returned is a module-level literal; no caller value is ever
    placed in statement text.
    """
    conditions: list[str] = []
    if not include_embedded:
        conditions.append("embedding IS NULL")
    if exclude_confidential:
        conditions.append(_NORMAL_DOC_ONLY)
    return conditions


def _where_clause(conditions: list[str]) -> str:
    """Join literal conditions into a ``WHERE`` clause, or ``""`` when there are none."""
    return f"WHERE {' AND '.join(conditions)}" if conditions else ""


def iter_chunks_missing_embedding(
    conn: psycopg.Connection[Any],
    *,
    batch_size: int = 32,
    include_embedded: bool = False,
    exclude_confidential: bool = False,
) -> Iterator[list[NullEmbeddingChunk]]:
    """Yield batches of chunks whose embedding is NULL.

    Uses keyset pagination over ``chunks.id`` (UUID, ordered) so the
    in-memory footprint stays bounded even on a brain with hundreds of
    thousands of chunks — only one batch's content is materialized at a
    time. Keyset (rather than a server-side ``DECLARE CURSOR``) sidesteps
    the autocommit/transaction subtleties that would arise from issuing
    UPDATEs on the same connection while a named cursor is open.

    The iterator advances on ``id`` rather than re-running ``LIMIT N``
    against the NULL-set so that callers which inspect rows *without*
    backfilling them (e.g. tests) still see every NULL row exactly once.

    When ``include_embedded=True``, the ``embedding IS NULL`` filter is
    dropped — the iterator yields every chunk in the table. Used by
    ``brain reembed --all`` to re-embed an entire corpus after switching
    embedder backends.

    ``exclude_confidential=True`` (F6) additionally skips chunks belonging to a
    confidential document. ``brain reembed`` passes it when the active embedder
    is hosted — without it, ``reembed`` would immediately undo the ingest-time
    egress veto by shipping every previously-withheld body to the hosted service
    in one batch, which is the single worst way this boundary could fail.
    """
    conditions = _chunk_embedding_conditions(
        include_embedded=include_embedded,
        exclude_confidential=exclude_confidential,
    )
    last_id: str | None = None
    while True:
        if last_id is None:
            where = _where_clause(conditions)
            params: tuple[Any, ...] = (batch_size,)
        else:
            where = _where_clause([*conditions, "id > %s::uuid"])
            params = (last_id, batch_size)
        rows = conn.execute(
            f"SELECT id::text, content FROM chunks {where} ORDER BY id LIMIT %s",
            params,
        ).fetchall()
        if not rows:
            return
        last_id = str(rows[-1][0])
        yield [NullEmbeddingChunk(id=str(r[0]), content=str(r[1])) for r in rows]


def count_chunks_missing_embedding(
    conn: psycopg.Connection[Any],
    *,
    include_embedded: bool = False,
    exclude_confidential: bool = False,
) -> int:
    """Return the number of chunks whose embedding is NULL.

    When ``include_embedded=True``, returns the total chunk count instead.
    ``exclude_confidential=True`` (F6) excludes chunks of confidential
    documents, so ``brain reembed``'s progress total under a hosted embedder
    describes the work it will actually do rather than the work it is about to
    refuse.
    """
    where = _where_clause(
        _chunk_embedding_conditions(
            include_embedded=include_embedded,
            exclude_confidential=exclude_confidential,
        )
    )
    row = conn.execute(f"SELECT count(*) FROM chunks {where}").fetchone()
    assert row is not None  # count(*) always yields one row
    return int(row[0])


@dataclass(frozen=True)
class ScannableDocument:
    """One document projected for the ``brain backfill scan-secrets`` sweep.

    Frozen because the sweep must never mutate what it scanned: the redaction
    path rebuilds content through ``update_document`` rather than editing this
    in place, so an accidental attribute write here could only ever produce a
    divergence between what was scanned and what was stored.
    """

    id: str
    title: str
    content: str
    source_kind: str | None
    sensitivity: str


def iter_documents_for_secret_scan(
    conn: psycopg.Connection[Any], *, batch: int = 200
) -> Iterator[ScannableDocument]:
    """Yield every document, keyset-paged, for the F4/F6 corpus secret sweep.

    Keyset pagination over ``documents.id`` rather than ``OFFSET``: the sweep's
    ``--action redact`` path WRITES to the rows it is walking, and ``OFFSET``
    would silently skip records whenever a write reordered the underlying scan.
    Advancing on the last id read is stable under concurrent modification of
    rows already passed.

    Yields one document at a time while fetching in batches of ``batch``, so a
    1,376-document corpus never materializes at once — the bodies are the
    largest column in the schema and loading them all would dwarf the rest of
    the process.
    """
    last_id: str | None = None
    while True:
        if last_id is None:
            rows = conn.execute(
                """
                SELECT d.id::text, d.title, d.content, s.kind, d.sensitivity
                FROM documents d
                LEFT JOIN sources s ON s.id = d.source_id
                ORDER BY d.id
                LIMIT %s
                """,
                (batch,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT d.id::text, d.title, d.content, s.kind, d.sensitivity
                FROM documents d
                LEFT JOIN sources s ON s.id = d.source_id
                WHERE d.id > %s::uuid
                ORDER BY d.id
                LIMIT %s
                """,
                (last_id, batch),
            ).fetchall()
        if not rows:
            return
        last_id = str(rows[-1][0])
        for row in rows:
            yield ScannableDocument(
                id=str(row[0]),
                title=str(row[1]),
                content=str(row[2] or ""),
                source_kind=row[3],
                sensitivity=str(row[4]),
            )


def count_confidential_documents(conn: psycopg.Connection[Any]) -> int:
    """Count documents at a non-``normal`` sensitivity tier.

    Drives ``brain reembed``'s finalize decision: ``finalize_embedding_index``
    applies ``NOT NULL`` to ``chunks.embedding``, which cannot hold while
    confidential documents are deliberately carrying NULL embeddings under a
    hosted embedder. Without this check the user would be forced to choose
    between the HNSW index and the trust boundary — and would discover it as a
    constraint-violation crash rather than a message.

    Hits the migration-026 partial index (``WHERE sensitivity <> 'normal'``),
    so it stays cheap even on a large corpus.
    """
    row = conn.execute(
        "SELECT count(*) FROM documents WHERE sensitivity <> %s",
        (DEFAULT_SENSITIVITY,),
    ).fetchone()
    assert row is not None
    return int(row[0])


def iter_all_document_ids(
    conn: psycopg.Connection[Any], *, batch_size: int = 256
) -> Iterator[list[str]]:
    """Yield batches of every document id in ascending ``id`` order.

    Drives ``brain graphrag build --backfill`` — the batch equivalent of the
    per-document graph reconcile hook. Uses keyset pagination over
    ``documents.id`` (UUID, ordered) so the in-memory footprint stays bounded on
    a large corpus, mirroring :func:`iter_chunks_missing_embedding` /
    :func:`iter_unenriched_documents`.

    The deterministic ascending-id order is what makes a build resumable: a
    re-run after an interruption revisits the ids in the same order, and the
    reconcile watermark skips the already-indexed prefix cheaply.
    """
    last_id: str | None = None
    while True:
        if last_id is None:
            rows = conn.execute(
                "SELECT id::text FROM documents ORDER BY id LIMIT %s",
                (batch_size,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id::text FROM documents WHERE id > %s::uuid "
                "ORDER BY id LIMIT %s",
                (last_id, batch_size),
            ).fetchall()
        if not rows:
            return
        last_id = str(rows[-1][0])
        yield [str(r[0]) for r in rows]


def count_documents(conn: psycopg.Connection[Any]) -> int:
    """Return the total number of documents (drives build progress reporting)."""
    row = conn.execute("SELECT count(*) FROM documents").fetchone()
    assert row is not None  # count(*) always yields one row
    return int(row[0])


def count_documents_with_tag(conn: psycopg.Connection[Any], tag: str) -> int:
    """Return the number of documents carrying ``tag`` in their ``tags`` array.

    Parameterized membership test (``%s = ANY(tags)``) over ``documents.tags``.
    Backs the ``brain doctor`` inbox-size WARN and the ``brain capture`` inbox
    count (Plan 09 quick-capture). ``tag`` is matched verbatim — callers
    normalize it (e.g. via :func:`brain.tags.normalize_tags`) before counting
    when the input might not already be canonical.
    """
    row = conn.execute(
        "SELECT count(*) FROM documents WHERE %s = ANY(tags)", (tag,)
    ).fetchone()
    assert row is not None  # count(*) always yields one row
    return int(row[0])


def _count_null_embedding(
    conn: psycopg.Connection[Any], table: str, column: str
) -> int:
    """Count rows in ``<table>`` whose vector ``<column>`` is NULL.

    Identifiers are quoted via :class:`psycopg.sql.Identifier`; callers
    validate ``(table, column)`` against the allowlist before reaching here.
    """
    count_sql = sql.SQL(
        "SELECT count(*) FROM {table} WHERE {column} IS NULL"
    ).format(table=sql.Identifier(table), column=sql.Identifier(column))
    row = conn.execute(count_sql).fetchone()
    assert row is not None  # count(*) always yields one row
    return int(row[0])


def finalize_embedding_index(
    conn: psycopg.Connection[Any],
    embedder: Embedder,
    table: str = "chunks",
    column: str = "embedding",
    *,
    create_hnsw: bool = True,
) -> None:
    """Finalize a pgvector embedding column once its backfill is complete.

    Generalized over ``(table, column)`` (default ``chunks.embedding``) so the
    GraphRAG tables can reuse it; ``(table, column)`` is checked against the
    hard-coded allowlist in :mod:`brain.embedding_targets` and every identifier
    is quoted via :class:`psycopg.sql.Identifier` — never string-formatted.

    Two regimes, selected by ``create_hnsw``:

    - ``create_hnsw=True`` (default — the ``chunks`` semantics, **unchanged**):
      apply ``NOT NULL`` on the column, and for embedders with
      ``dim <= 2000`` (arctic, voyage) additionally create an HNSW cosine
      index. pgvector 0.8.x caps HNSW/IVFFlat at 2000 dims for ``vector``, so
      higher-dim embedders (Qwen3 at 4096) get ``NOT NULL`` but skip the index
      — sequential cosine scan is acceptable at personal-corpus scale.
    - ``create_hnsw=False`` (the GraphRAG semantics, e.g.
      ``graph_entities.embedding``): the column stays **NULLABLE** with **no**
      HNSW index. Small row counts make sequential scan fine (spec §5) and
      global ranking guards on ``IS NOT NULL`` rather than a column
      constraint, so there is nothing to finalize yet — the call is a
      validated no-op.

    Idempotent — ``ALTER COLUMN ... SET NOT NULL`` is a no-op if the column
    is already non-nullable, and ``CREATE INDEX IF NOT EXISTS`` is a no-op
    if the index already exists.

    Raises :class:`ValueError` (only on the ``create_hnsw=True`` path) if any
    row still has a NULL embedding — that's a caller bug (the CLI should only
    call this after asserting the NULL count is zero).
    """
    validate_embedding_target(table, column)
    if not create_hnsw:
        # GraphRAG deferred mode: column stays NULLABLE, no HNSW index, no
        # NULL-completeness requirement. Nothing to finalize.
        return

    remaining = _count_null_embedding(conn, table, column)
    if remaining > 0:
        raise ValueError(
            f"cannot finalize: {remaining} {table}.{column} value(s) "
            f"still NULL"
        )
    index_name = embedding_index_name(table, column)
    with conn.transaction():
        conn.execute(
            sql.SQL("ALTER TABLE {table} ALTER COLUMN {column} SET NOT NULL").format(
                table=sql.Identifier(table), column=sql.Identifier(column)
            )
        )
        if embedder.dim <= _PGVECTOR_HNSW_DIM_CAP:
            conn.execute(
                sql.SQL(
                    "CREATE INDEX IF NOT EXISTS {index} ON {table} "
                    "USING hnsw ({column} vector_cosine_ops)"
                ).format(
                    index=sql.Identifier(index_name),
                    table=sql.Identifier(table),
                    column=sql.Identifier(column),
                )
            )


def sync_chunk_search_metadata(
    conn: psycopg.Connection[Any], document_id: str
) -> int:
    """Refresh ``chunks.title_text`` and ``chunks.tags_text`` from documents.

    Migration 009 denormalizes ``documents.title`` and ``documents.tags`` onto
    every chunk so the weighted FTS tsvector (title at weight A, tags at
    weight B) stays a single GIN-indexable expression. Anything that mutates
    those two source columns without re-inserting chunks must call this so
    the chunk-side denormalization stays consistent — every title/tag UPDATE
    site in the codebase pairs with a call to this helper.

    The ``IS DISTINCT FROM`` guards on both columns make repeated calls a
    no-op (returns 0). Scoped to one document so the mutation is bounded
    even on a brain with hundreds of thousands of chunks. Returns the
    number of chunk rows actually updated — useful for tests and
    observability.
    """
    cur = conn.execute(
        "UPDATE chunks "
        "SET title_text = d.title, "
        "    tags_text  = array_to_string(d.tags, ' ') "
        "FROM documents d "
        "WHERE chunks.document_id = d.id "
        "  AND chunks.document_id = %s "
        "  AND (chunks.title_text IS DISTINCT FROM d.title "
        "       OR chunks.tags_text IS DISTINCT FROM array_to_string(d.tags, ' '))",
        (document_id,),
    )
    return cur.rowcount or 0


@dataclass
class EmbeddingColumnState:
    """Snapshot of the ``chunks.embedding`` column for ``brain doctor``.

    ``has_index`` reports whether the HNSW cosine index exists. For low-dim
    backends (arctic, voyage) finalize creates it; for Qwen3 (4096 dims) it
    stays absent because pgvector's HNSW cap is 2000.
    """

    column_type: str
    not_null: bool
    has_index: bool


def embedding_column_state(conn: psycopg.Connection[Any]) -> EmbeddingColumnState:
    """Return the current state of the ``chunks.embedding`` column.

    Used by ``brain doctor`` to surface the post-migration / pre-finalize
    state to the user without gating exit code on it.
    """
    col_row = conn.execute(
        "SELECT format_type(atttypid, atttypmod), attnotnull "
        "FROM pg_attribute "
        "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
    ).fetchone()
    assert col_row is not None  # chunks.embedding always exists post-migration
    idx_row = conn.execute(
        "SELECT 1 FROM pg_indexes WHERE indexname = 'chunks_embedding_idx'"
    ).fetchone()
    return EmbeddingColumnState(
        column_type=str(col_row[0]),
        not_null=bool(col_row[1]),
        has_index=idx_row is not None,
    )


# ---------------------------------------------------------------------------
# Mirror drift helpers — used by ``brain doctor`` and
# ``brain vault prune-orphans`` to surface DB-vs-disk drift in the
# ``_ingested/`` mirror tier.
# ---------------------------------------------------------------------------

# Top-level vault subdirectory that holds mirror files for stdin/file-ingested
# documents. Mirrors :mod:`brain.vault.sync._INGESTED_DIR_NAME` — duplicating
# the constant here keeps ``queries`` from importing the heavier
# ``vault.sync`` module just to read a string.
_INGESTED_DIR_NAME = "_ingested"

# Frontmatter fence delimiter. Mirrors :data:`brain.vault.frontmatter._FENCE`;
# duplicated here so the mirror-drift scan can slice a file's frontmatter block
# without importing the heavier ``vault.frontmatter`` module.
_FRONTMATTER_FENCE = "---"


def _read_mirror_frontmatter_id(path: Path) -> str | None:
    """Return the frontmatter ``id`` of a mirror file, or ``None`` to skip it.

    Semantically identical to ``parse_frontmatter(path.read_text())[0].get("id")``
    for the drift scan's needs — same fence rules, same "no fence / no closing
    fence / malformed YAML / non-mapping / no string id ⇒ skip" behavior — but
    reads only the frontmatter block (never the possibly-megabyte body) and
    loads that block with libyaml when available. Returns the ``id`` string only
    when the file opens with a ``---`` fence, has a closing ``---`` fence, whose
    enclosed YAML parses to a mapping carrying a non-empty string ``id``.

    ``OSError`` (and, matching the previous ``read_text``-based code, a
    ``UnicodeDecodeError`` on a non-UTF-8 file) propagates to the caller rather
    than being swallowed; every real mirror file is UTF-8, so this never fires.
    """
    try:
        with path.open(encoding="utf-8") as handle:
            first = handle.readline()
            if first.rstrip("\r\n") != _FRONTMATTER_FENCE:
                return None
            fm_lines: list[str] = []
            for line in handle:
                if line.rstrip("\r\n") == _FRONTMATTER_FENCE:
                    break
                fm_lines.append(line)
            else:
                # No closing fence: the whole file is body, no frontmatter.
                return None
    except OSError:
        return None
    yaml_text = "".join(fm_lines)
    if not yaml_text.strip():
        return None
    try:
        parsed = yaml.load(yaml_text, Loader=_FrontmatterLoader)
    except yaml.YAMLError:
        return None
    if not isinstance(parsed, dict):
        return None
    doc_id = parsed.get("id")
    if not isinstance(doc_id, str) or not doc_id:
        return None
    return doc_id


def _iter_ingested_mirror_ids(vault_path: Path) -> Iterator[tuple[Path, str]]:
    """Yield ``(path, id)`` for every ``.md`` mirror under ``<vault>/_ingested/``.

    Walks the mirror tree once in :py:meth:`Path.rglob` sort order (deterministic
    output) and yields only files that carry a resolvable string frontmatter
    ``id`` (see :func:`_read_mirror_frontmatter_id`). Files without parseable
    frontmatter or without a string ``id`` are silently skipped — they can't be
    classified by id. Shared by :func:`iter_orphan_mirror_files`,
    :func:`iter_stale_mirror_files`, and :func:`mirror_drift_summary` so the
    expensive read+parse happens exactly once per call site.
    """
    ingested_dir = vault_path / _INGESTED_DIR_NAME
    if not ingested_dir.is_dir():
        return
    for path in sorted(ingested_dir.rglob("*.md")):
        if not path.is_file():
            continue
        doc_id = _read_mirror_frontmatter_id(path)
        if doc_id is not None:
            yield path, doc_id


@dataclass(frozen=True)
class MirrorDriftSummary:
    """Counts of DB↔disk drift in the ``_ingested/`` mirror tier.

    All five counters are independent; a healthy vault has zeros across the
    board. Used by ``brain doctor`` to surface drift the user can act on:

    - ``rows_with_null_vault_path`` → ``brain vault export --force`` to
      re-materialize mirror files for ingest rows missing one.
    - ``orphan_files`` → ``brain vault prune-orphans`` to delete mirror files
      whose document row was removed.
    - ``ghost_rows`` → manual ``brain rm <id>`` for each, or
      ``brain vault export --force`` to re-create the missing files.
    - ``clobbered_mirrors`` → ``brain vault export --force`` to rewrite the
      file from its owning row. NEVER prune these: see
      :func:`iter_clobbered_mirror_files`.
    """

    total_ingested_rows: int
    rows_with_null_vault_path: int
    ghost_rows: int  # vault_path set, file missing on disk
    orphan_files: int  # file on disk under _ingested/, no DB row matches its id
    # file on disk whose frontmatter id is unresolvable BUT whose path is the
    # `vault_path` of a live row — a foreign document overwrote a live mirror.
    clobbered_mirrors: int = 0


def _owned_vault_paths(conn: psycopg.Connection[Any]) -> set[str]:
    """Every non-NULL ``documents.vault_path``, as vault-relative POSIX strings.

    The authority for "is this on-disk path the canonical mirror of some live
    row?" — the question that separates a prunable orphan from a clobbered
    mirror. Kept as one SELECT so callers stay at a single round trip.
    """
    rows = conn.execute(
        "SELECT vault_path FROM documents WHERE vault_path IS NOT NULL"
    ).fetchall()
    return {str(r[0]) for r in rows}


def _iter_unresolved_mirror_files(
    vault_path: Path, known_ids: set[str], owned_paths: set[str], *, clobbered: bool
) -> Iterator[Path]:
    """Yield mirror files whose frontmatter id resolves to no row, split by kind.

    A file whose id is unresolvable is one of exactly two things, and the
    distinction decides whether deleting it is safe:

    - ``clobbered=False`` (**orphan**) — the file's path is owned by nobody.
      Its row is genuinely gone; the file is dead weight and prunable.
    - ``clobbered=True`` (**clobbered mirror**) — the file's path IS the
      ``vault_path`` of a live row. Some other document was written over that
      row's mirror, so the id no longer matches. Deleting it destroys the live
      document's only mirror; the fix is to rewrite it from the DB.

    Shared by :func:`iter_orphan_mirror_files`,
    :func:`iter_clobbered_mirror_files` and :func:`mirror_drift_summary` so the
    two categories can never drift apart into disagreeing definitions.
    """
    for path, doc_id in _iter_ingested_mirror_ids(vault_path):
        if doc_id in known_ids:
            continue
        relative = path.relative_to(vault_path).as_posix()
        if (relative in owned_paths) is clobbered:
            yield path


def iter_orphan_mirror_files(
    conn: psycopg.Connection[Any], *, vault_path: Path
) -> Iterator[Path]:
    """Yield absolute paths under ``<vault>/_ingested/`` that have no DB row.

    A file is "orphan" iff:

    - It lives under ``<vault>/_ingested/`` (recursive walk).
    - It is a regular ``.md`` file.
    - Its YAML frontmatter parses cleanly and contains a string ``id`` key.
    - That ``id`` value matches no row in ``documents.id``.
    - **And its path is not the ``vault_path`` of any live row.**

    That last clause is load-bearing and was added after a live incident: a
    stray ingest overwrote ``_ingested/manual/<slug>.md``, a file that a real
    document row still owned. The file's frontmatter id then resolved to
    nothing, so the id-only test called it an orphan and
    ``brain vault prune-orphans --apply`` would have deleted the live
    document's only mirror — turning a repairable clobber into a ghost row.
    Those files are :func:`iter_clobbered_mirror_files` instead, and are
    repaired by rewriting from the DB, never by deleting.

    Files without parseable frontmatter (e.g. ``_ingested/README.md`` written
    by ``brain vault init``, or any markdown file the user dropped in
    manually) are skipped — "no frontmatter" is intentional, not orphan.
    Files whose frontmatter has no ``id`` are likewise skipped: pruning would
    silently delete user-authored content.

    Returns a generator so the caller (``brain doctor``) can show a count
    without holding the full path list. Iteration order follows
    :py:meth:`Path.rglob` sort for deterministic output. The corpus is
    bounded (≤10K rows in the personal-brain use case), so we materialize
    every ``documents.id`` into a single in-memory ``set`` to avoid issuing
    one SELECT per file.
    """
    ingested_dir = vault_path / _INGESTED_DIR_NAME
    if not ingested_dir.is_dir():
        return
    rows = conn.execute("SELECT id::text FROM documents").fetchall()
    known_ids = {str(r[0]) for r in rows}
    owned_paths = _owned_vault_paths(conn)
    yield from _iter_unresolved_mirror_files(
        vault_path, known_ids, owned_paths, clobbered=False
    )


def iter_clobbered_mirror_files(
    conn: psycopg.Connection[Any], *, vault_path: Path
) -> Iterator[Path]:
    """Yield mirror files that overwrote a live row's canonical mirror.

    A file is "clobbered" iff its frontmatter ``id`` matches no row **and** its
    vault-relative path is the ``vault_path`` of some live row. The row is
    fine; the bytes on disk belong to a different document.

    This is the shape a stray ingest against the real vault leaves behind: the
    writer computed the same deterministic mirror path as an existing document
    and overwrote it, then its own row went away (rolled back, or written to a
    different database). ``brain doctor`` counts zero ghost rows for it — the
    file exists, so the row's ``vault_path`` still resolves — while the vault,
    read in Obsidian or any editor, quietly serves the wrong document's content.

    The repair is ``brain vault export --force``, which rewrites the file from
    its owning row. Deleting is never correct here, which is exactly why these
    are excluded from :func:`iter_orphan_mirror_files`.
    """
    ingested_dir = vault_path / _INGESTED_DIR_NAME
    if not ingested_dir.is_dir():
        return
    rows = conn.execute("SELECT id::text FROM documents").fetchall()
    known_ids = {str(r[0]) for r in rows}
    owned_paths = _owned_vault_paths(conn)
    yield from _iter_unresolved_mirror_files(
        vault_path, known_ids, owned_paths, clobbered=True
    )


def iter_stale_mirror_files(
    conn: psycopg.Connection[Any], *, vault_path: Path
) -> Iterator[Path]:
    """Yield mirror files whose id resolves but whose path is not the row's ``vault_path``.

    A file is "stale" iff:

    - It lives under ``<vault>/_ingested/`` (recursive walk).
    - It is a regular ``.md`` file.
    - Its YAML frontmatter parses and contains a string ``id``.
    - That ``id`` matches a row in ``documents``.
    - That row's ``documents.vault_path`` is set to a path **other** than this file.

    These are leftovers from a slug-shape change (e.g. P1.5 reshaped Gmail
    mirrors from ``Mon,-27-Ap-19dd20fb-no-subject.md`` to
    ``2026-04-28-03015b-no-subject.md``). The DB row's ``vault_path`` was
    updated but the old file was not unlinked, so it lingers on disk while
    the new file is the canonical mirror. Stale files don't get deleted by
    :func:`iter_orphan_mirror_files` because their id still resolves; this
    helper catches them.

    Files whose frontmatter has no ``id``, or whose ``id`` doesn't resolve
    to any row, are NOT yielded — those are handled by
    :func:`iter_orphan_mirror_files`. Rows with ``vault_path IS NULL`` are
    treated as not-yet-mirrored and yield no stales (the file at this path
    might be the row's new canonical mirror once the next export runs).

    **A file that is some OTHER live row's ``vault_path`` is never yielded**,
    even when its own id points elsewhere. That combination is not staleness —
    it is a clobbered mirror: document B's bytes were written over document A's
    mirror, so the id reads B while the path still belongs to A. Deleting it
    destroys A's only on-disk copy. :func:`iter_orphan_mirror_files` excludes
    owned paths via :func:`_owned_vault_paths` (both landed in the same change
    as the orphan/clobbered split); this helper did not,
    and both feed the same ``path.unlink()`` loop behind
    ``brain vault prune-orphans --apply --include-stale`` — which
    :mod:`brain.maintenance` runs UNATTENDED as a step of the ``mirror`` stage. So
    the guard has to be on both iterators or it is on neither.
    """
    ingested_dir = vault_path / _INGESTED_DIR_NAME
    if not ingested_dir.is_dir():
        return
    rows = conn.execute(
        "SELECT id::text, vault_path FROM documents WHERE vault_path IS NOT NULL"
    ).fetchall()
    canonical: dict[str, str] = {str(r[0]): str(r[1]) for r in rows}
    # Every live row's mirror path, regardless of which row owns it. Built from
    # the same rows already fetched above — no extra round trip.
    owned_paths = {str(r[1]) for r in rows}
    for path, doc_id in _iter_ingested_mirror_ids(vault_path):
        canonical_path = canonical.get(doc_id)
        if canonical_path is None:
            continue
        relative = path.relative_to(vault_path).as_posix()
        if relative == canonical_path:
            continue
        if relative in owned_paths:
            # Another live row owns this path — clobbered, not stale. Never
            # unlink it; `brain vault export --force` rewrites it instead.
            continue
        yield path


def mirror_drift_summary(
    conn: psycopg.Connection[Any], *, vault_path: Path
) -> MirrorDriftSummary:
    """Compute the five-counter drift snapshot for ``<vault>/_ingested/``.

    One SQL round-trip (``id``, ``kind``, ``vault_path`` for every row) feeds
    all four DB-derived signals — the ingested/NULL counts, the known-id set and
    the owned-path set — plus exactly one filesystem walk via
    :func:`_iter_ingested_mirror_ids`. Both invariants are load-bearing: the
    orphan/clobbered split needs the SAME ownership set the prune iterators use,
    and doctor calls this on every invocation. Safe
    to call from ``brain doctor`` on every invocation: at personal-corpus scale
    the whole pass is dominated by walking the mirror tree, and that walk reads
    only each file's frontmatter block.

    Ghost rows are counted purely against the filesystem: a row whose
    ``vault_path`` points at a file that doesn't exist on disk under
    ``vault_path`` contributes one ghost. We don't dedupe pairs (a single
    DB row with a missing file is one ghost regardless of whether an
    orphan file with the same id happens to also exist — these are
    independent symptoms with different fixes).
    """
    rows = conn.execute("SELECT id::text, kind, vault_path FROM documents").fetchall()
    known_ids: set[str] = set()
    total_ingested = 0
    null_vault_path = 0
    ingested_vault_paths: list[str] = []
    # EVERY kind's vault_path, not just ingested — this must equal what
    # _owned_vault_paths(conn) returns, because the iterators behind
    # `prune-orphans` use that set and the two surfaces must agree. Scoping it
    # to ingested rows is what let doctor call a live vault-tier row's clobbered
    # mirror an "orphan" while prune-orphans correctly refused to list it.
    all_vault_paths: list[str] = []
    for doc_id, kind, vault_path_value in rows:
        known_ids.add(str(doc_id))
        if vault_path_value is not None:
            all_vault_paths.append(str(vault_path_value))
        if kind != "ingested":
            continue
        total_ingested += 1
        if vault_path_value is None:
            null_vault_path += 1
        else:
            ingested_vault_paths.append(str(vault_path_value))

    ghost_count = 0
    for relative in ingested_vault_paths:
        if not (vault_path / relative).is_file():
            ghost_count += 1

    # An unresolvable id is either a prunable orphan or a clobbered mirror,
    # never both. The predicate below is DUPLICATED from
    # :func:`_iter_unresolved_mirror_files` rather than delegated — deliberately,
    # because delegating meant calling it twice (once per category) and
    # re-walking the whole mirror tree on doctor's hot path. Duplication is a
    # real cost: the two definitions can drift, and drift here is precisely the
    # bug this counter was fixed for. What holds them together is
    # test_drift_summary_and_prune_orphans_agree_on_a_vault_tier_mirror, which
    # asserts this counter against what `iter_orphan_mirror_files` actually
    # yields. If you change either predicate, that test is the tripwire.
    #
    # They previously did disagree, on the ownership set: this function scoped
    # `owned_paths` to ingested-tier rows only (`ingested_vault_paths`), while
    # `_owned_vault_paths` — used by the iterators — covers ALL kinds. A live
    # vault-tier row whose mirror sits under `_ingested/` was therefore invisible
    # here, so doctor counted its clobbered file as an orphan and printed the
    # `prune-orphans` remedy, while `prune-orphans` itself correctly refused to
    # list it and reported zero. The user got a warning they could not clear and
    # advice that contradicted the tool. Two surfaces derived from one definition
    # can drift; one definition consumed twice cannot.
    # ONE pass. Calling _iter_unresolved_mirror_files twice (once per category)
    # would re-walk the whole mirror tree and re-parse every frontmatter block —
    # the cost this function's docstring names as dominant — and `brain doctor`
    # calls this on every invocation. The classification below is the same
    # predicate that helper applies (`relative in owned_paths`), kept in lockstep
    # by test_drift_summary_and_prune_orphans_agree_on_a_vault_tier_mirror, which
    # asserts this counter against what iter_orphan_mirror_files actually yields.
    owned_paths = set(all_vault_paths)
    orphan_count = 0
    clobbered_count = 0
    for path, doc_id in _iter_ingested_mirror_ids(vault_path):
        if doc_id in known_ids:
            continue
        if path.relative_to(vault_path).as_posix() in owned_paths:
            clobbered_count += 1
        else:
            orphan_count += 1

    return MirrorDriftSummary(
        total_ingested_rows=total_ingested,
        rows_with_null_vault_path=null_vault_path,
        ghost_rows=ghost_count,
        orphan_files=orphan_count,
        clobbered_mirrors=clobbered_count,
    )


@dataclass(frozen=True)
class PlannerStatsState:
    """Whether the query planner has usable statistics for one table.

    ``exists``/``has_rows`` are what separate the three states a caller must
    tell apart, and conflating any two of them is how this check went wrong
    before:

    - table absent (``exists=False``) — nothing to say.
    - present but empty (``has_rows=False``) — no statistics are *expected*;
      staying quiet keeps fresh installs clean.
    - present, non-empty, ``has_planner_stats=False`` — the genuine
      "never analyzed" state worth warning about.
    """

    exists: bool
    has_rows: bool
    has_planner_stats: bool
    last_analyzed: datetime | None
    estimated_rows: int


def planner_stats_state(conn: psycopg.Connection[Any], table: str) -> PlannerStatsState:
    """Return the planner-statistics state of ``table``.

    Answers the question ``brain doctor`` actually cares about — *does the
    query planner have statistics for this table?* — from the authoritative
    catalogs rather than from the cumulative-activity counters.

    Why this exists: ``pg_stat_user_tables.last_analyze`` /
    ``last_autoanalyze`` / ``n_live_tup`` live in the **cumulative statistics
    subsystem**, which PostgreSQL keeps in shared memory and discards wholesale
    on an unclean shutdown, on crash recovery, and on ``pg_stat_reset()``.
    Planner statistics live in ``pg_statistic`` / ``pg_class`` and survive all
    three. Reading the counters to decide "has this been analyzed?" therefore
    reports a fully-analyzed table as *never analyzed* after any crash-restart,
    and reports ``n_live_tup`` row counts that are wrong by orders of magnitude
    (they resume from zero and re-accumulate from subsequent writes only).

    So:

    - ``has_planner_stats`` — True iff ``pg_statistic`` holds at least one
      column entry for ``table``. This is the real signal: it is what
      ``ANALYZE`` writes and what the planner reads.
    - ``last_analyzed`` — the more recent of ``last_analyze`` /
      ``last_autoanalyze``, or ``None`` when the counters have been reset.
      Recency detail only; never evidence of absence.
    - ``estimated_rows`` — ``pg_class.reltuples`` (maintained by
      ANALYZE/VACUUM, crash-durable), not ``n_live_tup``. ``-1`` in
      ``reltuples`` means "never analyzed" in PostgreSQL 14+, normalized to
      ``0`` here.
    - ``has_rows`` — a bounded ``EXISTS`` probe, NOT a row estimate. A caller
      cannot use ``estimated_rows == 0`` to mean "empty": a never-analyzed
      table reports ``reltuples = -1`` no matter how many rows it holds, so
      treating zero as empty silently skips the exact table most in need of
      the warning. ``EXISTS`` stops at the first row, so this stays cheap on a
      large table.

    ``table`` is resolved through ``to_regclass`` against the current
    ``search_path``, so a same-named table in another schema (e.g. an Apache
    AGE label table) cannot be picked up by accident — the unqualified
    ``WHERE relname = ...`` match it replaces could return either one.
    """
    row = conn.execute(
        """
        SELECT
            EXISTS (SELECT 1 FROM pg_statistic s WHERE s.starelid = c.oid),
            st.last_analyze,
            st.last_autoanalyze,
            c.reltuples
        FROM pg_class c
        LEFT JOIN pg_stat_user_tables st ON st.relid = c.oid
        WHERE c.oid = to_regclass(%s)
        """,
        (table,),
    ).fetchone()
    if row is None:
        return PlannerStatsState(
            exists=False,
            has_rows=False,
            has_planner_stats=False,
            last_analyzed=None,
            estimated_rows=0,
        )
    has_stats, last_analyze, last_autoanalyze, reltuples = row
    stamps = [ts for ts in (last_analyze, last_autoanalyze) if ts is not None]
    most_recent = max(stamps) if stamps else None
    estimated = int(reltuples) if reltuples is not None and reltuples > 0 else 0
    probe = conn.execute(
        sql.SQL("SELECT EXISTS (SELECT 1 FROM {table})").format(
            table=sql.Identifier(*table.split(".")) if "." in table else sql.Identifier(table)
        )
    ).fetchone()
    return PlannerStatsState(
        exists=True,
        has_rows=bool(probe[0]) if probe is not None else False,
        has_planner_stats=bool(has_stats),
        last_analyzed=most_recent,
        estimated_rows=estimated,
    )


def list_public_tables(conn: psycopg.Connection[Any]) -> list[str]:
    """Return the sorted names of base tables in the ``public`` schema.

    Used by ``brain analyze`` to validate a user-supplied table name before it
    is interpolated into an ``ANALYZE`` statement, giving a friendly error on a
    typo and a defense-in-depth check on top of identifier quoting.
    """
    rows = conn.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
        ORDER BY table_name
        """
    ).fetchall()
    return [str(name) for (name,) in rows]


def analyze_tables(conn: psycopg.Connection[Any], tables: list[str]) -> None:
    """Run ``ANALYZE`` on each given table to refresh planner statistics.

    Each identifier is quoted via :class:`psycopg.sql.Identifier`; callers
    validate ``tables`` against :func:`list_public_tables` before reaching here
    (same contract as :func:`_count_null_embedding`). ``ANALYZE`` is run one
    table at a time so a bad name fails loudly on that name rather than
    silently analyzing a prefix of the list.

    The connection should be in ``autocommit`` mode (or committed by the
    caller): ``ANALYZE`` writes to ``pg_statistic``/``pg_class``, which is
    transactional and would otherwise be rolled back on connection close.
    """
    for table in tables:
        conn.execute(sql.SQL("ANALYZE {table}").format(table=sql.Identifier(table)))
