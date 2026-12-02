"""Model routing: pick the right model for each job.

* ``FAST_MODEL`` (Flash): routing, slot-filling, searches, summaries - low
  latency and cost, called many times per conversation.
* ``PLANNING_MODEL`` (Pro): multi-day itinerary drafting, self-critique and
  refinement - deeper reasoning, called once or twice per itinerary.
"""

from __future__ import annotations

import functools

from google.adk.models import Gemini
from google.genai import types

from app import config

_RETRY = types.HttpRetryOptions(attempts=3)


@functools.cache
def fast_model() -> Gemini:
    """Low-latency model for coordination, search and summarization."""
    return Gemini(model=config.FAST_MODEL, retry_options=_RETRY)


@functools.cache
def planning_model() -> Gemini:
    """High-reasoning model for itinerary planning and critique."""
    return Gemini(model=config.PLANNING_MODEL, retry_options=_RETRY)


DETERMINISTIC = types.GenerateContentConfig(temperature=0.1)
CREATIVE = types.GenerateContentConfig(temperature=0.7)
