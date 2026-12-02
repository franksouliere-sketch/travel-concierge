"""FunctionTool whose declaration is generated from pydantic models.

ADK normally infers a tool's parameter schema from Python type hints, which
loses constraints such as regex patterns, numeric ranges and enums. This tool
publishes the ``*Request`` model's full JSON Schema as the function's
``parameters_json_schema`` (and the ``*Result`` model as the response schema),
so the model is *constrained* by the same contract the tool validates against.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from google.adk.tools import FunctionTool
from google.genai import types
from pydantic import BaseModel


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Inlines ``$defs``/``$ref`` so the schema is self-contained and flat."""
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def _resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                target = node["$ref"].split("/")[-1]
                merged = {
                    **_resolve(defs[target]),
                    **{k: v for k, v in node.items() if k != "$ref"},
                }
                return merged
            return {k: _resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_resolve(v) for v in node]
        return node

    return _resolve(schema)


class SchemaTool(FunctionTool):
    """A FunctionTool constrained by explicit pydantic input/output schemas."""

    def __init__(
        self,
        func: Callable[..., Any],
        *,
        input_model: type[BaseModel] | None = None,
        output_model: type[BaseModel] | None = None,
        require_confirmation: bool = False,
    ) -> None:
        super().__init__(func, require_confirmation=require_confirmation)
        self.input_model = input_model
        self.output_model = output_model

    def _get_declaration(self) -> types.FunctionDeclaration | None:
        declaration = super()._get_declaration()
        if declaration is None:
            return None
        if self.input_model is not None:
            params = inline_refs(self.input_model.model_json_schema())
            params.pop("title", None)
            declaration.parameters = None
            declaration.parameters_json_schema = params
        if self.output_model is not None:
            declaration.response = None
            declaration.response_json_schema = inline_refs(
                self.output_model.model_json_schema(mode="serialization")
            )
        return declaration
