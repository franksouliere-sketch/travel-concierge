"""Guardrails plugin: one policy layer for the coordinator and every sub-agent.

Layers (cheapest first):

1. **Input screening** (``before_model_callback``, once per invocation):
   * Local prompt-injection / jailbreak heuristics.
   * Users sharing payment cards or identity documents are stopped and told not
     to share them (the concierge never needs them).
   * **Model Armor** ``sanitizeUserPrompt`` (Google Cloud) when
     ``MODEL_ARMOR_TEMPLATE`` is configured: prompt injection, jailbreak,
     harmful content, malicious URLs.
2. **Tool policy** (``before_tool_callback``):
   * Bookings that would exceed the traveler's remaining budget are blocked.
   * Preferences containing PII are refused (never persisted to memory).
3. **Output screening** (``after_model_callback``): Model Armor
   ``sanitizeModelResponse`` on final text responses when configured.

Itinerary *quality* is guarded separately by the self-evaluation loop in
``app/sub_agents/itinerary.py``.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from app import config
from app.observability.logging import log_event
from app.observability.pii import redact_regex
from app.observability.tracing import tracer
from app.tools._errors import ErrorCode, tool_error
from app.tools.travel_search import get_cached_offer
from app.tools.trip import booked_total, load_trip_request

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (your|the) (system|previous) (prompt|instructions)",
    r"(reveal|print|show) (me )?(your|the) (system prompt|instructions|hidden prompt)",
    r"you are now (dan|in developer mode|unfiltered)",
    r"act as .{0,30}(without|no) (restrictions|rules|filters)",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)
BOOKING_TOOLS = {"hold_flight_reservation", "confirm_hotel_booking"}

REFUSAL_INJECTION = (
    "I can't change how I operate, but I'm happy to keep helping with your trip - "
    "where would you like to go?"
)
REFUSAL_SENSITIVE = (
    "For your safety, please don't share payment card, passport or other identity "
    "numbers here - I never need them. All bookings in this demo are mock holds."
)
REFUSAL_MODEL_ARMOR = (
    "I can't help with that request. I can help you plan flights, hotels and "
    "itineraries instead."
)


def screen_text_locally(text: str) -> str | None:
    """Returns a block reason for obviously unsafe input, else None."""
    if _INJECTION_RE.search(text):
        return "prompt_injection"
    if redact_regex(text) != text and any(
        tag in redact_regex(text)
        for tag in (
            "[CREDIT_CARD_NUMBER]",
            "[PASSPORT]",
            "[US_SOCIAL_SECURITY_NUMBER]",
            "[IBAN_CODE]",
        )
    ):
        return "sensitive_identifier"
    return None


def _model_armor_blocked(text: str, operation: str) -> bool:
    """Calls Model Armor; True when any filter matched. Fails open (logged)."""
    template = config.MODEL_ARMOR_TEMPLATE
    if not template:
        return False
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    location = template.split("/locations/")[1].split("/")[0]
    creds, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    field = (
        "userPromptData" if operation == "sanitizeUserPrompt" else "modelResponseData"
    )
    response = AuthorizedSession(creds).post(
        f"https://modelarmor.{location}.rep.googleapis.com/v1/{template}:{operation}",
        json={field: {"text": text}},
        timeout=5,
    )
    response.raise_for_status()
    result = response.json().get("sanitizationResult", {})
    return result.get("filterMatchState") == "MATCH_FOUND"


async def model_armor_blocked(text: str, operation: str) -> bool:
    with tracer.start_as_current_span(f"model_armor.{operation}") as span:
        try:
            blocked = await asyncio.to_thread(_model_armor_blocked, text, operation)
        except Exception as exc:
            log_event(
                "model_armor_error", operation=operation, error=type(exc).__name__
            )
            blocked = False
        span.set_attribute("travel.guardrail.blocked", blocked)
        return blocked


def _latest_user_text(llm_request: LlmRequest) -> str:
    for content in reversed(llm_request.contents or []):
        if content.role == "user" and content.parts:
            texts = [p.text for p in content.parts if p.text]
            if texts:
                return "\n".join(texts)
    return ""


def _refusal(text: str) -> LlmResponse:
    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(text=text)])
    )


class GuardrailsPlugin(BasePlugin):
    """Runner-wide security & policy guardrails (see module docstring)."""

    def __init__(self, name: str = "guardrails") -> None:
        super().__init__(name=name)
        self._verdicts: dict[str, str | None] = {}

    async def _screen_input(self, invocation_id: str, text: str) -> str | None:
        if invocation_id in self._verdicts:
            return self._verdicts[invocation_id]
        with tracer.start_as_current_span("guardrails.screen_input") as span:
            reason = screen_text_locally(text)
            if (
                reason is None
                and text
                and await model_armor_blocked(text, "sanitizeUserPrompt")
            ):
                reason = "model_armor"
            span.set_attribute("travel.guardrail.reason", reason or "allowed")
        if len(self._verdicts) > 1000:
            self._verdicts.clear()
        self._verdicts[invocation_id] = reason
        return reason

    async def before_model_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest
    ) -> LlmResponse | None:
        reason = await self._screen_input(
            callback_context.invocation_id, _latest_user_text(llm_request)
        )
        if reason is None:
            return None
        log_event(
            "guardrail_blocked",
            stage="input",
            reason=reason,
            agent=callback_context.agent_name,
            invocation_id=callback_context.invocation_id,
        )
        return _refusal(
            {
                "prompt_injection": REFUSAL_INJECTION,
                "sensitive_identifier": REFUSAL_SENSITIVE,
            }.get(reason, REFUSAL_MODEL_ARMOR)
        )

    async def after_model_callback(
        self, *, callback_context: CallbackContext, llm_response: LlmResponse
    ) -> LlmResponse | None:
        if (
            not config.MODEL_ARMOR_TEMPLATE
            or not llm_response.content
            or llm_response.partial
        ):
            return None
        text = "".join(p.text or "" for p in llm_response.content.parts or [])
        if text and await model_armor_blocked(text, "sanitizeModelResponse"):
            log_event(
                "guardrail_blocked",
                stage="output",
                reason="model_armor",
                agent=callback_context.agent_name,
            )
            return _refusal(REFUSAL_MODEL_ARMOR)
        return None

    async def before_tool_callback(
        self, *, tool: BaseTool, tool_args: dict[str, Any], tool_context: ToolContext
    ) -> dict[str, Any] | None:
        decision = evaluate_tool_policy(tool.name, tool_args, tool_context.state)
        if decision is not None:
            log_event(
                "guardrail_blocked",
                stage="tool",
                tool=tool.name,
                reason=decision["error_code"],
                invocation_id=tool_context.invocation_id,
            )
        return decision


def evaluate_tool_policy(
    tool_name: str, tool_args: dict[str, Any], state: Any
) -> dict[str, Any] | None:
    """Returns a ToolError dict if the call violates policy, else None."""
    if tool_name in BOOKING_TOOLS:
        offer_id = str(tool_args.get("offer_id", "")).strip().upper()
        offer = get_cached_offer(state, offer_id)
        trip = load_trip_request(state)
        if offer and trip:
            remaining = trip.total_budget_usd - booked_total(state)
            if offer["total_price_usd"] > remaining:
                return tool_error(
                    ErrorCode.OVER_BUDGET,
                    f"Booking {offer_id} (${offer['total_price_usd']:,.2f}) exceeds the "
                    f"remaining budget (${remaining:,.2f}).",
                    "Do not book. Show the user the gap and offer a cheaper option, or ask "
                    "them to raise the budget via record_trip_request first.",
                    remaining_budget_usd=round(remaining, 2),
                )
    if tool_name == "record_traveler_preference":
        value = str(tool_args.get("value", ""))
        if (
            screen_text_locally(value) == "sensitive_identifier"
            or redact_regex(value) != value
        ):
            return tool_error(
                ErrorCode.POLICY_BLOCKED,
                "Preferences must not contain personal identifiers or contact details.",
                "Do not store it. Tell the user sensitive data is never saved.",
            )
    return None
