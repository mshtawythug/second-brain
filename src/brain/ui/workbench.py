"""Full-scope analysis for a capped graph, mirroring static/workbench_model.js.

Inputs have passed the same visibility, deduplication and ordering steps as
the drawing. Use the drawing's serializer for all evidence, including the
revision. Keep only per-node statistics, selected partners and a bounded heap.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from starlette.datastructures import QueryParams

from ..vault.graph import GraphEdge
from .errors import UiBadRequest, UiConflict

LENSES = {"overview", "incoming", "outgoing", "missing", "suspicious", "evidence"}
FIELDS = {"revision", "lens", "show_unconnected", "selected", "tier", "source"}
Wire = dict[str, Any]


def _invalid() -> UiBadRequest:
    return UiBadRequest("Invalid workbench options", code="invalid_workbench")


def stale_graph() -> UiConflict:
    return UiConflict("Reload the graph before analyzing it", code="stale_graph")


@dataclass(frozen=True)
class WorkbenchQuery:
    revision: str
    lens: str
    show_unconnected: bool
    selected: int | None
    tiers: frozenset[str]
    sources: tuple[int, ...]
    missing_source: bool


def _index(raw: str) -> int:
    if not re.fullmatch(r"0|[1-9][0-9]{0,3}", raw) or int(raw) >= 3000:
        raise _invalid()
    return int(raw)


def parse_query(params: QueryParams) -> WorkbenchQuery:
    """Reject repeated scalars and unrecognized values without echoing request text."""
    if set(params) - FIELDS:
        raise _invalid()
    for name in FIELDS - {"source", "tier"}:
        if len(params.getlist(name)) > 1:
            raise _invalid()
    revision = params.get("revision", "")
    lens = params.get("lens", "")
    show = params.get("show_unconnected")
    if not re.fullmatch("[0-9a-f]{64}", revision) or lens not in LENSES or show not in {"0", "1"}:
        raise _invalid()
    tiers = params.getlist("tier")
    sources = params.getlist("source")
    if set(tiers) - {"vault", "ingested"} or len(tiers) != len(set(tiers)):
        raise _invalid()
    if len(sources) > 3000 or len(sources) != len(set(sources)):
        raise _invalid()
    missing = sources == ["missing"]
    return WorkbenchQuery(
        revision,
        lens,
        show == "1",
        _index(params["selected"]) if "selected" in params else None,
        frozenset(tiers),
        () if missing else tuple(map(_index, sources)),
        missing,
    )


def _weight(edge: GraphEdge) -> float:
    return edge.weight if edge.weight is not None else -1


@dataclass
class _Stats:
    incoming: int = 0
    outgoing: int = 0
    derived: int = 0
    low: bool = False

    @property
    def degree(self) -> int:
        # Count individual relationships here, not distinct neighbours.
        return self.incoming + self.outgoing + self.derived


@dataclass(frozen=True)
class FullGraph:
    nodes: list[Wire]  # drawing order, including rows beyond the node cap
    edges: list[GraphEdge]  # canonical and in stable edge-key order
    serialize: Callable[[GraphEdge], Wire]
    delivered: int
    corpus_linked: bool
    derived_built: bool
    checkpoint: Callable[[], None]

    def revision(self, *, policy: tuple[bool, bool], caps: tuple[int, int]) -> str:
        """Hash only wire-visible data. Serialize in batches to bound temporary memory."""
        flags = (self.corpus_linked, self.derived_built)
        digest = hashlib.sha256(json.dumps([policy, caps, flags]).encode())
        for start in range(0, len(self.nodes), 256):
            self.checkpoint()
            digest.update(json.dumps(self.nodes[start : start + 256]).encode())
        for start in range(0, len(self.edges), 256):
            self.checkpoint()
            batch = [self.serialize(e) for e in self.edges[start : start + 256]]
            digest.update(json.dumps(batch).encode())
        return digest.hexdigest()

    def _row(self, index: int) -> Wire:
        if index >= self.delivered:
            raise _invalid()
        return self.nodes[index]

    def analyze(self, query: WorkbenchQuery, revision: str) -> Wire:
        if revision != query.revision:
            raise stale_graph()
        selected = self._row(query.selected)["id"] if query.selected is not None else None
        sources = {self._row(i)["source"] for i in query.sources}
        if len(sources) != len(query.sources) or any(not s for s in sources):
            raise _invalid()
        titles = {
            n["id"]: n["title"] or "Untitled"
            for n in self.nodes
            if (not query.tiers or n["tier"] in query.tiers)
            and (
                n["source"] is None
                or (not query.missing_source and (not sources or n["source"] in sources))
            )
        }
        stats = {key: _Stats() for key in titles}
        incoming: set[str] = set()
        outgoing: set[str] = set()
        partners: dict[str, GraphEdge] = {}
        edge_count = 0
        for i, edge in enumerate(self.edges):
            if i % 256 == 0:
                self.checkpoint()
            a, b = edge.src_document_id, edge.dst_document_id
            if a not in stats or b not in stats:
                continue
            edge_count += 1
            if edge.link_kind == "derived":
                for key in (a, b):
                    stats[key].derived += 1
                    if edge.weight is not None and edge.weight < 0.5:
                        stats[key].low = True
                if selected in (a, b):
                    other = b if a == selected else a
                    if other not in partners or _weight(edge) > _weight(partners[other]):
                        partners[other] = edge
            else:
                stats[a].outgoing += 1
                stats[b].incoming += 1
                if a == selected:
                    outgoing.add(b)
                if b == selected:
                    incoming.add(a)

        if not query.show_unconnected and self.corpus_linked:
            stats = {k: v for k, v in stats.items() if v.degree}
        if selected not in stats:
            selected = None
        lens = query.lens
        lit: set[str] | None = None
        matches: int | None = None
        if lens in {"overview", "incoming", "outgoing"}:
            if selected is not None:
                lit = {
                    "incoming": incoming,
                    "outgoing": outgoing,
                    "overview": incoming | outgoing | partners.keys(),
                }[lens] | {selected}
                matches = len(lit) - 1
        else:
            if lens == "missing":
                lit = {k for k, s in stats.items() if not s.incoming or not s.outgoing}
            elif lens == "suspicious":
                lit = {k for k, s in stats.items() if s.low}
            else:
                lit = {k for k, s in stats.items() if s.derived}
            matches = len(lit)

        ranked_count: int | None = None
        ranked: list[Wire] = []
        if lit is not None and (
            lens in {"evidence", "suspicious"} or (lens == "missing" and selected is None)
        ):
            ranked_count, ranked = self._rank(selected, lens, lit, stats, titles)
        diagnostics = None
        if selected is not None:
            diagnostics = self._diagnostics(
                stats[selected],
                incoming,
                outgoing,
                partners,
                stats,
                titles,
            )
        return {
            "revision": revision,
            "lens": lens,
            "selected": query.selected if selected is not None else None,
            "visible_nodes": len(stats),
            "visible_edges": edge_count,
            "matches": matches,
            "lit_nodes": None
            if lit is None
            else [i for i, node in enumerate(self.nodes[: self.delivered]) if node["id"] in lit],
            "ranked_count": ranked_count,
            "ranked": ranked,
            "diagnostics": diagnostics,
        }

    def _rank(
        self,
        selected: str | None,
        lens: str,
        lit: set[str],
        stats: dict[str, _Stats],
        titles: dict[str, str],
    ) -> tuple[int, list[Wire]]:
        count = 0

        def eligible() -> Iterator[GraphEdge]:
            nonlocal count
            for i, edge in enumerate(self.edges):
                if i % 256 == 0:
                    self.checkpoint()
                if edge.link_kind != "derived":
                    continue
                if edge.src_document_id not in lit or edge.dst_document_id not in lit:
                    continue
                if lens == "suspicious" and (edge.weight is None or edge.weight >= 0.5):
                    continue
                count += 1
                yield edge

        def order(edge: GraphEdge) -> tuple[bool, float, int]:
            a, b = edge.src_document_id, edge.dst_document_id
            return selected not in (a, b), -_weight(edge), -(stats[a].degree + stats[b].degree)

        # nsmallest is stable. Input is already sorted by the same key as edgeKey in JS.
        best = heapq.nsmallest(40, eligible(), key=order)
        return count, [
            {
                **self.serialize(e),
                "src_title": titles[e.src_document_id],
                "dst_title": titles[e.dst_document_id],
            }
            for e in best
        ]

    def _diagnostics(
        self,
        subject: _Stats,
        incoming: set[str],
        outgoing: set[str],
        partners: dict[str, GraphEdge],
        stats: dict[str, _Stats],
        titles: dict[str, str],
    ) -> Wire:
        written = incoming | outgoing
        mutual = incoming & outgoing
        distinct = written | partners.keys()

        def order(key: str) -> tuple[int, float, str, str]:
            if key in written:
                group, score = (0 if key in mutual else 1), -float(stats[key].degree)
            else:
                group, score = 2, -_weight(partners[key])
            return group, score, unicodedata.normalize("NFC", titles[key]), key

        relations: list[Wire] = []
        for key in heapq.nsmallest(5, distinct, key=order):
            row: Wire = {"id": key, "title": titles[key]}
            if key in written:
                row.update(kind="written", mutual=key in mutual)
            else:
                edge = self.serialize(partners[key])
                fields = ("kind", "rule", "weight", "evidence")
                row.update({k: edge[k] for k in fields if k in edge})
            relations.append(row)
        return {
            "incoming": subject.incoming,
            "outgoing": subject.outgoing,
            "derived": subject.derived,
            "low": subject.low,
            "relations": relations,
            "more": len(distinct) - len(relations),
        }
