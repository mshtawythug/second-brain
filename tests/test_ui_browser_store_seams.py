"""PR-N's store seams for wave 2 (plan N8, spec §3), in the real page.

* The corpus revision: one counter that moves on every write the app makes — a
  save (through ``bumpNoteRevision``), a note created, moved or deleted, and an
  ingest job settling. Each call site is driven through the real UI or module.
* The UI request channel: a frozen name set; an unknown name throws; no handler
  answers ``false``; a registered handler runs and answers ``true``.
* ``syncUrl({replace: true})``: written now, in place, no new history entry.
* The ``folder`` URL parameter: read from the URL, written back, cleared by the
  logo's home link.

Stubbed API only (``tests/ui_layout_support.py``); synthetic data.
"""
from __future__ import annotations

from typing import Any

import pytest

from tests.ui_graph_harness import ROOT_ID, ROOT_TITLE
from tests.ui_layout_support import (
    Knobs,
    _browser_fixture,  # noqa: F401 — registers `browser`
    _origin_fixture,  # noqa: F401 — registers `origin`
    boot,
    open_root,
)

pytestmark = pytest.mark.browser

WIDTH = 1600

_STORE = "await import('/static/js/store.js')"

#: The corpus revision now.
_REV_JS = f"async () => ({_STORE}).corpusRevision()"


def _rev(page: Any) -> int:
    return int(page.evaluate(_REV_JS))


def _wait_rev_above(page: Any, before: int) -> None:
    """Wait until the corpus revision passed ``before``.

    The predicate must be SYNCHRONOUS: an async one returns a Promise, which is
    truthy, so ``wait_for_function`` would pass at once whatever the counter
    says. The module is fetched first and held on ``window``.
    """
    page.evaluate(f"async () => {{ window.__seamStore = {_STORE}; }}")
    page.wait_for_function(
        "(b) => window.__seamStore.corpusRevision() > b", arg=before, timeout=5000,
    )


# ------------------------------------------------------- corpus revision --


def test_a_note_revision_bump_moves_the_corpus_revision(browser: Any, origin: str) -> None:
    page = boot(browser, origin, WIDTH)
    try:
        got = page.evaluate(f"""async () => {{
          const s = {_STORE};
          const before = s.corpusRevision();
          s.bumpNoteRevision('synthetic-id');
          const afterSave = s.corpusRevision();
          s.bumpCorpusRevision();
          return [before, afterSave, s.corpusRevision()];
        }}""")
        assert got[1] == got[0] + 1, got
        assert got[2] == got[1] + 1, got
    finally:
        page.context.close()


def test_saving_a_note_moves_the_corpus_revision(browser: Any, origin: str) -> None:
    knobs = Knobs(routes={f"PUT /api/notes/{ROOT_ID}": {"body_hash": "sha256:y",
                                                        "html": "<p>saved</p>"}})
    page = boot(browser, origin, WIDTH, knobs=knobs)
    try:
        open_root(page)
        before = _rev(page)
        page.evaluate(f"""async () => {{
          const s = {_STORE};
          s.state.editing = true; s.state.draftBody = 'saved';
          await (await import('/static/js/inspector.js')).saveNote();
        }}""")
        _wait_rev_above(page, before)
    finally:
        page.context.close()


def test_creating_a_note_moves_the_corpus_revision(browser: Any, origin: str) -> None:
    knobs = Knobs(routes={"POST /api/notes": {"id": ROOT_ID}})
    page = boot(browser, origin, WIDTH, knobs=knobs)
    try:
        before = _rev(page)
        page.click("#new-note")
        page.fill("#new-title", "Synthetic created note")
        page.click("#new-create")
        _wait_rev_above(page, before)
    finally:
        page.context.close()


def test_moving_a_note_moves_the_corpus_revision(browser: Any, origin: str) -> None:
    knobs = Knobs(routes={f"POST /api/notes/{ROOT_ID}/move": {"ok": True}})
    page = boot(browser, origin, WIDTH, knobs=knobs)
    try:
        open_root(page)
        before = _rev(page)
        # PR-R (U2-11): the Move dialog replaced prompt(); a new folder is named.
        page.click(".note-head button:has-text('Move')")
        page.wait_for_selector("dialog.move-dialog[open]")
        page.evaluate("""() => {
            const select = document.getElementById('move-folder');
            select.value = select.options[select.options.length - 1].value;
            select.dispatchEvent(new Event('change', { bubbles: true }));
        }""")
        page.fill("#move-new", "moved-synthetic")
        page.click("dialog.move-dialog button[type='submit']")
        _wait_rev_above(page, before)
    finally:
        page.context.close()


