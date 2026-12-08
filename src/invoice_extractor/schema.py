"""The JSON schema Claude's answer must follow.

The schema is generated from the Pydantic ``InvoiceData`` model and sent as a
structured-outputs format (``output_config.format``), which constrains Claude's reply
to valid JSON matching it. Structured outputs accept a subset of JSON Schema:

* every object must set ``additionalProperties: false``;
* numeric and string length constraints (``minimum``, ``maxLength`` ...) are not
  supported, so they are removed here and checked by Pydantic after the call;
* at most 24 optional properties and 16 union-typed (``anyOf``) properties per request.

To stay well inside those limits every property is listed in ``required``; a field the
document does not show comes back as ``null`` instead of being left out.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from .models import InvoiceData

# Keywords structured outputs reject (numeric/string constraints) or that add nothing
# once every property is required (title, default).
_DROPPED_KEYWORDS = frozenset(
    {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "title",
        "default",
    }
)


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Return ``model``'s JSON schema in the shape structured outputs accept."""
    return _tighten(model.model_json_schema())


def _tighten(node: Any) -> Any:
    if isinstance(node, list):
        return [_tighten(item) for item in node]
    if not isinstance(node, dict):
        return node

    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROPPED_KEYWORDS:
            continue
        if key in ("properties", "$defs"):
            # These map names to schemas: keep every name, tighten each schema.
            out[key] = {name: _tighten(sub) for name, sub in value.items()}
        else:
            out[key] = _tighten(value)

    if out.get("type") == "object" and "properties" in out:
        out["additionalProperties"] = False
        out["required"] = list(out["properties"])
    return out


def count_union_properties(schema: dict[str, Any]) -> int:
    """Count properties typed with ``anyOf`` (the API allows 16 per request)."""
    count = 0

    def walk(node: Any) -> None:
        nonlocal count
        if isinstance(node, dict):
            for prop in node.get("properties", {}).values():
                if isinstance(prop, dict) and "anyOf" in prop:
                    count += 1
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return count


def invoice_output_format() -> dict[str, Any]:
    """The ``output_config.format`` value for the Messages API request."""
    return {"type": "json_schema", "schema": strict_schema(InvoiceData)}
