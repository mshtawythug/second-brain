"""Safety and grammar boundaries of the native display math subset."""

from html import unescape
from xml.etree import ElementTree as ET

import pytest

from brain.ui.render import extract_headings, render_markdown


def _formula(source: str) -> ET.Element:
    html = render_markdown(source)
    root = ET.fromstring("<article>" + html + "</article>")
    math = root.find("div/math")
    assert math is not None and math.attrib == {"display": "block"}
    assert root.findtext("details/summary") == "Show math source"
    assert root.findtext("details/pre/code") == source
    for item in math.iter():
        if item is math:
            continue
        assert not item.attrib
        if item.tag == "mrow":
            assert len(item)
        else:
            assert (
                len(item)
                == {
                    "mi": 0,
                    "mo": 0,
                    "mn": 0,
                    "mfrac": 2,
                    "msqrt": 1,
                    "msup": 2,
                    "msub": 2,
                    "msubsup": 3,
                }[item.tag]
            )
    return math


def test_structured_math() -> None:
    source = r"""  $$
\frac{\sqrt{a_{12}^b}}{\frac{a}{-0.3}} \le (b^2_a + \pi)
$$"""
    math = _formula(source)
    assert len(math.findall(".//mfrac")) == 2
    assert math.find(".//msqrt") is not None
    assert ["".join(node.itertext()) for node in math.findall(".//msubsup")] == ["a12b", "ba2"]
    assert "".join(math.itertext()) == "a12ba−0.3≤(ba2+π)"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"\alpha \beta \gamma \theta \sigma", "αβγθσ"),
        (r"a\times b\cdot c\pm d\ge e\ne f", "a×b⋅c±d≥e≠f"),
        (r"1 < x > y = z/2, w^\alpha", "1<x>y=z/2,wα"),
        ("{" * 12 + "x" + "}" * 12, "x"),
        ("a" * 254, "a" * 254),
        ("3" * 4096, "3" * 4096),
    ],
)
def test_supported(source: str, expected: str) -> None:
    assert "".join(_formula(f"$${source}$$").itertext()) == expected


@pytest.mark.parametrize(
    "expr",
    [
        "a^",
        "a_2_3",
        "a^x^y",
        "x^12",
        "x_2.3",
        "{}",
        "x^{ }",
        "(x",
        "x)",
        "()",
        "2.3.1",
        ".3",
        "1.",
        r"\alphaX",
        r"\frac{a}",
        r"\sqrt{}",
        "x+",
        "x\x01y",
        "α",
        "a\u202eb",
        "x%text",
        "<svg>",
        '<img src="https://example.invalid/x">',
        "&amp;",
        "[x](https://example.invalid)",
        "![[x]]",
        "[^n]",
        "<script>alert(1)</script>",
        "a" * 255,
        "3" * 4097,
        "a+" * 10000 + "z",
        "{" * 13 + "x" + "}" * 13,
        "\n" + "x\n" * 65,
        "\n",
        "",
    ],
)
def test_escaped_fallback(expr: str) -> None:
    src = f"$${expr}$$"
    out = render_markdown(src)
    assert out.startswith('<pre class="math-fallback"><code>')
    assert unescape(out.split("<code>")[1].split("</code>")[0]) == src
    assert "<math" not in out and "<a " not in out and "<img" not in out


@pytest.mark.parametrize(
    "source",
    [
        "Prices $5 or $10",
        r"\$$x$$",
        "before $$x$$",
        "$$x$$ after",
        "    $$x$$",
        "> $$x$$",
        "`$$x$$`",
        "```\n$$x$$\n```",
        "- $$x$$",
        "[^n]\n\n[^n]: $$x$$",
    ],
)
def test_markdown_precedence(source: str) -> None:
    out = render_markdown(source)
    assert "<math" not in out and "math-fallback" not in out


def test_unclosed_boundary() -> None:
    text = "$$\n[[link]]\n## Title\n\n$$\n[x](url)\n```\n$$a$$\n```\n$$z$$"
    out = render_markdown(text)
    assert "<a " not in out and out.count("math-fallback") == 2 and out.count("<math ") == 1
    assert [h.id for h in extract_headings(text)] == ["title"]
    assert 'id="title"' in out and "[[link]]" in out and "$$a$$" in unescape(out)


def test_document_budget_and_isolation() -> None:
    out = render_markdown("$$?$$\n" + "$$x$$\n" * 32)
    assert out.count("<math ") == 31 and out.count("math-fallback") == 2
    out = render_markdown(("$$" + "1" * 4096 + "$$\n") * 9)
    assert out.count("<math ") == 8 and out.count("math-fallback") == 1
    assert _formula("$$x$$").find("mrow") is not None


@pytest.mark.parametrize("expr", ["x\n=y", "x\n= y", "x +\ny\n= z"])
def test_continued_equality(expr: str) -> None:
    assert "=" in "".join(_formula("$$\n" + expr + "\n$$").itertext())


def test_partial_inline_dollars_are_prose() -> None:
    html = render_markdown("$$unclosed [valid](safe) [invalid](javascript:bad)")
    assert "$$unclosed" in html and 'href="safe"' in html
    assert 'href="javascript' not in html and "math-fallback" not in html


def test_fallback_cannot_trigger_wiki_resolution() -> None:
    def no_resolution(_: str) -> None:
        pytest.fail("treated a math literal as a wiki link")

    source = "$$\n[[example]] [x](https://synthetic.invalid)\n\n## Next"
    out = render_markdown(source, resolver=no_resolution)
    assert "href=" not in out and "math-fallback" in out and 'id="next"' in out


def test_independent_parser_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    # The regular element cap normally preempts a lexeme/output overrun.
    from brain.ui import render_math

    with monkeypatch.context() as limits:
        limits.setattr(render_math, "_TOKEN_LIMIT", 2)
        assert "math-fallback" in render_markdown("$$xyz$$")
        assert "<math " in render_markdown("$$xy$$")
    with monkeypatch.context() as limits:
        limits.setattr(render_math, "_OUTPUT_LIMIT", 1)
        assert "math-fallback" in render_markdown("$$xy$$")
    with monkeypatch.context() as limits:
        factory = render_math._Budget
        limits.setattr(render_math, "_Budget", lambda: factory(output=1))
        assert "math-fallback" in render_markdown("$$xy$$")


def test_matrix_lines() -> None:
    source = "x\n" * 63 + "y"
    assert "".join(_formula("$$\n" + source + "\n$$").itertext()) == "x" * 63 + "y"
    assert "math-fallback" in render_markdown("$$\n" + source + "\nz\n$$")


@pytest.mark.parametrize("underline", ["===", "---"])
def test_unmatched_math_cannot_swallow_setext_headings(underline: str) -> None:
    source = f"$$\nx+z\nNext section\n{underline}\n"
    assert [h.id for h in extract_headings(source)] == ["next-section"]
    out = render_markdown(source)
    assert "x+z" in out and 'id="next-section"' in out
