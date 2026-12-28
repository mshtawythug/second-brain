"""The one SQL fragment that keeps machine-generated vault pages out of browse lists.

A *generated page* is a vault note no person wrote: the People Hub
(``people/<slug>.md`` and ``people/index.md``, re-emitted by ``relink-derived``),
the home note (``index.md``), the daily digests ``brain brief`` writes
(``daily/<YYYY>/<date>-brief.md``), weekly reviews (``reviews/<YYYY>-W<ww>.md``)
and the daily folder's index (``daily/index.md``). Vault sync stores them as
ordinary vault notes, and each relates to everything by construction (a digest is a list of
other titles) or is re-stamped on every regeneration, so a date-ranked rail or a
similarity list fills with them.

A **core** module rather than part of :mod:`brain.ui`, because the related
candidates (:mod:`brain.related_candidates`, shared with MCP) compose
the same fragment (spec U2-05(b)) and must not import the UI package; so does
:mod:`brain.ui.queries`.

Which rows are daily digests is not decided here: :mod:`brain.brief_page` is the
one signal (PR-M2, spec §0.6 item 8), and :data:`DAILY_BRIEF_SQL` is that predicate.
"""
from __future__ import annotations

from .brief_page import IS_BRIEF_PAGE_SQL, IS_REVIEW_PAGE_SQL

#: True for a daily digest ``brain brief`` wrote: exactly
#: :data:`brain.brief_page.IS_BRIEF_PAGE_SQL`, the anchored
#: ``^daily/YYYY/YYYY-MM-DD-brief.md$`` the writer (``brief.write_brief_to_vault``)
#: produces and BF-01's capture and watch reads skip. An alias, never a second
#: pattern, so the brief, the newest-brief read (``ui.queries.newest_brief``, which
#: selects on it) and :data:`NOT_GENERATED_PAGE_SQL` (which excludes on it) cannot
#: disagree about what a brief is; ``tests/test_brief_signal_parity.py`` pins it.
#: It holds no ``%``, so it reads the same with or without bound parameters, and it
#: is NULL-safe: a row with no vault path is FALSE here, not NULL.
DAILY_BRIEF_SQL = IS_BRIEF_PAGE_SQL

#: True for a row that is NOT a generated page. Parenthesised so it composes
#: with ``AND`` / ``OR`` without precedence surprises, and written against the
#: alias ``d`` for ``documents``: a statement that names the table otherwise must
#: alias it ``d``.
#:
#: The literal ``%`` in ``people/%%`` is doubled because psycopg reads the
#: statement as a format template whenever parameters are passed. Every statement
#: composing this fragment today binds at least one; one that binds none must
#: undouble it, or the pattern becomes ``people/%%``, which matches no path.
#: (:data:`DAILY_BRIEF_SQL` holds no ``%`` and needs neither.)
#:
#: A ``NULL`` ``vault_path`` drops the row, as it did before the brief clause
#: became NULL-safe: ``NOT (<brief clause>)`` is now TRUE for it, but the
#: ``people/`` and ``index.md`` comparisons are still ``NULL``, so the whole
#: fragment is ``NULL``, never TRUE. That is the contract, not an accident of
#: ``COALESCE``; ``tests/test_brief_signal_parity.py`` pins it. A caller that must
#: keep un-exported rows says ``(d.vault_path IS NULL OR <fragment>)`` itself.
NOT_GENERATED_PAGE_SQL = f"""(
          d.vault_path NOT LIKE 'people/%%'
      AND d.vault_path <> 'index.md'
      AND NOT ({DAILY_BRIEF_SQL})
      AND NOT ({IS_REVIEW_PAGE_SQL})
      AND d.vault_path <> 'daily/index.md'
)"""
