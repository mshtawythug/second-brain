"""`js/api.js`'s two parse-failure paths, EXECUTED against a real `fetch`.

L4 from the phase-2 review. `api()` parsed the response body inside a
`try`/`catch` that returned `null` on failure — for BOTH the error path and the
success path. On an error response that is correct and deliberate: a proxy or a
gateway can answer with HTML, and the error branch falls back to
``response.statusText``. On a SUCCESSFUL response it is not: every route under
``ui/`` returns ``JSONResponse`` (verified — no 204, no empty-body 200), so a
2xx whose body will not parse is a broken server contract, and ``null`` made the
app pretend it had data.

WHAT THE OLD BEHAVIOUR COST. The caller destructures off ``null`` and throws a
raw ``TypeError`` from wherever it first touched the payload — "Cannot read
properties of null (reading 'body')" — which names a symptom several frames away
from the cause. ``loadFacets`` swallows its exception entirely, so the filter
dropdowns simply stay empty with nothing logged anywhere.

BOTH DIRECTIONS ARE TESTED HERE, and that is the point rather than thoroughness:
the fix is only correct if it distinguishes the two cases. A change that threw
on every unparseable body would break the deliberate error-path fallback, and a
test for the success path alone would not notice.

This module needs a browser because ``api()`` closes over the real ``fetch`` and
``Response``; it is not reachable from node without reimplementing both.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from brain.ui.app import static_dir

pytestmark = pytest.mark.browser

#: Enough of a boot for the page to evaluate its modules. The assertions never
#: read the app's state — they call ``api()`` directly — so these only exist to
#: keep boot() from throwing noise into the console.
_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": []},
    "/api/tree": {"count": 0, "name": "", "path": "", "empty_hint": "none",
                  "children": [], "notes": []},
    "/api/facets": {"sources": [], "content_types": [], "tags": []},
}


@pytest.fixture(scope="module")
def static_origin() -> Iterator[str]:
    handler = partial(SimpleHTTPRequestHandler, directory=str(static_dir().parent))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def page(static_origin: str) -> Iterator[Any]:
    """A loaded page whose ``/api/broken`` answers with a body that is not JSON.

    The status is chosen by the query string so one route handler covers both
    directions: ``?status=200`` is the success path, ``?status=500`` the error
    path. Serving the SAME malformed body for both is what makes the pair a
    controlled comparison — the only variable is the status code.
    """
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )

    def route_api(route: Any) -> None:
        url = route.request.url
        path = "/" + url.split("127.0.0.1:")[-1].split("/", 1)[-1]
        if path.split("?")[0] == "/api/broken":
            status = 500 if "status=500" in url else 200
            route.fulfill(status=status, content_type="application/json",
                          body="<!doctype html><p>not json at all")
            return
        body = _STUBS.get(path.split("?")[0])
        route.fulfill(status=200 if body else 404,
                      body=json.dumps(body) if body else "{}",
                      content_type="application/json")

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page()
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html")
            yield pg
        finally:
            browser.close()


def _call(page: Any, path: str) -> dict[str, Any]:
    """Call the REAL ``api()`` and report what it did, without throwing."""
    result: dict[str, Any] = page.evaluate(
        """async (p) => {
            const mod = await import("/static/js/api.js");
            try {
                const value = await mod.api(p);
                return { threw: false, value };
            } catch (error) {
                return {
                    threw: true, message: String(error.message),
                    code: error.code || null, status: error.status || null,
                };
            }
        }""",
        arg=path,
    )
    return result


def test_a_successful_response_that_is_not_json_throws_instead_of_returning_null(
    page: Any,
) -> None:
    """The defect, as a property.

    Asserts the THROW and the code, not just "not null". A version that threw a
    bare ``TypeError`` from somewhere inside would also stop returning null and
    would be no better than the defect — the whole complaint was that the error
    did not name its cause.
    """
    result = _call(page, "/api/broken")

    assert result["threw"] is True, (
        f"api() returned {result.get('value')!r} for a 200 whose body is not "
        f"JSON. Returning null here makes every caller destructure off null and "
        f"throw a TypeError far from the cause."
    )
    assert result["code"] == "malformed_response", (
        f"the failure is not typed (code={result['code']!r}); callers cannot "
        f"tell a broken server contract from any other error"
    )
    assert result["status"] == 200
    assert "not JSON" in result["message"]


def test_an_error_response_that_is_not_json_still_falls_back_to_the_status_text(
    page: Any,
) -> None:
    """The half that must NOT change — the deliberate swallow.

    Same malformed body, only the status differs. If this reddened, the fix
    would have replaced one defect with another: an error response carrying HTML
    from a proxy is ordinary, and reporting "the body is not JSON" instead of the
    actual HTTP failure would hide the real problem behind a parsing detail.
    """
    result = _call(page, "/api/broken?status=500")

    assert result["threw"] is True
    assert result["code"] == "http_error", (
        f"an unparseable ERROR body was reported as {result['code']!r}; the "
        f"error path must keep falling back to the status, not the parse"
    )
    assert result["status"] == 500
    assert "not JSON" not in result["message"]


def test_a_token_with_reserved_characters_reaches_the_api_intact(
    static_origin: str,
) -> None:
    """L-3 (phase-7 review): the fragment the CLI prints is the one ``api.js`` decodes.

    ``api.js`` runs ``decodeURIComponent`` on ``#t=…``. Before the fix,
    ``browser_url`` wrote the token raw, so a ``--token`` containing ``%`` threw
    ``URIError`` at module evaluation and the page never booted; ``#`` would
    have truncated it. The URL here is built by the REAL ``browser_url``, so the
    Python and JavaScript halves are tested as one contract.
    """
    from urllib.parse import urlsplit

    from brain.ui.server import browser_url

    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )
    token = "50% off #1"
    fragment = urlsplit(browser_url("127.0.0.1", 8765, token)).fragment
    seen: list[str] = []

    def route_api(route: Any) -> None:
        seen.append(route.request.headers.get("x-brain-ui-token", ""))
        path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
        body = _STUBS.get(path.split("?")[0])
        route.fulfill(status=200 if body else 404,
                      body=json.dumps(body) if body else "{}",
                      content_type="application/json")

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page()
            errors: list[str] = []
            pg.on("pageerror", lambda exc: errors.append(str(exc)))
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html#{fragment}")
            pg.wait_for_load_state("networkidle")
            booted = pg.evaluate(
                """async () => {
                    try {
                        const mod = await import("/static/js/api.js");
                        await mod.api("/api/health");
                        return true;
                    } catch (error) {
                        return String(error);
                    }
                }"""
            )
        finally:
            browser.close()

    assert errors == [], f"the page threw while reading the token: {errors}"
    assert booted is True, booted
    assert seen and set(seen) == {token}, seen


# ---------------------------------------------------------------------------
# UI-10 (QA B34): a 403 `invalid_token` explains itself, once per page
# ---------------------------------------------------------------------------

#: The two notice texts, as the reader sees them (``<code>`` spans flatten).
_TOKEN_MISSING = (
    "This brain ui server needs its access token. Open the full URL that brain ui "
    "printed in the terminal; it ends in #t=…."
)
_TOKEN_REFUSED = (
    "The access token in this link is not the one this server is using. Open the "
    "URL that brain ui printed when it started; a restarted server mints a new "
    "token unless --token was given."
)
_WRONG_TOKEN = "wrong-synthetic-token-7c1e"

#: Round 1 (security): the refusal's message is MARKUP, so a notice that echoed
#: the server's message, or built itself with innerHTML, would run it.
_HOSTILE_MESSAGE = "<img src=x onerror=window.__xss=1>synthetic refusal"

#: What the page reports once it has settled. Runs `api()` twice more after
#: boot, so "once per page" and "the error still propagates" are observed on
#: the same page; then reads the notice, focus, inertness and the address bar.
_INSPECT = """async () => {
    const mod = await import("/static/js/api.js");
    const calls = [];
    for (const path of ["/api/health", "/api/tree"]) {
        try { await mod.api(path); calls.push(null); }
        catch (error) { calls.push(error.code || "?"); }
    }
    const notices = document.querySelectorAll("#token-notice");
    const first = notices[0];
    const card = first ? first.querySelector(".token-notice-card") : null;
    const text = first ? first.querySelector(".token-notice-text").textContent : null;
    return {
        count: notices.length,
        role: first ? first.getAttribute("role") : null,
        text: text === null ? null : text.replace(/\\s+/g, " ").trim(),
        cardText: card ? card.textContent : "",
        imgs: first ? first.querySelectorAll("img").length : 0,
        xss: window.__xss === undefined ? null : String(window.__xss),
        visible: first ? first.getBoundingClientRect().width > 0 : false,
        focusInside: first ? first.contains(document.activeElement) : false,
        noticeInert: first ? first.inert : null,
        appInert: ["header.topbar", "main#tab-notes"].map(
            (sel) => document.querySelector(sel).inert),
        calls,
        hash: location.hash,
        href: location.href,
        html: document.documentElement.outerHTML,
    };
}"""


def _load_against(
    static_origin: str, *, fragment: str, status: int, code: str
) -> dict[str, Any]:
    """Load the shell against an API that answers every call with ``status``.

    A 200 serves the boot stubs; anything else answers with the standard error
    envelope carrying ``code`` and :data:`_HOSTILE_MESSAGE`. After inspecting
    the page, it presses the palette shortcut and reports whether the palette
    opened (``palette_open``).
    """
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )

    def route_api(route: Any) -> None:
        if status == 200:
            path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
            body = _STUBS.get(path.split("?")[0])
            route.fulfill(status=200 if body else 404,
                          body=json.dumps(body) if body else "{}",
                          content_type="application/json")
            return
        envelope = {"error": {"code": code, "message": _HOSTILE_MESSAGE}}
        route.fulfill(status=status, body=json.dumps(envelope),
                      content_type="application/json")

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page()
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html{fragment}")
            pg.wait_for_load_state("networkidle")
            result: dict[str, Any] = pg.evaluate(_INSPECT)
            pg.keyboard.press("Control+p")
            result["palette_open"] = pg.evaluate(
                "() => !!document.querySelector('dialog#palette[open]')"
            )
        finally:
            browser.close()
    return result


def _assert_the_notice_is_safe(result: dict[str, Any]) -> None:
    """Round 1 (security): the server's message never reaches the notice."""
    assert result["xss"] is None, "the refusal's markup ran"
    assert result["imgs"] == 0, "the refusal's markup was parsed into the notice"
    assert "synthetic refusal" not in result["cardText"]


