"""Pinned, no-follow reads and checked publication of a single ingested mirror."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml

from .derived_links.fence import replace_fence, strip_fence
from .export import _EXPORT_OWNED_FRONTMATTER_KEYS, _build_frontmatter, _DocumentForExport
from .frontmatter import dump_frontmatter, parse_frontmatter
from .mirror_journal import Baseline, MirrorError, digest, path_key

_OWNED = _EXPORT_OWNED_FRONTMATTER_KEYS | {"summary"}


def semantic(fields: dict[str, Any], body: str) -> str:
    """Fingerprint YAML values, ignoring order, generated fences and trailing whitespace."""
    clean = strip_fence(body.replace("\r\n", "\n").replace("\r", "\n")).rstrip()
    return digest(yaml.safe_dump([fields, clean], sort_keys=True, allow_unicode=True).encode())


def projection(doc: _DocumentForExport) -> str:
    return semantic(_build_frontmatter(doc), doc.content)


@dataclass(frozen=True)
class File:
    raw: bytes
    info: os.stat_result
    fields: dict[str, Any]
    body: str

    @property
    def fingerprint(self) -> str:
        return semantic(self.fields, self.body)

    def equivalent(self, doc: _DocumentForExport) -> bool:
        visible = {k: v for k, v in self.fields.items() if k in _OWNED}
        if visible.get("sensitivity") == "normal":
            visible.pop("sensitivity")
        return semantic(visible, self.body) == projection(doc)

    def baseline(self, relative: str, doc: _DocumentForExport) -> Baseline:
        return Baseline(path_key(relative), self.fingerprint, projection(doc))


def render(doc: _DocumentForExport, prior: File | None, *, fence: str | None) -> bytes:
    fields = _build_frontmatter(doc)
    body = doc.content
    if prior:
        fields.update((k, v) for k, v in prior.fields.items() if k not in _OWNED)
        if fence and not doc.draft and doc.sensitivity == "normal":
            body = replace_fence(body, fence)
    return dump_frontmatter(fields, body).encode()


def _same(left: os.stat_result, right: os.stat_result) -> bool:
    return (
        os.path.samestat(left, right)
        and left.st_mtime_ns == right.st_mtime_ns
        and left.st_ctime_ns == right.st_ctime_ns
        and left.st_size == right.st_size
    )


@contextmanager
def _parent(root: Path, relative: str, *, create: bool = False) -> Iterator[int]:
    path = Path(relative)
    if (
        path.is_absolute()
        or path.suffix.lower() != ".md"
        or path.parts[0] != "_ingested"
        or path.as_posix() != relative
        or any(p.startswith(".") for p in path.parts)
    ):
        raise MirrorError()
    if create:
        root.mkdir(exist_ok=True, parents=True)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(root.resolve(strict=True), flags)
    try:
        for part in path.parts[:-1]:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                else:
                    os.fsync(parent)
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        yield parent
    finally:
        os.close(parent)


def _read(parent: int, name: str) -> tuple[bytes, os.stat_result]:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise MirrorError()
        raw = stream.read()
        if not _same(info, os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise MirrorError()
        return raw, info


def observe(root: Path, relative: str) -> File | None:
    """An absent target is distinct from corrupt, escaped or unreadable input."""
    try:
        with _parent(root, relative) as directory:
            raw, info = _read(directory, Path(relative).name)
        text = raw.decode().replace("\r\n", "\n").replace("\r", "\n")
        fields, body = parse_frontmatter(text)
        lines = text.splitlines()
        if not fields or not lines or lines[0] != "---":
            raise MirrorError()
        node = yaml.compose("\n".join(lines[1 : lines.index("---", 1)]), Loader=yaml.SafeLoader)
        if not isinstance(node, yaml.MappingNode):
            raise MirrorError()
        keys = set()
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.value in keys or key.value == "<<":
                raise MirrorError()
            keys.add(key.value)
        return File(raw, info, fields, body)
    except FileNotFoundError:
        return None
    except yaml.YAMLError as exc:
        error = MirrorError()
        error.parse_error = type(exc).__name__
        raise error from None
    except (OSError, ValueError, RuntimeError):
        raise MirrorError() from None


def _verify(root: Path, relative: str, parent: int, original: File) -> None:
    with _parent(root, relative) as current:
        if not os.path.samestat(os.fstat(parent), os.fstat(current)):
            raise MirrorError()
    raw, info = _read(parent, Path(relative).name)
    if not _same(info, original.info) or raw != original.raw:
        raise MirrorError()
    if not info.st_mode & 0o222 or not os.access(root / relative, os.W_OK):
        raise MirrorError()


def install(root: Path, relative: str, original: File | None, payload: bytes | None) -> None:
    """Never replace on first create. Replacements retain a short compare/rename window."""
    name = Path(relative).name
    with _parent(root, relative, create=original is None) as parent:
        if payload is None:
            if original is not None:
                _verify(root, relative, parent, original)
                os.unlink(name, dir_fd=parent)
            os.fsync(parent)
            return
        temp = ".mirror-" + uuid4().hex + ".tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(temp, flags, 0o600, dir_fd=parent)
        staged = os.fstat(fd)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(payload)
                out.flush()
                if original:
                    os.fchmod(fd, original.info.st_mode & 0o777)
                os.fsync(fd)
                staged = os.fstat(fd)
            if not _same(staged, os.stat(temp, dir_fd=parent, follow_symlinks=False)):
                raise MirrorError()
            if original is None:
                with _parent(root, relative) as current:
                    if not os.path.samestat(os.fstat(parent), os.fstat(current)):
                        raise MirrorError()
                os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            else:
                _verify(root, relative, parent, original)
                os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
        finally:
            try:
                if os.path.samestat(staged, os.stat(temp, dir_fd=parent, follow_symlinks=False)):
                    os.unlink(temp, dir_fd=parent)
            except FileNotFoundError:
                pass
        os.fsync(parent)


def flush_visible(root: Path, relative: str, installed: File) -> None:
    """An interrupted prior attempt may have renamed the file before directory sync."""
    with _parent(root, relative) as directory:
        fd = os.open(
            Path(relative).name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
        try:
            if not _same(installed.info, os.fstat(fd)):
                raise MirrorError()
            os.fsync(fd)
        finally:
            os.close(fd)
        os.fsync(directory)
