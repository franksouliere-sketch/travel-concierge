"""Live integration test: the real agent graph against Gemini (needs ADC).

Run locally with `uv run pytest tests/integration` after `gcloud auth
application-default login`, or in CI via Workload Identity Federation.
"""

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agent import app


def test_agent_stream() -> None:
    session_service = InMemorySessionService()
    session = session_service.create_session_sync(
        user_id="test_user", app_name=app.name
    )
    runner = Runner(app=app, session_service=session_service)

    message = types.Content(
        role="user",
        parts=[types.Part.from_text(text="Which destinations can you plan trips to?")],
    )
    events = list(
        runner.run(
            new_message=message,
            user_id="test_user",
            session_id=session.id,
            run_config=RunConfig(streaming_mode=StreamingMode.SSE),
        )
    )
    assert events, "Expected at least one event"
    assert any(
        e.content and e.content.parts and any(p.text for p in e.content.parts)
        for e in events
    )
    tool_calls = [fc.name for e in events for fc in e.get_function_calls()]
    assert "list_supported_destinations" in tool_calls
