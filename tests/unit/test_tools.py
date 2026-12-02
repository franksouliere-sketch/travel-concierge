"""Tool & interface design: schemas, guided errors, docstrings, naming."""

from __future__ import annotations

import inspect
import re

import pytest

from app.tools import ALL_TOOLS, CONFIRMATION_REQUIRED_TOOLS
from app.tools._errors import ErrorCode, guided_tool
from app.tools.booking import hold_flight_reservation
from app.tools.travel_search import (
    get_daily_weather_forecast,
    list_supported_destinations,
    search_hotels_by_city,
    search_round_trip_flights,
)
from app.tools.trip import get_current_trip_summary, record_trip_request


class FakeToolContext:
    def __init__(self, state: dict | None = None) -> None:
        self.state = state if state is not None else {}


# ----------------------------------------------------------------- docstrings
@pytest.mark.parametrize("tool", ALL_TOOLS, ids=lambda t: t.name)
def test_every_tool_documents_purpose_args_and_returns(tool):
    func = tool.func
    doc = inspect.getdoc(func) or ""
    assert len(doc.splitlines()[0]) > 20, "first line must describe the purpose"
    params = [p for p in inspect.signature(func).parameters if p != "tool_context"]
    if params:
        assert "Args:" in doc
        for name in params:
            assert re.search(rf"^\s+{name}:", doc, re.M), (
                f"{func.__name__} lacks docs for {name}"
            )
    assert "Returns:" in doc


@pytest.mark.parametrize("tool", ALL_TOOLS, ids=lambda t: t.name)
def test_tool_names_are_specific_verb_object(tool):
    assert re.fullmatch(r"[a-z]+(_[a-z]+){2,}", tool.name), tool.name
    assert tool.name.split("_")[0] in {
        "list",
        "search",
        "get",
        "record",
        "hold",
        "confirm",
        "add",
    }


# -------------------------------------------------------------------- schemas
@pytest.mark.parametrize(
    "tool", [t for t in ALL_TOOLS if t.input_model], ids=lambda t: t.name
)
def test_declared_schema_matches_function_signature(tool):
    declaration = tool._get_declaration()
    schema_props = set(declaration.parameters_json_schema["properties"])
    func_params = {
        p for p in inspect.signature(tool.func).parameters if p != "tool_context"
    }
    assert schema_props == func_params
    assert declaration.parameters_json_schema["additionalProperties"] is False


def test_flight_schema_constrains_codes_and_enums():
    declaration = next(
        t for t in ALL_TOOLS if t.name == "search_round_trip_flights"
    )._get_declaration()
    props = declaration.parameters_json_schema["properties"]
    assert props["origin_airport"]["pattern"] == "^[A-Z]{3}$"
    assert set(props["cabin_class"]["enum"]) == {
        "economy",
        "premium_economy",
        "business",
    }
    assert props["adults"]["maximum"] == 9
    assert declaration.response_json_schema["properties"]["offers"]["type"] == "array"


def test_confirmation_required_for_side_effect_tools():
    assert {
        "hold_flight_reservation",
        "confirm_hotel_booking",
        "add_trip_to_google_calendar",
    } == set(CONFIRMATION_REQUIRED_TOOLS)


# ------------------------------------------------------- happy paths & errors
def test_search_flights_success_and_caches_offers(future_dates):
    ctx = FakeToolContext()
    result = search_round_trip_flights(
        "sfo", "LIS", *future_dates, adults=2, tool_context=ctx
    )
    assert result["status"] == "success"
    assert len(result["offers"]) == 4
    prices = [o["total_price_usd"] for o in result["offers"]]
    assert prices == sorted(prices)
    assert set(ctx.state["offer_cache_flights"]) == {
        o["offer_id"] for o in result["offers"]
    }


def test_search_flights_is_deterministic(future_dates):
    a = search_round_trip_flights("SFO", "LIS", *future_dates)
    b = search_round_trip_flights("SFO", "LIS", *future_dates)
    assert a == b


