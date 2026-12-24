"""Observación del directorio de datos sin crear ni modificar rutas."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from personal_memory.application.doctor import DataDirectoryObservation


def _has_write_access(path: Path) -> bool:
    """Comprobación advisory; en Windows no refleja ACL completas."""

    mode = os.W_OK if os.name == "nt" else os.W_OK | os.X_OK
    return os.access(path, mode)


def _inspect_missing_directory(path: Path) -> DataDirectoryObservation:
    try:
        path.lstat()
    except FileNotFoundError:
        pass
    except NotADirectoryError:
        pass
    except OSError:
        return DataDirectoryObservation(
            exists=True,
            error_code="data_directory_unreadable",
        )
    else:
        return DataDirectoryObservation(
            exists=True,
            error_code="data_directory_unreadable",
        )

    ancestor = path.absolute().parent
    while True:
        try:
            info = ancestor.stat()
            break
        except FileNotFoundError:
            parent = ancestor.parent
            if parent == ancestor:
                return DataDirectoryObservation(
                    exists=False,
                    parent_status="unknown",
                )
            ancestor = parent
        except NotADirectoryError:
            parent = ancestor.parent
            if parent == ancestor:
                return DataDirectoryObservation(
                    exists=False,
                    parent_status="unknown",
                )
            ancestor = parent
        except OSError:
            return DataDirectoryObservation(exists=False, parent_status="unknown")

    if not stat.S_ISDIR(info.st_mode):
        return DataDirectoryObservation(exists=False, parent_status="not_directory")
    if not _has_write_access(ancestor):
        return DataDirectoryObservation(exists=False, parent_status="not_writable")
    return DataDirectoryObservation(exists=False, parent_status="ready")


def inspect_data_directory(data_dir: Path) -> DataDirectoryObservation:
    """Comprueba existencia, tipo y permisos sin crear archivos ni directorios."""

    path = data_dir.expanduser()
    try:
        info = path.stat()
    except FileNotFoundError:
        return _inspect_missing_directory(path)
    except NotADirectoryError:
        return _inspect_missing_directory(path)
    except OSError:
        return DataDirectoryObservation(
            exists=True,
            error_code="data_directory_unreadable",
        )

    if not stat.S_ISDIR(info.st_mode):
        return DataDirectoryObservation(exists=True, is_directory=False)
    return DataDirectoryObservation(
        exists=True,
        is_directory=True,
        writable=_has_write_access(path),
    )
