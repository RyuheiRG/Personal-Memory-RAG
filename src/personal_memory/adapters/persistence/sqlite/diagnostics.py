"""Diagnóstico del entorno y de SQLite sin efectos en disco."""

from __future__ import annotations

import sqlite3
import stat
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from personal_memory.adapters.persistence.sqlite.migrations import (
    MigrationError,
    check_compatibility,
    default_migrations_dir,
)
from personal_memory.application.doctor import (
    DatabaseObservation,
    RuntimeObservation,
    SqliteObservation,
)


@contextmanager
def _memory_connection() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def inspect_runtime() -> RuntimeObservation:
    """Obtiene la versión de Python del proceso actual."""

    return RuntimeObservation(
        python_version=(
            sys.version_info.major,
            sys.version_info.minor,
            sys.version_info.micro,
        )
    )


def inspect_sqlite() -> SqliteObservation:
    """Comprueba motor, FTS5 y JSON1 en una base en memoria."""

    version = sqlite3.sqlite_version
    fts5_available = False
    json1_available = False
    try:
        with _memory_connection() as connection:
            try:
                connection.execute("CREATE VIRTUAL TABLE fts5_probe USING fts5(content)")
                fts5_available = True
            except sqlite3.Error:
                fts5_available = False
            try:
                row = connection.execute("SELECT json_valid(?)", ('{"a": 1}',)).fetchone()
                json1_available = row is not None and row[0] == 1
            except sqlite3.Error:
                json1_available = False
    except sqlite3.Error:
        return SqliteObservation(available=False)
    return SqliteObservation(
        available=True,
        version=version,
        fts5_available=fts5_available,
        json1_available=json1_available,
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


def inspect_database(
    database_path: Path,
    migrations_dir: Path | None = None,
) -> DatabaseObservation:
    """Inspecciona una copia temporal estable; nunca abre ni crea la original."""

    try:
        info = database_path.lstat()
    except FileNotFoundError:
        if _has_unusable_ancestor(database_path):
            return DatabaseObservation(exists=True, status="unreadable")
        return DatabaseObservation(exists=False, status="missing")
    except OSError:
        return DatabaseObservation(exists=True, status="unreadable")
    if not stat.S_ISREG(info.st_mode):
        return DatabaseObservation(exists=True, status="unreadable")

    resolved_migrations = default_migrations_dir() if migrations_dir is None else migrations_dir
    try:
        report = check_compatibility(database_path, resolved_migrations)
    except MigrationError:
        return DatabaseObservation(exists=True, status="incompatible")
    return DatabaseObservation(
        exists=True,
        status=report.status,
        applied_count=len(report.applied),
        pending_count=len(report.pending),
    )
