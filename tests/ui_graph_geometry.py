"""Shared label-geometry helpers for the local-graph browser suites.

Imported by ``tests/test_ui_browser_graph_layout.py`` (label geometry on the
server's ring) and ``tests/test_ui_browser_graph_refit.py`` (the refit when a
box resizes, and what its ResizeObserver watches). Split out of the first so
each stays under the 800-line ceiling; ONE copy of the ring, the faces and the
measurements, so the two cannot drift apart.

**Deliberately not a ``test_*`` module and deliberately unmarked**, like
``tests/ui_graph_harness.py``: it holds no tests, so pytest never collects it,
and it carries no ``browser`` marker, so ``tests/test_ci_workflow.py`` does not
ask CI to name it. Every module that imports it applies
``pytestmark = pytest.mark.browser`` itself.

**No bar here moves with graph.js.** Label clearance is asserted against the
HALO (``_halo_shortfalls``, from graph.css's computed ``stroke-width``), never
against graph.js's ``LABEL_CLEARANCE``. Every label's CUT is held to the
OPTIMALITY ORACLE (``_assert_optimal_cuts``): its slot recomputed here from the
specified rules, with the spec's clearance and cap pinned here
(``_SPEC_LABEL_CLEARANCE``, ``_SPEC_LABEL_MAX_CHARS``) rather than read from
graph.js, and the label required to be the LONGEST cut of its title that fits
it. A box check passes an over-cut label; the oracle does not. And the
crowded-ring threshold is the spec's (``_SPEC_LABEL_THRESHOLD``), not
graph.js's, so a test that loops up to it cannot loop up to a mutated one. So
is the gap a neighbour's label hangs below its circle (``_SPEC_LABEL_GAP``).

Mutating a constant cannot lower any of these bars with it: graph.js's
constants are compared with the spec's only at TEARDOWN, by the autouse
``spec_constants_pin`` fixture, after the test's last assertion — so a changed
one fails first on what it does to the labels, where it does anything, in every
test of a module that imports the fixture. No test pins them itself, so none
can forget to; and the oracle refuses to run in a test the fixture does not
wrap (``_SpecPin``), so a module that uses the oracle cannot forget the import.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterator
from typing import Any

import pytest

from brain.ui.app import static_dir
from tests.ui_graph_harness import (
    _GRAPH,
    ALPHA_ID,
    BRAVO_ID,
    CHARLIE_ID,
    ROOT_ID,
    ROOT_TITLE,
    _open,
)

DELTA_ID = "aaaaaaaa-0000-4000-8000-00000000000f"

#: The SERVER's ring, not a hand-placed one. Same formula and constants as
#: ``brain.ui.graph_layout`` (``RING_RADIUS`` = 110.0, ``DEFAULT_SIZE`` = 320,
#: neighbour ``i`` of ``count`` at ``theta = 2*pi*i/count``, starting at 12
#: o'clock and running clockwise: ``x = c + R*sin(theta)``, ``y = c - R*cos(theta)``).
#: An earlier version of the layout tests used a hand-made ring with its outer nodes
#: at x = 73 / 247 and passed, while the server's real ring puts them at
#: x = 50 / 270 — where the labels were in fact clipped. Copied rather than
#: imported: graph_layout is the server route's module (a separate task), and
#: this file stubs the network and imports nothing of the server beyond
#: ``static_dir``. If graph_layout's ring changes, change these with it.
_SERVER_RING_RADIUS = 110.0
_SERVER_SIZE = 320

#: Wider than any default sans this suite will meet, on every platform: a
#: wide real face where one is installed (Verdana ships with macOS; DejaVu
#: Sans is the Linux default), widened again by letter-spacing, which does
#: not depend on any installed font at all. Scoped to the graph's labels, so
#: only the subject of these tests changes.
_WIDE_FACE_CSS = (
    ".local-graph .node text {"
    " font-family: Verdana, 'DejaVu Sans', sans-serif; letter-spacing: 0.12em; }"
)
_FACES = ["platform", "wide"]


def _use_face(page: Any, face: str) -> None:
    """Apply ``face`` BEFORE the graph is drawn: labels are fitted at draw time."""
    if face == "wide":
        page.add_style_tag(content=_WIDE_FACE_CSS)


#: How many drawn labels the width fit cut. Every title the ring helpers here
#: draw is exactly 28 characters — at the character cap, never over it — so
#: any ellipsis on a label is the width fit's work.
_CUT_LABELS_JS = """() => [...document.querySelectorAll('.local-graph text')]
    .filter((t) => t.textContent.endsWith('…')).length"""


def _assert_the_face_bit(page: Any, face: str) -> None:
    """The ``wide`` face must have forced at least one cut, or its run proved
    nothing the ``platform`` run did not. Asserted LAST, after the geometry,
    so a missing fit fails on overlapping or clipped labels — what a reader
    would see — and not here.

    At 1280 the rim labels never reach the inspector's edge, so the cut the
    rim test's 1280 ``wide`` run counts comes from the ROW bound (the 3 and 9
    o'clock labels share a row). With the fit removed, that run still fails on
    geometry, not here: its halo check (``_halo_shortfalls``) finds the two
    rim labels overlapping, before it reaches the oracle."""
    if face == "wide":
        assert page.evaluate(_CUT_LABELS_JS) > 0, (
            "precondition: the wide face cut no label, so this run tested nothing new"
        )

#: Every label's ADVANCE extent in viewBox units — its owner's id, and ``x`` plus or
#: minus half its ``getComputedTextLength()``, the same length fitText measures, so the
#: comparisons below are exact and never hang on glyph ink — with its row
#: (``getBBox``), whether it is visible, and the halo graph.css strokes round
#: it (its computed ``stroke-width``). ``left``/``right`` are the inspector's
#: padding box — what ``overflow-y: auto`` clips to — in the same units.
_EXTENTS_JS = """() => {
    const svg = document.querySelector('.local-graph svg');
    const ctm = svg.getScreenCTM();
    const host = document.querySelector('.local-graph');
    const edge = host.getBoundingClientRect().left + host.clientLeft;
    return {
        left: (edge - ctm.e) / ctm.a,
        right: (edge + host.clientWidth - ctm.e) / ctm.a,
        labels: [...svg.querySelectorAll('.node > text')].map((t) => {
            const x = Number(t.getAttribute('x'));
            const half = t.getComputedTextLength() / 2;
            const box = t.getBBox();
            return {
                id: t.closest('[data-note-id]').getAttribute('data-note-id'),
                text: t.textContent, lo: x - half, hi: x + half,
                top: box.y, bottom: box.y + box.height,
                visible: getComputedStyle(t).visibility === 'visible',
                halo: parseFloat(getComputedStyle(t).strokeWidth),
            };
        }),
    };
}"""


def _halo_shortfalls(extents: dict[str, Any]) -> list[str]:
    """Every label closer to the inspector's padding edge, or to a VISIBLE
    label sharing its row, than the halo graph.css strokes round it.

    fitLabels keeps ``LABEL_CLEARANCE`` (4) on both, and the clearance exists
    to cover that halo (3), so this is exact: it never fails a correct fit on
    any font. Read from the stylesheet, not from graph.js, so mutating the
    clearance cannot move the bar with it. Rows are compared on the boxes'
    vertical spans, strictly: a pair that overlaps vertically at all is one
    fitLabels treats as sharing a row, at any clearance."""
    left, right, labels = extents["left"], extents["right"], extents["labels"]
    short = [f"{lab['text']!r}: {min(lab['lo'] - left, right - lab['hi']):.2f} from the edge"
             for lab in labels if min(lab["lo"] - left, right - lab["hi"]) < lab["halo"]]
    shown = [lab for lab in labels if lab["visible"]]
    for i, a in enumerate(shown):
        for b in shown[i + 1:]:
            if a["top"] < b["bottom"] and b["top"] < a["bottom"]:
                gap = max(a["lo"], b["lo"]) - min(a["hi"], b["hi"])
                if gap < max(a["halo"], b["halo"]):
                    short.append(f"{a['text']!r} and {b['text']!r}: {gap:.2f} apart")
    return short


#: Four neighbours: a count divisible by 4 puts two of them exactly at 3 and 9
#: o'clock, the rim positions. Every title is exactly 28 characters — the
#: longest label the client draws without cutting it.
_RIM_TITLES: list[tuple[str, str]] = [
    (ALPHA_ID, "Alpha Synthetic Planning Doc"),
    (BRAVO_ID, "Bravo Synthetic Planning Doc"),
    (CHARLIE_ID, "Delta Synthetic Planning Doc"),
    (DELTA_ID, "Hotel Synthetic Planning Doc"),
]


def _crowd_titles(count: int) -> list[tuple[str, str]]:
    """``count`` synthetic neighbours, every title exactly 28 characters."""
    return [
        (f"aaaaaaaa-0000-4000-8000-{0x100 + i:012x}", f"Synthetic Planning Note {i:04d}")
        for i in range(count)
    ]


def _server_ring_payload(
    titles: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """A /graph body whose geometry is the server's, for the layout tests."""
    chosen = _RIM_TITLES if titles is None else titles
    centre = _SERVER_SIZE / 2
    count = len(chosen)
    nodes: list[dict[str, Any]] = [{
        "id": ROOT_ID, "title": ROOT_TITLE, "kind": "vault",
        "x": centre, "y": centre, "r": 9, "root": True,
    }]
    for index, (node_id, title) in enumerate(chosen):
        theta = 2 * math.pi * index / count
        nodes.append({
            "id": node_id, "title": title, "kind": "vault",
            "x": centre + _SERVER_RING_RADIUS * math.sin(theta),
            "y": centre - _SERVER_RING_RADIUS * math.cos(theta),
            "r": 6, "root": False,
        })
    return {
        "id": ROOT_ID, "width": _SERVER_SIZE, "height": _SERVER_SIZE, "nodes": nodes,
        "edges": [{"src": ROOT_ID, "dst": node_id, "kind": "wiki"} for node_id, _ in chosen],
        "truncated": 0, "corpus_linked": True,
    }


