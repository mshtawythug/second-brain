"""People and timeline names stay home over HTTP (RM-46, sec-118b N1 and #2-i).

- N1: the ``person`` argument resolved against EVERY directory entry, including
  people only confidential documents name, and a substring probe ("ab") listed
  their display names as candidates; a unique match returned their email keys.
  In HTTP hide mode, a person with no non-confidential document is unknown,
  candidate lists hold public people only, and ``person_keys`` is dropped from
  every tool result (``brain.mcp_http_tools``).
- ``brain_watch_add`` validated its ``person`` through the whole directory, so an
  ambiguous probe's error named confidential-only people. In hide mode it resolves
  publicly and saves the person's directory key (not the title-cased display name, which
  does not round-trip a word-initial ``ı``), so later checks resolve the same person.
  ``brain_watch_check`` resolves publicly in hide mode too, so whether it skips a watch
  depends on public people only.
- #2-i: ``brain_timeline`` matched entities by SUBSTRING and returned up to 50
  names. In hide mode only entities a non-confidential document mentions match.

The graph tools' person arguments (themes, auto routing) were filtered here too
until round 5 withheld the graph family in hide mode
(``tests/test_mcp_http_graph_withheld.py``).

stdio is unchanged. Every name and address is synthetic (``example.com``).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest

from brain import mcp_server
from brain.config import Config
from brain.errors import PersonAmbiguous, PersonNotFound
from brain.mcp_compat import MCPError
from brain.mcp_tools import saved_search as watch_tools
from brain.queries import resolve_person_to_keys
from brain.saved_search_check import build_matcher, check_watch
from brain.vault.derived_links.directory import DirectoryStore
from tests.conftest import TEST_DATABASE_URL, FakeEmbedder
from tests.entity_filter_seed import seed_entity, seed_mention
from tests.test_build_people import _seed_doc

pytestmark = pytest.mark.usefixtures("test_db")


def _person(
    conn: psycopg.Connection[Any], name: str, email: str, *, sensitivity: str
) -> str:
    DirectoryStore(conn).upsert_pair(display_name=name, email=email, source="people_yml")
    return _seed_doc(
        conn,
        source_kind="krisp",
        external_id=f"krisp-{email}",
        title=f"Call with {name}",
        metadata={"_participant_keys": [email], "date": "2026-04-29"},
        sensitivity=sensitivity,
    )


@pytest.fixture
def people(test_db: psycopg.Connection[Any]) -> dict[str, str]:
    return {
        "alice": _person(test_db, "person-alice-public", "alice@example.com", sensitivity="normal"),
        "alba": _person(test_db, "person-alba-public", "alba@example.com", sensitivity="normal"),
        "alder": _person(
            test_db, "person-alder-secret", "alder@example.com", sensitivity="confidential"
        ),
        "abner": _person(
            test_db, "person-abner-secret", "abner@example.com", sensitivity="confidential"
        ),
        "abby": _person(
            test_db, "person-abby-secret", "abby@example.com", sensitivity="confidential"
        ),
    }


# ----------------------------------------------------------------- the resolver


@pytest.mark.usefixtures("people")
def test_a_person_only_confidential_documents_name_is_unknown_in_public_mode(
    test_db: psycopg.Connection[Any],
) -> None:
    with pytest.raises(PersonNotFound):
        resolve_person_to_keys(test_db, "person-abner-secret", public_only=True)
    with pytest.raises(PersonNotFound):
        resolve_person_to_keys(test_db, "abner@example.com", public_only=True)

    stdio = resolve_person_to_keys(test_db, "person-abner-secret")
    assert "abner@example.com" in stdio.keys


@pytest.mark.usefixtures("people")
def test_a_two_letter_probe_names_no_confidential_only_person(
    test_db: psycopg.Connection[Any],
) -> None:
    with pytest.raises(PersonNotFound):
        resolve_person_to_keys(test_db, "ab", public_only=True)

    with pytest.raises(PersonAmbiguous) as stdio:
        resolve_person_to_keys(test_db, "ab")
    assert len(stdio.value.candidates) == 2


@pytest.mark.usefixtures("people")
def test_an_ambiguous_public_probe_lists_public_people_only(
    test_db: psycopg.Connection[Any],
) -> None:
    with pytest.raises(PersonAmbiguous) as excinfo:
        resolve_person_to_keys(test_db, "person-al", public_only=True)

    names = " ".join(excinfo.value.candidates).lower()
    assert "alice" in names and "alba" in names
    assert "alder" not in names and "alder" not in str(excinfo.value).lower()


@pytest.mark.usefixtures("people")
def test_a_public_person_still_resolves_in_public_mode(test_db: psycopg.Connection[Any]) -> None:
    match = resolve_person_to_keys(test_db, "person-alice-public", public_only=True)

    assert "alice@example.com" in match.keys


# ------------------------------------------------------------ through the tools


def _state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, hide: bool) -> None:
    state = mcp_server._State(
        cfg=Config(database_url=TEST_DATABASE_URL, vault_path=tmp_path),
        embedder=FakeEmbedder(),  # type: ignore[arg-type]
        hide_confidential=hide,
    )
    monkeypatch.setattr(mcp_server, "_state", state)


@pytest.mark.usefixtures("people")
@pytest.mark.parametrize(
    "call",
    [
        lambda person: mcp_server.brain_search(query="call", person=person, fts_only=True),
        lambda person: mcp_server.brain_recall(query="call", person=person),
    ],
    ids=["search", "recall"],
)
def test_http_mode_search_and_recall_treat_a_confidential_only_person_as_unknown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, call: Any
) -> None:
    _state(monkeypatch, tmp_path, hide=True)

    with pytest.raises(MCPError) as probe:
        call("ab")
    public = call("person-alice-public")

    message = str(probe.value).lower()
    assert "abner" not in message and "abby" not in message
    assert public is not None


# --------------------------------------------------------------------- timeline


@pytest.fixture
def timeline_entities(test_db: psycopg.Connection[Any], people: dict[str, str]) -> None:
    public = seed_entity(test_db, name="Zephyrpublic", canonical_key="zephyrpublic")
    secret = seed_entity(test_db, name="Zephyrcode", canonical_key="zephyrcode")
    seed_mention(test_db, public, people["alice"])
    seed_mention(test_db, secret, people["abner"])
    # The gated lens names an entity only if a public record carries its name.
    for name, doc in (("Zephyrpublic", people["alice"]), ("Zephyrcode", people["abner"])):
        test_db.execute(
            "UPDATE documents SET content = content || %s WHERE id = %s", (f" {name}", doc)
        )


@pytest.mark.usefixtures("timeline_entities")
@pytest.mark.parametrize(
    ("hide", "expected"), [(True, ["Zephyrpublic"]), (False, ["Zephyrcode", "Zephyrpublic"])]
)
def test_timeline_names_only_public_entities_in_http_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, hide: bool, expected: list[str]
) -> None:
    _state(monkeypatch, tmp_path, hide=hide)

    payload = mcp_server.brain_timeline(query="zephyr")

    assert sorted(payload["entity_names"]) == expected


@pytest.mark.usefixtures("timeline_entities")
def test_timeline_person_is_resolved_publicly_in_http_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _state(monkeypatch, tmp_path, hide=True)

    with pytest.raises(MCPError) as excinfo:
        mcp_server.brain_timeline(query="zephyr", person="person-abner-secret")

    assert "matched no one" in str(excinfo.value)


# ------------------------------------------------------------------ watch add


@pytest.mark.usefixtures("people")
def test_http_mode_watch_add_lists_no_confidential_only_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # ``brain_watch_add`` validated its person through the whole directory, so an
    # ambiguous probe's INVALID_PARAMS text named people only confidential notes mention.
    _state(monkeypatch, tmp_path, hide=True)

    with pytest.raises(MCPError) as probe:
        watch_tools.brain_watch_add(name="probe", query="call", person="person-al")
    with pytest.raises(MCPError) as secret:
        watch_tools.brain_watch_add(name="probe", query="call", person="person-abner-secret")

    message = str(probe.value).lower()
    assert "matched 2 people" in message
    assert "alice" in message and "alba" in message
    assert "alder" not in message
    assert "matched no one" in str(secret.value)


@pytest.mark.usefixtures("people")
def test_stdio_watch_add_keeps_the_whole_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _state(monkeypatch, tmp_path, hide=False)

    with pytest.raises(MCPError) as probe:
        watch_tools.brain_watch_add(name="probe", query="call", person="person-al")
    added = watch_tools.brain_watch_add(
        name="secret", query="call", person="person-abner-secret"
    )

    message = str(probe.value).lower()
    assert "matched 3 people" in message and "alder" in message
    assert added["watch"]["filters"] == {"person": "person-abner-secret"}


@pytest.fixture
def alice_namesake(test_db: psycopg.Connection[Any], people: dict[str, str]) -> None:
    """A confidential-only person whose name extends a public person's."""
    _person(
        test_db, "person-alice-public-secret", "alicesecret@example.com", sensitivity="confidential"
    )


