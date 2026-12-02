"""Search tools: flights, hotels, weather and the destination catalogue.

All tools validate inputs with a strict pydantic ``*Request`` model, return a
``*Result`` model on success and a guided ``ToolError`` on failure.
"""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from app.data import mock_travel
from app.schemas import (
    Destination,
    DestinationList,
    FlightOffer,
    FlightSearchRequest,
    FlightSearchResult,
    HotelOffer,
    HotelSearchRequest,
    HotelSearchResult,
    WeatherForecast,
    WeatherRequest,
)
from app.tools._errors import ErrorCode, guided_tool, tool_error

OFFER_CACHE_KEY = "offer_cache"  # prefix; one key per offer type (see below)


def _cache_key(offer_id: str) -> str:
    """Flights and hotels use separate state keys so the ParallelAgent's flight and
    hotel scouts never overwrite each other's cache."""
    return f"{OFFER_CACHE_KEY}_{'flights' if offer_id.startswith('FL-') else 'hotels'}"


def get_cached_offer(state: Any, offer_id: str) -> dict | None:
    """Returns an offer previously returned by a search in this session."""
    return (state.get(_cache_key(offer_id)) or {}).get(offer_id)


def _cache_offers(tool_context: ToolContext | None, offers: list[dict]) -> None:
    """Remembers offers in session state so bookings can be validated later."""
    if tool_context is None or not offers:
        return
    key = _cache_key(offers[0]["offer_id"])
    cache = dict(tool_context.state.get(key) or {})
    cache.update({o["offer_id"]: o for o in offers})
    tool_context.state[key] = cache


@guided_tool
def list_supported_destinations() -> dict[str, Any]:
    """Lists every destination city the concierge can search, with highlights.

    Use this when the user is undecided, when you need a valid 3-letter city code,
    or after a tool returns UNSUPPORTED_DESTINATION.

    Returns:
        A DestinationList: ``{"status": "success", "destinations": [{city_code,
        city_name, country, highlights}]}``.
    """
    destinations = [
        Destination(
            city_code=code,
            city_name=info["name"],
            country=info["country"],
            highlights=info["highlights"],
        )
        for code, info in mock_travel.CITIES.items()
    ]
    return DestinationList(destinations=destinations).model_dump(mode="json")


