"""Local search privacy across actual Chromium navigation, using synthetic API data."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_ingest_harness import ENABLED_CONFIG
from tests.ui_middle_harness import result_row, search_payload
from tests.ui_note_page_harness import HOME_ID, OTHER_ID, ApiStub, note_payload
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser
JOB = "1" * 32
HIDE = "#hide-confidential"
BADGE = "#results .confidential-badge"
SECRET = "Synthetic restricted result"


class LocalApi(ApiStub):
    def __init__(self) -> None:
        super().__init__({
            HOME_ID: note_payload(HOME_ID, "Home", "Synthetic home", vault_path="index.md"),
            OTHER_ID: note_payload(OTHER_ID, SECRET, "Synthetic protected text"),
        })
        self.available = True
        self.search_modes: list[str | None] = []
        self.kind = "ingest.paste"
        self.details = 0
        self.hold = ""
        self.pending: list[tuple[Any, Any]] = []

    def handle(self, route: Any) -> None:
        url = urlsplit(route.request.url)
        mode = parse_qs(url.query).get("include_confidential", [None])[0]
        path = url.path
        data: Any
        if path == "/api/health":
            data = {**self._read(path), "private_search_available": self.available}
        elif path == "/api/search":
            self.search_modes.append(mode)
            rows = [result_row(1, id=HOME_ID)]
            if mode == "1":
                rows.append(result_row(2, id=OTHER_ID, title=SECRET,
                                       sensitivity="confidential", snippet="Private passage"))
            facets = {"tag": [{"value": "restricted-tag", "count": 7}]} if mode == "1" else None
            data = search_payload(rows, facets=facets)
        elif path == "/api/ingest/config":
            data = ENABLED_CONFIG
        elif path == "/api/jobs":
            data = {"jobs": [{"id": JOB, "kind": "ingest.file", "state": "succeeded",
                              "title_withheld": True, "document_id": None}]}
        elif path in ("/api/ingest/paste", f"/api/jobs/{JOB}"):
            if mode == "1":
                self.details += 1
            data = {
                "id": JOB, "kind": self.kind, "state": "succeeded", "events": [],
                "created_at": "2026-01-01T10:00:00Z",
                "result": {"sensitivity": "confidential", "outcome": "ingested",
                           "title_withheld": True,
                           "document_id": OTHER_ID if mode == "1" else None},
            }
        else:
            super().handle(route)
            return
        if path == self.hold:
            self.pending.append((route, data))
        else:
            route.fulfill(json=data)

    def release(self) -> None:
        for route, data in self.pending:
            route.fulfill(json=data)
        self.pending.clear()
        self.hold = ""


@pytest.fixture(scope="module")
def runtime() -> Iterator[tuple[Any, str]]:
    playwright = pytest.importorskip("playwright.sync_api")
    with serve_static_tree() as origin, playwright.sync_playwright() as driver:
        browser = driver.chromium.launch()
        try:
            yield browser, origin
        finally:
            browser.close()


@pytest.fixture
def app(runtime: tuple[Any, str]) -> Iterator[tuple[Any, LocalApi]]:
    browser, origin = runtime
    ctx = browser.new_context()
    api = LocalApi()
    ctx.route("**/api/**", api.handle)
    page = ctx.new_page()
    page.set_default_timeout(4500)
    page.goto(f"{origin}/static/index.html")
    wait_for_boot(page)
    page.wait_for_selector(".note-title")
    try:
        yield page, api
    finally:
        ctx.close()


def _submit(page: Any) -> None:
    page.click('.tab[data-tab="ingest"]')
    page.fill("#ingest-title", "Test upload")
    page.fill("#ingest-body", "Synthetic submission")
    page.click("#ingest-submit")
    page.wait_for_selector("#ingest-jobs .job-withheld")


@pytest.mark.parametrize("width", [320, 1024, 1440])
def test_local_defaults_and_result_navigation(app: tuple[Any, LocalApi], width: int) -> None:
    p, api = app
    p.set_viewport_size({"width": width, "height": 900})
    toggle = p.get_by_role("switch", name="Hide confidential results")
    assert toggle.is_visible() and not toggle.is_checked()
    p.fill("#q", "sample")
    p.wait_for_selector(BADGE)
    assert api.search_modes == ["1"]
    assert p.locator(BADGE).inner_text() == "Confidential"
    assert p.get_by_role("link", name="Confidential", exact=False).count() == 1
    assert p.eval_on_selector(".ledger", "e=>e.scrollWidth<=e.clientWidth")
    with p.expect_request(lambda r: urlsplit(r.url).path == f"/api/notes/{OTHER_ID}") as opened:
        p.locator("#results a", has_text=SECRET).click()
    assert not urlsplit(opened.value.url).query
    p.wait_for_function("t=>document.querySelector('.note-title')?.textContent===t", arg=SECRET)
    assert OTHER_ID in p.url and "include_confidential" not in p.url
    p.go_back()
    p.wait_for_function("t=>document.querySelector('.note-title')?.textContent==='Home'")
    assert HOME_ID in p.url


def test_hiding_clears_before_response_and_persists_across_tabs(
    app: tuple[Any, LocalApi],
) -> None:
    p, api = app
    p.fill("#q", "synthetic")
    p.wait_for_selector(BADGE)
    other = p.context.new_page()
    p.wait_for_function("() => location.search.includes('q=synthetic')")
    other.goto(p.url)
    other.wait_for_selector(BADGE, timeout=4500)
    assert "restricted-tag" in p.locator("#f-tag").text_content()
    api.hold = "/api/search"
    p.check(HIDE)
    other.wait_for_selector(HIDE + ":checked", timeout=4500)
    for tab in (p, other):
        assert SECRET not in tab.locator("#results").text_content()
        assert "Private passage" not in tab.locator("#results").text_content()
        assert "restricted-tag" not in tab.locator("#f-tag").text_content()
        assert not tab.is_visible("#pager")
        assert "include_confidential" not in tab.url
    p.wait_for_timeout(120)
    assert api.search_modes[-2:] == ["0", "0"]
    api.release()
    p.wait_for_selector("#results .result")
    p.reload()
    p.wait_for_selector("#results .result")
    assert p.is_checked(HIDE) and api.search_modes[-1] == "0"
    assert p.locator(BADGE).count() == 0
    p.uncheck(HIDE)
    p.wait_for_selector(BADGE)


def test_hiding_rejects_late_search_and_receipt(app: tuple[Any, LocalApi]) -> None:
    p, api = app
    api.hold = "/api/search"
    with p.expect_request("**/api/search?*"):
        p.fill("#q", "slow")
    api.hold = ""
    p.check(HIDE)
    p.wait_for_selector("#results .result")
    api.release()
    p.wait_for_timeout(120)
    assert p.locator(BADGE).count() == 0
    _submit(p)
    assert api.details == 0
    # Keep Ingest active while another tab changes the preference.
    other = p.context.new_page()
    other.goto(p.url)
    other.wait_for_selector(HIDE + ":checked")
    with p.expect_request("**/api/jobs/*?include_confidential=1"):
        other.uncheck(HIDE)
    p.wait_for_selector(".private-open")
    api.hold = f"/api/jobs/{JOB}"
    with p.expect_request("**/api/jobs/*?include_confidential=1"):
        p.click(".private-open")
    other.check(HIDE)
    p.wait_for_selector(".private-open", state="detached")
    api.release()
    assert OTHER_ID not in p.url and p.is_visible("#tab-ingest")
    p.wait_for_timeout(120)
    assert p.locator("#ingest-jobs .job-open").count() == 0
    assert OTHER_ID not in p.locator("#ingest-jobs").inner_html()


def test_withheld_receipt_opens_only_on_request_and_respects_drafts(
    app: tuple[Any, LocalApi],
) -> None:
    p, api = app
    p.click('.note-bar button:has-text("Edit")')
    p.fill(".editor", "unsaved synthetic draft")
    _submit(p)
    button = p.get_by_text("Open document", exact=True)
    button.wait_for()
    assert api.details == 1
    assert not p.locator("#ingest-history a, #ingest-history .history-open").count()
    assert SECRET not in p.locator("#ingest-jobs").text_content()
    assert OTHER_ID not in p.evaluate("JSON.stringify(sessionStorage)")
    button.click()
    p.wait_for_selector("#confirm-dialog[open]")
    p.click('#confirm-dialog button[value="cancel"]')
    p.wait_for_selector("#confirm-dialog[open]", state="hidden")
    assert p.input_value(".editor") == "unsaved synthetic draft"
    p.click('.tab[data-tab="ingest"]')
    button.click()
    p.click("#confirm-ok")
    p.wait_for_function("t=>document.querySelector('.note-title')?.textContent===t", arg=SECRET)
    assert OTHER_ID in p.url and p.is_visible("#tab-notes")


def test_no_capability_does_not_opt_in(app: tuple[Any, LocalApi]) -> None:
    p, api = app
    api.available = False
    p.goto(p.url + "&include_confidential=1")
    wait_for_boot(p)
    assert not p.is_visible(HIDE)
    p.fill("#q", "public")
    p.wait_for_selector("#results .result")
    assert api.search_modes == [None]
    _submit(p)
    assert api.details == 0 and not p.locator("#ingest-jobs .job-open").count()


def test_narrowing_a_query_does_not_log_the_previous_private_search(
    app: tuple[Any, LocalApi],
) -> None:
    p, api = app
    p.fill("#q", "private query")
    p.wait_for_selector(BADGE)
    p.check(HIDE)
    p.wait_for_selector("#results a")
    assert api.search_modes == ["1", "0"]
    with p.expect_request(lambda r: urlsplit(r.url).path == f"/api/notes/{HOME_ID}") as opened:
        p.click("#results a")
    assert not urlsplit(opened.value.url).query


def test_resumed_file_finishing_before_health_waits_for_permission(
    app: tuple[Any, LocalApi],
) -> None:
    p, api = app
    api.kind = "ingest.file"
    p.evaluate("id => sessionStorage.setItem('brain-ui-jobs', JSON.stringify([id]))", JOB)
    api.hold = "/api/health"
    p.reload(wait_until="domcontentloaded")
    p.click('.tab[data-tab="ingest"]')
    p.wait_for_selector("#ingest-jobs .job-withheld")
    assert api.details == 0
    api.release()
    p.wait_for_selector("#ingest-jobs .private-open")
    p.click('.tab[data-tab="notes"]')
    p.check(HIDE)
    assert not p.locator("#ingest-jobs .private-open").count()
    assert OTHER_ID not in p.locator("#ingest-jobs").inner_html()


def test_malformed_preference_and_storage_removal_do_not_reveal_results(
    app: tuple[Any, LocalApi],
) -> None:
    p, api = app
    p.evaluate("localStorage.setItem('brain-ui-hide-confidential', 'invalid')")
    p.reload()
    wait_for_boot(p)
    assert p.is_checked(HIDE)
    p.fill("#q", "sample")
    p.wait_for_selector("#results a")
    assert api.search_modes == ["0"]
    other = p.context.new_page()
    other.goto(p.url)
    other.evaluate("localStorage.removeItem('brain-ui-hide-confidential')")
    p.wait_for_timeout(120)
    assert p.is_checked(HIDE) and not p.locator(BADGE).count()


def test_pending_health_defers_typing_until_scope_is_known(app: tuple[Any, LocalApi]) -> None:
    p, api = app
    api.hold = "/api/health"
    with p.expect_request("**/api/health"):
        p.reload(wait_until="domcontentloaded")
    p.fill("#q", "synthetic query")
    p.wait_for_timeout(350)  # past both search and URL debounces
    assert not api.search_modes
    api.release()
    p.wait_for_selector(BADGE)
    assert api.search_modes == ["1"]


def test_health_failure_replays_only_a_protected_search(app: tuple[Any, LocalApi]) -> None:
    p, api = app
    p.check(HIDE)
    p.route("**/api/health", lambda route: route.fulfill(status=503, json={}))
    p.goto(p.url + "&q=sample")
    p.wait_for_selector("#results a")
    assert api.search_modes == ["0"]
    assert not p.locator(BADGE).count()
    assert not p.is_visible(HIDE)


def test_no_receipt_navigation_after_hiding_during_draft_prompt(
    app: tuple[Any, LocalApi],
) -> None:
    p, api = app
    other = p.context.new_page()
    other.goto(p.url)
    other.wait_for_selector(HIDE)
    p.click('.note-bar button:has-text("Edit")')
    p.fill(".editor", "unsaved text")
    _submit(p)
    p.click(".private-open")
    p.wait_for_selector("#confirm-dialog[open]")
    other.check(HIDE)
    p.wait_for_selector(".private-open", state="detached")
    p.click("#confirm-ok")
    p.wait_for_selector("#confirm-dialog[open]", state="hidden")
    assert p.is_visible("#tab-ingest") and OTHER_ID not in p.url
    assert api.details == 1
    p.click('.tab[data-tab="notes"]')
    assert p.input_value(".editor") == "unsaved text"


def test_scoped_receipt_rechecks_after_draft_confirmation(
    app: tuple[Any, LocalApi],
) -> None:
    p, api = app
    p.click('.note-bar button:has-text("Edit")')
    p.fill(".editor", "retained draft")
    _submit(p)
    p.click(".private-open")
    p.wait_for_selector("#confirm-dialog[open]")
    p.route("**/api/jobs/*?include_confidential=1",
            lambda route: route.fulfill(status=404, json={}))
    with p.expect_request("**/api/jobs/*?include_confidential=1"):
        p.click("#confirm-ok")
    p.wait_for_selector(".private-open", state="detached")
    assert OTHER_ID not in p.url
    assert api.details == 1
    p.click('.tab[data-tab="notes"]')
    assert p.input_value(".editor") == "retained draft"


@pytest.mark.parametrize("allow", [True, False])
def test_modified_receipt_checks_before_navigation(
    app: tuple[Any, LocalApi], allow: bool,
) -> None:
    p, api = app
    _submit(p)
    p.wait_for_selector(".private-open")
    api.hold = f"/api/jobs/{JOB}"
    with p.expect_popup() as popup, p.expect_request("**/api/jobs/*?include_confidential=1"):
        p.click(".private-open", button="middle")
    other = popup.value
    assert other.url == "about:blank" and other.evaluate("window.opener === null")
    if allow:
        api.release()
        other.wait_for_url(f"**/?id={OTHER_ID}", timeout=4500)
        assert JOB not in other.url and "include_confidential" not in other.url
    else:
        api.hold = ""
        route, _ = api.pending.pop()
        with other.expect_event("close", timeout=4500):
            route.fulfill(status=404, json={})
    assert OTHER_ID not in p.url
