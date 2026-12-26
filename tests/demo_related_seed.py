"""Seed the `brain demo` sandbox with a synthetic cluster for the Related card (PR-O review aid).

The demo sandbox never shows a "Related" card. Related needs a candidate in BOTH
legs (``brain.related._MIN_RRF_SCORE`` 0.020 is above the 1/61 a single leg can
score), and the demo's hash embedder (:class:`brain.demo.embedder.DemoEmbedder`)
puts no two documents near each other, so the vector leg never clears the floor.
This script adds a small, wholly synthetic "Harborlight" cluster through the real
:func:`brain.ingest.ingest_document`, with an embedder that places every cluster
note near one shared direction, and gives each note a vault path, which is what
makes a document a Related candidate.

The bodies are written the way vault notes are (headings, bold, lists, wikilinks
with ``_ingested/`` paths, a quote), so a reviewer can see the snippets come out
as plain text. Two GENERATED pages are seeded on purpose, a daily brief and a
People Hub page, each as close to the cluster as any member: neither may appear
in the card (spec U2-05(b)).

Refuses any database that is not the demo sandbox (port 55433, database
``second_brain_demo``). Idempotent: a re-run finds every note by its external id.

usage: python tests/demo_related_seed.py postgresql://brain:brain@127.0.0.1:55433/second_brain_demo

Prints the source note's id: open ``?id=<id>`` in a `brain ui` started on the sandbox.
"""

from __future__ import annotations

import hashlib
import random
import sys
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict

from brain.demo.embedder import DemoEmbedder
from brain.demo_identity import DEFAULT_DEMO_PORT, DEMO_DB_NAME
from brain.ingest import ExtractedDoc, ingest_document

#: Every cluster note says this; no other document in the demo corpus does.
CLUSTER_WORD = "Harborlight"
#: How far a cluster note sits from the shared direction (cosine stays above 0.99).
NOISE = 0.05


@dataclass(frozen=True)
class SeedNote:
    external_id: str
    source: str
    title: str
    vault_path: str
    body: str


SOURCE_NOTE = SeedNote(
    "demo-related-00", "manual", "Harborlight retrofit programme review",
    "projects/harborlight/Harborlight retrofit programme review.md",
    "## Scope\n\nThe **Harborlight** retrofit replaces the pier lamps, the tide gauges and "
    "the harbour office wiring.\n\n## Decisions\n\n- Phase one starts on the north pier.\n"
    "- See [[projects/harborlight/Pier lamp budget|the lamp budget]].\n\n"
    "## Risks\n\nWinter storms can stop the work for weeks at a time.\n",
)

CLUSTER = (
    SeedNote(
        "demo-related-01", "manual", "Pier lamp budget",
        "projects/harborlight/Pier lamp budget.md",
        "## Budget\n\n**Harborlight** lamp costs, by pier:\n\n- North pier: twelve lamps\n"
        "- South pier: eight lamps\n\n> Prices hold until the end of the quarter.\n",
    ),
    SeedNote(
        "demo-related-02", "slack", "Tide gauge calibration thread",
        "_ingested/slack/2026-06-04-demoslac-tide-gauge-calibration.md",
        "_Source:_ [[_ingested/slack/2026-06-04-demoslac-tide-gauge-calibration|#harbour-ops]]"
        "\n\nThe **Harborlight** gauges drift after a storm; calibrate them weekly and log "
        "the offset in the `gauge-log` sheet before the morning tide.\n",
    ),
    SeedNote(
        "demo-related-03", "manual", "Harbour office wiring survey",
        "projects/harborlight/Harbour office wiring survey.md",
        "# Harbour office wiring survey\n\n1. The old fuse board fails the **Harborlight** "
        "load test.\n2. Rewire the east wall first.\n3. Keep the radio room live throughout "
        "the work, with a temporary feed from the pier cabinet, because the harbour master "
        "needs it during every tide and every storm warning of the season.\n",
    ),
    SeedNote(
        "demo-related-04", "manual", "q3-harborlight-lessons",
        "topics/q3-harborlight-lessons.md",
        "## Lessons\n\n- *Order cable early.* The Harborlight supplier ships in batches.\n"
        "- Storm days need a plan B.\n",
    ),
    SeedNote(
        "demo-related-05", "slack", "North pier storm closure",
        "_ingested/slack/2026-06-09-demoslac-north-pier-storm-closure.md",
        "**Harborlight** work paused: north pier closed for the storm. "
        "[[people/Sam Sample|Sam]] will reopen it once the gauges read safe.\n",
    ),
)

