"""U2-10 in the vault tree: one-line labels, an unclipped rail, and revealing what is open.

Pinned here (spec U2-10, plan Q1):

- every tree row is one line: a long and a short title give rows of equal height;
- a row's ``title`` attribute holds the full title only while its label is truncated;
- the rail never scrolls sideways (``scrollWidth <= clientWidth``) and its
  ``overflow-x`` is hidden;
- a focused row's ring is inset (``outline-offset: -2px``) and sits inside the rail;
- labels go through ``displayTitle`` (no ``?query``, no extension);
- a folder named ``_ingested`` shows as "ingested" (one leading ``_`` dropped, nothing else);
- opening a note inside a collapsed folder expands its ancestors, persists the
  expansion, scrolls the row into view and makes it the roving tab stop; and the
  reader can still collapse that folder afterwards;
- following a folder link (``state.folder``) reveals and expands that folder.

Built like the other browser modules (real ``index.html``, ``css/``, ``js/``,
``tests/ui_static_server``, every ``/api/**`` call stubbed through
``tests/ui_note_page_harness.ApiStub``). No Postgres, no Ollama. Every name,
path and title is synthetic.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.ui_note_page_harness import ApiStub, boot, note_payload, open_note, store_state
from tests.ui_static_server import serve_static_tree

pytestmark = pytest.mark.browser

DEEP_ID = "0d0d0d0d-0000-4000-8000-00000000000d"
LONG_ID = "0e0e0e0e-0000-4000-8000-00000000000e"
QUERY_ID = "0f0f0f0f-0000-4000-8000-00000000000f"
EXT_ID = "1a1a1a1a-0000-4000-8000-00000000001a"
INGESTED_ID = "1b1b1b1b-0000-4000-8000-00000000001b"

DEEP_TITLE = "Synthetic Deep Note"
LONG_TITLE = "Synthetic " + " ".join(["quarterly planning review"] * 10)

#: Enough sibling folders above ``zeta/`` that its rows start below the rail's fold.
FILLER = [f"area-{n:02d}" for n in range(1, 41)]

WIDE = 1920  # the tree is a column at >= 1600 px (gate 1)


def _leaf(note_id: str, title: str, path: str, tier: str = "vault") -> dict[str, Any]:
    return {"id": note_id, "title": title, "path": path, "draft": False, "tier": tier,
            "date": "2026-03-04"}


def _folder(path: str, notes: list[dict[str, Any]],
            children: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    kids = children or []
    vault = sum(1 for n in notes if n["tier"] == "vault") + sum(k["vault_count"] for k in kids)
    total = len(notes) + sum(k["note_count"] for k in kids)
    return {"name": path.rsplit("/", 1)[-1], "path": path, "children": kids, "notes": notes,
            "note_count": total, "vault_count": vault, "ingested_count": total - vault}


def _tree() -> dict[str, Any]:
    ingested = _folder("_ingested", [], [_folder("_ingested/manual", [
        _leaf(INGESTED_ID, "Synthetic Mirror", "_ingested/manual/mirror.md", "ingested")])])
    fillers = [_folder(name, [_leaf(f"f-{name}", f"Filler {name}", f"{name}/n.md")])
               for name in FILLER]
    media = _folder("media", [
        _leaf(QUERY_ID, "10300?size=medium", "media/10300.md"),
        _leaf(EXT_ID, "Synthetic Report.pdf", "media/synthetic-report.md"),
    ])
    deep = _folder("zeta/deep", [
        _leaf(DEEP_ID, DEEP_TITLE, "zeta/deep/deep.md"),
        _leaf(LONG_ID, LONG_TITLE, "zeta/deep/long.md"),
    ])
    root = _folder("", [], [ingested, *fillers, media, _folder("zeta", [], [deep])])
    return {**root, "count": root["note_count"], "empty_hint": ""}


def _stub() -> ApiStub:
    notes = {
        DEEP_ID: note_payload(DEEP_ID, DEEP_TITLE, "A synthetic body.",
                              vault_path="zeta/deep/deep.md"),
        LONG_ID: note_payload(LONG_ID, LONG_TITLE, "A synthetic body.",
                              vault_path="zeta/deep/long.md"),
    }
    return ApiStub(notes=notes, tree=_tree())


SHOW_INGESTED = "localStorage.setItem('brain-ui-show-ingested', 'true');"


@pytest.fixture(scope="module")
def static_origin() -> Iterator[str]:
    with serve_static_tree() as origin:
        yield origin


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        launched = p.chromium.launch()
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture
def make_page(browser: Any, static_origin: str) -> Iterator[Any]:
    pages: list[Any] = []

    def factory(query: str = "", init_script: str | None = None, width: int = WIDE) -> Any:
        page = boot(browser, static_origin, _stub(), width=width, height=800,
                    query=query, init_script=init_script)
        page.wait_for_selector("#tree [role=treeitem]")
        pages.append(page)
        return page

    yield factory
    for page in pages:
        page.context.close()


# ------------------------------------------------------------------ helpers --

_FOLDER_JS = """(name) => {
  for (const label of document.querySelectorAll('#tree .tree-folder > .tree-label')) {
    const text = label.querySelector('span:not(.folder-count)');
    if (text && text.textContent === name) return label;
  }
  return null;
}"""


def _folder_state(page: Any, name: str) -> str | None:
    """``aria-expanded`` of the folder row labelled ``name``, or None if not drawn."""
    result = page.evaluate(
        f"(name) => {{ const l = ({_FOLDER_JS})(name); "
        "return l ? l.getAttribute('aria-expanded') : null; }",
        name,
    )
    return None if result is None else str(result)


def _note_row(page: Any, note_id: str) -> Any:
    return page.locator(f'#tree a.tree-label[href="?id={note_id}"]')


def _in_rail_view(page: Any, selector_js: str) -> bool:
    """True when the element ``selector_js`` returns is inside the rail's visible box."""
    return bool(page.evaluate(
        f"""() => {{
          const node = {selector_js};
          if (!node) return false;
          const rail = document.querySelector('.rail').getBoundingClientRect();
          const box = node.getBoundingClientRect();
          return box.height > 0 && box.top >= rail.top - 1 && box.bottom <= rail.bottom + 1;
        }}"""
    ))


