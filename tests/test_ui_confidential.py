"""Option B: confidential bodies are withheld on a non-loopback bind.

**Withholding must be TOTAL.** The body route looking correct in isolation is
what makes partial withholding easy to ship, so this module enumerates every
path document text can reach a response and tests each one with a confidential
document:

===================================  ==========================================
Path                                 Covered by
===================================  ==========================================
``GET /api/notes`` → ``body``        ``test_body_is_withheld``
``GET /api/notes`` → ``html``        ``test_rendered_html_is_withheld``
``GET /api/notes`` → ``summary``     ``test_summary_is_withheld`` — the trap:
                                     ``documents.summary`` is LLM-generated
                                     FROM the body
``GET /api/notes`` → ``body_hash``   ``test_body_hash_is_not_emitted``
``GET /api/notes`` → ``headings``    ``test_headings_are_withheld`` — section
                                     titles are body-derived, so a TOC leaks
                                     the document's structure. Paired with
                                     ``test_headings_are_produced_at_all_for_this_body``,
                                     which asserts the premise so the guard
                                     test cannot pass vacuously
``GET /api/search`` → ``snippet``    ``test_confidential_document_is_excluded_from_search``
                                     — the row is dropped from the match set,
                                     so there is no snippet to redact. Since
                                     UI-01 search follows the TITLES flag too:
                                     ``test_search_returns_a_confidential_hit_only_when_both_flags_allow_it``
                                     runs the four flag combinations, and only
                                     titles-on with bodies-on returns the row.
                                     ``test_snippet_redaction_survives_as_defence_in_depth``
                                     proves the second layer separately, by
                                     calling ``_redact`` on a search that
                                     deliberately skips the exclusion.
                                     ``test_facet_counts_do_not_reveal_excluded_documents``
                                     closes the same oracle through the facet
                                     counts
``GET /api/search`` → ``summary``    ``test_redaction_drops_a_summary_key_…``
                                     — a *forward* guard: the projection has no
                                     ``summary`` key yet, and the companion
                                     ``…_is_a_no_op_against_todays_projection``
                                     is what will tell you when that changes
``PUT /api/notes``                   ``test_withheld_note_cannot_be_edited``
titles / tree / metadata             ``test_title_and_tier_stay_visible`` —
                                     deliberately NOT withheld on the note
                                     route. A search result's title is a
                                     listing, and follows the titles flag
                                     (UI-01; see above)
===================================  ==========================================

The response *shape* matches MCP ``brain_show`` (``withheld`` + ``sensitivity``
keys, present only on the withheld path) so a client handles one vocabulary
across both surfaces.
"""
from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import psycopg
import pytest
from starlette.testclient import TestClient

from brain.config import Config
from brain.search import hybrid_search
from brain.sensitivity import CONFIDENTIAL
from brain.ui.app import create_app
from brain.ui.context import UiContext
from brain.vault import init_vault
from brain.vault.note_builder import create_vault_note

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

ORIGIN = "http://127.0.0.1:8765"
SECRET_PHRASE = "quarterly severance envelope"
SUMMARY_TEXT = "A summary derived from the confidential body."

#: Heading TEXT is itself confidential — a table of contents beside a withheld
#: body hands out the document's structure and its section names. These live in
#: their own fixture (``confidential_with_headings``) rather than in
#: ``confidential_id``, whose body has no headings at all: see that fixture's
#: docstring for why reusing it would make the withholding test vacuous.
SECRET_HEADING_ONE = "Severance Envelope Schedule"
SECRET_HEADING_TWO = "Retention Bonus Tiers"


@pytest.fixture
def ui_cfg(tmp_path: Path) -> Config:
    vault = tmp_path / "vault"
    vault.mkdir()
    init_vault(vault)
    return Config(
        database_url="postgresql://unused/in/these/tests",
        vault_path=vault,
        embedder="none",
    )


