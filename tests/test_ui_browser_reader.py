"""Reader integration, note-local navigation and drawer transitions in Chromium."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

import pytest

from brain.ui.notes_service import strip_redundant_title_heading
from brain.ui.render import extract_headings, render_markdown
from tests.ui_draft_harness import (
    ALPHA,
    BRAVO,
    TITLES,
    _api_log_fixture,  # noqa: F401
    _held_fixture,  # noqa: F401
    _note,
    _open,
    _page_fixture,  # noqa: F401
    _put_log_fixture,  # noqa: F401
    _static_origin_fixture,  # noqa: F401
)
from tests.ui_reader_fixture import SOURCE

pytestmark = pytest.mark.browser
NOTE = f"**/api/notes/{ALPHA}*"


def _render(page: Any, html: str) -> None:
    note = {**_note(ALPHA), "html": html, "body": SOURCE}
    page.route(NOTE, lambda route: route.fulfill(json=note))
    _open(page, ALPHA)


def test_drawer_transition_never_pushes_the_page_sideways(page: Any) -> None:
    """Sample real transition keyframes without relying on timer precision."""
    page.set_viewport_size({"width": 1279, "height": 860})
    _open(page, ALPHA)
    page.wait_for_function("document.getElementById('note-aside').inert")
    page.evaluate("() => Promise.all(document.getAnimations().map(a => a.finished))")
    for width in (1280, 1279, 1280):
        page.set_viewport_size({"width": width, "height": 860})
        samples = page.evaluate("""() => {
          const pane = document.getElementById('note-aside');
          const slides = pane.getAnimations().filter(a => a.transitionProperty === 'transform');
          const samples = [];
          for (const t of [0, 16, 50, 90, 110, 145, 179]) {
            for (const a of slides) { a.pause(); a.currentTime = t; }
            samples.push(document.scrollingElement.scrollWidth - innerWidth);
          }
          for (const a of slides) a.finish();
          return samples;
        }""")
        assert max(samples) <= 0, (width, samples)
        page.wait_for_function("value => document.getElementById('note-aside').inert === value",
                               arg=width < 1280)
        assert page.evaluate("document.scrollingElement.scrollWidth <= innerWidth")


def test_footnote_keyboard_return_keeps_the_note_url_and_history(page: Any) -> None:
    _render(page, """
      <sup><a class="footnote-ref" id="_fnref-1-1" href="#_fn-1">1</a></sup>
      <p>""" + "Long paragraph. " * 1400 + """</p>
      <section class="footnotes"><ol><li id="_fn-1" tabindex="-1">
      <a class="footnote-backref" href="#_fnref-1-1">Return</a>
      </li></ol></section>""")
    before = page.evaluate("[location.href, history.length]")
    page.focus(".footnote-ref")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id") == "_fn-1"
    assert page.evaluate("document.querySelector('#inspector').scrollTop") > 0
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.matches('.footnote-backref')")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id") == "_fnref-1-1"
    assert page.evaluate("[location.href, history.length]") == before


@pytest.mark.parametrize("target", ["#agent-question", "#_fn-9", "#_fn-1"])
def test_generated_link_cannot_leave_the_article(page: Any, target: str) -> None:
    _render(page, f'<a class="footnote-ref" href="{target}">1</a>'
                  '<p id="_fn-1" tabindex="-1">Other</p>')
    before = page.evaluate("[location.href, history.length]")
    page.click(".footnote-ref")
    assert page.evaluate("[location.href, history.length]") == before
    assert page.evaluate("document.activeElement.matches('.footnote-ref')")


def test_mixed_reader_uses_semantic_blocks(page: Any) -> None:
    _render(page, render_markdown(SOURCE, cards=True))
    assert page.locator(".note-body table").count() == 1
    assert page.locator(".note-body s").count() == 1
    assert page.locator(".note-body input[type=checkbox]:disabled:checked").count() == 1
    assert page.locator(".note-body .footnote-ref").count() == 3
    assert page.locator(".note-body .callout-note .callout-tip").count() == 1
    assert page.locator(".note-body .math-display math mfrac").count() == 1


@pytest.mark.parametrize(("pane", "toggle", "width"), [
    ("note-aside", "aside-toggle", 1280), ("vault-rail", "rail-toggle", 1600),
])
def test_focus_leaves_a_column_that_becomes_an_inert_drawer(
    page: Any, pane: str, toggle: str, width: int,
) -> None:
    page.set_viewport_size({"width": width - 1, "height": 880})
    _open(page, ALPHA)
    page.click("#" + toggle)
    focus = "id => document.getElementById(id).contains(document.activeElement)"
    assert page.evaluate(focus, pane)
    page.set_viewport_size({"width": width, "height": 880})
    page.wait_for_function("!document.body.dataset.drawer")
    assert page.evaluate(focus, pane)
    page.set_viewport_size({"width": width - 1, "height": 880})
    page.wait_for_function("id => document.getElementById(id).inert", arg=pane)
    assert page.evaluate("document.activeElement.id") == toggle


def test_outline_and_local_link_resolve_only_to_this_article(page: Any) -> None:
    source = ("## Rail toggle\n\n## Agent question\n\n## Toc list\n\n"
              "## Rail toggle\n\n## Normal\n\n[Local](#rail-toggle)\n")
    data = {**_note(ALPHA), "html": render_markdown(source), "body": source,
            "headings": [asdict(h) for h in extract_headings(source)]}
    page.route(NOTE, lambda route: route.fulfill(json=data))
    page.set_viewport_size({"width": 1440, "height": 900})
    _open(page, ALPHA)
    before = page.evaluate("[location.href, history.length]")
    toc = page.locator(".toc a")
    assert toc.count() == 5
    for i in range(5):
        toc.nth(i).click()
        assert page.locator(".note-body h2").nth(i).evaluate("el=>el===document.activeElement")
    assert page.evaluate("[location.href, history.length]") == before
    targets = toc.evaluate_all("links => links.map(a => a.hash.slice(1))")
    assert targets == page.locator(".note-body h2").evaluate_all("hs => hs.map(h => h.id)")
    assert targets[3:] == ["rail-toggle-1", "normal"]
    assert page.locator(".note-body a").get_attribute("href") == "#" + targets[0]
    for id_ in targets:
        matches = "id=>[...document.querySelectorAll('[id]')].filter(e=>e.id===id).length"
        assert page.evaluate(matches, id_) == 1
    assert page.evaluate("document.getElementById('agent-question').tagName") == "TEXTAREA"
    assert page.locator("#rail-toggle").count() == page.locator("#toc-list").count() == 1


def _reader_payload(source: str, tier: str = "vault") -> dict[str, Any]:
    clean = strip_redundant_title_heading(source, TITLES[ALPHA])
    return {**_note(ALPHA), "tier": tier, "body": source,
            "html": render_markdown(clean, cards=tier == "vault"),
            "headings": [asdict(h) for h in extract_headings(clean)],
            "metadata_hash": "a" * 64}


@pytest.mark.parametrize("tier", ["vault", "ingested"])
def test_reader_source_survives_preview_edit_save_reopen_and_conflict(
    page: Any, tier: str,
) -> None:
    original = SOURCE.replace("# Reader", "# " + TITLES[ALPHA]) + "\n    Final line.  \n\n"
    updated = original + "Extra **detail**.  \n\n"
    data = _reader_payload(original, tier)
    writes: list[dict[str, Any]] = []

    def answer(route: Any) -> None:
        if route.request.method == "GET":
            route.fulfill(json=data)
            return
        assert route.request.method == "PUT"
        patch = route.request.post_data_json
        writes.append(patch)
        if len(writes) == 3:
            route.fulfill(status=409, json={"error": {"code": "stale_write", "message": "stale"}})
            return
        if "body" in patch:
            data.update(_reader_payload(patch["body"], tier), body_hash="sha256:y")
        if "tags" in patch:
            data.update(tags=patch["tags"], metadata_hash="b" * 64)
        keys = ("id", "body_hash", "metadata_hash", "html")
        route.fulfill(json={key: data[key] for key in keys})

    page.route(NOTE, answer)
    page.set_viewport_size({"width": 1440, "height": 900})
    _open(page, ALPHA)
    assert page.locator(".note-body h1").count() == 0
    assert page.locator(".toc a").all_text_contents() == ["Alpha", "Alpha"]
    assert page.locator(".note-body h2").evaluate_all("hs=>hs.map(h=>h.id)") == ["alpha", "alpha-1"]
    edit = '.note-bar button:text-is("Edit")'
    save = '.note-bar button:text-is("Save")'
    page.click(edit)
    assert page.input_value(".editor") == original
    page.fill(".editor", updated)
    page.click('.note-bar button:text-is("Preview")')
    page.click(edit)
    assert page.input_value(".editor") == updated
    page.click(save)
    page.wait_for_selector(".editor", state="detached")
    assert writes == [{"body": updated, "body_hash": "sha256:x"}]
    assert "Extra detail." in page.inner_text(".note-body")
    _open(page, BRAVO)
    _open(page, ALPHA)
    page.click(edit)
    assert page.input_value(".editor") == updated
    if not page.is_visible("#edit-tags"):
        page.click(".note-details summary")
    page.fill("#edit-tags", "reader")
    page.click(save)
    page.wait_for_selector(".editor", state="detached")
    assert writes[1] == {"body_hash": "sha256:y", "metadata_hash": "a" * 64, "tags": ["reader"]}
    assert data["body"] == updated
    page.click(edit)
    assert page.input_value(".editor") == updated
    page.fill(".editor", original)
    page.click(save)
    page.wait_for_selector('.save-state[data-state="conflict"]', timeout=5000)
    assert page.input_value(".editor") == original and data["body"] == updated
    assert writes[2]["body"] == original


def test_read_only_article_anchors_then_browser_history(page: Any) -> None:
    note = _reader_payload(SOURCE)
    note.update(editable=False)
    del note["body"], note["metadata_hash"]
    page.route(NOTE, lambda route: route.fulfill(json=note))
    _open(page, ALPHA)
    original = page.url
    assert not page.locator('.note-bar button:text-is("Edit")').count()
    assert page.locator(".footnote-backref").count() == 3
    page.get_by_role("link", name="Footnote 1, reference 2", exact=True).click()
    assert page.evaluate("document.activeElement.id") == "_fn-1"
    page.get_by_role("link", name="Return to reference 2 for footnote 1", exact=True).click()
    assert page.evaluate("document.activeElement.id") == "_fnref-1-2"
    assert page.url == original
    _open(page, BRAVO)
    page.go_back()
    page.wait_for_selector(".footnotes", timeout=5000)
    assert page.url == original
    page.go_forward()
    page.wait_for_function("s => document.querySelector('.note-title')?.textContent === s",
                           arg=TITLES[BRAVO], timeout=5000)
    assert not page.locator(".footnotes").count()


@pytest.mark.parametrize("width", [320, 1280])
def test_math_and_fallback_scroll_without_executing_source(page: Any, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 820})
    remote: list[str] = []

    def deny(route: Any) -> None:
        remote.append(route.request.url)
        route.abort()

    page.route("https://example.invalid/**", deny)
    wide = "a+" * 85 + "b"
    raw = r"$$\input{<img src=https://example.invalid/x onerror=bad()>}$$"
    source = SOURCE + "\n$$" + wide + "$$\n\n" + raw + "\n"
    _render(page, render_markdown(source))
    body = page.locator(".note-body")
    assert body.locator("math").count() == 2
    assert body.locator("script,img,svg,annotation,annotation-xml,[onerror]").count() == 0
    assert body.locator(".math-fallback code").last.text_content() == raw
    fraction = body.locator("math mfrac")
    assert fraction.evaluate("f => f.children[0].getBoundingClientRect().bottom"
                             " <= f.children[1].getBoundingClientRect().top")
    expression = page.get_by_role("region", name="Display math").last
    assert expression.evaluate("e => e.scrollWidth > e.clientWidth && e.scrollLeft === 0")
    expression.focus()
    page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelectorAll('.math-display')[1].scrollLeft > 0",
                           timeout=3000)
    assert expression.evaluate("e => { e.scrollLeft = e.scrollWidth;"
                               " return e.scrollLeft + e.clientWidth >= e.scrollWidth - 1; }")
    summary = body.locator(".math-source summary").last
    summary.focus()
    page.keyboard.press("Enter")
    assert summary.inner_text().strip() == "Show math source"
    assert body.locator("details[open] code").text_content() == "$$" + wide + "$$"
    assert page.evaluate("document.scrollingElement.scrollWidth <= innerWidth")
    assert page.evaluate("document.querySelector('#inspector').scrollWidth"
                         " <= document.querySelector('#inspector').clientWidth + 1")
    assert not remote


@pytest.mark.parametrize("label", ["b", "_", "*", "~"])
def test_caret_handles_repeated_headings_with_footnote_markers(page: Any, label: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 800})
    long_text = "Some words. " * 480
    source = (f"## Topic[^a]\n\n{long_text}\n\n## Topic[^b]\n\n{long_text}\n\n"
              "[^a]: First.\n\n[^b]: Next.\n").replace("[^b]", f"[^{label}]")
    page.route(NOTE, lambda route: route.fulfill(json=_reader_payload(source)))
    _open(page, ALPHA)
    page.locator(".toc a").nth(1).click()
    assert page.evaluate("document.activeElement.id") == "topic-1"
    page.keyboard.press("Control+e")
    page.wait_for_selector(".editor", timeout=5000)
    cursor = page.locator(".editor").evaluate("e=>e.selectionStart")
    assert cursor == source.index(f"## Topic[^{label}]")
    page.keyboard.press("Control+e")
    page.wait_for_selector(".note-body", timeout=5000)
    assert page.locator(".note-body h2").nth(1).evaluate(
        "h=>Math.abs(h.getBoundingClientRect().top"
        "-document.getElementById('inspector').getBoundingClientRect().top)<3"
    )


@pytest.mark.parametrize("control", [".toc a", ".footnote-backref"])
def test_return_into_thread_reveals_only_eligible_sections(page: Any, control: str) -> None:
    page.set_viewport_size({"width": 1440, "height": 800})
    source = ("<details>\n<summary>First</summary>\n\n## Within\n\nSee [^x]\n\n"
              "</details>\n\n## Section\n\n[^x]: Final info\n")
    note = dict(_note(ALPHA), body=source,
                html=render_markdown(source, content_type="email_thread"),
                headings=[asdict(h) for h in extract_headings(source, content_type="email_thread")])
    page.route(NOTE, lambda route: route.fulfill(json=note))
    _open(page, ALPHA)
    section = page.locator("details.thread-message")
    link = page.locator(control).first
    target = link.get_attribute("href")
    assert not section.evaluate("e=>e.open")
    section.evaluate("e=>e.hidden=true")
    link.click()
    assert section.evaluate("e=>e.hidden && !e.open")
    section.evaluate("e=>e.hidden=false")
    link.click()
    assert section.evaluate("e=>e.open")
    assert page.evaluate("'#'+document.activeElement.id") == target


def test_newest_message_does_not_own_article_footnotes(page: Any) -> None:
    _render(page, render_markdown("## 2025-03-02 14:30 — Sender\n\nMessage[^n]\n\n[^n]: End.\n"))
    assert page.locator(".thread-newest").count() == 1
    assert page.locator(".note-body > .footnotes").count() == 1


def test_deep_callouts_leave_space_for_words_without_optional_fonts(page: Any) -> None:
    page.set_viewport_size({"width": 320, "height": 800})
    page.route("**/*.woff2", lambda route: route.abort())
    source = "".join("> " * n + "[!NOTE]\n" for n in range(1, 9)) + "> " * 8 + "Innermost.\n"
    _render(page, render_markdown(source))
    titles = page.locator(".callout-title")
    assert titles.count() == 8
    assert titles.last.evaluate("e=>e.clientWidth") >= 120


def test_rendered_article_source_disclosure_without_scripts(page: Any) -> None:
    plain = page.context.browser.new_page(java_script_enabled=False)
    try:
        plain.set_content(render_markdown(SOURCE))
        assert not plain.locator(".math-source code").is_visible()
        plain.locator(".math-source summary").click()
        assert plain.locator(".math-source code").is_visible()
        assert plain.locator(".math-fallback code").is_visible()
    finally:
        plain.close()
