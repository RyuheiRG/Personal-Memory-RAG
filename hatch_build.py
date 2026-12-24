"""Hook de Hatchling para mantener mínimo el contenido del sdist."""

from __future__ import annotations

from pathlib import PurePath
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

_EXCLUDED_NAMES = frozenset({".gitignore", "hatch_build.py"})


class CustomBuildHook(BuildHookInterface):
    """Retira archivos que Hatchling fuerza a incluir en el sdist."""

    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if self.target_name != "sdist":
            return
        force_include = build_data.get("force_include", {})
        for source in list(force_include):
            if PurePath(source).name in _EXCLUDED_NAMES:
                del force_include[source]
