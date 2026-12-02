"""OpenTelemetry helpers.

ADK already emits spans for every invocation, agent run, LLM call and tool call.
Serving this app with ``otel_to_cloud`` (set automatically on Agent Runtime via
``GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true``) exports them to Cloud Trace.
This module adds application spans (guardrail checks, Model Armor, memory
writes) as children of the active span, plus attributes on ADK's spans, so a
single trace shows the whole journey from query to answer.
"""

from __future__ import annotations

from typing import Any

from opentelemetry import trace

tracer = trace.get_tracer("travel_concierge")


def annotate_current_span(**attributes: Any) -> None:
    """Sets ``travel.*`` attributes on the active span (no-op if not recording)."""
    span = trace.get_current_span()
    if not span.is_recording():
        return
    for key, value in attributes.items():
        if value is None:
            continue
        if not isinstance(value, (str, bool, int, float)):
            value = str(value)
        span.set_attribute(f"travel.{key}", value)


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return f"{ctx.trace_id:032x}" if ctx and ctx.is_valid else None
