"""API pública del runner de migraciones SQLite.

La implementación vive en ``runner.py`` para separarla de la API del paquete y
evitar la colisión con un módulo hermano ``migrations.py``.
"""

from __future__ import annotations

from personal_memory.adapters.persistence.sqlite.migrations.runner import (
    AppliedMigration,
    CompatibilityReport,
    Migration,
    MigrationError,
    check_compatibility,
    default_migrations_dir,
    discover_migrations,
    run_migrations,
)

__all__ = [
    "AppliedMigration",
    "CompatibilityReport",
    "Migration",
    "MigrationError",
    "check_compatibility",
    "default_migrations_dir",
    "discover_migrations",
    "run_migrations",
]
