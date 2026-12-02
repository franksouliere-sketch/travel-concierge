"""High-stakes (mock) booking tools. Each requires explicit human confirmation.

The functions are wrapped in ``FunctionTool(..., require_confirmation=True)`` in
``app/tools/__init__.py``: ADK pauses the run and asks the user to approve the
exact call (tool name + arguments) before the function body ever executes. The
guardrails plugin additionally blocks bookings that would exceed the trip budget.
"""

from __future__ import annotations

import hashlib
from typing import Any

from google.adk.tools import ToolContext

from app.schemas import BookingConfirmation, BookingRequest
from app.tools._errors import ErrorCode, guided_tool, tool_error
from app.tools.travel_search import get_cached_offer
from app.tools.trip import BOOKINGS_KEY


def _confirmation_code(offer_id: str, session_id: str) -> str:
    return (
        "TC"
        + hashlib.sha256(f"{offer_id}|{session_id}".encode()).hexdigest()[:8].upper()
    )


def _book(
    offer_id: str,
    expected_prefix: str,
    booking_type: str,
    tool_context: ToolContext | None,
) -> dict[str, Any]:
    request = BookingRequest(offer_id=offer_id.strip().upper())
    if not request.offer_id.startswith(expected_prefix):
        return tool_error(
            ErrorCode.INVALID_ARGUMENT,
            f"{request.offer_id} is not a {booking_type.replace('_', ' ')} offer id.",
            f"Use an offer_id starting with '{expected_prefix}' from the latest search results.",
        )
    state = tool_context.state if tool_context is not None else {}
    offer = get_cached_offer(state, request.offer_id)
    if offer is None:
        return tool_error(
            ErrorCode.NOT_FOUND,
            f"Offer {request.offer_id} was not found in this conversation's search results.",
            "Run the search again (offers are only bookable from the current session) "
            "and use one of the returned offer_ids.",
        )
    bookings = list(state.get(BOOKINGS_KEY) or [])
    if any(b["offer_id"] == request.offer_id for b in bookings):
        return tool_error(
            ErrorCode.INVALID_ARGUMENT,
            f"{request.offer_id} is already booked.",
            "Tell the user it is already confirmed; do not book it twice.",
        )
    session_id = getattr(getattr(tool_context, "session", None), "id", "local")
    confirmation = BookingConfirmation(
        booking_type=booking_type,
        confirmation_code=_confirmation_code(request.offer_id, session_id),
        offer_id=request.offer_id,
        total_price_usd=offer["total_price_usd"],
        message="MOCK booking confirmed - no payment was taken.",
    )
    bookings.append(confirmation.model_dump(mode="json"))
    if tool_context is not None:
        tool_context.state[BOOKINGS_KEY] = bookings
    return confirmation.model_dump(mode="json")


@guided_tool
def hold_flight_reservation(
    offer_id: str, tool_context: ToolContext | None = None
) -> dict[str, Any]:
    """Places a (mock) hold on a flight offer. Requires the user's explicit approval.

    Only call after the user has chosen a specific flight. The system will show
    the user a confirmation prompt before the hold is placed.

    Args:
        offer_id: The ``offer_id`` (starts with "FL-") from search_round_trip_flights.

    Returns:
        A BookingConfirmation with a mock ``confirmation_code``, or a ToolError
        (e.g. NOT_FOUND if the offer was not returned by a search in this session).
    """
    return _book(offer_id, "FL-", "flight_hold", tool_context)


@guided_tool
def confirm_hotel_booking(
    offer_id: str, tool_context: ToolContext | None = None
) -> dict[str, Any]:
    """Books a (mock) hotel offer. Requires the user's explicit approval.

    Only call after the user has chosen a specific hotel. The system will show the
    user a confirmation prompt before the booking is made.

    Args:
        offer_id: The ``offer_id`` (starts with "HT-") from search_hotels_by_city.

    Returns:
        A BookingConfirmation with a mock ``confirmation_code``, or a ToolError.
    """
    return _book(offer_id, "HT-", "hotel_booking", tool_context)
