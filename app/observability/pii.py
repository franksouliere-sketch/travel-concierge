"""PII redaction for logs and memory.

Two modes (``PII_REDACTION_MODE``):

* ``dlp``   - Google Cloud Sensitive Data Protection (DLP) ``content:deidentify``
              (REST) replaces findings with ``[INFO_TYPE]``. Regex runs afterwards as a
              safety net, and is used alone if the DLP call fails.
* ``regex`` - local, offline patterns (default for local dev and unit tests).

Used by the observability plugin (before anything is logged) and by the memory
pipeline (before a session is sent to Memory Bank).
"""

from __future__ import annotations

import functools
import logging
import os
import re
from typing import Any

logger = logging.getLogger(__name__)

DLP_INFO_TYPES = [
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD_NUMBER",
    "PASSPORT",
    "US_SOCIAL_SECURITY_NUMBER",
    "IBAN_CODE",
    "STREET_ADDRESS",
    "DATE_OF_BIRTH",
]

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL_ADDRESS", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("CREDIT_CARD_NUMBER", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("US_SOCIAL_SECURITY_NUMBER", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("IBAN_CODE", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}\b")),
    (
        "PASSPORT",
        re.compile(
            r"(?i)\bpassport(?:\s*(?:no\.?|number|#))?\s*[:#]?\s*[A-Z0-9]{6,9}\b"
        ),
    ),
    ("PHONE_NUMBER", re.compile(r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)")),
]


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def redact_regex(text: str) -> str:
    """Offline redaction using conservative regular expressions."""
    if not text:
        return text

    def _card(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        return "[CREDIT_CARD_NUMBER]" if _luhn_ok(digits) else match.group(0)

    for info_type, pattern in _PATTERNS:
        if info_type == "CREDIT_CARD_NUMBER":
            text = pattern.sub(_card, text)
        else:
            text = pattern.sub(f"[{info_type}]", text)
    return text


@functools.cache
def _dlp_session() -> Any:
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    creds, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    return AuthorizedSession(creds)


def redact_dlp(text: str, project_id: str) -> str:
    """Redacts with Cloud DLP ``content:deidentify`` (replace with info type)."""
    response = _dlp_session().post(
        f"https://dlp.googleapis.com/v2/projects/{project_id}/locations/global/content:deidentify",
        json={
            "inspectConfig": {
                "infoTypes": [{"name": t} for t in DLP_INFO_TYPES],
                "minLikelihood": "POSSIBLE",
            },
            "deidentifyConfig": {
                "infoTypeTransformations": {
                    "transformations": [
                        {"primitiveTransformation": {"replaceWithInfoTypeConfig": {}}}
                    ]
                }
            },
            "item": {"value": text},
        },
        timeout=5,
    )
    response.raise_for_status()
    return response.json()["item"]["value"]


def redact(text: str | None) -> str | None:
    """Redacts PII from ``text`` using the configured mode (never raises)."""
    if not text:
        return text
    mode = os.environ.get("PII_REDACTION_MODE", "regex").lower()
    if mode == "dlp" and (project := os.environ.get("GOOGLE_CLOUD_PROJECT")):
        try:
            return redact_regex(redact_dlp(text, project))
        except Exception as exc:  # DLP unavailable -> fall back, but say so.
            logger.warning(
                "dlp_redaction_failed_fallback_regex: %s", type(exc).__name__
            )
    return redact_regex(text)


def redact_obj(value: Any, _depth: int = 0) -> Any:
    """Recursively redacts strings inside dicts/lists (for tool args/results)."""
    if _depth > 6:
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_obj(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_obj(v, _depth + 1) for v in value]
    return value
