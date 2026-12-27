"""Static contract tests for the CI quality gate (.github/workflows/ci.yml).

Every assertion here is a pure read of a tracked repository file — no database,
no network, no fixtures. The module exists because a workflow that silently
stops running ``ruff``/``mypy``/``pytest``, or that quietly grows a ``--no-cov``
flag, still shows a green badge; only a test can notice.
"""
from __future__ import annotations

import fnmatch
import re
import shlex
from pathlib import Path
from typing import Any

import pytest
import yaml

# Every test here reads files and nothing else — as the docstring above says.
# Without this marker the module still took the machine-wide test-database lock
# and serialised behind every other agent's run for a schema it never touches;
# with it, a selection of only this file needs no Postgres at all. Adding a test
# that does touch the database is not silent — but the mechanism is the suite-lock
# gate in tests/conftest.py, NOT "the connection fails": with the test Postgres up
# it succeeds, and this module's marker had the session skip the lock before the
# TRUNCATE. `_require_suite_lock` raises there instead.
pytestmark = pytest.mark.nodb

REPO_ROOT = Path(__file__).parent.parent
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
CI_WORKFLOW = WORKFLOWS / "ci.yml"
README = REPO_ROOT / "README.md"
TESTS_DIR = REPO_ROOT / "tests"

# GitHub renders a workflow badge from this path shape; the README may carry
# several, and every one of them must name a workflow that exists on disk.
BADGE_URL_RE = re.compile(r"actions/workflows/(?P<workflow>[A-Za-z0-9_.-]+)/badge\.svg")

# Any test module reaching a live Postgres + Ollama carries this marker.
# Deselected from the default suite since 2026-08-07 (C7) — but these modules
# must STILL degrade to a skip rather than a failure when the services are
# absent, because `pytest -m live_db` runs them deliberately on machines that
# may not have a corpus. The deselection is the gate policy; the skip is the
# module's own contract, and this test still pins the latter.
LIVE_DB_MARKER_RE = re.compile(r"pytest\.mark\.live_db")
GATED_MARKER_RE = re.compile(r"@pytest\.mark\.(eval|benchmark)\b")

# The CI job that gates the browser harness, and the oracle for "which modules
# must it cover".
#
# The oracle is the MARKER, read out of each module's source — deliberately not
# the filename. A filename oracle (`test_ui_browser*.py`) agrees with the
# workflow's own glob, so the two would confirm each other and both go blind
# together the moment a new module is named something else. Reading the marker
# means a module that carries it is required to be in the selection whatever it
# is called, which is the property actually worth pinning.
#
# Escaped dots keep this pattern from matching its own source line; this module
# is skipped explicitly as well, so prose here mentioning the marker by name
# cannot make the guard demand that this file join the browser selection.
BROWSER_JOB = "browser"
BROWSER_MARKER_RE = re.compile(r"pytest\.mark\.browser\b")


def load_workflow(name: str) -> dict[str, object]:
    """Load .github/workflows/<name> as parsed YAML."""
    parsed = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(parsed, dict), f"{name} did not parse as a YAML mapping"
    return parsed


def _triggers(workflow: dict[str, object]) -> dict[str, Any]:
    """Return the workflow's ``on:`` block.

    PyYAML follows YAML 1.1, where the bare key ``on`` is the boolean ``True``.
    Both spellings are accepted so the test survives a quoting change.
    """
    raw = workflow.get("on", workflow.get(True))
    assert isinstance(raw, dict), "ci.yml has no `on:` mapping"
    return raw


def _jobs(workflow: dict[str, object]) -> dict[str, Any]:
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "ci.yml has no `jobs:` mapping"
    return jobs


def _steps(workflow: dict[str, object]) -> list[dict[str, Any]]:
    """Every step of every job, flattened."""
    return [
        step
        for job in _jobs(workflow).values()
        for step in job.get("steps", [])
        if isinstance(step, dict)
    ]


def _run_commands(workflow: dict[str, object]) -> list[str]:
    """Every ``run:`` script in the workflow, flattened."""
    return [str(step["run"]) for step in _steps(workflow) if "run" in step]


# ---------------------------------------------------------------------------
# The gate exists and runs all three checks
# ---------------------------------------------------------------------------


def test_ci_workflow_file_exists() -> None:
    assert CI_WORKFLOW.is_file(), (
        "No .github/workflows/ci.yml — the repository has no quality gate, so a "
        "PR can break ruff, mypy, or the coverage floor and still show green."
    )


