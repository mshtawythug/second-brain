"""One of the **only two** ``brain.ui`` mutators; the other is ``ingest_service.py``.

Every operation here delegates to a function the CLI, the MCP server, or F8's
``vault/`` seams already own. Nothing is reimplemented, and nothing shells out
to the CLI:

===================  =========================================================
UI operation         Delegates to
===================  =========================================================
create               ``vault.note_builder.create_vault_note``
update (vault)       frontmatter merge → ``vault_edits.replace``
                     → ``vault.sync.sync_one_file``
update (ingested)    ``ingest.update_document`` / ``ingest.apply_tags``
draft toggle         ``ingest.update_document(new_draft=…)``
move / rename        ``vault.rename.plan_rename`` → ``apply_rename``
delete               ``vault.delete.delete_document``
===================  =========================================================

**Tier dispatch is the thing to get right.** For ``kind='vault'`` the *file* is
the source of truth — ``update_document`` deliberately skips mirror writes for
that tier — so a vault edit writes the file and re-syncs. For
``kind='ingested'`` the *row* is the source of truth and the mirror is
regenerated from it. Crossing those wires corrupts one tier or the other, which
is why every write goes through :func:`update_note`'s single dispatch rather
than through per-route logic.

Full-corpus operations must never run from a request handler: the recorded
``relink-derived`` ↔ watcher deadlock caused hours of ``graph_entities``
contention. ``sync_one_file`` — scoped to exactly one document — is the only
sync this module may call.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psycopg

from ..errors import (
    IdPrefixAmbiguous,
    IdPrefixNotFound,
    IdPrefixNotHex,
    IdPrefixTooShort,
    VaultNoteSyncError,
)
from ..queries import fetch_document, resolve_document_prefix
from ..sensitivity import CONFIDENTIAL, DEFAULT_SENSITIVITY, is_confidential
from ..vault import mirror_journal, mirrors
from ..vault.delete import delete_document
from ..vault.paths import assert_within_vault
from ..vault.rename import RenameError, apply_rename, plan_rename
from . import edit_metadata, vault_edits
from . import queries as ui_queries
from .demo_marker import is_demo_database
from .errors import UiBadRequest, UiConflict, UiForbidden, UiNotFound
from .render import extract_headings, render_markdown
from .render_cards import cards_enabled

if TYPE_CHECKING:  # pragma: no cover — typing only
    from .context import UiContext
    from .schemas import NoteCreate, NotePatch

logger = logging.getLogger(__name__)

#: Frontmatter keys the export layer owns. A UI edit merges *around* them
#: rather than through them, so a save cannot strip an id or a tier marker that
#: a later ``brain vault sync`` depends on.
_PROTECTED_FRONTMATTER = frozenset({"id", "kind", "source", "vault_path"})

#: The source kind the note payload reports for an authored vault note (UI-07).
#: Such a note has no ``sources`` row, so its stored kind is NULL. Not
#: ``manual``: that is a real source kind, and claiming these notes as
#: ``manual`` is the CLI's BL-76 defect. ``vault`` matches the icon the front
#: end draws for them (``SOURCE_ICONS.vault`` in ``js/icons.js``).
VAULT_SOURCE_KIND = "vault"

#: The withheld message. Vocabulary deliberately matches MCP ``brain_show``
#: so a client handles ONE spelling of "withheld" across both surfaces. Only
#: the *trigger* differs: MCP gates on an explicit ``include_confidential``
#: argument, the UI on whether the server is loopback-bound (see
#: ``UiContext.serve_confidential_bodies``).
_WITHHELD_NOTICE = (
    "body withheld: sensitivity=confidential and this server is not bound to "
    "loopback. Restart `brain ui` without --host, or pass "
    "--include-confidential."
)


def resolve_id(conn: psycopg.Connection[Any], prefix: str) -> str:
    """Resolve an id prefix, mapping the brain's errors onto HTTP ones.

    ``resolve_document_prefix`` enforces a 6-character minimum, which exists so
    a typo cannot match a wide swathe of the corpus.
    """
    try:
        return resolve_document_prefix(conn, prefix)
    except IdPrefixTooShort as exc:
        raise UiBadRequest(
            "Enter at least six characters of the note ID.", code="id_prefix_too_short",
        ) from exc
    except IdPrefixNotHex as exc:
        raise UiBadRequest(
            "Enter a hexadecimal note ID.", code="id_prefix_not_hex",
        ) from exc
    except IdPrefixAmbiguous as exc:
        raise UiBadRequest(
            "Multiple notes match. Use a longer note ID.", code="id_prefix_ambiguous",
        ) from exc
    except IdPrefixNotFound as exc:
        raise UiNotFound("Note not found. Check the ID.", code="note_not_found") from exc


def _vault_file(ctx: UiContext, vault_path: str | None) -> Path | None:
    """Absolute path of a vault mirror, guarded against traversal.

    ``vault_path`` comes from the database rather than from the request, but it
    is still validated: a row written by an older or buggier code path must not
    be able to make the UI read or write outside the vault.
    """
    if not vault_path:
        return None
    target = ctx.cfg.vault_path / vault_path
    assert_within_vault(target, ctx.cfg.vault_path)
    return target


def _source_kind_for(stored: str | None, tier: str) -> str | None:
    """The payload's ``source_kind``: ``vault`` for a sourceless vault note.

    An ingested note keeps its stored kind, and an ingested row with no source
    stays ``None``: only the vault tier has a meaning to substitute.
    """
    if stored is None and tier == "vault":
        return VAULT_SOURCE_KIND
    return stored


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def read_note(
    ctx: UiContext, conn: psycopg.Connection[Any], document_id: str
) -> dict[str, Any]:
    """Assemble the inspector payload for one document.

    For a vault-tier note the **file** supplies the body and therefore the
    ``body_hash``, matching what a later save will compare against. For an
    ingested-tier document the row supplies it. Getting this backwards would
    make every vault save look stale.
    """
    row = fetch_document(conn, document_id)
    if row is None:
        raise UiNotFound("no such document", code="note_not_found")

    meta = ui_queries.note_meta(conn, document_id)
    if meta is None:
        raise UiNotFound("no such document", code="note_not_found")
    vault_path, tier, draft = meta

    sensitivity = getattr(row, "sensitivity", DEFAULT_SENSITIVITY)
    try:
        path = _vault_file(ctx, vault_path)
    except (OSError, RuntimeError, ValueError):
        raise vault_edits.stale() from None
    frontmatter: dict[str, Any] = {}
    if tier == "vault" and vault_path and not (
        ctx.read_only and is_demo_database(ctx.cfg.database_url)
    ):
        source = vault_edits.snapshot(ctx.cfg.vault_path, Path(vault_path), document_id)
        frontmatter, body = source.fields, source.body
        if vault_edits.private_source(
            conn, ctx.cfg.vault_path, Path(vault_path), document_id, source,
        ):
            sensitivity = CONFIDENTIAL
    else:
        body = row.content or ""

    withheld = is_confidential(sensitivity) and not ctx.serve_confidential_bodies

    payload: dict[str, Any] = {
        "id": document_id,
        "title": row.title,
        "tier": tier,
        "content_type": row.content_type,
        "draft": draft,
        "tags": list(row.tags or []),
        "source_kind": _source_kind_for(row.source_kind, tier),
        "vault_path": vault_path,
        "ingested_at": row.ingested_at.isoformat() if row.ingested_at else None,
        # U2-11: the header's date is the one every listing row shows, the
        # document's own date when it has one. ``ingested_at`` alone is reset by
        # vault sync on every update, so it reads as "last touched".
        "date": _iso(row.doc_date or row.ingested_at),
        # Only a vault-tier note with a real file behind it can be edited in
        # place; an ingested row without a mirror has no user-authored source.
        #
        # ``read_only`` is part of BOTH answers, and leaving it out was not
        # cosmetic. These flags mean "can this be done HERE", not "in
        # principle": ``js/keys.js`` binds Cmd+E on ``state.note.editable``
        # ALONE, so an ``editable: true`` payload from a ``--read-only`` server
        # dropped the user into an editor whose every save the security
        # middleware then refused with a 403 — a dead end reached by keyboard,
        # invisible to a UI that had correctly hidden its Edit button.
        # ``movable`` carries the same defect for the same reason: a move is a
        # mutation, and the middleware refuses it before routing.
        "editable": (tier == "vault" or bool(vault_path)) and not ctx.read_only,
        "movable": tier == "vault" and bool(vault_path) and not ctx.read_only,
    }

    # The tier is reported whenever it is not the default, in BOTH modes — the
    # user should be able to see that a document exists and is confidential even
    # when they cannot read it here. Mirrors ``brain_show``, which emits
    # ``sensitivity`` only when it is meaningful.
    if sensitivity != DEFAULT_SENSITIVITY:
        payload["sensitivity"] = sensitivity

    if withheld:
        # Withholding is TOTAL. `body` is the obvious one; `summary` is the
        # trap, because ``documents.summary`` is LLM-generated FROM the body —
        # returning it beside a withheld body hands out a précis of exactly the
        # content being protected. `html` and `body_hash` are derived from the
        # body too, so neither is emitted. Search snippets are redacted
        # separately in ``routes_search`` (they come from ``chunks``).
        if not ctx.read_only:
            payload["body"] = None
        payload["html"] = ""
        payload["withheld"] = _WITHHELD_NOTICE
        return payload

    if tier == "ingested" and not ctx.read_only:
        token = mirror_journal.token(conn, document_id)
        if token:
            payload.update(mirror_pending=True, mirror_token=token)

    if not ctx.read_only:
        try:
            if tier == "vault" and vault_path:
                payload.update(edit_metadata.from_file(frontmatter))
        except UiConflict:
            # Sync requires a title. Preserve authorized reading without reviving
            # stale row metadata or issuing a version for an invalid snapshot.
            payload.update(title="Invalid note title", tags=[], content_type="note",
                           editable=False, movable=False)
        else:
            payload["metadata_hash"] = edit_metadata.version(
                document_id, tier, title=payload["title"], tags=payload["tags"],
                content_type=payload["content_type"],
            )
    targets = _wikilink_targets(body)
    resolved = ui_queries.resolve_link_targets(conn, targets) if targets else {}
    # ``body`` is the EDITOR's raw source and nothing else — every read surface
    # renders ``html``. A ``--read-only`` server has no editor (the middleware
    # refuses every non-safe method before routing, and ``editable`` above is
    # now False), so the field is unusable there by construction, while being
    # the largest thing on the wire: 570 KB against ~287 KB of ``html`` on the
    # largest document in this corpus. The key is OMITTED rather than nulled so
    # a client cannot mistake "not sent" for "empty note" — and so the
    # invariant holds for the withheld branch above too: a read-only payload
    # never carries a ``body`` key.
    #
    # ``body_hash`` stays. It is ~70 bytes, it is the optimistic-concurrency
    # token rather than content, and ``update_note`` reads it off this same
    # payload.
    if not ctx.read_only:
        payload["body"] = body
    payload["body_hash"] = (
        vault_edits.editor_hash(body)
        if tier == "vault" and vault_path and not ctx.read_only
        else vault_edits.reading_hash(body)
    )
    # RM-23: the "Copy path" button's absolute path. Loopback only
    # (``ctx.serve_abs_path``), and AFTER the withheld return above, so a
    # withheld note never carries it. Only for a file an editor could open.
    if ctx.serve_abs_path and path is not None and path.is_file():
        payload["abs_path"] = str(path.resolve())
    # ONE local, passed to BOTH walks — this hoist *is* the S4 guard, and it
    # lives here rather than inside ``extract_headings`` on purpose. Rendering
    # the stripped body while extracting headings from ``body`` would put an
    # entry at the top of every TOC pointing at an ``<h1>`` the HTML does not
    # contain: a link that scrolls nowhere, on essentially the whole vault.
    # Because both functions receive the same string, they see the same
    # ``heading_open`` sequence and mint the same ids by construction.
    # ``extract_headings`` deliberately strips nothing itself, so the decision
    # exists in exactly one place; do not move it in there.
    rendered = strip_redundant_title_heading(body, payload["title"])
    # ``content_type`` is passed for ONE reason: the email-thread <details>
    # rules in render.py fire only for the type the gmail assembler stamps.
    # Without it every document containing a `<details><summary>` block — a
    # hand-authored vault note included — was re-emitted with the
    # `thread-message` class and grew an email-only "Only my replies" control.
    # ``row.content_type`` is the document's own type, not a guess from its body.
    payload["html"] = render_markdown(
        rendered,
        resolver=lambda t: resolved.get(t.lower()),
        content_type=payload["content_type"],
        # U2-07: card lists for the home note or a vault note that opts in
        # through `cssclasses`; ingested content never does (render_cards).
        cards=cards_enabled(vault_path, tier, frontmatter),
    )
    # Placed AFTER the withheld early-return above, and it must stay there:
    # headings are derived from the body, so a TOC beside a withheld body would
    # hand out the confidential document's section titles — the same reasoning
    # that already withholds `summary`, `html` and `body_hash`.
    headings = extract_headings(rendered, content_type=payload["content_type"])
    payload["headings"] = [asdict(h) for h in headings]
    if row.summary is not None:
        payload["summary"] = row.summary
    return payload


def _wikilink_targets(body: str) -> list[str]:
    """Collect ``[[Target]]`` names so they can be resolved in one query.

    A deliberately loose scan: over-collecting costs one array parameter, while
    under-collecting would silently leave real links unresolved. Correct
    *rendering* is the parser's job (:mod:`brain.ui.render`), not this.
    """
    targets: list[str] = []
    cursor = 0
    while (start := body.find("[[", cursor)) != -1:
        end = body.find("]]", start + 2)
        if end == -1:
            break
        inner = body[start + 2 : end]
        target = inner.split("|")[0].strip()
        if target and "\n" not in target:
            targets.append(target)
        cursor = end + 2
    return targets


#: A CommonMark ATX heading: up to three leading spaces, one to six ``#``, then
#: a space and the heading text. The space is required — ``#Title`` is a
#: paragraph, not a heading, and must not be stripped.
_ATX_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(?P<text>.*))?$")


def _normalize_heading(text: str) -> str:
    """Collapse whitespace and case so ``#  My   Note`` matches ``My Note``."""
    return " ".join(text.split()).casefold()


