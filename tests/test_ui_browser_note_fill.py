"""U2-34: the note body fills the note column at every width (owner, 2026-12-24).

The owner: "I want the document view to fill the whole window no matter the screen
size." At each of the eight gate-1 widths the rendered width of every note-view block
(``.note-head``, ``.note-body``, ``.frontmatter``, ``.lede``, ``.withheld``,
``.thread-filter``) must equal ``#inspector``'s content width (``clientWidth`` minus
its computed horizontal padding) within 1 px, and nothing scrolls sideways.

Measured on the PR-N shell: the note column is ``#inspector``; the rail
(``#note-aside``) is a column at >=1280 px (shown by default) and a closed drawer
below, the tree a closed drawer below 1600 px, and below 781 px the note view of
the two-view stack is showing. The rail-hidden case at 1280/1440/1920/2560 checks
the blocks fill the wider column the hidden rail frees.

The real ``index.html``, ``css/`` and ``js/`` off disk, every API call stubbed.
Synthetic data only.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_boot import wait_for_boot
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

#: Spec §0.3 gate 1.
GATE_1_WIDTHS = (320, 375, 768, 1024, 1280, 1440, 1920, 2560)
HEIGHT = 900
TOLERANCE_PX = 1.0

#: Long enough to wrap at every width, so the body's width is the column's and not
#: its content's. A wide table and a long code line test that wide content scrolls
#: inside its own box instead of widening the column.
_PARAGRAPH = "<p>" + " ".join(["A synthetic sentence about a vendor review."] * 40) + "</p>"
_TABLE = (
    "<table><thead><tr>"
    + "".join(f"<th>Synthetic column {i}</th>" for i in range(12))
    + "</tr></thead><tbody><tr>"
    + "".join(f"<td>cell {i}</td>" for i in range(12))
    + "</tr></tbody></table>"
)
_CODE = "<pre><code>" + "synthetic_call(argument) + " * 60 + "</code></pre>"
#: An unbreakable token (design review @ 3b55ddd4): with `overflow-wrap: normal` a
#: long URL ran past the pane's edge and #inspector scrolled sideways at every width.
#: Letters and digits only: a line breaker may break after "-" or "/", which would
#: let a hyphenated fixture pass without the rule.
_LONG_TOKEN = "https://example.com/r?token=" + "0123456789abcdef" * 40
_URL_PARAGRAPH = f'<p>A synthetic link: <a href="{_LONG_TOKEN}">{_LONG_TOKEN}</a></p>'

#: A meeting grid with SHORT headers (code and design re-review @ b73c6624). The
#: nowrap headers are narrower than the cells' words, so only the cells' own
#: min-content width keeps the table wider than a phone column. Inheriting
#: `overflow-wrap: anywhere` from `.note-body` drops that to about one character:
#: the table squeezed to fit and split words mid-letter. Two words per cell, so a
#: whole-word wrap is at most two lines.
_GRID_HEADERS = ("Date", "Owner", "Status", "Room", "Notes", "Next")
_GRID = (
    "<table><thead><tr>"
    + "".join(f"<th>{h}</th>" for h in _GRID_HEADERS)
    + "</tr></thead><tbody>"
    + "".join(
        "<tr>" + "".join(f"<td>Wednesday Placeholder{r}{c}</td>"
                         for c in range(len(_GRID_HEADERS))) + "</tr>"
        for r in range(3)
    )
    + "</tbody></table>"
)

_THREAD = (
    '<details class="thread-message" open><summary>2026-01-04 09:30 — Synthetic Sender '
    "&lt;sender@example.com&gt;</summary>" + _PARAGRAPH + "</details>"
)

OWNER_EMAIL = "owner@example.com"


def _note(note_id: str, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": note_id, "title": "Synthetic Vendor Review", "tier": "vault",
        "content_type": "note", "draft": False, "tags": ["synthetic", "review"],
        "source_kind": "vault", "vault_path": "projects/synthetic/vendor-review.md",
        "ingested_at": None, "editable": True, "movable": True,
        "body": "# Synthetic\n", "body_hash": "sha256:x",
        "summary": "A synthetic precis standing in for documents.summary.",
        "html": _PARAGRAPH + _TABLE + _CODE + _URL_PARAGRAPH + _PARAGRAPH,
        "headings": [],
    }
    payload.update(extra)
    return payload


NOTES: dict[str, dict[str, Any]] = {
    "n-long": _note("n-long", title=f"Synthetic {_LONG_TOKEN}",
                    vault_path=f"projects/{_LONG_TOKEN}.md",
                    summary=f"A synthetic precis citing {_LONG_TOKEN}."),
    "n-withheld": _note("n-withheld", withheld=f"Synthetic: withheld, see {_LONG_TOKEN}.",
                        html="", summary=None),
    "n-thread": _note("n-thread", html=_THREAD, summary=None, source_kind="gmail"),
    "n-grid": _note("n-grid", html=_PARAGRAPH + _GRID, summary=None),
}

_STUBS: dict[str, Any] = {
    "/api/health": {"status": "ok", "read_only": False, "notices": [],
                    "user_email": OWNER_EMAIL},
    "/api/tree": {"count": 1, "name": "", "path": "", "empty_hint": "none",
                  "children": [],
                  "notes": [{"id": "n-long", "title": "Synthetic Vendor Review",
                             "path": "projects/synthetic/vendor-review.md",
                             "draft": False, "tier": "vault", "date": "2026-01-04"}]},
    "/api/facets": {"sources": [{"value": "vault", "count": 1}],
                    "content_types": [], "tags": []},
}


@pytest.fixture(scope="module", name="static_origin")
def _static_origin_fixture() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture(scope="module", name="browser")
def _browser_fixture() -> Iterator[Any]:
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason='Playwright not installed — `pip install -e ".[browser]"`',
    )
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


def _route_api(route: Any) -> None:
    path = "/" + route.request.url.split("127.0.0.1:")[-1].split("/", 1)[-1]
    path = path.split("?")[0]
    match = re.fullmatch(r"/api/notes/([^/]+)", path)
    body = NOTES.get(match.group(1)) if match else _STUBS.get(path)
    route.fulfill(status=200 if body is not None else 404,
                  body=json.dumps(body if body is not None else {}),
                  content_type="application/json")


def _open_page(browser: Any, origin: str, width: int) -> Any:
    page = browser.new_page(viewport={"width": width, "height": HEIGHT})
    page.route("**/api/**", _route_api)
    page.goto(f"{origin}/static/index.html")
    wait_for_boot(page)
    return page


def _open(page: Any, note_id: str, selector: str) -> None:
    page.evaluate(
        "async (id) => { const m = await import('/static/js/inspector.js'); "
        "await m.openNote(id); }",
        note_id,
    )
    page.wait_for_selector(f"#inspector {selector}", timeout=8000)


_MEASURE = """(selectors) => {
  const host = document.getElementById('inspector');
  const cs = getComputedStyle(host);
  const content = host.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const widths = {};
  for (const s of selectors) {
    const node = host.querySelector(s);
    widths[s] = node ? node.getBoundingClientRect().width : null;
  }
  const root = document.scrollingElement;
  return {
    content, widths,
    pageOverflow: root.scrollWidth - root.clientWidth,
    paneOverflow: host.scrollWidth - host.clientWidth,
  };
}"""

#: (note id, the selector the note is waited on by, the blocks it must show).
CASES = (
    ("n-long", ".note-body", (".note-head", ".note-body", ".frontmatter", ".lede")),
    ("n-withheld", ".withheld", (".note-head", ".withheld")),
    ("n-thread", ".thread-filter", (".note-head", ".note-body", ".thread-filter")),
)


@pytest.mark.parametrize("width", GATE_1_WIDTHS)
def test_every_note_view_block_fills_the_note_column(
    browser: Any, static_origin: str, width: int
) -> None:
    """U2-34 acceptance: each block's width equals the column's content width ±1 px."""
    page = _open_page(browser, static_origin, width)
    try:
        for note_id, wait_on, selectors in CASES:
            _open(page, note_id, wait_on)
            got = page.evaluate(_MEASURE, list(selectors))
            assert got["content"] > 0, (width, note_id, got)
            for selector, measured in got["widths"].items():
                assert measured is not None, f"{width}px {note_id}: no {selector}"
                assert abs(measured - got["content"]) <= TOLERANCE_PX, (
                    f"{width}px {note_id}: {selector} is {measured:.1f}px wide, the "
                    f"note column's content is {got['content']:.1f}px"
                )
            assert got["pageOverflow"] <= 0, (width, note_id, got)
            assert got["paneOverflow"] <= 0, (width, note_id, got)
    finally:
        page.close()


@pytest.mark.parametrize("width", (1280, 1440, 1920, 2560))
def test_with_the_rail_hidden_every_block_fills_the_wider_column(
    browser: Any, static_origin: str, width: int
) -> None:
    """U2-12 acceptance 2 / N3b: hiding the rail frees its column for the note,
    and every note-view block still fills the (now wider) column, ±1 px."""
    page = _open_page(browser, static_origin, width)
    try:
        _open(page, "n-long", ".note-body")
        shown = page.evaluate(_MEASURE, [".note-body"])["content"]
        page.click("#aside-toggle")
        page.wait_for_function("() => document.body.dataset.aside === 'hidden'")
        for note_id, wait_on, selectors in CASES:
            _open(page, note_id, wait_on)
            got = page.evaluate(_MEASURE, list(selectors))
            assert got["content"] > shown + 100, (width, shown, got["content"])
            for selector, measured in got["widths"].items():
                assert measured is not None, f"{width}px {note_id}: no {selector}"
                assert abs(measured - got["content"]) <= TOLERANCE_PX, (
                    f"{width}px, rail hidden, {note_id}: {selector} is {measured:.1f}px, "
                    f"the column's content is {got['content']:.1f}px")
            assert got["pageOverflow"] <= 0 and got["paneOverflow"] <= 0, (width, got)
    finally:
        page.close()


def test_the_body_is_wider_than_the_old_measure_on_a_wide_screen(
    browser: Any, static_origin: str
) -> None:
    """At 2560 the body is far past the old 48ch cap (about 489 px at 18 px)."""
    page = _open_page(browser, static_origin, 2560)
    try:
        _open(page, "n-long", ".note-body")
        got = page.evaluate(_MEASURE, [".note-body"])
        assert got["widths"][".note-body"] > 1000, got
    finally:
        page.close()


_GRID_MEASURE = """() => {
  const host = document.getElementById('inspector');
  const table = host.querySelector('.note-body table');
  const head = table.querySelector('thead tr').getBoundingClientRect().height;
  const rows = [...table.querySelectorAll('tbody tr')].map(
    (tr) => tr.getBoundingClientRect().height);
  const split = [];
  for (const td of table.querySelectorAll('tbody td')) {
    const cs = getComputedStyle(td);
    const inner = td.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    for (const word of td.textContent.split(/\\s+/)) {
      const probe = document.createElement('span');
      probe.textContent = word;
      probe.style.whiteSpace = 'nowrap';
      td.appendChild(probe);
      const need = probe.getBoundingClientRect().width;
      probe.remove();
      if (need > inner + 0.5) split.push([word, need, inner]);
    }
  }
  const root = document.scrollingElement;
  return {
    tableScroll: table.scrollWidth - table.clientWidth,
    paneOverflow: host.scrollWidth - host.clientWidth,
    pageOverflow: root.scrollWidth - root.clientWidth,
    head, rows, split,
  };
}"""


@pytest.mark.parametrize("width", (320, 375))
def test_a_short_header_table_scrolls_in_its_box_with_whole_words(
    browser: Any, static_origin: str, width: int
) -> None:
    """The table, not the pane, scrolls; no word is split; rows stay two lines."""
    page = _open_page(browser, static_origin, width)
    try:
        _open(page, "n-grid", ".note-body table")
        got = page.evaluate(_GRID_MEASURE)
        assert got["tableScroll"] > 0, f"{width}px: the table was squeezed to fit: {got}"
        assert got["paneOverflow"] <= 0, (width, got)
        assert got["pageOverflow"] <= 0, (width, got)
        assert not got["split"], f"{width}px: words broken inside a cell: {got['split']}"
        for height in got["rows"]:
            # A one-line header row plus one more line: two lines of cell text.
            assert height <= 2 * got["head"], f"{width}px: a row is {height}px tall: {got}"
    finally:
        page.close()
