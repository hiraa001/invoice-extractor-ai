"""Generate the synthetic sample documents and the demo-mode recordings.

Every company, address, VAT number and bank detail below is made up. Each document
carries a visible "SAMPLE" mark.

For each sample this writes the document into ``samples/`` and stores what a correct
reading of it looks like (the JSON reply the extractor expects) in
``src/invoice_extractor/demo_data/recordings.json``, keyed by the file's SHA-256.
Demo mode replays those answers. One sample prints wrong totals and one has a VAT
mistake and a mistyped VAT number, so the checks have something to find.

Run from the project root:  python scripts/make_samples.py   (needs the dev extra)
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
RECORDINGS = ROOT / "src" / "invoice_extractor" / "demo_data" / "recordings.json"

CUSTOMER = ["Oakridge Homes Ltd (sample customer)", "12 Station Road", "Anytown", "AT1 1AA"]


def line(description: str, qty: float, unit: float, rate: float, vat: float | None = None):
    net = round(qty * unit, 2)
    vat = round(net * rate / 100, 2) if vat is None else vat
    return {
        "description": description,
        "quantity": qty,
        "unit_price": unit,
        "vat_rate": rate,
        "net": net,
        "vat": vat,
        "gross": round(net + vat, 2),
    }


def totals_of(lines: list[dict[str, Any]]) -> dict[str, float]:
    return {k: round(sum(item[k] for item in lines), 2) for k in ("net", "vat", "gross")}


# --- the four documents --------------------------------------------------------------

NORTHFIELD_LINES = [
    line("Portland cement 25kg bag", 40, 6.85, 20),
    line("Sharp sand, bulk bag 850kg", 3, 52.00, 20),
    line("C24 treated timber 47x100mm 4.8m", 24, 9.45, 20),
    line("Plasterboard 12.5mm 2400x1200", 30, 8.20, 20),
    line("Delivery - tail-lift vehicle", 1, 35.00, 20),
]
NORTHFIELD = {
    "document_type": "invoice",
    "supplier": {
        "name": "Northfield Building Supplies Ltd (sample)",
        "vat_number": "GB 482 6193 27",
        "address": "Unit 4, Mill Lane Trade Park, Northfield, NF1 2AB",
    },
    "invoice_number": "INV-10482",
    "issue_date": "2026-11-03",
    "due_date": "2026-12-03",
    "currency": "GBP",
    "line_items": NORTHFIELD_LINES,
    "totals": totals_of(NORTHFIELD_LINES),
    "payment": {
        "method": "BACS bank transfer",
        "sort_code": "12-34-56",
        "account_number": "00012345",
        "reference": "INV-10482",
        "terms": "30 days from invoice date",
    },
    "confidence": 0.97,
    "notes": [],
}

BROOKSIDE_LINES = [
    line("15mm copper pipe 3m", 4, 11.50, 20),
    line("15mm compression elbow", 10, 1.35, 20),
    line("PTFE tape 12m", 3, 0.90, 20),
    line("Radiator valve set (pair)", 2, 14.99, 20),
]
BROOKSIDE = {
    "document_type": "receipt",
    "supplier": {
        "name": "Brookside Plumbing Supplies (sample)",
        "vat_number": "GB 735 1904 38",
        "address": "88 Canal Street, Brookside, BS9 4QT",
    },
    "invoice_number": "R-55821",
    "issue_date": "2026-11-14",
    "due_date": None,
    "currency": "GBP",
    "line_items": BROOKSIDE_LINES,
    "totals": totals_of(BROOKSIDE_LINES),
    "payment": {
        "method": "Card",
        "sort_code": None,
        "account_number": None,
        "reference": None,
        "terms": None,
    },
    "confidence": 0.93,
    "notes": [],
}

HARBOUR_LINES = [
    line("Treated decking board 32x144mm 3.6m", 40, 12.40, 20),
    line("Decking screws 4.5x60mm, box of 500", 6, 18.75, 20),
    line("Joist hanger 47mm", 30, 2.10, 20),
]
HARBOUR = {
    "document_type": "invoice",
    "supplier": {
        "name": "Harbour Timber & Fixings Ltd (sample)",
        "vat_number": "GB 123 4567 82",
        "address": "Quay Road, Harbourside, HB2 7LP",
    },
    "invoice_number": "INV-2291",
    "issue_date": "2026-11-18",
    "due_date": "2026-12-18",
    "currency": "GBP",
    "line_items": HARBOUR_LINES,
    # Printed totals are wrong: the subtotal was keyed as 716.50 instead of 671.50.
    "totals": {"net": 716.50, "vat": 143.30, "gross": 859.80},
    "payment": {
        "method": "BACS bank transfer",
        "sort_code": "65-43-21",
        "account_number": "00098765",
        "reference": "INV-2291",
        "terms": "30 days",
    },
    "confidence": 0.95,
    "notes": ["The printed subtotal 716.50 does not equal the sum of the lines (671.50)."],
}

KESTREL_LINES = [
    line("2.5mm twin & earth cable, 100m drum", 2, 68.00, 20),
    # VAT keyed as 18.90; 20% of 89.50 is 17.90.
    line("Consumer unit, 10-way dual RCD", 1, 89.50, 20, vat=18.90),
    line("Fire-rated LED downlight", 12, 7.25, 20),
    line("Wiring regulations guide (book)", 1, 32.00, 0),
]
KESTREL = {
    "document_type": "invoice",
    "supplier": {
        "name": "Kestrel Electrical Wholesale (sample)",
        "vat_number": "GB 987 6543 21",  # check digits do not match
        "address": "5 Falcon Way, Kestrel Park, KP3 9DD",
    },
    "invoice_number": "INV-0077",
    "issue_date": "2026-11-21",
    "due_date": "2026-12-21",
    "currency": "GBP",
    "line_items": KESTREL_LINES,
    "totals": totals_of(KESTREL_LINES),
    "payment": {
        "method": "BACS bank transfer",
        "sort_code": "11-22-33",
        "account_number": "00055501",
        "reference": "KEW-0077",
        "terms": "30 days end of month",
    },
    "confidence": 0.94,
    "notes": [],
}


# --- PDF invoices ----------------------------------------------------------------------


def uk_date(iso: str | None) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else ""


def money(value: float) -> str:
    return f"{value:,.2f}"


def draw_invoice_pdf(path: Path, data: dict[str, Any], brand: colors.Color, phone: str) -> None:
    width, height = A4
    pdf = Canvas(str(path), pagesize=A4, invariant=1)
    pdf.setTitle(f"{data['supplier']['name']} {data['invoice_number']}")
    pdf.setAuthor("invoice-extractor-ai sample generator")

    # Watermark.
    pdf.saveState()
    pdf.setFillColor(colors.Color(0.85, 0.85, 0.85, alpha=0.35))
    pdf.setFont("Helvetica-Bold", 110)
    pdf.translate(width / 2, height / 2)
    pdf.rotate(35)
    pdf.drawCentredString(0, 0, "SAMPLE")
    pdf.restoreState()

    # Brand bar and supplier block.
    pdf.setFillColor(brand)
    pdf.rect(0, height - 12 * mm, width, 12 * mm, stroke=0, fill=1)
    supplier = data["supplier"]
    y = height - 26 * mm
    pdf.setFillColor(brand)
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(18 * mm, y, supplier["name"])
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica", 9)
    for text in [*supplier["address"].split(", "), phone, f"VAT Reg No: {supplier['vat_number']}"]:
        y -= 4.6 * mm
        pdf.drawString(18 * mm, y, text)

    # Invoice heading block.
    pdf.setFont("Helvetica-Bold", 22)
    pdf.setFillColor(brand)
    pdf.drawRightString(width - 18 * mm, height - 27 * mm, "INVOICE")
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica", 9.5)
    meta = [
        ("Invoice no.", data["invoice_number"]),
        ("Invoice date / tax point", uk_date(data["issue_date"])),
        ("Due date", uk_date(data["due_date"])),
        ("Account", "OAK001"),
    ]
    y = height - 35 * mm
    for label, value in meta:
        pdf.drawRightString(width - 52 * mm, y, label)
        pdf.drawRightString(width - 18 * mm, y, value)
        y -= 5 * mm

    # Customer.
    y = height - 66 * mm
    pdf.setFont("Helvetica-Bold", 9.5)
    pdf.drawString(18 * mm, y, "Invoice to")
    pdf.setFont("Helvetica", 9.5)
    for text in CUSTOMER:
        y -= 4.8 * mm
        pdf.drawString(18 * mm, y, text)

    # Line table.
    columns = [
        ("Description", 18, "l"),
        ("Qty", 112, "r"),
        ("Unit price", 133, "r"),
        ("VAT %", 148, "r"),
        ("Net", 166, "r"),
        ("VAT", 179, "r"),
        ("Total", 192, "r"),
    ]
    y = height - 100 * mm
    pdf.setFillColor(brand)
    pdf.rect(15 * mm, y - 2.2 * mm, width - 30 * mm, 7.5 * mm, stroke=0, fill=1)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 9)
    for title, x, align in columns:
        draw = pdf.drawString if align == "l" else pdf.drawRightString
        draw(x * mm, y, title)
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica", 9)
    for item in data["line_items"]:
        y -= 7.5 * mm
        qty = item["quantity"]
        values = [
            item["description"],
            f"{qty:g}",
            money(item["unit_price"]),
            f"{item['vat_rate']:g}%",
            money(item["net"]),
            money(item["vat"]),
            money(item["gross"]),
        ]
        for (_, x, align), value in zip(columns, values, strict=True):
            draw = pdf.drawString if align == "l" else pdf.drawRightString
            draw(x * mm, y, value)
        pdf.setStrokeColor(colors.Color(0.85, 0.85, 0.85))
        pdf.line(15 * mm, y - 2.6 * mm, width - 15 * mm, y - 2.6 * mm)

    # Totals.
    y -= 12 * mm
    totals = data["totals"]
    for label, value, bold in [
        ("Subtotal (excl. VAT)", totals["net"], False),
        ("VAT", totals["vat"], False),
        (f"Total due ({data['currency']})", totals["gross"], True),
    ]:
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", 10.5 if bold else 9.5)
        pdf.drawRightString(166 * mm, y, label)
        pdf.drawRightString(192 * mm, y, money(value))
        y -= 6 * mm

    # Payment box.
    pay = data["payment"]
    y -= 8 * mm
    pdf.setStrokeColor(brand)
    pdf.roundRect(15 * mm, y - 24 * mm, 95 * mm, 29 * mm, 2 * mm, stroke=1, fill=0)
    pdf.setFont("Helvetica-Bold", 9.5)
    pdf.drawString(19 * mm, y, "How to pay")
    pdf.setFont("Helvetica", 9)
    for text in [
        f"Bank transfer (BACS) - Sort code {pay['sort_code']}",
        f"Account no. {pay['account_number']}",
        f"Please quote reference {pay['reference']}",
        f"Terms: {pay['terms']}",
    ]:
        y -= 5 * mm
        pdf.drawString(19 * mm, y, text)

    # Footer.
    pdf.setFont("Helvetica-Oblique", 8)
    pdf.setFillColor(colors.Color(0.45, 0.45, 0.45))
    pdf.drawCentredString(
        width / 2,
        14 * mm,
        "SAMPLE DOCUMENT - fictional company created to test invoice-extractor-ai. "
        "Not a real invoice.",
    )
    pdf.showPage()
    pdf.save()


# --- PNG receipt -----------------------------------------------------------------------


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in (["consolab.ttf"] if bold else []) + ["consola.ttf", "DejaVuSansMono.ttf"]:
        for folder in (Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu")):
            if (folder / name).exists():
                return ImageFont.truetype(str(folder / name), size)
    return ImageFont.load_default(size=size)


def draw_receipt_png(path: Path, data: dict[str, Any]) -> None:
    paper_w, paper_h = 520, 900
    paper = Image.new("RGB", (paper_w, paper_h), (252, 251, 247))
    draw = ImageDraw.Draw(paper)
    regular, bold, big = _font(19), _font(19, bold=True), _font(26, bold=True)
    ink = (38, 38, 38)
    y = 28

    def centre(text: str, font: Any = regular) -> None:
        nonlocal y
        w = draw.textlength(text, font=font)
        draw.text(((paper_w - w) / 2, y), text, font=font, fill=ink)
        y += 30 if font is big else 25

    def row(left: str, right: str = "", font: Any = regular) -> None:
        nonlocal y
        draw.text((26, y), left, font=font, fill=ink)
        if right:
            w = draw.textlength(right, font=font)
            draw.text((paper_w - 26 - w, y), right, font=font, fill=ink)
        y += 25

    def rule() -> None:
        nonlocal y
        draw.text((26, y), "-" * 40, font=regular, fill=(120, 120, 120))
        y += 25

    supplier = data["supplier"]
    centre("BROOKSIDE PLUMBING", big)
    centre("SUPPLIES (SAMPLE)", big)
    for text in supplier["address"].split(", "):
        centre(text)
    centre(f"VAT Reg {supplier['vat_number']}")
    y += 8
    centre("TRADE COUNTER RECEIPT", bold)
    rule()
    row(f"Receipt: {data['invoice_number']}", uk_date(data["issue_date"]) + " 10:42")
    row("Prices shown exclude VAT")
    rule()
    for item in data["line_items"]:
        row(item["description"])
        row(
            f"  {item['quantity']:g} x {money(item['unit_price'])}  VAT {item['vat_rate']:g}%",
            money(item["net"]),
        )
    rule()
    totals = data["totals"]
    row("Subtotal ex VAT", money(totals["net"]))
    row("VAT @ 20%", money(totals["vat"]))
    row("TOTAL GBP", money(totals["gross"]), bold)
    rule()
    row("PAID BY CARD", money(totals["gross"]))
    row("Card: VISA ****0000 (sample)")
    y += 12
    centre("Thank you for your custom")
    centre("SAMPLE RECEIPT - fictional business", bold)
    centre("created to test invoice-extractor-ai")

    paper = paper.crop((0, 0, paper_w, y + 24))
    # Lay it on a darker surface, slightly turned, like a photo of a receipt.
    canvas = Image.new("RGB", (paper_w + 120, paper.height + 120), (205, 208, 212))
    rotated = paper.rotate(1.2, expand=True, fillcolor=(205, 208, 212), resample=Image.BICUBIC)
    canvas.paste(
        rotated, (60 - (rotated.width - paper_w) // 2, 60 - (rotated.height - paper.height) // 2)
    )
    canvas.save(path, format="PNG", optimize=True)


def main() -> None:
    SAMPLES.mkdir(exist_ok=True)
    RECORDINGS.parent.mkdir(parents=True, exist_ok=True)

    outputs: list[tuple[Path, dict[str, Any]]] = []
    jobs = [
        (
            "northfield-building-supplies-inv-10482.pdf",
            NORTHFIELD,
            colors.HexColor("#1f5f8b"),
            "Tel 01632 960 101  sales@northfield.example",
        ),
        (
            "harbour-timber-inv-2291.pdf",
            HARBOUR,
            colors.HexColor("#2f6b3a"),
            "Tel 01632 960 202  accounts@harbourtimber.example",
        ),
        (
            "kestrel-electrical-inv-0077.pdf",
            KESTREL,
            colors.HexColor("#8a3b12"),
            "Tel 01632 960 303  orders@kestrel.example",
        ),
    ]
    for name, data, brand, phone in jobs:
        path = SAMPLES / name
        draw_invoice_pdf(path, data, brand, phone)
        outputs.append((path, data))

    receipt = SAMPLES / "brookside-plumbing-receipt-r-55821.png"
    draw_receipt_png(receipt, BROOKSIDE)
    outputs.append((receipt, BROOKSIDE))

    recordings = {
        hashlib.sha256(path.read_bytes()).hexdigest(): {"source": path.name, "output": data}
        for path, data in sorted(outputs)
    }
    RECORDINGS.write_text(json.dumps(recordings, indent=2) + "\n", encoding="utf-8")
    for path, _ in outputs:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    print(f"wrote {RECORDINGS.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
