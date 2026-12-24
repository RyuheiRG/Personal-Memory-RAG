"""Conexiones SQLite y unidad de trabajo concreta."""

from __future__ import annotations

import os
import sqlite3
from contextlib import suppress
from pathlib import Path
from types import TracebackType

BUSY_TIMEOUT_MS = 5000
_STAGING_SUFFIXES = ("", "-wal", "-shm", "-journal")


class JournalModeError(Exception):
    """Una base existente no está en modo WAL y no se modifica."""

    def __init__(self) -> None:
        super().__init__("journal_mode_not_wal")


def _read_only_uri(path: Path) -> str:
    return f"{path.expanduser().absolute().as_uri()}?mode=ro"


def _read_write_uri(path: Path) -> str:
    return f"{path.expanduser().absolute().as_uri()}?mode=rw"


def _remove_new_database_files(path: Path) -> None:
    for suffix in _STAGING_SUFFIXES:
        with suppress(OSError):
            Path(f"{path}{suffix}").unlink()


def _create_new_database_file(path: Path) -> bool:
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        return False
    os.close(descriptor)
    return True


def _require_wal(connection: sqlite3.Connection, *, set_mode: bool) -> None:
    pragma = "PRAGMA journal_mode = WAL" if set_mode else "PRAGMA journal_mode"
    row = connection.execute(pragma).fetchone()
    if row is None or str(row[0]).lower() != "wal":
        raise JournalModeError


def connect_writer(database_path: Path, *, create: bool = True) -> sqlite3.Connection:
    """Abre una conexión de escritura; rechaza bases existentes que no estén en WAL."""

    created = _create_new_database_file(database_path) if create else False
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(
            _read_write_uri(database_path),
            uri=True,
            timeout=BUSY_TIMEOUT_MS / 1000,
            isolation_level=None,
        )
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        _require_wal(connection, set_mode=created)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = FULL")
    except BaseException:
        if connection is not None:
            connection.close()
        if created:
            _remove_new_database_files(database_path)
        raise
    return connection


def connect_reader(database_path: Path) -> sqlite3.Connection:
    """Abre una conexión de solo lectura que nunca crea el archivo."""

    connection = sqlite3.connect(
        _read_only_uri(database_path),
        uri=True,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    try:
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        connection.execute("PRAGMA query_only = ON")
    except sqlite3.Error:
        connection.close()
        raise
    return connection


class SqliteUnitOfWork:
    """Transacción de escritura concreta con commit o rollback explícitos."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        self._connection: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        connection = connect_writer(self._database_path)
        try:
            connection.execute("BEGIN IMMEDIATE")
        except BaseException:
            connection.close()
            raise
        self._connection = connection
        return connection

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        connection = self._connection
        self._connection = None
        if connection is None:
            return
        try:
            if exc_type is None:
                try:
                    connection.execute("COMMIT")
                except BaseException:
                    with suppress(sqlite3.Error):
                        connection.execute("ROLLBACK")
                    raise
            else:
                with suppress(sqlite3.Error):
                    connection.execute("ROLLBACK")
        finally:
            connection.close()