# A live pytest invocation: optional indentation, an optional path prefix that
# must end in `/`, then bare `pytest` and nothing else on the line.
#
# The prefix class is `[\w./-]` rather than `\S`, and a `(?!#)` lookahead sits
# in front of it, because `\S*` matched a leading `#`: under the looser pattern
# `#.venv/bin/pytest` — a COMMENTED-OUT invocation, exactly what someone writes
# to unblock a red build under release pressure — satisfied the guard, as did
# `:/pytest` and `false||/pytest`. All three are rejected again; `.venv/bin/pytest`
# still passes and any added `-k` / `-m` / `-x` / `--no-cov` still fails on `\s*$`.
PYTEST_INVOCATION_RE = re.compile(r"(?m)^\s*(?!#)(?:[\w./-]*/)?pytest\s*$")

# pyproject.toml's `addopts` is meant to be the only thing deciding what pytest
# runs. `PYTEST_ADDOPTS` in the environment is *appended* to it by pytest itself,
# so a job-level `env:` entry is a complete bypass of that intent — and of
# test_ci_pytest_does_not_disable_coverage, which only reads `run:` scripts.
# `PYTEST_PLUGINS` / `PYTEST_DEBUG` are the same door.
PYTEST_ENV_PREFIX = "PYTEST_"


def test_ci_runs_ruff_mypy_and_pytest() -> None:
    """CI must run the exact same unflagged pytest a contributor runs locally.

    ci.yml installs into a repo-local ``.venv`` and invokes pytest through
    ``.venv/bin/pytest`` rather than a bare `pytest` on PATH — the `bin/`
    wrapper scripts exec `<repo>/.venv/bin/<script>` by design (resolving via
    PATH would exec-loop whenever `bin/` precedes `.venv/bin/`), and
    tests/test_bin_scripts.py asserts on that behaviour. The pattern accepts
    that venv-qualified path while still anchoring end-of-line, so a quietly
    added `-k`, `-m`, `-x`, or `--no-cov` flag fails this test, and it rejects a
    commented-out or shell-neutered invocation (`#.venv/bin/pytest`, `:/pytest`).

    Scope note: this test reads ``run:`` scripts only. The complementary
    "nothing but `addopts` decides what pytest runs" half — no ``PYTEST_*`` in
    any ``env:`` block and no ``PYTEST_ADDOPTS`` anywhere in the file — is
    asserted by ``test_ci_never_configures_pytest_through_the_environment``.
    """
    runs = "\n".join(_run_commands(load_workflow("ci.yml")))

    assert "ruff check" in runs, "ci.yml never runs `ruff check`"
    assert "mypy src/" in runs, "ci.yml never runs `mypy src/`"
    assert PYTEST_INVOCATION_RE.search(runs), (
        "ci.yml never runs pytest without extra flags — expected a bare `pytest`, "
        "optionally through a venv-relative path like `.venv/bin/pytest`, with "
        "nothing else on the line and not commented out"
    )


CEILING_CHECK_RUN = "python scripts/check_ceiling_table.py"


def test_ci_lint_job_builds_a_real_wheel_and_checks_its_static_tree() -> None:
    """RM-50: the globs are compared with a built wheel, not only with the source tree."""
    lint = _jobs(load_workflow("ci.yml"))["lint"]
    runs = [str(step.get("run", "")).strip() for step in lint["steps"] if isinstance(step, dict)]

    assert "python scripts/check_wheel_static.py" in runs


def test_ci_lint_job_runs_the_ceiling_table_check_after_mypy() -> None:
    """RM-04: the lint job runs the ceiling-table check, as its own named step.

    A named step reads as a policy failure, which is what a table/tree mismatch
    is (RM-04.D1). It runs after `mypy src/` so a type error still fails first,
    and in the lint job because that job needs no database, and neither does
    the check.
    """
    lint = _jobs(load_workflow("ci.yml"))["lint"]
    runs = [str(step.get("run", "")).strip() for step in lint["steps"] if isinstance(step, dict)]

    assert CEILING_CHECK_RUN in runs, (
        f"ci.yml's lint job never runs `{CEILING_CHECK_RUN}` — a file can cross "
        "800 lines with no docs/ceiling-table.md row and CI stays green"
    )
    assert "mypy src/" in runs, "ci.yml's lint job no longer runs `mypy src/`"
    assert runs.index(CEILING_CHECK_RUN) > runs.index("mypy src/"), (
        "the ceiling-table check must run after `mypy src/`"
    )


