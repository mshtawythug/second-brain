"""`create_app` — the route table, middleware stack, and static mount.

Route methods are declared **explicitly** on every entry. That is what makes the
"a GET can never mutate" guarantee structural: Starlette answers 405 for any
method a route did not list, so the property holds for routes added later
without anyone having to remember it.
"""
from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..errors import VaultPathEscape
from ..vault.mirror_journal import MirrorError
from . import (
    routes_ask,
    routes_discovery,
    routes_graph,
    routes_ingest,
    routes_jobs,
    routes_links,
    routes_meta,
    routes_notes,
    routes_related,
    routes_search,
    routes_tree,
    routes_upload,
)
from .context import UiContext
from .errors import UiError, UiNotFound
from .ingest_limits import STOP_TIMEOUT_S
from .security import SecurityHeadersMiddleware, build_middleware

if TYPE_CHECKING:  # pragma: no cover — typing only
    from starlette.types import ASGIApp, Scope

logger = logging.getLogger(__name__)


def static_dir() -> Path:
    """Locate the packaged static assets.

    Resolved through ``importlib.resources`` rather than ``__file__`` so the
    assets are found identically in a source checkout and inside an installed
    wheel — mirroring ``db.migrations_dir()`` and ``brain.demo``. This
    repository has already shipped one broken wheel for exactly this class of
    mistake (commit ``ed8195f``, migrations missing from the wheel); the failure
    mode here would be a blank page with no error, which is why it also gets a
    dedicated test.
    """
    return Path(str(files("brain.ui") / "static"))


async def _ui_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render a :class:`UiError` as the one JSON envelope every route uses."""
    assert isinstance(exc, UiError)
    return JSONResponse(exc.to_payload(), status_code=exc.status)


async def _mirror_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, MirrorError)
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status,
        headers={"Cache-Control": "private, no-store"},
    )


async def _http_error_handler(request: Request, exc: Exception) -> Response:
    """Render Starlette's own 404/405 in the same envelope shape.

    Without this, a 405 from the router would come back as Starlette's HTML
    default — a different shape from every other error the client sees, and one
    the front end would have to special-case.
    """
    assert isinstance(exc, HTTPException)
    code = {404: "not_found", 405: "method_not_allowed"}.get(
        exc.status_code, "http_error"
    )
    return JSONResponse(
        {"error": {"code": code, "message": exc.detail}}, status_code=exc.status_code
    )


async def _traversal_handler(request: Request, exc: Exception) -> JSONResponse:
    """A path-traversal refusal is a 400, wherever in the stack it was raised.

    Registered centrally rather than caught at each call site on purpose.
    ``assert_within_vault`` is invoked from several places in the service layer —
    on ``folder`` at create, on ``new_folder`` at move, and defensively on the
    stored ``vault_path`` when opening a file — and one un-wrapped call site
    would turn a *blocked attack* into a 500 with a traceback. Handling the
    exception type once means a new call site is covered the moment it is added.

    The message deliberately does not echo the resolved absolute path, which
    would disclose the vault's location on disk.
    """
    return JSONResponse(
        {
            "error": {
                "code": "folder_escapes_vault",
                "message": "that path resolves outside the vault",
            }
        },
        status_code=400,
    )


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Never put paths, exception text or tracebacks in public responses or logs."""
    logger.error("brain ui: unhandled request error (%s)", type(exc).__name__)
    return JSONResponse(
        {
            "error": {
                "code": "internal_error",
                "message": "Internal server error.",
            }
        },
        status_code=500,
    )


async def index(request: Request) -> Response:
    """Serve the single HTML shell.

    The shell is a constant file with no interpolation — there is exactly one
    template in this app and it is not a template. That is what removes the
    server-side-injection surface a Jinja page would have, and it is why the CSP
    can forbid inline script and style outright.
    """
    shell = static_dir() / "index.html"
    if not shell.is_file():  # pragma: no cover — packaging failure
        raise UiNotFound(
            "the UI assets are missing from this installation",
            code="assets_missing",
        )
    return _ASSETS.file_response(shell, shell.stat(), request.scope)