@guided_tool
def search_round_trip_flights(
    origin_airport: str,
    destination_airport: str,
    departure_date: str,
    return_date: str,
    adults: int = 1,
    max_total_price_usd: float | None = None,
    cabin_class: str = "economy",
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Searches round-trip flight offers between two airports (mock inventory).

    Args:
        origin_airport: 3-letter IATA code the traveler departs from, e.g. "SFO".
        destination_airport: 3-letter IATA city/airport code, e.g. "LIS". Must be
            one of list_supported_destinations().
        departure_date: Outbound date in ISO format YYYY-MM-DD.
        return_date: Return date in ISO format YYYY-MM-DD; must be after
            departure_date.
        adults: Number of adult passengers, 1-9. Prices are for all passengers.
        max_total_price_usd: Optional cap on the total price for all passengers.
        cabin_class: One of "economy", "premium_economy", "business".

    Returns:
        A FlightSearchResult with up to 4 offers sorted by price (each has an
        ``offer_id`` you can pass to hold_flight_reservation), or a ToolError with
        a ``recovery_hint`` (e.g. NO_RESULTS when every offer exceeds the cap).
    """
    request = FlightSearchRequest(
        origin_airport=origin_airport,
        destination_airport=destination_airport,
        departure_date=departure_date,
        return_date=return_date,
        adults=adults,
        max_total_price_usd=max_total_price_usd,
        cabin_class=cabin_class,
    )
    if not mock_travel.airport_exists(request.origin_airport):
        return tool_error(
            ErrorCode.NOT_FOUND,
            f"Unknown origin airport {request.origin_airport}.",
            "Ask the user which nearby major airport they fly from (e.g. SFO, JFK, "
            "LHR) and retry with that 3-letter code.",
            known_origins=sorted(mock_travel.ORIGIN_AIRPORTS),
        )
    if not mock_travel.city_exists(request.destination_airport):
        return tool_error(
            ErrorCode.UNSUPPORTED_DESTINATION,
            f"{request.destination_airport} is not in the concierge catalogue.",
            "Call list_supported_destinations and suggest the closest match to the user.",
        )
    raw = mock_travel.generate_flights(
        request.origin_airport,
        request.destination_airport,
        request.departure_date,
        request.return_date,
        request.adults,
        request.cabin_class.value,
    )
    offers = [FlightOffer(**o) for o in raw]
    if request.max_total_price_usd is not None:
        within = [o for o in offers if o.total_price_usd <= request.max_total_price_usd]
        if not within:
            cheapest = offers[0].total_price_usd
            return tool_error(
                ErrorCode.NO_RESULTS,
                f"No flights at or under ${request.max_total_price_usd:,.0f}; the "
                f"cheapest is ${cheapest:,.0f}.",
                "Tell the user the cheapest available price and ask whether to raise "
                "the budget, shift dates by a few days, or change cabin class.",
                cheapest_price_usd=cheapest,
            )
        offers = within
    _cache_offers(tool_context, [o.model_dump(mode="json") for o in offers])
    return FlightSearchResult(
        query=request,
        offers=offers,
        message=f"Found {len(offers)} round-trip offers (mock inventory, prices in USD).",
    ).model_dump(mode="json")


@guided_tool
def search_hotels_by_city(
    city_code: str,
    check_in_date: str,
    check_out_date: str,
    guests: int = 1,
    max_nightly_rate_usd: float | None = None,
    min_star_rating: float = 0,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Searches hotel offers in a destination city for the given stay (mock inventory).

    Args:
        city_code: 3-letter city code from list_supported_destinations(), e.g. "LIS".
        check_in_date: Check-in date, ISO YYYY-MM-DD.
        check_out_date: Check-out date, ISO YYYY-MM-DD; must be after check-in.
        guests: Number of guests sharing the room, 1-9.
        max_nightly_rate_usd: Optional maximum nightly rate in USD.
        min_star_rating: Optional minimum star rating between 0 and 5.

    Returns:
        A HotelSearchResult with offers sorted by nightly rate (each has an
        ``offer_id`` for confirm_hotel_booking and a ``total_price_usd`` for the
        whole stay), or a ToolError with a ``recovery_hint``.
    """
    request = HotelSearchRequest(
        city_code=city_code,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        guests=guests,
        max_nightly_rate_usd=max_nightly_rate_usd,
        min_star_rating=min_star_rating,
    )
    if not mock_travel.city_exists(request.city_code):
        return tool_error(
            ErrorCode.UNSUPPORTED_DESTINATION,
            f"{request.city_code} is not in the concierge catalogue.",
            "Call list_supported_destinations and offer the user a supported city.",
        )
    offers = [
        HotelOffer(**o)
        for o in mock_travel.generate_hotels(
            request.city_code,
            request.check_in_date,
            request.check_out_date,
            request.guests,
        )
    ]
    filtered = [
        o
        for o in offers
        if o.star_rating >= request.min_star_rating
        and (
            request.max_nightly_rate_usd is None
            or o.nightly_rate_usd <= request.max_nightly_rate_usd
        )
    ]
    if not filtered:
        return tool_error(
            ErrorCode.NO_RESULTS,
            "No hotels match the rate/star filters.",
            "Tell the user the cheapest option and ask whether to relax the nightly "
            "rate cap or the minimum star rating.",
            cheapest_nightly_rate_usd=offers[0].nightly_rate_usd,
            highest_star_rating=max(o.star_rating for o in offers),
        )
    _cache_offers(tool_context, [o.model_dump(mode="json") for o in filtered])
    return HotelSearchResult(
        query=request,
        offers=filtered,
        message=f"Found {len(filtered)} hotels (mock inventory, prices in USD).",
    ).model_dump(mode="json")


@guided_tool
def get_daily_weather_forecast(city_code: str, date: str) -> dict[str, Any]:
    """Returns the expected weather for a destination city on one date.

    Values are climatology-based estimates (typical weather for that month), which
    is appropriate for trips planned weeks or months ahead.

    Args:
        city_code: 3-letter city code from list_supported_destinations(), e.g. "LIS".
        date: The day of interest, ISO YYYY-MM-DD.

    Returns:
        A WeatherForecast (condition, high_c, low_c, precipitation_chance_pct), or a
        ToolError with a ``recovery_hint``.
    """
    request = WeatherRequest(city_code=city_code, date=date)
    if not mock_travel.city_exists(request.city_code):
        return tool_error(
            ErrorCode.UNSUPPORTED_DESTINATION,
            f"No weather data for {request.city_code}.",
            "Call list_supported_destinations for valid city codes.",
        )
    return WeatherForecast(
        city_code=request.city_code,
        city_name=mock_travel.CITIES[request.city_code]["name"],
        date=request.date,
        **mock_travel.climatology(request.city_code, request.date),
    ).model_dump(mode="json")
