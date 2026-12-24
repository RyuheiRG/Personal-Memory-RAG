"""Pruebas de configuración tipada y sin efectos en disco."""

from __future__ import annotations

from pathlib import Path

import pytest

from personal_memory.config import ConfigurationError, load_settings


def test_posix_default_data_dir(tmp_path: Path) -> None:
    home = tmp_path / "synthetic-home"

    settings = load_settings({}, platform="linux", home=home)

    assert settings.data_dir == home / ".local" / "share" / "personal-memory-rag"
    assert settings.database_path == settings.data_dir / "memory.db"
    assert settings.log_level == "INFO"


def test_xdg_absolute_data_home(tmp_path: Path) -> None:
    xdg_data = tmp_path / "xdg-data"
    home = tmp_path / "synthetic-home"

    settings = load_settings(
        {"XDG_DATA_HOME": str(xdg_data)},
        platform="linux",
        home=home,
    )

    assert settings.data_dir == xdg_data / "personal-memory-rag"


def test_relative_xdg_data_home_is_ignored(tmp_path: Path) -> None:
    home = tmp_path / "synthetic-home"

    settings = load_settings(
        {"XDG_DATA_HOME": "relative-xdg"},
        platform="linux",
        home=home,
    )

    assert settings.data_dir == home / ".local" / "share" / "personal-memory-rag"


def test_windows_default_uses_localappdata(tmp_path: Path) -> None:
    local_app_data = tmp_path / "local-app-data"
    home = tmp_path / "synthetic-home"

    settings = load_settings(
        {"LOCALAPPDATA": str(local_app_data)},
        platform="win32",
        home=home,
    )

    assert settings.data_dir == local_app_data / "Personal-Memory-RAG"


def test_windows_default_without_localappdata(tmp_path: Path) -> None:
    home = tmp_path / "synthetic-home"

    settings = load_settings({}, platform="win32", home=home)

    assert settings.data_dir == home / "AppData" / "Local" / "Personal-Memory-RAG"


def test_override_and_log_level_normalization(tmp_path: Path) -> None:
    data_dir = tmp_path / "synthetic-data"

    settings = load_settings(
        {
            "PERSONAL_MEMORY_HOME": str(data_dir),
            "PERSONAL_MEMORY_LOG_LEVEL": "debug",
        },
        platform="linux",
        home=tmp_path / "unused-home",
    )

    assert settings.data_dir == data_dir
    assert settings.database_path == data_dir / "memory.db"
    assert settings.log_level == "DEBUG"


def test_empty_home_falls_back_to_default(tmp_path: Path) -> None:
    home = tmp_path / "synthetic-home"

    settings = load_settings(
        {"PERSONAL_MEMORY_HOME": "   "},
        platform="linux",
        home=home,
    )

    assert settings.data_dir == home / ".local" / "share" / "personal-memory-rag"


def test_invalid_log_level_is_sanitized(tmp_path: Path) -> None:
    sensitive_value = "synthetic-sensitive-level"

    with pytest.raises(ConfigurationError) as caught:
        load_settings(
            {"PERSONAL_MEMORY_LOG_LEVEL": sensitive_value},
            platform="linux",
            home=tmp_path,
        )

    assert caught.value.code == "invalid_log_level"
    assert sensitive_value not in str(caught.value)
    assert caught.value.__cause__ is None


def test_loading_settings_does_not_create_directories(tmp_path: Path) -> None:
    data_dir = tmp_path / "not-created"

    settings = load_settings({"PERSONAL_MEMORY_HOME": str(data_dir)})

    assert settings.data_dir == data_dir
    assert not data_dir.exists()
