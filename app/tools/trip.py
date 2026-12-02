"""Trip-state tools: capture the brief, remember preferences, summarize the trip.

State layout (ADK session state):

* ``trip_request``        - the validated TripRequest (session scope)
* ``user:preferences``    - traveler preferences (``user:`` prefix = persisted for
                            this user across sessions by the session service)
* ``bookings``            - list of mock BookingConfirmation dicts
* ``offer_cache``         - offers returned by searches, keyed by ``offer_id``
"""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from app.data import mock_travel
from app.schemas import (
    BookingConfirmation,
    PreferenceRequest,
    PreferenceResult,
    TripRequest,
    TripRequestResult,
    TripSummary,
)
from app.tools._errors import ErrorCode, guided_tool, tool_error

TRIP_REQUEST_KEY = "trip_request"
PREFERENCES_KEY = "user:preferences"
BOOKINGS_KEY = "bookings"


def load_trip_request(state: Any) -> TripRequest | None:
    """Returns the validated TripRequest from state, or None if not captured yet."""
    raw = state.get(TRIP_REQUEST_KEY)
    return TripRequest.model_validate(raw) if raw else None


def booked_total(state: Any) -> float:
    return round(sum(b["total_price_usd"] for b in state.get(BOOKINGS_KEY) or []), 2)


@guided_tool
def record_trip_request(
    origin_airport: str,
    destination_city_code: str,
    departure_date: str,
    return_date: str,
    travelers: int,
    total_budget_usd: float,
    interests: list[str] | None = None,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Saves the traveler's confirmed trip brief so every specialist can use it.

    Call this once you know origin, destination, dates, number of travelers and
    total budget. Call it again if the user changes any of them.

    Args:
        origin_airport: 3-letter IATA code of the departure airport, e.g. "SFO".
        destination_city_code: 3-letter city code from list_supported_destinations().
        departure_date: Outbound date, ISO YYYY-MM-DD (not in the past).
        return_date: Return date, ISO YYYY-MM-DD, after departure, max 30 nights.
        travelers: Number of travelers, 1-9.
        total_budget_usd: Total trip budget in USD for flights + hotel + activities.
        interests: Optional short interest tags, e.g. ["food", "museums"].

    Returns:
        A TripRequestResult echoing the saved brief and number of nights, or a
        ToolError explaining which field to fix.
    """
    trip = TripRequest(
        origin_airport=origin_airport.upper(),
        destination_city_code=destination_city_code.upper(),
        departure_date=departure_date,
        return_date=return_date,
        travelers=travelers,
        total_budget_usd=total_budget_usd,
        interests=interests or [],
    )
    if not mock_travel.city_exists(trip.destination_city_code):
        return tool_error(
            ErrorCode.UNSUPPORTED_DESTINATION,
            f"{trip.destination_city_code} is not a supported destination.",
            "Call list_supported_destinations, suggest options, then call "
            "record_trip_request again with the chosen city_code.",
        )
    if tool_context is not None:
        tool_context.state[TRIP_REQUEST_KEY] = trip.model_dump(mode="json")
    return TripRequestResult(
        trip_request=trip,
        nights=trip.nights,
        message="Trip brief saved. Specialists will use it for searches and planning.",
    ).model_dump(mode="json")


@guided_tool
def record_traveler_preference(
    preference_type: str, value: str, tool_context: ToolContext | None = None
) -> dict[str, Any]:
    """Remembers a lasting traveler preference (persists across future trips).

    Never store payment cards, passport numbers or other identity documents.

    Args:
        preference_type: One of "dietary", "seat", "hotel_style", "budget_style",
            "accessibility", "interests", "home_airport".
        value: The preference in a few words, e.g. "vegetarian", "aisle seat".

    Returns:
        A PreferenceResult confirming what was stored, or a ToolError.
    """
    pref = PreferenceRequest(preference_type=preference_type, value=value)
    if tool_context is not None:
        prefs = dict(tool_context.state.get(PREFERENCES_KEY) or {})
        prefs[pref.preference_type.value] = pref.value
        tool_context.state[PREFERENCES_KEY] = prefs
    return PreferenceResult(
        preference_type=pref.preference_type,
        value=pref.value,
        message="Preference saved for this and future trips.",
    ).model_dump(mode="json")


@guided_tool
def get_current_trip_summary(tool_context: ToolContext | None = None) -> dict[str, Any]:
    """Summarizes the current trip: brief, preferences, bookings and remaining budget.

    Use before planning an itinerary, before any booking, and whenever the user
    asks "where are we?".

    Returns:
        A TripSummary with ``remaining_budget_usd`` (None until a trip brief exists).
    """
    state = tool_context.state if tool_context is not None else {}
    trip = load_trip_request(state)
    bookings = [
        BookingConfirmation.model_validate(b) for b in state.get(BOOKINGS_KEY) or []
    ]
    total = booked_total(state)
    return TripSummary(
        trip_request=trip,
        preferences=dict(state.get(PREFERENCES_KEY) or {}),
        bookings=bookings,
        booked_total_usd=total,
        remaining_budget_usd=round(trip.total_budget_usd - total, 2) if trip else None,
    ).model_dump(mode="json")
