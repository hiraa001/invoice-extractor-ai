"""Data models for an extracted invoice or receipt.

The same Pydantic models do two jobs:

1. ``InvoiceData`` is turned into the JSON schema sent as the structured-outputs
   format, so Claude's reply has exactly these fields (see ``schema.py``).
2. They validate what comes back, so nothing reaches the exports unchecked.

Money is held as ``Decimal`` so totals add up exactly. In the JSON schema it is
advertised as a plain JSON number, and it is written back out as a number.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, WithJsonSchema

Money = Annotated[
    Decimal,
    WithJsonSchema({"type": "number"}),
    PlainSerializer(float, return_type=float, when_used="json"),
]

Status = Literal["ok", "needs review"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Supplier(_Model):
    name: str = Field(description="Trading name of the business that issued the document.")
    vat_number: str | None = Field(
        default=None,
        description="Supplier VAT registration number exactly as printed, e.g. 'GB 123 4567 89'. "
        "Null if none is shown.",
    )
    address: str | None = Field(
        default=None, description="Supplier postal address on one line, comma separated."
    )


class LineItem(_Model):
    description: str = Field(description="Line description as printed.")
    quantity: Money = Field(description="Quantity. Use 1 when the line shows no quantity.")
    unit_price: Money = Field(description="Price per unit excluding VAT.")
    vat_rate: Money = Field(
        description="VAT rate as a percentage, e.g. 20 for 20%, 0 if zero-rated."
    )
    net: Money = Field(description="Line amount excluding VAT.")
    vat: Money = Field(description="VAT amount for the line.")
    gross: Money = Field(description="Line amount including VAT.")


class Totals(_Model):
    net: Money = Field(description="Total excluding VAT, as printed.")
    vat: Money = Field(description="Total VAT, as printed.")
    gross: Money = Field(description="Total including VAT (amount due), as printed.")


class PaymentDetails(_Model):
    method: str | None = Field(
        default=None, description="How it was or should be paid, e.g. 'BACS', 'Card', 'Cash'."
    )
    sort_code: str | None = Field(default=None, description="UK bank sort code, e.g. '20-45-77'.")
    account_number: str | None = Field(default=None, description="Bank account number.")
    reference: str | None = Field(default=None, description="Payment reference to quote.")
    terms: str | None = Field(default=None, description="Payment terms, e.g. '30 days'.")


class InvoiceData(_Model):
    """Everything Claude reads off one document."""

    document_type: Literal["invoice", "receipt"] = Field(
        description="'invoice' for a bill to be paid later, 'receipt' for proof of a payment made."
    )
    supplier: Supplier
    invoice_number: str | None = Field(
        default=None, description="Invoice or receipt number as printed. Null if none is shown."
    )
    issue_date: str | None = Field(
        default=None, description="Issue (tax point) date as YYYY-MM-DD. Null if none is shown."
    )
    due_date: str | None = Field(
        default=None, description="Payment due date as YYYY-MM-DD. Null if none is shown."
    )
    currency: str = Field(description="ISO 4217 currency code, e.g. 'GBP'.")
    line_items: list[LineItem]
    totals: Totals
    payment: PaymentDetails
    confidence: float = Field(
        ge=0,
        le=1,
        description="Your confidence from 0 to 1 that every field was read correctly.",
    )
    notes: list[str] = Field(
        description="Short notes on anything unclear, unreadable or inconsistent. Empty if none."
    )

    @staticmethod
    def parse_date(value: str | None) -> date | None:
        """Return the date for an ISO string, or None when it is missing or does not parse."""
        if not value:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None


class ValidationWarning(_Model):
    code: str
    message: str
    field: str | None = None


class ExtractionResult(_Model):
    """One processed document: what was read, what looks wrong, and the verdict."""

    source: str
    extracted_with: str
    status: Status
    invoice: InvoiceData
    warnings: list[ValidationWarning] = Field(default_factory=list)
