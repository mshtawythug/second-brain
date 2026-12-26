"""The demo Related seed helper (``tests/demo_related_seed.py``): its guard and its embedder."""
from __future__ import annotations

import math

import pytest

from tests.demo_related_seed import CLUSTER_WORD, ClusterEmbedder, refuse_unless_demo


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://brain:brain@127.0.0.1:55432/second_brain",
        # The test port with a sibling-style name: the port alone must refuse it
        # (no test-database DSN literal here; test_database_url_isolation).
        "postgresql://brain:brain@127.0.0.1:5434/sibling_db",
        "postgresql://brain:brain@127.0.0.1:55433/second_brain",
        "postgresql://brain:brain@127.0.0.1/second_brain_demo",
        "postgresql://brain:brain@127.0.0.1:5434/second_brain_demo",
        "postgresql://brain:brain@127.0.0.1:5433/second_brain_demo",
        "postgresql://brain:brain@127.0.0.1:55433/second_brain_demo?port=55432",
        "postgresql://brain:brain@127.0.0.1:55433/second_brain_demo?dbname=second_brain",
        "postgresql://brain:brain@127.0.0.1:55433,127.0.0.1:55432/second_brain_demo",
        "host=127.0.0.1,127.0.0.1 port=55433,55432 dbname=second_brain_demo",
        "host=127.0.0.1 port=55433 dbname=second_brain_demo service=prod",
        "port=055433 dbname=second_brain_demo",
        "not a dsn ===",
    ],
    ids=["prod", "test-port", "demo-port-wrong-db", "no-port", "demo-db-test-port",
         "demo-db-5433", "query-port-override", "query-dbname-override", "multi-host-url",
         "multi-host-keywords", "service", "leading-zero-port", "malformed"],
)
def test_anything_but_the_demo_sandbox_is_refused(dsn: str) -> None:
    with pytest.raises(SystemExit, match="refusing"):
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
