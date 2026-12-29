"""One flag, every listing surface that can name a confidential document.

``tests/test_ui_tree_confidential.py`` proves the tree in isolation and
``tests/test_ui_routes_discovery.py`` proves the two rails in theirs. What
neither can prove is the property the ruling is actually about: that the three
surfaces **agree**. Before this gate existed the tree named every confidential
title while the rail beside it hid them, and each surface's own tests passed —
the defect lived precisely in the gap between two green modules.

So this module asserts the surfaces against each other, and pins the flag's
route from ``BRAIN_UI_SERVE_CONFIDENTIAL_TITLES`` to ``UiContext``.

All fixture data is synthetic.
"""
from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import psycopg
import pytest
from starlette.routing import Route
from starlette.testclient import TestClient

from brain.config import Config, ConfigError
from brain.search import hybrid_search
from brain.sensitivity import CONFIDENTIAL
from brain.ui import graph_payload
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.ui.jobs import JobRegistry
from brain.ui.server import build_context

from .conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

ORIGIN = "http://127.0.0.1:8765"
SEALED_TITLE = "Severance Terms"
SEALED_TAG = "sealed-topic"
OPEN_TITLE = "Vendor Shortlist"
OPEN_TAG = "vendors"
#: A third, ordinary document, linked to the open note. It exists so the
#: links rail still renders SOMETHING once the confidential neighbour is
#: withheld — without it that surface is empty under the strict flag and its
#: half of the ruling passes vacuously. (Measured: the anti-vacuity test
#: named ``/api/notes/{id_prefix}/links`` before this was added.)
OPEN_NEIGHBOUR_TITLE = "Budget Review"


