"""U2-07 (b): folder, tag-index and tag links get real in-app targets.

``brain.ui.render_links`` owns link classification and the two link render rules
(moved out of ``render.py``, which sits at the 800-line ceiling). What is pinned
here is the new half: a scheme-less, non-``//`` target ending in ``/`` becomes a
**folder** link (``?folder=…``), ``tags/`` the **tag index** (``?view=tags``) and
``tags/<t>`` a **tag** (``?tag=…``). Every value is percent-encoded with
``quote(value, safe="")`` and then HTML-escaped, so no target text can break out
of the attribute. Folders are never resolved against the database (spec U2-07):
the href is built from the link text alone.

Also pinned: a protocol-relative ``//host/…`` target is **external**. Before,
``_scheme_is_allowed`` let it through as relative and the classifier called it
``wiki``, so an ingested email could dress an off-site link as an internal one.

All targets are synthetic.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from brain.ui import render_links
from brain.ui.render import render_markdown
from brain.ui.render_links import classify_link_kind, internal_href

pytestmark = pytest.mark.nodb


def _anchor(html: str) -> str:
    """The one ``<a …>`` opening tag in ``html``."""
    found = re.findall(r"<a\b[^>]*>", html)
    assert len(found) == 1, found
    return found[0]


def _attr(tag: str, name: str) -> str | None:
    match = re.search(rf'\b{name}="([^"]*)"', tag)
    return match.group(1) if match else None


# ------------------------------------------------------------ classification --


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("daily/", "folder"),
        ("./daily/", "folder"),
        ("/daily/", "folder"),
        ("projects/alpha/", "folder"),
        ("_ingested/", "folder"),
        ("_ingested/krisp/", "folder"),
        ("tags/", "tag"),
        ("tags/retro", "tag"),
        ("//evil.example/x", "external"),
        ("//evil.example/tags/x", "external"),
        ("//evil.example/daily/", "external"),
        ("https://example.invalid/daily/", "external"),
        ("_ingested/krisp/note.md", "ingested"),
        ("notes/x.md", "wiki"),
        # Review @ 6f1c062b: styled by where it opens, not by an infix.
        ("projects/tags/", "folder"),
        ("notes/tags/x", "tag"),
        ("../up/", "wiki"),
        ("/", "wiki"),
    ],
)
def test_classify_link_kind_with_folders(url: str, kind: str) -> None:
    assert classify_link_kind(url) == kind


@pytest.mark.parametrize(
    ("target", "href"),
    [
        ("daily/", "?folder=daily"),
        ("./daily/", "?folder=daily"),
        ("/daily/", "?folder=daily"),
        ("projects/alpha/", "?folder=projects%2Falpha"),
        ("_ingested/", "?folder=_ingested"),
        ("tags/", "?view=tags"),
        ("./tags/", "?view=tags"),
        ("tags/retro", "?tag=retro"),
        ("/tags/retro", "?tag=retro"),
        ("tags/retro/", "?tag=retro"),
        ('tags/a"b', "?tag=a%22b"),
        ("tags/a<b", "?tag=a%3Cb"),
        ("tags/a&b", "?tag=a%26b"),
        ("tags/a#b", "?tag=a%23b"),
        ("tags/a?b", "?tag=a%3Fb"),
        ("tags/a%b", "?tag=a%25b"),
        ('fold"er/', "?folder=fold%22er"),
        ("fold<er/", "?folder=fold%3Cer"),
        ("a&b/", "?folder=a%26b"),
        ("a#b/", "?folder=a%23b"),
        ("a?b/", "?folder=a%3Fb"),
        ("a%b/", "?folder=a%25b"),
    ],
)
def test_internal_href_percent_encodes_the_value(target: str, href: str) -> None:
    assert internal_href(target) == href


@pytest.mark.parametrize(
    "target",
    [
        "javascript:alert(1)/",
        "JavaScript:tags/x",
        "data:text/html,x/",
        "//evil.example/daily/",
        "//evil.example/tags/x",
        "https://example.invalid/tags/x",
        "mailto:someone@example.invalid/",
        "../up/",
        "a/../b/",
        "tags/../x",
        "./../x/",
        "/",
        "./",
        "notes/x.md",
        "#heading",
        "",
    ],
)
def test_internal_href_refuses_anything_but_a_plain_relative_target(target: str) -> None:
    assert internal_href(target) is None


# ---------------------------------------------------------------- rendering --


def test_a_folder_wikilink_links_to_the_folder_view() -> None:
    tag = _anchor(render_markdown("See [[daily/]]."))
    assert _attr(tag, "data-brain-link-kind") == "folder"
    assert _attr(tag, "href") == "?folder=daily"
    assert "wikilink--unresolved" not in tag


def test_a_folder_wikilink_is_never_resolved_against_the_corpus() -> None:
    """The resolver is not even asked: a folder's existence is not looked up."""
    asked: list[str] = []

    def resolver(target: str) -> str | None:
        asked.append(target)
        return "0123abcd"

    render_markdown("[[daily/]] [[tags/retro]] [[tags/]]", resolver=resolver)
    assert asked == []


