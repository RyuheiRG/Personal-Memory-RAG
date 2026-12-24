"""Pruebas de atomicidad, staging, modo WAL y concurrencia del runner."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest

from personal_memory.adapters.persistence.sqlite import database as database_module
from personal_memory.adapters.persistence.sqlite.database import connect_writer
from personal_memory.adapters.persistence.sqlite.migrations import (
    MigrationError,
    run_migrations,
)

MigrationWriter = Callable[[Path, str, str], Path]


def _table_names(database_path: Path) -> set[str]:
    with closing(sqlite3.connect(database_path)) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {str(row[0]) for row in rows}


def _registry(database_path: Path) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(database_path)) as connection:
        rows = connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version"
        ).fetchall()
    return [tuple(row) for row in rows]


def test_existing_non_wal_database_is_rejected_without_changes(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "synthetic.db"
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("PRAGMA journal_mode = DELETE")
        connection.execute("CREATE TABLE kept (id INTEGER PRIMARY KEY, body TEXT)")
        connection.execute("INSERT INTO kept (body) VALUES ('synthetic-kept')")
        connection.commit()
    before_bytes = database_path.read_bytes()
    migrations_dir = tmp_path / "migrations"
    write_migration(
        migrations_dir,
        "0001_create.sql",
        "CREATE TABLE new_table (id INTEGER PRIMARY KEY);\n",
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "database_journal_mode_not_wal"
    assert list(data_dir.iterdir()) == [database_path]
    assert database_path.read_bytes() == before_bytes
    with closing(sqlite3.connect(database_path)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert connection.execute("SELECT body FROM kept").fetchall() == [("synthetic-kept",)]
    assert "new_table" not in _table_names(database_path)


def test_new_database_failure_cleans_staging_and_leaves_no_destination(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "synthetic.db"
    migrations_dir = tmp_path / "migrations"
    write_migration(
        migrations_dir,
        "0001_failing.sql",
        """
        CREATE TABLE partial_table (id INTEGER PRIMARY KEY);
        INSERT INTO missing_table (id) VALUES (1);
        """,
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_failed"
    assert not database_path.exists()
    assert list(data_dir.iterdir()) == []


def test_new_database_success_publishes_single_wal_file(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "synthetic.db"
    migrations_dir = tmp_path / "migrations"
    write_migration(
        migrations_dir,
        "0001_create.sql",
        "CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT);\n"
        "INSERT INTO notes (body) VALUES ('synthetic');\n",
    )

    assert run_migrations(database_path, migrations_dir) == (1,)

    assert list(data_dir.iterdir()) == [database_path]
    with closing(sqlite3.connect(database_path)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("SELECT body FROM notes").fetchall() == [("synthetic",)]
    assert _registry(database_path) == [(1, "create")]


def test_publish_conflict_does_not_overwrite_concurrent_destination(
    tmp_path: Path,
    write_migration: MigrationWriter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "synthetic.db"
    migrations_dir = tmp_path / "migrations"
    write_migration(
        migrations_dir,
        "0001_create.sql",
        "CREATE TABLE notes (id INTEGER PRIMARY KEY);\n",
    )

    def conflicting_link(source: object, destination: object) -> None:
        assert isinstance(destination, Path)
        destination.write_bytes(b"synthetic-concurrent-destination")
        raise FileExistsError

    monkeypatch.setattr(
        "personal_memory.adapters.persistence.sqlite.migrations.runner.os.link",
        conflicting_link,
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "database_publish_conflict"
    assert database_path.read_bytes() == b"synthetic-concurrent-destination"
    assert list(data_dir.iterdir()) == [database_path]


def test_existing_wal_failure_preserves_committed_wal_data_and_mode(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(
        migrations_dir,
        "0001_initial.sql",
        "CREATE TABLE first_table (id INTEGER PRIMARY KEY, body TEXT);\n",
    )
    assert run_migrations(database_path, migrations_dir) == (1,)

    writer = sqlite3.connect(database_path, isolation_level=None)
    try:
        assert writer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("INSERT INTO first_table (body) VALUES ('synthetic-wal')")
        wal_path = Path(f"{database_path}-wal")
        assert wal_path.exists()

        write_migration(
            migrations_dir,
            "0002_failing.sql",
            """
            CREATE TABLE partial_table (id INTEGER PRIMARY KEY);
            INSERT INTO missing_table (id) VALUES (1);
            """,
        )
        with pytest.raises(MigrationError) as caught:
            run_migrations(database_path, migrations_dir)

        assert caught.value.code == "migration_failed"
        assert wal_path.exists()
        assert writer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert writer.execute("SELECT body FROM first_table").fetchall() == [("synthetic-wal",)]
        assert writer.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version"
        ).fetchall() == [(1, "initial")]
        assert (
            writer.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'partial_table'"
            ).fetchone()
            is None
        )
    finally:
        writer.close()


def test_begin_immediate_precedes_schema_queries(
    tmp_path: Path,
    write_migration: MigrationWriter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(
        migrations_dir,
        "0001_create.sql",
        "CREATE TABLE notes (id INTEGER PRIMARY KEY);\n",
    )
    traced_statements: list[str] = []

    def traced_connect_writer(path: Path, *, create: bool = True) -> sqlite3.Connection:
        connection = connect_writer(path, create=create)
        connection.set_trace_callback(traced_statements.append)
        return connection

    monkeypatch.setattr(
        "personal_memory.adapters.persistence.sqlite.migrations.runner.connect_writer",
        traced_connect_writer,
    )

    assert run_migrations(database_path, migrations_dir) == (1,)

    normalized = [statement.strip().upper() for statement in traced_statements]
    begin_index = normalized.index("BEGIN IMMEDIATE")
    schema_indices = [
        index
        for index, statement in enumerate(normalized)
        if "SQLITE_MASTER" in statement or "SCHEMA_MIGRATIONS" in statement
    ]
    assert schema_indices
    assert begin_index < min(schema_indices)


def test_concurrent_writer_blocks_migration_without_partial_state(
    tmp_path: Path,
    write_migration: MigrationWriter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(
        migrations_dir,
        "0001_initial.sql",
        "CREATE TABLE first_table (id INTEGER PRIMARY KEY);\n",
    )
    assert run_migrations(database_path, migrations_dir) == (1,)
    monkeypatch.setattr(database_module, "BUSY_TIMEOUT_MS", 150)

    write_migration(
        migrations_dir,
        "0002_second.sql",
        "CREATE TABLE second_table (id INTEGER PRIMARY KEY);\n",
    )
    blocker = connect_writer(database_path)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        blocker.execute("CREATE TABLE held_uncommitted (id INTEGER PRIMARY KEY)")
        with pytest.raises(MigrationError) as caught:
            run_migrations(database_path, migrations_dir)
        assert caught.value.code == "migration_failed"
        blocker.execute("ROLLBACK")
    finally:
        blocker.close()

    assert _table_names(database_path) == {"first_table", "schema_migrations"}
    assert _registry(database_path) == [(1, "initial")]
    assert run_migrations(database_path, migrations_dir) == (2,)
    assert _table_names(database_path) == {
        "first_table",
        "schema_migrations",
        "second_table",
    }


class _LeakyConnection:
    """Envuelve una conexión y simula una sentencia que termina la transacción."""

    def __init__(self, connection: sqlite3.Connection, trigger_sql: str) -> None:
        self._connection = connection
        self._trigger_sql = trigger_sql
        self._leaked = False

    @property
    def in_transaction(self) -> bool:
        return self._connection.in_transaction

    def execute(
        self,
        sql: str,
        parameters: tuple[object, ...] = (),
    ) -> sqlite3.Cursor | None:
        if sql == self._trigger_sql and not self._leaked:
            self._leaked = True
            self._connection.execute("COMMIT")
            return None
        if parameters:
            return self._connection.execute(sql, parameters)
        return self._connection.execute(sql)

    def close(self) -> None:
        self._connection.close()


def test_in_transaction_defense_stops_unexpected_transaction_end(
    tmp_path: Path,
    write_migration: MigrationWriter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "synthetic.db"
    migrations_dir = tmp_path / "migrations"
    trigger_sql = "CREATE TABLE second_table (id INTEGER PRIMARY KEY);"
    write_migration(
        migrations_dir,
        "0001_two_tables.sql",
        f"CREATE TABLE first_table (id INTEGER PRIMARY KEY);\n{trigger_sql}\n",
    )

    def leaky_connect_writer(path: Path, *, create: bool = True) -> sqlite3.Connection:
        connection = connect_writer(path, create=create)
        return cast(sqlite3.Connection, _LeakyConnection(connection, trigger_sql))

    monkeypatch.setattr(
        "personal_memory.adapters.persistence.sqlite.migrations.runner.connect_writer",
        leaky_connect_writer,
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_failed"
    assert not database_path.exists()
    assert list(data_dir.iterdir()) == []
