from __future__ import annotations

from decimal import Decimal

import pytest

from conftest import invoice_dict, make_invoice
from invoice_extractor.validation import (
    DuplicateIndex,
    check_uk_vat_number,
    finalise,
    validate_invoice,
)


def codes(invoice, **kwargs) -> list[str]:
    return [w.code for w in validate_invoice(invoice, **kwargs)]


def lines_with(**changes):
    data = invoice_dict()
    data["line_items"][0].update(changes)
    return data["line_items"]


def test_consistent_invoice_has_no_warnings(invoice):
    assert codes(invoice) == []
    result = finalise("a.pdf", invoice, "test")
    assert result.status == "ok"
    assert result.warnings == []


def test_any_warning_means_needs_review():
    result = finalise("a.pdf", make_invoice(confidence=0.4), "test")
    assert result.status == "needs review"
    assert [w.code for w in result.warnings] == ["LOW_CONFIDENCE"]


# --- line arithmetic ---------------------------------------------------------------


def test_line_net_must_equal_quantity_times_unit_price():
    invoice = make_invoice(
        line_items=lines_with(net=21.00, vat=4.20, gross=25.20),
        totals={"net": 26.50, "vat": 4.20, "gross": 30.70},
    )
    assert codes(invoice) == ["LINE_NET_MISMATCH"]


def test_line_vat_must_match_rate():
    invoice = make_invoice(
        line_items=lines_with(vat=5.00, gross=25.00),
        totals={"net": 25.50, "vat": 5.00, "gross": 30.50},
    )
    warnings = validate_invoice(invoice)
    assert [w.code for w in warnings] == ["LINE_VAT_MISMATCH"]
    assert warnings[0].field == "line_items[0].vat"
    assert "4.00" in warnings[0].message


def test_line_gross_must_be_net_plus_vat():
    invoice = make_invoice(
        line_items=lines_with(gross=25.00),
        totals={"net": 25.50, "vat": 4.00, "gross": 30.50},
    )
    assert codes(invoice) == ["LINE_GROSS_MISMATCH", "TOTALS_DO_NOT_ADD_UP"]


def test_vat_rounding_to_the_nearest_penny_is_accepted():
    # 20% of 29.98 is 5.996, printed as 6.00.
    invoice = make_invoice(
        line_items=[
            {
                "description": "Valve",
                "quantity": 2,
                "unit_price": 14.99,
                "vat_rate": 20,
                "net": 29.98,
                "vat": 6.00,
                "gross": 35.98,
            },
        ],
        totals={"net": 29.98, "vat": 6.00, "gross": 35.98},
    )
    assert codes(invoice) == []


def test_a_line_one_penny_out_is_tolerated_but_two_pence_is_not():
    one_penny = make_invoice(
        line_items=lines_with(vat=4.01, gross=24.01),
        totals={"net": 25.50, "vat": 4.01, "gross": 29.51},
    )
    two_pence = make_invoice(
        line_items=lines_with(vat=4.02, gross=24.02),
        totals={"net": 25.50, "vat": 4.02, "gross": 29.52},
    )
    assert codes(one_penny) == []
    assert codes(two_pence) == ["LINE_VAT_MISMATCH"]


def test_no_line_items_is_flagged():
    assert "NO_LINE_ITEMS" in codes(make_invoice(line_items=[]))


# --- totals -----------------------------------------------------------------------


def test_totals_that_do_not_match_the_lines_are_flagged():
    # The Harbour Timber sample: subtotal keyed as 716.50 instead of 671.50.
    invoice = make_invoice(totals={"net": 70.50, "vat": 13.00, "gross": 83.50})
    warnings = validate_invoice(invoice)
    assert [w.code for w in warnings] == [
        "TOTAL_NET_MISMATCH",
        "TOTAL_VAT_MISMATCH",
        "TOTAL_GROSS_MISMATCH",
    ]
    assert "difference 45.00" in warnings[0].message


def test_printed_totals_must_add_up_among_themselves():
    invoice = make_invoice(line_items=[], totals={"net": 10, "vat": 2, "gross": 13})
    assert "TOTALS_DO_NOT_ADD_UP" in codes(invoice)


@pytest.mark.parametrize(("gross", "flagged"), [(29.52, False), (29.53, True)])
def test_total_tolerance_edge(gross, flagged):
    # Default tolerance is 2p: exactly 2p out passes, 3p does not.
    invoice = make_invoice(totals={"net": 25.50, "vat": 4.02, "gross": gross})
    assert ("TOTAL_GROSS_MISMATCH" in codes(invoice)) is flagged


def test_tolerance_can_be_tightened():
    invoice = make_invoice(totals={"net": 25.50, "vat": 4.01, "gross": 29.51})
    assert codes(invoice) == []
    assert "TOTAL_VAT_MISMATCH" in codes(invoice, tolerance=Decimal("0"))


