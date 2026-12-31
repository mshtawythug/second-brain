"""BL-62. All filesystem fixtures are synthetic. Never contact an engine or listener."""
from __future__ import annotations

import errno
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

import psycopg
import pytest
import typer
from typer.testing import CliRunner

from brain import config, setup
from brain.cli import app
from brain.db import migrations_dir
from brain.setup_reuse import _engine_stamp as _ORIGINAL_STAMP
from brain.vault.mirror_journal import _EXPECTED as _MIRROR_SCHEMA

pytestmark = pytest.mark.nodb

ID = "a" * 64
PORT = 55498
SECRET = "private-test-marker"


def forbidden(*args: object, **kwargs: object) -> None:
    pytest.fail("unexpected real process, connection or prompt")


class Runtime:
    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        self.vault = root / "vault"
        self.calls: list[list[str]] = []
        self.bound: list[tuple[str, int]] = []
        self.errno: int | None = None
        self.ids = [ID]
        self.details: dict[str, Any] = {
            "id": ID, "name": "/second-brain-postgres", "image": "pgvector/pgvector:pg16",
            "digest": "sha256:"+"1"*64,
            "running": True, "health": "healthy", "started": "2026-01-01T00:00:00Z",
            "project": "brain", "service": "postgres", "directory": str(self.home),
            "compose": str(self.home / "docker-compose.yml"),
            "ports": {"5432/tcp": [{"HostIp": ip, "HostPort": str(PORT)}
                                   for ip in ("0.0.0.0", "::")]},
            "mounts": [{"Type": "bind", "Source": str(self.home / "data/postgres"),
                        "Destination": "/var/lib/postgresql/data", "RW": True}],
        }
        self.db: dict[str, Any] = {
            "database": "second_brain", "role": "brain", "readonly": True,
            "port": 5432, "major": 16, "system": "7340000000000000001",
            "directory": "/var/lib/postgresql/data", "tables": True, "age": False,
            "permissions": True, "shape": True, "extensions": True, "dimensions": [1024, 1024],
            "journal": [list(row) for row in sorted(_MIRROR_SCHEMA)],
            "migrations": sorted(p.name for p in migrations_dir().glob("*.sql")),
        }
        self.fault: str | None = None
        self.stamp = (1, 2)

    def socket(self, *args: Any, **kw: Any) -> Any:
        class Bind:
            def __enter__(inner) -> Bind:
                return inner

            def __exit__(inner, *exc: Any) -> None:
                pass

            def bind(inner, address: tuple[str, int]) -> None:
                self.bound.append(address)
                if self.errno:
                    raise OSError(self.errno, SECRET)

            connect = forbidden

        return Bind()

    def run(self, args: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        out = ""
        if args[0] == "/usr/bin/docker":
            assert args[1] == "--host=unix:///run/docker.sock"
            assert 0 < kw["timeout"] <= 5 and not kw.get("shell")
            assert not set(kw["env"]) - {"PATH", "HOME", "LC_ALL"}
            assert not any("postgresql:" in a or SECRET in a for a in args)
            if self.fault == "timeout":
                raise subprocess.TimeoutExpired(SECRET, 1)
            if self.fault == "engine":
                return subprocess.CompletedProcess(args, 1, SECRET, SECRET)
            if args[2] == "ps":
                out = "\n".join(self.ids)
            elif args[2] == "image":
                out = "sha256:"+"1"*64
            elif args[2] == "inspect":
                assert args[-1] == ID
                out = json.dumps(self.details)
            elif args[2] == "exec":
                assert ID in args and "-i" in args
                if "/usr/bin/stat" in args:
                    info = (self.home / "data/postgres").stat()
                    out = f"{info.st_dev}:{info.st_ino}" if self.fault != "inode" else "0:0"
                else:
                    assert "-X" in args and "-w" in args and "/var/run/postgresql" in args
                    assert "default_transaction_read_only=on" in " ".join(args)
                    assert "public.schema_migrations" in args[-1]
                    out = json.dumps(self.db)
                    if self.fault == "replacement":
                        self.ids[:] = ["b" * 64]
                    if self.fault == "restart":
                        self.details["started"] = "2026-01-01T01:00:00Z"
            else:
                pytest.fail("unexpected engine command")
        return subprocess.CompletedProcess(args, 0, out+"\n", "")

    def invoke(self, *extra: str, profile: str = "minimal", port: int = PORT) -> Any:
        result = CliRunner().invoke(app, [
            "setup", "--profile", profile, "--non-interactive", "--skip-skill",
            "--brain-home", str(self.home), "--vault", str(self.vault), "--port", str(port),
            *extra,
        ], catch_exceptions=False)
        assert SECRET not in result.output
        return result

    def manifest(self) -> dict[Path, tuple[int, int, bytes]]:
        return {
            p: (p.lstat().st_mode, p.lstat().st_mtime_ns,
                p.read_bytes() if not p.is_symlink() and p.is_file() else b"")
            for p in self.home.parent.rglob("*")
        }

    def check(self, *extra: str, ok: bool = False, **opts: Any) -> None:
        before = self.manifest()
        env = dict(os.environ)
        result = self.invoke(*extra, **opts)
        assert result.exit_code == (0 if ok else 1), result.output
        assert ("already configured" in result.output.lower()) == ok
        assert ("no changes made" in result.output.lower()) == ok
        assert self.manifest() == before and dict(os.environ) == env
        assert all(cmd[0] == "/usr/bin/docker" for cmd in self.calls)
        assert str(self.home) not in result.output and "Stop the process" not in result.output

    def queries(self) -> list[list[str]]:
        return [cmd for cmd in self.calls if "-X" in cmd]


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Runtime:
    root = tmp_path.resolve()
    env = Runtime(root)
    monkeypatch.setattr(socket, "socket", env.socket)
    monkeypatch.setattr(subprocess, "run", env.run)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(psycopg, "connect", forbidden)
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/docker")
    monkeypatch.setattr(typer, "prompt", forbidden)
    monkeypatch.setattr(config, "_project_dotenv", lambda: root / "absent")
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(root))
    # Setup exports these two directly. Register both before removing them.
    monkeypatch.setenv("BRAIN_HOME", str(env.home))
    monkeypatch.setenv("BRAIN_VAULT_PATH", str(env.vault))
    for key in list(os.environ):
        if key.startswith(("DOCKER_", "COMPOSE_", "PG")) or key in {
            "DATABASE_URL", "BRAIN_GRAPH_ENABLED", "BRAIN_EMBEDDER", "BRAIN_COMPOSE_PROJECT",
            "BRAIN_HOME", "BRAIN_VAULT_PATH", "OLLAMA_HOST", "QWEN3_MODEL",
        }:
            monkeypatch.delenv(key)
    monkeypatch.setattr("brain.setup_reuse._engine_stamp", lambda: env.stamp)
    # Real setup rendering, including shims, behind a recording fake runtime.
    result = env.invoke()
    assert result.exit_code == 0, result.output
    assert any("up" in call for call in env.calls) and any("init" in c for c in env.calls)
    assert env.bound[0] == ("127.0.0.1", PORT)
    env.calls.clear()
    env.errno = errno.EADDRINUSE
    return env


