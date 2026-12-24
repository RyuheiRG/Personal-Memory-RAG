"""Runner de migraciones SQLite con prevalidación transaccional y publicación atómica."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import stat
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from personal_memory.adapters.persistence.sqlite.database import (
    BUSY_TIMEOUT_MS,
    JournalModeError,
    connect_writer,
)
from personal_memory.adapters.persistence.sqlite.snapshot import (
    SnapshotError,
    stable_database_snapshot,
)

_FILENAME_PATTERN = re.compile(r"^(\d{4})_([a-z0-9][a-z0-9_]*)\.sql$")
_SCHEMA_TABLE = "schema_migrations"
_CREATE_SCHEMA_TABLE = """
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
""".strip()
_FORBIDDEN_STATEMENT_STARTS = frozenset(
    {"BEGIN", "COMMIT", "END", "ROLLBACK", "SAVEPOINT", "RELEASE"}
)
_FORBIDDEN_PRAGMAS = frozenset(
    {
        "BUSY_TIMEOUT",
        "DEFER_FOREIGN_KEYS",
        "FOREIGN_KEYS",
        "IGNORE_CHECK_CONSTRAINTS",
        "JOURNAL_MODE",
        "LEGACY_ALTER_TABLE",
        "LOCKING_MODE",
        "QUERY_ONLY",
        "READ_UNCOMMITTED",
        "RECURSIVE_TRIGGERS",
        "SYNCHRONOUS",
        "TRUSTED_SCHEMA",
        "WAL_CHECKPOINT",
        "WRITABLE_SCHEMA",
    }
)
_STAGING_SUFFIXES = ("", "-wal", "-shm", "-journal")


class MigrationError(Exception):
    """Error de migración con código saneado, sin incluir SQL ni rutas."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    filename: str
    checksum_sha256: str
    statements: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AppliedMigration:
    version: int
    name: str
    checksum_sha256: str
    applied_at: str


@dataclass(frozen=True, slots=True)
class CompatibilityReport:
    status: str
    applied: tuple[int, ...] = ()
    pending: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    value: str


def default_migrations_dir() -> Path:
    """Directorio empaquetado de migraciones SQL."""

    return Path(__file__).parent


def _quoted_token_value(sql: str, start: int, closing: str) -> tuple[str, int]:
    index = start + 1
    length = len(sql)
    value: list[str] = []
    while index < length:
        char = sql[index]
        if char == closing:
            if closing != "]" and index + 1 < length and sql[index + 1] == closing:
                value.append(closing)
                index += 2
                continue
            return "".join(value), index + 1
        value.append(char)
        index += 1
    raise MigrationError("migration_incomplete_sql")


def _tokenize_sql(sql: str) -> tuple[_Token, ...]:
    tokens: list[_Token] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        following = sql[index + 1] if index + 1 < length else ""

        if char.isspace():
            index += 1
            continue
        if char == "-" and following == "-":
            index += 2
            while index < length and sql[index] not in "\r\n":
                index += 1
            continue
        if char == "/" and following == "*":
            end = sql.find("*/", index + 2)
            if end == -1:
                raise MigrationError("migration_incomplete_sql")
            index = end + 2
            continue
        if char == "'":
            _, index = _quoted_token_value(sql, index, "'")
            tokens.append(_Token("string", ""))
            continue
        if char in {'"', "`"}:
            value, index = _quoted_token_value(sql, index, char)
            tokens.append(_Token("quoted", value))
            continue
        if char == "[":
            value, index = _quoted_token_value(sql, index, "]")
            tokens.append(_Token("quoted", value))
            continue
        if char.isalpha() or char in {"_", "$"} or ord(char) >= 128:
            start = index
            index += 1
            while index < length:
                current = sql[index]
                if current.isalnum() or current in {"_", "$"} or ord(current) >= 128:
                    index += 1
                    continue
                break
            tokens.append(_Token("word", sql[start:index].upper()))
            continue
        tokens.append(_Token("symbol", char))
        index += 1
    return tuple(tokens)


def _word_at(tokens: tuple[_Token, ...], index: int) -> str | None:
    if index >= len(tokens):
        return None
    token = tokens[index]
    return token.value if token.kind == "word" else None


def _symbol_at(tokens: tuple[_Token, ...], index: int) -> str | None:
    if index >= len(tokens):
        return None
    token = tokens[index]
    return token.value if token.kind == "symbol" else None


def _pragma_name(tokens: tuple[_Token, ...]) -> str | None:
    index = 1
    if index >= len(tokens):
        return None
    if _symbol_at(tokens, index + 1) == ".":
        index += 2
    if index >= len(tokens):
        return None
    token = tokens[index]
    if token.kind in {"word", "quoted"}:
        return token.value.upper()
    return None