# --- dates ------------------------------------------------------------------------


def test_due_date_before_issue_date():
    assert codes(make_invoice(due_date="2026-10-01")) == ["DUE_BEFORE_ISSUE"]


def test_same_day_due_date_is_fine():
    assert codes(make_invoice(due_date="2026-11-01")) == []


def test_unparseable_dates():
    invoice = make_invoice(issue_date="31/11/2026", due_date="soon")
    assert codes(invoice) == ["ISSUE_DATE_INVALID", "DUE_DATE_INVALID"]


def test_impossible_calendar_date_is_invalid():
    assert codes(make_invoice(issue_date="2026-02-30")) == ["ISSUE_DATE_INVALID"]


def test_missing_issue_date():
    assert codes(make_invoice(issue_date=None)) == ["ISSUE_DATE_MISSING"]


def test_receipt_without_due_date_is_fine():
    assert codes(make_invoice(document_type="receipt", due_date=None)) == []


# --- identity ---------------------------------------------------------------------


def test_invoice_needs_a_number_but_a_receipt_does_not():
    assert codes(make_invoice(invoice_number=None)) == ["INVOICE_NUMBER_MISSING"]
    assert codes(make_invoice(invoice_number=None, document_type="receipt")) == []


def test_currency_must_be_iso_code():
    assert codes(make_invoice(currency="£")) == ["CURRENCY_INVALID"]


@pytest.mark.parametrize(
    "number",
    [
        "GB 999 9999 73",  # HMRC test number (old-style check digits)
        "GB999999973",
        "gb 482-6193-27",  # newer "9755" check digits, odd formatting
        "GB 482 6193 27 001",  # branch trader suffix
        "GBGD001",  # government department
        "GBHA599",  # health authority
        "XI 999 9999 73",  # Northern Ireland
        "999999973",  # prefix missing but digits valid
        "IE6388047V",  # another country: not checked
        None,
        "",
    ],
)
def test_valid_or_out_of_scope_vat_numbers(number):
    assert check_uk_vat_number(number) is None


@pytest.mark.parametrize(
    ("number", "code"),
    [
        ("GB 987 6543 21", "VAT_NUMBER_CHECKSUM"),  # the Kestrel sample's typo
        ("GB 999 9999 74", "VAT_NUMBER_CHECKSUM"),
        ("GB 123 456", "VAT_NUMBER_FORMAT"),
        ("GBGD600", "VAT_NUMBER_FORMAT"),  # GD range is 000-499
        ("GBHA100", "VAT_NUMBER_FORMAT"),  # HA range is 500-999
        ("GB VAT 123", "VAT_NUMBER_FORMAT"),
        ("12345", "VAT_NUMBER_FORMAT"),
    ],
)
def test_bad_uk_vat_numbers(number, code):
    problem = check_uk_vat_number(number)
    assert problem is not None and problem[0] == code


def test_vat_number_warning_points_at_the_field():
    invoice = make_invoice(supplier={"name": "X", "vat_number": "GB 123 456", "address": None})
    [warning] = validate_invoice(invoice)
    assert warning.field == "supplier.vat_number"


# --- duplicates -------------------------------------------------------------------


def test_same_supplier_and_number_is_a_duplicate():
    index = DuplicateIndex()
    first = make_invoice()
    again = make_invoice(
        supplier={"name": "TEST SUPPLIES LIMITED", "vat_number": None, "address": None},
        invoice_number="inv 1",
    )
    assert index.check(first, "a.pdf") is None
    warning = index.check(again, "b.pdf")
    assert warning is not None and warning.code == "DUPLICATE"
    assert "a.pdf" in warning.message


def test_different_number_or_supplier_is_not_a_duplicate():
    index = DuplicateIndex()
    index.check(make_invoice(), "a.pdf")
    assert index.check(make_invoice(invoice_number="INV-2"), "b.pdf") is None
    other = make_invoice(supplier={"name": "Other Ltd", "vat_number": None, "address": None})
    assert index.check(other, "c.pdf") is None


def test_receipts_without_numbers_match_on_date_and_total():
    index = DuplicateIndex()
    receipt = make_invoice(document_type="receipt", invoice_number=None)
    assert index.check(receipt, "r1.png") is None
    assert index.check(receipt, "r2.png") is not None
    later = make_invoice(document_type="receipt", invoice_number=None, issue_date="2026-11-02")
    assert index.check(later, "r3.png") is None


def test_finalise_adds_the_duplicate_warning_to_the_second_copy():
    index = DuplicateIndex()
    first = finalise("a.pdf", make_invoice(), "test", index)
    second = finalise("b.pdf", make_invoice(), "test", index)
    assert first.status == "ok"
    assert second.status == "needs review"
    assert [w.code for w in second.warnings] == ["DUPLICATE"]
