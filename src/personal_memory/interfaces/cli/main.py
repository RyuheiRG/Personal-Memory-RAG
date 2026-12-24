"""CLI mínima con el comando de diagnóstico `doctor`."""

from __future__ import annotations

import typer

from personal_memory.bootstrap import run_doctor
from personal_memory.config import ConfigurationError, load_settings

app = typer.Typer(
    name="personal-memory",
    help="Herramientas locales de Personal-Memory-RAG.",
    add_completion=False,
    no_args_is_help=True,
)


@app.callback()
def _root() -> None:
    """Agrupa los comandos disponibles."""


@app.command()
def doctor() -> None:
    """Comprueba el entorno sin crear archivos ni modificar la base de datos."""

    try:
        settings = load_settings()
        report = run_doctor(settings)
    except ConfigurationError as error:
        typer.echo(f"FAIL configuration: {error.code}")
        raise typer.Exit(code=1) from None
    except Exception:
        typer.echo("FAIL internal: unexpected_error")
        raise typer.Exit(code=1) from None

    for check in report.checks:
        typer.echo(f"{check.status.value:<4} {check.label}: {check.detail}")
    raise typer.Exit(code=report.exit_code)


def main() -> None:
    app()
