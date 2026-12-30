"""Mirror conflicts are neither ordinary stale saves nor successful publication."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import pytest

from tests.ui_draft_harness import (
    ALPHA,
    BRAVO,
    DRAFT,
    SAVED_BODY,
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
)

pytestmark = pytest.mark.browser
PATH = f"/api/notes/{ALPHA}"
TOKEN = "b" * 32
SENTINEL = "hidden-response-detail"
RETRY = PATH + "/mirror/retry"


def _stored(body: str = SAVED_BODY, *, pending: bool = False) -> dict[str, Any]:
    note = {
        **_note(ALPHA), "tier": "ingested", "source_kind": "manual", "body": body,
        "body_hash": "sha256:x" if body == SAVED_BODY else "sha256:y",
        "html": "<p>Database copy</p>",
    }
    if pending:
        note.update(mirror_pending=True, mirror_token=TOKEN)
    return note


def _error(route: Any, code: str) -> None:
    status = {"mirror_unavailable": 503, "body_withheld": 403, "invalid_mirror_token": 400}
    route.fulfill(status=status.get(code, 409), json={"error": {"code": code, "message": SENTINEL}})


class Mirror:
    """Simulate the server boundary while recording every document mutation."""

    def __init__(self, page: Any, *, pending: bool = False) -> None:
        self.current = _stored(pending=pending)
        self.reads: list[str] = []
        self.writes: list[tuple[str, str, dict[str, Any]]] = []
        self.held: list[Any] = []
        self.issue = "mirror_pending"
        self.hold = False
        page.route("**" + PATH + "*", self.answer)
        page.route("**" + PATH + "/**", self.answer)
        _open(page, ALPHA)

    def answer(self, route: Any) -> None:
        req = route.request
        path = urlsplit(req.url).path
        if req.method == "GET":
            if path == PATH:
                self.reads.append(req.url)
                route.fulfill(json=self.current)
            else:
                route.fulfill(status=404, json={})
            return
        self.writes.append((req.method, path, req.post_data_json))
        if self.hold:
            self.held.append(route)
        elif self.issue:
            _error(route, self.issue)
        else:
            route.fulfill(json=self.current)


def _settle(page: Any) -> None:
    page.wait_for_timeout(220)


def _edit(page: Any) -> None:
    _draft(page, preview=False)
    page.evaluate("""() => {
        window.area = document.querySelector('.editor');
        area.setSelectionRange(1, 6, 'backward');
    }""")


def _intact(page: Any) -> None:
    selection = page.evaluate("""() => [area === document.querySelector('.editor'),
        area.selectionStart, area.selectionEnd, area.selectionDirection]""")
    assert selection == [True, 1, 6, "backward"]
    assert _draft_body(page) == DRAFT


def _status(page: Any) -> str:
    panel = page.locator(".mirror-status")
    assert panel.is_visible()
    assert panel.locator("[role=status]").count() == 1
    assert not page.locator(".conflict-action, .draft-switch, .note-bar .accent-btn").count()
    assert not page.locator(".note-bar button:has-text('Delete')").count()
    assert SENTINEL not in page.content()
    secret_sinks = page.evaluate("""JSON.stringify([history.state, location.href,
        sessionStorage, localStorage, document.documentElement.outerHTML])""")
    assert TOKEN not in secret_sinks
    text: str = panel.inner_text()
    return text


@pytest.mark.parametrize("code,expected", [
    ("mirror_conflict", "vault copy changed"), ("mirror_unavailable", "unavailable"),
])
def test_blocked_edit_needs_review(page: Any, code: str, expected: str) -> None:
    m = Mirror(page)
    m.issue = code
    _edit(page)
    page.click(".note-bar .accent-btn")
    _settle(page)
    assert expected in _status(page).lower()
    assert not page.locator(".mirror-retry").count()
    _intact(page)
    page.keyboard.press("Control+s")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    _settle(page)
    assert len(m.writes) == 1
    assert expected in _status(page).lower()
    page.click(".mirror-review")
    _settle(page)
    assert len(m.reads) >= 2 and all("?" not in url for url in m.reads[1:])
    _intact(page)
    assert not page.locator(".mirror-status").count()


def test_pending_save_verifies_saved_base_and_later_typing(page: Any) -> None:
    m = Mirror(page)
    _edit(page)
    m.hold = True
    page.click(".note-bar .accent-btn")
    _settle(page)
    assert len(m.held) == 1
    page.fill(".editor", "later typing")
    m.current = _stored(DRAFT, pending=True)
    _error(m.held.pop(), "mirror_pending")
    _settle(page)
    assert "pending" in _status(page).lower()
    assert len(m.reads) == 2
    assert _draft_body(page) == "later typing"
    page.keyboard.press("Control+s")
    page.click(".mirror-retry")
    _cancel(page)
    assert len(m.writes) == 1
    page.click(".mirror-retry")
    _confirm(page)
    _settle(page)
    assert m.writes[1:] == [("POST", RETRY, {"mirror_token": TOKEN})]
    page.fill(".editor", "after retry")
    m.current = _stored(DRAFT)
    m.held.pop().fulfill(json=m.current)
    _settle(page)
    assert not page.locator(".mirror-status,.conflict-action").count()
    assert page.input_value(".editor") == _draft_body(page) == "after retry"
    assert page.locator(".save-state").get_attribute("data-state") == "dirty"
    assert len(m.writes) == 2


def test_retry_after_reopen_never_resubmits_body(page: Any) -> None:
    m = Mirror(page, pending=True)
    assert "pending" in _status(page).lower()
    m.hold = True
    page.locator(".mirror-retry").focus()
    page.keyboard.press("Enter")
    _confirm(page)
    _settle(page)
    page.evaluate("document.querySelector('.mirror-retry')?.click()")
    _settle(page)
    assert m.writes == [("POST", RETRY, {"mirror_token": TOKEN})]
    m.current = _stored()
    m.held[0].fulfill(json=m.current)
    _settle(page)
    assert not page.locator(".mirror-status").count()
    assert page.locator(".note-body").inner_text() == "Database copy"


@pytest.mark.parametrize("code", [
    "mirror_conflict", "mirror_pending", "mirror_unavailable", "invalid_mirror_token",
])
def test_retry_rejection_retires_token(page: Any, code: str) -> None:
    m = Mirror(page, pending=True)
    _status(page)
    m.issue = code
    page.click(".mirror-retry")
    _confirm(page)
    _settle(page)
    assert "check" in _status(page).lower()
    assert not page.locator(".mirror-retry").count()
    m.current["mirror_token"] = "c" * 32
    page.click(".mirror-review")
    _settle(page)
    page.click(".mirror-retry")
    _confirm(page)
    _settle(page)
    assert m.writes[-1] == ("POST", RETRY, {"mirror_token": "c" * 32})
    assert len(m.writes) == 2


@pytest.mark.parametrize("mode", ["missing", "invalid", "readonly", "withheld"])
def test_only_authorized_editable_pending_notes_can_retry(page: Any, mode: str) -> None:
    m = Mirror(page, pending=True)
    _status(page)
    if mode == "missing":
        del m.current["mirror_token"]
    elif mode == "invalid":
        m.current["mirror_token"] = "malformed"
    elif mode == "readonly":
        m.current["editable"] = False
    else:
        m.current["withheld"] = "Unavailable"
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    _settle(page)
    assert not page.locator(".mirror-retry").count()
    if mode == "withheld":
        assert not page.locator(".mirror-status").count()
    assert not m.writes


def test_permission_loss_on_retry_preserves_only_unsent_draft(page: Any) -> None:
    m = Mirror(page, pending=True)
    _status(page)
    _edit(page)
    m.issue = "body_withheld"
    page.click(".mirror-retry")
    _confirm(page)
    _settle(page)
    assert not page.locator(".mirror-status,.note-title,.note-bar").count()
    assert page.locator(".copy-draft").is_visible()
    assert SENTINEL not in page.content()
    _intact(page)


@pytest.mark.parametrize("denied", [True, False])
def test_late_retry_cannot_repaint_another_note(page: Any, denied: bool) -> None:
    m = Mirror(page, pending=True)
    _status(page)
    m.hold = True
    page.click(".mirror-retry")
    _confirm(page)
    _settle(page)
    _open(page, BRAVO)
    if denied:
        _error(m.held[0], "body_withheld")
    else:
        m.held[0].fulfill(json=_stored())
    _settle(page)
    assert _shown_title(page) == TITLES[BRAVO]
    assert not page.locator(".mirror-status,.copy-draft").count()


def _hide(page: Any, value: bool) -> None:
    page.evaluate("""value => {
        Object.defineProperty(document, 'hidden', {value, configurable: true});
        document.dispatchEvent(new Event('visibilitychange'));
    }""", value)


def test_interrupted_retry_cannot_restore_stale_content(page: Any) -> None:
    m = Mirror(page, pending=True)
    m.hold = True
    page.click(".mirror-retry")
    _confirm(page)
    _settle(page)
    _hide(page, True)
    reads = []
    page.route("**" + PATH, lambda r: reads.append(r))
    _hide(page, False)
    m.held.pop().fulfill(json={**_stored(), "title": SENTINEL})
    _settle(page)
    assert len(reads) == 1
    assert SENTINEL not in page.content()
    _error(reads.pop(), "body_withheld")
    _settle(page)
    assert not page.locator(".note-title,.mirror-status").count()


def test_confirmation_does_not_survive_a_hidden_tab(page: Any) -> None:
    m = Mirror(page, pending=True)
    page.click(".mirror-retry")
    _hide(page, True)
    _hide(page, False)
    _confirm(page)
    _settle(page)
    assert not m.writes


def test_stale_body_replace_cannot_override_a_pending_mirror(page: Any) -> None:
    m = Mirror(page)
    m.issue = "stale_write"
    _edit(page)
    page.click(".note-bar .accent-btn")
    page.wait_for_selector(".conflict-action")
    m.current = _stored("other", pending=True)
    page.click(".conflict-action")
    _settle(page)
    assert not page.locator("#confirm-dialog").is_visible()
    assert "pending" in page.inner_text(".mirror-status").lower()
    assert not page.locator(".conflict-action").count()
    _intact(page)
    assert len(m.writes) == 1


@pytest.mark.parametrize("delete", [True, False])
def test_mirror_pending_does_not_offer_replaying_the_operation(page: Any, delete: bool) -> None:
    m = Mirror(page)
    if delete:
        page.click(".note-bar button:has-text('Delete')")
        page.fill("#confirm-input", TITLES[ALPHA])
        _confirm(page)
        _settle(page)
        assert not page.locator(".mirror-retry,.note-title,.note-bar").count()
        assert "Deleted from the database" in page.inner_text("#inspector")
        # A stale GET can still be in an intermediary cache after deletion.
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        _settle(page)
        assert "Deleted from the database" in page.inner_text("#inspector")
        assert not page.locator(".retry-note,.note-title,.note-bar").count()
        assert len(m.reads) == 1
    else:
        m.current = {**_stored(pending=True), "draft": True}
        page.click(".draft-switch")
        _settle(page)
        assert "pending" in _status(page).lower()
        assert page.locator(".mirror-retry").count() == 1
    assert SENTINEL not in page.content()
    assert len(m.writes) == 1


def test_pending_committed_body_matches_after_readback(page: Any) -> None:
    m = Mirror(page)
    _edit(page)
    m.current = _stored(DRAFT, pending=True)
    page.click(".note-bar .accent-btn")
    _settle(page)
    assert "pending" in _status(page).lower()
    assert len(m.reads) == 2 and len(m.writes) == 1
    assert page.input_value(".editor") == DRAFT
    dirty = page.evaluate("async () => (await import('/static/js/store.js')).hasUnsavedDraft()")
    assert dirty is False
    assert not page.locator(".save-state").count()


@pytest.mark.parametrize("code", ["body_withheld", "mirror_pending", "unknown"])
def test_retry_rejects_unusable_success(page: Any, code: str) -> None:
    m = Mirror(page, pending=True)
    m.issue = ""
    if code == "body_withheld":
        m.current = {**_stored(), "withheld": "unavailable"}
    elif code == "mirror_pending":
        m.current = _stored(pending=True)
    else:
        m.current = {**_stored(), "id": BRAVO, "title": SENTINEL}
    page.click(".mirror-retry")
    _confirm(page)
    _settle(page)
    assert SENTINEL not in page.content()
    assert not page.locator(".mirror-retry").count()
    assert "Vault copy verified" not in page.content()


@pytest.mark.parametrize("denied", [False, True])
def test_reverting_to_previous_text_during_pending_save_is_an_edit(page: Any, denied: bool) -> None:
    m = Mirror(page)
    _edit(page)
    m.hold = True
    page.click(".note-bar .accent-btn")
    _settle(page)
    page.fill(".editor", SAVED_BODY)
    page.evaluate("area.setSelectionRange(1, 6, 'backward')")
    m.current = _stored(DRAFT, pending=True)
    if denied:
        m.current["withheld"] = "unavailable"
    _error(m.held[0], "mirror_pending")
    _settle(page)
    assert _draft_body(page) == SAVED_BODY
    assert page.input_value(".editor") == SAVED_BODY
    assert page.evaluate("area.selectionDirection") == "backward"
    assert page.evaluate("async () => (await import('/static/js/store.js')).hasUnsavedDraft()")
    if denied:
        assert page.locator(".copy-draft").is_visible()
        assert not page.locator(".mirror-status").count()
    else:
        assert page.locator(".save-state[data-state=dirty]").is_visible()
        assert page.locator(".mirror-retry").is_visible()
