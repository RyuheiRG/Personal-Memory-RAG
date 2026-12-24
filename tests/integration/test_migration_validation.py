"""Pruebas de prevalidación transaccional del SQL de migraciones."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from textwrap import dedent

import pytest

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


@pytest.mark.parametrize(
    "sql",
    [
        "BEGIN;\n",
        "begin immediate transaction;\n",
        "BEGIN DEFERRED TRANSACTION;\n",
        "BEGIN EXCLUSIVE;\n",
        "COMMIT;\n",
        "commit transaction;\n",
        "END;\n",
        "END TRANSACTION;\n",
        "ROLLBACK;\n",
        "ROLLBACK TRANSACTION;\n",
        "ROLLBACK TO SAVEPOINT synthetic_point;\n",
        "SAVEPOINT synthetic_point;\n",
        "RELEASE synthetic_point;\n",
        "RELEASE SAVEPOINT synthetic_point;\n",
        "COMMIT",
        "-- synthetic comment\n/* block */ cOmMiT /* tail */;\n",
        "; COMMIT;\n",
        "CREATE TABLE allowed (id INTEGER);\nCOMMIT;\n",
    ],
)
def test_transaction_control_statements_are_rejected_before_database_is_touched(
    tmp_path: Path,
    write_migration: MigrationWriter,
    sql: str,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    migrations_dir = tmp_path / "migrations"
    database_path = data_dir / "synthetic.db"
    write_migration(migrations_dir, "0001_forbidden.sql", sql)

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_transaction_control"
    assert list(data_dir.iterdir()) == []


@pytest.mark.parametrize(
    "sql",
    [
        dedent(
            """
            CREATE TABLE notes (
                id INTEGER PRIMARY KEY,
                body TEXT UNIQUE ON CONFLICT ROLLBACK
            );
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY);
            INSERT OR ROLLBACK INTO notes (id) VALUES (1);
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY);
            UPDATE OR ROLLBACK notes SET id = 2 WHERE id = 1;
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY);
            DELETE OR ROLLBACK FROM notes WHERE id = 1;
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY);
            INSERT /* synthetic */ OR -- synthetic
            ROLLBACK INTO notes (id) VALUES (1);
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY);
            WITH source(value) AS (SELECT 1)
            INSERT OR ROLLBACK INTO notes (id) SELECT value FROM source;
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY);
            CREATE TRIGGER notes_guard BEFORE INSERT ON notes
            BEGIN
                SELECT RAISE(ROLLBACK, 'synthetic rollback');
            END;
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY);
            CREATE TRIGGER notes_guard BEFORE INSERT ON notes
            BEGIN
                SELECT RAISE /* synthetic */ ( -- synthetic
                    ROLLBACK, 'synthetic message'
                );
            END;
            """
        ),
        "PRAGMA journal_mode = DELETE;\n",
        "PRAGMA main.journal_mode;\n",
        "PRAGMA synchronous = OFF;\n",
        'PRAGMA "writable_schema" = ON;\n',
        "PRAGMA defer_foreign_keys = ON;\n",
        "PRAGMA query_only = ON;\n",
        "PRAGMA wal_checkpoint(TRUNCATE);\n",
    ],
)
def test_other_transaction_affecting_constructs_are_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
    sql: str,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    migrations_dir = tmp_path / "migrations"
    database_path = data_dir / "synthetic.db"
    write_migration(migrations_dir, "0001_forbidden.sql", sql)

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_transaction_control"
    assert list(data_dir.iterdir()) == []


def test_forbidden_second_migration_does_not_modify_existing_database(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(
        migrations_dir,
        "0001_initial.sql",
        "CREATE TABLE first_table (id INTEGER PRIMARY KEY);\n",
    )
    assert run_migrations(database_path, migrations_dir) == (1,)
    write_migration(
        migrations_dir,
        "0002_forbidden.sql",
        dedent(
            """
            CREATE TABLE leaked (id INTEGER PRIMARY KEY);
            COMMIT;
            """
        ),
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_transaction_control"
    assert _table_names(database_path) == {"first_table", "schema_migrations"}
    assert _registry(database_path) == [(1, "initial")]


@pytest.mark.parametrize(
    "sql",
    [
        dedent(
            """
            -- COMMIT; ROLLBACK; BEGIN; SAVEPOINT x; RELEASE x;
            CREATE TABLE comments_and_strings (
                id INTEGER PRIMARY KEY,
                body TEXT DEFAULT 'COMMIT; ROLLBACK; BEGIN; END;'
            );
            INSERT INTO comments_and_strings (body)
            VALUES ('RAISE(ROLLBACK, ''synthetic''); /* not a comment */');
            """
        ),
        dedent(
            """
            CREATE TABLE keyword_identifiers (
                begin TEXT,
                end TEXT,
                rollback TEXT,
                savepoint TEXT,
                release TEXT,
                "commit" TEXT,
                "select" TEXT
            );
            INSERT INTO keyword_identifiers
                (begin, end, rollback, savepoint, release, "commit", "select")
            VALUES ('a', 'b', 'c', 'd', 'e', 'f', 'g');
            """
        ),
        dedent(
            """
            CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT);
            CREATE TABLE audit (note_id INTEGER, marker TEXT);
            CREATE TRIGGER notes_after_insert AFTER INSERT ON notes
            BEGIN
                INSERT INTO audit (note_id, marker)
                VALUES (
                    NEW.id,
                    CASE
                        WHEN NEW.body = '' THEN 'empty;COMMIT'
                        ELSE 'synthetic ROLLBACK'
                    END
                );
            END;
            CREATE TRIGGER notes_guard BEFORE DELETE ON notes
            BEGIN
                SELECT CASE
                    WHEN OLD.id = 1 THEN RAISE(ABORT, 'synthetic rollback text')
                END;
            END;
            CREATE TRIGGER notes_ignore BEFORE UPDATE ON notes
            BEGIN
                SELECT RAISE(IGNORE);
            END;
            CREATE TRIGGER notes_fail BEFORE UPDATE OF body ON notes
            WHEN NEW.body = 'fail'
            BEGIN
                SELECT RAISE(FAIL, 'synthetic; COMMIT');
            END;
            INSERT INTO notes (body) VALUES ('synthetic');
            """
        ),
        dedent(
            """
            CREATE TABLE items (
                id INTEGER PRIMARY KEY,
                code TEXT UNIQUE ON CONFLICT ABORT,
                alt TEXT UNIQUE ON CONFLICT FAIL,
                note TEXT UNIQUE ON CONFLICT IGNORE
            );
            INSERT OR ABORT INTO items (id, code, alt, note)
                VALUES (1, 'a', 'b', 'c');
            INSERT OR IGNORE INTO items (id, code, alt, note)
                VALUES (1, 'd', 'e', 'f');
            INSERT OR REPLACE INTO items (id, code, alt, note)
                VALUES (1, 'g', 'h', 'i');
            INSERT OR FAIL INTO items (id, code, alt, note)
                VALUES (2, 'j', 'k', 'l');
            CREATE TABLE upsertable (id INTEGER PRIMARY KEY, value TEXT);
            INSERT INTO upsertable (id, value) VALUES (1, 'x')
                ON CONFLICT (id) DO NOTHING;
            CREATE TABLE fallback (id INTEGER PRIMARY KEY, value TEXT);
            WITH source(value) AS (SELECT 'synthetic')
            INSERT OR REPLACE INTO fallback (id, value) SELECT 1, value FROM source;
            """
        ),
        dedent(
            """
            CREATE TABLE case_expression (value INTEGER);
            INSERT INTO case_expression (value)
            SELECT CASE WHEN 1 THEN 2 ELSE 3 END;
            """
        ),
        "SELECT 'BEGIN; COMMIT; ROLLBACK; SAVEPOINT x; RELEASE x;';\n",
        "-- comment with **BEGIN** and ; without executable SQL\n"
        "CREATE TABLE tail_comment (id INTEGER); -- COMMIT;\n",
    ],
)
def test_safe_sql_constructs_are_allowed_and_executed(
    tmp_path: Path,
    write_migration: MigrationWriter,
    sql: str,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_allowed.sql", sql)

    assert run_migrations(database_path, migrations_dir) == (1,)
    assert "schema_migrations" in _table_names(database_path)
