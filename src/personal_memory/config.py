"""Configuración tipada e inmutable sin efectos en el sistema de archivos."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

ALLOWED_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
DEFAULT_LOG_LEVEL = "INFO"


class ConfigurationError(Exception):
    """Error de configuración con código saneado y sin valores de entorno."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Settings:
    """Configuración resuelta de la aplicación."""

    data_dir: Path
    database_path: Path
    log_level: str


def _default_data_dir(environ: Mapping[str, str], platform: str, home: Path) -> Path:
    if platform == "win32":
        local_app_data = environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else home / "AppData" / "Local"
        return base / "Personal-Memory-RAG"

    xdg_data_home = environ.get("XDG_DATA_HOME", "").strip()
    if xdg_data_home and Path(xdg_data_home).is_absolute():
        return Path(xdg_data_home) / "personal-memory-rag"
    return home / ".local" / "share" / "personal-memory-rag"


def load_settings(
    environ: Mapping[str, str] | None = None,
    *,
    platform: str | None = None,
    home: Path | None = None,
) -> Settings:
    """Resuelve la configuración sin crear directorios ni archivos."""

    env = os.environ if environ is None else environ
    current_platform = sys.platform if platform is None else platform
    current_home = Path.home() if home is None else home

    raw_home = env.get("PERSONAL_MEMORY_HOME", "").strip()
    if raw_home:
        data_dir = Path(raw_home).expanduser()
    else:
        data_dir = _default_data_dir(env, current_platform, current_home)

    raw_level = env.get("PERSONAL_MEMORY_LOG_LEVEL", DEFAULT_LOG_LEVEL).strip().upper()
    if raw_level not in ALLOWED_LOG_LEVELS:
        raise ConfigurationError("invalid_log_level")

    return Settings(
        data_dir=data_dir,
        database_path=data_dir / "memory.db",
        log_level=raw_level,
    )
