"""Instantánea temporal estable de una base SQLite sin abrir el original."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

MAX_SNAPSHOT_FILE_BYTES = 512 * 1024 * 1024
MAX_SNAPSHOT_TOTAL_BYTES = 1024 * 1024 * 1024
SNAPSHOT_RETRIES = 3
_READ_CHUNK_BYTES = 1024 * 1024
_SIDECAR_SUFFIXES = ("", "-wal", "-journal")


class SnapshotError(Exception):
    """Error de instantánea con código saneado, sin rutas ni contenido."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class _UnstableSnapshot(Exception):
    """La fuente cambió durante la copia; se reintenta o se rechaza."""


@dataclass(frozen=True, slots=True)
class _FileSignature:
    device: int
    inode: int
    size: int
    modified_ns: int


@dataclass(frozen=True, slots=True)
class _ManifestEntry:
    signature: _FileSignature
    digest: str


def _path_with_suffix(path: Path, suffix: str) -> Path:
    return Path(f"{path}{suffix}")


def _signature(info: os.stat_result) -> _FileSignature:
    return _FileSignature(
        device=info.st_dev,
        inode=info.st_ino,
        size=info.st_size,
        modified_ns=info.st_mtime_ns,
    )


def _has_unusable_ancestor(path: Path) -> bool:
    for ancestor in path.parents:
        try:
            info = ancestor.stat()
        except FileNotFoundError:
            continue
        except OSError:
            return True
        return not stat.S_ISDIR(info.st_mode)
    return False


def _read_manifest(database_path: Path) -> dict[str, _FileSignature]:
    manifest: dict[str, _FileSignature] = {}
    total_size = 0
    for suffix in _SIDECAR_SUFFIXES:
        candidate = _path_with_suffix(database_path, suffix)
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            if suffix == "":
                if _has_unusable_ancestor(database_path):
                    raise SnapshotError("unreadable") from None
                raise SnapshotError("missing") from None
            continue
        except OSError:
            raise SnapshotError("unreadable") from None

        if not stat.S_ISREG(info.st_mode):
            raise SnapshotError("unreadable")
        if info.st_size > MAX_SNAPSHOT_FILE_BYTES:
            raise SnapshotError("too_large")
        total_size += info.st_size
        if total_size > MAX_SNAPSHOT_TOTAL_BYTES:
            raise SnapshotError("too_large")
        manifest[suffix] = _signature(info)
    return manifest


def _copy_source(
    source: Path,
    destination: Path,
    expected: _FileSignature,
) -> str:
    digest = hashlib.sha256()
    try:
        source_handle = source.open("rb")
    except FileNotFoundError:
        raise _UnstableSnapshot from None
    except OSError:
        raise SnapshotError("unreadable") from None

    descriptor: int | None = None
    try:
        with source_handle:
            try:
                if _signature(os.fstat(source_handle.fileno())) != expected:
                    raise _UnstableSnapshot
                descriptor = os.open(
                    destination,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                    0o600,
                )
                with os.fdopen(descriptor, "wb") as target_handle:
                    descriptor = None
                    while chunk := source_handle.read(_READ_CHUNK_BYTES):
                        target_handle.write(chunk)
                        digest.update(chunk)
                    target_handle.flush()
                if _signature(os.fstat(source_handle.fileno())) != expected:
                    raise _UnstableSnapshot
            except FileNotFoundError:
                raise _UnstableSnapshot from None
            except _UnstableSnapshot:
                raise
            except OSError:
                raise SnapshotError("unreadable") from None
    finally:
        if descriptor is not None:
            with suppress(OSError):
                os.close(descriptor)
    return digest.hexdigest()


def _verify_original_digest(
    source: Path,
    expected: _FileSignature,
    expected_digest: str,
) -> None:
    digest = hashlib.sha256()
    try:
        with source.open("rb") as handle:
            if _signature(os.fstat(handle.fileno())) != expected:
                raise _UnstableSnapshot
            while chunk := handle.read(_READ_CHUNK_BYTES):
                digest.update(chunk)
            if _signature(os.fstat(handle.fileno())) != expected:
                raise _UnstableSnapshot
    except FileNotFoundError:
        raise _UnstableSnapshot from None
    except OSError:
        raise SnapshotError("unreadable") from None

    if digest.hexdigest() != expected_digest:
        raise _UnstableSnapshot


def _copy_attempt(database_path: Path, attempt_dir: Path) -> dict[str, _ManifestEntry]:
    attempt_dir.mkdir(mode=0o700)
    snapshot_path = attempt_dir / "snapshot.db"
    manifest = _read_manifest(database_path)
    copied: dict[str, _ManifestEntry] = {}
    for suffix, expected in manifest.items():
        digest = _copy_source(
            _path_with_suffix(database_path, suffix),
            _path_with_suffix(snapshot_path, suffix),
            expected,
        )
        copied[suffix] = _ManifestEntry(signature=expected, digest=digest)

    try:
        if _read_manifest(database_path) != manifest:
            raise _UnstableSnapshot
    except SnapshotError as error:
        if error.code == "missing":
            raise _UnstableSnapshot from None
        raise

    for suffix, entry in copied.items():
        _verify_original_digest(
            _path_with_suffix(database_path, suffix),
            entry.signature,
            entry.digest,
        )

    try:
        if _read_manifest(database_path) != manifest:
            raise _UnstableSnapshot
    except SnapshotError as error:
        if error.code == "missing":
            raise _UnstableSnapshot from None
        raise
    return copied


@contextmanager
def stable_database_snapshot(database_path: Path) -> Iterator[Path]:
    """Copia base y auxiliares relevantes a un temporal privado y verifica estabilidad.

    No es una instantánea atómica frente a escritores arbitrarios: copia los
    archivos y comprueba firmas y hashes antes y después. Si la fuente cambia
    durante la copia se reintenta en un temporal nuevo; agotados los reintentos
    se informa como inestable (``schema_unverified`` en ``doctor``). La base
    original nunca se abre con SQLite. El directorio temporal se elimina siempre
    al salir, incluso si el consumidor o la copia fallan.
    """

    _read_manifest(database_path)
    try:
        temporary_context = tempfile.TemporaryDirectory(prefix="personal-memory-snapshot-")
    except OSError:
        raise SnapshotError("unreadable") from None
    with temporary_context as temporary:
        root = Path(temporary)
        with suppress(OSError):
            root.chmod(0o700)

        for attempt in range(SNAPSHOT_RETRIES):
            attempt_dir = root / f"attempt-{attempt}"
            try:
                _copy_attempt(database_path, attempt_dir)
            except _UnstableSnapshot:
                continue
            except OSError:
                raise SnapshotError("unreadable") from None
            yield attempt_dir / "snapshot.db"
            return
        raise SnapshotError("unstable")