def _wait_selected(page: Any, note_id: str) -> None:
    page.wait_for_selector(f'#tree .tree-note.is-selected a[href="?id={note_id}"]',
                           timeout=8000)


# -------------------------------------------------------------- the reveal --

def test_open_note_in_a_collapsed_folder_is_revealed_on_load(make_page: Any) -> None:
    page = make_page(query=f"?id={DEEP_ID}")
    _wait_selected(page, DEEP_ID)
    assert _folder_state(page, "zeta") == "true"
    assert _folder_state(page, "deep") == "true"
    page.wait_for_function(
        """(id) => { const n = document.querySelector(`#tree a[href="?id=${id}"]`);
                    const r = document.querySelector('.rail').getBoundingClientRect();
                    const b = n.getBoundingClientRect();
                    return b.top >= r.top - 1 && b.bottom <= r.bottom + 1; }""",
        arg=DEEP_ID, timeout=4000,
    )
    assert _note_row(page, DEEP_ID).get_attribute("tabindex") == "0"
    stored = json.loads(page.evaluate("localStorage.getItem('brain-ui-expanded')") or "[]")
    assert {"zeta", "zeta/deep"} <= set(stored), stored


def test_opening_a_note_in_app_reveals_it(make_page: Any) -> None:
    page = make_page()
    assert _folder_state(page, "zeta") == "false"
    open_note(page, DEEP_ID, DEEP_TITLE)
    _wait_selected(page, DEEP_ID)
    assert _folder_state(page, "deep") == "true"
    assert _in_rail_view(page, f'document.querySelector(\'#tree a[href="?id={DEEP_ID}"]\')')
    assert _note_row(page, DEEP_ID).get_attribute("tabindex") == "0"


def test_the_open_notes_folder_can_still_be_collapsed(make_page: Any) -> None:
    page = make_page(query=f"?id={DEEP_ID}")
    _wait_selected(page, DEEP_ID)
    page.evaluate(f"(n) => ({_FOLDER_JS})(n).click()", "deep")
    assert _folder_state(page, "deep") == "false"
    # Any later dispatch (a search, a save, the editor) must not re-open it.
    page.evaluate("""async () => {
        const { dispatch } = await import('/static/js/store.js');
        dispatch({});
    }""")
    assert _folder_state(page, "deep") == "false"


def test_a_followed_folder_link_reveals_that_folder(make_page: Any) -> None:
    page = make_page(query="?folder=zeta%2Fdeep")
    page.wait_for_function(f"() => ({_FOLDER_JS})('deep') !== null", timeout=8000)
    assert _folder_state(page, "zeta") == "true"
    assert _folder_state(page, "deep") == "true"
    page.wait_for_function(
        f"""() => {{ const n = ({_FOLDER_JS})('deep');
                    const r = document.querySelector('.rail').getBoundingClientRect();
                    const b = n.getBoundingClientRect();
                    return b.top >= r.top - 1 && b.bottom <= r.bottom + 1; }}""",
        timeout=4000,
    )


