"""U2-01: the logo, the "Second Brain" wordmark and the favicon, without a browser.

The routes are proven through ``create_app`` (``/favicon.ico`` and the three icon
links' targets answer ``200 image/*``); the shell's markup is read as text (the
brand link, both logo images, the wordmark, the head links, the title). The
browser half, one visible logo per theme and the accessible name, is
``tests/test_ui_browser_brand.py``.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from brain.ui.app import static_dir
from tests.test_ui_security import _client, _context

pytestmark = [
    pytest.mark.nodb,
    # The same TestClient deprecation noise tests/test_ui_security.py scopes out.
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
]

SHELL = (static_dir() / "index.html").read_text(encoding="utf-8")

#: The three ``<head>`` icon links U2-01 names, as (rel, href).
ICON_LINKS = (
    ("icon", "/static/favicon.ico"),
    ("icon", "/static/brain-logo.svg"),
    ("apple-touch-icon", "/static/icon.png"),
)


class _Tags(HTMLParser):
    """Every start tag in the shell, as (tag, attrs), plus the ``<title>`` text."""

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        self._in_title = tag == "title"

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data


def _parsed() -> _Tags:
    parser = _Tags()
    parser.feed(SHELL)
    return parser


@pytest.mark.parametrize(
    "path", ["/favicon.ico", *(href for _rel, href in ICON_LINKS)]
)
def test_the_favicon_route_and_the_icon_links_serve_images(tmp_path: Path, path: str) -> None:
    """U2-01 acceptance 2: each answers 200 with an ``image/*`` content type."""
    with _client(_context(tmp_path)) as client:
        response = client.get(path)

    assert response.status_code == 200, path
    assert response.headers["content-type"].startswith("image/"), (
        path, response.headers["content-type"])
    assert response.content, path


def test_the_favicon_route_serves_the_packaged_file(tmp_path: Path) -> None:
    """``/favicon.ico`` is the shipped ``static/favicon.ico``, byte for byte."""
    with _client(_context(tmp_path)) as client:
        response = client.get("/favicon.ico")

    assert response.content == (static_dir() / "favicon.ico").read_bytes()


def test_the_favicon_route_is_get_only(tmp_path: Path) -> None:
    """Route methods are explicit everywhere in app.py; this one is no exception."""
    with _client(_context(tmp_path)) as client:
        response = client.post("/favicon.ico")

    assert response.status_code in {403, 405}


def test_the_head_carries_the_three_icon_links_and_the_title() -> None:
    parsed = _parsed()
    links = {
        (attrs.get("rel"), attrs.get("href"))
        for tag, attrs in parsed.tags
        if tag == "link" and attrs.get("rel") in {"icon", "apple-touch-icon"}
    }
    assert links == set(ICON_LINKS)
    assert parsed.title.strip() == "Second Brain"


def test_the_brand_is_a_home_link_with_both_logos_and_the_wordmark() -> None:
    """The ``<span class="brand">brain</span>`` became ``<a class="brand" href="/">``."""
    brand = re.search(r'<a class="brand" href="/"[^>]*>(?P<inner>.*?)</a>', SHELL, re.DOTALL)
    assert brand is not None, "no <a class=\"brand\" href=\"/\"> in index.html"
    inner = brand.group("inner")
    for theme in ("light", "dark"):
        img = re.search(rf'<img class="brand-logo brand-logo-{theme}"[^>]*>', inner)
        assert img is not None, f"no {theme} logo inside the brand link"
        tag = img.group(0)
        assert f'src="/static/brain-logo-{theme}.png"' in tag
        assert 'alt=""' in tag and 'aria-hidden="true"' in tag
        assert 'width="32"' in tag and 'height="32"' in tag
    assert '<span class="brand-word">Second Brain</span>' in inner
    assert 'class="brand">brain<' not in SHELL


def test_a_token_protected_server_serves_the_favicon_but_still_gates_the_api(
    tmp_path: Path,
) -> None:
    """Like the shell and ``/static``, the icon needs no token; ``/api/`` still does."""
    with _client(_context(tmp_path, token="s3cret")) as client:
        assert client.get("/favicon.ico").status_code == 200
        assert client.get("/api/health").status_code == 403
