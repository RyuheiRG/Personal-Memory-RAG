"""Pruebas de conexiones SQLite, solo lectura y unidad de trabajo."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from personal_memory.adapters.persistence.sqlite.database import (
    JournalModeError,
    SqliteUnitOfWork,
    connect_reader,
    connect_writer,
)
from personal_memory.adapters.persistence.sqlite.diagnostics import (
    inspect_database,
    inspect_runtime,
    inspect_sqlite,
)
from personal_memory.adapters.persistence.sqlite.migrations import run_migrations


def test_writer_connection_applies_required_pragmas(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"

    with closing(connect_writer(database_path)) as connection:
        foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]
        synchronous = connection.execute("PRAGMA synchronous").fetchone()[0]

    assert foreign_keys == 1
    assert journal_mode == "wal"
    assert busy_timeout == 5000
    assert synchronous == 2


def test_writer_rejects_existing_non_wal_database_without_modifying_it(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("PRAGMA journal_mode = DELETE")
        connection.execute("CREATE TABLE kept (id INTEGER PRIMARY KEY, body TEXT)")
        connection.execute("INSERT INTO kept (body) VALUES ('synthetic-kept')")
        connection.commit()
    before = database_path.read_bytes()

    with pytest.raises(JournalModeError):
        connect_writer(database_path)

    assert database_path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [database_path]
    with closing(sqlite3.connect(database_path)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert connection.execute("SELECT body FROM kept").fetchall() == [("synthetic-kept",)]
    assert not (tmp_path / "synthetic.db-wal").exists()
    assert not (tmp_path / "synthetic.db-shm").exists()


def test_writer_without_creation_does_not_create_missing_database(tmp_path: Path) -> None:
    database_path = tmp_path / "missing.db"

    with pytest.raises(sqlite3.OperationalError):
        connect_writer(database_path, create=False)

    assert not database_path.exists()


def test_unit_of_work_rejects_existing_non_wal_database(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("PRAGMA journal_mode = DELETE")
        connection.execute("CREATE TABLE kept (id INTEGER PRIMARY KEY)")
        connection.commit()
    before = database_path.read_bytes()

    with pytest.raises(JournalModeError), SqliteUnitOfWork(database_path):
        pass

    assert database_path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [database_path]


def test_reader_on_missing_database_does_not_create_file(tmp_path: Path) -> None:
    database_path = tmp_path / "missing.db"

    with pytest.raises(sqlite3.OperationalError):
        connect_reader(database_path)

    assert not database_path.exists()


def test_reader_is_query_only_and_rejects_writes(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    with closing(connect_writer(database_path)) as writer:
        writer.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
        writer.execute("INSERT INTO notes (body) VALUES ('synthetic')")

    with closing(connect_reader(database_path)) as reader:
        query_only = reader.execute("PRAGMA query_only").fetchone()[0]
        assert query_only == 1
        with pytest.raises(sqlite3.Error):
            reader.execute("INSERT INTO notes (body) VALUES ('synthetic-2')")


def test_unit_of_work_commits_and_rolls_back(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"

    with SqliteUnitOfWork(database_path) as connection:
        assert connection.in_transaction is True
        connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
        connection.execute("INSERT INTO notes (body) VALUES ('synthetic-one')")

    with pytest.raises(RuntimeError), SqliteUnitOfWork(database_path) as connection:
        connection.execute("INSERT INTO notes (body) VALUES ('synthetic-two')")
        raise RuntimeError("synthetic failure")

    with closing(connect_reader(database_path)) as reader:
        rows = reader.execute("SELECT body FROM notes ORDER BY id").fetchall()

    assert [row[0] for row in rows] == ["synthetic-one"]


def test_runtime_observation_is_compatible() -> None:
    observation = inspect_runtime()

    assert observation.python_version >= (3, 12, 0)


def test_sqlite_observation_reports_required_capabilities() -> None:
    observation = inspect_sqlite()

    assert observation.available is True
    assert observation.version
    assert observation.fts5_available is True
    assert observation.json1_available is True


def test_inspect_database_missing_does_not_create_file(tmp_path: Path) -> None:
    database_path = tmp_path / "missing.db"

    observation = inspect_database(database_path, tmp_path / "migrations")

    assert observation.exists is False
    assert observation.status == "missing"
    assert not database_path.exists()


def test_inspect_uninitialized_database_does_not_modify_it(tmp_path: Path) -> None:
    database_path = tmp_path / "empty.db"
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    with closing(sqlite3.connect(database_path)):
        pass

    observation = inspect_database(database_path, migrations_dir)

    assert observation.exists is True
    assert observation.status == "uninitialized"
    with closing(sqlite3.connect(database_path)) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    assert tables == []


def test_inspect_corrupt_database_reports_unreadable(tmp_path: Path) -> None:
    database_path = tmp_path / "corrupt.db"
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    original = b"synthetic-corrupt-not-sqlite"
    database_path.write_bytes(original)

    observation = inspect_database(database_path, migrations_dir)

    assert observation.exists is True
    assert observation.status == "unreadable"
    assert database_path.read_bytes() == original


def test_inspect_initialized_empty_schema_is_current(tmp_path: Path) -> None:
    database_path = tmp_path / "state.db"
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    assert run_migrations(database_path, migrations_dir) == ()

    observation = inspect_database(database_path, migrations_dir)

    assert observation.exists is True
    assert observation.status == "current"
    assert observation.applied_count == 0
    assert observation.pending_count == 0
