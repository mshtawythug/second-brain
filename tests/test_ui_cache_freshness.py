"""U2-35: the shell and the static assets revalidate on every load.

``brain ui`` sent ``ETag`` and ``Last-Modified`` but no ``Cache-Control``, so a
browser was free to apply heuristic freshness and serve a stale ``index.html``
(and the CSS and JS it names) after an upgrade until a hard refresh. Every file
response now says ``Cache-Control: no-cache``: the browser may keep its copy but
must ask first, and the validators keep that question cheap (a 304, no body).
``no-store`` is deliberately absent: it would forbid the cache outright and turn
every load into a full download.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_ui_security import CSP, _client, _context

pytestmark = [
    pytest.mark.nodb,
    # The same TestClient deprecation noise tests/test_ui_security.py scopes out.
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
]

REVALIDATE = "no-cache"

#: Every way the shell and its assets are served: the shell at ``/`` (its own
#: route) and through the static mount, a stylesheet, a module, and the
#: root favicon (its own route).
PATHS = (
    "/",
    "/static/index.html",
    "/static/css/reading.css",
    "/static/js/main.js",
    "/favicon.ico",
)


@pytest.mark.parametrize("path", PATHS)
def test_every_file_response_must_revalidate(tmp_path: Path, path: str) -> None:
    with _client(_context(tmp_path)) as client:
        response = client.get(path)

    assert response.status_code == 200, path
    assert response.headers.get("cache-control") == REVALIDATE, path


@pytest.mark.parametrize("path", PATHS)
def test_the_validators_are_kept(tmp_path: Path, path: str) -> None:
    with _client(_context(tmp_path)) as client:
        response = client.get(path)

    assert response.headers.get("etag"), path
    assert response.headers.get("last-modified"), path


@pytest.mark.parametrize("path", PATHS)
def test_a_revalidation_with_the_etag_gets_a_cheap_304(tmp_path: Path, path: str) -> None:
    with _client(_context(tmp_path)) as client:
        etag = client.get(path).headers["etag"]
        response = client.get(path, headers={"if-none-match": etag})

    assert response.status_code == 304, path
    assert response.content == b"", path
    # A 304 refreshes the stored response's headers, so it repeats the policy.
    assert response.headers.get("cache-control") == REVALIDATE, path


@pytest.mark.parametrize("path", PATHS)
def test_a_changed_file_is_not_answered_304(tmp_path: Path, path: str) -> None:
    with _client(_context(tmp_path)) as client:
        response = client.get(path, headers={"if-none-match": '"not-the-current-etag"'})

    assert response.status_code == 200, path
    assert response.content, path


@pytest.mark.parametrize("path", PATHS)
def test_the_security_headers_survive(tmp_path: Path, path: str) -> None:
    with _client(_context(tmp_path)) as client:
        response = client.get(path)

    assert response.headers["content-security-policy"] == CSP, path
    assert response.headers["x-content-type-options"] == "nosniff", path


def test_the_api_keeps_no_store(tmp_path: Path) -> None:
    """The revalidation policy is for files; API JSON stays uncacheable."""
    with _client(_context(tmp_path)) as client:
        assert client.get("/api/health").headers["cache-control"] == "no-store"


@pytest.mark.parametrize("host_guess", ["image/x-icon", "image/vnd.microsoft.icon"])
def test_the_root_favicon_keeps_its_icon_content_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host_guess: str
) -> None:
    """The route answered ``image/x-icon`` before it shared the static path.

    Hosts disagree about ``.ico`` (macOS's MIME table says ``image/x-icon``,
    Python's built-in one ``image/vnd.microsoft.icon``), so both host answers
    are simulated: the served type must not depend on which host runs it.
    """
    monkeypatch.setattr(
        "starlette.responses.guess_type", lambda *_a, **_k: (host_guess, None)
    )
    with _client(_context(tmp_path)) as client:
        response = client.get("/favicon.ico")

    assert response.headers["content-type"] == "image/x-icon"
