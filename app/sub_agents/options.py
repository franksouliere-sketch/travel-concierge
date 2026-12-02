"""Trip options scout: Parallel fan-out + Sequential fan-in.

``SequentialAgent[ ParallelAgent[flight_scout, hotel_scout], options_synthesizer ]``

Flights and hotels are searched *concurrently* (independent, I/O bound), each
scout writes its findings to its own state key, then the synthesizer combines
them into 2-3 complete packages that fit the budget.
"""

from google.adk.agents import Agent, ParallelAgent, SequentialAgent

from app.models import DETERMINISTIC, fast_model
from app.prompts import with_constitution
from app.tools import search_hotels_by_city, search_round_trip_flights

flight_scout = Agent(
    name="flight_scout",
    model=fast_model(),
    generate_content_config=DETERMINISTIC,
    description="Searches flights for the saved trip brief (no booking).",
    instruction=with_constitution(
        """
Trip brief: {trip_request?}
Call search_round_trip_flights once using the brief (adults = travelers).
Reply with the 3 cheapest offers as JSON lines: offer_id, airline, stops,
total_price_usd. If the tool returns an error, reply with its message and
recovery_hint only. Do not talk to the user directly.
"""
    ),
    tools=[search_round_trip_flights],
    output_key="flight_options",
)

hotel_scout = Agent(
    name="hotel_scout",
    model=fast_model(),
    generate_content_config=DETERMINISTIC,
    description="Searches hotels for the saved trip brief (no booking).",
    instruction=with_constitution(
        """
Trip brief: {trip_request?}
Call search_hotels_by_city once for the destination and trip dates
(guests = travelers). Reply with the 3 best-value offers as JSON lines:
offer_id, name, star_rating, total_price_usd. If the tool returns an error,
reply with its message and recovery_hint only. Do not talk to the user directly.
"""
    ),
    tools=[search_hotels_by_city],
    output_key="hotel_options",
)

parallel_search = ParallelAgent(
    name="parallel_flight_hotel_search",
    description="Searches flights and hotels at the same time.",
    sub_agents=[flight_scout, hotel_scout],
)

options_synthesizer = Agent(
    name="options_synthesizer",
    model=fast_model(),
    description="Combines flight and hotel results into budget-aware trip packages.",
    instruction=with_constitution(
        """
Trip brief: {trip_request?}
Flight options: {flight_options?}
Hotel options: {hotel_options?}

Build 2-3 trip packages (one flight + one hotel each): "Best value", "Balanced",
and optionally "Treat yourself". For each give the combined price and how much of
the total budget remains for activities. Flag any package over budget. Include
the offer_ids so the user can ask to book them. End by asking which package they
like, or whether they want an itinerary first.
"""
    ),
)

trip_options_scout = SequentialAgent(
    name="trip_options_scout",
    description=(
        "Use when the traveler wants complete trip options/packages: searches flights "
        "and hotels in parallel and proposes budget-aware packages."
    ),
    sub_agents=[parallel_search, options_synthesizer],
)
