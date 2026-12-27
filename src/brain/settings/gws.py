"""The ``gws`` kill switch, ``BRAIN_GWS_DISABLED`` (GWS-T1).

When it is set, no ``gws`` process is started: every read through
:func:`brain.gws.real_gws_runner` and the brief's ``gws gmail +send``
(:func:`brain.brief_delivery.run_gws`) refuses before anything is spawned. It is
meant for test, demo and agent shells, where a ``gws`` call would reach the
operator's real Google account.

The value is read by one explicit rule, the same one ``bin/gws-reauth`` follows, and
it fails CLOSED (``tests/test_gws_switch_parity.py`` holds the shared table):

1. Unset, or exactly ``""``: allowed. A set-but-empty variable still shadows a
   ``.env`` value, because ``Config.load()`` layers ``.env`` with
   ``os.environ.setdefault``.
2. Any character above ``0x7F``: disabled.
2b. Any ASCII control character other than the six whitespace characters below
    (``\\x1c``, ``\\x7f``...): disabled.
3. Only space, ``\\t``, ``\\n``, ``\\v``, ``\\f`` and ``\\r`` are stripped from the ends.
   A non-empty value that strips to ``""`` (whitespace only): disabled.
4. Case-insensitively, ``1/true/yes/on``: disabled; ``0/false/no/off``: allowed;
   anything else: disabled.

This leaf does not use :func:`brain.settings._env.env_bool`, whose ``str.strip()``
removes Unicode whitespace and treats a blank value as unset. A bad value is not an
error: the switch is read inside the runner, where a
:class:`~brain.config.ConfigError` would abort an ingest that has already committed.
The value is never quoted.
"""

from __future__ import annotations

from collections.abc import Mapping

from brain.settings._env import FALSY, TRUTHY

GWS_DISABLED_ENV = "BRAIN_GWS_DISABLED"

#: The only characters stripped from the ends of the value (rule 3).
_ASCII_WHITESPACE = " \t\n\v\f\r"
#: Every character a value may hold: printable ASCII plus the six above (rules 2, 2b). On a
#: value made only of these, ``str.strip()`` removes exactly the six.
_PERMITTED = frozenset(map(chr, range(0x20, 0x7F))) | frozenset(_ASCII_WHITESPACE)


def gws_disabled(env: Mapping[str, str]) -> bool:
    """True when ``gws`` must not run: the switch is on, or its value is not a clean ``off``."""
    value = env.get(GWS_DISABLED_ENV)
    if value is None or value == "":
        return False
    # Rules 2 and 2b. This guard is what keeps the strip below to the six ASCII whitespace
    # characters: str.strip() would also remove Unicode whitespace and \x1c-\x1f, so a
    # "0<NBSP>" would read as "0" (allowed) without it.
    if not _PERMITTED.issuperset(value):
        return True  # non-ASCII, or an ASCII control character other than the six
    token = value.strip().lower()  # value is printable ASCII plus the six: strips only those
    if token in TRUTHY:
        return True
    # Allowed only for an explicit off spelling; whitespace-only ("") and anything else
    # fail closed.
    return token not in FALSY