@pytest.mark.usefixtures("people")
@pytest.mark.parametrize("namesake", [True, False], ids=["with-namesake", "without"])
def test_http_mode_watch_add_saves_the_resolved_name_so_later_checks_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    test_db: psycopg.Connection[Any],
    namesake: bool,
) -> None:
    # Publicly "person-alice-p" names one person; with the confidential-only namesake it is
    # ambiguous. Saved as typed, every later check (which resolves through the whole
    # directory) skipped the watch, and the skip told a remote caller the namesake exists.
    # The HTTP caller sees the same outcome whether or not the namesake exists.
    if namesake:
        _person(
            test_db,
            "person-alice-public-secret",
            "alicesecret@example.com",
            sensitivity="confidential",
        )
    _state(monkeypatch, tmp_path, hide=True)

    added = watch_tools.brain_watch_add(name="alice", query="call", person="person-alice-p")
    peeked = watch_tools.brain_watch_check(name="alice")
    checked = check_watch(test_db, "alice", build_matcher(mcp_server._state.cfg))

    assert added["watch"]["filters"] == {"person": "person-alice-public"}
    assert peeked["results"][0]["skipped"] is None
    assert checked.skipped is None


@pytest.mark.usefixtures("alice_namesake")
def test_stdio_watch_add_saves_the_person_as_typed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _state(monkeypatch, tmp_path, hide=False)

    with pytest.raises(MCPError):
        watch_tools.brain_watch_add(name="alice", query="call", person="person-alice-p")
    added = watch_tools.brain_watch_add(name="alice", query="call", person="person-alice-public")

    assert added["watch"]["filters"] == {"person": "person-alice-public"}


