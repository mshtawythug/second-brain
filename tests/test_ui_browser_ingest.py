"""The Ingest tab's paste mode, EXECUTED in a real browser (RM-11, Ingest spec §9.4).

Hermetic, like ``tests/test_ui_browser_search_fallback.py``: a plain static server
for the real ``static/`` tree, and every ``/api/**`` call answered here by
``page.route``. The job routes are a small scripted state machine (:class:`FakeJobs`)
whose payloads carry exactly the keys ``routes_jobs.snapshot_payload`` and
``ingest_service._result_payload`` emit, so the panel is driven by the RM-10 wire
shape without a server, a database or Ollama. The spec's one real-worker cancel
test is the manual end-to-end pass recorded in the plan, not this module.

A job advances ONE frame per poll, and the client polls once a second, so a
three-frame job settles in about three seconds. Assertions wait on the DOM, never
on a sleep; the few that prove an ABSENCE (no further poll, no re-announcement)
wait a bounded few poll intervals and say so.

**The scenario is chosen by a marker in the BODY** (``scenario:<name>``), never by
the title, so a test can type any title, including one it then proves the panel
never shows.

The harness (the fake, the fixtures, the recorders) is ``tests/ui_ingest_harness.py``;
the races, resumption and announcement tests are
``tests/test_ui_browser_ingest_lifecycle.py``.

No PII: nonsense titles and synthetic ids.
"""
from __future__ import annotations

import json
from typing import Any

import pytest

from tests.ui_ingest_harness import (
    DOC_ID,
    ENABLED_CONFIG,
    SETTLE_MS,
    STAMP,
    Harness,
    _browser_fixture,  # noqa: F401 — registers `browser`, which `harness` uses
    _harness_fixture,  # noqa: F401 — registers `harness`
    _json,
    _static_origin_fixture,  # noqa: F401 — registers `static_origin`
)

pytestmark = pytest.mark.browser


# ------------------------------------------------------------------ the flows --


