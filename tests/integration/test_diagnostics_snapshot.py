"""Pruebas de la copia temporal estable y del diagnóstico de solo lectura."""

from __future__ import annotations

import os
import sqlite3
import stat
import tempfile
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Literal

import pytest

from personal_memory.adapters.persistence.sqlite import snapshot as snapshot_module
from personal_memory.adapters.persistence.sqlite.diagnostics import inspect_database
from personal_memory.adapters.persistence.sqlite.migrations import (
    CompatibilityReport,
    check_compatibility,
    run_migrations,
)
from personal_memory.adapters.persistence.sqlite.snapshot import (
    SNAPSHOT_RETRIES,
    SnapshotError,
    stable_database_snapshot,
)

MigrationWriter = Callable[[Path, str, str], Path]


def _snapshot_temp_dirs() -> set[str]:
    root = Path(tempfile.gettempdir())
    return {path.name for path in root.glob("personal-memory-snapshot-*")}


def _write_wal_database(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> tuple[Path, Path, sqlite3.Connection]:
    migrations_dir = tmp_path / "migrations"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database_path = data_dir / "synthetic.db"
    write_migration(
        migrations_dir,
        "0001_initial.sql",
        "CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT);\n",
    )
    assert run_migrations(database_path, migrations_dir) == (1,)
    writer = sqlite3.connect(database_path, isolation_level=None)
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    writer.execute("INSERT INTO notes (body) VALUES ('synthetic-wal')")
    assert Path(f"{database_path}-wal").exists()
    return database_path, migrations_dir, writer


def test_wal_directory_is_unchanged_and_original_is_not_opened_by_sqlite(
    tmp_path: Path,
    write_migration: MigrationWriter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path, migrations_dir, writer = _write_wal_database(tmp_path, write_migration)
    try:
        before = {
            path.name: (path.stat().st_mtime_ns, path.read_bytes())
            for path in database_path.parent.iterdir()
        }
        connected: list[object] = []
        original_connect = sqlite3.connect

        def traced_connect(
            database: str | bytes | os.PathLike[str] | os.PathLike[bytes],
            timeout: float = 5.0,
            *,
            isolation_level: Literal["DEFERRED", "EXCLUSIVE", "IMMEDIATE"] | None = None,
        ) -> sqlite3.Connection:
            connected.append(database)
            return original_connect(database, timeout=timeout, isolation_level=isolation_level)

        monkeypatch.setattr(sqlite3, "connect", traced_connect)
        temporary_before = _snapshot_temp_dirs()

        observation = inspect_database(database_path, migrations_dir)

        assert observation.exists is True
        assert observation.status == "current"
        assert observation.applied_count == 1
        assert observation.pending_count == 0
        assert connected
        assert all(Path(str(target)).resolve() != database_path.resolve() for target in connected)
        assert _snapshot_temp_dirs() == temporary_before
        after = {
            path.name: (path.stat().st_mtime_ns, path.read_bytes())
            for path in database_path.parent.iterdir()
        }
        assert after == before
    finally:
        writer.close()


def test_unstable_source_exhausts_retries_and_reports_schema_unverified(
    tmp_path: Path,
    write_migration: MigrationWriter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path, migrations_dir, writer = _write_wal_database(tmp_path, write_migration)
    try:
        calls = 0

        def always_unstable(database: Path, attempt_dir: Path) -> None:
            nonlocal calls
            calls += 1
            assert database == database_path
            assert attempt_dir.name == f"attempt-{calls - 1}"
            raise snapshot_module._UnstableSnapshot

        monkeypatch.setattr(snapshot_module, "_copy_attempt", always_unstable)
        temporary_before = _snapshot_temp_dirs()

        observation = inspect_database(database_path, migrations_dir)

        assert observation.exists is True
        assert observation.status == "schema_unverified"
        assert calls == SNAPSHOT_RETRIES
        assert _snapshot_temp_dirs() == temporary_before
        assert all(path.name.startswith("synthetic") for path in database_path.parent.iterdir())
    finally:
        writer.close()


def test_snapshot_retries_once_then_yields_stable_copy(
    tmp_path: Path,
    write_migration: MigrationWriter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path, _migrations_dir, writer = _write_wal_database(tmp_path, write_migration)
    try:
        original_copy_attempt = snapshot_module._copy_attempt
        calls = 0

        def unstable_once(database: Path, attempt_dir: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise snapshot_module._UnstableSnapshot
            original_copy_attempt(database, attempt_dir)

        monkeypatch.setattr(snapshot_module, "_copy_attempt", unstable_once)
        temporary_before = _snapshot_temp_dirs()

        with stable_database_snapshot(database_path) as snapshot_path:
            assert snapshot_path.exists()
            with closing(sqlite3.connect(snapshot_path)) as connection:
                rows = connection.execute("SELECT body FROM notes").fetchall()
            assert rows == [("synthetic-wal",)]

        assert calls == 2
        assert not snapshot_path.exists()
        assert _snapshot_temp_dirs() == temporary_before
    finally:
        writer.close()


def test_snapshot_cleans_temporary_directory_when_consumer_fails(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    database_path.write_bytes(b"synthetic-database-bytes")
    temporary_before = _snapshot_temp_dirs()

    with (
        pytest.raises(RuntimeError, match="synthetic failure"),
        stable_database_snapshot(database_path) as snapshot_path,
    ):
        assert snapshot_path.exists()
        raise RuntimeError("synthetic failure")

    assert not snapshot_path.parent.exists()
    assert not snapshot_path.parent.parent.exists()
    assert _snapshot_temp_dirs() == temporary_before


def test_snapshot_enforces_per_file_size_limit(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    database_path.write_bytes(b"synthetic-large-enough")
    temporary_before = _snapshot_temp_dirs()

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(snapshot_module, "MAX_SNAPSHOT_FILE_BYTES", 4)
        with pytest.raises(SnapshotError) as caught, stable_database_snapshot(database_path):
            pass

    assert caught.value.code == "too_large"
    assert database_path.read_bytes() == b"synthetic-large-enough"
    assert _snapshot_temp_dirs() == temporary_before


def test_snapshot_enforces_total_size_limit(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    database_path.write_bytes(b"12345")
    Path(f"{database_path}-wal").write_bytes(b"67890")
    temporary_before = _snapshot_temp_dirs()

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(snapshot_module, "MAX_SNAPSHOT_FILE_BYTES", 100)
        monkeypatch.setattr(snapshot_module, "MAX_SNAPSHOT_TOTAL_BYTES", 9)
        with pytest.raises(SnapshotError) as caught, stable_database_snapshot(database_path):
            pass

    assert caught.value.code == "too_large"
    assert database_path.read_bytes() == b"12345"
    assert Path(f"{database_path}-wal").read_bytes() == b"67890"
    assert _snapshot_temp_dirs() == temporary_before


def test_snapshot_rejects_non_regular_database(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    database_path.mkdir()

    with pytest.raises(SnapshotError) as caught, stable_database_snapshot(database_path):
        pass

    assert caught.value.code == "unreadable"


@pytest.mark.skipif(os.name != "posix", reason="modos POSIX no aplicables en esta plataforma")
def test_snapshot_uses_restrictive_permissions(tmp_path: Path) -> None:
    database_path = tmp_path / "synthetic.db"
    database_path.write_bytes(b"synthetic-database-bytes")

    with stable_database_snapshot(database_path) as snapshot_path:
        assert stat.S_IMODE(snapshot_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(snapshot_path.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(snapshot_path.parent.parent.stat().st_mode) == 0o700


def test_invalid_schema_migrations_is_an_incompatibility(
    tmp_path: Path,
    write_migration: MigrationWriter,
) -> None:
    migrations_dir = tmp_path / "migrations"
    database_path = tmp_path / "synthetic.db"
    write_migration(migrations_dir, "0001_initial.sql", "CREATE TABLE notes (id INTEGER);\n")
    with closing(sqlite3.connect(database_path)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("CREATE TABLE schema_migrations (version INTEGER, name TEXT)")
        connection.commit()
    temporary_before = _snapshot_temp_dirs()

    report = check_compatibility(database_path, migrations_dir)
    observation = inspect_database(database_path, migrations_dir)

    assert report == CompatibilityReport("incompatible")
    assert observation.status == "incompatible"
    assert observation.exists is True
    assert _snapshot_temp_dirs() == temporary_before