def test_ci_test_job_installs_fzf_before_pytest_with_no_way_to_pass_without_it() -> None:
    """RM-52: the real picker test fails, not skips, on CI, so CI must have the binary."""
    workflow = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["test"]["steps"]
    runs = [str(step.get("run", "")) for step in steps]
    install = next(i for i, run in enumerate(runs) if "apt-get install -y fzf" in run)
    pytest_step = next(i for i, run in enumerate(runs) if run.strip() == ".venv/bin/pytest")
    assert install < pytest_step
    assert "continue-on-error" not in steps[install]
    assert "|| true" not in runs[install]


def test_ci_never_configures_pytest_through_the_environment() -> None:
    """`addopts` must be the only thing deciding what pytest runs — for real.

    ``PYTEST_ADDOPTS`` is appended to ``addopts`` by pytest itself, so
    ``env: {PYTEST_ADDOPTS: "--no-cov"}`` on the `test` job silently switches the
    coverage floor off. The `test` job already carries an ``env:`` block, and
    every other check in this module reads ``run:`` scripts, so nothing noticed.
    Both doors are closed here: no ``PYTEST_*`` key in any ``env:`` mapping
    (top-level, job, or step), and no ``PYTEST_ADDOPTS`` token anywhere in the
    file — which also catches ``export PYTEST_ADDOPTS=...`` inside a ``run:``
    block and an append to ``$GITHUB_ENV``.
    """
    workflow = load_workflow("ci.yml")

    env_keys = sorted(
        f"{key}={value!r}"
        for env in _env_blocks(workflow)
        for key, value in env.items()
        if str(key).upper().startswith(PYTEST_ENV_PREFIX)
    )
    assert not env_keys, (
        f"ci.yml configures pytest through the environment: {env_keys}. "
        "PYTEST_ADDOPTS is appended to pyproject.toml's `addopts`, so this "
        "overrides the marker filter or the coverage floor without touching any "
        "`run:` line that the other tests in this module inspect."
    )

    raw = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "PYTEST_ADDOPTS" not in raw, (
        "ci.yml mentions PYTEST_ADDOPTS. Even outside an `env:` mapping (an "
        "`export` in a run script, or an append to $GITHUB_ENV) it changes what "
        "pytest runs behind the gate's back."
    )


def test_ci_test_job_fetches_tags() -> None:
    """Without `fetch-tags: true`, the CHANGELOG tag check silently degrades.

    ``actions/checkout@v4`` defaults to ``fetch-depth: 1, fetch-tags: false``. A
    bare ``uses: actions/checkout@v4`` therefore leaves the runner's ``.git``
    with a single commit and ZERO tags — not "no v0.3.0", literally none,
    including tags that are already pushed and already linked in
    CHANGELOG.md. ``test_changelog_link_definitions_resolve_to_real_tags``
    (tests/test_repo_hygiene_files.py) shells out to local ``git tag --list``,
    so on that checkout it silently compares every release link against an
    EMPTY set and fails for tags that genuinely exist — confirmed against a
    real GitHub Actions run (31225717460), which reported both `v0.2.1` and
    `v0.2.0` as "tags that do not exist". Reproduced locally: `git fetch
    --no-tags --depth=1 origin <branch>` leaves `git tag --list` empty even
    though the tags are on the remote; adding `--tags` to that same shallow
    fetch surfaces them while the clone stays shallow. Hence: the `test` job's
    Checkout step — the one whose pytest run depends on tag visibility — must
    set `fetch-tags: true`.
    """
    steps = _jobs(load_workflow("ci.yml"))["test"]["steps"]
    checkout = next(
        (step for step in steps if str(step.get("uses", "")).startswith("actions/checkout")),
        None,
    )
    assert checkout is not None, "ci.yml `test` job has no actions/checkout step"
    assert checkout.get("with", {}).get("fetch-tags") is True, (
        "the `test` job's Checkout step must set `fetch-tags: true` — without it "
        "`git tag --list` returns nothing on the runner and "
        "test_changelog_link_definitions_resolve_to_real_tags silently checks "
        "against an empty tag set instead of real ones"
    )


