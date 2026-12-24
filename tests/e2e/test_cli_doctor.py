"""Pruebas end-to-end de la CLI con directorios temporales y datos sintéticos."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from personal_memory.interfaces.cli.main import app

runner = CliRunner()


def test_help_is_available() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "personal-memory" in result.output


def test_doctor_missing_home_warns_without_creating_or_leaking_path(
    tmp_path: Path,
) -> None:
    home = tmp_path / "synthetic-home"
    environment = {
        "PERSONAL_MEMORY_HOME": str(home),
        "PERSONAL_MEMORY_LOG_LEVEL": "INFO",
    }

    result = runner.invoke(app, ["doctor"], env=environment)

    assert result.exit_code == 0
    assert "WARN data-directory: not_initialized" in result.output
    assert "OK   data-directory-parent: parent_allows_creation" in result.output
    assert "WARN database: not_initialized" in result.output
    assert str(home) not in result.output
    assert not home.exists()


def test_doctor_reports_failure_when_home_is_a_file(tmp_path: Path) -> None:
    home = tmp_path / "synthetic-home"
    home.write_text("synthetic", encoding="utf-8")
    environment = {
        "PERSONAL_MEMORY_HOME": str(home),
        "PERSONAL_MEMORY_LOG_LEVEL": "INFO",
    }

    result = runner.invoke(app, ["doctor"], env=environment)

    assert result.exit_code == 1
    assert "FAIL data-directory: not_a_directory" in result.output
    assert str(home) not in result.output
    assert home.is_file()
    assert list(tmp_path.iterdir()) == [home]


def test_doctor_invalid_log_level_is_sanitized(tmp_path: Path) -> None:
    home = tmp_path / "synthetic-home"
    sensitive_level = "synthetic-sensitive-level"
    environment = {
        "PERSONAL_MEMORY_HOME": str(home),
        "PERSONAL_MEMORY_LOG_LEVEL": sensitive_level,
    }

    result = runner.invoke(app, ["doctor"], env=environment)

    assert result.exit_code == 1
    assert "FAIL configuration: invalid_log_level" in result.output
    assert sensitive_level not in result.output
    assert str(home) not in result.output
    assert not home.exists()