def _validate_statement(statement: str) -> None:
    tokens = _tokenize_sql(statement)
    if not tokens:
        return

    first = tokens[0]
    if first.kind == "word" and first.value in _FORBIDDEN_STATEMENT_STARTS:
        raise MigrationError("migration_transaction_control")
    if first.kind == "word" and first.value == "PRAGMA":
        pragma_name = _pragma_name(tokens)
        if pragma_name in _FORBIDDEN_PRAGMAS:
            raise MigrationError("migration_transaction_control")

    for index, token in enumerate(tokens):
        if token.kind != "word":
            continue
        if token.value in {"INSERT", "UPDATE", "DELETE"}:
            if _word_at(tokens, index + 1) == "OR" and _word_at(tokens, index + 2) == "ROLLBACK":
                raise MigrationError("migration_transaction_control")
        elif token.value == "ON":
            if (
                _word_at(tokens, index + 1) == "CONFLICT"
                and _word_at(tokens, index + 2) == "ROLLBACK"
            ):
                raise MigrationError("migration_transaction_control")
        elif (
            token.value == "RAISE"
            and _symbol_at(tokens, index + 1) == "("
            and _word_at(tokens, index + 2) == "ROLLBACK"
        ):
            raise MigrationError("migration_transaction_control")


def _strip_sql_comments(sql: str) -> str:
    output: list[str] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        following = sql[index + 1] if index + 1 < length else ""

        if char == "-" and following == "-":
            newline = sql.find("\n", index + 2)
            if newline == -1:
                break
            output.append("\n")
            index = newline + 1
            continue

        if char == "/" and following == "*":
            end = sql.find("*/", index + 2)
            if end == -1:
                raise MigrationError("migration_incomplete_sql")
            output.append(" ")
            index = end + 2
            continue

        if char in {"'", '"', "`", "["}:
            quote = "]" if char == "[" else char
            output.append(char)
            index += 1
            while index < length:
                current = sql[index]
                output.append(current)
                if current == quote:
                    if quote != "]" and index + 1 < length and sql[index + 1] == quote:
                        output.append(sql[index + 1])
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            continue

        output.append(char)
        index += 1
    return "".join(output)


def _has_executable_sql(sql: str) -> bool:
    without_comments = _strip_sql_comments(sql)
    significant = without_comments.replace(";", "").strip()
    return bool(significant)


def _split_statements(sql: str) -> tuple[str, ...]:
    statements: list[str] = []
    buffer: list[str] = []

    for char in sql:
        buffer.append(char)
        if char != ";":
            continue
        candidate = "".join(buffer)
        if not sqlite3.complete_statement(candidate):
            continue
        if _has_executable_sql(candidate):
            _validate_statement(candidate)
            statements.append(candidate.strip())
        buffer.clear()

    tail = "".join(buffer)
    if _has_executable_sql(tail):
        _validate_statement(tail)
        raise MigrationError("migration_incomplete_sql")
    if not statements:
        raise MigrationError("migration_empty")
    return tuple(statements)


def _read_migration(path: Path) -> Migration:
    match = _FILENAME_PATTERN.fullmatch(path.name)
    if match is None:
        raise MigrationError("migration_filename_invalid")
    version = int(match.group(1))
    name = match.group(2)
    if version <= 0:
        raise MigrationError("migration_filename_invalid")

    try:
        raw = path.read_bytes()
    except OSError:
        raise MigrationError("migration_read_error") from None

    try:
        sql = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise MigrationError("migration_encoding_invalid") from None
    if "\x00" in sql:
        raise MigrationError("migration_content_invalid")

    statements = _split_statements(sql)
    checksum = hashlib.sha256(raw).hexdigest()
    return Migration(
        version=version,
        name=name,
        filename=path.name,
        checksum_sha256=checksum,
        statements=statements,
    )


def discover_migrations(migrations_dir: Path) -> tuple[Migration, ...]:
    """Lee y valida todos los archivos SQL antes de tocar la base de datos."""

    try:
        directory_info = migrations_dir.stat()
    except OSError:
        raise MigrationError("migrations_directory_invalid") from None
    if not stat.S_ISDIR(directory_info.st_mode):
        raise MigrationError("migrations_directory_invalid")

    try:
        paths = sorted(
            entry
            for entry in migrations_dir.iterdir()
            if entry.is_file() and entry.suffix == ".sql"
        )
    except OSError:
        raise MigrationError("migrations_directory_invalid") from None

    migrations = [_read_migration(path) for path in paths]
    migrations.sort(key=lambda item: (item.version, item.filename))

    seen_versions: set[int] = set()
    for migration in migrations:
        if migration.version in seen_versions:
            raise MigrationError("migration_duplicate_version")
        seen_versions.add(migration.version)

    for expected_version, migration in enumerate(migrations, start=1):
        if migration.version != expected_version:
            raise MigrationError("migration_sequence_gap")

    return tuple(migrations)


