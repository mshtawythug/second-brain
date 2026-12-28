"""Run ``bin/gws-reauth`` against a decoy token cache and a recording fake ``gws``.

Every run uses ``HOME=tmp_path`` with a DECOY cache and a fake ``gws`` on a tmp PATH that
records its argv; the real ``gws`` is never reachable (PATH is the stub dir plus
``/usr/bin:/bin`` only). Shared by ``tests/test_bin_gws_reauth.py`` and
``tests/test_gws_switch_parity.py``. All data is synthetic.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import NamedTuple

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "gws-reauth"
DISABLED_EXIT = 3
DISABLED_MESSAGE = "gws is disabled (BRAIN_GWS_DISABLED)"


class Reauth(NamedTuple):
    """The env for one run, the decoy cache it must protect, and the gws call log."""

    env: dict[str, str]
    cache: Path
    gws_log: Path


def make_reauth(tmp_path: Path) -> Reauth:
    """Lay out the decoy cache and the recording fake ``gws`` under ``tmp_path``."""
    cache = tmp_path / ".config" / "gws" / "token_cache.json"
    cache.parent.mkdir(parents=True)
    cache.write_text('{"synthetic": "decoy"}\n')
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    gws_log = stubs / "gws.calls"
    gws = stubs / "gws"
    # One argv token per line, so an empty or spaced token stays visible.
    gws.write_text(f'#!/bin/sh\nfor a in "$@"; do echo "$a"; done > "{gws_log}"\nexit 0\n')
    gws.chmod(0o755)
    env = {"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(tmp_path)}
    return Reauth(env=env, cache=cache, gws_log=gws_log)


def run_reauth(reauth: Reauth, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the script with exactly ``reauth.env`` (nothing inherited from this process)."""
    return subprocess.run(  # noqa: S603 — list-form, no shell
        [str(SCRIPT), *args],
        env=reauth.env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