def _assert_the_notice_blocks(result: dict[str, Any]) -> None:
    """Round 1 (review): blocking for the keyboard, not only the pointer."""
    assert result["focusInside"] is True, "focus did not move into the notice"
    assert result["appInert"] == [True, True], "the app behind the notice is not inert"
    assert result["noticeInert"] is False
    assert result["palette_open"] is False, "the palette opened over the notice"


def test_a_missing_token_shows_the_open_the_printed_url_notice(static_origin: str) -> None:
    result = _load_against(static_origin, fragment="", status=403, code="invalid_token")

    assert result["count"] == 1, "the notice must be shown exactly once per page"
    assert result["role"] == "alert"
    assert result["visible"] is True
    assert result["text"] == _TOKEN_MISSING
    # The error still reaches the caller: nothing else changes.
    assert result["calls"] == ["invalid_token", "invalid_token"]
    _assert_the_notice_blocks(result)
    _assert_the_notice_is_safe(result)


def test_a_refused_token_shows_the_restart_notice_and_never_echoes_it(
    static_origin: str,
) -> None:
    result = _load_against(
        static_origin, fragment=f"#t={_WRONG_TOKEN}", status=403, code="invalid_token"
    )

    assert result["count"] == 1
    assert result["role"] == "alert"
    assert result["text"] == _TOKEN_REFUSED
    assert _WRONG_TOKEN not in result["html"], "the notice echoed the token"
    # Round 1 (security): the fragment is stripped from the address bar too.
    assert result["hash"] == ""
    assert _WRONG_TOKEN not in result["href"]
    assert result["calls"] == ["invalid_token", "invalid_token"]
    _assert_the_notice_blocks(result)
    _assert_the_notice_is_safe(result)