@pytest.fixture
def confidential_id(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any
) -> str:
    """One confidential note whose body contains a phrase we can grep for."""
    doc_id = create_vault_note(
        test_db,
        cfg=ui_cfg,
        vault_path=ui_cfg.vault_path,
        title="Compensation Review",
        body=f"Notes on the {SECRET_PHRASE} for next quarter.\n",
        tags=["hr"],
        template="note",
        folder="projects",
        embedder=fake_embedder,
    )
    # Mark it confidential, and give it a summary — a summary that is null makes
    # test_summary_is_withheld pass vacuously.
    test_db.execute(
        "UPDATE documents SET sensitivity=%s, summary=%s WHERE id=%s",
        (CONFIDENTIAL, SUMMARY_TEXT, doc_id),
    )
    return doc_id


@pytest.fixture
def confidential_with_headings(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any
) -> str:
    """A confidential note whose body carries REAL headings.

    Deliberately **separate from** ``confidential_id``, and the separation is
    the whole point. That fixture's body is a single unheaded sentence, so a
    withholding test written against it would assert ``"headings" not in
    payload`` on a document that produces **no headings either way** — it would
    pass whether or not the guard exists, and moving the emission above the
    early return would not redden it. That is the same vacuity the
    ``SUMMARY_TEXT`` comment already guards against for ``summary``.

    TWO headings, at different levels, so the paired test also pins the order
    and depth rather than merely the count. Neither matches ``title``, so
    ``strip_redundant_title_heading`` leaves both in place — a heading equal to
    the title would be stripped before rendering and silently reduce this to a
    one-heading fixture.
    """
    doc_id = create_vault_note(
        test_db,
        cfg=ui_cfg,
        vault_path=ui_cfg.vault_path,
        title="Retention Plan",
        body=(
            f"## {SECRET_HEADING_ONE}\n\nPhased over three quarters.\n\n"
            f"### {SECRET_HEADING_TWO}\n\nBanded by level.\n"
        ),
        tags=["hr"],
        template="note",
        folder="projects",
        embedder=fake_embedder,
    )
    test_db.execute(
        "UPDATE documents SET sensitivity=%s WHERE id=%s", (CONFIDENTIAL, doc_id)
    )
    return doc_id


def _client(
    test_db: psycopg.Connection,
    cfg: Config,
    embedder: Any,
    *,
    serve_confidential: bool,
    serve_titles: bool = False,
    search_fn: Any = hybrid_search,
) -> TestClient:
    """``serve_titles`` defaults False, as ``UiContext`` does (fail closed)."""

    @contextlib.contextmanager
    def conn_factory() -> Any:
        yield test_db

    context = UiContext(
        cfg=cfg,
        conn_factory=conn_factory,
        embedder=embedder,
        search_fn=search_fn,
        allowed_origin=ORIGIN,
        serve_confidential_bodies=serve_confidential,
        serve_confidential_titles=serve_titles,
    )
    return TestClient(create_app(context), base_url=ORIGIN)


@pytest.fixture
def withholding(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any
) -> TestClient:
    """A server that behaves as if bound to a non-loopback address."""
    return _client(test_db, ui_cfg, fake_embedder, serve_confidential=False)


@pytest.fixture
def serving(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any
) -> TestClient:
    """A loopback-equivalent server: confidential bodies are served."""
    return _client(test_db, ui_cfg, fake_embedder, serve_confidential=True)


# --------------------------------------------------------------- withheld ---


def test_body_is_withheld(withholding: TestClient, confidential_id: str) -> None:
    payload = withholding.get(f"/api/notes/{confidential_id}").json()
    assert payload["body"] is None
    assert SECRET_PHRASE not in str(payload)


def test_rendered_html_is_withheld(
    withholding: TestClient, confidential_id: str
) -> None:
    payload = withholding.get(f"/api/notes/{confidential_id}").json()
    assert payload["html"] == ""