def test_matching_rerun_is_read_only(installed: Runtime) -> None:
    installed.check(ok=True)
    assert installed.queries()
    assert sum("inspect" in c for c in installed.calls) >= 2


@pytest.mark.parametrize("fault", ["engine", "timeout", "replacement", "restart", "inode"])
def test_incomplete_or_replaced_runtime(installed: Runtime, fault: str) -> None:
    installed.fault = fault
    installed.check()
    if fault in {"engine", "timeout", "inode"}:
        assert not installed.queries()


@pytest.mark.parametrize("port", ["-1", "0", "65536"])
def test_public_port_range_before_setup(monkeypatch: pytest.MonkeyPatch, port: str) -> None:
    seen: list[dict[str, Any]] = []

    def called(**kw: Any) -> None:
        seen.append(kw)

    monkeypatch.setattr(setup, "run_setup", called)
    result = CliRunner().invoke(app, ["setup", "--port", port], env={"COLUMNS": "200"})
    assert not seen and result.exit_code == 2, result.output
    boundary = "less than or equal to 65535" if port == "65536" else "greater than or equal to 1"
    assert boundary in result.output or "1<=x<=65535" in result.output, result.output


@pytest.mark.parametrize("flag", ["--dry-run", "--reset", "--daemons"])
def test_no_mutation_or_probe_on_busy_unsafe_requests(installed: Runtime, flag: str) -> None:
    installed.check(flag)
    assert installed.calls == []


