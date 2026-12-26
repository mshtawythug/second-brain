"""The vault-path signal for a page brain writes itself (a daily brief or a weekly review).

A brief page written to ``<vault>/daily/<YYYY>/<YYYY-MM-DD>-brief.md``
(:func:`brain.brief.write_brief_to_vault`) is synced back in as a document. BF-01: a prior
brief never counts toward the next one: not as a capture (:func:`brain.activity.recent_captures`),
as a watch hit (:mod:`brain.saved_search_check`, :mod:`brain.saved_search`), as a "New this
week" mention (:mod:`brain.brief_entities`), or as either end of a possible-duplicate pair
(:mod:`brain.near_dup_store`: consecutive brief pages share most of their text, so they pair with
each other and inflate the brief's "Possible duplicates (N)" count).

A weekly review page written to ``<vault>/reviews/<YYYY>-W<ww>.md``
(:func:`brain.review.emit.emit_weekly_page`) is synced back in the same way, and gets exactly the
same treatment. It also never counts toward a weekly review: not as activity
(:func:`brain.activity.iter_activity_docs`) or as a new capture
(:func:`brain.activity.iter_ingested_docs`). Those two readers still list brief pages, as BF-01
left them (``tests/test_brief_self_reference.py`` pins it), so they use :data:`IS_REVIEW_PAGE_SQL`.

The vault path is the signal because only the writer sets it: a page's ``kind`` frontmatter is a
reserved key that never reaches the row, and its title and tags (``brief`` / ``daily``,
``review`` / ``weekly``) are ones an owner may put on their own notes. A leaf module, so the watch
modules need not import :mod:`brain.activity`.
"""
from __future__ import annotations

#: Regexes valid in both Postgres (``~``) and Python ``re``. ``tests/test_brief_self_reference.py``
#: and ``tests/test_review_page_self_reference.py`` pin them against each writer's real output path.
BRIEF_PAGE_VAULT_PATH_RE = r"^daily/[0-9]{4}/[0-9]{4}-[0-9]{2}-[0-9]{2}-brief\.md$"
REVIEW_PAGE_VAULT_PATH_RE = r"^reviews/[0-9]{4}-W[0-9]{2}\.md$"
#: Either page. Each alternative is anchored on its own.
GENERATED_PAGE_VAULT_PATH_RE = f"({BRIEF_PAGE_VAULT_PATH_RE})|({REVIEW_PAGE_VAULT_PATH_RE})"


def is_generated_page_sql(alias: str) -> str:
    """A predicate true for a brief or weekly review page, over the ``documents`` alias ``alias``.

    A frozen literal, never a bound ``%s``, as :func:`brain.sensitivity.not_confidential_sql` is,
    so a caller that appends it conditionally cannot shift its positional parameters; the pattern
    holds no ``%`` or ``'``. NULL-safe: a row with no vault path is never a generated page.
    ``alias`` is a fixed identifier from the calling module, never user input.
    """
    return f"COALESCE({alias}.vault_path ~ '{GENERATED_PAGE_VAULT_PATH_RE}', FALSE)"


#: :func:`is_generated_page_sql` over the usual alias ``d``.
IS_GENERATED_PAGE_SQL = is_generated_page_sql("d")

#: A weekly review page only, over the alias ``d``; NULL-safe and frozen, as above. For the two
#: weekly-review readers, which skip the review's own pages but not brief pages.
IS_REVIEW_PAGE_SQL = f"COALESCE(d.vault_path ~ '{REVIEW_PAGE_VAULT_PATH_RE}', FALSE)"

__all__ = [
    "BRIEF_PAGE_VAULT_PATH_RE",
    "GENERATED_PAGE_VAULT_PATH_RE",
    "IS_GENERATED_PAGE_SQL",
    "IS_REVIEW_PAGE_SQL",
    "REVIEW_PAGE_VAULT_PATH_RE",
    "is_generated_page_sql",
]
