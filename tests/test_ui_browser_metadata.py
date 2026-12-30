"""The same draft survives metadata edits, refresh, conflicts and recovery."""
from __future__ import annotations

import json
from typing import Any

import pytest

from tests.ui_draft_harness import (
    ALPHA,
    BRAVO,
    SAVED_BODY,
    TITLES,
    _api_log_fixture,  # noqa: F401
    _cancel,
    _confirm,
    _held_fixture,  # noqa: F401
    _note,
    _open,
    _page_fixture,  # noqa: F401
    _put_log_fixture,  # noqa: F401
    _static_origin_fixture,  # noqa: F401
)

pytestmark = pytest.mark.browser
TOKEN = "a" * 64
NEXT = "b" * 64
PATH = f"/api/notes/{ALPHA}"
SAVE = '.note-bar button:text-is("Save")'


class Source:
    def __init__(self, page: Any, tier: str = "vault", **extra: Any) -> None:
        self.data = {**_note(ALPHA), "metadata_hash": TOKEN, "tier": tier,
                     "tags": ["one,two", "stored-only"], "content_type": "custom", **extra}
        self.writes: list[dict[str, Any]] = []
        self.reads = 0
        self.hold = False
        self.pending: list[Any] = []
        self.fail = ""
        self.denied = False
        page.route("**" + PATH + "*", self.answer)
        _open(page, ALPHA)

    def answer(self, route: Any) -> None:
        if route.request.method == "GET":
            self.reads += 1
            if self.denied:
                route.fulfill(status=403, json={"error": {"code": "body_withheld"}})
            else:
                route.fulfill(json=self.data)
            return
        self.writes.append(route.request.post_data_json)
        if self.hold:
            self.pending.append(route)
        else:
            self.resolve(route)

    def resolve(self, route: Any) -> None:
        if self.fail == "stale_write":
            route.fulfill(status=409, json={"error": {"code": self.fail, "message": "stale"}})
            return
        patch = self.writes[-1]
        for key in ("body", "title", "tags", "content_type"):
            if key in patch:
                if key == "tags" and self.data["tier"] == "ingested":
                    self.data[key] = [*self.data[key], *patch[key]]
                else:
                    self.data[key] = patch[key]
        self.data["metadata_hash"] = NEXT
        if self.fail == "mirror_pending":
            self.data.update(mirror_pending=True, mirror_token="f" * 32)
            route.fulfill(status=409, json={"error": {"code": self.fail, "message": "pending"}})
            return
        route.fulfill(json={k: self.data[k] for k in ("id", "html", "body_hash", "metadata_hash")})


def _edit(page: Any) -> None:
    page.click('.note-bar button:text-is("Edit")')
    assert page.locator(".note-details").count() == 1
    if not page.is_visible("#edit-title"):
        page.click(".note-details summary")


def _refresh(page: Any) -> None:
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(250)


@pytest.mark.parametrize("tier", ["vault", "ingested"])
def test_details_patch_preview_and_keyboard(page: Any, tier: str) -> None:
    src = Source(page, tier, body="\n" + SAVED_BODY + "\n")
    _edit(page)
    assert page.input_value("#edit-tags") == ("one,two\nstored-only" if tier == "vault" else "")
    page.fill("#edit-title", "  Changed  ")
    page.fill("#edit-tags", "" if tier == "vault" else "new,label\nNext")
    page.fill("#edit-type", " transcript ")
    page.click('.note-bar button:text-is("Preview")')
    assert not page.locator(".note-details").count()
    page.evaluate("import('/static/js/inspector.js').then(m => m.openNote('" + BRAVO + "'));0")
    page.wait_for_selector("dialog[open]")
    _cancel(page)
    _edit(page)
    assert page.input_value("#edit-title").strip() == "Changed"
    page.press("#edit-type", "Control+s")
    page.wait_for_selector(".editor", state="detached")
    assert src.writes == [{"body_hash": "sha256:x", "metadata_hash": TOKEN, "title": "Changed",
                           "tags": [] if tier == "vault" else ["new,label", "Next"],
                           "content_type": "transcript"}]
    assert src.reads >= 2 and "Changed" in page.inner_text(".note-title")
    assert TOKEN not in page.content() and TOKEN not in page.url