def _read_applied(connection: sqlite3.Connection) -> list[AppliedMigration] | None:
    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (_SCHEMA_TABLE,),
    ).fetchone()
    if table is None:
        return None

    try:
        rows = connection.execute(
            "SELECT version, name, checksum_sha256, applied_at "
            "FROM schema_migrations ORDER BY version"
        ).fetchall()
    except sqlite3.Error:
        raise MigrationError("schema_migrations_invalid") from None

    applied: list[AppliedMigration] = []
    for row in rows:
        version, name, checksum, applied_at = row
        if (
            isinstance(version, bool)
            or not isinstance(version, int)
            or version <= 0
            or not isinstance(name, str)
            or not isinstance(checksum, str)
            or not isinstance(applied_at, str)
        ):
            raise MigrationError("schema_migrations_invalid")
        applied.append(
            AppliedMigration(
                version=version,
                name=name,
                checksum_sha256=checksum,
                applied_at=applied_at,
            )
        )
    return applied


def _validate_applied_state(
    migrations: tuple[Migration, ...],
    applied: list[AppliedMigration] | None,
) -> None:
    if applied is None:
        return
    if len(applied) > len(migrations):
        raise MigrationError("migration_file_missing")

    for index, record in enumerate(applied):
        expected_version = index + 1
        if record.version != expected_version:
            if record.version > len(migrations):
                raise MigrationError("migration_unknown_applied")
            raise MigrationError("migration_applied_gap")

        migration = migrations[index]
        if record.name != migration.name:
            raise MigrationError("migration_name_mismatch")
        if record.checksum_sha256 != migration.checksum_sha256:
            raise MigrationError("migration_checksum_mismatch")


def _timestamp(clock: Callable[[], datetime]) -> str:
    moment = clock()
    moment = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def _rollback(connection: sqlite3.Connection) -> None:
    with suppress(sqlite3.Error):
        connection.execute("ROLLBACK")


def _ensure_in_transaction(connection: sqlite3.Connection) -> None:
    if not connection.in_transaction:
        raise MigrationError("migration_failed")


def _execute_in_transaction(
    connection: sqlite3.Connection,
    sql: str,
    parameters: tuple[object, ...] = (),
) -> None:
    _ensure_in_transaction(connection)
    try:
        if parameters:
            connection.execute(sql, parameters)
        else:
            connection.execute(sql)
    except sqlite3.Error:
        raise MigrationError("migration_failed") from None
    _ensure_in_transaction(connection)


def _begin_immediate(connection: sqlite3.Connection) -> None:
    try:
        connection.execute("BEGIN IMMEDIATE")
    except sqlite3.Error:
        raise MigrationError("migration_failed") from None
    _ensure_in_transaction(connection)


def _commit(connection: sqlite3.Connection) -> None:
    _ensure_in_transaction(connection)
    try:
        connection.execute("COMMIT")
    except sqlite3.Error:
        raise MigrationError("migration_failed") from None
    if connection.in_transaction:
        raise MigrationError("migration_failed")


def _checkpoint_for_publish(connection: sqlite3.Connection) -> None:
    try:
        row = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    except sqlite3.Error:
        raise MigrationError("migration_failed") from None
    if row is None or not row or row[0] != 0:
        raise MigrationError("migration_failed")


def _apply_migrations_on_connection(
    connection: sqlite3.Connection,
    migrations: tuple[Migration, ...],
    current_time: Callable[[], datetime],
    *,
    checkpoint: bool,
) -> tuple[int, ...]:
    new_versions: list[int] = []
    try:
        _begin_immediate(connection)
        applied = _read_applied(connection)
        _ensure_in_transaction(connection)
        _validate_applied_state(migrations, applied)

        if applied is None:
            _execute_in_transaction(connection, _CREATE_SCHEMA_TABLE)
            applied_count = 0
        else:
            applied_count = len(applied)

        for migration in migrations[applied_count:]:
            for statement in migration.statements:
                _execute_in_transaction(connection, statement)
            _execute_in_transaction(
                connection,
                "INSERT INTO schema_migrations "
                "(version, name, checksum_sha256, applied_at) VALUES (?, ?, ?, ?)",
                (
                    migration.version,
                    migration.name,
                    migration.checksum_sha256,
                    _timestamp(current_time),
                ),
            )
            new_versions.append(migration.version)

        _commit(connection)
        if checkpoint:
            _checkpoint_for_publish(connection)
        return tuple(new_versions)
    except MigrationError:
        _rollback(connection)
        raise
    except sqlite3.Error:
        _rollback(connection)
        raise MigrationError("migration_failed") from None
    except BaseException:
        _rollback(connection)
        raise


