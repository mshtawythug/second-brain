"""Real-browser tests for the note page body (PR-R: U2-07 landing, links and
cards; U2-28 heading scale).

The stub harness is ``tests/ui_note_page_harness.py``: the real static tree off
disk, the API answered by ``page.route``, note HTML rendered by the real
``render_markdown``. Every value is synthetic.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_note_page_harness import (
    DEEP_ID,
    HOME_ID,
    OTHER_ID,
    ApiStub,
    boot,
    note_payload,
    open_note,
    store_state,
)
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

HOME_BODY = """# Welcome

Start at [[Other Note]] or the [projects folder](projects/).

- 🧭 [[Other Note]] — where the plans live
- 📁 [[projects/]] — every project
- 🏷️ [Tags](tags/) — the tag index
- 📝 Unlinked card: no target at all
- 🌐 [Example](https://example.invalid/) — an external page
"""

OTHER_BODY = """See [the deep note](projects/alpha/deep.md), the [retro tag](tags/retro),
a [missing note](nowhere/gone.md), and [same page](#top).
"""

HEADINGS_BODY = """# One

## Two

### Three

#### Four

##### Five

###### Six

Body text.
"""


def _resolver(target: str) -> str | None:
    """Resolve the note title the home body links to (the real server asks the DB)."""
    return {"Other Note": OTHER_ID}.get(target)


def _notes() -> dict[str, dict[str, Any]]:
    home = note_payload(HOME_ID, "Home", HOME_BODY, vault_path="index.md", cards=True,
                        resolver=_resolver)
    other = note_payload(OTHER_ID, "Other Note", OTHER_BODY,
                         vault_path="projects/other-note.md", tags=["retro"])
    deep = note_payload(DEEP_ID, "Deep", HEADINGS_BODY, vault_path="projects/alpha/deep.md")
    return {HOME_ID: home, OTHER_ID: other, DEEP_ID: deep}


@pytest.fixture(scope="module")
def static_origin() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture
def browser() -> Iterator[Any]:
    sync_api = pytest.importorskip(
        "playwright.sync_api", reason="Playwright not installed — `pip install -e \".[browser]\"`",
    )
    with sync_api.sync_playwright() as p:
        launched = p.chromium.launch()
        try:
            yield launched
        finally:
            launched.close()


def _home_shown(page: Any) -> None:
    page.wait_for_function(
        "() => document.querySelector('#inspector .note-title')?.textContent === 'Home'",
        timeout=8000,
    )


# ------------------------------------------------------------- U2-07 (a) --


def test_the_landing_opens_the_home_note_without_a_history_entry(
    browser: Any, static_origin: str
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()),
                 init_script="window.__historyAtLoad = history.length;")
    _home_shown(page)

    assert page.evaluate("history.length") == page.evaluate("window.__historyAtLoad")
    assert "id=" + HOME_ID in page.url
    assert page.evaluate("document.body.dataset.view") != "note"


def test_with_no_home_note_the_welcome_panel_says_how_to_make_one(
    browser: Any, static_origin: str
) -> None:
    notes = _notes()
    del notes[HOME_ID]
    page = boot(browser, static_origin, ApiStub(notes))
    page.wait_for_selector("#inspector .welcome", timeout=8000)

    text = page.text_content("#inspector .welcome")

    assert "No home note yet" in text
    assert "index.md" in text
    assert page.locator("#inspector .welcome button").text_content().strip().endswith("New")


# ------------------------------------------------------------- U2-07 (b) --


def test_a_folder_link_opens_the_folder_view_in_app(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    _home_shown(page)
    before = page.url.split("?")[0]

    page.click('.note-body p a[data-brain-link-kind="folder"]')

    page.wait_for_function("() => location.search.includes('folder=projects')")
    assert store_state(page, "state.folder") == "projects"
    assert page.url.split("?")[0] == before
    # The folder view itself is on screen, not just the state (L5).
    page.wait_for_selector("#discovery .disc-folder-view", state="visible")
    assert "projects" in page.text_content("#discovery .view-head").lower()


def test_a_folder_link_leaves_a_showing_search_for_the_folder_view(
    browser: Any, static_origin: str
) -> None:
    """L6 ruling: a folder link while results show clears the query and opens the view."""
    page = boot(browser, static_origin, ApiStub(_notes()))
    _home_shown(page)
    page.fill("#q", "synthetic")
    page.wait_for_selector("#results .result", state="visible")

    page.click('.note-body p a[data-brain-link-kind="folder"]')

    page.wait_for_selector("#discovery .disc-folder-view", state="visible")
    assert page.input_value("#q") == ""
    assert store_state(page, "state.q") == ""
    assert page.locator("#results .result").count() == 0
    page.wait_for_function("() => !new URLSearchParams(location.search).has('q')")
    assert "folder=projects" in page.url


def test_a_folder_link_on_a_phone_shows_the_list_and_moves_focus(
    browser: Any, static_origin: str
) -> None:
    """At 375 the note page hides the list: the link must show it (design H1)."""
    page = boot(browser, static_origin, ApiStub(_notes()), width=375, height=900)
    _home_shown(page)
    page.evaluate("() => { document.body.dataset.view = 'note'; }")

    page.focus('.note-body p a[data-brain-link-kind="folder"]')
    page.keyboard.press("Enter")

    page.wait_for_selector("#discovery .disc-folder-view .view-head", state="visible")
    assert page.evaluate("document.body.dataset.view") == "list"
    page.wait_for_function(
        "() => document.activeElement?.classList.contains('disc-back')", timeout=5000)


def test_a_tag_link_sets_the_tag_filter(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")

    page.click('.note-body a[data-brain-link-kind="tag"]')

    page.wait_for_function("() => location.search.includes('tag=retro')")
    assert store_state(page, "state.filters.tag") == "retro"


def test_the_tag_index_link_opens_the_tag_picker(browser: Any, static_origin: str) -> None:
    """The real handler (filters.js) answers: the Tag picker's popover opens (L5)."""
    page = boot(browser, static_origin, ApiStub(_notes()))
    _home_shown(page)
    trigger = "#f-tag-picker"
    popover = "#" + page.get_attribute(trigger, "aria-controls")
    assert page.locator(popover).is_hidden()

    page.click('.note-body a[href="?view=tags"]')

    page.wait_for_selector(popover, state="visible")
    assert page.get_attribute(trigger, "aria-expanded") == "true"
    # The stub's two tags are each used once, so the picker folds them (PR-P).
    assert "Show 2 tags used once" in page.text_content(popover)


def test_an_id_link_that_is_not_id_shaped_is_ignored(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")
    before = page.url
    page.evaluate(
        """async () => {
            const links = await import("/static/js/links.js");
            window.__handled = links.followLink("?id=../../api/health");
        }"""
    )

    assert page.evaluate("window.__handled") is True
    assert page.text_content("#inspector .note-title") == "Other Note"
    assert page.url == before


def test_a_relative_path_link_opens_the_note_it_names(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")

    page.click('.note-body a:has-text("the deep note")')

    page.wait_for_function(
        "() => document.querySelector('#inspector .note-title')?.textContent === 'Deep'",
        timeout=8000,
    )


def test_a_relative_path_to_no_note_toasts_and_stays(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, OTHER_ID, "Other Note")
    before = page.url

    page.click('.note-body a:has-text("missing note")')

    page.wait_for_function("() => !document.getElementById('toast').hidden", timeout=5000)
    assert "No note at" in page.text_content("#toast")
    assert page.url == before


# ------------------------------------------------------------- U2-07 (c) --


@pytest.mark.parametrize(("width", "columns"), [(375, 1), (1024, 2), (2560, 3)])
def test_the_home_cards_reflow_by_the_note_column(
    browser: Any, static_origin: str, width: int, columns: int
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()), width=width)
    _home_shown(page)
    open_note(page, HOME_ID, "Home")  # a narrow landing stays on the list view

    tracks = page.evaluate(
        "() => getComputedStyle(document.querySelector('.note-body ul.cards'))"
        ".gridTemplateColumns.split(' ').length"
    )

    assert tracks == columns


def test_a_link_card_is_one_target_and_a_static_card_is_none(
    browser: Any, static_origin: str
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    _home_shown(page)

    counts = page.evaluate(
        """() => [...document.querySelectorAll('.note-body li.card')].map((card) => [
            card.classList.contains('card--link'),
            card.querySelectorAll('a[href], button').length,
        ])"""
    )

    assert counts == [[True, 1], [True, 1], [True, 1], [False, 0], [True, 1]]

    card = page.locator(".note-body li.card--link").first
    box = card.bounding_box()
    page.mouse.click(box["x"] + box["width"] - 4, box["y"] + box["height"] - 4)
    page.wait_for_function(
        "() => document.querySelector('#inspector .note-title')?.textContent === 'Other Note'",
        timeout=8000,
    )


def test_a_link_card_shows_its_hover_border(browser: Any, static_origin: str) -> None:
    """Design review @ 6f1c062b: `.note-body li.card` outranked the state rules."""
    page = boot(browser, static_origin, ApiStub(_notes()))
    _home_shown(page)
    card = page.locator(".note-body li.card--link").first
    border = "(el) => getComputedStyle(el).borderTopColor"
    accent = page.evaluate(
        """() => {
            const probe = document.createElement('span');
            document.body.appendChild(probe);
            probe.style.color = 'var(--accent)';
            const value = getComputedStyle(probe).color;
            probe.remove();
            return value;
        }"""
    )
    before = card.evaluate(border)

    card.hover()

    assert before != accent
    # The border colour transitions, so wait for it to settle on the accent.
    page.wait_for_function(
        """(accent) => getComputedStyle(
            document.querySelector('.note-body li.card--link')).borderTopColor === accent""",
        arg=accent, timeout=5000,
    )


def test_a_card_shows_its_icon_title_and_description(browser: Any, static_origin: str) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    _home_shown(page)

    first = page.locator(".note-body li.card").first

    assert first.locator(".card-icon").text_content() == "🧭"
    assert first.locator(".card-title").text_content().strip() == "Other Note"
    assert first.locator(".card-desc").text_content().strip() == "where the plans live"


# ---------------------------------------------------------------- U2-28 --


def test_the_heading_scale_steps_down_to_small_muted_labels(
    browser: Any, static_origin: str
) -> None:
    page = boot(browser, static_origin, ApiStub(_notes()))
    open_note(page, DEEP_ID, "Deep")

    styles = page.evaluate(
        """() => {
            const body = getComputedStyle(document.querySelector('.note-body p'));
            const root = parseFloat(getComputedStyle(document.documentElement).fontSize);
            const out = { body: parseFloat(body.fontSize), root, muted: '', steps: [] };
            for (const tag of ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']) {
                const s = getComputedStyle(document.querySelector('.note-body ' + tag));
                out[tag] = [parseFloat(s.fontSize), s.fontWeight, s.textTransform, s.color,
                            parseFloat(s.marginTop), parseFloat(s.marginBottom)];
            }
            const probe = document.createElement('span');
            document.body.appendChild(probe);
            probe.style.color = 'var(--ink-muted)';
            out.muted = getComputedStyle(probe).color;
            for (let n = 1; n <= 7; n += 1) {
                probe.style.marginTop = `var(--s-${n})`;
                out.steps.push(parseFloat(getComputedStyle(probe).marginTop));
            }
            probe.remove();
            return out;
        }"""
    )

    sizes = [styles[tag][0] for tag in ("h1", "h2", "h3", "h4")]
    assert sizes == sorted(sizes, reverse=True) and len(set(sizes)) == 4
    assert styles["h4"][0] == styles["body"] and styles["h4"][1] == "600"
    for tag in ("h5", "h6"):
        assert styles[tag][2] == "uppercase"
        assert styles[tag][3] == styles["muted"]
        assert styles[tag][0] == 0.8 * styles["root"]
    # Every heading margin is one of the --s-1 … --s-7 steps.
    for tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        assert styles[tag][4] in styles["steps"], (tag, styles[tag][4], styles["steps"])
        assert styles[tag][5] in styles["steps"], (tag, styles[tag][5], styles["steps"])