def test_stale_details_need_explicit_review(page: Any) -> None:
    src = Source(page)
    _edit(page)
    page.fill("#edit-title", "My version")
    src.data.update(title="Independent", metadata_hash=NEXT)
    src.fail = "stale_write"
    page.click(SAVE)
    page.wait_for_selector(".review-details")
    assert page.input_value("#edit-title") == "My version"
    assert not page.locator(".conflict-action").count()
    page.press("#edit-title", "Control+s")
    page.wait_for_timeout(140)
    assert len(src.writes) == 1
    page.click(".review-details")
    page.wait_for_selector("dialog[open]")
    assert "Independent" in page.inner_text("dialog[open]")
    _cancel(page)
    assert len(src.writes) == 1 and page.input_value("#edit-title") == "My version"
    page.click(".review-details")
    _confirm(page)
    assert len(src.writes) == 1
    src.fail = ""
    page.click(SAVE)
    page.wait_for_selector(".editor", state="detached")
    assert src.writes[-1] == {"title": "My version", "body_hash": "sha256:x",
                              "metadata_hash": NEXT}


@pytest.mark.parametrize("pending", [False, True])
def test_typing_during_save_even_back_to_base(page: Any, pending: bool) -> None:
    src = Source(page, "ingested")
    _edit(page)
    page.fill("#edit-title", "Accepted")
    src.hold = True
    page.click(SAVE)
    page.wait_for_timeout(120)
    page.fill("#edit-title", TITLES[ALPHA])
    if pending:
        src.fail = "mirror_pending"
    src.resolve(src.pending.pop())
    page.wait_for_timeout(290)
    assert len(src.writes) == 1 and page.is_visible(".editor")
    if pending:
        assert page.is_visible(".mirror-retry")
        assert not page.is_visible("#edit-title")
        src.data.pop("mirror_pending")
        src.data.pop("mirror_token")
        _refresh(page)
    assert page.input_value("#edit-title") == TITLES[ALPHA]
    assert page.get_attribute(".save-state", "data-state") == "dirty"


@pytest.mark.parametrize("remote", [False, True])
def test_metadata_only_denial_has_no_saved_content(page: Any, remote: bool) -> None:
    src = Source(page)
    _edit(page)
    page.fill("#edit-title", "My local change")
    if remote:
        src.data.update(body_hash="changed", body="New saved text")
        _refresh(page)
        assert page.is_visible(".review-details")
    src.denied = True
    _refresh(page)
    assert not page.locator("#edit-title").count()
    assert page.is_visible(".copy-draft")
    page.evaluate("""Object.defineProperty(navigator, 'clipboard',
                   {value: {writeText: async s => window.copied = s}})""")
    page.click(".copy-draft")
    text = page.evaluate("window.copied")
    assert json.loads(text) == {"title": "My local change"}
    for value in (SAVED_BODY, TITLES[ALPHA], "stored-only", TOKEN, "custom"):
        assert value not in text and value not in page.inner_text("#inspector")
    assert SAVED_BODY not in page.input_value(".editor")


def test_validation_and_mixed_save(page: Any) -> None:
    src = Source(page)
    _edit(page)
    for invalid in (" ", "x" * 201):
        page.fill("#edit-title", invalid)
        page.click(SAVE)
        assert not src.writes and page.is_visible(".detail-error")
    page.fill("#edit-title", "Valid")
    page.fill(".editor", "New text")
    page.click(SAVE)
    page.wait_for_selector(".editor", state="detached")
    assert src.writes == [{"title": "Valid", "body": "New text", "body_hash": "sha256:x",
                           "metadata_hash": TOKEN}]


def test_live_stale_metadata_preserves_focus_and_blocks_replacement(page: Any) -> None:
    src = Source(page)
    _edit(page)
    page.fill(".editor", "Body draft")
    page.fill("#edit-tags", "mine,one\ntwo")
    page.evaluate("document.activeElement.setSelectionRange(1, 4, 'backward')")
    src.data.update(tags=["new"], metadata_hash=NEXT)
    _refresh(page)
    assert page.is_visible(".review-details") and not page.locator(".conflict-action").count()
    assert page.evaluate("""() => {
        const field = document.activeElement;
        return [field.id, field.selectionStart, field.selectionEnd, field.selectionDirection];
    }""") == ["edit-tags", 1, 4, "backward"]
    page.click(".review-details")
    _confirm(page)
    assert not src.writes and page.input_value(".editor") == "Body draft"
    page.click(SAVE)
    page.wait_for_selector(".editor", state="detached")
    assert src.writes == [{"body": "Body draft", "metadata_hash": NEXT,
                           "body_hash": "sha256:x", "tags": ["mine,one", "two"]}]


