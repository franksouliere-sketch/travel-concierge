"""Observability plugin: intent-vs-outcome logging for agents, models and tools.

Registered once on the ``App`` it covers the coordinator and every sub-agent.
For each action it logs the **intent** before execution and the **outcome**
after, as structured JSON with PII redacted and the trace id attached:

* ``agent_start``      / ``agent_end``
* ``model_call_intent`` / ``model_call_outcome`` (model, tokens, latency)
* ``tool_intent``      / ``tool_outcome`` (redacted args, status, error code, latency)
"""

from __future__ import annotations

import hashlib
import time
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from app.observability.logging import log_event
from app.observability.pii import redact_obj
from app.observability.tracing import annotate_current_span, current_trace_id
from app.tools import CONFIRMATION_REQUIRED_TOOLS


def _hash_user(user_id: str | None) -> str | None:
    """Pseudonymizes user ids so logs can be correlated without storing identity."""
    return hashlib.sha256(user_id.encode()).hexdigest()[:16] if user_id else None


def _ctx_fields(ctx: CallbackContext | ToolContext) -> dict[str, Any]:
    session = getattr(ctx, "session", None)
    return {
        "invocation_id": getattr(ctx, "invocation_id", None),
        "session_id": getattr(session, "id", None),
        "user": _hash_user(getattr(session, "user_id", None)),
        "agent": getattr(ctx, "agent_name", None),
        "trace_id": current_trace_id(),
    }


class ObservabilityPlugin(BasePlugin):
    """Structured intent/outcome logging + span attributes for every step."""

    def __init__(self, name: str = "observability") -> None:
        super().__init__(name=name)
        self._starts: dict[str, float] = {}

    # ---------------------------------------------------------------- helpers
    def _start(self, key: str) -> None:
        self._starts[key] = time.perf_counter()

    def _elapsed_ms(self, key: str) -> float | None:
        start = self._starts.pop(key, None)
        return round((time.perf_counter() - start) * 1000, 1) if start else None

    # ----------------------------------------------------------------- agents
    async def before_agent_callback(
        self, *, agent: BaseAgent, callback_context: CallbackContext
    ) -> None:
        self._start(f"agent:{callback_context.invocation_id}:{agent.name}")
        log_event(
            "agent_start", **{**_ctx_fields(callback_context), "agent": agent.name}
        )
        return None

    async def after_agent_callback(
        self, *, agent: BaseAgent, callback_context: CallbackContext
    ) -> None:
        latency = self._elapsed_ms(
            f"agent:{callback_context.invocation_id}:{agent.name}"
        )
        log_event(
            "agent_end",
            **{
                **_ctx_fields(callback_context),
                "agent": agent.name,
                "latency_ms": latency,
            },
        )
        return None

    # ----------------------------------------------------------------- models
    async def before_model_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest
    ) -> None:
        self._start(
            f"model:{callback_context.invocation_id}:{callback_context.agent_name}"
        )
        log_event(
            "model_call_intent",
            **_ctx_fields(callback_context),
            model=llm_request.model,
            content_count=len(llm_request.contents or []),
            tool_count=len(getattr(llm_request, "tools_dict", {}) or {}),
        )
        annotate_current_span(
            agent=callback_context.agent_name, model=llm_request.model
        )
        return None

    async def after_model_callback(
        self, *, callback_context: CallbackContext, llm_response: LlmResponse
    ) -> None:
        usage = llm_response.usage_metadata
        calls = [
            p.function_call.name
            for p in (llm_response.content.parts if llm_response.content else []) or []
            if p.function_call
        ]
        log_event(
            "model_call_outcome",
            **_ctx_fields(callback_context),
            latency_ms=self._elapsed_ms(
                f"model:{callback_context.invocation_id}:{callback_context.agent_name}"
            ),
            finish_reason=str(llm_response.finish_reason)
            if llm_response.finish_reason
            else None,
            requested_tools=calls,
            prompt_tokens=getattr(usage, "prompt_token_count", None),
            output_tokens=getattr(usage, "candidates_token_count", None),
            cached_tokens=getattr(usage, "cached_content_token_count", None),
            error_code=llm_response.error_code,
        )
        return None

    # ------------------------------------------------------------------ tools
    async def before_tool_callback(
        self, *, tool: BaseTool, tool_args: dict[str, Any], tool_context: ToolContext
    ) -> None:
        self._start(f"tool:{tool_context.function_call_id}")
        log_event(
            "tool_intent",
            **_ctx_fields(tool_context),
            tool=tool.name,
            function_call_id=tool_context.function_call_id,
            args=redact_obj(tool_args),
            requires_confirmation=tool.name in CONFIRMATION_REQUIRED_TOOLS,
        )
        annotate_current_span(tool=tool.name)
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> None:
        status = (
            result.get("status", "success") if isinstance(result, dict) else "success"
        )
        error_code = result.get("error_code") if isinstance(result, dict) else None
        log_event(
            "tool_outcome",
            **_ctx_fields(tool_context),
            tool=tool.name,
            function_call_id=tool_context.function_call_id,
            status=status,
            error_code=error_code,
            latency_ms=self._elapsed_ms(f"tool:{tool_context.function_call_id}"),
            result_keys=sorted(result) if isinstance(result, dict) else None,
        )
        annotate_current_span(tool_status=status, tool_error_code=error_code)
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> None:
        log_event(
            "tool_outcome",
            **_ctx_fields(tool_context),
            tool=tool.name,
            function_call_id=tool_context.function_call_id,
            status="exception",
            error=type(error).__name__,
            latency_ms=self._elapsed_ms(f"tool:{tool_context.function_call_id}"),
        )
        return None