def test_setting_the_folder_in_app_reveals_it(make_page: Any) -> None:
    page = make_page()
    assert _folder_state(page, "media") == "false"
    page.evaluate("""async () => {
        const { dispatch } = await import('/static/js/store.js');
        dispatch({ folder: 'media' });
    }""")
    assert _folder_state(page, "media") == "true"
    assert store_state(page, "state.expanded.has('media')") is True


# --------------------------------------------------------------- the labels --

def test_a_leading_underscore_is_dropped_from_folder_names(make_page: Any) -> None:
    page = make_page(init_script=SHOW_INGESTED)
    assert _folder_state(page, "ingested") == "false"
    assert _folder_state(page, "_ingested") is None
    page.evaluate(f"(n) => ({_FOLDER_JS})(n).click()", "ingested")
    assert _folder_state(page, "manual") == "false"  # only a leading "_" goes


def test_labels_go_through_display_title(make_page: Any) -> None:
    page = make_page(query="?folder=media")
    page.wait_for_function("() => document.querySelectorAll('#tree .tree-note').length > 0")
    labels = page.eval_on_selector_all(
        "#tree .tree-note .tree-title", "els => els.map(e => e.textContent)")
    assert "10300" in labels and "Synthetic Report" in labels, labels
    assert not any("?" in label or label.endswith(".pdf") for label in labels), labels


# ----------------------------------------------------------- one line, no clip --

def test_rows_are_one_line_and_titled_only_when_truncated(make_page: Any) -> None:
    page = make_page(query=f"?id={DEEP_ID}")
    _wait_selected(page, DEEP_ID)
    short_box = _note_row(page, DEEP_ID).bounding_box()
    long_box = _note_row(page, LONG_ID).bounding_box()
    assert short_box and long_box
    assert abs(short_box["height"] - long_box["height"]) < 0.5, (short_box, long_box)
    page.wait_for_function(
        "(id) => document.querySelector(`#tree a[href=\"?id=${id}\"]`).title !== ''",
        arg=LONG_ID, timeout=4000,
    )
    assert _note_row(page, LONG_ID).get_attribute("title") == LONG_TITLE
    assert _note_row(page, DEEP_ID).get_attribute("title") is None


def test_the_rail_never_scrolls_sideways(make_page: Any) -> None:
    page = make_page(query=f"?id={LONG_ID}", init_script=SHOW_INGESTED)
    _wait_selected(page, LONG_ID)
    sizes = page.evaluate("""() => {
        const rail = document.querySelector('.rail');
        return [rail.scrollWidth, rail.clientWidth, getComputedStyle(rail).overflowX];
    }""")
    assert sizes[0] <= sizes[1], sizes
    assert sizes[2] == "hidden", sizes


def test_the_focus_ring_is_inset_and_inside_the_rail(make_page: Any) -> None:
    page = make_page(query=f"?id={LONG_ID}")
    _wait_selected(page, LONG_ID)
    page.keyboard.press("Shift")  # keyboard modality, so focus() matches :focus-visible
    ring = page.evaluate(
        """(id) => {
            const row = document.querySelector(`#tree a[href="?id=${id}"]`);
            row.focus();
            const style = getComputedStyle(row);
            const rail = document.querySelector('.rail');
            const r = rail.getBoundingClientRect();
            const b = row.getBoundingClientRect();
            const offset = parseFloat(style.outlineOffset);
            const width = parseFloat(style.outlineWidth);
            const reach = Math.max(0, width + offset);  /* how far the ring leaves the box */
            return {
                visible: row.matches(':focus-visible'),
                offset,
                right: b.right + reach,
                railRight: r.left + rail.clientWidth,
                left: b.left - reach,
                railLeft: r.left,
            };
        }""",
        LONG_ID,
    )
    assert ring["visible"], ring
    assert ring["offset"] <= -2, ring
    assert ring["right"] <= ring["railRight"] + 0.5, ring
    assert ring["left"] >= ring["railLeft"] - 0.5, ring


def test_collapsed_default_and_count_badges_stay(make_page: Any) -> None:
    page = make_page()
    assert _folder_state(page, "zeta") == "false"
    badge = page.evaluate(
        f"(n) => ({_FOLDER_JS})(n).querySelector('.folder-count').textContent", "zeta")
    assert badge == "2"