def test_a_working_api_shows_no_token_notice(static_origin: str) -> None:
    result = _load_against(static_origin, fragment="", status=200, code="")

    assert result["count"] == 0
    assert result["calls"] == [None, None]
    assert result["appInert"] == [False, False]


def test_a_403_for_another_reason_shows_no_token_notice(static_origin: str) -> None:
    """A ``read_only`` refusal is a 403 too; only ``invalid_token`` is a token problem."""
    result = _load_against(static_origin, fragment="", status=403, code="read_only")

    assert result["count"] == 0
    assert result["calls"] == ["read_only", "read_only"]


def test_invalid_token_on_a_status_other_than_403_shows_no_token_notice(
    static_origin: str,
) -> None:
    """Round 1: pins the ``status === 403`` half of the condition. The server's
    token guard answers 403 (``UiForbidden``); the same code on a 401 is not it."""
    result = _load_against(static_origin, fragment="", status=401, code="invalid_token")

    assert result["count"] == 0
    assert result["calls"] == ["invalid_token", "invalid_token"]


def test_an_upload_refused_for_its_token_shows_the_notice(static_origin: str) -> None:
    """Round 1 (security): upload.js reads its response through ``readResponse``
    too, so a refused upload raises the notice and still rejects."""
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )

    def route_api(route: Any) -> None:
        path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
        if path.split("?")[0] == "/api/ingest/uploads" and route.request.method == "POST":
            envelope = {"error": {"code": "invalid_token", "message": _HOSTILE_MESSAGE}}
            route.fulfill(status=403, body=json.dumps(envelope),
                          content_type="application/json")
            return
        body = _STUBS.get(path.split("?")[0])
        route.fulfill(status=200 if body else 404,
                      body=json.dumps(body) if body else "{}",
                      content_type="application/json")

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page()
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html")
            pg.wait_for_load_state("networkidle")
            before = pg.evaluate("() => document.querySelectorAll('#token-notice').length")
            result: dict[str, Any] = pg.evaluate(
                """async () => {
                    const mod = await import("/static/js/upload.js");
                    let code = null;
                    try { await mod.uploadFile(new File(["x"], "a.txt")); }
                    catch (error) { code = error.code || "?"; }
                    return {
                        code,
                        count: document.querySelectorAll("#token-notice").length,
                    };
                }"""
            )
        finally:
            browser.close()

    assert before == 0
    assert result["code"] == "invalid_token"
    assert result["count"] == 1