@pytest.mark.parametrize("error", [errno.EACCES, errno.ETIMEDOUT, errno.EINVAL])
def test_bind_errors_are_not_occupancy(installed: Runtime, error: int) -> None:
    installed.errno = error
    installed.check()
    assert not installed.calls


@pytest.mark.parametrize("key,value", [
    ("name", "/other"), ("project", "another"), ("service", "redis"),
    ("directory", "/untrusted"), ("compose", "/wrong"), ("running", False),
    ("running", 1), ("health", "starting"), ("image", "unrecognized"), ("started", ""),
    ("digest", "sha256:"+"b"*64), ("id", "x"), ("mounts", []), ("mounts", [{}]),
    ("ports", {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORT)}]}),
    ("ports", {"5432/tcp": [{"HostIp": ip, "HostPort": str(PORT+1)}
                            for ip in ["0.0.0.0", "::"]]}),
])
def test_inexact_instance_never_enters_container(
    installed: Runtime, key: str, value: object,
) -> None:
    installed.details[key] = value
    installed.check()
    assert not any("exec" in c for c in installed.calls)


@pytest.mark.parametrize("name,value", [
    ("Source", "/another"), ("Destination", "/other"), ("Type", "volume"), ("RW", False),
])
def test_exact_bind(installed: Runtime, name: str, value: object) -> None:
    installed.details["mounts"][0][name] = value
    installed.check()
    assert not any("exec" in c for c in installed.calls)


@pytest.mark.parametrize("ids", [[], [ID, ID], ["-it"], [ID[:12]]])
def test_ambiguous_container(installed: Runtime, ids: list[str]) -> None:
    installed.ids = ids
    installed.check()
    assert len(installed.calls) == 1


@pytest.mark.parametrize("key,value", [
    ("database", "wrong"), ("role", "other"), ("readonly", False), ("port", 5433),
    ("directory", "/tmp"), ("system", "bad"), ("major", 17), ("age", True),
    ("permissions", False), ("shape", None), ("extensions", 1), ("tables", False),
    ("dimensions", [1024, 4096]), ("migrations", []), ("migrations", None),
])
def test_incomplete_database(installed: Runtime, key: str, value: object) -> None:
    installed.db[key] = value
    installed.check()
    assert len(installed.queries()) == 1


@pytest.mark.parametrize("change", ["stale", "future", "gap", "duplicate"])
def test_current_ledger(installed: Runtime, change: str) -> None:
    names = installed.db["migrations"]
    if change == "stale":
        names.pop()
    elif change == "future":
        names.append("999_future.sql")
    elif change == "gap":
        names.pop(1)
    else:
        names.append(names[-1])
    installed.check()


@pytest.mark.parametrize("key", [
    "DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_CONFIG", "COMPOSE_FILE", "COMPOSE_PROJECT_NAME",
    "PGSERVICE", "PGOPTIONS", "PGHOST", "BRAIN_COMPOSE_PROJECT", "BRAIN_HOME",
    "BRAIN_VAULT_PATH", "DATABASE_URL", "BRAIN_GRAPH_ENABLED", "BRAIN_EMBEDDER",
])
def test_environment_conflicts(
    installed: Runtime, monkeypatch: pytest.MonkeyPatch, key: str,
) -> None:
    monkeypatch.setenv(key, SECRET)
    installed.check()
    assert not installed.calls