async def favicon(request: Request) -> Response:
    """Serve the packaged ``favicon.ico`` at the root (U2-01).

    The shell links its icons under ``/static/``; this route is for the tools
    that ignore the links and ask ``/favicon.ico`` anyway, which logged a 404
    on every load.
    """
    icon = static_dir() / "favicon.ico"
    if not icon.is_file():  # pragma: no cover — packaging failure
        raise UiNotFound("the favicon is missing from this installation", code="assets_missing")
    return _ASSETS.file_response(icon, icon.stat(), request.scope)


#: U2-35. Every file this app serves (the shell at ``/``, ``/favicon.ico`` and the
#: whole ``/static`` mount) says ``no-cache``: a browser may keep its copy but must
#: revalidate it on every load. Without any ``Cache-Control`` a browser applies
#: heuristic freshness to a response carrying ``Last-Modified`` and served a stale
#: ``index.html`` after an upgrade until a hard refresh. The validators stay, so a
#: revalidation of an unchanged file is a bodiless 304. Not ``no-store``: that
#: forbids the cache outright and makes every load a full download.
_REVALIDATE = "no-cache"

#: Content types this app fixes regardless of the host's MIME database.
_FIXED_CONTENT_TYPES = {
    # Python 3.11 and 3.12 know no ``.woff2``: without a host MIME entry Starlette
    # labels the font ``application/octet-stream``.
    ".woff2": "font/woff2",
    # The host decides between ``image/x-icon`` and ``image/vnd.microsoft.icon``;
    # the root favicon route always answered the former.
    ".ico": "image/x-icon",
}


class _StaticAssets(StaticFiles):
    """``StaticFiles`` with one caching policy and host-independent content types.

    Content types are set here rather than with ``mimetypes.add_type``, which is
    process-global and is undone by the next ``mimetypes.init()``. The shell and
    root favicon routes answer through :meth:`file_response` too, so they share
    the conditional-request (304) handling and :data:`_REVALIDATE`.
    """

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        # On the 304 too: a 304 updates the stored response's headers.
        response.headers["cache-control"] = _REVALIDATE
        # Not a 304: it carries no body, and no Content-Type to correct.
        fixed = _FIXED_CONTENT_TYPES.get(Path(full_path).suffix)
        if response.status_code == 200 and fixed is not None:
            response.headers["content-type"] = fixed
        return response


#: The one instance the shell and root favicon routes answer through.
_ASSETS = _StaticAssets(directory=static_dir(), check_dir=False)


def _lifespan(context: UiContext) -> Any:
    """Start the job worker with the app, and stop it on shutdown (Ingest spec §4.6).

    Shutdown refuses new submits, cancels the queue, asks the running job to stop
    and joins it for :data:`STOP_TIMEOUT_S`. A job still inside extraction or its
    post-commit summary can outlast that; its id is named, and the daemon thread
    dies with the process, rolling back any transaction in flight.

    The upload staging area (RM-13, §7.4) is swept of dead processes' roots at
    startup, and its own root is removed AFTER the jobs stop, so a job that
    finished in the join window still found its file.
    """

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        jobs = context.jobs
        uploads = context.uploads
        if uploads is not None:
            uploads.sweep()
        if jobs is not None:
            jobs.start()
        try:
            yield
        finally:
            if jobs is not None:
                for job_id in jobs.stop(timeout=STOP_TIMEOUT_S):
                    logger.warning(
                        "brain ui: job %s was still running at shutdown; its outcome "
                        "is unknown. Re-submit to be sure; identical content is a "
                        "no-op.",
                        job_id,
                    )
            if uploads is not None:
                uploads.close()

    return lifespan


class _UiApp(Starlette):
    """Secure responses from the framework error handler as well as routed requests."""

    def build_middleware_stack(self) -> ASGIApp:
        return SecurityHeadersMiddleware(super().build_middleware_stack())


