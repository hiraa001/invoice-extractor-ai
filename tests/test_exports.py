from __future__ import annotations

import csv
import datetime as dt

import pytest
from openpyxl import load_workbook

from conftest import make_invoice
from invoice_extractor.exports import (
    INVOICE_COLUMNS,
    LINE_COLUMNS,
    XERO_COLUMNS,
    write_csv,
    write_xero_bills_csv,
    write_xlsx,
    xero_rows,
)
from invoice_extractor.validation import finalise


@pytest.fixture
def results():
    good = finalise("good.pdf", make_invoice(), "test")
    receipt = finalise(
        "till/receipt-7.png",
        make_invoice(document_type="receipt", invoice_number=None, due_date=None),
        "test",
    )
    bad = finalise(
        "bad.pdf",
        make_invoice(invoice_number="INV-9", totals={"net": 30, "vat": 4, "gross": 34}),
        "test",
    )
    assert (good.status, receipt.status, bad.status) == ("ok", "ok", "needs review")
    return [good, receipt, bad]


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def test_csv_files_have_one_row_per_invoice_and_per_line(results, tmp_path):
    invoices_path, lines_path = write_csv(results, tmp_path)
    invoices = read_csv(invoices_path)
    lines = read_csv(lines_path)

    assert list(invoices[0]) == INVOICE_COLUMNS
    assert [row["Status"] for row in invoices] == ["ok", "ok", "needs review"]
    assert invoices[0]["Gross"] == "29.50"  # money always has two decimals
    assert "TOTAL" not in invoices[2]["Warnings"]  # messages, not codes
    assert "Line items add up to" in invoices[2]["Warnings"]

    assert list(lines[0]) == LINE_COLUMNS
    assert len(lines) == 6
    assert lines[1]["Description"] == "Book"
    assert lines[1]["VAT rate %"] == "0"
    assert lines[0]["Unit price"] == "10.00"


def test_csv_starts_with_a_bom_for_excel(results, tmp_path):
    invoices_path, _ = write_csv(results, tmp_path)
    assert invoices_path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_xlsx_has_invoices_and_line_items_sheets_that_read_back(results, tmp_path):
    path = write_xlsx(results, tmp_path / "out.xlsx")
    workbook = load_workbook(path)
    assert workbook.sheetnames == ["Invoices", "Line items"]

    invoices = workbook["Invoices"]
    header = [cell.value for cell in invoices[1]]
    assert header == INVOICE_COLUMNS
    first = dict(zip(header, [cell.value for cell in invoices[2]], strict=True))
    assert first["Supplier"] == "Test Supplies Ltd"
    assert first["Gross"] == pytest.approx(29.5)
    assert first["Issue date"] == dt.datetime(2026, 11, 1)  # a real date, not text
    assert invoices.cell(row=2, column=header.index("Gross") + 1).number_format == "#,##0.00"
    assert invoices.freeze_panes == "A2"

    lines = workbook["Line items"]
    assert [cell.value for cell in lines[1]] == LINE_COLUMNS
    assert lines.max_row == 1 + 6
    assert lines.cell(row=2, column=LINE_COLUMNS.index("Net") + 1).value == pytest.approx(20)


def test_xero_rows_map_fields_and_uk_tax_types(results):
    rows = xero_rows(results[0])
    assert len(rows) == 2
    widget, book = rows
    assert list(widget) == XERO_COLUMNS
    assert widget["*ContactName"] == "Test Supplies Ltd"
    assert widget["*InvoiceNumber"] == "INV-1"
    assert widget["*InvoiceDate"] == "01/11/2026"
    assert widget["*DueDate"] == "01/12/2026"
    assert widget["*Quantity"] == "2"
    assert widget["*UnitAmount"] == "10"
    assert widget["*AccountCode"] == "300"
    assert widget["*TaxType"] == "20% (VAT on Expenses)"
    assert book["*TaxType"] == "Zero Rated Expenses"
    assert widget["Currency"] == "GBP"


def test_xero_receipt_without_number_or_due_date(results):
    row = xero_rows(results[1], account_code="429")[0]
    assert row["*InvoiceNumber"] == "RCPT-receipt-7"
    assert row["*DueDate"] == row["*InvoiceDate"] == "01/11/2026"
    assert row["*AccountCode"] == "429"


def test_xero_file_only_contains_bills_that_passed_every_check(results, tmp_path):
    path, skipped = write_xero_bills_csv(results, tmp_path / "xero.csv")
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert skipped == 1
    assert {row["*InvoiceNumber"] for row in rows} == {"INV-1", "RCPT-receipt-7"}