def _drop_closing_sequence(text: str) -> str:
    """Remove a CommonMark closing ``###`` run, which is syntax, not content.

    Only a run preceded by whitespace closes a heading, so ``# C#`` keeps its
    hash and ``# Title ###`` does not.
    """
    stripped = text.rstrip()
    if not stripped.endswith("#"):
        return stripped
    trimmed = stripped.rstrip("#")
    if trimmed and not trimmed.endswith((" ", "\t")):
        return stripped
    return trimmed.rstrip()


def strip_redundant_title_heading(body: str, title: str | None) -> str:
    """Drop a leading heading that only repeats ``title``.

    Every note ``brain note new`` and ``brain daily`` produce opens with its own
    ``# Title`` (``vault.templates.NOTE_TEMPLATE`` / ``DAILY_TEMPLATE``), and
    every read surface also renders the title as a heading of its own — so the
    title appeared twice on essentially the whole vault.

    This is a **render-time** transform and nothing more: callers pass the
    stored body in and put the result into ``html``. ``body``, ``body_hash`` and
    the file on disk are all untouched, so a round-trip through the editor
    cannot silently delete the user's heading.

    Deliberately conservative — it fires only when the *first* non-blank line is
    an ATX heading whose text matches the title. A heading further down, a
    heading with different text, a setext underline, and a body with no heading
    at all are all returned verbatim.
    """
    if not body or not title:
        return body

    lines = body.split("\n")
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index >= len(lines):
        return body

    match = _ATX_HEADING.match(lines[index])
    if match is None:
        return body
    heading = _drop_closing_sequence(match.group("text") or "")
    if not heading or _normalize_heading(heading) != _normalize_heading(title):
        return body
    return "\n".join(lines[:index] + lines[index + 1 :])