def test_ci_pytest_does_not_disable_coverage() -> None:
    """CI must inherit pyproject.toml's coverage floor, never override it.

    ONE carve-out, and it is deliberately narrow. The `browser` job runs a
    PATH-RESTRICTED selection of the browser harness, which cannot meet a
    whole-package 85% floor and would fail on coverage instead of on browser
    behaviour. That job may therefore pass ``--no-cov`` — but only on a command
    that names a path under ``tests/``. A bare suite run with ``--no-cov`` is
    still rejected there, so the carve-out cannot grow into "the browser job
    may switch coverage off for everything".

    ``--cov-fail-under`` is rejected everywhere with no exception: overriding
    the floor is never the same act as declining to measure a slice of it.
    """
    for job_name, job in _jobs(load_workflow("ci.yml")).items():
        for step in job.get("steps", []):
            if not isinstance(step, dict) or "run" not in step:
                continue
            command = str(step["run"])
            assert "--cov-fail-under" not in command, (
                f"ci.yml job {job_name!r} overrides the coverage floor instead of "
                f"inheriting it: {command!r}"
            )
            if "--no-cov" not in command:
                continue
            selects_paths = any(
                token.startswith("tests/") for token in shlex.split(command)
            )
            assert job_name == BROWSER_JOB and selects_paths, (
                f"ci.yml job {job_name!r} disables coverage: {command!r}. Only the "
                f"{BROWSER_JOB!r} job may, and only on a selection that names a "
                "path under tests/ — the coverage floor is the point of the gate."
            )


# ---------------------------------------------------------------------------
# Database safety
# ---------------------------------------------------------------------------


def _env_blocks(workflow: dict[str, object]) -> list[dict[str, Any]]:
    """Every ``env:`` mapping in the workflow — top level, per job, per step."""
    blocks: list[dict[str, Any]] = []
    top_env = workflow.get("env")
    if isinstance(top_env, dict):
        blocks.append(top_env)
    for job in _jobs(workflow).values():
        if isinstance(job.get("env"), dict):
            blocks.append(job["env"])
    for step in _steps(workflow):
        if isinstance(step.get("env"), dict):
            blocks.append(step["env"])
    return blocks


def test_ci_never_targets_the_prod_database() -> None:
    workflow = load_workflow("ci.yml")
    urls = [
        str(value)
        for env in _env_blocks(workflow)
        for key, value in env.items()
        if key in {"DATABASE_URL", "TEST_DATABASE_URL"}
    ]

    assert urls, "ci.yml pins no DATABASE_URL/TEST_DATABASE_URL — the prod fallback could apply"
    for url in urls:
        assert ":5434/" in url, f"CI database URL is not on the test port 5434: {url}"
        assert url.rsplit("/", 1)[-1].endswith(
            "_test"
        ), f"CI database name does not end in `_test`: {url}"

    raw = CI_WORKFLOW.read_text(encoding="utf-8")
    for forbidden in ("55432", ":5433", '/second_brain"'):
        assert forbidden not in raw, f"ci.yml references a prod database token: {forbidden!r}"


def test_ci_tears_down_with_if_always() -> None:
    teardown = [
        step
        for step in _steps(load_workflow("ci.yml"))
        if "docker compose" in str(step.get("run", "")) and " down" in str(step.get("run", ""))
    ]

    assert teardown, "ci.yml never tears the compose stack down"
    for step in teardown:
        assert step.get("if") == "always()", (
            f"compose teardown step {step.get('name')!r} is not `if: always()` — "
            "a failed suite would leak the container"
        )


# ---------------------------------------------------------------------------
# Workflow hygiene
# ---------------------------------------------------------------------------


def test_ci_declares_least_privilege_permissions() -> None:
    assert load_workflow("ci.yml").get("permissions") == {"contents": "read"}


def test_ci_concurrency_cancels_only_on_pull_requests() -> None:
    concurrency = load_workflow("ci.yml").get("concurrency")

    assert isinstance(concurrency, dict), "ci.yml declares no `concurrency:` block"
    assert concurrency.get("cancel-in-progress") == "${{ github.event_name == 'pull_request' }}", (
        "master/main runs must keep a complete audit trail; only PR runs cancel"
    )


def test_ci_triggers_match_the_house_pattern() -> None:
    triggers = _triggers(load_workflow("ci.yml"))

    assert "pull_request" in triggers
    assert "workflow_dispatch" in triggers
    assert triggers["push"]["branches"] == ["main", "master"]


# ---------------------------------------------------------------------------
# The README badge must point at a workflow that exists
# ---------------------------------------------------------------------------