def test_a_paste_shows_progress_then_added_and_opens_the_note(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()
    page.fill("#ingest-tags", "alpha, Beta Two")
    harness.paste("added")

    progress = harness.row().locator("progress")
    progress.wait_for(timeout=SETTLE_MS)
    page.wait_for_function(
        "() => { const p = document.querySelector('#ingest-jobs progress');"
        " return p && p.max === 2 && p.value === 1; }", timeout=SETTLE_MS)
    row = harness.settled()

    assert row.locator(".job-outcome").inner_text() == "Added"
    assert "Quarkle digest" in row.inner_text()
    assert "_ingested/manual/2026-03-01-quarkle-digest.md" in row.inner_text()
    link = row.locator("button.job-open")
    assert link.get_attribute("href") is None
    assert harness.jobs.pastes == [{
        "title": "Synthetic paste", "body": "scenario:added quarkle zibbit flonk",
        "tags": ["alpha", "Beta Two"],
        "content_type": "note", "sensitivity": "normal", "enrich": True,
    }]

    link.click()
    page.wait_for_selector("#tab-notes:not([hidden])")
    assert page.locator("#tab-ingest").is_hidden()
    page.wait_for_function(
        "() => document.querySelector('.note-title')"
        " && document.querySelector('.note-title').textContent === 'Quarkle digest'",
        timeout=SETTLE_MS)
    assert "id=" + DOC_ID in page.url


def test_a_repeat_paste_says_already_in_your_brain(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("again")
    row = harness.settled()

    assert row.locator(".job-outcome").inner_text() == "Already in your brain"
    assert row.locator("button.job-open").get_attribute("href") is None


def test_mirror_repaired_and_empty_outcomes(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("repaired")
    harness.settled()
    harness.paste("empty")
    empty = harness.settled(0)
    repaired = harness.settled(1)

    assert repaired.locator(".job-outcome").inner_text() == (
        "Already in your brain. Its vault file was missing and has been rewritten.")
    assert empty.locator(".job-outcome").inner_text() == (
        "Nothing to index: no text could be extracted.")
    assert empty.locator("button.job-open, .job-withheld").count() == 0
    assert "Saved" not in empty.inner_text()


def test_the_notices_render_and_server_strings_stay_text(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("notices")
    row = harness.settled()
    text = row.inner_text()

    assert "<b>Bold</b> title" in text
    assert "<b>API key</b>" in text and "sk-…<i>x</i>" in text
    assert "line 3" in text
    assert "Stored with the matches redacted." in text
    assert "findable by full-text search only" in text
    assert "brain enrich --backfill" in text
    assert "brain graphrag build --backfill" in text
    assert row.locator("b, i").count() == 0


#: Distinctive, so its absence cannot be satisfied by a coincidence of wording.
TYPED_TITLE = "Zorblax Quillfeather"


def test_a_withheld_result_has_no_link_and_never_the_typed_title(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()
    harness.paste("withheld", title=TYPED_TITLE)
    row = harness.settled()

    assert harness.jobs.pastes[0]["title"] == TYPED_TITLE  # control: it was typed and sent
    assert "title is withheld" in row.inner_text()
    assert "confidential" not in row.locator(".job-withheld").inner_text().lower()
    assert row.locator("a, [data-action=open]").count() == 0
    assert row.locator(".job-title").count() == 0
    assert TYPED_TITLE not in page.locator("#ingest-jobs").inner_text()
    assert all(TYPED_TITLE not in text for text in harness.announced(raw=True))
    assert TYPED_TITLE not in page.evaluate(
        "() => JSON.stringify(Object.assign({}, sessionStorage))")


def test_cancel_a_running_job(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()
    harness.paste("hold")
    page.wait_for_selector("#ingest-jobs .job-phase:text('Embedding 1 of 4 chunks')",
                           timeout=SETTLE_MS)
    row = harness.row()
    cancel = row.locator("button.job-cancel")
    assert cancel.get_attribute("aria-describedby")
    assert row.locator(".job-hint").inner_text() == (
        "Ingesting: search may be slower until this finishes.")

    cancel.focus()
    page.keyboard.press("Enter")
    row = harness.settled()

    assert row.locator(".job-outcome").inner_text() == "Cancelled. Nothing was written."
    assert harness.jobs.cancels == [(next(iter(harness.jobs.jobs)), {})]
    assert row.locator("button.job-cancel").count() == 0
    assert row.locator(".job-hint").count() == 0
    # The button that held focus is gone; focus went to its row, not to <body>.
    assert page.evaluate(
        "() => document.activeElement.matches('#ingest-jobs > li.job')") is True


def test_a_failed_cancel_request_says_so_and_offers_cancel_again(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()
    harness.paste("hold")
    cancel = harness.row().locator("button.job-cancel")
    cancel.wait_for(timeout=SETTLE_MS)
    page.route("**/api/jobs/*/cancel", lambda route: _json(route, 500, {"error": {
        "code": "internal", "message": "the cancel could not be sent"}}))

    cancel.click()

    page.wait_for_selector("#toast:text('the cancel could not be sent')")
    assert page.locator("#toast").get_attribute("data-kind") == "error"
    assert cancel.get_attribute("aria-disabled") is None


def test_a_refused_cancel_shows_the_servers_reason(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("race")
    cancel = harness.row().locator("button.job-cancel")
    cancel.wait_for(timeout=SETTLE_MS)

    cancel.click()
    note = harness.row().locator(".job-note", has_text="writing has started")
    note.wait_for(timeout=SETTLE_MS)

    assert note.inner_text() == "writing has started; the job will finish"
    assert harness.row().locator("button.job-cancel").count() == 0


def test_a_cancel_too_late_is_reported(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("too-late")
    row = harness.settled()

    assert row.locator(".job-outcome").inner_text() == "Added"
    assert "finished before it could stop" in row.inner_text()


def test_a_failed_job_shows_the_fixed_message(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("fails")
    row = harness.settled()

    assert row.locator(".job-outcome").inner_text() == "Failed"
    assert ("The embedding model did not answer. Nothing was written; retry."
            in row.inner_text())


def test_a_job_the_server_lost_says_the_outcome_is_unknown(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("hold")
    harness.row().locator("button.job-cancel").wait_for(timeout=SETTLE_MS)
    harness.jobs.gone.update(harness.jobs.jobs)  # the server restarted
    harness.page.reload()
    harness.page.wait_for_selector("#tab-notes")
    harness.open_tab()

    row = harness.settled()
    assert "outcome is unknown" in row.inner_text()
    assert "Re-submitting is safe" in row.inner_text()
    remembered = harness.page.evaluate("() => sessionStorage.getItem('brain-ui-jobs')")
    assert remembered in (None, "[]")


@pytest.mark.parametrize(("reason", "sentence"), [
    ("read_only", "This server is read-only."),
    ("requires_loopback", "only when brain ui is bound to this machine"),
    ("jobs_unavailable", "job runner is not available"),
])
def test_a_server_that_cannot_ingest_renders_the_tab_disabled(
    harness: Harness, reason: str, sentence: str
) -> None:
    harness.jobs.config = {**ENABLED_CONFIG, "enabled": False, "reason": reason}
    harness.page.click('.tab[data-tab="ingest"]')
    notice = harness.page.locator("#ingest-unavailable")
    notice.wait_for(timeout=SETTLE_MS)

    assert sentence in notice.inner_text()
    # The fieldset disables every control inside it; check the ones a user uses.
    for control in ("#ingest-title", "#ingest-body", "#ingest-submit"):
        assert harness.page.locator(control).is_disabled(), control


def test_a_config_that_will_not_load_leaves_the_form_disabled(harness: Harness) -> None:
    page = harness.page
    page.route("**/api/ingest/config", lambda route: _json(route, 500, {"error": {
        "code": "internal", "message": "boom"}}))
    page.click('.tab[data-tab="ingest"]')
    notice = page.locator("#ingest-unavailable")
    notice.wait_for(timeout=SETTLE_MS)

    assert notice.inner_text() == "Could not load the ingest settings. Reload the page to retry."
    for control in ("#ingest-title", "#ingest-body", "#ingest-submit"):
        assert page.locator(control).is_disabled(), control


def test_an_oversize_body_is_refused_before_any_request(harness: Harness) -> None:
    harness.jobs.config = {**ENABLED_CONFIG,
                           "limits": {"paste_body_bytes": 10, "max_queued_jobs": 4}}
    harness.open_tab()
    harness.paste("added", body="ééééééé")  # 7 characters, 14 UTF-8 bytes

    error = harness.page.locator("#ingest-error")
    error.wait_for()
    assert "14 bytes" in error.inner_text() and "10 bytes" in error.inner_text()
    assert harness.jobs.pastes == []


def test_a_server_refusal_keeps_the_form(harness: Harness) -> None:
    harness.open_tab()
    harness.page.route("**/api/ingest/paste", lambda route: _json(route, 429, {"error": {
        "code": "queue_full", "message": "at most 4 jobs may wait; retry when one finishes"}}))
    harness.paste("added")

    harness.page.locator("#ingest-error").wait_for()
    assert "at most 4 jobs may wait" in harness.page.locator("#ingest-error").inner_text()
    assert harness.page.input_value("#ingest-body") == "scenario:added quarkle zibbit flonk"


def test_the_whole_paste_works_from_the_keyboard(harness: Harness) -> None:
    page = harness.page
    page.focus('.tab[data-tab="ingest"]')
    page.keyboard.press("Enter")
    page.wait_for_selector("#ingest-fieldset:not([disabled])")

    order: list[str] = []
    for _ in range(12):
        page.keyboard.press("Tab")
        focused = page.evaluate("() => document.activeElement.id")
        if focused and focused.startswith("ingest-"):
            order.append(focused)
        if focused == "ingest-submit":
            break
    # RM-13 put the Paste / File switch first (one stop: a radio group) and moved
    # the type, which only a paste has, into the paste fields.
    # M5: the type is chosen through its picker, whose trigger is the tab stop.
    assert order == ["ingest-mode-paste", "ingest-title", "ingest-body",
                     "ingest-content-type-picker",
                     "ingest-tags", "ingest-sensitivity-normal", "ingest-no-enrich",
                     "ingest-submit"]

    page.focus("#ingest-title")
    page.keyboard.type("Keyboard paste")
    page.keyboard.press("Tab")
    page.keyboard.type("scenario:added quarkle zibbit flonk")
    page.focus("#ingest-submit")
    page.keyboard.press("Enter")
    harness.settled()
    assert harness.jobs.pastes and harness.jobs.pastes[0]["title"] == "Keyboard paste"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_panel_renders_in_both_themes(harness: Harness, theme: str) -> None:
    page = harness.page
    page.evaluate(f"() => document.documentElement.setAttribute('data-theme', '{theme}')")
    harness.open_tab()
    harness.paste("added")
    row = harness.settled()

    ink, ground = page.evaluate(
        "() => { const s = getComputedStyle(document.querySelector('#tab-ingest'));"
        " return [s.color, s.backgroundColor]; }")
    assert ink != ground
    assert row.locator(".job-outcome").is_visible()


def test_poll_delay_backs_off(harness: Harness) -> None:
    got = harness.page.evaluate(
        "async () => { const m = await import('/static/js/jobs.js');"
        " return {fast: m.POLL_FAST_MS, slow: m.POLL_SLOW_MS, after: m.SLOW_AFTER_MS,"
        " delays: [m.pollDelay(0, false), m.pollDelay(m.SLOW_AFTER_MS + 1, false),"
        " m.pollDelay(m.SLOW_AFTER_MS, false), m.pollDelay(0, true)]}; }")

    assert got["fast"] < got["slow"]
    assert got["delays"] == [got["fast"], got["slow"], got["fast"], got["slow"]]


def test_opening_the_tab_twice_loads_the_config_once(harness: Harness) -> None:
    harness.open_tab()
    harness.page.click('.tab[data-tab="notes"]')
    harness.page.click('.tab[data-tab="ingest"]')

    assert harness.requests.count("GET /api/ingest/config") == 1


def test_polling_stops_at_a_terminal_state(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("added")
    harness.settled()
    polls = [r for r in harness.requests if r.startswith("GET /api/jobs/")]

    # An ABSENCE, so it needs a bounded wait: three poll intervals at the fast rate.
    harness.page.wait_for_timeout(3000)

    assert [r for r in harness.requests if r.startswith("GET /api/jobs/")] == polls


def test_the_live_region_announces_the_outcome(harness: Harness) -> None:
    harness.open_tab()
    harness.paste("added")
    harness.settled()

    harness.page.wait_for_function(
        "() => document.getElementById('ingest-announce').textContent"
        " === 'Paste job: Added'", timeout=SETTLE_MS)
    region = harness.page.locator("#ingest-announce")
    assert region.get_attribute("aria-live") == "polite"
    # The job list itself is not live: progress would re-announce on every poll.
    assert harness.page.locator("#ingest-jobs").get_attribute("aria-live") is None


# ---------------------------------------- UI-03: the Recent jobs list ------

#: A hostile title from the server: it must reach the page as text.
_HOSTILE_TITLE = '<img src=x onerror="alert(1)"> Quarkle <b>digest</b>'
_FINISHED = "2026-03-01T10:00:09+00:00"


def _entry(kind: str = "ingest.paste", state: str = "succeeded", **named: Any) -> dict[str, Any]:
    """One ``GET /api/jobs`` entry, with the listed keys ``routes_jobs._listed`` emits."""
    return {
        "id": None if kind == "ask" else "e" * 32, "kind": kind, "state": state,
        "cancellable": False, "cancel_requested": False, "created_at": STAMP,
        "started_at": STAMP, "finished_at": _FINISHED, "error": None,
        "title": None, "document_id": None, "title_withheld": False, **named,
    }


def _history(harness: Harness) -> Any:
    return harness.page.locator("#ingest-history > li")


def test_recent_jobs_lists_the_servers_history_as_text(harness: Harness) -> None:
    page = harness.page
    harness.jobs.listed = [
        _entry(title="Quarkle digest", document_id=DOC_ID),
        # A withheld entry that still carries an id: the client honours the flag
        # itself rather than relying on the server's lens having nulled the id.
        _entry(title_withheld=True, document_id=DOC_ID),
        _entry(kind="ask"),
        _entry(kind="ingest.file", title=_HOSTILE_TITLE, document_id=DOC_ID),
        _entry(state="failed", error={"code": "embedder_busy", "message": "busy"}),
    ]
    harness.open_tab()
    page.wait_for_function("() => document.querySelectorAll('#ingest-history > li').length === 5",
                           timeout=SETTLE_MS)
    rows = _history(harness)
    added, withheld, ask, hostile, failed = (rows.nth(i) for i in range(5))

    assert page.locator("#ingest-history-empty").is_hidden()
    assert added.locator(".history-kind").inner_text() == "Paste"
    assert added.locator(".history-state").text_content() == "succeeded"
    assert added.locator(".history-title").inner_text() == "Quarkle digest"
    assert added.locator("time").get_attribute("datetime") == _FINISHED
    assert added.locator("button.history-open").get_attribute("href") is None
    assert withheld.locator(".history-title").inner_text() == "title withheld"
    assert withheld.locator("a, [data-action=open]").count() == 0
    assert ask.locator(".history-kind").inner_text() == "Agent question"
    assert ask.locator("a, [data-action=open]").count() == 0
    assert ask.locator(".history-title").count() == 0
    assert hostile.locator(".history-title").inner_text() == _HOSTILE_TITLE
    assert hostile.locator("img, b").count() == 0
    assert failed.locator(".history-state").text_content() == "failed"
    assert failed.locator("a, [data-action=open]").count() == 0

    added.locator("button.history-open").click()
    page.wait_for_selector("#tab-notes:not([hidden])")
    page.wait_for_function(
        "() => document.querySelector('.note-title')?.textContent === 'Quarkle digest'",
        timeout=SETTLE_MS)


def test_recent_jobs_shows_at_most_twenty_and_an_empty_state(harness: Harness) -> None:
    page = harness.page
    harness.jobs.listed = [_entry(title=f"Zibbit {n}", document_id=DOC_ID) for n in range(25)]
    harness.open_tab()
    page.wait_for_function("() => document.querySelectorAll('#ingest-history > li').length",
                           timeout=SETTLE_MS)

    assert _history(harness).count() == 20
    assert _history(harness).first.locator(".history-title").inner_text() == "Zibbit 0"

    harness.jobs.listed = []
    page.click('.tab[data-tab="notes"]')
    page.click('.tab[data-tab="ingest"]')
    page.wait_for_selector("#ingest-history-empty:not([hidden])", timeout=SETTLE_MS)
    assert _history(harness).count() == 0
    assert page.locator("#ingest-history").get_attribute("aria-live") is None


def test_recent_jobs_refreshes_on_show_and_on_settle_without_polling(harness: Harness) -> None:
    page = harness.page

    def listings() -> int:
        return harness.requests.count("GET /api/jobs")

    harness.open_tab()
    harness.wait_until(lambda: listings() == 1, "the listing on show")
    assert page.locator("#ingest-history-empty").is_visible()

    harness.paste("added", title="Synthetic paste")
    harness.settled()
    harness.wait_until(lambda: listings() == 2, "the listing on settle")
    page.wait_for_function(
        "() => document.querySelector('#ingest-history .history-title')?.textContent"
        " === 'Quarkle digest'", timeout=SETTLE_MS)
    # An ABSENCE, bounded: no polling loop of its own (three fast poll intervals).
    page.wait_for_timeout(3000)
    assert listings() == 2

    page.click('.tab[data-tab="notes"]')
    page.click('.tab[data-tab="ingest"]')
    harness.wait_until(lambda: listings() == 3, "the listing on the next show")


def _reshow(harness: Harness) -> None:
    harness.page.click('.tab[data-tab="notes"]')
    harness.page.click('.tab[data-tab="ingest"]')


def test_recent_jobs_shows_the_submit_time_of_an_unfinished_job(harness: Harness) -> None:
    page = harness.page
    harness.jobs.listed = [_entry(state="running", finished_at=None)]
    harness.open_tab()
    page.wait_for_selector("#ingest-history > li", timeout=SETTLE_MS)
    stamp = _history(harness).first.locator("time")

    assert stamp.get_attribute("datetime") == STAMP
    assert stamp.inner_text().startswith("Submitted ")
    assert "Finished" not in _history(harness).first.inner_text()


def test_recent_jobs_keeps_focus_on_its_link_across_a_refresh(harness: Harness) -> None:
    """A refresh rebuilds the rows; keyboard focus stays on the same note's link.

    Deterministic: the tracked job runs until the test ends it, which it does only
    once the link holds focus, so the rebuild can never come first.
    """
    page = harness.page
    harness.jobs.listed = [_entry(title="Quarkle digest", document_id=DOC_ID)]
    harness.open_tab()
    page.wait_for_selector("#ingest-history button.history-open", timeout=SETTLE_MS)
    harness.paste("hold")
    harness.row().locator("button.job-cancel").wait_for(timeout=SETTLE_MS)
    page.focus("#ingest-history button.history-open")
    page.evaluate("() => { window.__oldLink = document.activeElement; }")
    listings = harness.requests.count("GET /api/jobs")
    harness.jobs.finish(next(iter(harness.jobs.jobs.values())))

    harness.settled()  # a tracked job settles: the list is read again and rebuilt
    harness.wait_until(lambda: harness.requests.count("GET /api/jobs") > listings,
                       "the listing on settle")
    page.wait_for_function("() => !window.__oldLink.isConnected", timeout=SETTLE_MS)

    focused = page.evaluate(
        "() => [document.activeElement.className, document.activeElement.dataset.id]")
    assert focused == ["history-open", None]


@pytest.mark.parametrize(("status", "code"), [(404, "not_found"), (503, "jobs_unavailable")])
def test_recent_jobs_says_when_it_cannot_load_and_recovers(
    harness: Harness, status: int, code: str
) -> None:
    page = harness.page
    harness.jobs.listed = [_entry(title="Quarkle digest", document_id=DOC_ID)]
    harness.open_tab()
    page.wait_for_selector("#ingest-history > li", timeout=SETTLE_MS)

    harness.jobs.list_error = (status, code, "synthetic refusal")
    _reshow(harness)
    page.wait_for_function(
        "() => document.getElementById('ingest-history-empty').textContent"
        " === 'The recent jobs could not be loaded.'", timeout=SETTLE_MS)
    assert _history(harness).count() == 0
    assert page.locator("#ingest-history-empty").is_visible()

    harness.jobs.list_error = None
    _reshow(harness)
    page.wait_for_selector("#ingest-history > li", timeout=SETTLE_MS)
    assert page.locator("#ingest-history-empty").is_hidden()
    assert _history(harness).first.locator(".history-title").inner_text() == "Quarkle digest"


def test_recent_jobs_coalesces_refreshes_while_one_is_in_flight(harness: Harness) -> None:
    """Two refreshes during a held request cost ONE more request, and the later answer wins.

    Requests are counted in the route handler, where each one is seen exactly once.
    An absence is checked behind a barrier: a ``fetch`` the page sends AFTER the
    clicks and awaits, so a listing the clicks had sent would already be counted.
    """
    page = harness.page
    sent: list[str] = []
    held: list[Any] = []

    def hold_first(route: Any) -> None:
        if route.request.method == "GET":
            sent.append(route.request.url)
        if not held:
            held.append(route)
            return
        route.fallback()

    def barrier() -> None:
        page.evaluate("() => fetch('/api/health').then((r) => r.status)")

    page.route("**/api/jobs", hold_first)
    harness.jobs.listed = [_entry(title="Later answer", document_id=DOC_ID)]
    harness.open_tab()
    harness.wait_until(lambda: held, "the first listing")
    _reshow(harness)
    _reshow(harness)
    barrier()  # an ABSENCE: nothing else is sent while one is in flight
    assert len(sent) == 1

    stale = [_entry(title="Earlier answer", document_id=DOC_ID)]
    held[0].fulfill(status=200, content_type="application/json",
                    body=json.dumps({"jobs": stale}))
    page.wait_for_function(
        "() => document.querySelector('#ingest-history .history-title')?.textContent"
        " === 'Later answer'", timeout=SETTLE_MS)
    barrier()  # an ABSENCE: no third request follows

    assert len(sent) == 2
    assert _history(harness).count() == 1


@pytest.mark.parametrize("target", [".job-open", ".history-open"])
def test_reclassified_receipt_rechecks_before_navigation(harness: Harness, target: str) -> None:
    page = harness.page
    harness.open_tab()
    harness.paste("added")
    harness.settled()
    page.locator(target).wait_for()
    job = next(iter(harness.jobs.jobs.values()))
    assert job.frame.result
    denied = {"title_withheld": True, "title": None, "document_id": None, "vault_path": None,
              "sensitivity": "confidential"}
    detail = {**harness.jobs.snapshot(job), "result": {**job.frame.result, **denied}}
    listing = {**harness.jobs.listed_entry(job), **denied}
    page.route("**/api/jobs/*", lambda route: route.fulfill(json=detail))
    page.route("**/api/jobs", lambda route: route.fulfill(json={"jobs": [listing]}))
    page.locator(target).click()
    page.wait_for_timeout(250)
    assert page.is_visible("#tab-ingest") and DOC_ID not in page.url
    for value in (DOC_ID, "Quarkle digest", "quarkle-digest.md"):
        assert value not in page.inner_html("#tab-ingest")


def test_no_stale_document_while_refreshing_receipt(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()
    harness.paste("added")
    harness.settled()
    page.wait_for_selector(".history-open")
    page.click('.tab[data-tab=notes]')
    assert "Quarkle digest" not in page.inner_html("#tab-ingest")
    assert DOC_ID not in page.inner_html("#tab-ingest")
    page.click('.tab[data-tab=ingest]')
    page.wait_for_selector(".job-open")
    assert "Quarkle digest" in page.inner_text("#ingest-jobs")


def test_late_missing_job_cannot_drop_live_row_after_tab_change(harness: Harness) -> None:
    page = harness.page
    harness.open_tab()
    held: list[Any] = []
    page.route("**/api/jobs/*?after=*", lambda route: held.append(route), times=1)
    harness.paste("added")
    harness.wait_until(lambda: held, "hold the first poll")
    _reshow(harness)
    _json(held[0], 404, {"error": {"code": "job_unknown", "message": "outcome is unknown"}})
    row = harness.settled()
    assert row.locator(".job-outcome").inner_text() == "Added"
    assert row.locator(".job-open").is_visible()


def test_rejected_paste_cannot_reflect_unknown_fields(harness: Harness) -> None:
    harness.open_tab()
    harness.page.route("**/api/ingest/paste", lambda r: _json(r, 400, {"error": {
        "code": "unknown_field", "message": "SYNTHETIC_KEY <img>" * 500}}))
    harness.paste("added")
    harness.page.locator("#ingest-error").wait_for()
    assert "SYNTHETIC_KEY" not in harness.page.content()
    assert "scenario:added" in harness.page.input_value("#ingest-body")
