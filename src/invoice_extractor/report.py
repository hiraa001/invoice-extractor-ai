"""A single self-contained HTML page showing each document next to what was read from it."""

from __future__ import annotations

import base64
import io
from collections.abc import Mapping, Sequence
from decimal import Decimal
from html import escape
from typing import TYPE_CHECKING

from .models import ExtractionResult

if TYPE_CHECKING:
    from .extractor import Document
    from .pipeline import Failure


def preview_data_uri(document: Document) -> str | None:
    """An inline image of the document: images as they are, PDFs via pypdfium2 if installed."""
    if document.media_type.startswith("image/"):
        encoded = base64.b64encode(document.data).decode("ascii")
        return f"data:{document.media_type};base64,{encoded}"
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    pdf = pdfium.PdfDocument(document.data)
    try:
        image = pdf[0].render(scale=1.5).to_pil()
    finally:
        pdf.close()
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _money(value: Decimal, currency: str = "") -> str:
    symbol = {"GBP": "£", "EUR": "€", "USD": "$"}.get(currency, "")
    return f"{symbol}{value:,.2f}"


def _num(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _pill(status: str) -> str:
    css = "ok" if status == "ok" else "review"
    return f'<span class="pill {css}">{escape(status)}</span>'


def _card(result: ExtractionResult, document: Document | None) -> str:
    inv = result.invoice
    preview = preview_data_uri(document) if document else None
    preview_html = (
        f'<img src="{preview}" alt="Preview of {escape(result.source)}">'
        if preview
        else '<div class="nopreview">Preview not available<br><small>install the '
        "[preview] extra to render PDFs</small></div>"
    )

    facts = [
        ("Invoice no.", inv.invoice_number or "—"),
        ("Type", inv.document_type),
        ("Issued", inv.issue_date or "—"),
        ("Due", inv.due_date or "—"),
        ("VAT no.", inv.supplier.vat_number or "—"),
        ("Payment", " · ".join(p for p in (inv.payment.method, inv.payment.terms) if p) or "—"),
    ]
    facts_html = "".join(f"<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>" for k, v in facts)

    if result.warnings:
        items = "".join(
            f"<li><code>{escape(w.code)}</code> {escape(w.message)}</li>" for w in result.warnings
        )
        warnings_html = f'<div class="warnings"><h4>Needs review</h4><ul>{items}</ul></div>'
    else:
        warnings_html = (
            '<div class="allgood">All checks passed: lines, VAT, totals, dates '
            "and VAT number.</div>"
        )

    rows = "".join(
        "<tr>"
        f"<td>{escape(line.description)}</td>"
        f"<td class=n>{_num(line.quantity)}</td>"
        f"<td class=n>{line.unit_price:,.2f}</td>"
        f"<td class=n>{_num(line.vat_rate)}%</td>"
        f"<td class=n>{line.net:,.2f}</td>"
        f"<td class=n>{line.vat:,.2f}</td>"
        f"<td class=n>{line.gross:,.2f}</td>"
        "</tr>"
        for line in inv.line_items
    )
    totals = inv.totals
    lines_html = (
        "<table class=lines><thead><tr><th>Description</th><th class=n>Qty</th>"
        "<th class=n>Unit</th><th class=n>Rate</th><th class=n>Net</th><th class=n>VAT</th>"
        f"<th class=n>Gross</th></tr></thead><tbody>{rows}</tbody>"
        f"<tfoot><tr><td colspan=4>Printed totals ({escape(inv.currency)})</td>"
        f"<td class=n>{totals.net:,.2f}</td><td class=n>{totals.vat:,.2f}</td>"
        f"<td class=n>{totals.gross:,.2f}</td></tr></tfoot></table>"
    )

    return f"""
<section class="card">
  <div class="preview">{preview_html}<p class="file">{escape(result.source)}</p></div>
  <div class="details">
    <div class="head">
      <div><h3>{escape(inv.supplier.name)}</h3>
      <p class="muted">{escape(inv.supplier.address or "")}</p></div>
      <div class="right">{_pill(result.status)}
      <p class="big">{_money(totals.gross, inv.currency)}</p>
      <p class="muted">confidence {inv.confidence:.0%}</p></div>
    </div>
    <dl class="facts">{facts_html}</dl>
    {warnings_html}
    {lines_html}
  </div>
</section>"""


_CSS = """
:root { --bg:#f6f7f9; --card:#fff; --ink:#1d2433; --muted:#667085; --line:#e4e7ec;
  --ok-bg:#dcfae6; --ok:#067647; --rv-bg:#fef0c7; --rv:#93370d; --accent:#3538cd; }
@media (prefers-color-scheme: dark) { :root { --bg:#0f131a; --card:#171c26; --ink:#e6e9ef;
  --muted:#98a2b3; --line:#2a3140; --ok-bg:#053321; --ok:#75e0a7; --rv-bg:#4e1d09;
  --rv:#fec84b; --accent:#a4bcfd; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
  font:14px/1.45 "Segoe UI", system-ui, -apple-system, sans-serif; }
main { max-width:1220px; margin:0 auto; padding:22px 16px 40px; }
h1 { font-size:22px; margin:0 0 2px; } h3 { margin:0; font-size:18px; }
.muted { color:var(--muted); margin:2px 0; font-size:13px; }
.banner { background:var(--rv-bg); color:var(--rv); border-radius:8px; padding:8px 12px;
  margin:12px 0; font-size:13px; }
table { border-collapse:collapse; width:100%; }
th, td { text-align:left; padding:5px 8px; border-bottom:1px solid var(--line); }
th { font-size:12px; color:var(--muted); font-weight:600; }
.n { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
.summary { background:var(--card); border:1px solid var(--line); border-radius:10px;
  margin:12px 0 18px; overflow:hidden; }
.pill { display:inline-block; padding:1px 10px; border-radius:999px; font-size:12px;
  font-weight:600; }
.pill.ok { background:var(--ok-bg); color:var(--ok); }
.pill.review { background:var(--rv-bg); color:var(--rv); }
.card { display:grid; grid-template-columns:420px 1fr; gap:22px; background:var(--card);
  border:1px solid var(--line); border-radius:12px; padding:18px; margin-bottom:18px; }
.preview img { width:100%; border:1px solid var(--line); border-radius:6px;
  box-shadow:0 2px 10px rgba(16,24,40,.08); background:#fff; }
.nopreview { border:1px dashed var(--line); border-radius:6px; padding:60px 10px;
  text-align:center; color:var(--muted); }
.file { font-size:12px; color:var(--muted); margin:6px 0 0; word-break:break-all; }
.head { display:flex; justify-content:space-between; gap:12px; }
.right { text-align:right; } .big { font-size:24px; font-weight:700; margin:4px 0 0; }
.facts { display:grid; grid-template-columns:repeat(3, 1fr); gap:8px 16px; margin:14px 0; }
.facts dt { font-size:11px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }
.facts dd { margin:0; font-weight:500; }
.warnings { background:var(--rv-bg); color:var(--rv); border-radius:8px; padding:10px 14px;
  margin-bottom:14px; }
.warnings h4 { margin:0 0 4px; font-size:13px; } .warnings ul { margin:0; padding-left:18px; }
.warnings li { margin:3px 0; }
.warnings code { font-size:11px; font-weight:700; margin-right:4px; }
.allgood { background:var(--ok-bg); color:var(--ok); border-radius:8px; padding:10px 14px;
  margin-bottom:14px; }
.lines tfoot td { font-weight:600; border-bottom:0; }
.failures { color:var(--rv); }
@media (max-width:820px) { .card { grid-template-columns:1fr; }
  .facts { grid-template-columns:repeat(2, 1fr); } .lines { font-size:12px; } }
"""


def render_report(
    results: Sequence[ExtractionResult],
    failures: Sequence[Failure] = (),
    documents: Mapping[str, Document] | None = None,
    *,
    demo: bool = False,
) -> str:
    documents = documents or {}
    # Documents that need a person go first.
    ordered = sorted(results, key=lambda r: r.status == "ok")
    review = sum(r.status != "ok" for r in results)

    summary_rows = "".join(
        f"<tr><td>{escape(r.source)}</td><td>{escape(r.invoice.supplier.name)}</td>"
        f"<td>{escape(r.invoice.invoice_number or '—')}</td>"
        f"<td>{escape(r.invoice.issue_date or '—')}</td>"
        f"<td class=n>{_money(r.invoice.totals.gross, r.invoice.currency)}</td>"
        f"<td class=n>{len(r.warnings)}</td><td>{_pill(r.status)}</td></tr>"
        for r in results
    )
    failures_html = "".join(
        f'<p class="failures">Could not read {escape(f.source)}: {escape(f.error)}</p>'
        for f in failures
    )
    banner = (
        '<div class="banner"><b>Demo mode.</b> These are canned responses prepared for the '
        "bundled synthetic samples. No document was sent to the API.</div>"
        if demo
        else ""
    )
    extracted_with = escape(results[0].extracted_with) if results else "—"
    cards = "".join(_card(r, documents.get(r.source)) for r in ordered)

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Invoice extraction results</title><style>{_CSS}</style></head>
<body><main>
<h1>Invoice extraction results</h1>
<p class="muted">{len(results)} documents read · {len(results) - review} ok ·
{review} need review · {len(failures)} failed · extracted with {extracted_with}</p>
{banner}{failures_html}
<div class="summary"><table><thead><tr><th>File</th><th>Supplier</th><th>Number</th>
<th>Issued</th><th class=n>Gross</th><th class=n>Warnings</th><th>Status</th></tr></thead>
<tbody>{summary_rows}</tbody></table></div>
{cards}
</main></body></html>
"""
