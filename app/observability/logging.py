"""Structured JSON logging.

* On Google Cloud (Agent Runtime / Cloud Run) ``google-cloud-logging``'s
  ``StructuredLogHandler`` writes one JSON object per line to stdout, which Cloud
  Logging ingests as ``jsonPayload`` and correlates with Cloud Trace.
* Locally the same handler is used, so developers see exactly what production
  emits.

Every record automatically carries the active OpenTelemetry trace/span id, so a
log line can be joined to its distributed trace.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

_CONFIGURED = False
LOGGER_NAME = "travel_concierge"


class _TraceContextFilter(logging.Filter):
    """Adds trace/span ids from the current OpenTelemetry span to each record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            from opentelemetry import trace

            ctx = trace.get_current_span().get_span_context()
            if ctx and ctx.is_valid:
                project = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
                trace_id = f"{ctx.trace_id:032x}"
                record.trace = (
                    f"projects/{project}/traces/{trace_id}" if project else trace_id
                )
                record.span_id = f"{ctx.span_id:016x}"
                record.trace_sampled = bool(ctx.trace_flags.sampled)
        except Exception:  # never break logging because of tracing
            pass
        return True


def configure_logging(level: int | str | None = None) -> logging.Logger:
    """Configures the ``travel_concierge`` logger once and returns it."""
    global _CONFIGURED
    logger = logging.getLogger(LOGGER_NAME)
    if _CONFIGURED:
        return logger
    try:
        from google.cloud.logging.handlers import StructuredLogHandler

        handler: logging.Handler = StructuredLogHandler(
            labels={"service_name": "travel-concierge"}, stream=sys.stdout
        )
    except Exception:  # library missing: degrade to plain JSON-ish output
        handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_TraceContextFilter())
    logger.handlers = [handler]
    logger.setLevel(level or os.environ.get("LOG_LEVEL", "INFO"))
    logger.propagate = False
    _CONFIGURED = True
    return logger


def log_event(event: str, severity: int = logging.INFO, **fields: Any) -> None:
    """Emits a structured event: ``{"message": event, "event": event, ...fields}``."""
    configure_logging().log(
        severity, event, extra={"json_fields": {"event": event, **fields}}
    )