# ---------------------------------------------------------------------------
# PR #148 round 2: an unsaved edit survives the notice; open modals close
# ---------------------------------------------------------------------------

_APP_NOTE: dict[str, Any] = {
    "id": "n-edit", "title": "Synthetic Note", "tier": "vault",
    "content_type": "note", "draft": False, "tags": [],
    "source_kind": "vault", "vault_path": "synthetic.md",
    "ingested_at": None, "editable": True, "movable": True,
    "body": "synthetic body\n", "body_hash": "sha256:x",
    "html": "<p>synthetic body</p>",
}
_APP_STUBS: dict[str, Any] = {
    **_STUBS,
    "/api/tree": {"count": 1, "name": "", "path": "", "empty_hint": "none",
                  "children": [],
                  "notes": [{"id": "n-edit", "title": "Synthetic Note",
                             "path": "synthetic.md", "draft": False,
                             "tier": "vault", "date": "2026-01-06"}]},
    "/api/notes/n-edit": _APP_NOTE,
}
_UNSAVED_SENTENCE = (
    "Your edit to this note is not saved. Copy it out of the editor before you "
    "reopen brain ui with the right link; the editor stays selectable for that."
)


@pytest.fixture
def app_page(static_origin: str) -> Iterator[tuple[Any, dict[str, bool]]]:
    """A booted app whose API answers normally until ``refuse["on"]`` is set,
    then answers every call with 403 ``invalid_token`` (a restarted server)."""
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )
    refuse = {"on": False}

    def route_api(route: Any) -> None:
        if refuse["on"]:
            envelope = {"error": {"code": "invalid_token", "message": "refused"}}
            route.fulfill(status=403, body=json.dumps(envelope),
                          content_type="application/json")
            return
        path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
        body = _APP_STUBS.get(path.split("?")[0])
        route.fulfill(status=200 if body else 404,
                      body=json.dumps(body) if body else "{}",
                      content_type="application/json")

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            pg = browser.new_page()
            pg.route("**/api/**", route_api)
            pg.goto(f"{static_origin}/static/index.html")
            pg.wait_for_selector('[role="treeitem"]', timeout=8000)
            yield pg, refuse
        finally:
            browser.close()


