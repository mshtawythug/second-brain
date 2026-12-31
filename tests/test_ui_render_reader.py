"""Bounded, document-local reader extensions, including the mixed acceptance fixture."""

import re
from html import unescape

import pytest

from brain.ui.render import extract_headings, render_markdown
from tests.ui_reader_fixture import SOURCE


def test_mixed_source() -> None:
    html = render_markdown(SOURCE, cards=True)
    assert html.count('class="footnote-ref"') == html.count('class="footnote-backref"') == 3
    assert html.count('class="callout callout-') == 2
    for fragment in (
        "<table>",
        'disabled="disabled"',
        "<s>Old</s>",
        "Second paragraph.",
        'class="card',
        'class="language-text',
        "[^一] [!WARNING] $$x$$",
    ):
        assert fragment in html
    assert [h.id for h in extract_headings(SOURCE)] == ["reader", "alpha", "alpha-1"]


@pytest.mark.parametrize("body", ["word", "https://external.invalid", "中文"])
def test_note_identity(body: str) -> None:
    html = render_markdown(f"# Fn1\n\n[^id] and [^id]\n\n[^id]: {body}")
    ids = re.findall(' id="([^"]+)"', html)
    assert sorted(ids) == ["_fn-1", "_fnref-1-1", "_fnref-1-2", "fn1"]
    assert html.count(body) == 1
    assert re.findall('href="([^"]+)"', html) == ["#_fn-1"] * 2 + ["#_fnref-1-1", "#_fnref-1-2"]
    for n in (1, 2):
        assert f'aria-label="Return to reference {n} for footnote 1"' in html


def test_moved_headings_and_cycles() -> None:
    text = "[^q]\n\n[^q]: First [^r]\n\n    ## Part\n\n[^r]: Last [^q]\n\n## Part"
    out = render_markdown(text)
    assert out.count('class="footnote-ref"') == 3
    assert out.count('class="footnote-backref"') == 3
    assert out.index('id="part"') < out.index('id="_fn-1"') < out.index('id="part-1"')
    assert [h.id for h in extract_headings(text)] == ["part", "part-1"]


@pytest.mark.parametrize(
    "text",
    [
        "[^a]: https://external.invalid",
        "[^a]\n\n[^a]: First\n[^a]: Second",
        "[^a b]\n\n[^a b]: https://external.invalid",
        "[^a]:",
        "[^z]: [^z]",
        "[^a\u202e]\n\n[^a\u202e]: unsafe",
        "[^a]\n\n[^a]:First",
    ],
)
def test_literal_definitions(text: str) -> None:
    html = render_markdown(text)
    assert "<a " not in html and 'class="footnotes"' not in html
    for line in text.splitlines():
        assert line in unescape(html)


def test_code_ordinary_links_and_inline_forms() -> None:
    out = render_markdown(
        r"\[^a] `[^a]` [^a](safe) ^[text] [^a] [text [^a]](also-safe)" + "\n\n[^a]: word"
    )
    assert out.count('class="footnote-ref"') == 1
    assert 'href="safe"' in out and 'href="also-safe"' in out and "^[text]" in out


def test_literal_budget() -> None:
    out = render_markdown("[^a]" * 1025 + "\n\n[^a]: word")
    assert out.count('class="footnote-ref"') <= 1024 and "[^a]" in out
    limit = "\n".join(f"[^n{i}]: item{i}" for i in range(257))
    out = render_markdown("[^n256]\n\n" + limit)
    assert "[^n256]: item256" in out and 'href="item256"' not in out


def test_callout_plain_title_and_markdown_body() -> None:
    html = render_markdown('> [!wArNiNg] <b title="x">\n> **Body**\n>\n> > [!TIP]\n> > More')
    assert 'class="callout callout-warning"' in html
    assert '<p class="callout-title">Warning: &lt;b' in html
    assert "<strong>Body</strong>" in html
    assert '<p class="callout-title">Tip</p>' in html


@pytest.mark.parametrize("text", ["[!NEW]", "[!NOTE]-", "a [!NOTE]", "[!TIP]+ Text"])
def test_unsupported_callout_visible(text: str) -> None:
    html = render_markdown("> " + text + "\n> **Body**")
    assert text in html and "callout-" not in html


def test_callout_depth() -> None:
    html = render_markdown("\n".join("> " * n + "[!NOTE]" for n in range(1, 12)))
    assert html.count('class="callout-title"') == 8 and html.count("[!NOTE]") == 3


@pytest.mark.parametrize("label", [r"^escaped\]ending", "^two\nlines", "^two\n"])
def test_malformed_reference_definition_cannot_become_active(label: str) -> None:
    target = "https://synthetic.invalid"
    out = render_markdown(f"[jump][{label}]\n\n[{label}]: {target}")
    assert target in unescape(out) and "href=" not in out


def test_definition_containing_an_ordinary_markdown_definition() -> None:
    out = render_markdown("See [^a]\n\n[^a]: [example]: https://synthetic.invalid")
    assert "[example]: https://synthetic.invalid" in out


def test_reference_does_not_capture_unrelated_links() -> None:
    text = "[sample][destination]\n\n[destination]: https://synthetic.invalid"
    assert 'href="https://synthetic.invalid"' in render_markdown(text)


def test_hostile_labels_and_callouts_stay_text() -> None:
    label = 'a"onclick="alert(1)'
    source = (
        "> [!NOTE] <img src=x onerror=bad>\n> [^" + label + "]\n\n"
        f'[^{label}]: <svg onload="x"> [invalid](javascript:bad) [good](safe)'
    )
    html = render_markdown(source)
    assert label not in html and "<img" not in html and "<svg" not in html
    assert 'href="safe"' in html and 'href="javascript' not in html and "_fn-1" in html


def test_reused_renderer_isolates_budgets() -> None:
    from brain.ui.render import build_renderer

    md = build_renderer()
    env: dict[str, object] = {}
    md.render("$$x$$\n" * 32 + "\n[^x]\n\n[^x]: one", env)
    out = md.render("$$x$$\n\n[^x]", env)
    assert "<math " in out and "[^x]" in out and "_fnref" not in out


def test_image_alt_preserves_literal_reference_without_return_link() -> None:
    source = "![Preview [^x]](diagram.png) and [^x]\n\n[^x]: Text"
    html = render_markdown(source)
    assert 'alt="Preview [^x]"' in html
    assert html.count('class="footnote-ref"') == html.count('class="footnote-backref"') == 1
