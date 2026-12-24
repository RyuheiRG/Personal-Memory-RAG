"""Pruebas puras del diagnóstico y observación del sistema de archivos."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from personal_memory.adapters.filesystem import inspect_data_directory
from personal_memory.application.doctor import (
    CheckResult,
    CheckStatus,
    DatabaseObservation,
    DataDirectoryObservation,
    DoctorObservations,
    DoctorReport,
    RuntimeObservation,
    SqliteObservation,
    evaluate_doctor,
)


def _healthy_observations() -> DoctorObservations:
    return DoctorObservations(
        runtime=RuntimeObservation((3, 13, 2)),
        sqlite=SqliteObservation(
            available=True,
            version="3.45.0",
            fts5_available=True,
            json1_available=True,
        ),
        data_directory=DataDirectoryObservation(
            exists=True,
            is_directory=True,
            writable=True,
        ),
        database=DatabaseObservation(exists=True, status="current"),
    )


def _by_label(report: DoctorReport) -> dict[str, CheckResult]:
    return {check.label: check for check in report.checks}


def test_healthy_observations_exit_zero() -> None:
    report = evaluate_doctor(_healthy_observations())
    checks = _by_label(report)

    assert report.exit_code == 0
    assert checks["python"].status is CheckStatus.OK
    assert checks["sqlite"].status is CheckStatus.OK
    assert checks["sqlite-fts5"].status is CheckStatus.OK
    assert checks["sqlite-json1"].status is CheckStatus.OK
    assert checks["data-directory"].status is CheckStatus.OK
    assert checks["database"].status is CheckStatus.OK


def test_old_python_fails() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=RuntimeObservation((3, 11, 9)),
        sqlite=observations.sqlite,
        data_directory=observations.data_directory,
        database=observations.database,
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 1
    assert _by_label(report)["python"].status is CheckStatus.FAIL


def test_missing_sqlite_capabilities_fail() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=SqliteObservation(available=True, version="3.45.0"),
        data_directory=observations.data_directory,
        database=observations.database,
    )

    report = evaluate_doctor(observations)
    checks = _by_label(report)

    assert report.exit_code == 1
    assert checks["sqlite-fts5"].status is CheckStatus.FAIL
    assert checks["sqlite-json1"].status is CheckStatus.FAIL


def test_unavailable_sqlite_fails() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=SqliteObservation(available=False),
        data_directory=observations.data_directory,
        database=observations.database,
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 1
    assert _by_label(report)["sqlite"].status is CheckStatus.FAIL


def test_missing_data_directory_warns_and_checks_writable_parent() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=DataDirectoryObservation(exists=False, parent_status="ready"),
        database=DatabaseObservation(exists=False, status="missing"),
    )

    report = evaluate_doctor(observations)
    checks = _by_label(report)

    assert report.exit_code == 0
    assert checks["data-directory"].status is CheckStatus.WARN
    assert checks["data-directory-parent"].status is CheckStatus.OK
    assert checks["database"].status is CheckStatus.WARN


@pytest.mark.parametrize(
    "parent_status",
    ["not_writable", "not_directory", "unknown", "unexpected"],
)
def test_missing_data_directory_with_invalid_parent_fails(parent_status: str) -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=DataDirectoryObservation(exists=False, parent_status=parent_status),
        database=observations.database,
    )

    report = evaluate_doctor(observations)
    checks = _by_label(report)

    assert report.exit_code == 1
    assert checks["data-directory"].status is CheckStatus.WARN
    assert checks["data-directory-parent"].status is CheckStatus.FAIL


def test_existing_path_that_is_not_directory_fails() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=DataDirectoryObservation(exists=True, is_directory=False),
        database=observations.database,
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 1
    assert _by_label(report)["data-directory"].status is CheckStatus.FAIL


def test_unwritable_existing_data_directory_fails() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=DataDirectoryObservation(
            exists=True,
            is_directory=True,
            writable=False,
        ),
        database=observations.database,
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 1
    assert _by_label(report)["data-directory"].status is CheckStatus.FAIL


def test_data_directory_error_code_is_presented_without_details() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=DataDirectoryObservation(
            exists=True,
            error_code="data_directory_unreadable",
        ),
        database=observations.database,
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 1
    assert _by_label(report)["data-directory"].detail == "data_directory_unreadable"


@pytest.mark.parametrize(
    "database_status",
    ["outdated", "incompatible", "schema_unverified", "unreadable", "unknown"],
)
def test_non_current_existing_database_fails(database_status: str) -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=observations.data_directory,
        database=DatabaseObservation(
            exists=True,
            status=database_status,
            applied_count=1,
            pending_count=1,
        ),
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 1
    assert _by_label(report)["database"].status is CheckStatus.FAIL


def test_uninitialized_database_warns_without_creating_it() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=observations.data_directory,
        database=DatabaseObservation(exists=True, status="uninitialized"),
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 0
    assert _by_label(report)["database"].status is CheckStatus.WARN


def test_unverified_schema_fails_with_sanitized_detail() -> None:
    observations = _healthy_observations()
    observations = DoctorObservations(
        runtime=observations.runtime,
        sqlite=observations.sqlite,
        data_directory=observations.data_directory,
        database=DatabaseObservation(exists=True, status="schema_unverified"),
    )

    report = evaluate_doctor(observations)

    assert report.exit_code == 1
    assert _by_label(report)["database"].detail == "schema_unverified"


def test_inspect_existing_directory_does_not_modify_it(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    before = sorted(path.name for path in tmp_path.iterdir())

    observation = inspect_data_directory(data_dir)

    assert observation.exists is True
    assert observation.is_directory is True
    assert observation.writable is True
    assert sorted(path.name for path in tmp_path.iterdir()) == before


def test_inspect_missing_directory_checks_parent_without_creating(tmp_path: Path) -> None:
    data_dir = tmp_path / "missing" / "data"
    before = sorted(path.name for path in tmp_path.iterdir())

    observation = inspect_data_directory(data_dir)

    assert observation.exists is False
    assert observation.parent_status == "ready"
    assert not data_dir.exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == before


def test_inspect_missing_directory_reports_not_writable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "missing"
    monkeypatch.setattr(
        "personal_memory.adapters.filesystem.os.access",
        lambda _path, _mode: False,
    )

    observation = inspect_data_directory(data_dir)

    assert observation.exists is False
    assert observation.parent_status == "not_writable"
    assert not data_dir.exists()


def test_inspect_parent_that_is_file_reports_not_directory(tmp_path: Path) -> None:
    parent_file = tmp_path / "plain-file"
    parent_file.write_text("synthetic", encoding="utf-8")

    observation = inspect_data_directory(parent_file / "child")

    assert observation.exists is False
    assert observation.parent_status == "not_directory"


def test_inspect_existing_file_reports_not_directory(tmp_path: Path) -> None:
    path = tmp_path / "plain-file"
    path.write_text("synthetic", encoding="utf-8")

    observation = inspect_data_directory(path)

    assert observation.exists is True
    assert observation.is_directory is False


def test_inspect_existing_directory_permission_error_reports_unreadable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    original_stat = Path.stat

    def failing_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == data_dir:
            raise PermissionError("synthetic permission failure")
        return original_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", failing_stat)

    observation = inspect_data_directory(data_dir)

    assert observation.exists is True
    assert observation.error_code == "data_directory_unreadable"
    assert list(tmp_path.iterdir()) == [data_dir]


def test_inspect_missing_directory_lstat_permission_error_reports_unreadable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "missing"

    def failing_lstat(_self: Path) -> os.stat_result:
        raise PermissionError("synthetic permission failure")

    monkeypatch.setattr(Path, "lstat", failing_lstat)

    observation = inspect_data_directory(data_dir)

    assert observation.exists is True
    assert observation.error_code == "data_directory_unreadable"
    assert not data_dir.exists()


def test_inspect_missing_directory_parent_permission_error_is_unknown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing_parent = tmp_path / "missing"
    data_dir = missing_parent / "data"
    original_stat = Path.stat

    def failing_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self == missing_parent:
            raise PermissionError("synthetic permission failure")
        return original_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", failing_stat)

    observation = inspect_data_directory(data_dir)

    assert observation.exists is False
    assert observation.parent_status == "unknown"


def test_inspect_existing_directory_reports_not_writable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(
        "personal_memory.adapters.filesystem.os.access",
        lambda _path, _mode: False,
    )

    observation = inspect_data_directory(data_dir)

    assert observation.exists is True
    assert observation.is_directory is True
    assert observation.writable is False
