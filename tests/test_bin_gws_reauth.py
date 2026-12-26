"""F20: ``bin/gws-reauth`` handles argv before it deletes the gws token cache.

Its first action is ``rm -f ~/.config/gws/token_cache.json``, so ``--help`` (or
any token it does not understand) used to delete the cache before anything
looked at the arguments. Every run here uses ``HOME=tmp_path`` with a DECOY
cache and a fake ``gws`` on a tmp PATH that records its argv; the real ``gws``
is never reachable (PATH is the stub dir plus ``/usr/bin:/bin`` only).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.gws_reauth_harness import Reauth, make_reauth, run_reauth

pytestmark = pytest.mark.nodb


@pytest.fixture
def reauth(tmp_path: Path) -> Reauth:
    return make_reauth(tmp_path)


def _run(reauth: Reauth, *args: str) -> subprocess.CompletedProcess[str]:
    return run_reauth(reauth, *args)


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_help_prints_usage_and_deletes_nothing(reauth: Reauth, flag: str) -> None:
    result = _run(reauth, flag)

    assert result.returncode == 0, result.stderr
    assert "usage: gws-reauth" in result.stdout.lower()
    assert reauth.cache.exists(), "--help deleted the gws token cache"
    assert not reauth.gws_log.exists(), "--help ran gws"


@pytest.mark.parametrize(
    "args", [["--bogus"], ["help"], ["", "x"]], ids=["flag", "word", "empty-then-arg"]
)
def test_unknown_arguments_exit_2_and_delete_nothing(reauth: Reauth, args: list[str]) -> None:
    result = _run(reauth, *args)

    assert result.returncode == 2, (result.stdout, result.stderr)
    assert "error: unknown argument" in result.stderr
    assert reauth.cache.exists(), "an unknown argument deleted the gws token cache"
    assert not reauth.gws_log.exists(), "an unknown argument ran gws"


def _gws_argv(reauth: Reauth) -> list[str]:
    return reauth.gws_log.read_text().splitlines()


def test_no_arguments_clears_the_cache_and_logs_in(reauth: Reauth) -> None:
    result = _run(reauth)

    assert result.returncode == 0, result.stderr
    assert not reauth.cache.exists()
    argv = _gws_argv(reauth)
    assert argv[:3] == ["auth", "login", "--scopes"]
    assert len(argv) == 4
    assert "https://www.googleapis.com/auth/contacts.other.readonly" in argv[3].split(",")


def test_arguments_after_double_dash_go_to_gws_auth_login(reauth: Reauth) -> None:
    result = _run(reauth, "--", "--account", "someone@example.test")

    assert result.returncode == 0, result.stderr
    assert not reauth.cache.exists()
    argv = _gws_argv(reauth)
    assert argv[:3] == ["auth", "login", "--scopes"]
    assert argv[4:] == ["--account", "someone@example.test"], argv


@pytest.mark.parametrize("value", ["1", "TRUE", " on ", "maybe"])
def test_the_kill_switch_refuses_before_deleting_or_running_anything(
    reauth: Reauth, value: str
) -> None:
    """GWS-T1: ``BRAIN_GWS_DISABLED`` on, or not a boolean (fails closed), stops the script."""
    reauth.env["BRAIN_GWS_DISABLED"] = value

    result = _run(reauth)

    assert result.returncode == 3, (result.stdout, result.stderr)
    assert "gws is disabled (BRAIN_GWS_DISABLED)" in result.stderr
    assert value.strip() not in result.stderr.replace("BRAIN_GWS_DISABLED", "")
    assert reauth.cache.exists(), "the kill switch did not stop the cache deletion"
    assert not reauth.gws_log.exists(), "the kill switch did not stop gws"


@pytest.mark.parametrize("value", ["", "0", " OFF ", "no"])
def test_the_kill_switch_off_lets_the_login_run(reauth: Reauth, value: str) -> None:
    reauth.env["BRAIN_GWS_DISABLED"] = value

    result = _run(reauth)

    assert result.returncode == 0, result.stderr
    assert not reauth.cache.exists()
    assert _gws_argv(reauth)[:2] == ["auth", "login"]
