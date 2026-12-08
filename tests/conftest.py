from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from invoice_extractor.models import InvoiceData

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"


def invoice_dict(**overrides: Any) -> dict[str, Any]:
    """A valid, internally consistent invoice as plain JSON-like data."""
    data: dict[str, Any] = {
        "document_type": "invoice",
        "supplier": {
            "name": "Test Supplies Ltd",
            "vat_number": "GB 999 9999 73",  # HMRC's published test number
            "address": "1 Test Street, Testville, TE1 1ST",
        },
        "invoice_number": "INV-1",
        "issue_date": "2026-11-01",
        "due_date": "2026-12-01",
        "currency": "GBP",
        "line_items": [
            {
                "description": "Widget",
                "quantity": 2,
                "unit_price": 10.00,
                "vat_rate": 20,
                "net": 20.00,
                "vat": 4.00,
                "gross": 24.00,
            },
            {
                "description": "Book",
                "quantity": 1,
                "unit_price": 5.50,
                "vat_rate": 0,
                "net": 5.50,
                "vat": 0,
                "gross": 5.50,
            },
        ],
        "totals": {"net": 25.50, "vat": 4.00, "gross": 29.50},
        "payment": {
            "method": "BACS",
            "sort_code": "12-34-56",
            "account_number": "00012345",
            "reference": "INV-1",
            "terms": "30 days",
        },
        "confidence": 0.95,
        "notes": [],
    }
    for key, value in overrides.items():
        data[key] = value
    return data


def make_invoice(**overrides: Any) -> InvoiceData:
    return InvoiceData.model_validate(invoice_dict(**overrides))


@pytest.fixture
def invoice() -> InvoiceData:
    return make_invoice()