def _make_doc(
    conn: psycopg.Connection[Any],
    *,
    embedder: Any,
    doc_id: str,
    title: str,
    vault_path: str,
    tags: list[str],
    sensitivity: str,
) -> str:
    """One browseable document AND its one chunk.

    THE CHUNK IS WHAT LETS SEARCH SEE IT (UI-01). Both legs of
    ``hybrid_search`` and ``compute_facets`` read ``FROM chunks``, so a corpus
    of bare ``documents`` rows matches no query at all, and ``/api/search``
    passed this module's assertions by returning nothing for either document.
    The chunk carries the document's content and a ``fake_embedder`` vector at
    the column's dimension. It may let further routes (related notes, say) name
    the sealed document; that is intended, and the gate then checks them too.
    """
    content = f"body of {title}"
    conn.execute(
        """
        INSERT INTO documents
          (id, title, content, content_hash, content_type, kind, vault_path,
           tags, draft, sent_at, sensitivity)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            doc_id,
            title,
            content,
            f"hash-{doc_id}",
            "note",
            "vault",
            vault_path,
            tags,
            False,
            datetime(2026, 3, 4, 12, 0, tzinfo=UTC),
            sensitivity,
        ),
    )
    conn.execute(
        "INSERT INTO chunks (document_id, chunk_index, content, embedding) "
        "VALUES (%s, 0, %s, %s)",
        (doc_id, content, embedder.embed([content], input_type="document")[0]),
    )
    return doc_id


@pytest.fixture
def corpus(test_db: psycopg.Connection[Any], fake_embedder: Any) -> dict[str, str]:
    """One ordinary note and one confidential note, both browseable.

    The confidential note carries a tag NO other document carries, so every
    gated surface can reach it in its own way: as a tree leaf, as a recent row,
    as a tag name in the index and its facet dropdown, as the sole row of its
    tag page, and — via the edges below — as a neighbour on the open note's
    links rail.

    THE EDGES ARE PART OF THE FIXTURE, not of one test. ``/api/notes/{id}/links``
    can only be *observed* to leak if the confidential document is somebody's
    neighbour, and a surface that cannot leak in the fixture is a surface this
    module silently stops covering. Both directions plus a derived edge, because
    the route projects three separate queries.
    """
    ids = {
        "open": _make_doc(
            test_db,
            embedder=fake_embedder,
            doc_id="b2222222-0000-4000-8000-000000000001",
            title=OPEN_TITLE,
            vault_path="projects/vendor-shortlist.md",
            tags=[OPEN_TAG],
            sensitivity="normal",
        ),
        "sealed": _make_doc(
            test_db,
            embedder=fake_embedder,
            doc_id="b2222222-0000-4000-8000-000000000002",
            title=SEALED_TITLE,
            vault_path="projects/severance-terms.md",
            tags=[SEALED_TAG],
            sensitivity=CONFIDENTIAL,
        ),
    }
    ids["neighbour"] = _make_doc(
        test_db,
        embedder=fake_embedder,
        doc_id="b2222222-0000-4000-8000-000000000003",
        title=OPEN_NEIGHBOUR_TITLE,
        vault_path="projects/budget-review.md",
        tags=[OPEN_TAG],
        sensitivity="normal",
    )
    for src_id, dst_id, text in (
        (ids["open"], ids["sealed"], f"[[{SEALED_TITLE}]]"),
        (ids["sealed"], ids["open"], f"[[{OPEN_TITLE}]]"),
        (ids["open"], ids["neighbour"], f"[[{OPEN_NEIGHBOUR_TITLE}]]"),
        (ids["neighbour"], ids["open"], f"[[{OPEN_TITLE}]]"),
    ):
        test_db.execute(
            "INSERT INTO links (src_document_id, dst_document_id, link_text, "
            "link_kind, display_text) VALUES (%s, %s, %s, %s, %s)",
            (src_id, dst_id, text, "wiki", None),
        )
    lo, hi = sorted((ids["open"], ids["sealed"]))
    test_db.execute(
        "INSERT INTO derived_links (src_document_id, dst_document_id, rule, "
        "evidence, weight) VALUES (%s, %s, %s, %s::jsonb, %s)",
        (lo, hi, "shared_thread", "{}", 0.5),
    )
    return ids


def _client(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
    *,
    serve_confidential_titles: bool,
) -> TestClient:
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)

    @contextlib.contextmanager
    def conn_factory() -> Any:
        yield test_db

    context = UiContext(
        cfg=Config(
            database_url="postgresql://unused/in/these/tests",
            vault_path=vault,
            embedder="none",
        ),
        conn_factory=conn_factory,
        embedder=fake_embedder,
        # The REAL search, so ``/api/search``'s result rows are checked and not
        # only its facets (UI-01). A stub returning ``[]`` made the search half
        # of every assertion here vacuous.
        search_fn=hybrid_search,
        allowed_origin=ORIGIN,
        logging_enabled=False,
        serve_confidential_titles=serve_confidential_titles,
        jobs=_SEALED_JOBS,
    )
    return TestClient(create_app(context), base_url=ORIGIN)


def _finished_paste_of_the_sealed_document() -> tuple[JobRegistry, str]:
    """A registry holding one finished ingest whose result names the sealed doc.

    So both job routes are asked about a job that CAN name it (RM-10): an empty
    registry would make their half of every assertion here vacuous. A job id is
    not a capability (``/api/jobs`` lists every retained id), so
    ``/api/jobs/{job_id}`` is an unprompted surface like any other, and the
    routes' lens must withhold the title. Built once, so its id is fixed.
    """
    registry = JobRegistry(
        clock=lambda: datetime.now(UTC),
        max_queued=4,
        retain=50,
        retain_for=timedelta(hours=1),
    )
    job = registry.submit(
        "ingest.paste",
        lambda handle: {
            "outcome": "skipped",
            "title": SEALED_TITLE,
            "document_id": "0f0e0d0c-0b0a-4908-8706-050403020100",
            "vault_path": "_ingested/manual/severance-terms.md",
            "sensitivity": CONFIDENTIAL,
        },
    )
    assert registry.run_next()
    return registry, job.id


_SEALED_JOBS, _SEALED_JOB_ID = _finished_paste_of_the_sealed_document()


#: How to *call* each GET route — path-parameter values only, plus a query
#: string where one is required. Hand-maintained, and that is safe in a way the
#: old roster was not: this map says how to reach a route, never whether the
#: route is allowed to leak. A route added without an entry here raises
#: :class:`_UncoveredRoute` rather than being skipped, so the failure mode of
#: forgetting is a red test naming the route, not a silent gap.
_PATH_ARGS_FIXED = {"tag": SEALED_TAG, "job_id": _SEALED_JOB_ID}
#: ``q=body`` because every fixture document's content is ``body of {title}``,
#: so the one query matches the ordinary document AND the sealed one: the
#: anti-vacuity test sees the ordinary title on the search route, and the gate
#: sees whether the sealed title comes back.
#: ``depth=3`` on the rooted graph (PR-S): 3 is the deepest traversal, so the
#: gate sees the reach the Graph tab and the rail's card can ask for. (A bare
#: request is depth 1 of the same shape since PR-U retired the ring's.)
_QUERY_STRINGS = {
    "/api/search": "q=body",
    "/api/notes/{id_prefix}/graph": "depth=3",
}

#: Routes that may name a confidential document, with the ruling for each.
#: The only hand-maintained EXEMPTION here (``_KNOWN_GATED`` below is also
#: hand-maintained, but it only ever tightens). Kept short on purpose, and it
#: fails closed: a new leaking route is in neither this set nor the exempt path,
#: so it lands in the discovered gated set and must hide.
#:
#: - ``/api/notes/{id_prefix}`` — PROMPTED, and it is the document itself. A
#:   reader who opened a note by id is not being *told* it exists.
#:
#: ``/api/search`` WAS HERE, AND THE RULING WAS REVERSED ON 2026-12-02 (UI-01).
#: It was exempt as "PROMPTED: the reader typed a query", gated only on
#: ``serve_confidential_bodies``, so on a loopback bind a search named a
#: confidential title that every listing beside it hid. The owner reversed
#: that: search hides confidential titles exactly as the listings do. It now
#: sits in ``_KNOWN_GATED`` below and answers to every assertion here.
_PROMPTED = frozenset({"/api/notes/{id_prefix}"})

#: The surfaces this module was written to cover. NOT the roster — the roster is
#: discovered below — but a floor under it: if a refactor stops one of these
#: from being able to name the confidential document at all, the discovered set
#: shrinks and every assertion over it gets weaker while staying green. This
#: turns that into a failure. Its four original entries were the entire roster
#: before ``/api/facets`` and the links rail were found to leak; both were
#: unprompted listing surfaces the hand-maintained list simply did not contain.
_KNOWN_GATED = frozenset(
    {
        "/api/tree",
        "/api/recent",
        "/api/tags",
        "/api/tags/{tag}",
        "/api/facets",
        "/api/notes/{id_prefix}/links",
        # UI-01 (2026-12-02): moved here from _PROMPTED. A search result names
        # its document, so a confidential hit is a listing like any other.
        "/api/search",
        # PR-S (U2-02): the Graph tab's two listing routes. The whole-corpus
        # graph lists every gated document with its tags; the rooted graph
        # lists the root's neighbourhood up to depth 3.
        "/api/graph",
        "/api/notes/{id_prefix}/graph",
        # FT-02 can name partners outside the drawing in diagnostics and ranked links.
        "/api/graph/workbench",
    }
)


class _UncoveredRoute(Exception):
    """A GET route this module does not know how to call.

    Raised rather than skipped. The defect this whole module exists to close was
    a surface nobody had listed; a discovery pass that quietly ignored what it
    could not construct would reproduce it exactly.
    """


def _get_paths(client: TestClient) -> list[str]:
    """Every distinct GET route template on the real application."""
    seen: list[str] = []
    for route in client.app.routes:  # type: ignore[attr-defined]
        if not isinstance(route, Route) or "GET" not in (route.methods or set()):
            continue
        if route.path not in seen:
            seen.append(route.path)
    return seen


def _url_for(path: str, *, open_id: str) -> str:
    args = {**_PATH_ARGS_FIXED, "id_prefix": open_id}
    url = path
    for name in re.findall(r"{([^}:]+)", path):
        if name not in args:
            raise _UncoveredRoute(
                f"GET {path} takes a path parameter {name!r} this module cannot "
                "supply, so it was never requested and its confidentiality was "
                "never checked. Add a value to _PATH_ARGS_FIXED (or to _url_for "
                "if it must vary), then decide whether the route belongs in "
                "_PROMPTED."
            )
        url = url.replace("{" + name + "}", str(args[name]))
    query = _QUERY_STRINGS.get(path)
    return f"{url}?{query}" if query else url


@contextlib.contextmanager
def _listing_url(client: TestClient, url: str, *, open_id: str) -> Iterator[str]:
    if url != "/api/graph/workbench":
        yield url
        return

    # The open note has two ordinary links even with confidential titles hidden.
    # Force a cut for this request pair only. Resolve the position independently
    # in each visibility policy, exactly as the browser does.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(graph_payload, "GLOBAL_EDGE_CAP", 1)
        drawing = client.get("/api/graph?derived=all")
        assert drawing.status_code == 200, drawing.text
        payload = drawing.json()
        assert payload["truncated_edges"] > 0
        selected = [node["id"] for node in payload["nodes"]].index(open_id)
        query = urlencode(
            {
                "revision": payload["revision"],
                "selected": str(selected),
                "lens": "evidence",
                "show_unconnected": "1",
            }
        )
        yield f"{url}?{query}"


def _names_the_sealed_document(
    client: TestClient, path: str, *, open_id: str
) -> bool:
    """Does this route put the confidential title or its tag on screen?

    MEASURED FROM THE RESPONSE BODY, which is what makes the roster discovered
    rather than declared. The old version of this module asked four named routes
    four bespoke questions ("is the title among the tree's leaves", "among the
    recent rows"), so a fifth surface was invisible to it by construction. A
    substring test over the raw payload asks the only question the reader cares
    about — did these bytes name it — and asks it of every route equally,
    including routes added after this was written.

    Deliberately not JSON-shape-aware: a leak in a key nobody anticipated is
    still a leak, and shape-awareness is precisely how the previous roster
    limited itself to what it already knew.
    """
    url = _url_for(path, open_id=open_id)
    with _listing_url(client, url, open_id=open_id) as target:
        response = client.get(target)
    # A 404 ``tag_not_found`` ON THE TAG PAGE IS THE HIDING (UI-08). Since
    # 2026-12-02 a tag no listable document carries is a 404, decided on the
    # same lensed query the 200 uses, so under the strict lens the sealed tag's
    # page answers exactly as a tag that does not exist. That answer names
    # nothing, by construction; every other non-200 still fails below.
    if (
        path == "/api/tags/{tag}"
        and response.status_code == 404
        and response.json().get("error", {}).get("code") == "tag_not_found"
    ):
        return False
    assert response.status_code == 200, f"{path}: {response.status_code} {response.text}"
    # A MARKER THE CALLER PUT IN THE URL IS NOT A DISCLOSURE. ``/api/tags/{tag}``
    # echoes the canonical tag it was asked for, so scanning its body for the
    # sealed TAG reports a leak on a response that correctly returned no
    # documents. Measured: that false positive is what this subtraction fixes,
    # and the sealed TITLE is still scanned for on that route — the half that
    # can actually leak.
    disclosed = {m for m in (SEALED_TITLE, SEALED_TAG) if m not in url}
    return any(marker in response.text for marker in disclosed)


def _names_the_open_document(
    client: TestClient, path: str, *, open_id: str
) -> bool:
    """The same measurement, for the ORDINARY document.

    ``{tag}`` is swapped to the open tag so the tag page is asked about the
    document it can actually return; every other route is corpus-wide or keyed
    on the open note already.
    """
    url = _url_for(path.replace("{tag}", OPEN_TAG), open_id=open_id)
    with _listing_url(client, url, open_id=open_id) as target:
        response = client.get(target)
    assert response.status_code == 200, f"{path}: {response.text}"
    ordinary = (OPEN_TITLE, OPEN_TAG, OPEN_NEIGHBOUR_TITLE)
    return any(marker in response.text for marker in ordinary)


def _surfaces(client: TestClient, *, open_id: str) -> dict[str, bool]:
    """Per non-prompted GET route: does it reveal the confidential document?

    Keyed by route template so a disagreement is reported as *which* surface
    disagreed rather than as a bare False.
    """
    return {
        path: _names_the_sealed_document(client, path, open_id=open_id)
        for path in _get_paths(client)
        if path not in _PROMPTED
    }


def test_every_unprompted_surface_hides_it_or_none_of_them_do(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
    corpus: dict[str, str],
) -> None:
    """THE ruling, as one assertion: no surface may differ from its neighbours.

    Both settings are exercised in one test on purpose — the claim is not "they
    hide" or "they show" but "they agree", and a single-setting test cannot
    express that. A surface left gated on ``serve_confidential_bodies`` shows up
    here as a ``True`` among ``False``s in the strict half.

    The permissive half is what keeps the strict half honest: without it, a
    surface that hard-coded "always hide" would pass the strict assertion and
    the flag would look consulted while being ignored. It is also where the
    roster comes from — see ``gated`` below.
    """
    open_id = corpus["open"]
    hiding = _surfaces(
        _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=False),
        open_id=open_id,
    )
    naming = _surfaces(
        _client(test_db, tmp_path, fake_embedder, serve_confidential_titles=True),
        open_id=open_id,
    )

    # THE ROSTER, DISCOVERED: every non-prompted route that CAN name the
    # confidential document, according to the route itself when permitted to.
    gated = {path for path, named in naming.items() if named}

    assert gated >= _KNOWN_GATED, (
        f"a surface that used to be able to name the confidential document no "
        f"longer can, so the assertions below silently stopped covering it: "
        f"{sorted(_KNOWN_GATED - gated)}"
    )
    assert all(hiding[path] is False for path in gated), (
        f"a gated listing surface named a confidential document while its "
        f"neighbours hid it: {sorted(p for p in gated if hiding[p])}"
    )
    # And the class, not just the roster: ANY non-prompted route, including one
    # added after this was written and absent from _KNOWN_GATED, must hide.
    assert hiding == dict.fromkeys(hiding, False), (
        f"an unprompted route named the confidential document or its tag: "
        f"{sorted(p for p, named in hiding.items() if named)}"
    )


def test_the_route_table_is_fully_covered(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
    corpus: dict[str, str],
) -> None:
    """Every GET route is either exercised above or explicitly exempt.

    The failure this module exists to close was a surface nobody had listed. A
    discovery pass is only worth more than a list if *not being reachable* is
    itself an error, so this asserts the partition is total: prompted, or
    requested and checked. A new route with an unfamiliar path parameter raises
    :class:`_UncoveredRoute` out of ``_url_for`` and lands here by name.
    """
    client = _client(
        test_db, tmp_path, fake_embedder, serve_confidential_titles=False
    )
    paths = set(_get_paths(client))

    # THE ONE HATCH THE DISCOVERY CANNOT SEE. A route already in _KNOWN_GATED
    # cannot be silenced by exempting it — dropping it from ``_surfaces`` makes
    # ``gated >= _KNOWN_GATED`` fail (MEASURED: mutation M14). A route that never
    # entered _KNOWN_GATED can be, by adding it straight here. That is a ruling,
    # so it is made loud: bump this number in the same edit and write the reason
    # into _PROMPTED's docstring above.
    assert len(_PROMPTED) == 1, (
        f"the prompted-exemption list changed size. Each entry silences a route "
        f"for every assertion in this module, so each needs a written ruling: "
        f"{sorted(_PROMPTED)}"
    )
    assert paths >= _PROMPTED, (
        f"_PROMPTED exempts routes that no longer exist, so the exemption is "
        f"protecting nothing and hiding nothing: {sorted(_PROMPTED - paths)}"
    )
    assert paths >= _KNOWN_GATED, (
        f"_KNOWN_GATED names routes that no longer exist: "
        f"{sorted(_KNOWN_GATED - paths)}"
    )
    checked = set(_surfaces(client, open_id=corpus["open"]))
    assert checked | _PROMPTED == paths, (
        f"GET routes neither requested nor exempted: "
        f"{sorted(paths - checked - _PROMPTED)}"
    )


def test_an_unknown_path_parameter_is_loud(corpus: dict[str, str]) -> None:
    """Omission fails; it does not skip.

    ``_url_for`` is the one place a future route can fall out of this module's
    coverage, and it is the place the previous roster's failure mode lived: a
    surface nobody listed was simply not asked about. Pinned as its own test
    because it is a guard whose absence is invisible — every other assertion
    here stays green when a route is quietly not requested.
    """
    with pytest.raises(_UncoveredRoute, match="slug"):
        _url_for("/api/things/{slug}", open_id=corpus["open"])


def test_the_ordinary_document_reaches_every_surface_either_way(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
    corpus: dict[str, str],
) -> None:
    """Anti-vacuity for the test above.

    Every assertion up there is about ONE document's presence or absence. If the
    fixture, the routes, or the app wiring were broken such that these surfaces
    returned nothing at all, the strict half would pass and the permissive half
    would fail with a message pointing at confidentiality — which is the wrong
    diagnosis. This test makes "the surfaces work" a separate claim.
    """
    client = _client(
        test_db, tmp_path, fake_embedder, serve_confidential_titles=False
    )
    blank = sorted(
        path
        for path in _KNOWN_GATED
        if not _names_the_open_document(client, path, open_id=corpus["open"])
    )

    assert not blank, (
        f"these surfaces rendered neither the ordinary title nor its tag, so "
        f"their half of the confidentiality assertions passes vacuously: "
        f"{blank}"
    )


def test_health_reports_both_gates_separately(
    test_db: psycopg.Connection[Any],
    tmp_path: Path,
    fake_embedder: Any,
) -> None:
    """A client must be able to tell the two flags apart.

    They now differ in default and in meaning, so reporting only
    ``serve_confidential_bodies`` would let a client conclude the wrong thing
    about what the tree contains. The values are asserted as a pair, and they
    are DIFFERENT here, so a payload that echoed one key into both would fail.
    """
    payload = _client(
        test_db, tmp_path, fake_embedder, serve_confidential_titles=False
    ).get("/api/health").json()

    assert payload["serve_confidential_bodies"] is True
    assert payload["serve_confidential_titles"] is False


# ------------------------------------------------------------------ config --


def _cfg(**kwargs: Any) -> Config:
    return Config(database_url=TEST_DATABASE_URL, embedder="none", **kwargs)


@pytest.mark.parametrize("flag", [True, False])
def test_build_context_carries_the_config_flag_through(flag: bool) -> None:
    """``cfg.ui_serve_confidential_titles`` reaches ``UiContext``, both values.

    Parametrised over both because a ``build_context`` that hard-coded either
    constant would satisfy a single-value test.
    """
    context = build_context(
        _cfg(ui_serve_confidential_titles=flag),
        host="127.0.0.1",
        port=8765,
        read_only=False,
        token="t",
        include_confidential=False,
        embedder=None,
    )
    assert context.serve_confidential_titles is flag


def test_the_titles_gate_is_not_opened_by_loopback_or_include_confidential() -> None:
    """The two flags are independent, which is the substance of "separate".

    ``serve_confidential_bodies`` is ``loopback or include_confidential`` and is
    True here on both counts. If ``serve_confidential_titles`` were quietly
    ``or``-ed with either — the obvious "helpful" edit — this fails. That edit
    would also make the documented default (hide) unreachable in the only
    configuration anyone runs, since ``brain ui`` binds loopback by default.
    """
    context = build_context(
        _cfg(ui_serve_confidential_titles=False),
        host="127.0.0.1",  # loopback
        port=8765,
        read_only=False,
        token="t",
        include_confidential=True,  # and the explicit opt-in
        embedder=None,
    )
    assert context.serve_confidential_bodies is True
    assert context.serve_confidential_titles is False


def test_the_env_var_parses_tri_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unset -> hide; a recognised token -> that value; anything else -> error.

    The error branch matters more than usual here. A silently-ignored typo in a
    flag whose default is "hide" is invisible: the operator sets
    ``BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=ture``, sees a tree with no
    confidential notes, and concludes there are none.
    """
    monkeypatch.delenv("BRAIN_UI_SERVE_CONFIDENTIAL_TITLES", raising=False)
    assert Config._load_field_dict(require_db=False)[
        "ui_serve_confidential_titles"
    ] is False

    for token in ("1", "true", "YES", "on"):
        monkeypatch.setenv("BRAIN_UI_SERVE_CONFIDENTIAL_TITLES", token)
        assert Config._load_field_dict(require_db=False)[
            "ui_serve_confidential_titles"
        ] is True, token

    for token in ("0", "false", "NO", "off", ""):
        monkeypatch.setenv("BRAIN_UI_SERVE_CONFIDENTIAL_TITLES", token)
        assert Config._load_field_dict(require_db=False)[
            "ui_serve_confidential_titles"
        ] is False, token

    monkeypatch.setenv("BRAIN_UI_SERVE_CONFIDENTIAL_TITLES", "ture")
    with pytest.raises(ConfigError, match="BRAIN_UI_SERVE_CONFIDENTIAL_TITLES"):
        Config._load_field_dict(require_db=False)
