"""Long-term memory pipeline: PII-scrubbed, incremental, non-blocking.

After each coordinator turn, ``schedule_memory_generation`` (an
``after_agent_callback``) collects only the *new* events since the last save,
redacts PII from them, and hands them to the memory service (Vertex AI Memory
Bank on Agent Runtime) in a **background asyncio task**. Memory generation and
consolidation (which call an LLM server-side) therefore never delay the reply to
the user.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence

from google.adk.agents.callback_context import CallbackContext
from google.adk.events import Event

from app.observability.logging import log_event
from app.observability.pii import redact, redact_obj

MEMORY_CURSOR_KEY = "memory_saved_event_count"
MIN_NEW_EVENTS = 2  # skip trivial turns to save cost

# Keep strong references so background tasks are not garbage collected.
_background_tasks: set[asyncio.Task] = set()


def redact_event(event: Event) -> Event:
    """Returns a deep copy of ``event`` with PII removed from text and tool args."""
    clean = event.model_copy(deep=True)
    if clean.content and clean.content.parts:
        for part in clean.content.parts:
            if part.text:
                part.text = redact(part.text)
            if part.function_call and part.function_call.args:
                part.function_call.args = redact_obj(part.function_call.args)
            if part.function_response and part.function_response.response:
                part.function_response.response = redact_obj(
                    part.function_response.response
                )
    return clean


def select_new_events(events: Sequence[Event], cursor: int) -> list[Event]:
    """Events after ``cursor`` that carry content worth remembering."""
    return [e for e in events[cursor:] if e.content and e.content.parts]


async def _write_memory(
    memory_service, app_name: str, user_id: str, session_id: str, events: list[Event]
) -> None:
    started = time.perf_counter()
    try:
        await memory_service.add_events_to_memory(
            app_name=app_name,
            user_id=user_id,
            session_id=session_id,
            events=events,
            custom_metadata={"source": "travel_concierge", "pii_redacted": True},
        )
        log_event(
            "memory_write_outcome",
            status="success",
            session_id=session_id,
            event_count=len(events),
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )
    except Exception as exc:  # never surface background failures to the user
        log_event(
            "memory_write_outcome",
            status="error",
            session_id=session_id,
            error=type(exc).__name__,
        )


async def schedule_memory_generation(callback_context: CallbackContext) -> None:
    """after_agent_callback: queue a background, PII-redacted memory update."""
    invocation = callback_context._invocation_context
    memory_service = invocation.memory_service
    if memory_service is None:
        return None
    session = invocation.session
    cursor = int(callback_context.state.get(MEMORY_CURSOR_KEY) or 0)
    new_events = select_new_events(session.events, cursor)
    if len(new_events) < MIN_NEW_EVENTS:
        return None
    callback_context.state[MEMORY_CURSOR_KEY] = len(session.events)
    redacted = [redact_event(e) for e in new_events]
    log_event(
        "memory_write_intent",
        session_id=session.id,
        event_count=len(redacted),
        mode="background",
    )
    task = asyncio.create_task(
        _write_memory(
            memory_service, session.app_name, session.user_id, session.id, redacted
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return None