def _open_ring(page: Any, count: int, width: int) -> list[tuple[str, str]]:
    """Draw the server's ring of ``count`` neighbours (``_crowd_titles``) at
    viewport ``width``, and return the titles drawn."""
    titles = _crowd_titles(count)
    page.set_viewport_size({"width": width, "height": 800})
    _GRAPH["payload"] = _server_ring_payload(titles)
    # A distinct note per count: the client caches each note's graph, so
    # reopening the same id would draw the PREVIOUS ring without a request.
    _open(page, f"aaaaaaaa-0000-4000-8000-{0x900 + count:012x}")
    page.wait_for_selector(".local-graph svg")
    return titles


def _graph_js_constant(name: str) -> int | None:
    """An integer ``const`` read from js/graph.js, or None if it is absent.

    It feeds ONLY the teardown pin (``_assert_spec_constants``), which holds
    what graph.js ships to the spec's values below. No test reads a graph.js
    constant to drive its geometry: the oracle and the threshold tests use
    the ``_SPEC_*`` values, so a mutated constant cannot move them with it.
    """
    source = (static_dir() / "js" / "graph.js").read_text(encoding="utf-8")
    found = re.search(rf"const {name} = (\d+);", source)
    return int(found.group(1)) if found else None


# ------------------------------------------------------ the optimality oracle --

