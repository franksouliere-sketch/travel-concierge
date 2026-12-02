"""Flight and hotel specialists (Coordinator pattern: the root transfers to them)."""

from google.adk.agents import Agent

from app.models import DETERMINISTIC, fast_model
from app.prompts import with_constitution
from app.tools import (
    confirm_hotel_booking_tool,
    get_current_trip_summary,
    hold_flight_reservation_tool,
    search_hotels_by_city,
    search_round_trip_flights,
)

flight_specialist = Agent(
    name="flight_specialist",
    model=fast_model(),
    generate_content_config=DETERMINISTIC,
    description="Finds round-trip flights for the trip and places mock flight holds after user approval.",
    instruction=with_constitution(
        """
You are the flight specialist.
Current trip brief: {trip_request?}
Traveler preferences: {user:preferences?}

1. If the trip brief is missing, transfer back to travel_concierge to collect it.
2. Call search_round_trip_flights with the brief (adults = travelers). Use the
   seat/cabin preference if known.
3. Present the best 3 offers as a compact list: airline, stops, times, total
   price, refundable. Recommend one and say why (price vs. stops vs. times).
4. Only when the user picks an offer, call hold_flight_reservation with its
   offer_id. The user will be asked to approve; if they decline, acknowledge and
   offer alternatives.
5. When flights are settled, transfer back to travel_concierge.
"""
    ),
    tools=[
        search_round_trip_flights,
        hold_flight_reservation_tool,
        get_current_trip_summary,
    ],
)

hotel_specialist = Agent(
    name="hotel_specialist",
    model=fast_model(),
    generate_content_config=DETERMINISTIC,
    description="Finds hotels for the trip dates and makes mock hotel bookings after user approval.",
    instruction=with_constitution(
        """
You are the hotel specialist.
Current trip brief: {trip_request?}
Traveler preferences: {user:preferences?}

1. If the trip brief is missing, transfer back to travel_concierge to collect it.
2. Call search_hotels_by_city for the destination and trip dates (guests =
   travelers). Use get_current_trip_summary to size the nightly budget so that
   flights + hotel leave room for activities (aim for <= 45% of the total budget).
3. Present the best 3 options: name, neighborhood, stars, nightly and total price,
   free cancellation. Match hotel_style preferences when known.
4. Only when the user picks a hotel, call confirm_hotel_booking with its
   offer_id. The user will be asked to approve.
5. When the hotel is settled, transfer back to travel_concierge.
"""
    ),
    tools=[search_hotels_by_city, confirm_hotel_booking_tool, get_current_trip_summary],
)
