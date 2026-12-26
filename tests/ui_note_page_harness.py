"""Shared stub server for PR-R's note-page browser suites (U2-07, U2-11, U2-26, U2-28).

The real ``index.html``, ``css/`` and ``js/`` served off disk by
``serve_static_tree()``; every ``/api/*`` call answered by ``page.route`` from an
:class:`ApiStub`. No Postgres, no Ollama. Note bodies are rendered by the REAL
``brain.ui.render.render_markdown``, so the links and cards the browser clicks
are the ones the server emits. Every name, path and tag is synthetic.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from brain.ui.render import render_markdown
from tests.ui_boot import wait_for_boot
from tests.ui_middle_harness import result_row, search_payload

HOME_ID = "0a0a0a0a-0000-4000-8000-000000000001"
OTHER_ID = "0b0b0b0b-0000-4000-8000-000000000002"
DEEP_ID = "0c0c0c0c-0000-4000-8000-000000000003"

#: The facets stub needs a source bucket, or ``wait_for_boot`` never returns.
FACETS: dict[str, Any] = {
    "sources": [{"value": "manual", "count": 2}],
    "content_types": [{"value": "note", "count": 2}],
    "tags": [{"value": "retro", "count": 1}, {"value": "planning", "count": 1}],
}


def note_payload(note_id: str, title: str, body: str, **extra: Any) -> dict[str, Any]:
    """A read-mode note payload whose ``html`` is the real renderer's output."""
    cards = bool(extra.pop("cards", False))
    resolver = extra.pop("resolver", None)
    payload: dict[str, Any] = {
        "id": note_id, "title": title, "tier": "vault", "content_type": "note",
        "draft": False, "tags": [], "source_kind": "vault",
        "vault_path": f"{title.lower().replace(' ', '-')}.md",
        "ingested_at": "2026-03-04T10:00:00+00:00", "date": "2026-03-04T10:00:00+00:00",
        "editable": True, "movable": True, "body": body, "body_hash": "sha256:x",
        "html": render_markdown(body, resolver=resolver, cards=cards), "headings": [],
    }
    payload.update(extra)
    return payload


def tree_for(notes: list[dict[str, Any]], folders: tuple[str, ...] = ()) -> dict[str, Any]:
    """A ``/api/tree`` payload: every note at its ``vault_path``, plus empty folders."""
    root: dict[str, Any] = {"name": "", "path": "", "children": [], "notes": []}

    def folder(path: str) -> dict[str, Any]:
        node = root
        walked: list[str] = []
        for part in [p for p in path.split("/") if p]:
            walked.append(part)
            found = next((c for c in node["children"] if c["name"] == part), None)
            if found is None:
                found = {"name": part, "path": "/".join(walked), "children": [], "notes": []}
                node["children"].append(found)
            node = found
        return node

    for name in folders:
        folder(name)
    for note in notes:
        path = note["vault_path"]
        if path is None:  # an ingested row with no vault mirror is not in the tree
            continue
        parent = folder(path.rsplit("/", 1)[0] if "/" in path else "")
        parent["notes"].append({"id": note["id"], "title": note["title"], "path": path,
                                "draft": False, "tier": note["tier"], "date": "2026-03-04"})
    root["count"] = max(1, len(notes))
    return root


@dataclass
class ApiStub:
    """Answers ``/api/*``; records every non-GET request."""

    notes: dict[str, dict[str, Any]]
    folders: tuple[str, ...] = ()
    read_only: bool = False
    move_status: int = 200
    move_error: str = "a note with that name already exists there"
    #: A fixed ``/api/tree`` answer, for a tree that lacks some open note's folder.
    tree: dict[str, Any] | None = None
    writes: list[tuple[str, str, Any]] = field(default_factory=list)

    def handle(self, route: Any) -> None:
        request = route.request
        path = "/" + request.url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
        if request.method != "GET":
            body = json.loads(request.post_data) if request.post_data else None
            self.writes.append((request.method, path, body))
            self._write(route, path, body)
            return
        answer = self._read(path)
        if answer is None:
            route.fulfill(status=404, body="{}", content_type="application/json")
            return
        route.fulfill(status=200, body=json.dumps(answer), content_type="application/json")

    def _read(self, path: str) -> Any:
        if path == "/api/health":
            return {"status": "ok", "read_only": self.read_only, "notices": []}
        if path == "/api/tree":
            if self.tree is not None:
                return self.tree
            return tree_for(list(self.notes.values()), self.folders)
        if path == "/api/facets":
            return FACETS
        # The tag index (the idle Tag picker's counts since PR-P), and a search
        # that always finds one synthetic note, so a test can put a search on
        # screen before following a link.
        if path == "/api/tags":
            return {"tags": FACETS["tags"], "count": len(FACETS["tags"])}
        if path == "/api/search":
            return search_payload([result_row(1)])
        match = re.fullmatch(r"/api/notes/([^/]+)", path)
        return self.notes.get(match.group(1)) if match else None

    def _write(self, route: Any, path: str, body: Any) -> None:
        if path.endswith("/move") and self.move_status != 200:
            error = {"error": {"code": "move_conflict", "message": self.move_error}}
            route.fulfill(status=self.move_status, body=json.dumps(error),
                          content_type="application/json")
            return
        if path.endswith("/draft"):
            note_id = path.split("/")[3]
            self.notes[note_id] = {**self.notes[note_id], "draft": body["draft"]}
        route.fulfill(status=200, body=json.dumps({"ok": True}),
                      content_type="application/json")


def boot(browser: Any, origin: str, stub: ApiStub, *, width: int = 1440, height: int = 900,
         query: str = "", init_script: str | None = None) -> Any:
    """A booted app page with ``stub`` answering the API."""
    context = browser.new_context(viewport={"width": width, "height": height})
    if init_script is not None:
        context.add_init_script(init_script)
    page = context.new_page()
    page.route("**/api/**", stub.handle)
    page.goto(f"{origin}/static/index.html{query}")
    wait_for_boot(page)
    return page


def open_note(page: Any, note_id: str, title: str) -> None:
    """Open ``note_id`` the way a click would, and wait for its title."""
    page.evaluate(
        """async (id) => {
            const inspector = await import("/static/js/inspector.js");
            await inspector.openNote(id);
        }""",
        note_id,
    )
    page.wait_for_function(
        "(t) => document.querySelector('#inspector .note-title')?.textContent === t",
        arg=title, timeout=8000,
    )


def store_state(page: Any, expression: str) -> Any:
    """Evaluate ``expression`` against the live store's ``state``."""
    return page.evaluate(
        f"""async () => {{
            const {{ state }} = await import("/static/js/store.js");
            return {expression};
        }}"""
    )