def test_readme_ci_badge_points_at_ci_workflow() -> None:
    ci_badge_lines = [
        line for line in README.read_text(encoding="utf-8").splitlines() if "[![CI]" in line
    ]

    assert ci_badge_lines, "README carries no CI badge"
    for line in ci_badge_lines:
        assert (
            "workflows/ci.yml" in line
        ), f"README CI badge does not point at the quality gate: {line.strip()!r}"


@pytest.mark.parametrize(
    "workflow_file",
    sorted(
        {m.group("workflow") for m in BADGE_URL_RE.finditer(README.read_text(encoding="utf-8"))}
    ),
)
def test_readme_badges_reference_existing_workflows(workflow_file: str) -> None:
    assert (
        WORKFLOWS / workflow_file
    ).is_file(), f"README badges a workflow that does not exist: {workflow_file}"


# ---------------------------------------------------------------------------
# The default suite must stay runnable without Ollama
# ---------------------------------------------------------------------------


def _live_db_modules() -> list[Path]:
    return sorted(
        (
            path
            for path in TESTS_DIR.rglob("test_*.py")
            if LIVE_DB_MARKER_RE.search(path.read_text(encoding="utf-8"))
        ),
        key=lambda path: path.name,
    )


@pytest.mark.parametrize("module_path", _live_db_modules(), ids=lambda path: path.name)
def test_default_suite_needs_no_ollama(module_path: Path) -> None:
    """A ``live_db`` module runs in CI, where Postgres and Ollama are absent.

    ``live_db`` IS in pyproject.toml's marker exclusion list as of 2026-08-07
    (C7), so these modules do not execute in CI at all. The skip contract below
    still matters: ``pytest -m live_db --no-cov`` runs them deliberately on
    machines that may have neither corpus nor Ollama, and they must degrade to a
    skip rather than a failure there. Formerly this docstring read "deliberately
    NOT in ... the exclusion list",
    so these modules execute on a runner that has neither the prod corpus nor
    Ollama. Each therefore has to reach ``pytest.skip(...)`` on an unreachable
    service; a hard failure there would make the gate red for the wrong reason.
    """
    source = module_path.read_text(encoding="utf-8")

    assert "pytest.skip(" in source or GATED_MARKER_RE.search(source), (
        f"{module_path.name} is marked live_db but never calls pytest.skip() — "
        "it will FAIL rather than skip on a runner without Postgres/Ollama"
    )


# ---------------------------------------------------------------------------
# Gate-policy regression (C7 iteration 3).
#
# Deselecting `live_db` was correct: those tests assert ranking against the
# operator's live PRODUCTION corpus, so they reported machine conditions rather
# than code. Deselecting `live_ollama` alongside it was NOT — that marker does
# double duty, and on tests/test_llm_hermeticity.py it merely lifts the socket
# ban for a test that needs no live service, runs in 0.25 s, and is the ONLY
# proof that `_forbid_live_ollama`'s escape hatch still works.
#
# Removing the proof that a guard works is the same failure class the whole
# review was hunting — a reassuring artifact that does nothing — and it was
# introduced BY a fix aimed at that class. This test is what stops one token
# reintroducing it silently: without it, re-adding `and not live_ollama` leaves
# every test green and the coverage floor intact.
# ---------------------------------------------------------------------------


def _addopts() -> str:
    """The `addopts` string from pyproject's pytest config."""
    import tomllib

    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    addopts = data["tool"]["pytest"]["ini_options"]["addopts"]
    assert isinstance(addopts, str)
    return addopts


def test_live_db_is_deselected_from_the_default_suite() -> None:
    """The gate must not depend on a live production corpus."""
    assert "not live_db" in _addopts()


def test_live_ollama_is_NOT_deselected_from_the_default_suite() -> None:
    """...but `live_ollama` must stay IN, or the escape-hatch proof leaves the gate.

    `tests/test_llm_hermeticity.py::test_live_ollama_marker_lifts_the_guard`
    carries `live_ollama` and nothing else. Deselecting the marker removes the
    only test proving the opt-out works, and a later break in it would surface
    as a confusing corpus error under `pytest -m live_db` instead of a red test.

    Both canary modules carry BOTH markers, so `not live_db` alone already keeps
    them out — deselecting `live_ollama` buys nothing and costs the guard.
    """
    assert "not live_ollama" not in _addopts(), (
        "`live_ollama` was re-added to the addopts deselection. That removes "
        "test_live_ollama_marker_lifts_the_guard from the default suite — the "
        "only proof the Ollama-guard escape hatch works. `not live_db` alone "
        "already deselects the canaries; see the comment above this test."
    )


