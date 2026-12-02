"""Shared test fixtures: offline environment + a scripted fake LLM for runner tests."""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import AsyncGenerator, Callable

import pytest

os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "test-project")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true")
os.environ["PII_REDACTION_MODE"] = "regex"
os.environ.pop("MODEL_ARMOR_TEMPLATE", None)

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field

Step = Callable[[LlmRequest], LlmResponse]


class ScriptedLlm(BaseLlm):
    """Deterministic stand-in for Gemini: returns scripted responses in order."""

    model: str = "scripted-llm"
    steps: list = Field(default_factory=list)
    requests: list = Field(default_factory=list)

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.requests.append(llm_request)
        if not self.steps:
            yield text_response("(script exhausted)")
            return
        yield self.steps.pop(0)(llm_request)


def text_response(text: str) -> LlmResponse:
    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(text=text)])
    )


def call_response(name: str, **args) -> Step:
    def _step(_: LlmRequest) -> LlmResponse:
        return LlmResponse(
            content=types.Content(
                role="model",
                parts=[
                    types.Part(function_call=types.FunctionCall(name=name, args=args))
                ],
            )
        )

    return _step


def say(text: str) -> Step:
    return lambda _: text_response(text)


@pytest.fixture
def future_dates() -> tuple[str, str]:
    start = dt.date.today() + dt.timedelta(days=45)
    return start.isoformat(), (start + dt.timedelta(days=4)).isoformat()
