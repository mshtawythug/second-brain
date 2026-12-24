"""U2-01: the brand link goes home through the draft-safety guard (UI-13's rules).

``<a class="brand" href="/">`` is intercepted like any other navigation: with no
unsaved draft it closes the note and returns to the empty home state at once; with
one, it asks the same "Discard your unsaved changes?" prompt Back does. Cancel keeps
the note, its draft and its URL; Discard goes home. The harness is
``tests/ui_draft_harness.py``. Synthetic data only.
"""
from __future__ import annotations

from typing import Any

import pytest

from tests.ui_draft_harness import (
    ALPHA,
    DRAFT,
    TITLES,
    _api_log_fixture,  # noqa: F401 — registers `api_log`
    _cancel,
    _confirm,
    _draft,
    _draft_body,
    _held_fixture,  # noqa: F401 — registers `held`, which `page` uses
    _open,
    _page_fixture,  # noqa: F401 — registers `page`
    _prompt_open,
    _put_log_fixture,  # noqa: F401 — registers `put_log`
    _shown_title,
    _static_origin_fixture,  # noqa: F401 — registers `static_origin`
    _url_id,
    _wait_for_prompt,
)

pytestmark = pytest.mark.browser


def _wait_home(page: Any) -> None:
    page.wait_for_function(
        "() => !document.querySelector('.note-title')"
        " && new URLSearchParams(location.search).get('id') === null",
        timeout=4000,
    )


def test_the_brand_goes_home_when_nothing_is_unsaved(page: Any) -> None:
    _open(page, ALPHA)
    page.click(".brand")
    _wait_home(page)
    assert not _prompt_open(page)
    assert _shown_title(page) is None
    assert _url_id(page) is None
    # A same-document navigation, not a reload: the app's module state survives.
    assert page.evaluate("() => location.pathname") == "/static/index.html"


def test_the_brand_asks_before_discarding_a_draft_and_cancel_keeps_it(page: Any) -> None:
    _open(page, ALPHA)
    _draft(page, preview=False)
    page.click(".brand")
    _wait_for_prompt(page)
    _cancel(page)
    assert _shown_title(page) == TITLES[ALPHA]
    assert _draft_body(page) == DRAFT
    assert _url_id(page) == ALPHA


def test_the_brand_goes_home_after_discard(page: Any) -> None:
    _open(page, ALPHA)
    _draft(page, preview=True)
    page.click(".brand")
    _wait_for_prompt(page)
    _confirm(page)
    _wait_home(page)
    assert _shown_title(page) is None
    assert _url_id(page) is None


def test_the_brand_returns_to_the_notes_tab(page: Any) -> None:
    page.click('.tab[data-tab="ingest"]')
    assert page.locator("#tab-notes").is_hidden()
    page.click(".brand")
    page.wait_for_function("() => !document.getElementById('tab-notes').hidden")
    assert page.locator('.tab[data-tab="notes"]').get_attribute("aria-current") == "page"
