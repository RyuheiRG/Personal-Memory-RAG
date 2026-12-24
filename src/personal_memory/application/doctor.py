"""Evaluación pura del diagnóstico `doctor`, sin acceso a sistema o red."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

MIN_PYTHON_VERSION = (3, 12, 0)


class CheckStatus(StrEnum):
    """Estados presentables de una comprobación."""

    OK = "OK"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True, slots=True)
class RuntimeObservation:
    python_version: tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class SqliteObservation:
    available: bool
    version: str = ""
    fts5_available: bool = False
    json1_available: bool = False


@dataclass(frozen=True, slots=True)
class DataDirectoryObservation:
    exists: bool
    is_directory: bool = False
    writable: bool = False
    parent_status: str = "not_checked"
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class DatabaseObservation:
    exists: bool
    status: str
    applied_count: int = 0
    pending_count: int = 0


@dataclass(frozen=True, slots=True)
class DoctorObservations:
    runtime: RuntimeObservation
    sqlite: SqliteObservation
    data_directory: DataDirectoryObservation
    database: DatabaseObservation


@dataclass(frozen=True, slots=True)
class CheckResult:
    label: str
    status: CheckStatus
    detail: str


@dataclass(frozen=True, slots=True)
class DoctorReport:
    checks: tuple[CheckResult, ...]

    @property
    def exit_code(self) -> int:
        return 1 if any(check.status is CheckStatus.FAIL for check in self.checks) else 0


def _evaluate_runtime(observation: RuntimeObservation) -> list[CheckResult]:
    version_text = ".".join(str(part) for part in observation.python_version)
    if observation.python_version >= MIN_PYTHON_VERSION:
        return [CheckResult("python", CheckStatus.OK, f"supported={version_text}")]
    return [CheckResult("python", CheckStatus.FAIL, f"unsupported={version_text}")]


def _evaluate_sqlite(observation: SqliteObservation) -> list[CheckResult]:
    if not observation.available:
        return [
            CheckResult("sqlite", CheckStatus.FAIL, "unavailable"),
            CheckResult("sqlite-fts5", CheckStatus.FAIL, "unavailable"),
            CheckResult("sqlite-json1", CheckStatus.FAIL, "unavailable"),
        ]

    engine = CheckResult(
        "sqlite",
        CheckStatus.OK,
        f"version={observation.version}" if observation.version else "available",
    )
    fts5 = CheckResult(
        "sqlite-fts5",
        CheckStatus.OK if observation.fts5_available else CheckStatus.FAIL,
        "available" if observation.fts5_available else "unavailable",
    )
    json1 = CheckResult(
        "sqlite-json1",
        CheckStatus.OK if observation.json1_available else CheckStatus.FAIL,
        "available" if observation.json1_available else "unavailable",
    )
    return [engine, fts5, json1]


def _evaluate_data_directory(observation: DataDirectoryObservation) -> list[CheckResult]:
    if observation.error_code is not None:
        return [CheckResult("data-directory", CheckStatus.FAIL, observation.error_code)]

    if observation.exists:
        if not observation.is_directory:
            return [CheckResult("data-directory", CheckStatus.FAIL, "not_a_directory")]
        if not observation.writable:
            return [CheckResult("data-directory", CheckStatus.FAIL, "not_writable")]
        return [CheckResult("data-directory", CheckStatus.OK, "writable")]

    checks = [CheckResult("data-directory", CheckStatus.WARN, "not_initialized")]
    parent_details = {
        "ready": (CheckStatus.OK, "parent_allows_creation"),
        "not_writable": (CheckStatus.FAIL, "parent_not_writable"),
        "not_directory": (CheckStatus.FAIL, "parent_not_a_directory"),
        "unknown": (CheckStatus.FAIL, "parent_not_determinable"),
    }
    parent_status, detail = parent_details.get(
        observation.parent_status,
        (CheckStatus.FAIL, "parent_not_determinable"),
    )
    checks.append(CheckResult("data-directory-parent", parent_status, detail))
    return checks


def _evaluate_database(observation: DatabaseObservation) -> list[CheckResult]:
    if not observation.exists or observation.status in {"missing", "uninitialized"}:
        return [CheckResult("database", CheckStatus.WARN, "not_initialized")]
    if observation.status == "current":
        return [CheckResult("database", CheckStatus.OK, "schema_current")]
    if observation.status == "outdated":
        detail = f"applied={observation.applied_count} pending={observation.pending_count}"
        return [CheckResult("database", CheckStatus.FAIL, f"schema_outdated:{detail}")]
    if observation.status == "incompatible":
        return [CheckResult("database", CheckStatus.FAIL, "schema_incompatible")]
    if observation.status == "schema_unverified":
        return [CheckResult("database", CheckStatus.FAIL, "schema_unverified")]
    if observation.status == "unreadable":
        return [CheckResult("database", CheckStatus.FAIL, "database_unreadable")]
    return [CheckResult("database", CheckStatus.FAIL, "unknown_database_state")]


def evaluate_doctor(observations: DoctorObservations) -> DoctorReport:
    """Evalúa observaciones ya obtenidas y devuelve un informe saneado."""

    checks = [
        *_evaluate_runtime(observations.runtime),
        *_evaluate_sqlite(observations.sqlite),
        *_evaluate_data_directory(observations.data_directory),
        *_evaluate_database(observations.database),
    ]
    return DoctorReport(checks=tuple(checks))