@pytest.mark.usefixtures("people")
def test_http_mode_watch_add_saves_a_name_title_case_would_break(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, test_db: psycopg.Connection[Any]
) -> None:
    # ``str.title()`` turns a word-initial dotless "ı" (U+0131) into "I", whose casefold is
    # "i", so a saved title-cased name no longer matched its own record and every later
    # check skipped the watch. The directory's own key round-trips.
    _person(test_db, "\u0131lgaz-public-person", "ilgaz@example.com", sensitivity="normal")
    _state(monkeypatch, tmp_path, hide=True)

    added = watch_tools.brain_watch_add(name="ilgaz", query="call", person="\u0131lgaz")
    peeked = watch_tools.brain_watch_check(name="ilgaz")
    checked = check_watch(test_db, "ilgaz", build_matcher(mcp_server._state.cfg))

    assert added["watch"]["filters"] == {"person": "\u0131lgaz-public-person"}
    assert peeked["results"][0]["skipped"] is None
    assert checked.skipped is None


@pytest.mark.usefixtures("people")
def test_http_mode_watch_add_by_email_saves_the_directory_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, test_db: psycopg.Connection[Any]
) -> None:
    # The email step builds its own PersonMatch; it must carry the untitled key too.
    _person(test_db, "\u0131lgaz-public-person", "ilgaz@example.com", sensitivity="normal")
    _state(monkeypatch, tmp_path, hide=True)

    match = resolve_person_to_keys(test_db, "ilgaz@example.com", public_only=True)
    added = watch_tools.brain_watch_add(name="ilgaz", query="call", person="ilgaz@example.com")
    checked = check_watch(test_db, "ilgaz", build_matcher(mcp_server._state.cfg))

    assert match.directory_name == "\u0131lgaz-public-person"
    assert added["watch"]["filters"] == {"person": "\u0131lgaz-public-person"}
    assert checked.skipped is None


@pytest.mark.usefixtures("people")
def test_http_mode_watch_check_resolves_a_terminal_watch_publicly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, test_db: psycopg.Connection[Any]
) -> None:
    # A watch added at the terminal keeps the typed text. Once a confidential-only namesake
    # makes that text ambiguous, a whole-directory peek over HTTP showed "skipped" only
    # because the namesake exists; a public peek does not.
    _state(monkeypatch, tmp_path, hide=False)
    watch_tools.brain_watch_add(name="alice", query="call", person="person-alice-p")
    _person(
        test_db, "person-alice-public-secret", "alicesecret@example.com", sensitivity="confidential"
    )

    local = watch_tools.brain_watch_check(name="alice")
    _state(monkeypatch, tmp_path, hide=True)
    remote = watch_tools.brain_watch_check(name="alice")
    remote_all = watch_tools.brain_watch_check()

    assert local["results"][0]["skipped"] is not None
    assert remote["results"][0]["skipped"] is None
    assert [r["skipped"] for r in remote_all["results"] if r["watch"] == "alice"] == [None]
