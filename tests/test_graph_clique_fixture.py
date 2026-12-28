"""The synthetic clique corpus hits its target shape, deterministically per seed (GS-00).

``tests/graph_clique_fixture.clique_corpus`` stands in for the real corpus in the
Graph tab's scale tests and measurements, so its shape is pinned here: about half
the documents isolated, R2 ``shared_participant`` the overwhelming majority of
edges, a hub of a few hundred, and a long-tailed tag set. All values synthetic.
"""
from __future__ import annotations

from collections import Counter

import pytest

from tests.graph_clique_fixture import clique_corpus

pytestmark = pytest.mark.nodb


def test_the_same_seed_gives_the_same_corpus() -> None:
    assert clique_corpus(seed=3) == clique_corpus(seed=3)
    assert clique_corpus(seed=3) != clique_corpus(seed=4)


@pytest.mark.parametrize("seed", [7, 8])
def test_the_default_corpus_has_the_measured_shape(seed: int) -> None:
    corpus = clique_corpus(seed=seed)
    degree: Counter[str] = Counter()
    for a, b, _ in corpus.r2:
        degree.update((a, b))
    for a, b in corpus.wiki:
        degree.update((a, b))
    tags = Counter(tag for doc_tags in corpus.tags for tag in doc_tags)

    assert len(corpus.ids) == 2200
    assert 0.45 <= len(degree) / len(corpus.ids) <= 0.55, "about half the corpus is connected"
    assert 25_000 <= len(corpus.r2) <= 50_000
    assert len(corpus.r2) / (len(corpus.r2) + len(corpus.wiki)) > 0.9, "R2 dominates"
    assert 200 <= max(degree.values()) <= 400, "a hub of a few hundred"
    assert min(c for _, _, c in corpus.r2) >= 1
    assert all(a < b for a, b, _ in corpus.r2), "R2 is canonical"
    assert len({(a, b) for a, b, _ in corpus.r2}) == len(corpus.r2), "R2 is deduped"
    assert sorted(tags.values())[-2] > 500, "two very large tags"
    assert sum(1 for n in tags.values() if 2 <= n <= 20) >= 50, "a band of small tags"
    assert sum(1 for n in tags.values() if n == 1) >= 50, "a single-use tail"


def test_every_name_is_synthetic() -> None:
    corpus = clique_corpus(n_docs=50)

    assert all(t.startswith("Synthetic meeting note ") for t in corpus.titles)
    assert all(tag.startswith("synthetic-") for doc_tags in corpus.tags for tag in doc_tags)
