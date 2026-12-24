"""Logging estructurado con lista blanca de campos y errores controlados."""

from __future__ import annotations

import json
import logging
import math
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TextIO

ALLOWED_FIELDS = frozenset(
    {
        "operation",
        "entity_type",
        "entity_id",
        "count",
        "duration_ms",
        "error_code",
        "status",
    }
)
_IDENTIFIER_FIELDS = frozenset({"operation", "entity_type", "error_code", "status"})
_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_EVENT_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_ENTITY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class LogEventError(Exception):
    """Error controlado de logging que nunca incluye el valor rechazado."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class LogFieldError(LogEventError):
    """Campo no permitido o con valor inválido."""


def _validate_field(name: str, value: object) -> str | int | float | bool | None:
    if name in _IDENTIFIER_FIELDS:
        if not isinstance(value, str) or not _IDENTIFIER_PATTERN.fullmatch(value):
            raise LogFieldError("invalid_log_value")
        return value
    if name == "entity_id":
        if isinstance(value, bool):
            raise LogFieldError("invalid_log_value")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and _ENTITY_ID_PATTERN.fullmatch(value):
            return value
        raise LogFieldError("invalid_log_value")
    if name == "count":
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise LogFieldError("invalid_log_value")
        return value
    if name == "duration_ms":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise LogFieldError("invalid_log_value")
        if isinstance(value, float) and not math.isfinite(value):
            raise LogFieldError("invalid_log_value")
        if value < 0:
            raise LogFieldError("invalid_log_value")
        return value
    raise LogFieldError("invalid_log_field")


def build_event(event: str, fields: Mapping[str, object]) -> dict[str, object]:
    """Construye un evento validado antes de emitirlo."""

    if not isinstance(event, str) or not _EVENT_PATTERN.fullmatch(event):
        raise LogEventError("invalid_log_event")

    for name in fields:
        if name not in ALLOWED_FIELDS:
            raise LogFieldError("invalid_log_field")

    payload: dict[str, object] = {
        "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "event": event,
    }
    for name, value in fields.items():
        payload[name] = _validate_field(name, value)
    return payload


class JsonFormatter(logging.Formatter):
    """Formatea exclusivamente el evento validado adjunto al registro."""

    def format(self, record: logging.LogRecord) -> str:
        event_data = getattr(record, "event_data", None)
        if not isinstance(event_data, dict):
            raise LogEventError("invalid_log_record")
        try:
            return json.dumps(
                event_data,
                ensure_ascii=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError):
            raise LogEventError("invalid_log_record") from None


class SafeLogger:
    """Fachada de logging que no acepta mensajes libres ni campos desconocidos."""

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    def debug(self, event: str, /, **fields: object) -> None:
        self._emit(logging.DEBUG, event, fields)

    def info(self, event: str, /, **fields: object) -> None:
        self._emit(logging.INFO, event, fields)

    def warning(self, event: str, /, **fields: object) -> None:
        self._emit(logging.WARNING, event, fields)

    def error(self, event: str, /, **fields: object) -> None:
        self._emit(logging.ERROR, event, fields)

    def _emit(self, level: int, event: str, fields: Mapping[str, object]) -> None:
        payload = build_event(event, fields)
        if not self._logger.isEnabledFor(level):
            return
        self._logger.log(level, "event", extra={"event_data": payload})


def _validate_level(level: str) -> int:
    normalized = level.strip().upper()
    resolved = logging.getLevelName(normalized)
    if not isinstance(resolved, int) or normalized == "NOTSET":
        raise LogEventError("invalid_log_level")
    return resolved


def configure_logging(
    level: str = "INFO",
    *,
    stream: TextIO | None = None,
) -> SafeLogger:
    """Configura un logger propio con salida JSON a stderr, sin archivos."""

    resolved_level = _validate_level(level)
    target_stream = sys.stderr if stream is None else stream

    logger = logging.getLogger("personal_memory")
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(resolved_level)

    handler = logging.StreamHandler(target_stream)
    handler.setLevel(resolved_level)
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)

    return SafeLogger(logger)