def test_stale_body_cannot_use_replace_after_details_change(page: Any) -> None:
    src = Source(page)
    _edit(page)
    page.fill(".editor", "Draft")
    src.data.update(body_hash="changed", body="Remote")
    _refresh(page)
    assert page.is_visible(".conflict-action")
    page.fill("#edit-title", "Draft title")
    assert not page.locator(".conflict-action").count()
    assert page.is_visible(".review-details")
    page.click(".review-details")
    assert not page.locator("dialog[open]").count()
    assert not src.writes
    assert page.input_value(".editor") == "Draft"


@pytest.mark.parametrize("tier", ["vault", "ingested"])
def test_only_changed_fields_can_enter_metadata_recovery(page: Any, tier: str) -> None:
    src = Source(page, tier)
    _edit(page)
    page.fill("#edit-tags", "stored-only\nlocal-only")
    src.denied = True
    _refresh(page)
    shown = page.inner_text("#inspector")
    assert "local-only" in shown and "stored-only" not in shown
    assert TITLES[ALPHA] not in shown
    src.denied = False
    _refresh(page)
    assert page.input_value("#edit-tags") == "stored-only\nlocal-only"
    assert page.input_value(".editor") == SAVED_BODY


def test_edit_with_missing_authority_cannot_publish_metadata(page: Any) -> None:
    src = Source(page, metadata_hash=None)
    page.click('.note-bar button:text-is("Edit")')
    assert not page.locator(".note-details").count()
    page.fill(".editor", "Body only")
    page.click(SAVE)
    page.wait_for_selector(".editor", state="detached")
    assert src.writes == [{"body_hash": "sha256:x", "body": "Body only"}]


def test_empty_type_and_composition_do_not_mutate_other_fields(page: Any) -> None:
    src = Source(page, "ingested")
    _edit(page)
    page.fill("#edit-type", "")
    page.fill("#edit-tags", "one,two\nsecond#tag")
    page.dispatch_event("#edit-tags", "keydown", {"isComposing": True, "key": "s", "ctrlKey": True})
    page.wait_for_timeout(80)
    assert not src.writes
    page.press("#edit-tags", "Control+s")
    page.wait_for_selector(".editor", state="detached")
    assert src.writes == [{"metadata_hash": TOKEN, "body_hash": "sha256:x",
                           "tags": ["second#tag"]}]


@pytest.mark.parametrize("field,accepted,before", [
    ("#edit-tags", "agreed", "one,two\nstored-only"),
    ("#edit-type", "transcript", "custom"),
    ("#edit-title", "Accepted", TITLES[ALPHA]),
])
def test_denied_readback_does_not_expose_a_restored_original(
    page: Any, field: str, accepted: str, before: str,
) -> None:
    src = Source(page)
    _edit(page)
    page.fill(field, accepted)
    page.fill(".editor", "Body submitted")
    src.hold = True
    page.click(SAVE)
    page.wait_for_timeout(100)
    page.fill(field, before)
    page.fill(".editor", SAVED_BODY)
    src.denied = True
    src.resolve(src.pending.pop())
    page.wait_for_selector(".retry-note")
    assert not page.input_value(".editor")
    visible = page.inner_text("#inspector")
    for saved in (SAVED_BODY, TITLES[ALPHA], "one,two", "stored-only", "custom", TOKEN):
        assert saved not in visible
    src.denied = False
    _refresh(page)
    assert page.input_value(".editor") == SAVED_BODY
    assert page.input_value(field) == before
    assert page.get_attribute(".save-state", "data-state") == "dirty"


def test_non_string_metadata_token_rejected(page: Any) -> None:
    Source(page, metadata_hash=[TOKEN])
    page.click('.note-bar button:text-is("Edit")')
    assert not page.locator(".note-details").count()


def test_compared_tags_are_unambiguous_and_reloading_discards_fields(page: Any) -> None:
    src = Source(page)
    _edit(page)
    page.fill("#edit-tags", "red, blue")
    src.data.update(tags=["red", "blue"], metadata_hash=NEXT)
    _refresh(page)
    page.click(".review-details")
    page.wait_for_selector("dialog[open]")
    text = page.inner_text("dialog[open]")
    assert '"red, blue"' in text and '"red"' in text and '"blue"' in text
    _cancel(page)
    page.click(".reload-note")
    _confirm(page)
    page.wait_for_selector(".editor", state="detached")
    _edit(page)
    assert page.input_value("#edit-tags") == "red\nblue" and not src.writes


