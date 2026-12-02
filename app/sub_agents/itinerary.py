"""Itinerary planner: draft -> (critique -> gate -> refine)* -> present.

``SequentialAgent[ drafter, LoopAgent[critic, quality_gate, refiner], presenter ]``

* **drafter** (Pro): builds a day-by-day plan using the brief, preferences and
  weather.
* **critic** (Pro, structured ``ItineraryCritique`` output): self-evaluation
  against the traveler's constraints (budget, dates, preferences, pacing, weather).
* **quality_gate** (deterministic custom agent): escalates out of the loop as
  soon as the critique is approved - no LLM decides whether to stop.
* **refiner** (Pro, structured ``Itinerary`` output): fixes the listed issues.
* **presenter** (Flash): formats the final plan for the traveler.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from google.adk.agents import Agent, BaseAgent, LoopAgent, SequentialAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions

from app.models import CREATIVE, DETERMINISTIC, fast_model, planning_model
from app.observability.logging import log_event
from app.prompts import with_constitution
from app.schemas import Itinerary, ItineraryCritique
from app.tools import get_current_trip_summary, get_daily_weather_forecast

MAX_REFINEMENT_ROUNDS = 2

itinerary_drafter = Agent(
    name="itinerary_drafter",
    model=planning_model(),
    generate_content_config=CREATIVE,
    description="Drafts a day-by-day itinerary.",
    instruction=with_constitution(
        """
Draft a day-by-day itinerary for the saved trip.
1. Call get_current_trip_summary (brief, preferences, bookings, remaining budget).
2. Call get_daily_weather_forecast for the first and last day (and any day you
   plan outdoor activities).
3. Produce one entry per day with morning / afternoon / evening, a weather note,
   and an estimated activities cost; keep the total within the remaining budget.
Respect dietary, accessibility and interest preferences. Day 1 and the last day
must account for flight times. Output the itinerary as concise markdown.
"""
    ),
    tools=[get_current_trip_summary, get_daily_weather_forecast],
    output_key="draft_itinerary",
)

itinerary_critic = Agent(
    name="itinerary_critic",
    model=planning_model(),
    generate_content_config=DETERMINISTIC,
    description="Self-evaluates the itinerary draft against the traveler's constraints.",
    instruction=with_constitution(
        """
You are a strict quality reviewer. Evaluate the itinerary draft below.

Trip brief: {trip_request?}
Preferences: {user:preferences?}
Draft: {draft_itinerary?}

Check: (1) exactly one entry per trip day and correct dates, (2) estimated cost
fits the remaining budget, (3) preferences respected (diet, accessibility,
interests), (4) realistic pacing and travel time between activities,
(5) weather-appropriate activities, (6) no invented bookings or prices.
Set approved=true only if there are no material issues (score >= 4).
"""
    ),
    output_schema=ItineraryCritique,
    output_key="itinerary_critique",
)


class ItineraryQualityGate(BaseAgent):
    """Deterministic loop exit: escalate when the critic approved the draft."""

    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        critique = ctx.session.state.get("itinerary_critique") or {}
        approved = bool(critique.get("approved")) and int(critique.get("score", 0)) >= 4
        log_event(
            "itinerary_self_eval",
            approved=approved,
            score=critique.get("score"),
            issue_count=len(critique.get("issues", []) or []),
            session_id=ctx.session.id,
        )
        yield Event(
            author=self.name,
            invocation_id=ctx.invocation_id,
            actions=EventActions(escalate=approved),
        )


itinerary_refiner = Agent(
    name="itinerary_refiner",
    model=planning_model(),
    generate_content_config=DETERMINISTIC,
    description="Revises the itinerary to fix the critic's issues.",
    instruction=with_constitution(
        """
Revise the itinerary so every issue is fixed, changing nothing else.
Trip brief: {trip_request?}
Preferences: {user:preferences?}
Current draft: {draft_itinerary?}
Critique: {itinerary_critique?}
"""
    ),
    output_schema=Itinerary,
    output_key="draft_itinerary",
)

refinement_loop = LoopAgent(
    name="itinerary_refinement_loop",
    description="Critique-and-refine loop (self-evaluation guardrail).",
    sub_agents=[
        itinerary_critic,
        ItineraryQualityGate(name="itinerary_quality_gate"),
        itinerary_refiner,
    ],
    max_iterations=MAX_REFINEMENT_ROUNDS,
)

itinerary_presenter = Agent(
    name="itinerary_presenter",
    model=fast_model(),
    description="Presents the final itinerary to the traveler.",
    instruction=with_constitution(
        """
Present this final itinerary to the traveler in friendly markdown: a one-line
overview, then one short section per day (morning / afternoon / evening, weather
note), the estimated activities cost, and up to 3 tips. Do not add new places or
prices. Finish by offering to add the trip to their Google Calendar.

Itinerary: {draft_itinerary?}
Reviewer score (1-5): {itinerary_critique?}
"""
    ),
)

itinerary_planner = SequentialAgent(
    name="itinerary_planner",
    description=(
        "Use when the traveler asks for a day-by-day plan/itinerary: drafts it with "
        "the planning model, self-critiques and refines it, then presents it."
    ),
    sub_agents=[itinerary_drafter, refinement_loop, itinerary_presenter],
)
