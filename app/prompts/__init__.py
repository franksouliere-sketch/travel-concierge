"""Prompt loading. Each agent gets the shared constitution + its role prompt."""

from __future__ import annotations

import functools
from pathlib import Path

_DIR = Path(__file__).parent


@functools.cache
def load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8")


def with_constitution(role_prompt: str) -> str:
    """Prefixes a role prompt with the shared constitution."""
    return f"{load('constitution')}\n\n---\n\n# Your role\n{role_prompt.strip()}\n"