def test_multiline_title_is_not_silently_flattened(page: Any) -> None:
    src = Source(page)
    src.data.update(title="First line\nSecond line", metadata_hash=NEXT)
    _refresh(page)
    _edit(page)
    assert page.input_value("#edit-title") == "First line\nSecond line"
    page.fill("#edit-type", "code")
    page.click(SAVE)
    page.wait_for_selector(".editor", state="detached")
    assert src.writes == [{"content_type": "code", "body_hash": "sha256:x", "metadata_hash": NEXT}]


def test_type_only_save_and_later_typed_field_never_share_a_token(page: Any) -> None:
    src = Source(page)
    _edit(page)
    page.fill("#edit-type", "code")
    src.hold = True
    page.click(SAVE)
    page.wait_for_timeout(90)
    page.fill("#edit-title", "Later title")
    page.press("#edit-title", "Control+s")
    assert len(src.writes) == 1
    src.hold = False
    src.resolve(src.pending.pop())
    page.wait_for_timeout(250)
    assert page.input_value("#edit-title") == "Later title"
    page.click(SAVE)
    page.wait_for_selector(".editor", state="detached")
    assert src.writes == [
        {"content_type": "code", "body_hash": "sha256:x", "metadata_hash": TOKEN},
        {"title": "Later title", "body_hash": "sha256:x", "metadata_hash": NEXT},
    ]


@pytest.mark.parametrize("tier", ["vault", "ingested"])
def test_pending_or_noneditable_notes_never_offer_fields(page: Any, tier: str) -> None:
    src = Source(page, tier, editable=False)
    assert not page.locator('.note-bar button:text-is("Edit")').count()
    page.keyboard.press("Control+e")
    assert not page.locator(".note-details").count()
    src.data.update(editable=True, mirror_pending=True, mirror_token="f" * 32)
    _refresh(page)
    page.click('.note-bar button:text-is("Edit")')
    assert not page.locator(".note-details").count()
    assert not page.locator(SAVE).count()


def test_metadata_save_omits_all_unchanged_fields(page: Any) -> None:
    src = Source(page, "ingested")
    _edit(page)
    page.fill("#edit-type", " ")
    page.fill("#edit-tags", "stored-only")
    page.click(SAVE)
    page.wait_for_selector(".editor", state="detached")
    assert not src.writes


def test_retry_after_metadata_save_only_retries_the_mirror(page: Any) -> None:
    src = Source(page, "ingested")
    retried: list[Any] = []

    def retry(route: Any) -> None:
        retried.append((route.request.method, route.request.post_data_json))
        src.data.pop("mirror_pending")
        src.data.pop("mirror_token")
        route.fulfill(json=src.data)

    page.route("**" + PATH + "/mirror/retry", retry)
    _edit(page)
    src.fail = "mirror_pending"
    page.fill("#edit-title", "New name")
    page.click(SAVE)
    page.wait_for_selector(".mirror-retry")
    assert not page.locator("#edit-title").count()
    page.click(".mirror-retry")
    _confirm(page)
    page.wait_for_selector(".mirror-retry", state="detached")
    assert src.writes == [{"title": "New name", "body_hash": "sha256:x", "metadata_hash": TOKEN}]
    assert retried == [("POST", {"mirror_token": "f" * 32})]
    assert page.input_value("#edit-title") == "New name"


def test_conflict_then_expired_session_includes_only_the_local_change(page: Any) -> None:
    src = Source(page)
    _edit(page)
    page.fill("#edit-title", "Still mine")
    src.data.update(body_hash="remote", body="Remote content")
    _refresh(page)
    assert page.is_visible(".review-details")
    page.route("**" + PATH,
               lambda r: r.fulfill(status=403, json={"error": {"code": "invalid_token"}}))
    _refresh(page)
    recovery = page.input_value(".token-notice-draft")
    assert json.loads(recovery) == {"title": "Still mine"}
    for secret in (SAVED_BODY, "Remote content", TITLES[ALPHA], "stored-only", TOKEN):
        assert secret not in recovery
