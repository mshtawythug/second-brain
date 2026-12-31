"""BL-62. Recognize a complete local setup without trusting the occupied listener."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import config
from ._compose import compose_project_name, postgres_container_name
from .db import migrations_dir
from .vault.mirror_journal import _EXPECTED as _MIRROR_SCHEMA

if TYPE_CHECKING:
    from .setup import SetupProfile

_DOCKER = "/usr/bin/docker"
_SOCKET = "/run/docker.sock"
_DATA = "/var/lib/postgresql/data"


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("unverified setup")


def _engine_stamp() -> tuple[int, ...]:
    """Only the system Linux CLI and root-controlled local engine endpoint."""
    _require(sys.platform == "linux" and shutil.which("docker") == _DOCKER)
    stamp: list[int] = []
    for path in ("/usr", "/usr/bin", "/run", _DOCKER, _SOCKET):
        info = os.lstat(path)
        _require(info.st_uid == 0 and not info.st_mode & 0o002)
        if path == _SOCKET:
            _require(stat.S_ISSOCK(info.st_mode))
        else:
            _require(not info.st_mode & 0o020)
            if path == _DOCKER:
                _require(stat.S_ISREG(info.st_mode) and os.access(path, os.X_OK))
            else:
                _require(stat.S_ISDIR(info.st_mode))
        stamp.extend((info.st_dev, info.st_ino))
    return tuple(stamp)


def _directory(path: Path, *, missing_leaf: bool = False) -> os.stat_result | None:
    _require(path.is_absolute() and ".." not in path.parts and path != Path("/"))
    for part in [*reversed(path.parents), path]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            if missing_leaf and part == path:
                return None
            raise
        _require(stat.S_ISDIR(info.st_mode))
        _require(info.st_uid in {os.geteuid(), 0})
        if info.st_mode & 0o022:
            _require(part != path and info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX))
    _require(info.st_uid == os.geteuid())
    return info


def _stamp(info: os.stat_result) -> tuple[int, ...]:
    # Reading may legitimately advance atime on an otherwise unchanged file.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _file(path: Path, *, executable: bool = False) -> str:
    _directory(path.parent)
    before = path.lstat()
    _require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1)
    _require(before.st_uid == os.geteuid() and not before.st_mode & 0o022)
    _require(not executable or os.access(path, os.X_OK))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        _require(_stamp(before) == _stamp(os.fstat(f.fileno())))
        data = f.read(65537)
        _require(len(data) <= 65536 and _stamp(before) == _stamp(os.fstat(f.fileno())))
    return data.decode("utf-8")


@dataclass(frozen=True)
class _Install:
    home: Path
    vault: Path
    project: str
    image: str
    port: int
    data: str
    engine: tuple[int, ...]


def _installation(
    home: Path, override: Path | None, port: int, profile: SetupProfile, embedder: str,
) -> _Install:
    from .setup import _SHIM_NAMES, render_compose_from_template, render_env_from_template

    engine = _engine_stamp()
    _require(1 <= port <= 65535 and embedder in {"none", "arctic", "qwen3"})
    _require(embedder == "none" or shutil.which("ollama") is not None)
    _require(not any(k.startswith(("PG", "DOCKER_", "COMPOSE_")) for k in os.environ))
    _require(not any(k in os.environ for k in (
        "DATABASE_URL", "BRAIN_GRAPH_ENABLED", "BRAIN_EMBEDDER", "OLLAMA_HOST", "QWEN3_MODEL",
    )))
    _require(os.environ.get("BRAIN_HOME", str(home)) == str(home))
    _directory(home)
    project = compose_project_name()
    _require(bool(re.fullmatch("[a-z0-9][a-z0-9_-]*", project)))
    dotenv = home / ".env"
    # A saved default Docker context could target a different system. Do not
    # inspect its contents (a config file can include registry credentials).
    docker_config = Path.home() / ".docker"
    _directory(docker_config, missing_leaf=True)
    candidates = [config._project_dotenv(), docker_config / "config.json"]
    if config._cwd_dotenv_enabled():
        candidates.append(config._cwd_dotenv())
    for candidate in candidates:
        if candidate != dotenv:
            try:
                candidate.lstat()
            except FileNotFoundError:
                continue
            raise ValueError("ambiguous dotenv")
    body = _file(dotenv)
    entries = [s.removeprefix("BRAIN_VAULT_PATH=") for s in body.splitlines()
               if s.startswith("BRAIN_VAULT_PATH=")]
    _require(len(entries) == 1)
    vault = Path(entries[0])
    for p in (home, vault):
        _require(bool(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(p))))
    _require(override is None or override == vault)
    _require(os.environ.get("BRAIN_VAULT_PATH", str(vault)) == str(vault))
    _directory(vault, missing_leaf=True)  # setup does not create the vault
    resources = files("brain.templates")
    rendered = render_env_from_template(
        (resources / "env.example").read_text(encoding="utf-8"),
        pg_port=port, vault_path=vault, embedder=embedder, graph_enabled=profile.env_graph_enabled,
    )
    # Only the AGE template establishes the profile uniquely without the marker.
    _require(body == f"# brain setup profile: {profile.name}\n" + rendered
             or (profile.wants_graph and body == rendered))
    compose = render_compose_from_template(
        (resources / profile.compose_template).read_text(encoding="utf-8"),
        brain_home=home, pg_port=port, compose_project=project,
    )
    _require(_file(home / "docker-compose.yml") == compose)
    if profile.wants_graph:
        dockerfile = Path("docker/age/Dockerfile")
        _require(_file(home / dockerfile) ==
                 (resources / str(dockerfile)).read_text(encoding="utf-8"))
    for name in _SHIM_NAMES:
        _require(_file(home / ".shims" / name, executable=True) ==
                 (resources / "bin" / f"{name}.sh").read_text(encoding="utf-8"))
    for folder in ("data", "bin", "logs"):
        _directory(home / folder)
    data = (home / "data/postgres").lstat()  # owned by PostgreSQL after first startup
    _require(stat.S_ISDIR(data.st_mode) and not data.st_mode & 0o022)
    image, = re.findall(r"^    image: (\S+)$", compose, re.MULTILINE)
    return _Install(home, vault, project, image, port, f"{data.st_dev}:{data.st_ino}", engine)


def _run(*args: str) -> str:
    result = subprocess.run(
        [_DOCKER, "--host=unix://" + _SOCKET, *args],
        timeout=4, capture_output=True, stdin=subprocess.DEVNULL, text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LC_ALL": "C"}, cwd="/",
    )
    _require(result.returncode == 0 and not result.stderr and len(result.stdout) <= 65536)
    return result.stdout.strip()


# Do not request the container environment (including POSTGRES_PASSWORD).
_INSPECT = """{
"id":{{json .Id}}, "name":{{json .Name}}, "image":{{json .Config.Image}},
"digest":{{json .Image}}, "running":{{json .State.Running}},
"health":{{json .State.Health.Status}}, "started":{{json .State.StartedAt}},
"project":{{json (index .Config.Labels "com.docker.compose.project")}},
"service":{{json (index .Config.Labels "com.docker.compose.service")}},
"directory":{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},
"compose":{{json (index .Config.Labels "com.docker.compose.project.config_files")}},
"ports":{{json .NetworkSettings.Ports}}, "mounts":{{json .Mounts}}
}"""


def _inspect(app: _Install, previous: str | None = None) -> dict[str, Any]:
    identity = _run("ps", "--all", "--no-trunc", "--filter",
                    "label=com.docker.compose.project=" + app.project, "--format", "{{.ID}}")
    _require(bool(re.fullmatch("[a-f0-9]{64}", identity)))
    _require(previous is None or identity == previous)
    item: dict[str, Any] = json.loads(_run("inspect", "--type", "container",
                                         "--format", _INSPECT, identity))
    _require(item["id"] == identity and item["running"] is True and item["health"] == "healthy")
    _require(isinstance(item["started"], str) and bool(item["started"]))
    _require(item["project"] == app.project and item["service"] == "postgres")
    _require(item["directory"] == str(app.home))
    _require(item["compose"] == str(app.home / "docker-compose.yml"))
    _require(item["name"] == "/" + postgres_container_name(app.project))
    _require(item["image"] == app.image and
             bool(re.fullmatch("sha256:[a-f0-9]{64}", item["digest"])))
    _require(_run("image", "inspect", "--format", "{{.Id}}", app.image) == item["digest"])
    ports = item["ports"]
    _require(list(ports) == ["5432/tcp"])
    _require(sorted(ports["5432/tcp"], key=lambda p: p["HostIp"]) == [
        {"HostIp": host, "HostPort": str(app.port)} for host in ("0.0.0.0", "::")
    ])
    mount, = item["mounts"]
    _require(mount["Type"] == "bind" and mount["RW"] is True)
    _require(mount["Source"] == str(app.home / "data/postgres") and mount["Destination"] == _DATA)
    return item


# Fixed SQL only. Compare externally supplied values to the result in Python.
# A migration ledger by itself cannot establish the presence of application tables.
_QUERY = """
WITH required(name) AS (
    VALUES ('schema_migrations'), ('sources'), ('documents'), ('chunks'),
           ('document_embeddings'), ('graph_entities'), ('search_queries'),
           ('mirror_publications'), ('mirror_baselines')
), owned AS (
    SELECT c.oid AS relid FROM required r JOIN pg_class c ON c.relname = r.name
    WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
      AND c.relpersistence = 'p' AND c.relowner = current_user::regrole
)
SELECT json_build_object(
    'database', current_database(), 'role', current_user,
    'port', current_setting('port')::int,
    'readonly', current_setting('transaction_read_only')::boolean,
    'major', current_setting('server_version_num')::int / 10000,
    'system', (pg_control_system()).system_identifier::text,
    'directory', current_setting('data_directory'),
    'tables', (SELECT count(*) FROM owned) = (SELECT count(*) FROM required),
    'permissions', has_schema_privilege('public','USAGE')
        AND NOT EXISTS (SELECT FROM owned CROSS JOIN
            unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE']) p
            WHERE NOT has_table_privilege(relid, p)),
    'shape', obj_description('public.mirror_publications'::regclass,'pg_class')
               = 'brain mirror publications v1'
        AND obj_description('public.mirror_baselines'::regclass,'pg_class')
               = 'brain mirror baselines v1'
        AND pg_typeof((SELECT id FROM public.documents LIMIT 0)) = 'uuid'::regtype
        AND pg_typeof((SELECT sensitivity FROM public.documents LIMIT 0)) = 'text'::regtype
        AND pg_typeof((SELECT content FROM public.chunks LIMIT 0)) = 'text'::regtype
        AND pg_typeof((SELECT operation_id FROM public.mirror_publications LIMIT 0))
               = 'uuid'::regtype
        AND pg_typeof((SELECT document_id FROM public.mirror_baselines LIMIT 0))
               = 'uuid'::regtype,
    'journal', (SELECT json_agg(json_build_array(table_name, field, kind, required, pk, uq)
                                ORDER BY table_name COLLATE "C", field COLLATE "C")
        FROM (
            SELECT c.relname AS table_name, a.attname AS field, a.atttypid::regtype::text AS kind,
                   a.attnotnull AS required, coalesce(bool_or(i.indisprimary),false) AS pk,
                   count(i.indexrelid)>0 AS uq
            FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
            LEFT JOIN pg_index i ON i.indrelid=c.oid AND i.indkey[0]=a.attnum
                AND i.indnkeyatts=1 AND i.indisunique AND i.indisvalid AND i.indimmediate
                AND i.indpred IS NULL
            WHERE c.oid IN ('public.mirror_publications'::regclass,
                            'public.mirror_baselines'::regclass)
                AND a.attnum>0 AND NOT a.attisdropped AND NOT c.relrowsecurity
            GROUP BY c.relname, a.attname, a.atttypid, a.attnotnull
        ) cols),
    'extensions', (SELECT count(*) FROM pg_extension WHERE extname IN ('vector','pgcrypto'))=2,
    'age', EXISTS (SELECT FROM pg_extension WHERE extname='age')
           AND to_regnamespace('brain_graph') IS NOT NULL,
    'dimensions', ARRAY(SELECT atttypmod FROM pg_attribute
        WHERE attrelid IN ('public.chunks'::regclass,'public.document_embeddings'::regclass)
        AND attname='embedding' AND atttypid='public.vector'::regtype AND NOT attisdropped),
    'migrations', ARRAY(SELECT left(name,256) FROM public.schema_migrations LIMIT 256)
)
"""


def _prove(
    app: _Install, info: dict[str, Any], profile: SetupProfile, embedder: str,
) -> str:
    # A local bind mount must refer to the same filesystem object on both sides.
    args = ("exec", "--user", "postgres", info["id"], "/usr/bin/env", "-i",
            "PATH=/usr/lib/postgresql/16/bin:/usr/bin:/bin", "LC_ALL=C")
    _require(_run(*args, "/usr/bin/stat", "--format=%d:%i", _DATA) == app.data)
    db = json.loads(_run(
        *args, "PGPASSFILE=/dev/null",
        "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=2000 "
        "-c search_path=pg_catalog",
        "psql", "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1", "-h", "/var/run/postgresql",
        "-p", "5432", "-U", "brain", "-d", "second_brain", "-c", _QUERY,
    ))
    _require(db["database"] == "second_brain" and db["role"] == "brain")
    _require(db["port"] == 5432 and db["major"] == 16 and db["directory"] == _DATA)
    for key in ("readonly", "tables", "permissions", "shape", "extensions"):
        _require(db[key] is True)
    _require(json.dumps(db["journal"]) == json.dumps(sorted(_MIRROR_SCHEMA)))
    _require(db["age"] is profile.wants_graph)
    _require(db["dimensions"] == [4096 if embedder == "qwen3" else 1024] * 2)
    _require(bool(re.fullmatch("[1-9][0-9]{0,19}", db["system"])))
    expected = sorted(p.name for p in migrations_dir().glob("*.sql"))
    _require("033_mirror_publications.sql" in expected and sorted(db["migrations"]) == expected)
    return str(db["system"])


def configured(
    home: Path, override: Path | None, port: int, profile: SetupProfile, embedder: str,
) -> bool:
    """No remote or host-port authentication. Failure has a single public diagnostic."""
    try:
        app = _installation(home, override, port, profile, embedder)
        instance = _inspect(app)
        before = _prove(app, instance, profile, embedder)
        _require(app == _installation(home, override, port, profile, embedder))
        _require(instance == _inspect(app, instance["id"]))
        _require(before == _prove(app, instance, profile, embedder))
        _require(instance == _inspect(app, instance["id"]))
        return app == _installation(home, override, port, profile, embedder)
    except (
        OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError, RecursionError,
    ):
        return False
