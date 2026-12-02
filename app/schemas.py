"""Strict input/output schemas for every Travel Concierge tool.

Every tool validates its arguments against a ``*Request`` model before doing any
work and returns a ``*Result`` model (serialized with ``model_dump``). This gives
the LLM a precise contract (field constraints show up in the JSON schema) and lets
us return *guided* validation errors instead of crashing (see ``tools/_errors.py``).
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

IATA_PATTERN = r"^[A-Z]{3}$"


class StrictModel(BaseModel):
    """Base model: unknown fields are rejected and strings are trimmed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CabinClass(StrEnum):
    ECONOMY = "economy"
    PREMIUM_ECONOMY = "premium_economy"
    BUSINESS = "business"


class PreferenceType(StrEnum):
    DIETARY = "dietary"
    SEAT = "seat"
    HOTEL_STYLE = "hotel_style"
    BUDGET_STYLE = "budget_style"
    ACCESSIBILITY = "accessibility"
    INTERESTS = "interests"
    HOME_AIRPORT = "home_airport"


# --------------------------------------------------------------------------- #
# Trip request (captured by the coordinator, read by every specialist)
# --------------------------------------------------------------------------- #
class TripRequest(StrictModel):
    """The traveler's trip brief, stored in session state under ``trip_request``."""

    origin_airport: str = Field(pattern=IATA_PATTERN, description="IATA code, e.g. SFO")
    destination_city_code: str = Field(
        pattern=IATA_PATTERN, description="IATA city/airport code, e.g. LIS"
    )
    departure_date: dt.date
    return_date: dt.date
    travelers: int = Field(ge=1, le=9)
    total_budget_usd: float = Field(gt=0, le=100_000)
    interests: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _check_dates(self) -> TripRequest:
        if self.return_date <= self.departure_date:
            raise ValueError("return_date must be after departure_date")
        if self.departure_date < dt.date.today():
            raise ValueError("departure_date must not be in the past")
        if (self.return_date - self.departure_date).days > 30:
            raise ValueError("trips longer than 30 nights are not supported")
        return self

    @property
    def nights(self) -> int:
        return (self.return_date - self.departure_date).days


class TripRequestResult(StrictModel):
    status: Literal["success"] = "success"
    trip_request: TripRequest
    nights: int
    message: str


# --------------------------------------------------------------------------- #
# Flights
# --------------------------------------------------------------------------- #
class FlightSearchRequest(StrictModel):
    origin_airport: str = Field(pattern=IATA_PATTERN)
    destination_airport: str = Field(pattern=IATA_PATTERN)
    departure_date: dt.date
    return_date: dt.date
    adults: int = Field(default=1, ge=1, le=9)
    max_total_price_usd: float | None = Field(default=None, gt=0)
    cabin_class: CabinClass = CabinClass.ECONOMY

    @field_validator("origin_airport", "destination_airport", mode="before")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check(self) -> FlightSearchRequest:
        if self.origin_airport == self.destination_airport:
            raise ValueError("origin_airport and destination_airport must differ")
        if self.return_date <= self.departure_date:
            raise ValueError("return_date must be after departure_date")
        return self


class FlightOffer(StrictModel):
    offer_id: str
    airline: str
    flight_numbers: list[str]
    outbound_departure: str
    return_departure: str
    stops: int = Field(ge=0)
    cabin_class: CabinClass
    total_price_usd: float = Field(gt=0)
    refundable: bool


class FlightSearchResult(StrictModel):
    status: Literal["success"] = "success"
    query: FlightSearchRequest
    offers: list[FlightOffer]
    message: str


# --------------------------------------------------------------------------- #
# Hotels
# --------------------------------------------------------------------------- #
class HotelSearchRequest(StrictModel):
    city_code: str = Field(pattern=IATA_PATTERN)
    check_in_date: dt.date
    check_out_date: dt.date
    guests: int = Field(default=1, ge=1, le=9)
    max_nightly_rate_usd: float | None = Field(default=None, gt=0)
    min_star_rating: float = Field(default=0, ge=0, le=5)

    @field_validator("city_code", mode="before")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check(self) -> HotelSearchRequest:
        if self.check_out_date <= self.check_in_date:
            raise ValueError("check_out_date must be after check_in_date")
        return self


class HotelOffer(StrictModel):
    offer_id: str
    name: str
    neighborhood: str
    star_rating: float = Field(ge=0, le=5)
    nightly_rate_usd: float = Field(gt=0)
    total_price_usd: float = Field(gt=0)
    amenities: list[str]
    free_cancellation: bool


class HotelSearchResult(StrictModel):
    status: Literal["success"] = "success"
    query: HotelSearchRequest
    offers: list[HotelOffer]
    message: str


# --------------------------------------------------------------------------- #
# Weather & destinations
# --------------------------------------------------------------------------- #
class WeatherRequest(StrictModel):
    city_code: str = Field(pattern=IATA_PATTERN)
    date: dt.date

    @field_validator("city_code", mode="before")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper() if isinstance(value, str) else value


class WeatherForecast(StrictModel):
    status: Literal["success"] = "success"
    city_code: str
    city_name: str
    date: dt.date
    condition: str
    high_c: float
    low_c: float
    precipitation_chance_pct: int = Field(ge=0, le=100)
    source: Literal["climatology_mock"] = "climatology_mock"


class Destination(StrictModel):
    city_code: str
    city_name: str
    country: str
    highlights: list[str]


class DestinationList(StrictModel):
    status: Literal["success"] = "success"
    destinations: list[Destination]


# --------------------------------------------------------------------------- #
# Preferences, bookings, calendar
# --------------------------------------------------------------------------- #
class PreferenceRequest(StrictModel):
    preference_type: PreferenceType
    value: str = Field(min_length=1, max_length=200)


class PreferenceResult(StrictModel):
    status: Literal["success"] = "success"
    preference_type: PreferenceType
    value: str
    message: str


class BookingRequest(StrictModel):
    offer_id: str = Field(pattern=r"^(FL|HT)-[A-Z0-9-]{4,40}$")


class BookingConfirmation(StrictModel):
    status: Literal["success"] = "success"
    booking_type: Literal["flight_hold", "hotel_booking"]
    confirmation_code: str
    offer_id: str
    total_price_usd: float
    is_mock: Literal[True] = True
    message: str


class TripSummary(StrictModel):
    status: Literal["success"] = "success"
    trip_request: TripRequest | None
    preferences: dict[str, str]
    bookings: list[BookingConfirmation]
    booked_total_usd: float
    remaining_budget_usd: float | None


class CalendarEventResult(StrictModel):
    status: Literal["success", "pending"]
    event_ids: list[str] = Field(default_factory=list)
    html_links: list[str] = Field(default_factory=list)
    message: str


# --------------------------------------------------------------------------- #
# Itinerary (structured output of the planning pipeline)
# --------------------------------------------------------------------------- #
class ItineraryDay(StrictModel):
    day_number: int = Field(ge=1)
    date: dt.date
    morning: str
    afternoon: str
    evening: str
    weather_note: str


class Itinerary(StrictModel):
    destination: str
    days: list[ItineraryDay] = Field(min_length=1, max_length=30)
    estimated_activities_cost_usd: float = Field(ge=0)
    tips: list[str] = Field(default_factory=list, max_length=8)


class ItineraryCritique(StrictModel):
    """Self-evaluation verdict produced by the itinerary critic."""

    approved: bool
    score: int = Field(ge=1, le=5)
    issues: list[str] = Field(default_factory=list)
