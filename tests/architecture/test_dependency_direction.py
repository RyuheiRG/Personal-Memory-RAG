"""Verificación estática de la dirección de dependencias entre capas."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import pytest

_PACKAGE_NAME = "personal_memory"
_FORBIDDEN_IMPORT_ROOTS = frozenset(
    {
        "anthropic",
        "chroma",
        "chromadb",
        "fastapi",
        "httpx",
        "mcp",
        "ollama",
        "openai",
        "requests",
        "sentence_transformers",
        "torch",
        "transformers",
        "uvicorn",
    }
)
_ALLOWED_LAYER_IMPORTS: dict[str, frozenset[str]] = {
    "domain": frozenset({"domain"}),
    "application": frozenset({"application", "domain"}),
    "adapters": frozenset({"adapters", "application", "domain", "config", "logging_setup"}),
    "interfaces": frozenset({"interfaces", "application", "domain", "config", "bootstrap"}),
}


def _module_parts(path: Path, package_root: Path) -> tuple[str, ...]:
    relative = path.relative_to(package_root)
    parts = list(relative.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return tuple(parts)


def _resolve_from_import(
    module_parts: tuple[str, ...],
    is_package: bool,
    level: int,
    module: str | None,
) -> tuple[str, ...]:
    package_parts = module_parts if is_package else module_parts[:-1]
    if level == 0:
        return tuple((module or "").split(".")) if module else ()

    if level > len(package_parts) + 1:
        return ()
    base = list(package_parts[: len(package_parts) - level + 1])
    if module:
        base.extend(module.split("."))
    return tuple(base)


def _imported_layers(
    module_parts: tuple[str, ...],
    is_package: bool,
    source: str,
) -> set[str]:
    tree = ast.parse(source)
    imported: set[str] = set()

    def add_absolute(dotted_name: str) -> None:
        parts = tuple(dotted_name.split("."))
        if len(parts) >= 2 and parts[0] == _PACKAGE_NAME:
            imported.add(parts[1])

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add_absolute(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                resolved = _resolve_from_import(
                    module_parts,
                    is_package,
                    node.level,
                    node.module,
                )
                if resolved:
                    imported.add(resolved[0])
            elif node.module:
                add_absolute(node.module)
    return imported


def _violations(
    module_parts: tuple[str, ...],
    *,
    is_package: bool,
    source: str,
) -> set[str]:
    if not module_parts:
        return set()
    layer = module_parts[0]
    allowed = _ALLOWED_LAYER_IMPORTS.get(layer)
    if allowed is None:
        return set()
    imported = _imported_layers(module_parts, is_package, source)
    return {target for target in imported if target not in allowed}


@pytest.mark.parametrize(
    ("module_parts", "is_package", "source", "expected"),
    [
        (
            ("domain", "model"),
            False,
            "from personal_memory.application.doctor import evaluate_doctor",
            {"application"},
        ),
        (
            ("domain", "model"),
            False,
            "from ..application.doctor import evaluate_doctor",
            {"application"},
        ),
        (
            ("application", "service"),
            False,
            "from personal_memory.adapters.filesystem import inspect_data_directory",
            {"adapters"},
        ),
        (
            ("application", "service"),
            False,
            "from personal_memory.interfaces.cli import main",
            {"interfaces"},
        ),
        (
            ("adapters", "filesystem"),
            False,
            "from personal_memory.interfaces.cli import main",
            {"interfaces"},
        ),
        (
            ("interfaces", "cli", "main"),
            False,
            "from personal_memory.adapters.filesystem import inspect_data_directory",
            {"adapters"},
        ),
    ],
)
def test_synthetic_forbidden_imports_are_detected(
    module_parts: tuple[str, ...],
    is_package: bool,
    source: str,
    expected: set[str],
) -> None:
    assert _violations(module_parts, is_package=is_package, source=source) == expected


@pytest.mark.parametrize(
    ("module_parts", "is_package", "source"),
    [
        (("domain", "model"), False, "import json\nfrom dataclasses import dataclass"),
        (
            ("application", "service"),
            False,
            "from personal_memory.domain import model\n"
            "from personal_memory.application.doctor import CheckStatus",
        ),
        (
            ("adapters", "filesystem"),
            False,
            "from personal_memory.application.doctor import CheckStatus\n"
            "from personal_memory.config import Settings",
        ),
        (
            ("interfaces", "cli", "main"),
            False,
            "from personal_memory.bootstrap import run_doctor\n"
            "from personal_memory.config import load_settings",
        ),
        (
            ("bootstrap",),
            False,
            "from personal_memory.adapters.filesystem import inspect_data_directory\n"
            "from personal_memory.interfaces.cli import main",
        ),
    ],
)
def test_synthetic_allowed_imports_pass(
    module_parts: tuple[str, ...],
    is_package: bool,
    source: str,
) -> None:
    assert _violations(module_parts, is_package=is_package, source=source) == set()


def test_package_source_has_no_dependency_direction_violations() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    package_root = repository_root / "src" / _PACKAGE_NAME
    violations: list[str] = []

    for path in sorted(package_root.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        module_parts = _module_parts(path, package_root)
        found = _violations(
            module_parts,
            is_package=path.name == "__init__.py",
            source=source,
        )
        relative = path.relative_to(package_root).as_posix()
        violations.extend(f"{relative} -> {layer}" for layer in sorted(found))

    assert violations == []


def _external_import_roots(source: str) -> set[str]:
    tree = ast.parse(source)
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_scope_excludes_later_phase_dependencies_and_frontend() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    package_root = repository_root / "src" / _PACKAGE_NAME
    project_data = tomllib.loads((repository_root / "pyproject.toml").read_text(encoding="utf-8"))
    direct_dependencies = project_data["project"]["dependencies"]
    dependency_names = {
        str(item).split(">=")[0].split("<")[0].split("[")[0].strip().lower()
        for item in direct_dependencies
    }

    assert dependency_names == {"typer"}
    assert not (repository_root / "web").exists()
    assert not (repository_root / "frontend").exists()
    assert not (repository_root / "package.json").exists()

    found_forbidden: set[str] = set()
    for path in sorted(package_root.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        found_forbidden.update(_external_import_roots(source) & _FORBIDDEN_IMPORT_ROOTS)
    assert found_forbidden == set()

    packaged_migrations = package_root / "adapters" / "persistence" / "sqlite" / "migrations"
    assert list(packaged_migrations.glob("*.sql")) == []


def test_no_data_or_secret_artifacts_exist_in_project_sources() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    forbidden_suffixes = {".db", ".sqlite", ".sqlite3", ".log", ".key", ".pem"}

    for directory_name in ("src", "tests", "docs"):
        for path in (repository_root / directory_name).rglob("*"):
            if path.is_file():
                assert path.suffix.lower() not in forbidden_suffixes

    assert not (repository_root / ".env").exists()