def test_summary_is_withheld(
    withholding: TestClient, confidential_id: str
) -> None:
    """The trap. ``summary`` is LLM-written FROM the body.

    Returning it beside a withheld body hands out a précis of exactly the
    content being protected. The fixture gives the document a real summary, so
    this cannot pass vacuously.
    """
    payload = withholding.get(f"/api/notes/{confidential_id}").json()
    assert "summary" not in payload
    assert SUMMARY_TEXT not in str(payload)


def test_body_hash_is_not_emitted(
    withholding: TestClient, confidential_id: str
) -> None:
    """A hash of withheld content is both useless and a weak oracle."""
    payload = withholding.get(f"/api/notes/{confidential_id}").json()
    assert "body_hash" not in payload
    assert "metadata_hash" not in payload


def test_headings_are_produced_at_all_for_this_body(
    serving: TestClient, confidential_with_headings: str
) -> None:
    """The PREMISE for ``test_headings_are_withheld``, asserted not assumed.

    Without this, "the withheld payload has no headings" is ambiguous: it reads
    identically whether the guard works or whether the document simply has no
    headings to emit. Serving the very same document proves there was something
    to leak, which is what converts the assertion below into evidence.
    """
    payload = serving.get(f"/api/notes/{confidential_with_headings}").json()
    assert [h["text"] for h in payload["headings"]] == [
        SECRET_HEADING_ONE,
        SECRET_HEADING_TWO,
    ]
    assert [h["level"] for h in payload["headings"]] == [2, 3]


def test_headings_are_withheld(
    withholding: TestClient, confidential_with_headings: str
) -> None:
    """Section titles are derived from the body, so they go with it.

    A table of contents beside a withheld body hands out the confidential
    document's structure and the names of its sections — the same reasoning
    that already withholds ``summary``, ``html`` and ``body_hash``. The guard
    is structural: ``read_note`` returns inside ``if withheld:`` *before*
    ``payload["headings"]`` is ever assigned.

    Key ABSENCE, not an empty list, matching the invariant ``body`` already
    holds on this branch: a client must never be able to confuse "not sent"
    with "this document has no sections".
    """
    payload = withholding.get(f"/api/notes/{confidential_with_headings}").json()
    assert "headings" not in payload
    # Defence in depth: the key could go while the text leaked through some
    # other field. Both headings are checked against the WHOLE payload.
    assert SECRET_HEADING_ONE not in str(payload)
    assert SECRET_HEADING_TWO not in str(payload)


def test_withheld_shape_matches_mcp_vocabulary(
    withholding: TestClient, confidential_id: str
) -> None:
    """Same keys as MCP ``brain_show`` so a client handles ONE spelling."""
    payload = withholding.get(f"/api/notes/{confidential_id}").json()
    assert payload["sensitivity"] == CONFIDENTIAL
    assert payload["withheld"].startswith("body withheld: sensitivity=confidential")


def test_confidential_document_is_excluded_from_search(
    withholding: TestClient, confidential_id: str
) -> None:
    """The match-membership oracle — the sharpest leak of the set.

    Redacting the snippet is not enough on its own. If the row still appeared,
    an attacker could reconstruct the withheld body a word at a time by issuing
    queries and watching which ones surface it: membership in a result set is
    itself derived from the content. Only excluding the row closes that.

    Nothing is lost — the tree still lists the note by title, so "you can see it
    exists" is preserved where it belongs.
    """
    payload = withholding.get("/api/search?q=severance").json()
    assert confidential_id not in {r["id"] for r in payload["results"]}
    assert SECRET_PHRASE not in str(payload)


def test_facet_counts_do_not_reveal_excluded_documents(
    withholding: TestClient, confidential_id: str
) -> None:
    """The oracle by another route.

    A facet count computed over a match set that includes what the results
    exclude would report the exact number of confidential hits.
    """
    payload = withholding.get("/api/search?q=severance").json()
    facets = payload.get("facets") or {}
    for buckets in facets.values():
        if not isinstance(buckets, list):
            continue
        for bucket in buckets:
            if bucket.get("value") == "hr":
                raise AssertionError(
                    "a facet bucket counts the excluded confidential document"
                )


