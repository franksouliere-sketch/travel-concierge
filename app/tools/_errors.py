"""Guided error handling for tools.

Tools never raise into the model. Instead they return a ``ToolError`` payload with
a machine-readable ``error_code`` and a ``recovery_hint`` that tells the LLM what
to do next (ask the user, fix an argument, call another tool first, ...).
"""

from __future__ import annotations

import functools
import inspect
import logging
from collections.abc import Callable
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)


class ErrorCode(StrEnum):
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    NOT_FOUND = "NOT_FOUND"
    UNSUPPORTED_DESTINATION = "UNSUPPORTED_DESTINATION"
    NO_RESULTS = "NO_RESULTS"
    MISSING_TRIP_REQUEST = "MISSING_TRIP_REQUEST"
    OVER_BUDGET = "OVER_BUDGET"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"
    INTERNAL = "INTERNAL"


class ToolError(BaseModel):
    status: Literal["error"] = "error"
    error_code: ErrorCode
    message: str
    recovery_hint: str
    details: dict[str, Any] | None = None


def tool_error(
    code: ErrorCode, message: str, recovery_hint: str, **details: Any
) -> dict[str, Any]:
    """Builds a serialized ``ToolError`` for returning to the model."""
    return ToolError(
        error_code=code,
        message=message,
        recovery_hint=recovery_hint,
        details=details or None,
    ).model_dump(mode="json")


def validation_error_to_tool_error(exc: ValidationError) -> dict[str, Any]:
    """Translates a pydantic ValidationError into actionable guidance."""
    problems = [
        {
            "field": ".".join(str(p) for p in err["loc"]) or "(request)",
            "problem": err["msg"],
        }
        for err in exc.errors(include_url=False)
    ]
    fields = ", ".join(p["field"] for p in problems)
    return tool_error(
        ErrorCode.INVALID_ARGUMENT,
        f"The tool arguments failed validation ({fields}).",
        "Fix the listed fields and call the tool again. Dates must be ISO "
        "YYYY-MM-DD, airport/city codes are 3 uppercase letters (call "
        "list_supported_destinations if unsure). If a value is unknown, ask the "
        "user for it instead of guessing.",
        problems=problems,
    )


def guided_tool(func: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator: converts any exception raised by a tool into a ``ToolError``.

    ``functools.wraps`` keeps the original signature and docstring, so ADK still
    builds the correct function declaration for the model.
    """

    def _handle(exc: Exception) -> dict[str, Any]:
        if isinstance(exc, ValidationError):
            return validation_error_to_tool_error(exc)
        logger.exception(
            "tool_unhandled_exception", extra={"json_fields": {"tool": func.__name__}}
        )
        return tool_error(
            ErrorCode.INTERNAL,
            f"{func.__name__} failed unexpectedly: {type(exc).__name__}.",
            "Apologize briefly, do not retry more than once, and offer the user an "
            "alternative (different dates/destination) or to try again later.",
        )

    if inspect.iscoroutinefunction(func):

        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await func(*args, **kwargs)
            except Exception as exc:
                return _handle(exc)

        return async_wrapper

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            return _handle(exc)

    return wrapper