#: The SPEC's values, pinned here and NOT read from graph.js: the clearance
#: fitLabels keeps on each side of a label, the client's character cap, and
#: the most neighbours a ring may have and still label them all at rest
#: (graph.js's ``MAX_LABELLED_NEIGHBOURS``; plan §7.2). An oracle that read
#: them from graph.js would move with a mutated constant and pass it — set
#: LABEL_CLEARANCE to 0 and the oracle's slots would widen in step with the
#: fit's; read the threshold there, and the every-ring and crowded-ring tests
#: loop to 5 and crowd 6 the moment it is 5, and stay green. graph.js is held
#: to these by ``_assert_spec_constants``, at each test's teardown
#: (``spec_constants_pin``).
_SPEC_LABEL_CLEARANCE = 4
_SPEC_LABEL_MAX_CHARS = 28
_SPEC_LABEL_THRESHOLD = 4

#: The gap, in viewBox units, between a neighbour's circle and the top of its
#: label's box (graph.js ``LABEL_GAP``; plan §8.1). It is the spec's for the same
#: reason as the three above. (14c) holds every hung label to it, and the
#: teardown pin holds graph.js to it.
_SPEC_LABEL_GAP = 4

#: Below this, two measured lengths are the same number computed twice.
_FIT_EPSILON = 1e-6

