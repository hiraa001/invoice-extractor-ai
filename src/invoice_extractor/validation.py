"""Checks run on every extracted document.

Claude copies what is printed; these rules decide whether the numbers can be trusted.
Each problem becomes a ``ValidationWarning`` with a stable ``code``. A document with no
warnings is ``ok``; anything else is ``needs review``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from .models import ExtractionResult, InvoiceData, Status, ValidationWarning

# Totals may drift by a penny or two when VAT is rounded per line instead of per invoice.
DEFAULT_TOTAL_TOLERANCE = Decimal("0.02")
# A single line is rounded once, so one penny is the most it can be out.
LINE_TOLERANCE = Decimal("0.01")
LOW_CONFIDENCE = 0.7

_PENNY = Decimal("0.01")
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def validate_invoice(
    invoice: InvoiceData, *, tolerance: Decimal = DEFAULT_TOTAL_TOLERANCE
) -> list[ValidationWarning]:
    """Return every problem found in one document (empty list when it all checks out)."""
    warnings: list[ValidationWarning] = []
    warnings += _check_lines(invoice)
    warnings += _check_totals(invoice, tolerance)
    warnings += _check_dates(invoice)
    warnings += _check_identity(invoice)
    return warnings


def status_for(warnings: Iterable[ValidationWarning]) -> Status:
    return "needs review" if any(True for _ in warnings) else "ok"


# --- arithmetic ---------------------------------------------------------------------


def _check_lines(invoice: InvoiceData) -> list[ValidationWarning]:
    if not invoice.line_items:
        return [
            ValidationWarning(
                code="NO_LINE_ITEMS",
                message="No line items were read, so the totals cannot be checked.",
                field="line_items",
            )
        ]

    found: list[ValidationWarning] = []
    for number, line in enumerate(invoice.line_items, start=1):
        where = f"line_items[{number - 1}]"
        label = f"Line {number} ({line.description})"

        expected_net = line.quantity * line.unit_price
        if abs(expected_net - line.net) > LINE_TOLERANCE:
            found.append(
                ValidationWarning(
                    code="LINE_NET_MISMATCH",
                    message=f"{label}: {line.quantity} x {line.unit_price} = "
                    f"{_money(expected_net)}, but the line says {_money(line.net)}.",
                    field=f"{where}.net",
                )
            )

        expected_vat = (line.net * line.vat_rate / 100).quantize(_PENNY, ROUND_HALF_UP)
        if abs(expected_vat - line.vat) > LINE_TOLERANCE:
            found.append(
                ValidationWarning(
                    code="LINE_VAT_MISMATCH",
                    message=f"{label}: VAT at {line.vat_rate}% of {_money(line.net)} is "
                    f"{_money(expected_vat)}, but the line says {_money(line.vat)}.",
                    field=f"{where}.vat",
                )
            )

        if abs(line.net + line.vat - line.gross) > LINE_TOLERANCE:
            found.append(
                ValidationWarning(
                    code="LINE_GROSS_MISMATCH",
                    message=f"{label}: net {_money(line.net)} + VAT {_money(line.vat)} = "
                    f"{_money(line.net + line.vat)}, but the line says {_money(line.gross)}.",
                    field=f"{where}.gross",
                )
            )
    return found


def _check_totals(invoice: InvoiceData, tolerance: Decimal) -> list[ValidationWarning]:
    found: list[ValidationWarning] = []
    totals = invoice.totals

    if invoice.line_items:
        for part, label in (("net", "net"), ("vat", "VAT"), ("gross", "gross")):
            line_sum = sum((getattr(line, part) for line in invoice.line_items), Decimal(0))
            printed = getattr(totals, part)
            if abs(line_sum - printed) > tolerance:
                found.append(
                    ValidationWarning(
                        code=f"TOTAL_{part.upper()}_MISMATCH",
                        message=f"Line items add up to {_money(line_sum)} {label}, but the "
                        f"document's total {label} is {_money(printed)} "
                        f"(difference {_money(printed - line_sum)}).",
                        field=f"totals.{part}",
                    )
                )

    if abs(totals.net + totals.vat - totals.gross) > tolerance:
        found.append(
            ValidationWarning(
                code="TOTALS_DO_NOT_ADD_UP",
                message=f"Total net {_money(totals.net)} + VAT {_money(totals.vat)} = "
                f"{_money(totals.net + totals.vat)}, but the total due is "
                f"{_money(totals.gross)}.",
                field="totals.gross",
            )
        )
    return found


# --- dates --------------------------------------------------------------------------


def _check_dates(invoice: InvoiceData) -> list[ValidationWarning]:
    found: list[ValidationWarning] = []
    issued = InvoiceData.parse_date(invoice.issue_date)
    due = InvoiceData.parse_date(invoice.due_date)

    if invoice.issue_date is None:
        found.append(
            ValidationWarning(
                code="ISSUE_DATE_MISSING",
                message="No issue date was found; VAT cannot be assigned to a period.",
                field="issue_date",
            )
        )
    elif issued is None:
        found.append(
            ValidationWarning(
                code="ISSUE_DATE_INVALID",
                message=f"Issue date '{invoice.issue_date}' is not a valid YYYY-MM-DD date.",
                field="issue_date",
            )
        )

    if invoice.due_date is not None and due is None:
        found.append(
            ValidationWarning(
                code="DUE_DATE_INVALID",
                message=f"Due date '{invoice.due_date}' is not a valid YYYY-MM-DD date.",
                field="due_date",
            )
        )

    if issued and due and due < issued:
        found.append(
            ValidationWarning(
                code="DUE_BEFORE_ISSUE",
                message=f"Due date {due.isoformat()} is before the issue date "
                f"{issued.isoformat()}.",
                field="due_date",
            )
        )
    return found


# --- identity -----------------------------------------------------------------------


def _check_identity(invoice: InvoiceData) -> list[ValidationWarning]:
    found: list[ValidationWarning] = []

    if invoice.document_type == "invoice" and not invoice.invoice_number:
        found.append(
            ValidationWarning(
                code="INVOICE_NUMBER_MISSING",
                message="This is an invoice but no invoice number was found.",
                field="invoice_number",
            )
        )

    if not _CURRENCY.match(invoice.currency):
        found.append(
            ValidationWarning(
                code="CURRENCY_INVALID",
                message=f"Currency '{invoice.currency}' is not a three-letter ISO 4217 code.",
                field="currency",
            )
        )

    vat_problem = check_uk_vat_number(invoice.supplier.vat_number)
    if vat_problem:
        found.append(
            ValidationWarning(
                code=vat_problem[0], message=vat_problem[1], field="supplier.vat_number"
            )
        )

    if invoice.confidence < LOW_CONFIDENCE:
        found.append(
            ValidationWarning(
                code="LOW_CONFIDENCE",
                message=f"The model's confidence in this reading is {invoice.confidence:.0%}.",
                field="confidence",
            )
        )
    return found


_UK_STANDARD = re.compile(r"^(?:GB|XI)?(\d{9})(\d{3})?$")
_UK_GOVERNMENT = re.compile(r"^(?:GB|XI)GD(\d{3})$")
_UK_HEALTH = re.compile(r"^(?:GB|XI)HA(\d{3})$")
_OTHER_COUNTRY = re.compile(r"^[A-Z]{2}")


def check_uk_vat_number(raw: str | None) -> tuple[str, str] | None:
    """Check a UK VAT number's format and check digits.

    Returns ``(code, message)`` for a problem, or ``None`` when the number is valid,
    missing, or belongs to another country (only UK numbers are checked).

    Accepted shapes, after removing spaces, dots and dashes:

    * ``GB`` + 9 digits (standard) or + 12 digits (branch trader), check digits verified;
    * ``GBGD`` + 000-499 (government departments), ``GBHA`` + 500-999 (health authorities);
    * ``XI`` in place of ``GB`` for Northern Ireland.
    """
    if not raw:
        return None
    number = re.sub(r"[\s.\-]", "", raw).upper()

    if match := _UK_STANDARD.match(number):
        if not _uk_check_digits_ok(match.group(1)):
            return (
                "VAT_NUMBER_CHECKSUM",
                f"VAT number '{raw}' has the right shape but its check digits are wrong "
                "(likely a typo or a misread digit).",
            )
        return None
    if (match := _UK_GOVERNMENT.match(number)) and int(match.group(1)) <= 499:
        return None
    if (match := _UK_HEALTH.match(number)) and int(match.group(1)) >= 500:
        return None
    if _OTHER_COUNTRY.match(number) and not number.startswith(("GB", "XI")):
        return None  # Another country's VAT number: out of scope for the UK check.

    return (
        "VAT_NUMBER_FORMAT",
        f"VAT number '{raw}' does not look like a UK VAT number (expected GB followed by "
        "9 digits, e.g. GB 123 4567 89).",
    )


def _uk_check_digits_ok(nine_digits: str) -> bool:
    """HMRC modulus 97 check: weights 8..2 on the first seven digits plus the last two.

    Older numbers pass with the plain sum, newer ones ("9755" series) after adding 55.
    """
    digits = [int(d) for d in nine_digits]
    total = sum(d * w for d, w in zip(digits[:7], range(8, 1, -1), strict=True))
    total += int(nine_digits[7:])
    return total % 97 == 0 or (total + 55) % 97 == 0


# --- duplicates ---------------------------------------------------------------------

_LEGAL_SUFFIXES = re.compile(r"\b(?:ltd|limited|plc|llp|llc|inc|co)\b")


def _normalise_name(name: str) -> str:
    name = re.sub(r"\(.*?\)", " ", name.casefold())
    name = re.sub(r"[^\w\s]", " ", name)
    name = _LEGAL_SUFFIXES.sub(" ", name)
    return " ".join(name.split())


def duplicate_key(invoice: InvoiceData) -> tuple[str, ...]:
    """Identify a document: supplier + invoice number, or supplier + date + total.

    Receipts often carry no number, so they fall back to the date and amount.
    """
    supplier = _normalise_name(invoice.supplier.name)
    if invoice.invoice_number:
        number = re.sub(r"[\s\-/]", "", invoice.invoice_number).upper()
        return (supplier, number)
    return (supplier, invoice.issue_date or "", str(invoice.totals.gross))


class DuplicateIndex:
    """Remembers documents already seen, so a resubmitted invoice is flagged."""

    def __init__(self) -> None:
        self._seen: dict[tuple[str, ...], str] = {}

    def check(self, invoice: InvoiceData, source: str) -> ValidationWarning | None:
        """Record this document; return a warning if an earlier one had the same key."""
        key = duplicate_key(invoice)
        first = self._seen.get(key)
        if first is None:
            self._seen[key] = source
            return None
        label = invoice.invoice_number or "with the same date and total"
        return ValidationWarning(
            code="DUPLICATE",
            message=f"Possible duplicate: {invoice.supplier.name} invoice {label} was "
            f"already read from {first}.",
            field="invoice_number",
        )


def finalise(
    source: str,
    invoice: InvoiceData,
    extracted_with: str,
    duplicates: DuplicateIndex | None = None,
    *,
    tolerance: Decimal = DEFAULT_TOTAL_TOLERANCE,
) -> ExtractionResult:
    """Validate one extracted document and wrap it in an ``ExtractionResult``."""
    warnings = validate_invoice(invoice, tolerance=tolerance)
    if duplicates is not None and (duplicate := duplicates.check(invoice, source)):
        warnings.append(duplicate)
    return ExtractionResult(
        source=source,
        extracted_with=extracted_with,
        status=status_for(warnings),
        invoice=invoice,
        warnings=warnings,
    )


def _money(value: Decimal) -> str:
    return f"{value.quantize(_PENNY, ROUND_HALF_UP):,.2f}"
