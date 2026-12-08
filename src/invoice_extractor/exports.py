"""Write results to CSV, XLSX and a Xero-style bills import CSV.

Nothing here talks to Xero: ``write_xero_bills_csv`` only produces a file in the
layout of Xero's bill import template, for a person to check and upload.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import ExtractionResult, InvoiceData

INVOICE_COLUMNS = [
    "Source",
    "Status",
    "Warnings",
    "Document type",
    "Supplier",
    "Supplier VAT number",
    "Supplier address",
    "Invoice number",
    "Issue date",
    "Due date",
    "Currency",
    "Net",
    "VAT",
    "Gross",
    "Payment method",
    "Sort code",
    "Account number",
    "Payment reference",
    "Payment terms",
    "Confidence",
    "Notes",
]

LINE_COLUMNS = [
    "Source",
    "Supplier",
    "Invoice number",
    "Line",
    "Description",
    "Quantity",
    "Unit price",
    "VAT rate %",
    "Net",
    "VAT",
    "Gross",
]

_MONEY_COLUMNS = {"Net", "VAT", "Gross", "Unit price"}
_NUMBER_COLUMNS = _MONEY_COLUMNS | {"Quantity", "VAT rate %", "Confidence", "Line"}
_DATE_COLUMNS = {"Issue date", "Due date"}


def invoice_row(result: ExtractionResult) -> dict[str, Any]:
    inv = result.invoice
    return {
        "Source": result.source,
        "Status": result.status,
        "Warnings": "; ".join(w.message for w in result.warnings),
        "Document type": inv.document_type,
        "Supplier": inv.supplier.name,
        "Supplier VAT number": inv.supplier.vat_number or "",
        "Supplier address": inv.supplier.address or "",
        "Invoice number": inv.invoice_number or "",
        "Issue date": inv.issue_date or "",
        "Due date": inv.due_date or "",
        "Currency": inv.currency,
        "Net": inv.totals.net,
        "VAT": inv.totals.vat,
        "Gross": inv.totals.gross,
        "Payment method": inv.payment.method or "",
        "Sort code": inv.payment.sort_code or "",
        "Account number": inv.payment.account_number or "",
        "Payment reference": inv.payment.reference or "",
        "Payment terms": inv.payment.terms or "",
        "Confidence": inv.confidence,
        "Notes": "; ".join(inv.notes),
    }


def line_rows(result: ExtractionResult) -> list[dict[str, Any]]:
    inv = result.invoice
    return [
        {
            "Source": result.source,
            "Supplier": inv.supplier.name,
            "Invoice number": inv.invoice_number or "",
            "Line": number,
            "Description": line.description,
            "Quantity": line.quantity,
            "Unit price": line.unit_price,
            "VAT rate %": line.vat_rate,
            "Net": line.net,
            "VAT": line.vat,
            "Gross": line.gross,
        }
        for number, line in enumerate(inv.line_items, start=1)
    ]


def write_csv(results: Sequence[ExtractionResult], out_dir: Path) -> tuple[Path, Path]:
    """Write ``invoices.csv`` (one row per document) and ``line_items.csv``."""
    invoices_path = out_dir / "invoices.csv"
    lines_path = out_dir / "line_items.csv"
    _write_rows(invoices_path, INVOICE_COLUMNS, [invoice_row(r) for r in results])
    _write_rows(lines_path, LINE_COLUMNS, [row for r in results for row in line_rows(r)])
    return invoices_path, lines_path


def _write_rows(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    # utf-8-sig adds a byte-order mark so Excel opens accented names correctly.
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: _csv_value(column, value) for column, value in row.items()})


def _csv_value(column: str, value: Any) -> Any:
    if isinstance(value, Decimal):
        # Money always with two decimals (716.50, not 716.5); quantities and rates as is.
        return f"{value:.2f}" if column in _MONEY_COLUMNS else _plain(value)
    return value


def write_xlsx(results: Sequence[ExtractionResult], path: Path) -> Path:
    """Write a workbook with an "Invoices" sheet and a "Line items" sheet."""
    workbook = Workbook()
    invoices = workbook.active
    assert invoices is not None
    invoices.title = "Invoices"
    _fill_sheet(invoices, INVOICE_COLUMNS, [invoice_row(r) for r in results])

    review_fill = PatternFill("solid", fgColor="FDE7C7")
    ok_fill = PatternFill("solid", fgColor="D9F2E0")
    status_col = INVOICE_COLUMNS.index("Status") + 1
    for row in range(2, invoices.max_row + 1):
        cell = invoices.cell(row=row, column=status_col)
        cell.fill = ok_fill if cell.value == "ok" else review_fill

    lines = workbook.create_sheet("Line items")
    _fill_sheet(lines, LINE_COLUMNS, [row for r in results for row in line_rows(r)])

    workbook.save(path)
    return path


def _fill_sheet(sheet: Any, columns: list[str], rows: list[dict[str, Any]]) -> None:
    sheet.append(columns)
    for cell in sheet[1]:
        cell.font = Font(bold=True)

    for row in rows:
        sheet.append([_cell_value(column, row[column]) for column in columns])

    for index, column in enumerate(columns, start=1):
        letter = get_column_letter(index)
        if column in _MONEY_COLUMNS:
            for (cell,) in sheet.iter_rows(min_row=2, min_col=index, max_col=index):
                cell.number_format = "#,##0.00"
        elif column in _DATE_COLUMNS:
            for (cell,) in sheet.iter_rows(min_row=2, min_col=index, max_col=index):
                cell.number_format = "yyyy-mm-dd"
        longest = max((len(str(r[column])) for r in rows), default=0)
        sheet.column_dimensions[letter].width = min(max(len(column), longest) + 2, 60)

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def _cell_value(column: str, value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if column in _DATE_COLUMNS and value:
        # A real date when it parses, so Excel can sort and filter it.
        return InvoiceData.parse_date(value) or value
    if column in _NUMBER_COLUMNS or value != "":
        return value
    return None


# --- Xero -----------------------------------------------------------------------------

# Column layout of Xero's bills (accounts payable) import template. Columns starting
# with * are required by Xero. Optional columns we cannot fill are left blank.
XERO_COLUMNS = [
    "*ContactName",
    "EmailAddress",
    "POAddressLine1",
    "POAddressLine2",
    "POAddressLine3",
    "POAddressLine4",
    "POCity",
    "PORegion",
    "POPostalCode",
    "POCountry",
    "*InvoiceNumber",
    "*InvoiceDate",
    "*DueDate",
    "InventoryItemCode",
    "Description",
    "*Quantity",
    "*UnitAmount",
    "*AccountCode",
    "*TaxType",
    "TrackingName1",
    "TrackingOption1",
    "TrackingName2",
    "TrackingOption2",
    "Currency",
]

# UK VAT rates to Xero's default UK purchase tax rate names.
XERO_TAX_TYPES = {
    Decimal(20): "20% (VAT on Expenses)",
    Decimal(5): "5% (VAT on Expenses)",
    Decimal(0): "Zero Rated Expenses",
}

DEFAULT_XERO_ACCOUNT_CODE = "300"  # "Purchases" in Xero's default UK chart of accounts.


def xero_rows(
    result: ExtractionResult, account_code: str = DEFAULT_XERO_ACCOUNT_CODE
) -> list[dict[str, str]]:
    """One Xero row per line item. Rows of the same bill share the invoice number."""
    inv = result.invoice
    issue = InvoiceData.parse_date(inv.issue_date)
    # A receipt has already been paid, so it is due on the day it was issued.
    due = InvoiceData.parse_date(inv.due_date) or issue
    # Xero needs a number; receipts without one get a stable stand-in from the file name.
    number = inv.invoice_number or f"RCPT-{Path(result.source).stem}"

    rows = []
    for line in inv.line_items:
        row = dict.fromkeys(XERO_COLUMNS, "")
        row.update(
            {
                "*ContactName": inv.supplier.name,
                "POAddressLine1": inv.supplier.address or "",
                "*InvoiceNumber": number,
                "*InvoiceDate": issue.strftime("%d/%m/%Y") if issue else "",
                "*DueDate": due.strftime("%d/%m/%Y") if due else "",
                "Description": line.description,
                "*Quantity": _plain(line.quantity),
                "*UnitAmount": _plain(line.unit_price),
                "*AccountCode": account_code,
                "*TaxType": XERO_TAX_TYPES.get(line.vat_rate.normalize(), ""),
                "Currency": inv.currency,
            }
        )
        rows.append(row)
    return rows


def write_xero_bills_csv(
    results: Sequence[ExtractionResult],
    path: Path,
    account_code: str = DEFAULT_XERO_ACCOUNT_CODE,
) -> tuple[Path, int]:
    """Write bills that passed every check. Returns the path and how many were skipped."""
    ready = [r for r in results if r.status == "ok"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=XERO_COLUMNS)
        writer.writeheader()
        for result in ready:
            writer.writerows(xero_rows(result, account_code))
    return path, len(results) - len(ready)


def _plain(value: Decimal) -> str:
    """Decimal as plain text without exponent or trailing zeros: 12.50 -> 12.5, 3 -> 3."""
    return format(value.normalize(), "f")
