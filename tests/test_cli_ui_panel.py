"""The `brain ui` startup panel: its confidentiality lines and the gates they follow (UI-02)."""
from __future__ import annotations

from pathlib import Path

import pytest
import typer

from tests.ui_cli_support import Started, install_started, make_app, runner


@pytest.fixture
def app() -> typer.Typer:
    return make_app()


@pytest.fixture
def started(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Started:
    return install_started(tmp_path, monkeypatch)


@pytest.mark.parametrize("serve_confidential", [False, True])
def test_the_panel_never_contradicts_the_confidential_lens_on_an_alias(
    capsys: pytest.CaptureFixture[str], serve_confidential: bool
) -> None:
    """Round 16b (review of `2af3667`): the alias note said "confidential bodies
    withheld" even under --include-confidential, which serves them, and the
    Confidential line called a loopback alias a "non-loopback bind"."""
    from types import SimpleNamespace

    from brain.cli_ui import _panel

    _panel(
        url="http://loopback-alias.example:8765/#t=x",
        cfg=SimpleNamespace(  # type: ignore[arg-type]
            vault_path=Path("/vault"), database_url="postgresql://h:1/db", embedder="none"
        ),
        read_only=False, loopback=False, serve_confidential=serve_confidential,
        serve_titles=False, notices=(), note_count=None, alias_of="loopback-alias.example",
    )
    out = capsys.readouterr().out
    assert "non-loopback bind" not in out, out
    assert "guarded like a network bind" in out, out
    assert ("withheld" in out) is not serve_confidential, out
    if serve_confidential:
        assert "bodies SERVED on a loopback alias" in out, out
    else:
        assert "bodies withheld (loopback alias, guarded like a network bind)" in out, out


#: UI-02: the six binds the panel distinguishes, as ``_panel`` receives them.
#: (bind id, loopback, read_only, serve_confidential, alias_of)
_PANEL_BINDS = [
    ("loopback", True, False, True, ""),
    ("loopback-read-only", True, True, True, ""),
    ("network", False, False, False, ""),
    ("network-include-confidential", False, False, True, ""),
    ("alias", False, False, False, "loopback-alias.example"),
    ("alias-include-confidential", False, False, True, "loopback-alias.example"),
]

_AGENT_PHRASE = "the Agent tab answers from them"
_TITLES_HIDDEN = (
    "titles hidden from listings and search (BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=false)"
)
_TITLES_SHOWN = "titles shown in listings and search (BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=true)"
_TITLES_SHOWN_NOT_SEARCHED = (
    "titles shown in listings; search and related notes leave them out while bodies "
    "are withheld (BRAIN_UI_SERVE_CONFIDENTIAL_TITLES=true)"
)


@pytest.mark.parametrize("serve_titles", [False, True], ids=["titles-off", "titles-on"])
@pytest.mark.parametrize(
    ("loopback", "read_only", "serve_confidential", "alias_of"),
    [bind[1:] for bind in _PANEL_BINDS],
    ids=[bind[0] for bind in _PANEL_BINDS],
)
def test_the_panel_states_the_bodies_and_the_titles_mode(
    capsys: pytest.CaptureFixture[str],
    loopback: bool,
    read_only: bool,
    serve_confidential: bool,
    alias_of: str,
    serve_titles: bool,
) -> None:
    """UI-02 (QA B34, D18): two Confidential lines on every bind.

    The bodies line says the Agent tab answers from confidential documents
    ONLY where that tab runs: a writable loopback server (``ingest_enabled`` is
    loopback and not read-only). The titles line names the setting that governs
    titles, and says search and the related-notes rail leave confidential
    documents out while bodies are withheld, since they name one only when both
    are allowed (UI-01).
    """
    from types import SimpleNamespace

    from brain.cli_ui import _panel

    _panel(
        url="http://127.0.0.1:8765/",
        cfg=SimpleNamespace(  # type: ignore[arg-type]
            vault_path=Path("/vault"), database_url="postgresql://h:1/db", embedder="none"
        ),
        read_only=read_only, loopback=loopback, serve_confidential=serve_confidential,
        serve_titles=serve_titles, notices=(), note_count=None, alias_of=alias_of,
        # What `ask_unavailable_reason` answers for this bind on a real server.
        agent_enabled=loopback and not read_only,
    )
    out = capsys.readouterr().out
    lines = [line.strip() for line in out.splitlines()]

    (bodies,) = [line for line in lines if line.startswith("Confidential")]
    assert (_AGENT_PHRASE in bodies) is (loopback and not read_only), out
    bodies_served = serve_confidential
    if not serve_titles:
        expected = _TITLES_HIDDEN
    elif bodies_served:
        expected = _TITLES_SHOWN
    else:
        expected = _TITLES_SHOWN_NOT_SEARCHED
    assert expected in lines, out
    # The line right after the bodies line, so the two read as one statement.
    assert lines[lines.index(bodies) + 1] == expected, out


@pytest.mark.parametrize(
    ("env_value", "expected"), [("false", _TITLES_HIDDEN), ("true", _TITLES_SHOWN)]
)
def test_the_command_prints_the_titles_line_from_the_config(
    app: typer.Typer,
    started: Started,
    monkeypatch: pytest.MonkeyPatch,
    env_value: str,
    expected: str,
) -> None:
    """UI-02: the call site passes ``cfg.ui_serve_confidential_titles``."""
    monkeypatch.setenv("BRAIN_UI_SERVE_CONFIDENTIAL_TITLES", env_value)

    result = runner.invoke(app, ["ui", "--no-open"])

    assert result.exit_code == 0, result.output
    assert expected in result.output, result.output
    assert _AGENT_PHRASE in result.output, result.output


@pytest.mark.parametrize(
    ("loopback", "serve_confidential", "alias_of", "expected"),
    [
        (False, True, "", "bodies SERVED over the network (--include-confidential)"
                          "; the Agent tab answers from them"),
        (False, True, "loopback-alias.example",
         "bodies SERVED on a loopback alias (--include-confidential)"
         "; the Agent tab answers from them"),
        (False, False, "", "bodies withheld (non-loopback bind)"),
        # A context that withholds bodies on loopback (none does today): the
        # bind still names the line, but the gates drop the Agent clause.
        (True, False, "", "bodies served (loopback bind)"),
    ],
    ids=["network-served", "alias-served", "network-withheld", "loopback-withheld-gate"],
)
def test_the_agent_clause_follows_the_gates(
    capsys: pytest.CaptureFixture[str],
    loopback: bool,
    serve_confidential: bool,
    alias_of: str,
    expected: str,
) -> None:
    """Round 2 (completion audit): the Agent clause where the panel's two
    conditions are exercised apart from the writable loopback default.

    The panel follows the context's gates, so if the Agent tab were ever
    offered off loopback it would be named on the SERVED line, and never where
    the context withholds bodies (an answer cannot draw on a withheld body).
    """
    from types import SimpleNamespace

    from brain.cli_ui import _panel

    _panel(
        url="http://192.0.2.20:8765/#t=x",
        cfg=SimpleNamespace(  # type: ignore[arg-type]
            vault_path=Path("/vault"), database_url="postgresql://h:1/db", embedder="none"
        ),
        read_only=False, loopback=loopback, serve_confidential=serve_confidential,
        serve_titles=False, notices=(), note_count=None, alias_of=alias_of,
        agent_enabled=True,
    )
    lines = [line.strip() for line in capsys.readouterr().out.splitlines()]

    (bodies,) = [line for line in lines if line.startswith("Confidential")]
    assert bodies == f"Confidential  {expected}", lines


def test_the_panel_follows_the_built_context_not_the_bind(
    app: typer.Typer, started: Started, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 1 (security): ``_start`` passes the context's gates to the panel.

    The context here contradicts what the bind and the config would suggest: a
    writable loopback bind whose context refuses the Agent tab
    (``ingest_enabled`` false) and serves titles while the config says not to.
    The banner must report the context.
    """
    from types import SimpleNamespace

    import brain.ui.server as server

    monkeypatch.setenv("BRAIN_UI_SERVE_CONFIDENTIAL_TITLES", "false")

    def contrary_context(cfg: object, **kwargs: object) -> object:
        started.context_kwargs = kwargs
        return SimpleNamespace(
            serve_confidential_bodies=True, serve_confidential_titles=True,
            private_search_available=False,
            read_only=False, ingest_enabled=False,
            jobs=object(), ingest_runtime=object(), ask_runtime=object(),
            notices=(), token=kwargs["token"],
        )

    monkeypatch.setattr(server, "build_context", contrary_context)

    result = runner.invoke(app, ["ui", "--no-open"])

    assert result.exit_code == 0, result.output
    assert _AGENT_PHRASE not in result.output, result.output
    assert _TITLES_SHOWN in result.output, result.output


def test_literal_local_search_banner(
    app: typer.Typer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from brain.ui import server

    build = server.build_context
    install_started(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "build_context", build)
    monkeypatch.setattr(server, "preflight", lambda cfg: (False, ()))
    monkeypatch.delenv("BRAIN_UI_SERVE_CONFIDENTIAL_TITLES", raising=False)
    result = runner.invoke(app, ["ui", "--host", "127.0.0.1", "--no-open"])
    assert result.exit_code == 0, result.output
    assert "local search can include confidential notes" in result.output
    assert _TITLES_HIDDEN not in result.output