@pytest.mark.parametrize("variant", [
    "missing", "other", "hardlink", "writable", "symbolic", "oversized", "binary", "duplicate",
    "shim", "compose", "profile", "port", "override", "marker", "cwd", "project", "vault",
    "home", "mount",
])
def test_unsafe_or_inconsistent_configuration(
    installed: Runtime, monkeypatch: pytest.MonkeyPatch, variant: str,
) -> None:
    home = installed.home
    env = home / ".env"
    opts: dict[str, Any] = {}
    if variant == "missing":
        env.unlink()
    elif variant == "hardlink":
        os.link(env, home / "other")
    elif variant == "writable":
        env.chmod(0o666)
    elif variant == "symbolic":
        env.rename(home / "other")
        env.symlink_to(home / "other")
    elif variant == "oversized":
        env.write_bytes(b"x"*65537)
    elif variant == "binary":
        env.write_bytes(b"\xff")
    elif variant == "duplicate":
        env.write_text(env.read_text() + f"\nDATABASE_URL={SECRET}\n")
    elif variant == "shim":
        (home / ".shims/brain-up").chmod(0o600)
    elif variant == "compose":
        (home / "docker-compose.yml").write_text(SECRET)
    elif variant == "profile":
        opts["profile"] = "standard"
    elif variant == "port":
        opts["port"] = PORT+1
    elif variant == "override":
        monkeypatch.setenv("BRAIN_VAULT_PATH", str(home/"alternate"))
    elif variant == "marker":
        env.write_text(env.read_text().split("\n",1)[1])
    elif variant == "cwd":
        monkeypatch.delenv("BRAIN_IGNORE_CWD_DOTENV", raising=False)
        (home.parent / ".env").write_text(SECRET)
    elif variant == "project":
        monkeypatch.setattr(config, "_project_dotenv", lambda: home / "other.env")
        (home / "other.env").write_text(SECRET)
    elif variant == "vault":
        installed.vault.symlink_to(home)
    elif variant == "home":
        home.rename(home.parent / "prior")
        home.symlink_to(home.parent / "prior")
    elif variant == "mount":
        (home / "data/postgres").rmdir()
        (home / "data/postgres").symlink_to(home / "bin")
    else:
        env.write_text(SECRET)
    installed.check(**opts)
    assert not installed.calls


def test_docker_default_could_be_remote(installed: Runtime) -> None:
    cfg = Path.home() / ".docker" / "config.json"
    cfg.parent.mkdir()
    cfg.write_text(json.dumps({"currentContext": SECRET}))
    installed.check()
    assert not installed.calls