def create_note(
    ctx: UiContext, conn: psycopg.Connection[Any], spec: NoteCreate
) -> dict[str, Any]:
    """Create a vault-tier note on disk and in the database, in one action."""
    from ..vault.note_builder import create_vault_note

    if spec.folder:
        assert_within_vault(ctx.cfg.vault_path / spec.folder, ctx.cfg.vault_path)

    try:
        document_id = create_vault_note(
            conn,
            cfg=ctx.cfg,
            vault_path=ctx.cfg.vault_path,
            title=spec.title,
            body=spec.body,
            tags=spec.tags,
            template=spec.template,
            folder=spec.folder,
            embedder=ctx.embedder,
        )
    except VaultNoteSyncError as exc:
        raise UiConflict(
            "Check the template and vault for a new file. Sync before retrying.",
            code="sync_failed",
        ) from exc

    meta = ui_queries.note_meta(conn, document_id)
    return {
        "id": document_id,
        "title": spec.title,
        "vault_path": meta[0] if meta else None,
    }


def _merge_frontmatter(
    existing: dict[str, Any], patch: NotePatch
) -> dict[str, Any]:
    """Apply a patch to a frontmatter dict, preserving key order.

    Key order is preserved because the file is a user-visible artefact under
    version control for many users; reordering it on every save would turn a
    one-line edit into a whole-file diff.
    """
    merged = dict(existing)
    if patch.title is not None:
        merged["title"] = patch.title
    if patch.tags is not None:
        merged["tags"] = patch.tags
    if patch.content_type is not None:
        merged["content_type"] = patch.content_type
    return merged


