"""The demo Related seed helper (``tests/demo_related_seed.py``): its guard and its embedder."""
from __future__ import annotations

import math
import re

import pytest

from tests.demo_related_seed import CLUSTER_WORD, ClusterEmbedder, refuse_unless_demo

_WRONG_TARGET = "on port 55433 only"
_MULTI_HOST = "one server only"


@pytest.mark.parametrize(
    ("dsn", "reason"),
    [
        ("postgresql://brain:brain@127.0.0.1:55432/second_brain", _WRONG_TARGET),
        # The test port with a sibling-style name: refused on the port (no
        # test-database DSN literal here; test_database_url_isolation).
        ("postgresql://brain:brain@127.0.0.1:5434/sibling_db", _WRONG_TARGET),
        ("postgresql://brain:brain@127.0.0.1:55433/second_brain", _WRONG_TARGET),
        ("postgresql://brain:brain@127.0.0.1/second_brain_demo", _WRONG_TARGET),
        ("postgresql://brain:brain@127.0.0.1:5434/second_brain_demo", _WRONG_TARGET),
        ("postgresql://brain:brain@127.0.0.1:5433/second_brain_demo", _WRONG_TARGET),
        ("postgresql://brain:brain@127.0.0.1:55433/second_brain_demo?port=55432", _WRONG_TARGET),
        ("postgresql://brain:brain@127.0.0.1:55433/second_brain_demo?dbname=second_brain",
         _WRONG_TARGET),
        ("host=127.0.0.1 port=055433 dbname=second_brain_demo", _WRONG_TARGET),
        # psycopg turns a two-host URL into a two-value port.
        ("postgresql://brain:brain@127.0.0.1:55433,127.0.0.1:55432/second_brain_demo",
         _MULTI_HOST),
        # One port for both hosts: only the multi-host check refuses these.
        ("host=127.0.0.1,127.0.0.2 port=55433 dbname=second_brain_demo", _MULTI_HOST),
        ("hostaddr=127.0.0.1,127.0.0.2 port=55433 dbname=second_brain_demo", _MULTI_HOST),
        ("host=127.0.0.1 port=55433 dbname=second_brain_demo service=prod", "service="),
        ("port=55433 dbname=second_brain_demo", "a host is required"),
        ("not a dsn ===", "not a connection string"),
    ],
    ids=["prod", "test-port", "demo-port-wrong-db", "no-port", "demo-db-test-port",
         "demo-db-5433", "query-port-override", "query-dbname-override", "leading-zero-port",
         "multi-host-url", "multi-host-one-port", "multi-hostaddr-one-port", "service",
         "no-host", "malformed"],
)
def test_anything_but_the_demo_sandbox_is_refused(dsn: str, reason: str) -> None:
    """Each spelling is refused BY the check its reason names, not by an earlier one."""
    with pytest.raises(SystemExit, match=f"^refusing: .*{re.escape(reason)}"):
        refuse_unless_demo(dsn)


def test_the_demo_sandbox_is_accepted() -> None:
    refuse_unless_demo("postgresql://brain:brain@127.0.0.1:55433/second_brain_demo")


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def test_cluster_texts_sit_together_and_others_do_not() -> None:
    embedder = ClusterEmbedder()
    one, two, other = embedder.embed(
        [f"{CLUSTER_WORD} pier lamps", f"the {CLUSTER_WORD.lower()} gauges", "unrelated text"],
        input_type="document",
    )

    assert _cosine(one, two) > 0.99
    assert _cosine(one, other) < 0.5
    assert len(one) == embedder.dim
