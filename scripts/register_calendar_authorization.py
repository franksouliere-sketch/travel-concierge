"""Registers the Google Calendar OAuth authorization with Gemini Enterprise.

Run once per project (re-running replaces the authorization):

    uv run python scripts/register_calendar_authorization.py

Reads configuration from the environment / .env:
  GOOGLE_CLOUD_PROJECT, CALENDAR_AUTH_ID, CALENDAR_OAUTH_CLIENT_ID,
  GEMINI_LOCATION (default "global"), and the client secret from Secret Manager
  via CALENDAR_OAUTH_CLIENT_SECRET_SECRET - the secret is never typed, printed
  or written to disk.
"""

from __future__ import annotations

import os
import sys
import urllib.parse

import google.auth
from dotenv import load_dotenv
from google.auth.transport.requests import AuthorizedSession

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv()

from app import config  # noqa: E402
from app.tools.calendar import CALENDAR_SCOPES  # noqa: E402

REDIRECT_URI = "https://vertexaisearch.cloud.google.com/oauth-redirect"


def main() -> int:
    project = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ.get("GEMINI_LOCATION", "global")
    auth_id = config.CALENDAR_AUTH_ID
    client_id = config.CALENDAR_OAUTH_CLIENT_ID
    client_secret = config.get_secret("CALENDAR_OAUTH_CLIENT_SECRET")
    if not client_id:
        print("CALENDAR_OAUTH_CLIENT_ID is not set", file=sys.stderr)
        return 1

    auth_uri = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "scope": " ".join(CALENDAR_SCOPES),
            "include_granted_scopes": "true",
            "response_type": "code",
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    endpoint = "eu" if location == "eu" else ("us" if location == "us" else "global")
    base = (
        f"https://{endpoint}-discoveryengine.googleapis.com/v1alpha/"
        f"projects/{project}/locations/{location}/authorizations"
    )
    name = f"projects/{project}/locations/{location}/authorizations/{auth_id}"
    body = {
        "name": name,
        "serverSideOauth2": {
            "clientId": client_id,
            "clientSecret": client_secret,
            "authorizationUri": auth_uri,
            "tokenUri": "https://oauth2.googleapis.com/token",
        },
    }
    creds, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    session = AuthorizedSession(creds)
    headers = {"X-Goog-User-Project": project}

    response = session.post(
        f"{base}?authorizationId={auth_id}", json=body, headers=headers
    )
    if response.status_code == 409:
        print(f"Authorization {auth_id} exists - replacing it.")
        session.delete(f"{base}/{auth_id}", headers=headers).raise_for_status()
        response = session.post(
            f"{base}?authorizationId={auth_id}", json=body, headers=headers
        )
    if response.status_code >= 300:
        print(
            f"Registration failed: {response.status_code} {response.text[:500]}",
            file=sys.stderr,
        )
        return 1
    print(f"Registered: {name}")
    print("Pass this to: agents-cli publish gemini --authorization-id", name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