def update_note(
    ctx: UiContext,
    conn: psycopg.Connection[Any],
    document_id: str,
    patch: NotePatch,
) -> dict[str, Any]:
    """Save an edit, dispatching on tier. Raises 409 on a stale ``body_hash``."""
    current = read_note(ctx, conn, document_id)
    if "withheld" in current:
        # Editing a body you were not allowed to read would let a caller
        # overwrite confidential content sight-unseen — and the body_hash check
        # below cannot run, because no hash was issued.
        raise UiForbidden(
            "this document's body is withheld on a non-loopback bind and "
            "therefore cannot be edited here",
            code="body_withheld",
        )
    if "metadata_hash" not in current or patch.body_hash != current["body_hash"]:
        raise UiConflict(
            "this note changed on disk since you opened it",
            code="stale_write",
        )
    edit_metadata.require(patch, current["metadata_hash"])
    if patch.is_empty():
        return {
            "id": document_id,
            "fields_changed": [],
            "rechunked": False,
            "body_hash": current["body_hash"],
            "metadata_hash": current["metadata_hash"],
            "html": current["html"],
        }

    if current["tier"] == "vault":
        return _update_vault_note(ctx, conn, document_id, patch, current)
    return _update_ingested_note(ctx, conn, document_id, patch)


def _update_vault_note(
    ctx: UiContext,
    conn: psycopg.Connection[Any],
    document_id: str,
    patch: NotePatch,
    current: dict[str, Any],
) -> dict[str, Any]:
    """Vault tier: the file is the source of truth, so write it and re-sync."""
    from ..vault.sync import sync_one_file

    if not current["vault_path"]:
        raise UiNotFound("This note has no file behind it.", code="vault_file_missing")
    root = ctx.cfg.vault_path
    relative = Path(current["vault_path"])
    with vault_edits.serial_save(conn, document_id):
        original = vault_edits.snapshot(root, relative, document_id)
        if original.level == CONFIDENTIAL and not ctx.serve_confidential_bodies:
            raise UiForbidden("This note is withheld.", code="body_withheld")
        if (original.body != current.get("body")
                or vault_edits.editor_hash(original.body) != patch.body_hash):
            raise vault_edits.stale()
        edit_metadata.require(patch, edit_metadata.version(
            document_id, "vault", **edit_metadata.from_file(original.fields),
        ))
        merged = _merge_frontmatter(original.fields, patch)
        for key in _PROTECTED_FRONTMATTER:
            if key in original.fields:
                merged[key] = original.fields[key]
        submitted = patch.body if patch.body is not None else original.body
        text, saved_body = vault_edits.prepare(
            conn, document_id, merged, submitted, edit_body=patch.body is not None,
        )
        installed = vault_edits.replace(
            conn, document_id, root, relative, original, text, ctx.serve_confidential_bodies,
        )

        def guarded_read(path: Path) -> str:
            if path != root.resolve() / relative:
                raise vault_edits.sync_failed()
            saved = vault_edits.snapshot(root, relative, document_id)
            if saved.raw != text.encode() or not os.path.samestat(installed, saved.info):
                raise vault_edits.sync_failed()
            return text

        try:
            report = sync_one_file(
                conn,
                embedder=ctx.embedder,
                vault_path=root,
                file_path=root.resolve() / relative,
                owner_participants=ctx.cfg.owner_participants,
                graph_syncer=ctx.graph_syncer,
                link_rewrite=False,
                guarded_read=guarded_read,
            )
            if report.errors:
                raise vault_edits.sync_failed()
            refreshed = read_note(ctx, conn, document_id)
            if refreshed.get("body") != saved_body:
                raise vault_edits.sync_failed()
            vault_edits.verify_row(conn, document_id, relative, original.level, text)
            guarded_read(root.resolve() / relative)
        except Exception:
            # Disk has changed. No exception text here can be treated as public.
            raise vault_edits.sync_failed() from None

    changed = [
        name
        for name, value in (
            ("body", patch.body),
            ("title", patch.title),
            ("tags", patch.tags),
            ("content_type", patch.content_type),
        )
        if value is not None and current[name] != refreshed[name]
    ]
    return {
        **({"body": saved_body} if saved_body != submitted else {}),
        "id": document_id,
        "fields_changed": changed,
        "rechunked": bool(report.rechunked),
        "body_hash": refreshed["body_hash"],
        "metadata_hash": refreshed["metadata_hash"],
        "html": refreshed["html"],
    }