def test_the_hermeticity_escape_hatch_test_carries_only_live_ollama() -> None:
    """Pins the premise the test above depends on.

    If that test ever also gained `live_db`, `not live_db` would deselect it and
    the assertion above would pass while the guard's proof quietly left the gate
    anyway — the same defect through a different door.
    """
    source = (REPO_ROOT / "tests" / "test_llm_hermeticity.py").read_text("utf-8")
    marker_block = source[: source.index("def test_live_ollama_marker_lifts_the_guard")]
    tail = marker_block[marker_block.rindex("\n\n") :]
    assert "live_ollama" in tail
    assert "live_db" not in tail, (
        "test_live_ollama_marker_lifts_the_guard gained a live_db marker, which "
        "the default suite deselects — it would silently leave the gate."
    )


# ---------------------------------------------------------------------------
# The browser harness gate
#
# `addopts` deselects the `browser` marker from the default suite, so the
# `test` job above runs NONE of the browser harness. A dedicated job does, and
# these tests pin the two ways that job can look healthy while gating nothing:
# it can disappear, and — far more likely — it can keep running while a newly
# added browser module sits outside its selection.
# ---------------------------------------------------------------------------


def _browser_pytest_command(workflow: dict[str, object]) -> str:
    """The single pytest invocation in the `browser` job."""
    job = _jobs(workflow).get(BROWSER_JOB)
    assert isinstance(job, dict), (
        f"ci.yml has no {BROWSER_JOB!r} job — the browser harness is deselected "
        "from the default suite by `addopts`, so without this job those tests "
        "run in NO workflow at all."
    )
    commands = [
        str(step["run"])
        for step in job.get("steps", [])
        if isinstance(step, dict) and "run" in step and re.search(r"\bpytest\b", str(step["run"]))
    ]
    assert len(commands) == 1, (
        f"expected exactly one pytest invocation in the {BROWSER_JOB!r} job, "
        f"found {len(commands)}: {commands!r}. More than one makes 'what does "
        "this job actually select' ambiguous, and these guards read only one."
    )
    return commands[0]


def _selection_patterns(command: str) -> list[str]:
    """The `tests/...` path arguments of a pytest command."""
    return [token for token in shlex.split(command) if token.startswith("tests/")]


def _modules_carrying_the_browser_marker(root: Path | None = None) -> list[Path]:
    """Every tests/ module whose source applies the `browser` marker.

    ``rglob``, not ``glob``. The non-recursive form saw 436 of the 461 modules
    under ``tests/``, leaving the 25 in ``tests/wiki/``, ``tests/graphrag/`` and
    ``tests/derived_links/`` invisible — so the caller's "every module carrying
    the marker is inside the selection" was false for a quarter of the tree, and
    its anti-vacuity check could not notice because the top-level modules kept
    the list non-empty.

    Returns paths RELATIVE to the search root, so a subpackage module reads as
    ``wiki/test_x.py`` rather than collapsing to ``test_x.py`` and matching a
    top-level selection pattern it is not actually covered by.

    ``root`` is injectable so the guard can be pointed at a planted tree and
    shown to see a subpackage marker — see
    :func:`test_browser_module_discovery_descends_into_subpackages`.
    """
    base = TESTS_DIR if root is None else root
    this_module = Path(__file__).resolve()
    return sorted(
        path.relative_to(base)
        for path in base.rglob("test_*.py")
        if path.resolve() != this_module
        and BROWSER_MARKER_RE.search(path.read_text(encoding="utf-8"))
    )


def test_ci_gates_the_browser_harness() -> None:
    """The browser job exists and actually selects the browser marker."""
    command = _browser_pytest_command(load_workflow("ci.yml"))

    assert "-m browser" in command, (
        f"the {BROWSER_JOB!r} job's pytest run does not select the `browser` "
        f"marker: {command!r}"
    )
    assert _selection_patterns(command), (
        f"the {BROWSER_JOB!r} job names no path under tests/: {command!r}. A bare "
        "`-m browser` collects the WHOLE suite before markers are applied, and "
        "tests/test_restore_gate.py and tests/test_restore_swap.py open a "
        "database connection at import time — so it would need a Postgres this "
        "job deliberately does not start."
    )


