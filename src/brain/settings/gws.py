"""The ``gws`` kill switch, ``BRAIN_GWS_DISABLED`` (GWS-T1).

When it is set, no ``gws`` process is started: every read through
:func:`brain.gws.real_gws_runner` and the brief's ``gws gmail +send``
(:func:`brain.brief_delivery.run_gws`) refuses before anything is spawned. It is
meant for test, demo and agent shells, where a ``gws`` call would reach the
operator's real Google account.

A value that is not a boolean fails CLOSED: :func:`gws_disabled` reports it as
disabled rather than raising, because the switch is read inside the runner, where
a :class:`~brain.config.ConfigError` would abort an ingest that has already
committed. The value is never quoted.
"""

from __future__ import annotations

from collections.abc import Mapping

from brain.config import ConfigError
from brain.settings._env import env_bool

GWS_DISABLED_ENV = "BRAIN_GWS_DISABLED"


def gws_disabled(env: Mapping[str, str]) -> bool:
    """True when ``gws`` must not run: the switch is on, or it holds a non-boolean value."""
    try:
        return env_bool(env, GWS_DISABLED_ENV, False)
    except ConfigError:
        return True