def _open_the_editor(page: Any) -> Any:
    page.locator('[role="treeitem"]', has_text="Synthetic Note").first.click()
    page.wait_for_selector(".note-bar")
    page.locator("button", has_text="Edit").first.click()
    page.wait_for_selector("textarea.editor")
    return page.locator("textarea.editor")


def _refuse_and_call(page: Any, refuse: dict[str, bool]) -> None:
    """The server restarts with a new token; the next API call is refused."""
    refuse["on"] = True
    page.evaluate(
        """async () => {
            const mod = await import("/static/js/api.js");
            try { await mod.api("/api/health"); } catch (error) { /* expected */ }
        }"""
    )
    page.wait_for_selector("#token-notice")


def test_an_unsaved_edit_stays_reachable_under_the_notice(
    app_page: tuple[Any, dict[str, bool]],
) -> None:
    """Round 2 (security finding 2): an inert app stranded an unsaved edit when
    the token stopped being valid mid-edit (a `--lan` or new `--token` restart).
    The editor stays out of the inert set, so its text can be selected and
    copied, and the notice says why."""
    page, refuse = app_page
    editor = _open_the_editor(page)
    editor.click()
    page.keyboard.press("End")
    page.keyboard.type(" plus an unsaved line")

    _refuse_and_call(page, refuse)

    state = page.evaluate(
        """() => {
            const editor = document.querySelector("textarea.editor");
            const notice = document.querySelector("#token-notice");
            return {
                inertAncestor: editor.closest("[inert]") !== null,
                sentence: notice.querySelector(".token-notice-unsaved")?.textContent ?? null,
                appInert: document.querySelector("header.topbar").inert,
            };
        }"""
    )
    assert state["inertAncestor"] is False, "the unsaved editor (or an ancestor) is inert"
    assert state["sentence"] == _UNSAVED_SENTENCE
    assert state["appInert"] is True, "the rest of the app must still be blocked"

    # Reachable by the pointer through the notice's wash, then select-all.
    page.click("textarea.editor")
    page.keyboard.press("ControlOrMeta+a")
    selected = page.evaluate(
        """() => {
            const editor = document.querySelector("textarea.editor");
            return {
                focused: document.activeElement === editor,
                range: [editor.selectionStart, editor.selectionEnd, editor.value.length],
                selection: window.getSelection().toString(),
                value: editor.value,
            };
        }"""
    )
    assert selected["focused"] is True, "the editor cannot take focus"
    start, end, length = selected["range"]
    assert (start, end) == (0, length), selected
    assert selected["selection"] == selected["value"], selected
    assert selected["value"].endswith("plus an unsaved line")


def test_with_no_unsaved_edit_the_editor_is_blocked_too(
    app_page: tuple[Any, dict[str, bool]],
) -> None:
    page, refuse = app_page
    _open_the_editor(page)

    _refuse_and_call(page, refuse)

    state = page.evaluate(
        """() => ({
            inertAncestor: document.querySelector("textarea.editor").closest("[inert]") !== null,
            sentence: document.querySelector("#token-notice .token-notice-unsaved"),
        })"""
    )
    assert state["inertAncestor"] is True
    assert state["sentence"] is None


def test_the_notice_closes_an_open_modal_and_takes_focus(
    app_page: tuple[Any, dict[str, bool]],
) -> None:
    """Round 2 (review, security finding 1): a modal open when the notice
    appears would sit above it in the top layer and make the notice inert."""
    page, refuse = app_page
    page.keyboard.press("Control+p")
    page.wait_for_selector("dialog#palette[open]")

    _refuse_and_call(page, refuse)

    state = page.evaluate(
        """() => {
            const notice = document.querySelector("#token-notice");
            return {
                open: document.querySelectorAll("dialog[open]").length,
                visible: notice.getBoundingClientRect().width > 0,
                focusInside: notice.contains(document.activeElement),
            };
        }"""
    )
    assert state == {"open": 0, "visible": True, "focusInside": True}, state
