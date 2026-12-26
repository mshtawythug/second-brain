"""The vault-path signal for a published daily-brief page, shared by every read that skips one.

A brief page written to ``<vault>/daily/<YYYY>/<YYYY-MM-DD>-brief.md``
(:func:`brain.brief.write_brief_to_vault`) is synced back in as a document. BF-01: a prior
brief never counts toward the next one: not as a capture (:func:`brain.activity.recent_captures`),
as a watch hit (:mod:`brain.saved_search_check`, :mod:`brain.saved_search`), as a "New this
week" mention (:mod:`brain.brief_entities`), or as either end of a possible-duplicate pair
(:mod:`brain.near_dup_store`: consecutive brief pages share most of their text, so they pair with
each other and inflate the brief's "Possible duplicates (N)" count). The vault path
is the signal because only the writer sets it: the page's ``kind: brief`` frontmatter is a
reserved key that never reaches the row, and its title and ``brief`` / ``daily`` tags are ones
an owner may put on their own notes. A leaf module, so the watch modules need not import
:mod:`brain.activity`. It is the ONE brief signal (PR-M2): browse surfaces hide a brief and
``brain ui`` finds the newest one through :data:`brain.generated_pages.DAILY_BRIEF_SQL`, which is
this predicate, not a second pattern.
"""
from __future__ import annotations

#: A regex valid in both Postgres (``~``) and Python ``re``.
#: ``tests/test_brief_self_reference.py`` pins it against the writer's real output path.
BRIEF_PAGE_VAULT_PATH_RE = r"^daily/[0-9]{4}/[0-9]{4}-[0-9]{2}-[0-9]{2}-brief\.md$"


def is_brief_page_sql(alias: str) -> str:
    """A predicate that is true for a brief page, over the ``documents`` alias ``alias``.

    A frozen literal, never a bound ``%s``, as :func:`brain.sensitivity.not_confidential_sql` is,
    so a caller that appends it conditionally cannot shift its positional parameters; the pattern
    holds no ``%`` or ``'``. NULL-safe: a row with no vault path is never a brief page. ``alias``
    is a fixed identifier from the calling module, never user input.
    """
    return f"COALESCE({alias}.vault_path ~ '{BRIEF_PAGE_VAULT_PATH_RE}', FALSE)"


#: :func:`is_brief_page_sql` over the usual alias ``d``.
IS_BRIEF_PAGE_SQL = is_brief_page_sql("d")

__all__ = ["BRIEF_PAGE_VAULT_PATH_RE", "IS_BRIEF_PAGE_SQL", "is_brief_page_sql"]