#: THE ORACLE: every label's slot, recomputed IN THE TEST from the specified
#: rules, and the label measured against it. ``[clearance, cap, rows]``:
#:   - the EDGE bound: twice the distance from the label's node to the nearer
#:     side of the inspector's PADDING box — ``rect.left + clientLeft`` and
#:     ``clientWidth``, what ``overflow-y: auto`` clips to — less
#:     ``clearance`` on each side;
#:   - with ``rows``, the ROW bound: for every other label whose box comes
#:     within ``clearance`` of this one's vertically, ``|dx| - clearance``.
#: Rows are judged on each label's box at its CAPPED title, as fitLabels
#: judges them before it cuts anything.
#:
#: THE CUT RULE, stated here independently of graph.js (plan §8.3). A title's
#: CHARACTERS are its grapheme clusters (``Intl.Segmenter``, grapheme
#: granularity), so an emoji ZWJ sequence or an astral letter counts as one
#: and is never split. ``cut(title, n)`` is the title itself if it has at
#: most ``n`` characters; otherwise its first ``n`` characters, with trailing
#: whitespace removed, then "…". The label's CUTS are ``cut(title, n)`` for
#: every ``n`` from 0 up to the cap or the title's length, whichever is
#: smaller, with duplicates dropped. Trimming makes ``cut(n)`` equal
#: ``cut(n + 1)`` whenever character ``n + 1`` is a space, and the next cut
#: that DIFFERS is the one a longer label would show.
#:
#: For each label it returns the text shown, its cuts, how many characters it
#: keeps, its measured length, and the next cut after the shown one, with ITS
#: length. That cut is set on the label, measured, and put back. Same element,
#: same font, same ``getComputedTextLength`` fitText uses, so every
#: comparison is exact. Nothing here reads graph.js: a mutation there cannot
#: move these slots or this rule.
_FIT_JS = """([clearance, cap, rows]) => {
    const svg = document.querySelector('.local-graph svg');
    const ctm = svg.getScreenCTM();
    const host = document.querySelector('.local-graph');
    const edge = host.getBoundingClientRect().left + host.clientLeft;
    const left = (edge - ctm.e) / ctm.a + clearance;
    const right = (edge + host.clientWidth - ctm.e) / ctm.a - clearance;
    const segmenter = new Intl.Segmenter(undefined, {granularity: 'grapheme'});
    const chars = (title) => Array.from(segmenter.segment(title), (s) => s.segment);
    const cutTo = (title, n) => {
        const all = chars(title);
        return all.length > n ? `${all.slice(0, n).join('').trimEnd()}…` : title;
    };
    const cutsOf = (title) => {
        const cuts = [];
        for (let n = 0; n <= Math.min(chars(title).length, cap); n += 1) {
            const cut = cutTo(title, n);
            if (cuts[cuts.length - 1] !== cut) cuts.push(cut);
        }
        return cuts;
    };
    const measure = (text, content) => {
        const shown = text.textContent;
        text.textContent = content;
        const length = text.getComputedTextLength();
        const box = text.getBBox();
        text.textContent = shown;
        return {length, box};
    };
    const labels = [...svg.querySelectorAll('.node > text')].map((text) => {
        const title = text.parentNode.querySelector('title').textContent;
        const {box} = measure(text, cutTo(title, cap));
        return {text, title, x: Number(text.getAttribute('x')),
                top: box.y, bottom: box.y + box.height,
                id: text.closest('[data-note-id]').getAttribute('data-note-id')};
    });
    return labels.map((label) => {
        let slot = 2 * Math.min(label.x - left, right - label.x);
        if (rows) {
            for (const other of labels) {
                const apart = other.bottom + clearance <= label.top
                    || label.bottom + clearance <= other.top;
                if (other !== label && !apart) {
                    slot = Math.min(slot, Math.abs(label.x - other.x) - clearance);
                }
            }
        }
        const shown = label.text.textContent;
        const cuts = cutsOf(label.title);
        const kept = chars(shown.endsWith('…') ? shown.slice(0, -1) : shown).length;
        const at = cuts.indexOf(shown);
        const longer = at >= 0 && at + 1 < cuts.length ? cuts[at + 1] : null;
        const longerWidth = longer === null ? null : measure(label.text, longer).length;
        return {id: label.id, title: label.title, shown, cuts, kept, slot,
                width: label.text.getComputedTextLength(), longer, longerWidth};
    });
}"""