#: Generated pages, as close to the cluster as any member. Never Related candidates.
GENERATED = (
    SeedNote(
        "demo-related-90", "manual", "Brain Brief · Dec 10",
        "daily/2026/2026-12-10-brief.md",
        "## Recent captures\n\n- Harborlight retrofit programme review\n- Pier lamp budget\n"
        "- Tide gauge calibration thread\n- Harbour office wiring survey\n",
    ),
    SeedNote(
        "demo-related-91", "manual", "Harbor Pilot",
        "people/Harbor Pilot.md",
        "# Harbor Pilot\n\nMentioned in every Harborlight note.\n",
    ),
)


class ClusterEmbedder:
    """:class:`DemoEmbedder`, except that a text naming :data:`CLUSTER_WORD` lands
    next to one shared direction, so the cluster clears the cosine floor."""

    produces_embeddings = True

    def __init__(self) -> None:
        self._base = DemoEmbedder()
        self.dim = self._base.dim

    def count_tokens(self, text: str) -> int:
        return self._base.count_tokens(text)

    def embed(self, texts: list[str], *, input_type: str) -> list[list[float]]:
        plain = self._base.embed(texts, input_type=input_type)
        return [self._near(text) if CLUSTER_WORD.lower() in text.lower() else vector
                for text, vector in zip(texts, plain, strict=True)]

    def _near(self, text: str) -> list[float]:
        seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
        rng = random.Random(seed)
        raw = [1.0 + NOISE * rng.uniform(-1.0, 1.0) for _ in range(self.dim)]
        norm = sum(v * v for v in raw) ** 0.5
        return [v / norm for v in raw]


def refuse_unless_demo(dsn: str) -> None:
    """Exit unless ``dsn`` names exactly one host, the demo port, and the demo database.

    Parsed with psycopg's own ``conninfo_to_dict`` (the parse it connects with),
    never ``urlsplit``: a URL parse misses ``?port=``/``?dbname=`` overrides. A port
    and a host are required (absent, ``PGPORT``/``PGHOST`` would fill them), and ``service=`` and
    multi-host lists are refused, since either can point somewhere the string does
    not name.
    """
    try:
        params = conninfo_to_dict(dsn)
    except psycopg.ProgrammingError as error:
        raise SystemExit(f"refusing: not a connection string ({error})") from error
    if "service" in params:
        raise SystemExit("refusing: service= is not allowed; name the demo host and port")
    if any("," in str(params.get(key, "")) for key in ("host", "hostaddr", "port")):
        raise SystemExit("refusing: one server only (no multi-host list)")
    if not (params.get("host") or params.get("hostaddr")):
        raise SystemExit("refusing: a host is required (PGHOST would choose one)")
    port = str(params.get("port", ""))
    if port != str(DEFAULT_DEMO_PORT) or params.get("dbname") != DEMO_DB_NAME:
        raise SystemExit(
            f"refusing: {DEMO_DB_NAME} on port {DEFAULT_DEMO_PORT} only "
            f"(got db={params.get('dbname')!r} port={port!r})"
        )


def seed(conn: psycopg.Connection[Any]) -> str:
    """Ingest every note and give it its vault path. Returns the source note's id."""
    embedder = ClusterEmbedder()
    ids: dict[str, str] = {}
    for note in (SOURCE_NOTE, *CLUSTER, *GENERATED):
        result = ingest_document(
            conn,
            embedder=embedder,
            doc=ExtractedDoc(title=note.title, content=note.body, content_type="note",
                             source_path=None, metadata={}),
            source_kind=note.source,
            source_external_id=note.external_id,
            enrich=False,
            enricher=None,
            vault_root=None,
            graph_syncer=None,
        )
        conn.execute("UPDATE documents SET vault_path = %s WHERE id = %s",
                     (note.vault_path, result.document_id))
        ids[note.external_id] = str(result.document_id)
    return ids[SOURCE_NOTE.external_id]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.split("usage: ")[1].splitlines()[0], file=sys.stderr)
        return 2
    refuse_unless_demo(argv[1])
    with psycopg.connect(argv[1], autocommit=True) as conn:
        print(seed(conn))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
