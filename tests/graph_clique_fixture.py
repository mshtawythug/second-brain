"""A synthetic clique-shaped corpus for the Graph tab at scale (GS-00; a minimal GS-08).

Deliberately not a ``test_*`` module: it holds no tests. The browser harness
(``tests/ui_graph_tab_harness.clique_graph``), the measuring scripts
(``scripts/measure_graph_server.py --shape clique``) and the fixture's own test
(``tests/test_graph_clique_fixture.py``) import it.

``tests/ui_graph_tab_harness.big_graph`` wires random near-neighbour links, which
never shows the real failure: R2 ``shared_participant`` is pairwise, so one
participant present in many documents makes a clique. This corpus reproduces that
shape on purpose:

* about half the documents are isolated (no participant, no link);
* each connected document has 1-2 synthetic participants; participant 0 (the
  "owner") is in ``owner_share`` of them, the rest follow a flattened Zipf
  popularity (weight 1 / (rank + 10));
* an R2 edge joins every pair of documents that share a participant, carrying
  ``shared_count`` = the size of the overlap;
* wiki links at about 0.6 per connected document;
* tags with a long tail: two very large tags, a band of 2-20-note tags, and many
  single-use ones (Plain's Tags chip: Off · Small · All).

Pure and deterministic per seed: the same arguments always give the same corpus.
Every id, title, participant and tag is synthetic; nothing comes from a real corpus.
"""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from itertools import combinations

#: Defaults reproduce the measured shape (research §1.1): ~2,200 documents, ~half
#: isolated, ~30k deduped edges of which 90%+ are R2, a hub degree of ~300.
DEFAULT_DOCS = 2200
DEFAULT_PARTICIPANTS = 160
DEFAULT_OWNER_SHARE = 0.2
DEFAULT_SEED = 7


@dataclass(frozen=True)
class CliqueCorpus:
    """Documents, written links and R2 edges, as plain values."""

    ids: tuple[str, ...]
    titles: tuple[str, ...]
    tags: tuple[tuple[str, ...], ...]
    wiki: tuple[tuple[str, str], ...]
    #: ``(low_id, high_id, shared_count)``, canonical order, deduped.
    r2: tuple[tuple[str, str, int], ...]


def _doc_id(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _tags_for(rng: random.Random, n: int) -> tuple[str, ...]:
    """Two big tags, a mid band and a long single-use tail."""
    tags: list[str] = []
    if rng.random() < 0.28:
        tags.append("synthetic-big-a")
    if rng.random() < 0.27:
        tags.append("synthetic-big-b")
    if rng.random() < 0.5:
        tags.append(f"synthetic-mid-{rng.randrange(120)}")
    if rng.random() < 0.05:
        tags.append(f"synthetic-solo-{n}")
    return tuple(tags)


def clique_corpus(
    n_docs: int = DEFAULT_DOCS,
    n_participants: int = DEFAULT_PARTICIPANTS,
    owner_share: float = DEFAULT_OWNER_SHARE,
    seed: int = DEFAULT_SEED,
) -> CliqueCorpus:
    """The corpus for these parameters (see the module docstring)."""
    rng = random.Random(seed)
    ids = tuple(_doc_id(rng) for _ in range(n_docs))
    titles = tuple(f"Synthetic meeting note {n:04d} with a deliberately long title"
                   for n in range(n_docs))
    tags = tuple(_tags_for(rng, n) for n in range(n_docs))
    weights = [1.0 / (rank + 10) for rank in range(1, n_participants)]
    members: dict[int, list[int]] = {}
    connected: list[int] = []
    for doc in range(n_docs):
        if rng.random() < 0.5:
            continue
        connected.append(doc)
        people = set(rng.choices(range(1, n_participants), weights=weights, k=rng.randint(1, 2)))
        if rng.random() < owner_share:
            people.add(0)
        for person in people:
            members.setdefault(person, []).append(doc)
    shared: dict[tuple[int, int], int] = {}
    for docs in members.values():
        for a, b in combinations(sorted(docs), 2):
            shared[(a, b)] = shared.get((a, b), 0) + 1
    r2 = tuple(sorted(
        (min(ids[a], ids[b]), max(ids[a], ids[b]), count) for (a, b), count in shared.items()
    ))
    wiki: set[tuple[str, str]] = set()
    for _ in range(int(0.6 * len(connected))):
        a, b = rng.sample(connected, 2)
        wiki.add((ids[a], ids[b]))
    return CliqueCorpus(ids=ids, titles=titles, tags=tags, wiki=tuple(sorted(wiki)), r2=r2)