def _apply_migrations_on_path(
    database_path: Path,
    migrations: tuple[Migration, ...],
    current_time: Callable[[], datetime],
    *,
    require_existing: bool,
    checkpoint: bool,
) -> tuple[int, ...]:
    try:
        connection = connect_writer(database_path, create=not require_existing)
    except JournalModeError:
        if require_existing:
            raise MigrationError("database_journal_mode_not_wal") from None
        raise MigrationError("database_open_failed") from None
    except (sqlite3.Error, OSError):
        raise MigrationError("database_open_failed") from None

    try:
        return _apply_migrations_on_connection(
            connection,
            migrations,
            current_time,
            checkpoint=checkpoint,
        )
    finally:
        connection.close()


def _database_exists(database_path: Path) -> bool:
    try:
        info = database_path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        raise MigrationError("database_open_failed") from None
    if not stat.S_ISREG(info.st_mode):
        raise MigrationError("database_open_failed")
    return True


def _cleanup_staging(staging_path: Path) -> None:
    for suffix in _STAGING_SUFFIXES:
        with suppress(OSError):
            Path(f"{staging_path}{suffix}").unlink()


def _ensure_staging_publishable(staging_path: Path) -> None:
    try:
        info = staging_path.lstat()
    except OSError:
        raise MigrationError("migration_failed") from None
    if not stat.S_ISREG(info.st_mode):
        raise MigrationError("migration_failed")

    for suffix in ("-wal", "-journal"):
        sidecar = Path(f"{staging_path}{suffix}")
        try:
            sidecar_info = sidecar.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            raise MigrationError("migration_failed") from None
        if sidecar_info.st_size > 0:
            raise MigrationError("migration_failed")


def _publish_staging(staging_path: Path, database_path: Path) -> None:
    try:
        os.link(staging_path, database_path)
    except FileExistsError:
        raise MigrationError("database_publish_conflict") from None
    except OSError:
        raise MigrationError("migration_failed") from None


def _run_new_database(
    database_path: Path,
    migrations: tuple[Migration, ...],
    current_time: Callable[[], datetime],
) -> tuple[int, ...]:
    staging_path = database_path.parent / (f".{database_path.name}.{secrets.token_hex(16)}.tmp")
    try:
        applied_versions = _apply_migrations_on_path(
            staging_path,
            migrations,
            current_time,
            require_existing=False,
            checkpoint=True,
        )
        _ensure_staging_publishable(staging_path)
        _publish_staging(staging_path, database_path)
        return applied_versions
    finally:
        _cleanup_staging(staging_path)


def run_migrations(
    database_path: Path,
    migrations_dir: Path,
    *,
    clock: Callable[[], datetime] | None = None,
) -> tuple[int, ...]:
    """Aplica todas las migraciones pendientes en una única transacción atómica."""

    migrations = discover_migrations(migrations_dir)
    current_time = (lambda: datetime.now(UTC)) if clock is None else clock

    if _database_exists(database_path):
        return _apply_migrations_on_path(
            database_path,
            migrations,
            current_time,
            require_existing=True,
            checkpoint=False,
        )
    return _run_new_database(database_path, migrations, current_time)


def _connect_snapshot(snapshot_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        snapshot_path,
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    try:
        connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def _check_snapshot_compatibility(
    snapshot_path: Path,
    migrations: tuple[Migration, ...],
) -> CompatibilityReport:
    try:
        connection = _connect_snapshot(snapshot_path)
    except sqlite3.Error:
        return CompatibilityReport("unreadable")

    try:
        try:
            applied = _read_applied(connection)
        except MigrationError:
            return CompatibilityReport("incompatible")
        if applied is None:
            pending = tuple(item.version for item in migrations)
            return CompatibilityReport("uninitialized", pending=pending)
        try:
            _validate_applied_state(migrations, applied)
        except MigrationError:
            return CompatibilityReport("incompatible")
        pending = tuple(item.version for item in migrations[len(applied) :])
        status = "outdated" if pending else "current"
        return CompatibilityReport(
            status=status,
            applied=tuple(item.version for item in applied),
            pending=pending,
        )
    except sqlite3.Error:
        return CompatibilityReport("unreadable")
    finally:
        connection.close()


def check_compatibility(
    database_path: Path,
    migrations_dir: Path,
) -> CompatibilityReport:
    """Comprueba compatibilidad sobre una copia temporal, sin abrir la base original."""

    migrations = discover_migrations(migrations_dir)
    try:
        with stable_database_snapshot(database_path) as snapshot_path:
            return _check_snapshot_compatibility(snapshot_path, migrations)
    except SnapshotError as error:
        if error.code == "missing":
            return CompatibilityReport("missing")
        if error.code in {"unstable", "too_large"}:
            return CompatibilityReport("schema_unverified")
        return CompatibilityReport("unreadable")