def test_busy_after_reset_prompt(installed: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    installed.errno = None

    def confirm(*args: object, **kw: object) -> str:
        installed.errno = errno.EADDRINUSE
        return "yes, delete my data"

    monkeypatch.setattr(typer, "prompt", confirm)
    # A fake delete records the call without touching even the private setup files.
    deleted: list[Path] = []
    monkeypatch.setattr(shutil, "rmtree", deleted.append)
    result = installed.invoke("--reset")
    assert result.exit_code == 1
    assert not deleted and not installed.calls


@pytest.mark.parametrize("field", ["unique", "field", "extra", "wrong-order"])
def test_journal_proof(installed: Runtime, field: str) -> None:
    journal = installed.db["journal"]
    if field == "unique":
        journal[0][-1] = False
    elif field == "field":
        journal[0][1] = "unrelated"
    elif field == "extra":
        journal.append(journal[0])
    else:
        journal.reverse()
    installed.check()
    assert len(installed.queries()) == 1


@pytest.mark.parametrize("profile,embedder", [
    ("minimal", "none"), ("standard", "arctic"), ("standard", "none"),
    ("standard", "qwen3"), ("full", "arctic"), ("full", "none"),
])
def test_generated_profiles_and_legacy_evidence(
    installed: Runtime, profile: str, embedder: str,
) -> None:
    installed.home = installed.home.parent / profile
    installed.errno = None
    args = ("--embedder", embedder)
    first = installed.invoke(*args, profile=profile)
    assert first.exit_code == 0, first.output
    installed.errno = errno.EADDRINUSE
    installed.calls.clear()
    installed.details.update(
        directory=str(installed.home), compose=str(installed.home / "docker-compose.yml"),
    )
    installed.details["mounts"][0]["Source"] = str(installed.home / "data/postgres")
    compose = (installed.home / "docker-compose.yml").read_text()
    image, = [s.strip().split()[1] for s in compose.splitlines() if s.startswith("    image:")]
    installed.details["image"] = image
    installed.db.update(age=profile == "full", dimensions=[4096 if embedder == "qwen3" else 1024]*2)
    installed.check(*args, profile=profile, ok=True)
    dotenv = installed.home / ".env"
    line, rest = dotenv.read_text().split("\n", 1)
    assert line == f"# brain setup profile: {profile}"
    dotenv.write_text(rest)
    installed.calls.clear()
    installed.check(*args, profile=profile, ok=profile == "full")
    assert (installed.calls != []) == (profile == "full")


def test_late_port_change_never_reuses(
    installed: Runtime, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def run(args: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        result = installed.run(args, **kw)
        if "-X" in args:
            calls += 1
            if calls == 2:
                installed.details["ports"] = {}
        return result

    monkeypatch.setattr(subprocess, "run", run)
    installed.check()
    assert calls == 2


def test_cluster_identity_rechecked(installed: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    def run(args: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        result = installed.run(args, **kw)
        if "-X" in args:
            installed.db["system"] = "7340000000000000002"
        return result

    monkeypatch.setattr(subprocess, "run", run)
    installed.check()
    assert len(installed.queries()) == 2


def test_missing_engine_and_user_docker_alias(
    installed: Runtime, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Test the actual path check separately from the fake endpoint.
    from brain import setup_reuse

    monkeypatch.setattr(setup_reuse, "_engine_stamp", _ORIGINAL_STAMP)
    monkeypatch.setattr(shutil, "which", lambda _: "/somewhere/docker")
    installed.check()
    assert not installed.calls


@pytest.mark.parametrize("path", [".docker", ".env"])
def test_conflicting_control_symlink(
    installed: Runtime, path: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BRAIN_IGNORE_CWD_DOTENV", raising=False)
    target = installed.home / "bin"
    (Path.home() / path).symlink_to(target)
    installed.check()
    assert not installed.calls


def test_profile_ambiguity(installed: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    # Minimal versus standard-with-FTS produce identical fields except for the marker.
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "ollama" else name)
    installed.check(profile="standard")
    assert not installed.calls


@pytest.mark.parametrize("fingerprint", ["unreadable", "invalid", "missing", "noise", "large"])
def test_engine_output_is_private(
    installed: Runtime, monkeypatch: pytest.MonkeyPatch, fingerprint: str,
) -> None:
    def run(args: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        result = installed.run(args, **kw)
        if args[2] == "inspect":
            if fingerprint == "unreadable":
                raise PermissionError(SECRET)
            if fingerprint == "noise":
                result.stderr = SECRET
            else:
                result.stdout = {
                    "invalid": SECRET,
                    "large": " " * 65537 + result.stdout,
                    "missing": json.dumps({"id": ID, "diagnostic": SECRET}),
                }[fingerprint]
        return result

    monkeypatch.setattr(subprocess, "run", run)
    installed.check()
    assert not installed.queries()


def test_profile_marker_is_only_for_new_files(installed: Runtime) -> None:
    dotenv = installed.home / ".env"
    legacy = dotenv.read_text().split("\n", 1)[1]
    dotenv.write_text(legacy)
    installed.errno = None
    assert installed.invoke().exit_code == 0
    assert dotenv.read_text() == legacy


def test_session_rejects_config_change(installed: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    def run(args: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        result = installed.run(args, **kw)
        if "-X" in args:
            monkeypatch.setenv("COMPOSE_FILE", SECRET)
        return result

    monkeypatch.setattr(subprocess, "run", run)
    before = installed.manifest()
    assert installed.invoke().exit_code == 1
    assert installed.manifest() == before
    assert len(installed.queries()) == 1


def test_probe_uses_no_database_credentials(installed: Runtime) -> None:
    installed.check(ok=True)
    assert len(installed.queries()) == 2
    sql, = {cmd[-1] for cmd in installed.queries()}
    for cmd in installed.queries():
        assert cmd[:3] == ["/usr/bin/docker", "--host=unix:///run/docker.sock", "exec"]
        assert cmd[3:8] == ["--user", "postgres", ID, "/usr/bin/env", "-i"]
        assert cmd[cmd.index("-h") + 1] == "/var/run/postgresql"
        assert "PGPASSFILE=/dev/null" in cmd
        assert not any("password" in value.lower() for value in cmd)
        assert str(installed.home) not in sql
        assert "statement_timeout=" in " ".join(cmd)
    assert "has_table_privilege" in sql and "pg_control_system()" in sql
    assert "pg_index" in sql and "public.mirror_baselines" in sql
