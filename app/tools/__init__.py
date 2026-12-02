"""Tool registry.

* Every tool is a ``SchemaTool``: its declaration is the pydantic request/result
  JSON Schema (patterns, ranges, enums) - see ``_schema_tool.py``.
* High-stakes tools set ``require_confirmation=True`` (human-in-the-loop): ADK
  pauses before execution and asks the user to approve or reject the exact call;
  the function body only runs after an explicit "yes".
"""

from app.schemas import (
    BookingConfirmation,
    BookingRequest,
    CalendarEventResult,
    DestinationList,
    FlightSearchRequest,
    FlightSearchResult,
    HotelSearchRequest,
    HotelSearchResult,
    PreferenceRequest,
    PreferenceResult,
    TripRequest,
    TripRequestResult,
    TripSummary,
    WeatherForecast,
    WeatherRequest,
)
from app.tools import booking, calendar, travel_search, trip
from app.tools._schema_tool import SchemaTool

# ----------------------------------------------------------- read-only tools
list_supported_destinations = SchemaTool(
    travel_search.list_supported_destinations, output_model=DestinationList
)
search_round_trip_flights = SchemaTool(
    travel_search.search_round_trip_flights,
    input_model=FlightSearchRequest,
    output_model=FlightSearchResult,
)
search_hotels_by_city = SchemaTool(
    travel_search.search_hotels_by_city,
    input_model=HotelSearchRequest,
    output_model=HotelSearchResult,
)
get_daily_weather_forecast = SchemaTool(
    travel_search.get_daily_weather_forecast,
    input_model=WeatherRequest,
    output_model=WeatherForecast,
)
get_current_trip_summary = SchemaTool(
    trip.get_current_trip_summary, output_model=TripSummary
)

# ------------------------------------------------- state-writing (low risk)
record_trip_request = SchemaTool(
    trip.record_trip_request, input_model=TripRequest, output_model=TripRequestResult
)
record_traveler_preference = SchemaTool(
    trip.record_traveler_preference,
    input_model=PreferenceRequest,
    output_model=PreferenceResult,
)

# ------------------------------- human-in-the-loop gated (real side effects)
hold_flight_reservation_tool = SchemaTool(
    booking.hold_flight_reservation,
    input_model=BookingRequest,
    output_model=BookingConfirmation,
    require_confirmation=True,
)
confirm_hotel_booking_tool = SchemaTool(
    booking.confirm_hotel_booking,
    input_model=BookingRequest,
    output_model=BookingConfirmation,
    require_confirmation=True,
)
add_trip_to_google_calendar_tool = SchemaTool(
    calendar.add_trip_to_google_calendar,
    output_model=CalendarEventResult,
    require_confirmation=True,
)

ALL_TOOLS = [
    list_supported_destinations,
    search_round_trip_flights,
    search_hotels_by_city,
    get_daily_weather_forecast,
    get_current_trip_summary,
    record_trip_request,
    record_traveler_preference,
    hold_flight_reservation_tool,
    confirm_hotel_booking_tool,
    add_trip_to_google_calendar_tool,
]
CONFIRMATION_REQUIRED_TOOLS = frozenset(
    t.name for t in ALL_TOOLS if t._require_confirmation
)

__all__ = [
    "ALL_TOOLS",
    "CONFIRMATION_REQUIRED_TOOLS",
    "add_trip_to_google_calendar_tool",
    "confirm_hotel_booking_tool",
    "get_current_trip_summary",
    "get_daily_weather_forecast",
    "hold_flight_reservation_tool",
    "list_supported_destinations",
    "record_traveler_preference",
    "record_trip_request",
    "search_hotels_by_city",
    "search_round_trip_flights",
]
