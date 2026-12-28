"""``BRAIN_GWS_DISABLED`` reads the same in Python and in ``bin/gws-reauth`` (one parity table).

The switch has two readers: :func:`brain.settings.gws.gws_disabled` and the bash parse in
``bin/gws-reauth``. They used to disagree on whitespace: Python's ``str.strip()`` removes
Unicode whitespace and ``\\x1c``-``\\x1f``, while bash's ``[[:space:]]`` depends on the locale.
So a value of only NBSP read as allowed in Python and blocked in bash. The rule both now
follow (fail closed):

1. Unset, or exactly ``""``: allowed.
2. Any character above ``0x7F``: disabled.
2b. Any ASCII control character other than space, ``\\t \\n \\v \\f \\r`` (``\\x1c``,
    ``\\x7f``...): disabled.
3. Only those six ASCII whitespace characters are stripped from the ends. A non-empty value
   that strips to ``""`` (whitespace only): disabled.
4. Case-insensitive ``1/true/yes/on``: disabled; ``0/false/no/off``: allowed; anything else:
   disabled.

Every case runs through both readers, and bash runs under ``LC_ALL=C`` and a UTF-8 locale to
prove the parse does not depend on the locale. The bash side runs the real script against a
decoy cache and a fake ``gws`` (``tests/gws_reauth_harness.py``). All values are synthetic.
The table in ``docs/configuration.md`` is checked against this one: each of its examples
must be a row here with the same verdict.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

from brain.settings._env import FALSY, TRUTHY
from brain.settings.gws import GWS_DISABLED_ENV, gws_disabled
from tests.gws_reauth_harness import DISABLED_EXIT, DISABLED_MESSAGE, make_reauth, run_reauth

pytestmark = pytest.mark.nodb

ALLOWED = False
DISABLED = True

#: (id, value or None for unset, expected ``gws_disabled``). Shared by both readers.
PARITY_CASES: list[tuple[str, str | None, bool]] = [
    ("unset", None, ALLOWED),
    ("empty", "", ALLOWED),
    ("one", "1", DISABLED),
    ("spaced-true", " true ", DISABLED),
    ("upper-true", "TRUE", DISABLED),
    ("on", "on", DISABLED),
    ("zero", "0", ALLOWED),
    ("off-tab", " off\t", ALLOWED),
    ("no", "no", ALLOWED),
    ("false", "false", ALLOWED),
    ("mixed-case-off", "Off", ALLOWED),
    ("mixed-case-On", "On", DISABLED),
    ("mixed-case-oN", "oN", DISABLED),
    ("all-six-ascii-ws-around-0", "\v\f\r 0\t\n", ALLOWED),
    ("ascii-spaces-only", "  ", DISABLED),
    ("tab-newline-only", "\t\n", DISABLED),
    ("nbsp-only", "\u00a0", DISABLED),
    ("em-spaces-only", "\u2003\u2003", DISABLED),
    ("ideographic-space-only", "\u3000", DISABLED),
    ("space-0-nbsp", " 0\u00a0", DISABLED),
    ("0-nbsp", "0\u00a0", DISABLED),
    ("nbsp-1", "\u00a01", DISABLED),
    ("yes-zwsp", "yes\u200b", DISABLED),
    ("fs-control-only", "\x1c", DISABLED),
    ("0-fs-control", "0\x1c", DISABLED),
    ("gs-control-only", "\x1d", DISABLED),
    ("0-gs-control", "0\x1d", DISABLED),
    ("rs-control-only", "\x1e", DISABLED),
    ("0-rs-control", "0\x1e", DISABLED),
    ("us-control-only", "\x1f", DISABLED),
    ("0-us-control", "0\x1f", DISABLED),
    ("del-only", "\x7f", DISABLED),
    ("maybe", "maybe", DISABLED),
    ("two", "2", DISABLED),
]
#: The docs table: ``docs/configuration.md``, section ``BRAIN_GWS_DISABLED``.
_CONFIGURATION = Path(__file__).resolve().parents[1] / "docs" / "configuration.md"
_DOCS_SECTION_HEADING = "### `BRAIN_GWS_DISABLED`"
_DOCS_TABLE_ROWS = 8
_VERDICTS = {"allowed": ALLOWED, "disabled": DISABLED}
_BACKTICKED = re.compile(r"`([^`]*)`")
#: A Markdown table separator row, in any spacing or alignment (``|---|``, ``| :--: |``).
_SEPARATOR_ROW = re.compile(r"^\|\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")

_IDS = [case_id for case_id, _value, _expected in PARITY_CASES]
_PARAMS = [(value, expected) for _case_id, value, expected in PARITY_CASES]


def _available_utf8_locale() -> str | None:
    """A UTF-8 locale this machine has (``en_US.UTF-8`` preferred), or ``None``."""
    try:
        listing = subprocess.run(  # noqa: S603 — list-form, no shell
            ["/usr/bin/locale", "-a"], capture_output=True, text=True, timeout=10, check=False
        ).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return None
    normalized = {name.lower().replace("-", ""): name for name in listing}
    for wanted in ("en_US.UTF-8", "C.UTF-8"):
        found = normalized.get(wanted.lower().replace("-", ""))
        if found is not None:
            return found
    return None


_UTF8_LOCALE = _available_utf8_locale()
_LOCALES = [
    pytest.param("C", id="LC_ALL=C"),
    pytest.param(
        _UTF8_LOCALE or "en_US.UTF-8",
        id="LC_ALL=utf8",
        marks=pytest.mark.skipif(_UTF8_LOCALE is None, reason="no UTF-8 locale installed"),
    ),
]


def test_the_spellings_are_exactly_the_four_words_each() -> None:
    """The rule names these spellings; the shared sets must not drift from them."""
    assert frozenset({"1", "true", "yes", "on"}) == TRUTHY
    assert frozenset({"0", "false", "no", "off"}) == FALSY


def test_on_a_permitted_value_str_strip_removes_exactly_the_six_ascii_whitespace() -> None:
    """``gws_disabled`` strips with ``str.strip()`` after its guard; that is rule 3 only if so."""
    stripped_alone = {chr(code) for code in range(0x110000) if chr(code).strip() == ""}
    permitted = {chr(code) for code in range(0x20, 0x7F)} | set(" \t\n\v\f\r")

    assert stripped_alone & permitted == set(" \t\n\v\f\r")


@pytest.mark.parametrize(("value", "expected"), _PARAMS, ids=_IDS)
def test_python_reader_follows_the_parity_table(value: str | None, expected: bool) -> None:
    env = {} if value is None else {GWS_DISABLED_ENV: value}

    assert gws_disabled(env) is expected


@pytest.mark.parametrize("lc_all", _LOCALES)
@pytest.mark.parametrize(("value", "expected"), _PARAMS, ids=_IDS)
def test_bash_reader_follows_the_parity_table(
    tmp_path: Path, value: str | None, expected: bool, lc_all: str
) -> None:
    reauth = make_reauth(tmp_path)
    reauth.env["LC_ALL"] = lc_all
    if value is not None:
        reauth.env[GWS_DISABLED_ENV] = value  # encoded to UTF-8 bytes by subprocess

    result = run_reauth(reauth)

    if expected is DISABLED:
        assert result.returncode == DISABLED_EXIT, (result.returncode, result.stderr)
        assert DISABLED_MESSAGE in result.stderr
        assert reauth.cache.exists(), "the switch did not stop the cache deletion"
        assert not reauth.gws_log.exists(), "the switch did not stop gws"
        token = (value or "").strip()
        if token:
            assert token not in result.stderr.replace(GWS_DISABLED_ENV, ""), "value echoed"
    else:
        assert result.returncode == 0, (result.returncode, result.stderr)
        assert reauth.gws_log.exists(), "gws was not called with the switch off"
        assert not reauth.cache.exists()


def _docs_table_examples() -> list[tuple[str | None, bool]]:
    """Each example of the docs table's Examples column, with that row's verdict."""
    text = _CONFIGURATION.read_text(encoding="utf-8")
    section = text[text.index(_DOCS_SECTION_HEADING) :]
    section = section[: section.index("\n#", len(_DOCS_SECTION_HEADING))]
    table = [
        line.strip()
        for line in section.splitlines()
        if line.lstrip().startswith("|") and not _SEPARATOR_ROW.match(line.strip())
    ]
    rows = table[1:]  # drop the header row
    assert len(rows) == _DOCS_TABLE_ROWS, (
        f"expected {_DOCS_TABLE_ROWS} body rows in the {_DOCS_SECTION_HEADING} table of "
        f"{_CONFIGURATION.name}, found {len(rows)}"
    )
    examples: list[tuple[str | None, bool]] = []
    for row in rows:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        literals = _BACKTICKED.findall(cells[1])
        assert literals, row
        examples.extend((ast.literal_eval(literal), _VERDICTS[cells[2]]) for literal in literals)
    return examples


def test_every_docs_table_example_is_a_parity_row_with_the_same_verdict() -> None:
    """The docs table and the parity table cannot drift: each docs example is a parity row."""
    parity = {value: expected for _case_id, value, expected in PARITY_CASES}
    examples = _docs_table_examples()

    for value, expected in examples:
        assert value in parity, f"docs example {value!r} is not in PARITY_CASES"
        assert parity[value] is expected, value
        env = {} if value is None else {GWS_DISABLED_ENV: value}
        assert gws_disabled(env) is expected, value