def test_ci_browser_selection_covers_every_browser_module() -> None:
    """Every module carrying the `browser` marker must be inside the selection.

    This is the guard against the failure the named-file selection would have
    caused: three new browser suites land, the workflow keeps running the one
    file it names, and CI stays green having executed none of them. A gate that
    certifies nothing while looking like it certifies everything.

    The module list is discovered from the MARKER rather than from the filename
    glob, so a module named outside the `test_ui_browser*` convention is caught
    too — a filename oracle would agree with the workflow's glob by construction
    and both would miss it together.
    """
    command = _browser_pytest_command(load_workflow("ci.yml"))
    patterns = _selection_patterns(command)
    modules = _modules_carrying_the_browser_marker()

    # Without this the test passes vacuously the day the marker is renamed or
    # the discovery regex stops matching — the exact shape of dead guard this
    # module exists to prevent.
    assert modules, (
        "no tests/ module applies the `browser` marker, so this guard just "
        "checked nothing. Either the harness was deleted (then delete the "
        f"{BROWSER_JOB!r} job too) or BROWSER_MARKER_RE no longer matches how "
        "the marker is written."
    )

    uncovered = [
        f"tests/{module.as_posix()}"
        for module in modules
        if not any(fnmatch.fnmatch(f"tests/{module.as_posix()}", pattern) for pattern in patterns)
    ]
    assert not uncovered, (
        f"these modules carry the `browser` marker but no CI job runs them: "
        f"{uncovered}. The {BROWSER_JOB!r} job selects {patterns} — widen that "
        f"selection in .github/workflows/ci.yml, or those tests are dead weight "
        "that CI never executes."
    )


def test_browser_module_discovery_descends_into_subpackages(tmp_path: Path) -> None:
    """The discovery above must see a marked module inside a ``tests/`` subpackage.

    Guarding the guard, on a planted tree rather than on a count. The
    non-recursive ``glob`` this replaced returned only the top-level module, and
    the caller's anti-vacuity ``assert modules`` could not tell the difference —
    a non-empty list looks identical whether or not the subpackages were read.
    So the assertion is on the SUBPACKAGE entry specifically, and on its path
    keeping the subdirectory: a marked ``wiki/test_x.py`` reported as
    ``test_x.py`` would silently match a top-level selection pattern that does
    not cover it.

    ``tests/wiki``, ``tests/graphrag`` and ``tests/derived_links`` are real
    subpackages of this tree; the planted names are not, so this cannot pass by
    accidentally reading the repository instead of ``tmp_path``.
    """
    # Arrange — one marked module at the top level, one nested, one unmarked
    # sibling of each so the filter still has to do work.
    marked = "import pytest\n\npytestmark = pytest.mark.browser\n"
    unmarked = "def test_nothing() -> None:\n    pass\n"
    (tmp_path / "test_top_marked.py").write_text(marked)
    (tmp_path / "test_top_plain.py").write_text(unmarked)
    nested = tmp_path / "subpkg"
    nested.mkdir()
    (nested / "test_nested_marked.py").write_text(marked)
    (nested / "test_nested_plain.py").write_text(unmarked)

    # Act
    found = _modules_carrying_the_browser_marker(root=tmp_path)

    # Assert
    assert [module.as_posix() for module in found] == [
        "subpkg/test_nested_marked.py",
        "test_top_marked.py",
    ], f"discovery missed a subpackage module or mangled its path: {found}"


