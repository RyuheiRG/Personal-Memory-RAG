"""Punto de composición de dependencias para los comandos disponibles."""

from __future__ import annotations

from pathlib import Path

from personal_memory.adapters.filesystem import inspect_data_directory
from personal_memory.adapters.persistence.sqlite.diagnostics import (
    inspect_database,
    inspect_runtime,
    inspect_sqlite,
)
from personal_memory.adapters.persistence.sqlite.migrations import default_migrations_dir
from personal_memory.application.doctor import (
    DoctorObservations,
    DoctorReport,
    evaluate_doctor,
)
from personal_memory.config import Settings
from personal_memory.logging_setup import configure_logging


def build_doctor_report(
    settings: Settings,
    *,
    migrations_dir: Path | None = None,
) -> DoctorReport:
    """Compone observaciones de adaptadores y evalúa el diagnóstico puro."""

    resolved_migrations = default_migrations_dir() if migrations_dir is None else migrations_dir
    observations = DoctorObservations(
        runtime=inspect_runtime(),
        sqlite=inspect_sqlite(),
        data_directory=inspect_data_directory(settings.data_dir),
        database=inspect_database(settings.database_path, resolved_migrations),
    )
    return evaluate_doctor(observations)


def run_doctor(
    settings: Settings,
    *,
    migrations_dir: Path | None = None,
) -> DoctorReport:
    """Configura el logging seguro y ejecuta el diagnóstico de solo lectura."""

    configure_logging(settings.log_level)
    return build_doctor_report(settings, migrations_dir=migrations_dir)