def _update_ingested_note(
    ctx: UiContext,
    conn: psycopg.Connection[Any],
    document_id: str,
    patch: NotePatch,
) -> dict[str, Any]:
    """Ingested tier: the row is the source of truth; the mirror follows it.

    Body/title and tags are ONE transaction. The UI runs its connection with
    ``autocommit = True`` (``server.py``), under which ``update_document``'s own
    ``with conn.transaction()`` commits the body and title the moment it
    returns. A failing ``apply_tags`` then left a half-applied edit committed —
    body and title saved, tags not — behind a 500 that told the user the save
    had failed. The explicit transaction here makes psycopg nest the inner one
    as a SAVEPOINT, so there is a single commit at the end and a tag failure
    rolls the body and title back with it.
    """
    from functools import partial

    from ..ingest import apply_tags, mirror_is_stale, update_document

    try:
        with mirrors.editing(
            conn, ctx.cfg.vault_path, document_id, allow_private=ctx.serve_confidential_bodies,
        ) as change, conn.transaction():
            change.lock()
            before = change.before
            if before is None or vault_edits.reading_hash(before.content) != patch.body_hash:
                raise vault_edits.stale()
            edit_metadata.require(patch, edit_metadata.version(
                document_id, "ingested", title=before.title, tags=list(before.tags or []),
                content_type=before.content_type,
            ))
            result = update_document(
                conn, document_id=document_id, embedder=ctx.embedder,
                new_title=patch.title, new_content=patch.body,
                new_content_type=patch.content_type, vault_root=None,
            )
            changed = list(result.fields_changed)
            if patch.tags is not None and set(patch.tags) - set(before.tags or []):
                # The established PATCH semantics add tags to the existing set.
                apply_tags(conn, document_id, add=patch.tags)
                changed.append("tags")
            if mirror_is_stale(fields_changed=changed, rechunked=result.rechunked):
                change.stage(document_id)
                if ctx.graph_syncer is not None and result.fields_changed:
                    change.on_pending.append(partial(ctx.graph_syncer.reconcile, conn, document_id))
    except ValueError as exc:
        raise UiBadRequest("Invalid document edit.", code="invalid_edit") from exc
    if ctx.graph_syncer is not None and result.fields_changed:
        ctx.graph_syncer.reconcile(conn, document_id)

    refreshed = read_note(ctx, conn, document_id)
    if "withheld" in refreshed:
        raise UiForbidden("This note is withheld.", code="body_withheld")
    return {
        "id": document_id,
        "fields_changed": changed,
        "rechunked": result.rechunked,
        "body_hash": refreshed["body_hash"],
        "metadata_hash": refreshed["metadata_hash"],
        "html": refreshed["html"],
    }


