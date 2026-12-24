"""Fixtures compartidas con datos sintéticos y directorios temporales."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def write_migration() -> Callable[[Path, str, str], Path]:
    """Devuelve un escritor de migraciones SQL sintéticas en un directorio temporal."""

    def _write(directory: Path, filename: str, sql: str) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / filename
        path.write_text(sql, encoding="utf-8")
        return path

    return _write