def test_snippet_redaction_survives_as_defence_in_depth(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str,
) -> None:
    """Belt-and-braces: if the sensitivity filter is bypassed, redaction holds.

    Exercises ``_redact`` directly against a search that deliberately does NOT
    apply the exclusion, so the second layer is proven rather than assumed —
    the first layer passing would otherwise hide a broken second one forever.
    """
    from brain.ui.routes_search import _redact

    payload = {"id": confidential_id, "snippet": SECRET_PHRASE}
    redacted = _redact(payload, {confidential_id})
    assert redacted["snippet"] == ""
    assert redacted["withheld"] is True


def test_redaction_drops_a_summary_key_if_the_projection_ever_adds_one() -> None:
    """The forward-looking half of the redactor: a body-derived *summary*.

    ``search_result_payload`` does not emit ``summary`` today, so this cannot be
    driven through the endpoint — which is precisely the point. The payload is
    injected directly, standing in for the one-line projection change that would
    otherwise ship an LLM-written condensation of the body under
    ``withheld: True``. Delete the ``payload.pop("summary", None)`` line and this
    goes red at the ``"summary" not in`` assertion.

    Its companion below pins the no-op claim: today's real projection has no
    ``summary`` key, so if that ever changes, one of these two tests speaks up.
    """
    from brain.ui.routes_search import _redact

    payload = {
        "id": "confidential-doc",
        "snippet": SECRET_PHRASE,
        "summary": f"A précis mentioning {SECRET_PHRASE}.",
    }

    redacted = _redact(payload, {"confidential-doc"})

    assert "summary" not in redacted, (
        "a body-derived summary shipped alongside withheld: True"
    )
    assert SECRET_PHRASE not in repr(redacted), redacted
    assert redacted["withheld"] is True


def test_a_non_confidential_hit_keeps_its_summary_untouched() -> None:
    """The drop is scoped to redacted ids — it must not blank normal results."""
    from brain.ui.routes_search import _redact

    payload = {"id": "not-confidential", "snippet": "s", "summary": "keep me"}

    assert _redact(payload, {"some-other-id"})["summary"] == "keep me"


def test_the_summary_drop_is_a_no_op_against_todays_projection() -> None:
    """Pins *why* the drop is currently unobservable through the endpoint.

    If ``search_result_payload`` gains a ``summary`` key this goes red, which is
    the signal to convert the test above from an injected payload into a real
    end-to-end assertion rather than to relax this one.
    """
    from brain.ui.schemas import search_result_payload

    class _Result:
        document_id = "d"
        title = "t"
        source_kind = "manual"
        snippet = "s"
        score = 1.0
        content_type = "note"
        tags: list[str] = []
        summary = "a body-derived précis"
        # ``recency_ts`` is required, not optional padding, and it is here
        # because the 2026-09-02 master merge is what made it required. This
        # stub was authored on ``master`` against a projection with no ``date``
        # key; ``feat/wiki-to-ui-consolidation`` added ``"date":
        # result_date(result)``, and ``result_date`` reads ``recency_ts`` by
        # DIRECT attribute access on purpose (see its comment) so that a rename
        # breaks loudly instead of rendering every ledger row as "-". Merging
        # the two produced master's stub against the branch's projection, and
        # the test failed on the missing attribute rather than on the claim it
        # exists to make. ``None`` rather than a datetime: it is the value that
        # keeps this test about the ``summary`` key, and it exercises
        # ``result_date``'s documented empty case rather than inventing a date
        # the assertion below does not look at.
        recency_ts = None

    assert "summary" not in search_result_payload(_Result())