def _fits(page: Any, *, rows: bool) -> list[dict[str, Any]]:
    """The oracle's verdict inputs for every drawn label (``_FIT_JS``)."""
    fits: list[dict[str, Any]] = page.evaluate(
        _FIT_JS, [_SPEC_LABEL_CLEARANCE, _SPEC_LABEL_MAX_CHARS, rows])
    return fits


def _fit_faults(fits: list[dict[str, Any]]) -> list[str]:
    """Every label that is not the LONGEST cut of its title fitting its slot.

    A label must be (a) one of its title's CUTS, as the oracle states the cut
    rule (``_FIT_JS``): never more than the cap, never a split character, no
    space before "…"; (b) no longer than its slot, unless it is the bare "…",
    fitText's floor; (c) the longest such cut: the next cut that differs
    from it, which is one more character or, one short of the whole title,
    the whole title, must NOT fit. So a title whose capped form fits must be
    shown whole (capped), and an over-cut label fails (c) even when every box
    check passes."""
    faults = []
    for fit in fits:
        shown, title = fit["shown"], fit["title"]
        if shown not in fit["cuts"]:
            faults.append(f"{shown!r} is not a cut of {title!r} at the cap")
        elif fit["kept"] > 0 and fit["width"] > fit["slot"] + _FIT_EPSILON:
            faults.append(f"{shown!r} ({fit['width']:.2f}) overruns its slot "
                          f"({fit['slot']:.2f})")
        elif fit["longer"] is not None and fit["longerWidth"] <= fit["slot"] - _FIT_EPSILON:
            faults.append(f"{shown!r} is over-cut: {fit['longer']!r} "
                          f"({fit['longerWidth']:.2f}) fits its slot ({fit['slot']:.2f})")
    return faults


def _assert_spec_constants() -> None:
    """graph.js ships the values the tests hold it to (see above)."""
    names = ("LABEL_CLEARANCE", "LABEL_MAX_CHARS", "MAX_LABELLED_NEIGHBOURS", "LABEL_GAP")
    shipped = tuple(_graph_js_constant(name) for name in names)
    spec = (_SPEC_LABEL_CLEARANCE, _SPEC_LABEL_MAX_CHARS, _SPEC_LABEL_THRESHOLD,
            _SPEC_LABEL_GAP)
    assert shipped == spec, (
        f"graph.js ships {', '.join(names)} = {shipped}, not the specified {spec}"
    )


class _SpecPin:
    """Whether the running test will pin graph.js's constants at teardown:
    set by ``spec_constants_pin`` for the length of each test it wraps."""

    armed = False