def set_draft(
    ctx: UiContext, conn: psycopg.Connection[Any], document_id: str, *, draft: bool
) -> dict[str, Any]:
    """Toggle draft ↔ published.

    ``draft`` gates every reading surface, and the vault mirror's ``draft:``
    frontmatter is regenerated so the files agree with the database.
    Idempotent: setting the
    value it already has is a no-op, matching ``cli._set_draft``.
    """
    from ..ingest import update_document

    update_document(
        conn,
        document_id=document_id,
        new_draft=draft,
        allow_private=ctx.serve_confidential_bodies,
        vault_root=ctx.cfg.vault_path,
        graph_syncer=ctx.graph_syncer,
    )
    return {"id": document_id, "draft": draft}


def move_note(
    ctx: UiContext,
    conn: psycopg.Connection[Any],
    document_id: str,
    *,
    new_title: str | None,
    new_folder: str | None,
) -> dict[str, Any]:
    """Rename and/or move a vault-tier note, rewriting inbound wiki links.

    Delegates wholly to F8's ``plan_rename`` / ``apply_rename``, which own the
    atomicity contract — snapshot every touched file, restore on any exception.
    A hand-rolled ``os.replace`` here would lose that, and would also fail to
    rewrite path-form ``[[folder/slug|Title]]`` backlinks in *other* files,
    because ``sync_one_file`` only re-materializes links *from* the file it
    syncs.
    """
    current = read_note(ctx, conn, document_id)
    if not current["movable"]:
        raise UiBadRequest(
            "only vault-tier notes can be moved; ingested paths are derived",
            code="move_not_supported_for_ingested_tier",
        )
    if new_folder:
        assert_within_vault(ctx.cfg.vault_path / new_folder, ctx.cfg.vault_path)

    try:
        op = plan_rename(
            conn,
            vault_path=ctx.cfg.vault_path,
            document_id=document_id,
            new_title=new_title or current["title"],
            new_folder=new_folder,
        )
        report = apply_rename(
            conn, embedder=ctx.embedder, vault_path=ctx.cfg.vault_path, op=op
        )
    # NO `except VaultPathEscape` arm here, deliberately. It was reachable —
    # `plan_rename`'s `assert_within_vault(new_abs, vault_path)` guards a
    # destination built with `with_name(slug)`, and `assert_within_vault`
    # RESOLVES SYMLINKS, so a legal stored path can still yield a destination
    # that resolves outside the vault when a symlink sits at the new name. But
    # it was REDUNDANT: `create_app`'s `exception_handlers` maps
    # `VaultPathEscape` to `_traversal_handler` globally, returning the same 400
    # and the same `folder_escapes_vault` code, so deleting the arm changes
    # exactly one field — `message` — which here was `str(exc)`, leaking the
    # ABSOLUTE vault path that `_traversal_handler` exists to withhold.
    #
    # The enforcement is `assert_within_vault`, not this translator; the escape
    # still raises and still refuses the write. Verified by execution that the
    # clause below cannot swallow it: `issubclass(VaultPathEscape, OSError)` is
    # False.
    except (RenameError, OSError) as exc:
        # NARROWED from a blanket `except Exception` carrying a BLE001
        # suppression, which
        # mapped ANYTHING to a 400 — so a TypeError from signature drift, or any
        # genuine bug in the rename path, became a tidy user-facing "move
        # failed" forever, with the `noqa` having already told the linter to
        # stop mentioning it. Same silent-failure shape as the telemetry
        # autocommit bug; cf. `test_warm_up_does_not_swallow_a_real_bug`.
        #
        # BOTH types are required, and `RenameError` alone would be a
        # regression. `vault/rename.py` raises exactly one custom type across
        # eight sites, which makes "narrow to RenameError" look complete — but
        # `apply_rename`'s contract is snapshot, restore, then RE-RAISE THE
        # ORIGINAL error, so a filesystem failure leaves as itself. MEASURED,
        # not inferred: a real write against a read-only file raises
        # `PermissionError`; `isinstance(exc, RenameError)` is False,
        # `isinstance(exc, OSError)` is True. Dropping OSError would turn every
        # disk-full and permission failure from a 400 into a 500.
        #
        # `RenameError` is the domain failure (collision, missing file, wrong
        # tier); `OSError` is the environmental one — genuinely the user's
        # problem and genuinely not a bug. Everything else now propagates as a
        # 500, which is the point.
        raise UiBadRequest(
            "Check the source, destination, title and permissions before retrying.",
            code="move_failed",
        ) from exc

    meta = ui_queries.note_meta(conn, document_id)
    return {
        "id": document_id,
        "vault_path": meta[0] if meta else None,
        "file_renamed": report.file_renamed,
        "files_rewritten": report.files_rewritten,
        "references_rewritten": report.references_rewritten,
    }


