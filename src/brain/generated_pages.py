"""The one SQL fragment that keeps machine-generated vault pages out of browse lists.

A *generated page* is a vault note no person wrote: the People Hub
(``people/<slug>.md`` and ``people/index.md``, re-emitted by ``relink-derived``),
the home note (``index.md``), the daily digests ``brain brief`` writes
(``daily/<YYYY>/<date>-brief.md``) and the daily folder's index
(``daily/index.md``). Vault sync stores every one of them as an ordinary vault
note, and each relates to everything by construction (a digest is a list of
other titles) or is re-stamped on every regeneration, so a date-ranked rail or a
similarity list fills with them.

A **core** module rather than part of :mod:`brain.ui`, because the related
candidates (:mod:`brain.related_candidates`, shared with MCP and the CLI) adopt
the same fragment and must not import the UI package (spec U2-05(b)).
"""
from __future__ import annotations

#: True for a daily digest ``brain brief`` wrote. Anchored at the vault root, as
#: the writer is (``brief.write_brief_to_vault``): an authored ``daily/<date>.md``
#: note (``brain daily``) is not a digest. The newest-brief read
#: (``ui.queries.newest_brief``) selects on it; :data:`NOT_GENERATED_PAGE_SQL`
#: excludes on it, so the two cannot disagree about what a brief is.
DAILY_BRIEF_SQL = "d.vault_path LIKE 'daily/%%-brief.md'"

#: True for a row that is NOT a generated page. Parenthesised so it composes
#: with ``AND`` / ``OR`` without precedence surprises, and written against the
#: alias ``d`` for ``documents``: a statement that names the table otherwise must
#: alias it ``d``.
#:
#: The literal ``%`` is doubled because psycopg reads the statement as a format
#: template whenever parameters are passed. Every statement composing these
#: fragments today binds at least one; one that binds none must undouble them, or
#: the pattern becomes ``people/%%``, which matches no path.
#:
#: A ``NULL`` ``vault_path`` makes every comparison ``NULL`` and the fragment
#: drops the row, so a caller that must keep un-exported rows says
#: ``(d.vault_path IS NULL OR <fragment>)`` itself.
NOT_GENERATED_PAGE_SQL = f"""(
          d.vault_path NOT LIKE 'people/%%'
      AND d.vault_path <> 'index.md'
      AND NOT ({DAILY_BRIEF_SQL})
      AND d.vault_path <> 'daily/index.md'
)"""