#: Fixture FUNCTION named ``_..._fixture`` and registered under its public
#: name, as in ``tests/ui_graph_harness.py``: a test module that imports it,
#: with a ``noqa`` for F401, registers it — autouse — for every test there.
@pytest.fixture(autouse=True, name="spec_constants_pin")
def _spec_constants_pin_fixture() -> Iterator[None]:
    """Pin graph.js's constants to the spec AFTER the test body: after every
    assertion it makes on its labels, and after its preconditions.

    A changed constant fails here as an ERROR at teardown, not a FAIL — still
    red, and still naming the constant. Where a label assertion caught the
    change first, the test is reported FAILED and this errors beside it."""
    _SpecPin.armed = True
    try:
        yield
    finally:
        _SpecPin.armed = False
    _assert_spec_constants()


def _assert_optimal_cuts(page: Any, context: str, *, rows: bool = True) -> list[dict[str, Any]]:
    """Every drawn label is the longest cut that fits the slot the SPEC gives
    it (``_fit_faults``) — rows included, for a ring whose labels show
    together. Returns the oracle's measurements for a caller's preconditions.

    Refuses to run unless ``spec_constants_pin`` wraps the test: the oracle
    holds graph.js to the spec's values, and that only means something if the
    test also checks graph.js ships them."""
    assert _SpecPin.armed, (
        "the oracle ran in a test that will not pin graph.js's constants: "
        "import _spec_constants_pin_fixture from tests.ui_graph_geometry"
    )
    fits = _fits(page, rows=rows)
    faults = _fit_faults(fits)
    assert faults == [], f"{context}: labels are not their longest fitting cut: {faults}"
    return fits


#: Every label on the canvas: whose it is, whether it is VISIBLE (a hidden
#: label still has a box), its box, and its rendered font size in px.
_LABELS_JS = """() => {
    const svg = document.querySelector('.local-graph svg');
    const scale = svg.getScreenCTM().a;
    return [...svg.querySelectorAll('text')].map((t) => {
        const r = t.getBoundingClientRect();
        return {
            id: t.closest('[data-note-id]').getAttribute('data-note-id'),
            root: t.closest('.node-root') !== null,
            visible: getComputedStyle(t).visibility === 'visible',
            box: [r.left, r.right, r.top, r.bottom],
            px: parseFloat(getComputedStyle(t).fontSize) * scale,
        };
    });
}"""

_INSPECTOR_BOX_JS = """() => {
    const r = document.querySelector('.local-graph').getBoundingClientRect();
    return [r.left, r.right];
}"""


def _intersections(labels: list[dict[str, Any]]) -> list[str]:
    shown = [lab for lab in labels if lab["visible"]]
    hits = []
    for i, a in enumerate(shown):
        for b in shown[i + 1:]:
            (al, ar, at, ab), (bl, br, bt, bb) = a["box"], b["box"]
            if al < br and bl < ar and at < bb and bt < ab:
                hits.append(f"{a['id'][-4:]} {[round(v) for v in a['box']]} meets "
                            f"{b['id'][-4:]} {[round(v) for v in b['box']]}")
    return hits


#: The measured lengths of ``cuts`` on one neighbour's label — set on it,
#: measured, and put back.
_CUT_LENGTHS_JS = """([id, cuts]) => {
    const text = [...document.querySelectorAll('.local-graph [data-note-id]')]
        .find((n) => n.getAttribute('data-note-id') === id).querySelector('text');
    const shown = text.textContent;
    const lengths = cuts.map((cut) => {
        text.textContent = cut;
        return text.getComputedTextLength();
    });
    text.textContent = shown;
    return lengths;
}"""

#: Every drawn label's text, in drawing order.
_LABEL_TEXTS_JS = (
    "() => [...document.querySelectorAll('.local-graph text')].map((t) => t.textContent)"
)

#: The observer's callback runs in the frame after layout; two frames settle it.
#: Settle BEFORE a resize as well as after: observe() queues a first callback
#: of its own, and a resize made while it is pending is refitted by it, so a
#: test that does not settle first passes with no resize observation at all.
_TWO_FRAMES_JS = (
    "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"
)