def test_tag_and_tag_index_wikilinks() -> None:
    assert _attr(_anchor(render_markdown("[[tags/retro]]")), "href") == "?tag=retro"
    assert _attr(_anchor(render_markdown("[[tags/]]")), "href") == "?view=tags"
    assert _attr(_anchor(render_markdown("[[tags/|All tags]]")), "data-brain-link-kind") == "tag"


def test_markdown_folder_and_tag_links_are_rewritten() -> None:
    folder = _anchor(render_markdown("[Daily](daily/)"))
    assert _attr(folder, "href") == "?folder=daily"
    assert _attr(folder, "data-brain-link-kind") == "folder"
    assert _attr(_anchor(render_markdown("[t](tags/retro)")), "href") == "?tag=retro"
    assert _attr(_anchor(render_markdown("[t](./tags/)")), "href") == "?view=tags"


def test_a_markdown_link_is_decoded_once_before_it_is_encoded() -> None:
    """markdown-it percent-encodes an href; the value must not be encoded twice."""
    tag = _anchor(render_markdown("[t](<tags/a b>)"))
    assert _attr(tag, "href") == "?tag=a%20b"


@pytest.mark.parametrize(
    ("source", "href"),
    [
        ("[t](tags/retro#top)", "?tag=retro"),
        ("[t](tags/retro?x=1)", "?tag=retro"),
        ("[p](projects/#plans)", "?folder=projects"),
        ("[p](projects/?a=b)", "?folder=projects"),
        ("[[tags/retro#top]]", "?tag=retro"),
        ("[[projects/#plans]]", "?folder=projects"),
        # An encoded `#` is part of the name: the suffix is cut BEFORE decoding.
        ("[t](tags/a%23b)", "?tag=a%23b"),
    ],
)
def test_a_query_or_fragment_is_not_part_of_the_folder_or_tag(source: str, href: str) -> None:
    """Review @ 6f1c062b: ``tags/x#frag`` used to open the tag ``x#frag``."""
    tag = _anchor(render_markdown(source))
    assert _attr(tag, "href") == href.replace("&", "&amp;")


def test_a_wikilink_target_is_taken_literally() -> None:
    """A wikilink is raw text, not a URL: ``%41`` stays three characters."""
    assert _attr(_anchor(render_markdown("[[tags/a%41]]")), "href") == "?tag=a%2541"


@pytest.mark.parametrize(
    "source",
    [
        '[[tags/"><script>alert(1)</script>]]',
        '[[x"><img src=x onerror=alert(1)>/]]',
        '[x](<tags/"><svg onload=alert(1)>>)',
    ],
)
def test_hostile_targets_stay_inside_the_attribute(source: str) -> None:
    html = render_markdown(source)
    assert "<script" not in html
    assert "<img" not in html
    assert "<svg" not in html
    for tag in re.findall(r"<a\b[^>]*>", html):
        assert set(re.findall(r'\s([\w-]+)=', tag)) <= {
            "class", "href", "data-brain-link-kind", "title",
        }


def test_a_protocol_relative_link_is_external_and_keeps_its_href() -> None:
    tag = _anchor(render_markdown("[x](//evil.example/tags/x)"))
    assert _attr(tag, "data-brain-link-kind") == "external"
    assert _attr(tag, "href") == "//evil.example/tags/x"


def test_a_blocked_scheme_is_not_turned_into_a_folder() -> None:
    html = render_markdown("[x](javascript:alert(1)/)")
    assert "?folder" not in html
    assert "javascript" not in html.split(">", 1)[0]


def test_other_unresolved_wikilinks_keep_their_rendering() -> None:
    tag = _anchor(render_markdown("[[No Such Note]]"))
    assert "wikilink--unresolved" in tag
    assert _attr(tag, "href") is None


def test_render_links_imports_nothing_from_render() -> None:
    """``render`` imports ``render_links``; the reverse would be a cycle."""
    source = Path(render_links.__file__).read_text(encoding="utf-8")
    assert "from .render import" not in source
    assert "from brain.ui.render import" not in source