def test_deleting_a_note_moves_the_corpus_revision(browser: Any, origin: str) -> None:
    knobs = Knobs(routes={f"DELETE /api/notes/{ROOT_ID}": {"ok": True}})
    page = boot(browser, origin, WIDTH, knobs=knobs)
    try:
        open_root(page)
        before = _rev(page)
        page.click(".note-head button:has-text('Delete')")
        page.fill("#confirm-input", ROOT_TITLE)
        page.click("#confirm-ok")
        _wait_rev_above(page, before)
    finally:
        page.context.close()


def test_a_settled_ingest_job_moves_the_corpus_revision(browser: Any, origin: str) -> None:
    knobs = Knobs(routes={"GET /api/jobs/job-synthetic": {
        "id": "job-synthetic", "state": "succeeded", "events": []}})
    page = boot(browser, origin, WIDTH, knobs=knobs)
    try:
        before = _rev(page)
        page.evaluate("""async () => {
          const j = await import('/static/js/jobs.js');
          await new Promise((resolve) => j.pollJob('job-synthetic', {
            onUpdate: resolve, onGone: resolve, onUnreachable: resolve, immediate: true,
          }));
        }""")
        _wait_rev_above(page, before)
    finally:
        page.context.close()


# ------------------------------------------------------ UI request channel --


def test_the_ui_request_channel_is_a_closed_name_set(browser: Any, origin: str) -> None:
    page = boot(browser, origin, WIDTH)
    try:
        got = page.evaluate(f"""async () => {{
          const s = {_STORE};
          const out = {{frozen: Object.isFrozen(s.UI_REQUESTS), names: [...s.UI_REQUESTS]}};
          for (const [label, fn] of [
            ['request', () => s.requestUi('no-such-ui')],
            ['register', () => s.onUiRequest('no-such-ui', () => {{}})],
          ]) {{
            try {{ fn(); out[label] = 'no throw'; }} catch (e) {{ out[label] = e.message; }}
          }}
          // A second, handler-free instance of the module (a distinct URL is a
          // distinct module): nobody answers there, so the request says so.
          const bare = await import('/static/js/store.js?no-handlers');
          out.unanswered = bare.requestUi('tag-picker');
          // PR-P's filters.js answers "tag-picker" from boot (U2-14 "All tags…").
          out.at_boot = s.requestUi('tag-picker');
          let ran = 0;
          s.onUiRequest('tag-picker', () => {{ ran += 1; }});
          out.answered = s.requestUi('tag-picker');
          out.ran = ran;
          return out;
        }}""")
        assert got["frozen"] and got["names"] == ["tag-picker"], got
        assert "unknown UI request" in got["request"], got
        assert "unknown UI request" in got["register"], got
        assert got["unanswered"] is False, got
        assert got["at_boot"] is True, got
        assert got["answered"] is True and got["ran"] == 1, got
    finally:
        page.context.close()


# ------------------------------------------------------------- syncUrl ---


def test_sync_url_replace_writes_now_without_a_history_entry(
    browser: Any, origin: str,
) -> None:
    page = boot(browser, origin, WIDTH)
    try:
        got = page.evaluate(f"""async () => {{
          const s = {_STORE};
          const before = history.length;
          s.state.q = 'synthetic words';      /* a keystroke change: debounced */
          s.state.selectedId = 'synthetic-id';  /* a navigation: would push */
          s.syncUrl({{replace: true}});
          return {{search: location.search, grew: history.length - before}};
        }}""")
        assert "id=synthetic-id" in got["search"] and "q=synthetic" in got["search"], got
        assert got["grew"] == 0, got
    finally:
        page.context.close()


# ------------------------------------------------------------ folder param --


def test_the_folder_param_round_trips_and_home_clears_it(browser: Any, origin: str) -> None:
    page = boot(browser, origin, WIDTH, query="?folder=projects")
    try:
        assert page.evaluate(f"async () => ({_STORE}).state.folder") == "projects"
        page.evaluate(f"""async () => {{
          const s = {_STORE};
          s.state.folder = 'topics'; s.syncUrl({{replace: true}});
        }}""")
        assert "folder=topics" in page.evaluate("() => location.search")
        page.click(".brand")
        page.wait_for_function("() => !location.search.includes('folder')", timeout=5000)
        assert page.evaluate(f"async () => ({_STORE}).state.folder") == ""
    finally:
        page.context.close()
