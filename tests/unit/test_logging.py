"""Pruebas del logging seguro con lista blanca."""

from __future__ import annotations

import io
import json
import logging
from typing import TextIO

import pytest

from personal_memory.logging_setup import (
    JsonFormatter,
    LogEventError,
    LogFieldError,
    configure_logging,
)


def test_allowed_fields_are_emitted_as_json_on_stream() -> None:
    stream = io.StringIO()
    logger = configure_logging("INFO", stream=stream)

    logger.info(
        "doctor_completed",
        operation="doctor",
        entity_type="check",
        entity_id="local-1",
        count=3,
        duration_ms=1.5,
        error_code="none",
        status="ok",
    )

    lines = stream.getvalue().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["event"] == "doctor_completed"
    assert payload["operation"] == "doctor"
    assert payload["entity_type"] == "check"
    assert payload["entity_id"] == "local-1"
    assert payload["count"] == 3
    assert payload["duration_ms"] == 1.5
    assert payload["error_code"] == "none"
    assert payload["status"] == "ok"
    assert payload["timestamp"].endswith("Z")


def test_unknown_field_raises_controlled_error_without_value_or_key() -> None:
    stream = io.StringIO()
    logger = configure_logging("INFO", stream=stream)
    sensitive_value = "synthetic-private-content-123"

    with pytest.raises(LogFieldError) as caught:
        logger.info("doctor_completed", prompt=sensitive_value)

    assert caught.value.code == "invalid_log_field"
    assert str(caught.value) == "invalid_log_field"
    assert "prompt" not in str(caught.value)
    assert sensitive_value not in str(caught.value)
    assert stream.getvalue() == ""


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("operation", "invalid operation with spaces"),
        ("entity_type", "invalid/type"),
        ("entity_id", "invalid id with spaces"),
        ("count", -1),
        ("count", True),
        ("duration_ms", -0.5),
        ("duration_ms", False),
        ("duration_ms", float("nan")),
        ("duration_ms", float("inf")),
        ("duration_ms", float("-inf")),
        ("status", "synthetic-status with spaces"),
    ],
)
def test_invalid_allowed_field_values_raise_without_leaking_value(
    field: str,
    value: object,
) -> None:
    stream = io.StringIO()
    logger = configure_logging("INFO", stream=stream)

    with pytest.raises(LogFieldError) as caught:
        logger.info("doctor_completed", **{field: value})

    assert caught.value.code == "invalid_log_value"
    assert str(caught.value) == "invalid_log_value"
    assert stream.getvalue() == ""
    if isinstance(value, str):
        assert value not in str(caught.value)


@pytest.mark.parametrize(
    "event",
    [
        "",
        "InvalidEvent",
        "event with spaces",
        "a" * 65,
        "../traversal",
    ],
)
def test_invalid_event_names_raise_controlled_error(event: str) -> None:
    stream = io.StringIO()
    logger = configure_logging("INFO", stream=stream)

    with pytest.raises(LogEventError) as caught:
        logger.info(event, status="ok")

    assert caught.value.code == "invalid_log_event"
    assert str(caught.value) == "invalid_log_event"
    if event:
        assert event not in str(caught.value)
    assert stream.getvalue() == ""


def test_unknown_field_is_rejected_even_when_debug_is_disabled() -> None:
    stream = io.StringIO()
    logger = configure_logging("ERROR", stream=stream)
    sensitive_value = "synthetic-hidden-value"

    with pytest.raises(LogFieldError) as caught:
        logger.debug("debug_event", content=sensitive_value)

    assert caught.value.code == "invalid_log_field"
    assert sensitive_value not in str(caught.value)
    assert stream.getvalue() == ""


def test_default_output_goes_only_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    logger = configure_logging("INFO")

    logger.info("stderr_probe", status="ok")

    captured = capsys.readouterr()
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["event"] == "stderr_probe"


@pytest.mark.parametrize("level", ["NOTASECRET", "", "NOTSET"])
def test_invalid_log_level_does_not_leak_value(level: str) -> None:
    with pytest.raises(LogEventError) as caught:
        configure_logging(level, stream=io.StringIO())

    assert caught.value.code == "invalid_log_level"
    assert str(caught.value) == "invalid_log_level"
    if level:
        assert level not in str(caught.value)


def test_json_formatter_rejects_non_finite_payload_values() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="personal_memory",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="event",
        args=(),
        exc_info=None,
    )
    record.event_data = {"event": "synthetic_probe", "duration_ms": float("nan")}

    with pytest.raises(LogEventError) as caught:
        formatter.format(record)

    assert caught.value.code == "invalid_log_record"
    assert str(caught.value) == "invalid_log_record"


def test_logger_handle_is_not_exposed_for_free_text() -> None:
    stream: TextIO = io.StringIO()
    logger = configure_logging("INFO", stream=stream)

    assert not hasattr(logger, "info_message")
    assert not hasattr(logger, "log")
