"""Focus and visibility refreshes must never overwrite an editor or newer selection."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_draft_harness import (
    _STUBS,
    ALPHA,
    BRAVO,
    DRAFT,
    TITLES,
    _api_log_fixture,  # noqa: F401
    _cancel,
    _confirm,
    _draft,
    _draft_body,
    _held_fixture,  # noqa: F401
    _note,
    _open,
    _page_fixture,  # noqa: F401
    _put_log_fixture,  # noqa: F401
    _shown_title,
    _static_origin_fixture,  # noqa: F401
    _wait_for_prompt,
)

pytestmark = pytest.mark.browser
NOTE = f"**/api/notes/{ALPHA}*"
NEW = {**_note(ALPHA), "body": "new text", "html": "<p>new text</p>",
       "title": "Second draft", "body_hash": "sha256:y"}


def _signal(page: Any) -> None:
    page.evaluate("""() => {
        window.dispatchEvent(new Event('focus'));
        document.dispatchEvent(new Event('visibilitychange'));
        window.dispatchEvent(new Event('pageshow'));
    }""")
    page.wait_for_timeout(260)


def _editor(page: Any) -> None:
    _open(page, ALPHA)
    _draft(page, preview=False)
    page.evaluate("""() => {
        window.area = document.querySelector('.editor');
        area.setSelectionRange(1, 5, 'backward');
    }""")


def _intact(page: Any, value: str = DRAFT) -> None:
    selection = page.evaluate("""() => [area === document.querySelector('.editor'),
        area.selectionStart, area.selectionEnd, area.selectionDirection]""")
    assert selection == [True, 1, 5, "backward"]
    assert page.input_value(".editor") == _draft_body(page) == value


def test_focus_coalesces_and_repaints_without_attribution(page: Any) -> None:
    _open(page, ALPHA)
    original = page.url
    page.evaluate("async () => (await import('/static/js/store.js')).state.sessionId = 'synthetic'")
    reads = []

    def send(route: Any) -> None:
        reads.append(route.request.url)
        route.fulfill(json=NEW)

    page.route(NOTE, send)
    _signal(page)
    assert _shown_title(page) == NEW["title"]
    assert len(reads) == 1 and "?" not in reads[0]
    assert page.url == original and page.inner_text(".note-body") == NEW["body"]
    page.evaluate("() => window.bodyNode = document.querySelector('.note-body')")
    _signal(page)
    assert len(reads) == 2
    assert page.evaluate("bodyNode === document.querySelector('.note-body')")


@pytest.mark.parametrize("status", [200, 404])
def test_retired_same_id_read_cannot_win(page: Any, status: int) -> None:
    _open(page, ALPHA)
    held: list[Any] = []
    page.route(NOTE, held.append, times=1)
    with page.expect_request(NOTE) as pending:
        page.evaluate("""async id => {
            const mod = await import('/static/js/inspector.js');
            window.old = mod.openNote(id);
        }""", ALPHA)
    with page.expect_event("requestfailed", predicate=lambda r: r == pending.value):
        _open(page, BRAVO)
    assert len(held) == 1
    _open(page, ALPHA)
    held[0].fulfill(status=status, json=NEW)
    page.evaluate("window.old")
    selected = page.evaluate("async () => (await import('/static/js/store.js')).state.selectedId")
    assert selected == ALPHA
    assert _shown_title(page) == TITLES[ALPHA]
    assert page.locator(".note-body").inner_text() == "synthetic"


def test_save_captures_submitted_text_and_keeps_later_edits(page: Any) -> None:
    _editor(page)
    held = []
    page.route(NOTE, lambda route: held.append(route))
    page.click(".note-bar button:has-text('Save')")
    page.fill(".editor", "later typing")
    page.evaluate("area.setSelectionRange(1, 5, 'backward')")
    page.keyboard.press("Control+s")
    page.wait_for_timeout(150)
    assert len(held) == 1
    assert held[0].request.post_data_json["body"] == DRAFT
    held[0].fulfill(json={"body_hash": "sha256:saved", "html": "<p>submitted</p>"})
    page.wait_for_timeout(120)
    _intact(page, "later typing")
    assert page.locator(".save-state").get_attribute("data-state") == "dirty"
    note = page.evaluate("async () => (await import('/static/js/store.js')).state.note")
    assert note["body"] == DRAFT


@pytest.mark.parametrize("preview", [True, False])
def test_conflict_reloads_only_with_confirmation(page: Any, preview: bool) -> None:
    _editor(page)
    if preview:
        page.click(".note-bar button:has-text('Preview')")
    page.route(NOTE, lambda route: route.fulfill(json=NEW))
    _signal(page)
    assert page.locator(".reload-note").is_visible()
    assert _draft_body(page) == DRAFT
    if not preview:
        _intact(page)
    note = page.evaluate("async () => (await import('/static/js/store.js')).state.note")
    assert note["body_hash"] == "sha256:x"
    page.click(".reload-note")
    _wait_for_prompt(page)
    _cancel(page)
    assert _draft_body(page) == DRAFT
    page.click(".reload-note")
    _wait_for_prompt(page)
    _confirm(page)
    page.wait_for_selector(".note-body")
    assert _draft_body(page) == NEW["body"]


@pytest.mark.parametrize("status", [200, 403, 404, 409, 500])
def test_unavailable_source_retires_everything_except_local_draft(page: Any, status: int) -> None:
    _editor(page)
    response = {**NEW, "withheld": "Unavailable"} if status == 200 else {
        "error": {"code": "body_withheld", "message": "synthetic denial"}}
    page.route(NOTE, lambda route: route.fulfill(status=status, json=response), times=1)
    _signal(page)
    assert page.locator(".copy-draft").is_visible()
    _intact(page)
    for marker in (TITLES[ALPHA], NEW["title"], NEW["body"], f"{ALPHA}.md"):
        assert marker not in page.inner_html("#inspector")
    assert not page.locator(".conflict-action, .note-body, .note-bar").count()
    page.click(".retry-note")
    page.wait_for_selector(".note-title")
    _intact(page)
    assert _shown_title(page) == TITLES[ALPHA]


def test_refresh_is_deferred_while_hidden_and_guarded_on_return(page: Any) -> None:
    _editor(page)
    page.click('.tab[data-tab="ingest"]')
    reads: list[str] = []

    def respond(route: Any) -> None:
        reads.append(route.request.url)
        route.fulfill(json=NEW)

    page.route(NOTE, respond)
    _signal(page)
    assert reads == []
    page.click('.tab[data-tab="notes"]')
    page.wait_for_timeout(200)
    assert len(reads) == 1
    _intact(page)
    assert page.locator(".conflict-action").is_visible()


def test_access_loss_aborts_stale_rail_requests(page: Any) -> None:
    held = []
    page.route("**/api/notes/n-alpha/links*", lambda route: held.append(route))
    _open(page, ALPHA)
    page.wait_for_timeout(130)
    assert len(held) == 1
    page.route(NOTE, lambda r: r.fulfill(status=404, json={}), times=1)
    with page.expect_event("requestfailed", predicate=lambda req: "/links" in req.url,
                           timeout=2000):
        _signal(page)
    assert page.locator(".retry-note").is_visible()
    held[0].fulfill(json={"backlinks": [{"title": "Stale document"}]})
    assert "Stale document" not in page.content()


def test_reload_cannot_overwrite_keystrokes_after_confirmation(page: Any) -> None:
    _editor(page)
    page.route(NOTE, lambda r: r.fulfill(json=NEW), times=1)
    _signal(page)
    held = []
    page.route(NOTE, lambda r: held.append(r), times=1)
    page.click(".reload-note")
    _wait_for_prompt(page)
    _confirm(page)
    page.wait_for_timeout(120)
    assert len(held) == 1
    page.fill(".editor", "later")
    held[0].fulfill(json=NEW)
    page.wait_for_timeout(120)
    assert _draft_body(page) == "later"
    assert page.input_value(".editor") == "later"


def test_refresh_retries_once_for_events_during_a_held_get(page: Any) -> None:
    _open(page, ALPHA)
    held = []
    page.route(NOTE, lambda route: held.append(route))
    _signal(page)
    _signal(page)
    assert len(held) == 1
    held[0].fulfill(json=_note(ALPHA))
    page.wait_for_timeout(240)
    assert len(held) == 2
    held[1].fulfill(json=NEW)
    page.wait_for_timeout(120)
    assert len(held) == 2 and _shown_title(page) == NEW["title"]


CANONICAL = "abcdef12-3456-789a-bcde-123456789012"


@pytest.mark.parametrize("typed", ["abcdef", CANONICAL.upper(), CANONICAL.replace("-", "")])
def test_prefix_resolves_to_the_selected_document(page: Any, typed: str) -> None:
    paths = []
    incoming = {**_note(ALPHA), "id": CANONICAL}

    def send(route: Any) -> None:
        paths.append(route.request.url.rsplit("/", 1)[1].split("?")[0])
        route.fulfill(json=incoming)

    page.route("**/api/notes/*", send)
    before = page.evaluate("history.length")
    page.evaluate("""async id => (await import('/static/js/inspector.js')).openNote(id)""", typed)
    assert _shown_title(page) == TITLES[ALPHA]
    assert page.url.endswith("?id=" + CANONICAL)
    assert page.evaluate("history.length") == before + 1
    _signal(page)
    assert paths == [typed if typed == "abcdef" else CANONICAL, CANONICAL]


def test_mismatched_note_cannot_replace_the_selected_one(page: Any) -> None:
    _open(page, ALPHA)
    page.route(NOTE, lambda r: r.fulfill(json={**NEW, "id": BRAVO}))
    _signal(page)
    assert page.locator(".retry-note").is_visible()
    assert NEW["title"] not in page.content() and NEW["body"] not in page.content()
    assert not page.locator(".editor, .note-bar").count()


def test_cannot_edit_the_previous_note_during_navigation(page: Any) -> None:
    _open(page, ALPHA)
    held = []
    page.route("**/api/notes/n-bravo*", lambda r: held.append(r), times=1)
    page.evaluate("""async id => {
        const { openNote } = await import('/static/js/inspector.js');
        window.loading = openNote(id);
    }""", BRAVO)
    page.wait_for_timeout(120)
    assert len(held) == 1
    page.keyboard.press("Control+e")
    assert not page.locator(".note-bar, .editor, .note-body").count()
    assert TITLES[ALPHA] not in page.inner_text("#inspector")
    held[0].fulfill(json=_note(BRAVO))
    page.evaluate("window.loading")
    assert _shown_title(page) == TITLES[BRAVO]


def test_withdrawn_preview_requires_explicit_discard(page: Any) -> None:
    _editor(page)
    page.click(".note-bar button:has-text('Preview')")
    page.route(NOTE, lambda r: r.fulfill(status=403, json={}))
    _signal(page)
    page.keyboard.press("Control+e")
    assert page.input_value(".editor") == DRAFT and not page.locator(".note-body").count()
    page.click(".discard-draft")
    _wait_for_prompt(page)
    assert TITLES[ALPHA] not in page.inner_text("#confirm-dialog")
    page.keyboard.press("Escape")
    assert _draft_body(page) == DRAFT
    page.click(".discard-draft")
    _wait_for_prompt(page)
    _confirm(page)
    assert _draft_body(page) == "" and not page.locator(".editor").count()


def test_sync_failed_retires_the_server_copy_but_preserves_the_editor(page: Any) -> None:
    _editor(page)
    page.route(NOTE, lambda route: route.fulfill(status=409, json={
        "error": {"code": "sync_failed", "message": "hidden message"}}), times=1)
    page.click(".note-bar button:has-text('Save')")
    page.wait_for_selector(".retry-note")
    status = page.inner_text(".note-refresh")
    assert "file was written" in status and "brain vault sync" in status
    assert "hidden message" not in page.content()
    _intact(page)
    assert not page.locator(".conflict-action, .note-bar").count()


@pytest.mark.parametrize("success", [True, False])
def test_late_save_response_cannot_change_a_new_selection(page: Any, success: bool) -> None:
    _editor(page)
    held = []
    page.route(NOTE, lambda r: held.append(r), times=1)
    page.evaluate("""async () => {
        const { saveNote } = await import('/static/js/inspector.js');
        window.saving = saveNote();
    }""")
    page.wait_for_timeout(120)
    assert len(held) == 1
    page.evaluate("""async id => {
        const { openNote } = await import('/static/js/inspector.js');
        window.nextNote = openNote(id);
    }""", BRAVO)
    _wait_for_prompt(page)
    _confirm(page)
    page.evaluate("window.nextNote")
    _draft(page, preview=False)
    held[0].fulfill(status=200 if success else 403, json=NEW if success else {})
    page.evaluate("window.saving")
    assert _shown_title(page) == TITLES[BRAVO]
    assert page.input_value(".editor") == DRAFT
    assert page.locator(".save-state").get_attribute("data-state") == "dirty"


def test_draft_survives_another_tabs_write_and_an_access_loss(page: Any) -> None:
    _editor(page)
    page.evaluate("""() => Object.defineProperty(navigator, 'clipboard', {
        value: {writeText: async value => { window.copied = value; }},
    })""")
    other = page.context.browser.new_page()
    saved = _note(ALPHA)

    def respond(route: Any) -> None:
        path = urlsplit(route.request.url).path
        if path == "/api/notes/" + ALPHA:
            if route.request.method == "PUT":
                assert route.request.post_data_json["body"] == NEW["body"]
                saved.update(NEW)
            route.fulfill(json=saved)
        elif path in _STUBS:
            route.fulfill(json=_STUBS[path])
        else:
            route.fulfill(status=404, json={})

    page.route(NOTE, respond)
    other.route("**/api/**", respond)
    try:
        other.goto(page.url.split("?")[0])
        wait_for_boot(other)
        _open(other, ALPHA)
        other.click(".note-bar button:has-text('Edit')")
        other.fill(".editor", NEW["body"])
        other.click(".note-bar button:has-text('Save')")
        other.wait_for_selector(".note-body")
        assert other.inner_text(".note-body") == NEW["body"]
        page.bring_to_front()
        _signal(page)
        _intact(page)
        assert page.locator(".reload-note").is_visible()
        saved["withheld"] = "Unavailable"
        _signal(page)
        page.click(".copy-draft")
        assert page.evaluate("window.copied") == DRAFT
        assert DRAFT not in page.evaluate("JSON.stringify([localStorage, sessionStorage])")
        assert NEW["body"] not in page.inner_html("#inspector")
        assert not page.inner_text("#note-announce")
        _intact(page)
    finally:
        other.close()


def test_clean_metadata_change_preserves_body_and_updates_header(page: Any) -> None:
    _open(page, ALPHA)
    moved = {**_note(ALPHA), "title": "Moved", "vault_path": "Elsewhere/new.md"}
    page.route(NOTE, lambda r: r.fulfill(json=moved))
    _signal(page)
    assert _shown_title(page) == "Moved"
    assert page.inner_text(".note-body") == "synthetic"
    assert "Elsewhere" in page.inner_text(".note-head")


def test_refresh_waits_for_a_pending_discard_answer(page: Any) -> None:
    _editor(page)
    reads = []
    page.route(NOTE, lambda r: reads.append(r))
    page.evaluate("""async id => {
        const {openNote} = await import('/static/js/inspector.js');
        window.pendingDiscard = openNote(id);
    }""", BRAVO)
    _wait_for_prompt(page)
    _signal(page)
    assert not reads
    _cancel(page)
    page.evaluate("window.pendingDiscard")
    page.wait_for_timeout(150)
    assert len(reads) == 1
    reads[0].fulfill(json=NEW)
    page.wait_for_selector(".reload-note")
    _intact(page)


@pytest.mark.parametrize("draft", [False, True])
def test_mobile_return_to_list_on_a_missing_note(page: Any, draft: bool) -> None:
    page.set_viewport_size({"width": 375, "height": 812})
    if draft:
        _editor(page)
    else:
        _open(page, ALPHA)
    page.route(NOTE, lambda r: r.fulfill(status=404, json={}))
    _signal(page)
    assert page.locator(".back-btn").is_visible()
    page.click(".back-btn")
    assert page.locator("body").get_attribute("data-view") == "list"
    assert _draft_body(page) == (DRAFT if draft else "")


def test_late_draft_switch_cannot_mark_another_note_private(page: Any) -> None:
    _open(page, ALPHA)
    held = []
    page.route("**/api/notes/n-alpha/draft", lambda r: held.append(r))
    page.click(".draft-switch")
    page.wait_for_timeout(120)
    assert len(held) == 1 and held[0].request.post_data_json == {"draft": True}
    _open(page, BRAVO)
    held[0].fulfill(json={"id": ALPHA, "draft": True})
    page.wait_for_timeout(120)
    assert _shown_title(page) == TITLES[BRAVO]
    assert not page.is_checked(".draft-switch input")


def test_earlier_focus_is_superseded_by_draft_switch(page: Any) -> None:
    _open(page, ALPHA)
    held = []
    page.route(NOTE, lambda r: held.append(r), times=1)
    _signal(page)
    assert len(held) == 1
    saved = {**_note(ALPHA), "draft": True}
    page.route(NOTE, lambda r: r.fulfill(json=saved))
    page.route("**/api/notes/n-alpha/draft", lambda r: r.fulfill(json={"id": ALPHA, "draft": True}))
    page.click(".draft-switch")
    page.wait_for_selector(".draft-hint", timeout=2500)
    held[0].fulfill(json=NEW)
    page.wait_for_timeout(170)
    assert _shown_title(page) == TITLES[ALPHA]
    assert page.is_checked(".draft-switch input")


def test_reopen_editor_uses_the_saved_link_spelling(page: Any) -> None:
    _editor(page)
    rendered = {**_note(ALPHA), "body": "[[Notes/Example]]", "body_hash": "sha256:saved"}
    page.route(NOTE, lambda route: route.fulfill(json=rendered))
    page.fill(".editor", "[[Example]]")
    page.click(".note-bar button:has-text('Save')")
    page.wait_for_selector(".note-body")
    page.click(".note-bar button:has-text('Edit')")
    assert page.input_value(".editor") == _draft_body(page) == rendered["body"]
    page.wait_for_selector(".save-state[data-state=saved]")


@pytest.mark.parametrize("status", [200, 403, 404, 500])
def test_already_consumed_read_cannot_supersede_same_note_reopen(page: Any, status: int) -> None:
    """A response consumed before abort still needs the selection-generation guard."""
    _open(page, ALPHA)
    body = NEW if status == 200 else {
        "error": {"code": "unavailable", "message": "Stale synthetic response"},
    }
    page.route(NOTE, lambda route: route.fulfill(status=status, json=body), times=1)
    # Hold only the parsed reply. All later requests use the browser's own fetch.
    page.evaluate("""async id => {
      const inspector = await import('/static/js/inspector.js');
      const fetch = window.fetch;
      window.fetch = async (...args) => {
        const response = await fetch(...args);
        if (!response.url.includes('/api/notes/' + id)) return response;
        window.fetch = fetch;
        const payload = await response.json();
        window.loaded = [response.status, payload];
        return {
          ok: response.ok, status: response.status, statusText: response.statusText,
          json: async () => {
            await new Promise(resolve => { window.resumeRead = resolve; });
            window.returned = payload;
            return payload;
          },
        };
      };
      window.originalRead = inspector.openNote(id).finally(() => { window.fetch = fetch; });
    }""", ALPHA)
    page.wait_for_function("typeof window.resumeRead === 'function'", timeout=5000)
    assert page.evaluate("window.loaded") == [status, body]
    try:
        _open(page, BRAVO)
        _open(page, ALPHA)
    finally:
        page.evaluate("async () => { window.resumeRead(); await window.originalRead; }")
    assert page.evaluate("window.returned") == body
    selected = page.evaluate("async () => (await import('/static/js/store.js')).state.selectedId")
    assert selected == ALPHA
    assert _shown_title(page) == TITLES[ALPHA]
    assert page.locator(".note-body").inner_text() == "synthetic"
    assert "Stale synthetic response" not in page.locator("body").inner_text()
