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
UNBROKEN_ID = "1e1e1e1e-0000-4000-8000-00000000001e"
#: One unbreakable token, like an exported attachment name: the case that made
#: the rail scroll sideways before U2-10.
UNBROKEN_TITLE = "Example_Attachment_Export_With_A_Very_Long_File_Name_01_final_v2.docx"

DEEP_TITLE = "Synthetic Deep Note"
FIRST_ID = "1c1c1c1c-0000-4000-8000-00000000001c"
FIRST_TITLE = "Synthetic First Note"
LOW_ID = "1d1d1d1d-0000-4000-8000-00000000001d"
LOW_TITLE = "Synthetic Low Note"
LOW = 19  # FILLER index of the folder holding LOW_ID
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


def _tree(*, moved: bool = False) -> dict[str, Any]:
    """The stub tree; ``moved`` puts DEEP_ID in ``media/`` instead (a Move, then a reload)."""
    deep_leaf = _leaf(DEEP_ID, DEEP_TITLE, "media/deep.md" if moved else "zeta/deep/deep.md")
    ingested = _folder("_ingested", [], [_folder("_ingested/manual", [
        _leaf(INGESTED_ID, "Synthetic Mirror", "_ingested/manual/mirror.md", "ingested")])])
    fillers = [_folder(name, [_leaf(f"f-{name}", f"Filler {name}", f"{name}/n.md")])
               for name in FILLER]
    fillers[0] = _folder(FILLER[0], [_leaf(FIRST_ID, FIRST_TITLE, f"{FILLER[0]}/first.md")])
    fillers[LOW] = _folder(FILLER[LOW], [_leaf(LOW_ID, LOW_TITLE, f"{FILLER[LOW]}/low.md")])
    media = _folder("media", [
        _leaf(QUERY_ID, "10300?size=medium", "media/10300.md"),
        _leaf(EXT_ID, "Synthetic Report.pdf", "media/synthetic-report.md"),
        *([deep_leaf] if moved else []),
    ])
    deep = _folder("zeta/deep", [
        *([] if moved else [deep_leaf]),
        _leaf(LONG_ID, LONG_TITLE, "zeta/deep/long.md"),
        _leaf(UNBROKEN_ID, UNBROKEN_TITLE, "zeta/deep/unbroken.md"),
    ])
    scratch = _folder("__scratch", [_leaf("n-scratch", "Synthetic Scratch", "__scratch/s.md")])
    root = _folder("", [], [scratch, ingested, *fillers, media, _folder("zeta", [], [deep])])
    return {**root, "count": root["note_count"], "empty_hint": ""}


