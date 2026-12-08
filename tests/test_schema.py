from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from conftest import invoice_dict, make_invoice
from invoice_extractor.models import InvoiceData
from invoice_extractor.schema import count_union_properties, invoice_output_format

UNSUPPORTED = {
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "multipleOf",
    "oneOf",
    "not",
}


def walk_objects(node: Any):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from walk_objects(node=value)
    elif isinstance(node, list):
        for item in node:
            yield from walk_objects(item)


def all_keys(node: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key not in ("properties", "$defs"):
                keys.add(key)
            keys |= all_keys(value)
    elif isinstance(node, list):
        for item in node:
            keys |= all_keys(item)
    return keys


@pytest.fixture
def schema() -> dict[str, Any]:
    output_format = invoice_output_format()
    assert output_format["type"] == "json_schema"
    return output_format["schema"]


def test_every_object_is_closed_and_fully_required(schema):
    objects = list(walk_objects(schema))
    assert len(objects) >= 5  # invoice, supplier, line item, totals, payment
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert obj["required"] == list(obj["properties"])


def test_schema_uses_no_keywords_structured_outputs_reject(schema):
    assert not all_keys(schema) & UNSUPPORTED


def test_schema_stays_inside_the_documented_complexity_limits(schema):
    # 16 union-typed properties per request; we use one anyOf per nullable field.
    assert count_union_properties(schema) <= 16


def test_schema_keeps_field_descriptions(schema):
    assert "YYYY-MM-DD" in schema["properties"]["issue_date"]["description"]


def test_money_is_a_json_number_in_the_schema(schema):
    line = schema["$defs"]["LineItem"]["properties"]
    assert line["net"]["type"] == "number"


def test_valid_invoice_parses_with_decimal_money(invoice):
    assert invoice.totals.gross == Decimal("29.50")
    assert isinstance(invoice.line_items[0].unit_price, Decimal)


def test_money_serialises_back_to_numbers(invoice):
    dumped = json.loads(invoice.model_dump_json())
    assert dumped["totals"]["gross"] == 29.5


def test_json_reply_with_nulls_parses():
    reply = json.dumps(invoice_dict(due_date=None, invoice_number=None))
    parsed = InvoiceData.model_validate_json(reply)
    assert parsed.due_date is None and parsed.invoice_number is None


@pytest.mark.parametrize("confidence", [-0.1, 1.5])
def test_confidence_outside_0_to_1_is_rejected(confidence):
    # The bound was stripped from the API schema, so Pydantic must enforce it.
    with pytest.raises(ValidationError):
        make_invoice(confidence=confidence)


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        InvoiceData.model_validate({**invoice_dict(), "surprise": 1})


def test_document_type_is_limited_to_invoice_or_receipt():
    with pytest.raises(ValidationError):
        make_invoice(document_type="quote")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("2026-02-28", "2026-02-28"), ("2026-02-30", None), ("03/11/2026", None), (None, None)],
)
def test_parse_date(value, expected):
    parsed = InvoiceData.parse_date(value)
    assert (parsed.isoformat() if parsed else None) == expected
