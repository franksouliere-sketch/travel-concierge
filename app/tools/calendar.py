"""Google Calendar OAuth tool: puts the planned trip on the traveler's calendar.

OAuth pattern (same three stages as the Drive Reader sample):

1. **Production (Gemini Enterprise)**: Gemini Enterprise runs the consent flow
   using the registered authorization resource and injects the access token into
   ``tool_context.state["temp:<CALENDAR_AUTH_ID>"]``.
2. **Local (ADK Web UI)**: the tool calls ``tool_context.request_credential`` and
   ADK runs the consent flow with the OAuth client configured here.
3. The exchanged credential is cached in session state for later calls.

The OAuth client secret is **never** stored in code or .env: it is read from
Secret Manager (or an env var injected from Secret Manager) via ``get_secret``.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any

from fastapi.openapi.models import OAuth2, OAuthFlowAuthorizationCode, OAuthFlows
from google.adk.auth.auth_credential import (
    AuthCredential,
    AuthCredentialTypes,
    OAuth2Auth,
)
from google.adk.auth.auth_tool import AuthConfig
from google.adk.tools import ToolContext
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from app import config
from app.data import mock_travel
from app.schemas import CalendarEventResult
from app.tools._errors import ErrorCode, guided_tool, tool_error
from app.tools.trip import BOOKINGS_KEY, load_trip_request

logger = logging.getLogger(__name__)

CALENDAR_SCOPES = {
    "https://www.googleapis.com/auth/calendar.events": "Create events on your Google Calendar",
}
TOKEN_CACHE_KEY = config.CALENDAR_AUTH_ID
CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def calendar_auth_config() -> AuthConfig:
    """OAuth config used by the local ADK Web UI consent flow."""
    try:
        client_secret = config.get_secret("CALENDAR_OAUTH_CLIENT_SECRET")
    except config.SecretNotConfiguredError:
        client_secret = ""  # Gemini Enterprise injects tokens; secret not needed there.
    return AuthConfig(
        auth_scheme=OAuth2(
            flows=OAuthFlows(
                authorizationCode=OAuthFlowAuthorizationCode(
                    authorizationUrl="https://accounts.google.com/o/oauth2/auth",
                    tokenUrl="https://oauth2.googleapis.com/token",
                    scopes=CALENDAR_SCOPES,
                )
            )
        ),
        raw_auth_credential=AuthCredential(
            auth_type=AuthCredentialTypes.OAUTH2,
            oauth2=OAuth2Auth(
                client_id=config.CALENDAR_OAUTH_CLIENT_ID, client_secret=client_secret
            ),
        ),
    )


def negotiate_calendar_creds(tool_context: ToolContext) -> Credentials | None:
    """Resolves Calendar credentials (injected token, cached creds, or new consent)."""
    cached = tool_context.state.get(TOKEN_CACHE_KEY) or tool_context.state.get(
        f"temp:{TOKEN_CACHE_KEY}"
    )
    if isinstance(cached, str):  # Gemini Enterprise injected raw access token
        return Credentials(token=cached)
    if isinstance(cached, dict):
        creds = Credentials.from_authorized_user_info(cached, list(CALENDAR_SCOPES))
        if creds.valid:
            return creds
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            tool_context.state[TOKEN_CACHE_KEY] = json.loads(creds.to_json())
            return creds

    auth_config = calendar_auth_config()
    if exchanged := tool_context.get_auth_response(auth_config):
        oauth = exchanged.oauth2
        creds = Credentials(
            token=oauth.access_token,
            refresh_token=oauth.refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=config.CALENDAR_OAUTH_CLIENT_ID,
            client_secret=auth_config.raw_auth_credential.oauth2.client_secret,
            scopes=list(CALENDAR_SCOPES),
        )
        tool_context.state[TOKEN_CACHE_KEY] = json.loads(creds.to_json())
        return creds

    tool_context.request_credential(auth_config)
    return None


def build_trip_events(state: Any) -> list[dict]:
    """Builds Calendar event bodies (trip block + flights) from session state."""
    trip = load_trip_request(state)
    city = mock_travel.CITIES[trip.destination_city_code]["name"]
    events = [
        {
            "summary": f"Trip to {city}",
            "description": "Planned with Travel Concierge (mock bookings).",
            "start": {"date": trip.departure_date.isoformat()},
            "end": {"date": (trip.return_date + dt.timedelta(days=1)).isoformat()},
            "transparency": "transparent",
        }
    ]
    for booking in state.get(BOOKINGS_KEY) or []:
        events.append(
            {
                "summary": f"{booking['booking_type'].replace('_', ' ').title()} "
                f"{booking['confirmation_code']}",
                "description": f"Offer {booking['offer_id']} - ${booking['total_price_usd']:,.2f} (mock)",
                "start": {"date": trip.departure_date.isoformat()},
                "end": {
                    "date": (trip.departure_date + dt.timedelta(days=1)).isoformat()
                },
            }
        )
    return events


@guided_tool
def add_trip_to_google_calendar(tool_context: ToolContext) -> dict[str, Any]:
    """Adds the current trip (dates and mock booking confirmations) to the user's Google Calendar.

    Requires the user's approval (confirmation prompt) and Google OAuth consent
    for the calendar.events scope. Call only when the user asks to add the trip
    to their calendar and a trip brief exists.

    Returns:
        A CalendarEventResult with created ``event_ids``/``html_links``; status
        "pending" while the user completes OAuth consent; or a ToolError.
    """
    if load_trip_request(tool_context.state) is None:
        return tool_error(
            ErrorCode.MISSING_TRIP_REQUEST,
            "There is no trip to add yet.",
            "Collect the trip brief and call record_trip_request first.",
        )
    creds = negotiate_calendar_creds(tool_context)
    if creds is None:
        return CalendarEventResult(
            status="pending",
            message="Waiting for the user to authorize Google Calendar access.",
        ).model_dump(mode="json")

    from google.auth.transport.requests import AuthorizedSession

    session = AuthorizedSession(creds)
    created: list[dict] = []
    for body in build_trip_events(tool_context.state):
        response = session.post(CALENDAR_EVENTS_URL, json=body, timeout=10)
        if response.status_code in (401, 403):
            tool_context.state[TOKEN_CACHE_KEY] = None
            return tool_error(
                ErrorCode.AUTH_REQUIRED,
                "Google Calendar rejected the credentials.",
                "Ask the user to re-authorize Calendar access, then call this tool again.",
            )
        if response.status_code >= 300:
            return tool_error(
                ErrorCode.UPSTREAM_ERROR,
                f"Google Calendar API error {response.status_code}.",
                "Tell the user the calendar could not be updated right now and offer to retry later.",
                events_created_before_error=len(created),
            )
        created.append(response.json())
    return CalendarEventResult(
        status="success",
        event_ids=[e["id"] for e in created],
        html_links=[e.get("htmlLink", "") for e in created],
        message=f"Added {len(created)} event(s) to the primary calendar.",
    ).model_dump(mode="json")