def create_app(context: UiContext) -> Starlette:
    """Build the application for ``context``."""
    routes = [
        Route("/", index, methods=["GET"]),
        Route("/favicon.ico", favicon, methods=["GET"]),
        Route("/api/health", routes_meta.health, methods=["GET"]),
        Route("/api/status", routes_meta.status, methods=["GET"]),
        Route("/api/facets", routes_meta.facets, methods=["GET"]),
        Route("/api/watcher", routes_meta.watcher, methods=["GET"]),
        Route("/api/tree", routes_tree.tree, methods=["GET"]),
        Route("/api/graph", routes_graph.all_graph, methods=["GET"]),
        Route("/api/graph/workbench", routes_graph.workbench_graph, methods=["GET"]),
        Route("/api/search", routes_search.search, methods=["GET"]),
        Route("/api/recent", routes_discovery.recent, methods=["GET"]),
        Route("/api/tags", routes_discovery.tags, methods=["GET"]),
        Route("/api/tags/{tag}", routes_discovery.tag_documents, methods=["GET"]),
        Route("/api/notes", routes_notes.create_note, methods=["POST"]),
        Route("/api/notes/{id_prefix}/mirror/retry", routes_notes.retry_mirror, methods=["POST"]),
        Route(
            "/api/notes/{id_prefix}/draft", routes_notes.set_draft, methods=["POST"]
        ),
        Route("/api/notes/{id_prefix}/move", routes_notes.move_note, methods=["POST"]),
        # Declared before the bare `/api/notes/{id_prefix}` only for reading
        # order — it is NOT a precedence fix and must not be read as one.
        # Starlette's default `str` path convertor compiles to `[^/]+`, so a path
        # parameter can never match a "/"; `/api/notes/{id_prefix}` cannot swallow
        # `/api/notes/<id>/links` at any declaration order. The two patterns are
        # disjoint.
        Route(
            "/api/notes/{id_prefix}/links", routes_links.note_links, methods=["GET"]
        ),
        Route("/api/notes/{id_prefix}/graph", routes_graph.note_graph, methods=["GET"]),
        Route("/api/notes/{id_prefix}/related", routes_related.note_related, methods=["GET"]),
        Route(
            "/api/notes/{id_prefix}",
            routes_notes.get_note,
            methods=["GET"],
        ),
        Route(
            "/api/notes/{id_prefix}",
            routes_notes.update_note,
            methods=["PUT"],
            name="update_note",
        ),
        Route(
            "/api/notes/{id_prefix}",
            routes_notes.delete_note,
            methods=["DELETE"],
            name="delete_note",
        ),
        Route("/api/ingest/config", routes_ingest.ingest_config, methods=["GET"]),
        Route("/api/ingest/paste", routes_ingest.paste, methods=["POST"]),
        Route("/api/ingest/inbox", routes_ingest.inbox_list, methods=["GET"]),
        Route("/api/ingest/inbox", routes_ingest.inbox_submit, methods=["POST"]),
        # The ONE non-JSON route (security.UPLOAD_ROUTE, Ingest spec §7.2).
        Route("/api/ingest/uploads", routes_upload.stage_upload, methods=["POST"]),
        Route(
            "/api/ingest/uploads/{upload_id}",
            routes_upload.discard_upload,
            methods=["DELETE"],
        ),
        Route("/api/ingest/file", routes_upload.submit_upload, methods=["POST"]),
        Route("/api/ask/config", routes_ask.ask_config, methods=["GET"]),
        Route("/api/ask", routes_ask.submit, methods=["POST"]),
        Route("/api/jobs", routes_jobs.list_jobs, methods=["GET"]),
        Route("/api/jobs/{job_id}", routes_jobs.get_job, methods=["GET"]),
        Route("/api/jobs/{job_id}/cancel", routes_jobs.cancel_job, methods=["POST"]),
        Mount(
            "/static",
            app=_ASSETS,
            name="static",
        ),
    ]

    app = _UiApp(
        routes=routes,
        middleware=build_middleware(context),
        exception_handlers={
            UiError: _ui_error_handler,
            MirrorError: _mirror_error,
            VaultPathEscape: _traversal_handler,
            HTTPException: _http_error_handler,
            Exception: _unhandled_error_handler,
        },
        lifespan=_lifespan(context),
    )
    app.state.ui = context
    return app
