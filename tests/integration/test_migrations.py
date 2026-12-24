"""Pruebas de integración del runner de migraciones SQLite."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from textwrap import dedent

import pytest

from personal_memory.adapters.persistence.sqlite.migrations import (
    CompatibilityReport,
    MigrationError,
    check_compatibility,
    discover_migrations,
    run_migrations,
)

MigrationWriter = Callable[[Path, str, str], Path]


def _table_names(database_path: Path) -> set[str]:
    with closing(sqlite3.connect(database_path)) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {str(row[0]) for row in rows}


def _query_rows(
    database_path: Path,
    sql: str,
    parameters: tuple[object, ...] = (),
) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(database_path)) as connection:
        rows = connection.execute(sql, parameters).fetchall()
    return [tuple(row) for row in rows]


def _fixed_clock() -> datetime:
    return datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def test_apply_migrations_with_trigger_and_idempotence(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(
        migrations_dir,
        "0001_create.sql",
        dedent(
            """
            CREATE TABLE notes (
                id INTEGER PRIMARY KEY,
                body TEXT NOT NULL
            );
            CREATE TABLE audit (
                note_id INTEGER NOT NULL,
                marker TEXT NOT NULL
            );
            CREATE TRIGGER notes_after_insert AFTER INSERT ON notes
            BEGIN
                INSERT INTO audit (note_id, marker)
                VALUES (NEW.id, 'synthetic;marker');
            END;
            """
        ),
    )
    write_migration(
        migrations_dir,
        "0002_seed.sql",
        "INSERT INTO notes (body) VALUES ('synthetic;body');\n",
    )

    first_run = run_migrations(database_path, migrations_dir, clock=_fixed_clock)
    second_run = run_migrations(database_path, migrations_dir, clock=_fixed_clock)

    assert first_run == (1, 2)
    assert second_run == ()
    registry = _query_rows(
        database_path,
        "SELECT version, name, length(checksum_sha256), applied_at "
        "FROM schema_migrations ORDER BY version",
    )
    assert registry == [
        (1, "create", 64, "2026-01-02T03:04:05Z"),
        (2, "seed", 64, "2026-01-02T03:04:05Z"),
    ]
    assert _query_rows(database_path, "SELECT body FROM notes") == [("synthetic;body",)]
    assert _query_rows(database_path, "SELECT marker FROM audit") == [("synthetic;marker",)]


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "   \n\t",
        "-- synthetic comment only\n",
        "/* synthetic block comment */\n",
    ],
)
def test_empty_migrations_are_rejected_before_database_is_touched(
    tmp_path: Path,
    write_migration: MigrationWriter,
    sql: str,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_empty.sql", sql)

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_empty"
    assert not database_path.exists()


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE sample (id INTEGER)",
        "SELECT 'unterminated;",
        "/* unterminated comment",
    ],
)
def test_incomplete_sql_is_rejected_before_database_is_touched(
    tmp_path: Path,
    write_migration: MigrationWriter,
    sql: str,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_incomplete.sql", sql)

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_incomplete_sql"
    assert not database_path.exists()


def test_invalid_second_file_prevents_first_from_executing(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_create.sql", "CREATE TABLE first_table (id INTEGER);")
    write_migration(migrations_dir, "0002_empty.sql", "-- synthetic comment only\n")

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_empty"
    assert not database_path.exists()


def test_syntactically_malformed_sql_rolls_back_schema_table(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_broken.sql", "CREAT TABL broken (id INTEGER);\n")

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_failed"
    assert "broken" not in str(caught.value)
    assert _table_names(database_path) == set()


def test_later_migration_failure_rolls_back_all_pending_changes(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(
        migrations_dir,
        "0001_create.sql",
        "CREATE TABLE first_table (id INTEGER PRIMARY KEY);\n",
    )
    write_migration(
        migrations_dir,
        "0002_failing.sql",
        dedent(
            """
            CREATE TABLE second_table (id INTEGER PRIMARY KEY);
            INSERT INTO missing_table (id) VALUES (1);
            """
        ),
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_failed"
    assert _table_names(database_path) == set()


def test_later_failure_preserves_previous_committed_state(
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
        "0002_second.sql",
        "CREATE TABLE second_table (id INTEGER PRIMARY KEY);\n",
    )
    write_migration(
        migrations_dir,
        "0003_failing.sql",
        dedent(
            """
            CREATE TABLE third_table (id INTEGER PRIMARY KEY);
            INSERT INTO missing_table (id) VALUES (1);
            """
        ),
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_failed"
    assert _table_names(database_path) == {"first_table", "schema_migrations"}
    assert _query_rows(
        database_path,
        "SELECT version, name FROM schema_migrations ORDER BY version",
    ) == [(1, "initial")]


def test_duplicate_versions_are_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_first.sql", "CREATE TABLE first_table (id INTEGER);\n")
    write_migration(migrations_dir, "0001_second.sql", "CREATE TABLE second_table (id INTEGER);\n")

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_duplicate_version"
    assert not database_path.exists()


@pytest.mark.parametrize(
    "filename",
    [
        "1_short.sql",
        "0000_zero.sql",
        "0001_Upper.sql",
        "0001_has-hyphen.sql",
        "0001_.sql",
    ],
)
def test_invalid_migration_filenames_are_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
    filename: str,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, filename, "CREATE TABLE sample (id INTEGER);\n")

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_filename_invalid"
    assert not database_path.exists()


def test_sequence_gap_is_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_one.sql", "CREATE TABLE one (id INTEGER);\n")
    write_migration(migrations_dir, "0003_three.sql", "CREATE TABLE three (id INTEGER);\n")

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_sequence_gap"
    assert not database_path.exists()


def test_changed_migration_name_is_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    original = write_migration(
        migrations_dir,
        "0001_create.sql",
        "CREATE TABLE sample (id INTEGER);\n",
    )
    run_migrations(database_path, migrations_dir)
    original.rename(migrations_dir / "0001_renamed.sql")

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_name_mismatch"
    assert _query_rows(database_path, "SELECT name FROM schema_migrations") == [("create",)]


def test_changed_migration_checksum_is_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    migration = write_migration(
        migrations_dir,
        "0001_create.sql",
        "CREATE TABLE sample (id INTEGER);\n",
    )
    run_migrations(database_path, migrations_dir)
    migration.write_text(
        "CREATE TABLE sample (id INTEGER, extra TEXT);\n",
        encoding="utf-8",
    )

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_checksum_mismatch"
    columns = [row[1] for row in _query_rows(database_path, "PRAGMA table_info(sample)")]
    assert columns == ["id"]


def test_missing_applied_file_is_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_one.sql", "CREATE TABLE one (id INTEGER);\n")
    second = write_migration(
        migrations_dir,
        "0002_two.sql",
        "CREATE TABLE two (id INTEGER);\n",
    )
    assert run_migrations(database_path, migrations_dir) == (1, 2)
    second.unlink()

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_file_missing"
    assert _query_rows(
        database_path,
        "SELECT version FROM schema_migrations ORDER BY version",
    ) == [(1,), (2,)]


def test_applied_version_gap_is_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    for version in (1, 2, 3):
        write_migration(
            migrations_dir,
            f"{version:04d}_table_{version}.sql",
            f"CREATE TABLE table_{version} (id INTEGER);\n",
        )
    run_migrations(database_path, migrations_dir)
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 2")
        connection.commit()

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_applied_gap"
    assert _query_rows(
        database_path,
        "SELECT version FROM schema_migrations ORDER BY version",
    ) == [(1,), (3,)]


def test_applied_version_without_file_is_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_one.sql", "CREATE TABLE one (id INTEGER);\n")
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            "CREATE TABLE schema_migrations ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "checksum_sha256 TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO schema_migrations VALUES "
            "(2, 'future', 'synthetic', '2026-01-01T00:00:00Z')"
        )
        connection.commit()

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "migration_unknown_applied"


def test_invalid_schema_migrations_table_is_rejected(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_one.sql", "CREATE TABLE one (id INTEGER);\n")
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("CREATE TABLE schema_migrations (version INTEGER, name TEXT)")
        connection.commit()

    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)

    assert caught.value.code == "schema_migrations_invalid"
    assert _table_names(database_path) == {"schema_migrations"}


def test_compatibility_missing_database_does_not_create_file(tmp_path: Path) -> None:
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    database_path = tmp_path / "missing.db"

    report = check_compatibility(database_path, migrations_dir)

    assert report == CompatibilityReport("missing")
    assert not database_path.exists()


def test_compatibility_reports_current_and_outdated_without_migrating(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_one.sql", "CREATE TABLE one (id INTEGER);\n")
    run_migrations(database_path, migrations_dir)

    current = check_compatibility(database_path, migrations_dir)
    assert current == CompatibilityReport("current", applied=(1,), pending=())

    write_migration(migrations_dir, "0002_two.sql", "CREATE TABLE two (id INTEGER);\n")
    outdated = check_compatibility(database_path, migrations_dir)

    assert outdated == CompatibilityReport("outdated", applied=(1,), pending=(2,))
    assert _table_names(database_path) == {"one", "schema_migrations"}


def test_compatibility_reports_uninitialized_existing_database(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    write_migration(migrations_dir, "0001_one.sql", "CREATE TABLE one (id INTEGER);\n")
    database_path = tmp_path / "empty.db"
    with closing(sqlite3.connect(database_path)):
        pass

    report = check_compatibility(database_path, migrations_dir)

    assert report == CompatibilityReport("uninitialized", pending=(1,))
    assert _table_names(database_path) == set()


def test_compatibility_rejects_altered_applied_migration_without_writing(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    migration = write_migration(
        migrations_dir,
        "0001_one.sql",
        "CREATE TABLE one (id INTEGER);\n",
    )
    run_migrations(database_path, migrations_dir)
    migration.write_text("CREATE TABLE one (id INTEGER, extra TEXT);\n", encoding="utf-8")

    report = check_compatibility(database_path, migrations_dir)

    assert report.status == "incompatible"
    assert _table_names(database_path) == {"one", "schema_migrations"}
    assert _query_rows(database_path, "SELECT name FROM schema_migrations") == [("one",)]
    with pytest.raises(MigrationError) as caught:
        run_migrations(database_path, migrations_dir)
    assert caught.value.code == "migration_checksum_mismatch"


def test_discover_empty_directory_returns_no_migrations(tmp_path: Path) -> None:
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()

    assert discover_migrations(migrations_dir) == ()