def test_withheld_note_cannot_be_edited(
    withholding: TestClient, confidential_id: str
) -> None:
    """Editing a body you were not allowed to read would clobber it blind."""
    response = withholding.put(
        f"/api/notes/{confidential_id}",
        json={"body_hash": "anything", "body": "overwritten"},
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "body_withheld"


def test_title_and_tier_stay_visible(
    withholding: TestClient, confidential_id: str
) -> None:
    """Deliberately NOT withheld.

    "You can see it exists and that it is confidential, you just cannot read it
    here" is the intended property — otherwise a user is left wondering why a
    document looks empty.
    """
    payload = withholding.get(f"/api/notes/{confidential_id}").json()
    assert payload["title"] == "Compensation Review"
    assert payload["sensitivity"] == CONFIDENTIAL
    assert payload["vault_path"].endswith("compensation-review.md")


# ---------------------------------------------------------------- serving ---


def test_loopback_serves_the_body(
    serving: TestClient, confidential_id: str
) -> None:
    payload = serving.get(f"/api/notes/{confidential_id}").json()
    assert SECRET_PHRASE in payload["body"]
    assert "withheld" not in payload
    assert payload["summary"] == SUMMARY_TEXT


def test_tier_is_still_reported_when_serving(
    serving: TestClient, confidential_id: str
) -> None:
    """The frontmatter strip labels it in BOTH modes."""
    payload = serving.get(f"/api/notes/{confidential_id}").json()
    assert payload["sensitivity"] == CONFIDENTIAL


def test_loopback_snippet_is_not_redacted_when_titles_are_served_too(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str,
) -> None:
    """Both flags on: the confidential hit comes back whole, snippet included.

    Rewritten for UI-01 (2026-12-02). It used the ``serving`` client, which
    serves bodies but not titles; search now needs BOTH flags to return a
    confidential row, so that client no longer finds it at all.
    """
    client = _client(
        test_db, ui_cfg, fake_embedder, serve_confidential=True, serve_titles=True
    )
    payload = client.get("/api/search?q=severance").json()
    hits = {r["id"]: r for r in payload["results"]}
    assert SECRET_PHRASE in hits[confidential_id]["snippet"]
    assert "withheld" not in hits[confidential_id]


def _facet_tags(payload: dict[str, Any]) -> set[str]:
    return {bucket["value"] for bucket in (payload.get("facets") or {}).get("tag") or []}


@pytest.mark.parametrize(
    ("bodies", "titles"),
    [(False, False), (False, True), (True, False), (True, True)],
    ids=["bodies-off-titles-off", "bodies-off-titles-on", "bodies-on-titles-off",
         "bodies-on-titles-on"],
)
def test_search_returns_a_confidential_hit_only_when_both_flags_allow_it(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str, bodies: bool, titles: bool,
) -> None:
    """UI-01: the four combinations of the two flags, at the route.

    A confidential row reaches a search result only when the server may both
    NAME it (``serve_confidential_titles``) and serve its BODY
    (``serve_confidential_bodies``): a hit's title is a listing and its snippet
    is body text. Otherwise the row is excluded, not kept with a blank title,
    and the facet counts leave it out too (its ``hr`` tag is carried by no other
    document, so a facet bucket for it would count exactly the excluded row).

    The both-on case is the anti-vacuity half: the same query, the same corpus,
    and the row and its tag bucket ARE there, so their absence elsewhere is the
    lens and not an empty search.
    """
    client = _client(
        test_db, ui_cfg, fake_embedder, serve_confidential=bodies, serve_titles=titles
    )

    payload = client.get("/api/search?q=severance").json()

    ids = {r["id"] for r in payload["results"]}
    # The corpus holds ONE document matching the query, the confidential one,
    # so every count in the response is 1 when the lens admits it and 0 when it
    # does not. The counts are the oracle by a third route: a total that still
    # counted the excluded row would report that a confidential match exists.
    if bodies and titles:
        assert confidential_id in ids
        assert "hr" in _facet_tags(payload)
        assert payload["total_documents"] == 1
        assert payload["fts_count"] == 1
        assert payload["ranking"]["ranked_documents"] == 1
    else:
        assert confidential_id not in ids, (
            f"bodies={bodies} titles={titles}: search returned the confidential "
            "document that every listing under the same lens hides"
        )
        assert "Compensation Review" not in str(payload)
        assert "hr" not in _facet_tags(payload)
        assert payload["total_documents"] == 0
        assert payload["fts_count"] == 0
        assert payload["ranking"]["ranked_documents"] == 0


def _bypassing_search(conn: psycopg.Connection, **kwargs: Any) -> Any:
    """``hybrid_search`` with the route's sensitivity filter thrown away.

    The injected ``search_fn`` is the seam: it stands for a future caller or
    refactor that forgets the filter, so the second layer is proven through the
    route rather than assumed.
    """
    kwargs["sensitivity"] = None
    return hybrid_search(conn, **kwargs)


@pytest.mark.parametrize(
    ("bodies", "titles"),
    [(False, False), (True, False)],
    ids=["bodies-off-titles-off", "bodies-on-titles-off"],
)
def test_second_layer_drops_a_confidential_hit_when_titles_are_hidden(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str, bodies: bool, titles: bool,
) -> None:
    """Defence in depth for the TITLES property, with the SQL filter bypassed.

    The second layer used to do nothing whenever bodies were served, so under
    the default lens (bodies on, titles off) a bypassed filter shipped the
    confidential title AND its snippet. With titles hidden it now drops the row
    from the page; redacting and keeping it would still name the document.
    """
    client = _client(
        test_db, ui_cfg, fake_embedder, serve_confidential=bodies,
        serve_titles=titles, search_fn=_bypassing_search,
    )

    payload = client.get("/api/search?q=severance").json()

    assert confidential_id not in {r["id"] for r in payload["results"]}
    assert "Compensation Review" not in str(payload["results"])
    assert SECRET_PHRASE not in str(payload)
    assert payload["returned"] == len(payload["results"])


def test_a_bypass_with_titles_hidden_reports_no_count_that_names_the_match(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str, caplog: pytest.LogCaptureFixture,
) -> None:
    """PR #146 security audit: under a bypass, the COUNTS were the oracle.

    The bypassed search counted the confidential match (``total_documents=1``,
    ``fts_count=1``) and ``ranked_documents`` counted the dropped row, while a
    query matching nothing answers 0. Now the second layer runs over the whole
    over-fetch, ``ranked_documents`` counts only rows that can ship, and the two
    search-reported totals are null ("unknown"): no non-null count differs from
    what a filtered search would report.

    THE RESIDUE, STATED: null is still not 0, so a bypassed titles-off search
    reveals one bit (a confidential document matched). Closing it needs the
    counts recomputed outside the bypassed ``search_fn``; deferred in the spec's
    section 3. A bypass is a bug, so it logs a class-only warning.
    """
    client = _client(
        test_db, ui_cfg, fake_embedder, serve_confidential=True,
        serve_titles=False, search_fn=_bypassing_search,
    )

    with caplog.at_level("WARNING", logger="brain.ui.routes_search"):
        payload = client.get("/api/search?q=severance").json()

    assert payload["results"] == []
    assert payload["total_documents"] is None
    assert payload["fts_count"] is None
    assert payload["ranking"]["ranked_documents"] == len(payload["results"])
    # The ranker ran dry with the total unknown, so the page's ending is
    # "unknown"; an unnulled total here would make it claim a ceiling.
    assert payload["ranking"]["status"] == "unknown"
    warnings = [r for r in caplog.records if r.name == "brain.ui.routes_search"]
    assert len(warnings) == 1
    logged = warnings[0].getMessage()
    for leaked in ("severance", "Compensation Review", confidential_id):
        assert leaked not in logged, logged


def test_a_bypass_that_finds_no_confidential_row_keeps_its_counts(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str, caplog: pytest.LogCaptureFixture,
) -> None:
    """The nulling is tied to a DETECTED bypass, not to the lens: a query that
    reaches no confidential row keeps the search's own counts and logs nothing."""
    client = _client(
        test_db, ui_cfg, fake_embedder, serve_confidential=True,
        serve_titles=False, search_fn=_bypassing_search,
    )

    with caplog.at_level("WARNING", logger="brain.ui.routes_search"):
        payload = client.get("/api/search?q=zzyzx").json()

    assert payload["total_documents"] == 0
    assert payload["fts_count"] == 0
    assert not [r for r in caplog.records if r.name == "brain.ui.routes_search"]


def test_second_layer_redacts_but_keeps_a_hit_when_only_titles_are_served(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str, caplog: pytest.LogCaptureFixture,
) -> None:
    """Titles on, bodies off, filter bypassed: the row may be named, so it stays,
    but its snippet is body text and is blanked, as before.

    A redacted row is a detected bypass too, so the search's totals (which
    counted the row before the second layer saw it) are null and the bypass is
    logged once, class-only, exactly as on the titles-hidden branch.
    """
    client = _client(
        test_db, ui_cfg, fake_embedder, serve_confidential=False,
        serve_titles=True, search_fn=_bypassing_search,
    )

    with caplog.at_level("WARNING", logger="brain.ui.routes_search"):
        payload = client.get("/api/search?q=severance").json()

    hits = {r["id"]: r for r in payload["results"]}
    assert hits[confidential_id]["snippet"] == ""
    assert hits[confidential_id]["withheld"] is True
    assert SECRET_PHRASE not in str(payload)
    assert payload["total_documents"] is None
    assert payload["fts_count"] is None
    warnings = [r for r in caplog.records if r.name == "brain.ui.routes_search"]
    assert len(warnings) == 1
    logged = warnings[0].getMessage()
    for leaked in ("severance", "Compensation Review", confidential_id):
        assert leaked not in logged, logged


def test_second_layer_is_a_no_op_when_both_flags_are_on(
    test_db: psycopg.Connection, ui_cfg: Config, fake_embedder: Any,
    confidential_id: str,
) -> None:
    client = _client(
        test_db, ui_cfg, fake_embedder, serve_confidential=True,
        serve_titles=True, search_fn=_bypassing_search,
    )

    payload = client.get("/api/search?q=severance").json()

    hits = {r["id"]: r for r in payload["results"]}
    assert SECRET_PHRASE in hits[confidential_id]["snippet"]
    assert "withheld" not in hits[confidential_id]


# ----------------------------------------------------------- normal docs ----


def test_normal_document_payload_is_byte_identical_across_modes(
    withholding: TestClient,
    serving: TestClient,
    test_db: psycopg.Connection,
    ui_cfg: Config,
    fake_embedder: Any,
) -> None:
    """A normal document must be unaffected by the withholding feature.

    Adopted from w2b's ``test_normal_doc_payload_is_byte_identical``: pinning
    that the extra keys appear ONLY on the withheld path is what stops a
    confidentiality feature from quietly altering every other response.
    """
    doc_id = create_vault_note(
        test_db,
        cfg=ui_cfg,
        vault_path=ui_cfg.vault_path,
        title="Ordinary Note",
        body="Nothing sensitive here.\n",
        tags=[],
        template="note",
        folder="projects",
        embedder=fake_embedder,
    )
    withheld_mode = withholding.get(f"/api/notes/{doc_id}").json()
    serving_mode = serving.get(f"/api/notes/{doc_id}").json()

    assert withheld_mode == serving_mode
    assert "withheld" not in withheld_mode
    assert "sensitivity" not in withheld_mode
    assert withheld_mode["body"] == "Nothing sensitive here.\n"


def test_normal_document_snippet_is_never_redacted(
    withholding: TestClient,
    test_db: psycopg.Connection,
    ui_cfg: Config,
    fake_embedder: Any,
) -> None:
    create_vault_note(
        test_db,
        cfg=ui_cfg,
        vault_path=ui_cfg.vault_path,
        title="Public Roadmap",
        body="The roadmap mentions severance only in passing.\n",
        tags=[],
        template="note",
        folder="projects",
        embedder=fake_embedder,
    )
    payload = withholding.get("/api/search?q=roadmap").json()
    assert payload["results"], "expected a hit"
    for result in payload["results"]:
        assert "withheld" not in result
        assert result["snippet"] != ""