def _stub() -> ApiStub:
    notes = {
        DEEP_ID: note_payload(DEEP_ID, DEEP_TITLE, "A synthetic body.",
                              vault_path="zeta/deep/deep.md"),
        LONG_ID: note_payload(LONG_ID, LONG_TITLE, "A synthetic body.",
                              vault_path="zeta/deep/long.md"),
        FIRST_ID: note_payload(FIRST_ID, FIRST_TITLE, "A synthetic body.",
                               vault_path=f"{FILLER[0]}/first.md"),
        LOW_ID: note_payload(LOW_ID, LOW_TITLE, "A synthetic body.",
                             vault_path=f"{FILLER[LOW]}/low.md"),
        INGESTED_ID: note_payload(INGESTED_ID, "Synthetic Mirror", "A synthetic body.",
                                  vault_path="_ingested/manual/mirror.md", tier="ingested"),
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

    def factory(query: str = "", init_script: str | None = None, width: int = WIDE,
                stub: ApiStub | None = None) -> Any:
        page = boot(browser, static_origin, stub or _stub(), width=width, height=800,
                    query=query, init_script=init_script)
        # Attached, not visible: below 1600 px the tree is a closed drawer.
        page.wait_for_selector("#tree [role=treeitem]", state="attached")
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


#: True when ``node`` is inside the rail's visible band: below the sticky head,
#: above the rail's bottom edge.
_VISIBLE_JS = """(node) => {
  if (!node) return false;
  const rail = document.querySelector('.rail').getBoundingClientRect();
  const head = document.querySelector('.rail-head').getBoundingClientRect();
  const box = node.getBoundingClientRect();
  return box.height > 0 && box.top >= head.bottom - 1 && box.bottom <= rail.bottom + 1;
}"""


def _note_visible(page: Any, note_id: str) -> bool:
    return bool(page.evaluate(
        f"(id) => ({_VISIBLE_JS})(document.querySelector(`#tree a[href=\"?id=${{id}}\"]`))",
        note_id,
    ))


def _wait_note_visible(page: Any, note_id: str) -> None:
    page.wait_for_function(
        f"(id) => ({_VISIBLE_JS})(document.querySelector(`#tree a[href=\"?id=${{id}}\"]`))",
        arg=note_id, timeout=4000,
    )


def _wait_selected(page: Any, note_id: str) -> None:
    page.wait_for_selector(f'#tree .tree-note.is-selected a[href="?id={note_id}"]',
                           timeout=8000)


# -------------------------------------------------------------- the reveal --

def test_open_note_in_a_collapsed_folder_is_revealed_on_load(make_page: Any) -> None:
    page = make_page(query=f"?id={DEEP_ID}")
    _wait_selected(page, DEEP_ID)
    assert _folder_state(page, "zeta") == "true"
    assert _folder_state(page, "deep") == "true"
    _wait_note_visible(page, DEEP_ID)
    assert _note_row(page, DEEP_ID).get_attribute("tabindex") == "0"
    stored = json.loads(page.evaluate("localStorage.getItem('brain-ui-expanded')") or "[]")
    assert {"zeta", "zeta/deep"} <= set(stored), stored


def test_opening_a_note_in_app_reveals_it(make_page: Any) -> None:
    page = make_page()
    assert _folder_state(page, "zeta") == "false"
    open_note(page, DEEP_ID, DEEP_TITLE)
    _wait_selected(page, DEEP_ID)
    assert _folder_state(page, "deep") == "true"
    assert _note_visible(page, DEEP_ID)
    assert _note_row(page, DEEP_ID).get_attribute("tabindex") == "0"


def test_a_reveal_above_the_fold_clears_the_sticky_head(make_page: Any) -> None:
    page = make_page(query=f"?id={DEEP_ID}")
    _wait_selected(page, DEEP_ID)
    page.evaluate("() => { const r = document.querySelector('.rail');"
                  " r.scrollTop = r.scrollHeight; }")
    assert not _note_visible(page, FIRST_ID)
    open_note(page, FIRST_ID, FIRST_TITLE)
    _wait_selected(page, FIRST_ID)
    _wait_note_visible(page, FIRST_ID)


def test_opening_a_visible_note_does_not_move_the_rail(make_page: Any) -> None:
    # area-20's note sits below the rail's centre and inside its band, so any
    # scroll at all (centring included) would move the rail.
    page = make_page(init_script=f"localStorage.setItem('brain-ui-expanded', "
                                 f"'[\"{FILLER[LOW]}\"]');")
    assert page.evaluate("() => document.querySelector('.rail').scrollTop") == 0
    assert _note_visible(page, LOW_ID)
    centre = page.evaluate("""(id) => {
        const r = document.querySelector('.rail').getBoundingClientRect();
        const b = document.querySelector(`#tree a[href="?id=${id}"]`).getBoundingClientRect();
        return b.top > (r.top + r.bottom) / 2; }""", LOW_ID)
    assert centre, "the probe row must sit below the rail's centre"
    open_note(page, LOW_ID, LOW_TITLE)
    _wait_selected(page, LOW_ID)
    assert page.evaluate("() => document.querySelector('.rail').scrollTop") == 0


_DISPATCH = """async (patch) => {
    const { dispatch } = await import('/static/js/store.js');
    dispatch(patch);
}"""


def test_reopening_the_same_note_after_home_reveals_it_again(make_page: Any) -> None:
    page = make_page(query=f"?id={DEEP_ID}")
    _wait_selected(page, DEEP_ID)
    page.evaluate(f"(n) => ({_FOLDER_JS})(n).click()", "deep")
    assert _folder_state(page, "deep") == "false"
    page.evaluate(_DISPATCH, {"selectedId": None, "note": None})  # Home: nothing open
    open_note(page, DEEP_ID, DEEP_TITLE)                          # Back, ⌘P or search
    _wait_selected(page, DEEP_ID)
    assert _folder_state(page, "deep") == "true"
    assert _note_row(page, DEEP_ID).get_attribute("tabindex") == "0"


def test_following_the_same_folder_again_reveals_it_again(make_page: Any) -> None:
    page = make_page()
    page.evaluate(_DISPATCH, {"folder": "media"})
    assert _folder_state(page, "media") == "true"
    page.evaluate(f"(n) => ({_FOLDER_JS})(n).click()", "media")
    assert _folder_state(page, "media") == "false"
    page.evaluate(_DISPATCH, {"folder": ""})
    page.evaluate(_DISPATCH, {"folder": "media"})
    assert _folder_state(page, "media") == "true"


def test_a_row_hidden_under_the_sticky_head_is_scrolled_clear(make_page: Any) -> None:
    # The row is inside the rail's box but under the sticky .rail-head: a check
    # against the rail's own top would call it visible and leave it hidden.
    page = make_page(init_script=f"localStorage.setItem('brain-ui-expanded', "
                                 f"'[\"{FILLER[0]}\"]');")
    hidden = page.evaluate("""(id) => {
        const rail = document.querySelector('.rail');
        const row = document.querySelector(`#tree a[href="?id=${id}"]`);
        const offset = row.getBoundingClientRect().top - rail.getBoundingClientRect().top;
        rail.scrollTop = rail.scrollTop + offset - 4;
        const box = row.getBoundingClientRect();
        const head = document.querySelector('.rail-head').getBoundingClientRect();
        return box.top >= rail.getBoundingClientRect().top && box.top < head.bottom;
    }""", FIRST_ID)
    assert hidden, "the setup must park the row under the sticky head"
    open_note(page, FIRST_ID, FIRST_TITLE)
    _wait_selected(page, FIRST_ID)
    _wait_note_visible(page, FIRST_ID)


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
    page.wait_for_function(f"() => ({_VISIBLE_JS})(({_FOLDER_JS})('deep'))", timeout=4000)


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
    assert _folder_state(page, "manual") == "false"


def test_only_one_leading_underscore_is_dropped(make_page: Any) -> None:
    page = make_page()
    assert _folder_state(page, "_scratch") == "false"
    assert _folder_state(page, "scratch") is None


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
    assert badge == "3"


# ------------------------------------------- reveal: a move, the toggle, a drawer --

def test_a_moved_note_is_revealed_at_its_new_place(make_page: Any) -> None:
    stub = _stub()
    page = make_page(query=f"?id={DEEP_ID}", stub=stub)
    _wait_selected(page, DEEP_ID)
    assert _folder_state(page, "media") == "false"
    stub.tree = _tree(moved=True)  # what a Move's tree reload returns
    page.evaluate("async () => (await import('/static/js/tree.js')).loadTree()")
    _wait_selected(page, DEEP_ID)
    assert _folder_state(page, "media") == "true"
    _wait_note_visible(page, DEEP_ID)


def test_an_ingested_note_is_revealed_when_show_ingested_is_switched_on(
    make_page: Any,
) -> None:
    page = make_page(query=f"?id={INGESTED_ID}")
    page.wait_for_function("() => document.querySelector('#inspector .note-title')")
    assert _folder_state(page, "ingested") is None  # hidden while the toggle is off
    page.click(".show-ingested")
    _wait_selected(page, INGESTED_ID)
    assert _folder_state(page, "ingested") == "true"
    assert _folder_state(page, "manual") == "true"
    _wait_note_visible(page, INGESTED_ID)


def _open_tree_drawer(page: Any) -> None:
    page.click("#rail-toggle")
    page.wait_for_selector("#vault-rail.is-open")


def test_the_open_note_is_revealed_in_the_tree_drawer(make_page: Any) -> None:
    page = make_page(query=f"?id={DEEP_ID}", width=1024)
    page.wait_for_selector(f'#tree .tree-note.is-selected a[href="?id={DEEP_ID}"]',
                           state="attached", timeout=8000)
    _open_tree_drawer(page)
    assert _folder_state(page, "zeta") == "true"
    assert _folder_state(page, "deep") == "true"
    _wait_note_visible(page, DEEP_ID)


@pytest.mark.parametrize("width", [375, 1440])
@pytest.mark.parametrize("query", [f"?id={UNBROKEN_ID}", "?folder=zeta%2Fdeep"])
def test_the_vault_rail_never_overflows_with_long_names(
    make_page: Any, width: int, query: str,
) -> None:
    page = make_page(query=query, width=width)
    page.wait_for_selector(f'#tree a[href="?id={UNBROKEN_ID}"]', state="attached")
    _open_tree_drawer(page)
    sizes = page.evaluate("""() => {
        const rail = document.getElementById('vault-rail');
        return [rail.scrollWidth, rail.clientWidth];
    }""")
    assert sizes[0] <= sizes[1], sizes
    title = page.locator(f'#tree a[href="?id={UNBROKEN_ID}"] .tree-title')
    assert title.evaluate("e => e.scrollWidth > e.clientWidth"), "the fixture must truncate"


# ------------------------------------------ Space activates, as Enter does --

def _focus_row(page: Any, note_id: str) -> None:
    page.keyboard.press("Shift")  # keyboard modality
    page.evaluate("(id) => document.querySelector(`#tree a[href=\"?id=${id}\"]`).focus()",
                  note_id)


def _focused_href(page: Any) -> str | None:
    return page.evaluate("() => document.activeElement?.getAttribute('href') ?? null")


EXPAND_DEEP = "localStorage.setItem('brain-ui-expanded', '[\"zeta\", \"zeta/deep\"]');"


def test_space_opens_a_note_and_keeps_focus_in_the_column(make_page: Any) -> None:
    # FIRST sits near the top of a rail with far more below it, so an unprevented
    # Space would scroll the rail down a page.
    page = make_page(init_script=EXPAND_DEEP.replace('"zeta",', f'"{FILLER[0]}", "zeta",'))
    _focus_row(page, FIRST_ID)
    rail = "() => document.getElementById('vault-rail')"
    assert page.evaluate(f"() => ({rail})().scrollHeight > ({rail})().clientHeight * 1.2")
    scroll = page.evaluate(f"() => ({rail})().scrollTop")
    page.keyboard.press(" ")
    page.wait_for_function(
        "(t) => document.querySelector('#inspector .note-title')?.textContent === t",
        arg=FIRST_TITLE, timeout=8000)
    _wait_selected(page, FIRST_ID)
    assert _focused_href(page) == f"?id={FIRST_ID}"
    assert page.evaluate(f"() => ({rail})().scrollTop") == scroll
    # Walk on with the arrows and Space: focus stays in the tree each time.
    _focus_row(page, DEEP_ID)
    page.keyboard.press(" ")
    _wait_selected(page, DEEP_ID)
    page.keyboard.press("ArrowDown")
    page.keyboard.press(" ")
    _wait_selected(page, LONG_ID)
    assert _focused_href(page) == f"?id={LONG_ID}"


def test_space_on_a_folder_toggles_it_in_the_column(make_page: Any) -> None:
    page = make_page()
    page.keyboard.press("Shift")
    page.evaluate(f"(n) => ({_FOLDER_JS})(n).focus()", "media")
    page.keyboard.press(" ")
    assert _folder_state(page, "media") == "true"
    page.keyboard.press(" ")
    assert _folder_state(page, "media") == "false"


def test_enter_opens_a_note_and_focus_stays_in_the_column(make_page: Any) -> None:
    page = make_page(init_script=EXPAND_DEEP)
    _focus_row(page, DEEP_ID)
    page.keyboard.press("Enter")
    page.wait_for_function(
        "(t) => document.querySelector('#inspector .note-title')?.textContent === t",
        arg=DEEP_TITLE, timeout=8000)
    assert page.evaluate("() => !!document.activeElement?.closest('#tree')")


def test_space_opens_a_note_in_the_tree_drawer_as_enter_does(make_page: Any) -> None:
    # Space activates at every width (APG tree: Enter or Space). In the drawer a
    # pick closes it, as Enter's does, so Space never scrolls the drawer instead.
    page = make_page(init_script=EXPAND_DEEP, width=1024)
    _open_tree_drawer(page)
    _focus_row(page, DEEP_ID)
    scroll = page.evaluate("() => document.getElementById('vault-rail').scrollTop")
    page.keyboard.press(" ")
    page.wait_for_function(
        "(t) => document.querySelector('#inspector .note-title')?.textContent === t",
        arg=DEEP_TITLE, timeout=8000)
    assert page.locator("#vault-rail.is-open").count() == 0
    assert page.evaluate("() => document.getElementById('vault-rail').scrollTop") == scroll


def test_a_held_space_opens_once(make_page: Any) -> None:
    # Auto-repeat (a held key) must not re-open the note once per repeat.
    page = make_page(init_script=EXPAND_DEEP)
    _focus_row(page, DEEP_ID)
    page.evaluate("""(id) => {
        const row = document.querySelector(`#tree a[href="?id=${id}"]`);
        row.dispatchEvent(new KeyboardEvent('keydown',
            { key: ' ', repeat: true, bubbles: true, cancelable: true }));
    }""", DEEP_ID)
    assert store_state(page, "state.selectedId") is None