def test_invalid_dates_return_guided_validation_error(future_dates):
    depart, ret = future_dates
    result = search_round_trip_flights("SFO", "LIS", ret, depart)
    assert result["status"] == "error"
    assert result["error_code"] == ErrorCode.INVALID_ARGUMENT
    assert "recovery_hint" in result and "YYYY-MM-DD" in result["recovery_hint"]


def test_bad_airport_code_format_is_validation_error(future_dates):
    result = search_round_trip_flights("San Francisco", "LIS", *future_dates)
    assert result["error_code"] == ErrorCode.INVALID_ARGUMENT
    assert result["details"]["problems"][0]["field"] == "origin_airport"


def test_unsupported_destination_points_to_catalogue(future_dates):
    result = search_round_trip_flights("SFO", "SYD", *future_dates)
    assert result["error_code"] == ErrorCode.UNSUPPORTED_DESTINATION
    assert "list_supported_destinations" in result["recovery_hint"]


def test_price_cap_with_no_results_offers_next_step(future_dates):
    result = search_round_trip_flights(
        "SFO", "TYO", *future_dates, max_total_price_usd=10
    )
    assert result["error_code"] == ErrorCode.NO_RESULTS
    assert result["details"]["cheapest_price_usd"] > 10
    assert "ask whether" in result["recovery_hint"]


def test_hotel_filters_and_no_results(future_dates):
    ok = search_hotels_by_city("LIS", *future_dates, min_star_rating=4)
    assert ok["status"] == "success" and all(
        o["star_rating"] >= 4 for o in ok["offers"]
    )
    none = search_hotels_by_city("LIS", *future_dates, max_nightly_rate_usd=5)
    assert none["error_code"] == ErrorCode.NO_RESULTS


def test_weather_and_destinations(future_dates):
    weather = get_daily_weather_forecast("lis", future_dates[0])
    assert weather["status"] == "success" and weather["city_name"] == "Lisbon"
    assert len(list_supported_destinations()["destinations"]) >= 8


def test_trip_request_rejects_past_dates_with_hint():
    result = record_trip_request("SFO", "LIS", "2020-01-01", "2020-01-05", 1, 2000)
    assert result["error_code"] == ErrorCode.INVALID_ARGUMENT
    assert "past" in str(result["details"])


def test_booking_unknown_offer_is_not_found():
    result = hold_flight_reservation("FL-SFOLIS-0101-9", tool_context=FakeToolContext())
    assert result["error_code"] == ErrorCode.NOT_FOUND
    assert "search again" in result["recovery_hint"].lower()


def test_booking_flow_updates_summary(future_dates):
    ctx = FakeToolContext()
    record_trip_request(
        "SFO", "LIS", *future_dates, 2, 5000, ["food"], tool_context=ctx
    )
    offer = search_round_trip_flights(
        "SFO", "LIS", *future_dates, adults=2, tool_context=ctx
    )["offers"][0]
    confirmation = hold_flight_reservation(offer["offer_id"], tool_context=ctx)
    assert confirmation["status"] == "success" and confirmation["is_mock"] is True
    summary = get_current_trip_summary(tool_context=ctx)
    assert summary["booked_total_usd"] == offer["total_price_usd"]
    assert summary["remaining_budget_usd"] == round(5000 - offer["total_price_usd"], 2)
    again = hold_flight_reservation(offer["offer_id"], tool_context=ctx)
    assert again["status"] == "error"  # no double booking


def test_guided_tool_converts_unexpected_exceptions():
    @guided_tool
    def explode(x: int) -> dict:
        """Explodes for testing purposes only.

        Args:
            x: unused.

        Returns:
            Never.
        """
        raise RuntimeError("boom")

    result = explode(1)
    assert result["status"] == "error" and result["error_code"] == ErrorCode.INTERNAL
    assert "alternative" in result["recovery_hint"]
    assert inspect.signature(explode).parameters.keys() == {"x"}
