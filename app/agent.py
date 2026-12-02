# ruff: noqa
# Copyright 2026 Google LLC (scaffold) / Frank Souliere (Travel Concierge)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Travel Concierge: coordinator agent + ADK App configuration.

Architecture (see docs/architecture.md):

    travel_concierge (Coordinator, Flash)
    ├── trip_options_scout   Sequential[ Parallel[flight_scout, hotel_scout], options_synthesizer ]
    ├── flight_specialist    search + HITL flight hold
    ├── hotel_specialist     search + HITL hotel booking
    ├── itinerary_planner    Sequential[ drafter(Pro), Loop[critic(Pro), gate, refiner(Pro)], presenter ]
    └── tools: trip brief, preferences, summary, weather, destinations,
               destination_researcher (AgentTool + Google Search),
               Google Calendar (OAuth + HITL), preload_memory (Memory Bank)

App-level: GuardrailsPlugin + ObservabilityPlugin (runner-wide), event
compaction (sliding window + token threshold), context caching.
"""

from google.adk.agents import Agent
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps import App
from google.adk.apps.app import EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from app import config
from app.memory import schedule_memory_generation
from app.models import fast_model
from app.observability.logging import configure_logging
from app.plugins.guardrails import GuardrailsPlugin
from app.plugins.observability import ObservabilityPlugin
from app.prompts import with_constitution
from app.sub_agents.booking_specialists import flight_specialist, hotel_specialist
from app.sub_agents.itinerary import itinerary_planner
from app.sub_agents.options import trip_options_scout
from app.sub_agents.research import destination_research_tool
from app.tools import (
    add_trip_to_google_calendar_tool,
    get_current_trip_summary,
    get_daily_weather_forecast,
    list_supported_destinations,
    record_traveler_preference,
    record_trip_request,
)

configure_logging()

# Kept for agents-cli compatibility; model routing lives in app/models.py.
MODEL = config.FAST_MODEL

COORDINATOR_ROLE = """
You are **travel_concierge**, the coordinator and the traveler's single point of
contact. You do not search inventory yourself; you gather the brief and delegate.

Current trip brief: {trip_request?}
Known traveler preferences: {user:preferences?}

Workflow:
1. Greet briefly. Use remembered preferences (from memory) when relevant, e.g.
   "Last time you mentioned you're vegetarian - still true?"
2. Collect the brief: origin airport, destination, dates, number of travelers,
   total budget (USD), interests. Use list_supported_destinations or
   destination_researcher when the traveler is undecided. Then call
   record_trip_request.
3. When the traveler states a lasting preference (diet, seat, hotel style,
   accessibility, home airport), call record_traveler_preference.
4. Delegate:
   - complete packages / "what are my options"  -> trip_options_scout
   - flights only or booking a flight            -> flight_specialist
   - hotels only or booking a hotel              -> hotel_specialist
   - day-by-day plan / itinerary                 -> itinerary_planner
   - destination facts, events, visas            -> destination_researcher tool
5. Use get_current_trip_summary to answer "where are we / how much is left".
6. When the traveler asks, call add_trip_to_google_calendar (they will be asked
   to approve and to authorize Google Calendar).
"""

root_agent = Agent(
    # Keep in sync with create_params.root_agent_name in agents-cli-manifest.yaml.
    name="travel_concierge",
    model=fast_model(),
    description="Travel concierge coordinator: gathers the trip brief and delegates to specialists.",
    instruction=with_constitution(COORDINATOR_ROLE),
    tools=[
        record_trip_request,
        record_traveler_preference,
        get_current_trip_summary,
        list_supported_destinations,
        get_daily_weather_forecast,
        destination_research_tool,
        add_trip_to_google_calendar_tool,
        PreloadMemoryTool(),
    ],
    sub_agents=[
        trip_options_scout,
        flight_specialist,
        hotel_specialist,
        itinerary_planner,
    ],
    after_agent_callback=schedule_memory_generation,
)

app = App(
    root_agent=root_agent,
    name=config.APP_NAME,
    plugins=[GuardrailsPlugin(), ObservabilityPlugin()],
    # History compaction: summarize older turns with the fast model every 6
    # invocations (sliding window with 2 overlapping), and also whenever the
    # prompt exceeds ~60k tokens (keeping the last 12 raw events).
    events_compaction_config=EventsCompactionConfig(
        summarizer=LlmEventSummarizer(llm=fast_model()),
        compaction_interval=6,
        overlap_size=2,
        token_threshold=60_000,
        event_retention_size=12,
    ),
    # Context caching: reuse the long, static constitution/instructions prefix.
    context_cache_config=ContextCacheConfig(
        min_tokens=2048, ttl_seconds=1800, cache_intervals=10
    ),
)
