"""Verificación de la configuración de distribución aprobada."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_HASH_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
_BUILD_DEPENDENCIES = {
    "editables",
    "hatchling",
    "packaging",
    "pathspec",
    "pluggy",
    "tomlkit",
    "trove-classifiers",
}


def _project_data() -> dict[str, Any]:
    raw = (_REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    return tomllib.loads(raw)


def test_build_backend_is_pinned_hatchling_with_hash_constraints() -> None:
    project = _project_data()
    build_system = project["build-system"]
    uv_config = project["tool"]["uv"]

    assert build_system["build-backend"] == "hatchling.build"
    assert build_system["requires"] == ["hatchling==1.33.0"]
    assert uv_config["require-build-hashes"] is True

    constraints = uv_config["build-constraint-dependencies"]
    names: set[str] = set()
    for item in constraints:
        requirement = item["requirement"]
        name, separator, version = requirement.partition("==")
        assert separator == "=="
        assert version
        hashes = item["hashes"]
        assert hashes
        assert all(_HASH_PATTERN.fullmatch(value) for value in hashes)
        names.add(name)
    assert names == _BUILD_DEPENDENCIES


def test_sdist_selection_is_minimal() -> None:
    project = _project_data()
    sdist = project["tool"]["hatch"]["build"]["targets"]["sdist"]

    assert set(sdist["include"]) == {
        "/src/personal_memory",
        "/README.md",
        "/LICENSE",
        "/pyproject.toml",
    }
    assert {"tests", "docs", "AGENTS.md", ".env.example", ".gitignore", "uv.lock"} <= {
        entry.lstrip("/") for entry in sdist["exclude"]
    }


def test_sdist_drops_vcs_ignore_and_build_hook_from_artifact() -> None:
    project = _project_data()
    sdist = project["tool"]["hatch"]["build"]["targets"]["sdist"]

    assert sdist["hooks"]["custom"]["path"] == "hatch_build.py"
    assert (_REPOSITORY_ROOT / "hatch_build.py").is_file()