def test_ci_browser_selection_is_order_deterministic() -> None:
    """The selection must not be a glob, and its order must be stated.

    WHAT THIS PINS, AND WHY IT IS NOT THE COVERAGE GUARD ABOVE. That one asks
    "is every browser module inside the selection" — a set question, which a
    glob answers perfectly. This asks "will these modules run in the same ORDER
    everywhere", which a glob cannot answer at all, because the SHELL expands it
    using the ambient locale and pytest honours argument order.

    MEASURED. Under macOS's default ``en_US.UTF-8``, ICU weights ``_`` against
    ``.`` differently from byte order, so ``tests/test_ui_browser*.py`` expands
    with ``test_ui_browser.py`` LAST; under a POSIX-locale runner it expands
    FIRST. The same command therefore ran the selected modules in two
    different orders on two machines. An order-dependent interaction that only
    bites when a module runs first is invisible to local reproduction *by
    construction*, and "it passes locally" stops being evidence about CI. That
    is the concrete defect this test exists to prevent recurring, not a
    tidiness rule.

    ``LC_ALL=C pytest …`` IS NOT AN ACCEPTABLE FIX and the no-metacharacter
    assertion below deliberately rejects it. A variable-assignment PREFIX sets
    the environment of the command being run; the surrounding shell has already
    expanded the glob by then, so the prefix changes nothing about the order.
    Exporting the locale on an earlier line does work — and makes correctness
    depend on two lines staying in sequence, which a later editor can collapse
    back into a prefix with no visible symptom. Explicit paths have no
    expansion left to vary.

    THE ORDER IS BYTE ORDER, and that choice is conservative rather than
    arbitrary: it is exactly what the old glob produced on the POSIX-locale
    runner, so pinning it changes CI's behaviour by nothing at all. It does
    constrain a future author who wants a deliberate non-alphabetical order
    (slowest first, say). That is a real cost, accepted: if someone wants that,
    they should change this assertion and say why in the same commit, which is
    precisely the conversation a silent locale dependency prevented.
    """
    command = _browser_pytest_command(load_workflow("ci.yml"))
    patterns = _selection_patterns(command)

    globbed = [p for p in patterns if any(ch in p for ch in "*?[")]
    assert not globbed, (
        f"the {BROWSER_JOB!r} job selects with glob patterns {globbed}. The "
        "shell expands those using the ambient locale, so this job runs the "
        "modules in one order here and a different one on a developer's macOS "
        "box — measured: test_ui_browser.py expands LAST under en_US.UTF-8 and "
        "FIRST under LC_ALL=C. List the paths explicitly instead. An "
        "`LC_ALL=C` prefix does NOT fix this: the glob is expanded before that "
        "variable reaches anything."
    )

    expected = [f"tests/{module.as_posix()}" for module in _modules_carrying_the_browser_marker()]
    assert patterns == expected, (
        f"the {BROWSER_JOB!r} job selects {patterns}, expected {expected} — "
        "every module carrying the `browser` marker, in byte order. Byte order "
        "is what the previous glob produced on the POSIX-locale runner, so this "
        "is the existing behaviour written down rather than a new one."
    )


def test_ci_browser_job_starts_no_database() -> None:
    """The browser job's "needs no Postgres" claim, pinned.

    The harness stubs the API at the network layer, so this job starts no
    container and defines no DATABASE_URL. If that stops being true the job has
    quietly become a second, slower copy of the `test` job.
    """
    job = _jobs(load_workflow("ci.yml"))[BROWSER_JOB]

    assert "services" not in job, (
        f"the {BROWSER_JOB!r} job declares `services:` — the browser harness is "
        "hermetic and needs no database"
    )
    env_keys = [key for key in (job.get("env") or {})]
    assert not env_keys, (
        f"the {BROWSER_JOB!r} job declares env {env_keys} — it needs no "
        "DATABASE_URL, and one here would point the harness at a real database"
    )


#: The `test` job's floor. The same suite ran 25-26 min on fast runner hosts and up to 41 min
#: on slow ones (1.6-1.9x slower per file); at 45 two runs were cancelled at 94% (about 48 min).
TEST_JOB_MIN_TIMEOUT = 60


def test_ci_test_job_timeout_leaves_room_for_a_slow_runner_host() -> None:
    """The `test` job's timeout-minutes stays at or above the floor."""
    job = _jobs(load_workflow("ci.yml"))["test"]

    timeout = job.get("timeout-minutes")
    assert isinstance(timeout, int) and timeout >= TEST_JOB_MIN_TIMEOUT, (
        f"the 'test' job's timeout-minutes is {timeout!r}; it must be at least "
        f"{TEST_JOB_MIN_TIMEOUT}, or a slow runner host cancels a green suite"
    )


#: The `browser` job's floor. The apt install-deps step is not covered by the
#: chromium cache and has at times taken 11 to 13 min on a runner; at 20 the job was cancelled.
BROWSER_JOB_MIN_TIMEOUT = 35


def test_ci_browser_job_timeout_leaves_room_for_the_uncached_install() -> None:
    """The `browser` job's timeout-minutes stays at or above the floor."""
    job = _jobs(load_workflow("ci.yml"))[BROWSER_JOB]

    timeout = job.get("timeout-minutes")
    assert isinstance(timeout, int) and timeout >= BROWSER_JOB_MIN_TIMEOUT, (
        f"the {BROWSER_JOB!r} job's timeout-minutes is {timeout!r}; it must be at "
        f"least {BROWSER_JOB_MIN_TIMEOUT}, or a slow apt install-deps cancels the run"
    )