def delete_note(
    ctx: UiContext,
    conn: psycopg.Connection[Any],
    document_id: str,
    *,
    expected_title: str,
) -> dict[str, Any]:
    """Delete a document, its graph presence, and its vault mirror.

    The ``expected_title`` comparison is **server-side on purpose**. A UI-only
    confirmation protects nothing against a replayed, stale, or mis-targeted
    request — and this project has already destroyed a real note that way, on
    2026-06-09, by piping a blind confirm into ``brain capture review
    --limit 1``. Checking here means the wrong document cannot be deleted even
    if the client is wrong or malicious.

    The delete itself is F8's ``vault.delete.delete_document``, never
    reproduced: it owns the ordering (read title+path → DELETE → graph remove →
    unlink mirror), and skipping that last step is how "the next ``brain vault
    sync`` resurrects the deleted note" comes back.
    """
    current = read_note(ctx, conn, document_id)
    if expected_title != current["title"]:
        raise UiConflict(
            "the title you typed does not match this document; nothing deleted",
            code="title_mismatch",
        )

    report = delete_document(
        conn,
        allow_private=ctx.serve_confidential_bodies,
        document_id=document_id,
        vault_root=ctx.cfg.vault_path,
        graph_syncer=ctx.graph_syncer,
    )
    return {
        "deleted": True,
        "id": document_id,
        "title": report.title,
        "mirror_action": report.mirror_action,
        "mirror_unlinked": report.mirror_action == "unlinked",
    }
