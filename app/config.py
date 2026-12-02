"""Runtime configuration and secret access.

No credentials live in code or in the repository. Secrets are resolved in this
order:

1. An environment variable injected by the platform from **Secret Manager**
   (Agent Runtime: ``agents-cli deploy --set-secrets ENV=secret:version``).
2. A direct **Secret Manager** lookup using Application Default Credentials,
   given the secret's resource name in ``<NAME>_SECRET`` (local development).
"""

from __future__ import annotations

import functools
import logging
import os

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Model routing: Flash for fast/cheap turns, Pro for deep planning & critique.
# Override via .env (verify availability with client.models.list()).
# --------------------------------------------------------------------------- #
FAST_MODEL = os.environ.get("FAST_MODEL", "gemini-3.8-flash")
PLANNING_MODEL = os.environ.get("PLANNING_MODEL", "gemini-3.8-pro")

APP_NAME = "app"
CALENDAR_AUTH_ID = os.environ.get("CALENDAR_AUTH_ID", "travel-calendar-auth")
CALENDAR_OAUTH_CLIENT_ID = os.environ.get("CALENDAR_OAUTH_CLIENT_ID", "")
MODEL_ARMOR_TEMPLATE = os.environ.get(
    "MODEL_ARMOR_TEMPLATE", ""
)  # projects/p/locations/l/templates/t


class SecretNotConfiguredError(RuntimeError):
    """Raised when a secret is neither injected nor resolvable in Secret Manager."""


@functools.cache
def get_secret(name: str) -> str:
    """Returns a secret value from an injected env var or Secret Manager.

    Args:
        name: Logical secret name, e.g. ``CALENDAR_OAUTH_CLIENT_SECRET``. The env
            var ``name`` holds an injected value; ``{name}_SECRET`` may hold a
            Secret Manager resource name
            (``projects/<p>/secrets/<s>/versions/<v>``).

    Returns:
        The secret payload as a string.

    Raises:
        SecretNotConfiguredError: If neither source is configured.
    """
    if value := os.environ.get(name):
        return value
    resource = os.environ.get(f"{name}_SECRET")
    if not resource:
        raise SecretNotConfiguredError(
            f"{name} is not configured. Set {name}_SECRET to a Secret Manager "
            "resource name or deploy with --set-secrets."
        )
    from google.cloud import secretmanager

    client = secretmanager.SecretManagerServiceClient()
    payload = client.access_secret_version(name=resource).payload.data.decode("utf-8")
    logger.info(
        "secret_loaded",
        extra={"json_fields": {"secret": name, "source": "secret_manager"}},
    )
    return payload
