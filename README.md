# invoice-extractor-ai

Read supplier invoices and receipts (PDF or photo) with Claude's vision, check the numbers, and
export clean data your accounts software can import.

[![CI](https://github.com/hiraa001/invoice-extractor-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/hiraa001/invoice-extractor-ai/actions/workflows/ci.yml)
![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

![Results page: the sample invoice next to the extracted fields and three validation warnings](docs/demo.png)

*The HTML report from a demo run. The Harbour Timber sample prints a subtotal of 716.50, but its
lines add up to 671.50, so it is flagged for review.*

## Why

Keying in supplier bills is slow and error-prone, and OCR alone gives you text, not numbers you
can trust. This project does both halves:

1. **Read**: one call to Claude turns a PDF or image into JSON that follows a strict schema.
2. **Check**: plain Python rules test the arithmetic, dates, VAT number and duplicates. Anything
   that does not add up is marked `needs review` with a clear reason, and only clean bills go to
   the accounting export.

The model reads the document. The code decides whether to trust it.

## Features

- PDF, PNG, JPEG, GIF and WebP input. The file type is detected from the bytes, not the name.
- Structured outputs: the reply is constrained to a JSON schema generated from Pydantic models.
- Money held as `Decimal`, so totals add up exactly.
- 18 warning codes (see [the table](#validation-rules)), each with a readable message and the
  field it points at.
- Exports: `results.json`, `invoices.csv`, `line_items.csv`, `invoices.xlsx` (two sheets) and a
  Xero-style bills import CSV.
- A self-contained `report.html` with each document shown next to what was read from it.
- CLI for batches, and a small FastAPI service with an upload page.
- **Demo mode** (`--demo`): runs the whole pipeline offline on the bundled samples, with no API key.

## Architecture

```mermaid
flowchart LR
    F[PDF / image] --> D[Document<br/>type sniffed from bytes]
    D --> X[InvoiceExtractor<br/>Messages API call]
    S[InvoiceData<br/>Pydantic model] -- JSON schema --> X
    X -- JSON reply --> P[Pydantic validation]
    P --> V[Validation rules<br/>+ duplicate index]
    V --> R[ExtractionResult<br/>ok / needs review]
    R --> E1[results.json]
    R --> E2[CSV + XLSX]
    R --> E3[Xero bills CSV<br/>ok only]
    R --> E4[report.html]
    C[CLI] --> X
    A[FastAPI /extract] --> X
```

| Module | Job |
|---|---|
| [`models.py`](src/invoice_extractor/models.py) | Pydantic models: supplier, line items, totals, payment, result |
| [`schema.py`](src/invoice_extractor/schema.py) | Turns `InvoiceData` into a schema that structured outputs accept |
| [`extractor.py`](src/invoice_extractor/extractor.py) | Builds the request, calls Claude, parses the reply |
| [`validation.py`](src/invoice_extractor/validation.py) | The checks and the duplicate index |
| [`exports.py`](src/invoice_extractor/exports.py) | CSV, XLSX and Xero files |
| [`report.py`](src/invoice_extractor/report.py) | The HTML results page |
| [`pipeline.py`](src/invoice_extractor/pipeline.py) | Runs a batch and writes every output |
| [`cli.py`](src/invoice_extractor/cli.py), [`api.py`](src/invoice_extractor/api.py) | Command line and web API |
| [`demo.py`](src/invoice_extractor/demo.py) | The offline stand-in client for demo mode |

### How the API call works

Each document is one Messages API request:

```python
client.beta.messages.create(
    model="claude-sonnet-5-5",
    max_tokens=16000,
    system=SYSTEM_PROMPT,  # copy what is printed, never fix the maths
    messages=[
        {
            "role": "user",
            "content": [
                {
                    "type": "document",
                    "source": {"type": "base64", "media_type": "application/pdf", "data": "..."},
                },
                {"type": "text", "text": "Extract this document."},
            ],
        }
    ],
    output_config={
        "format": {"type": "json_schema", "schema": strict_schema(InvoiceData)},
        "effort": "medium",
    },
    betas=["server-side-fallback-2026-07-01"],
    fallbacks="default",
)
```

Images use an `image` block instead of `document`. The reply's text block is JSON matching the
schema, and `InvoiceData.model_validate_json` parses it.

Design notes:

- **Structured outputs, not a forced tool call.** Forcing a tool (`tool_choice` naming one
  tool) used to be the usual way to get JSON out of Claude. The newest models, including the
  default Claude Sonnet 5.5, reject forced tool use with a 400 error. Structured outputs
  (`output_config.format`) work on current models and constrain the reply to the schema.
  Fallback for a model without structured outputs: pass the same schema as a tool's
  `input_schema` and force that tool with `tool_choice: {"type": "tool", "name": ...}`.
- **The schema is generated, then tightened.** Structured outputs accept a subset of JSON
  Schema: every object needs `additionalProperties: false`, and `minimum`/`maxLength` style
  constraints are not supported. `schema.py` removes those (Pydantic still enforces them after
  the call) and marks every field required, with `null` for anything not on the document. That
  keeps the schema inside the documented limits of 24 optional and 16 union-typed properties.
- **No sampling parameters and no prefill.** Newer models reject `temperature`, `top_p`,
  `top_k` and assistant prefill, so none are sent. `effort` sets how much work the model puts in.
- **Refusals and truncation are handled.** `stop_reason` `refusal` and `max_tokens` become
  clear errors. The request opts in to the API's server-side fallback, which retries a declined
  request on another model; turn it off with `--no-fallback`.

## Quick start

Requires Python 3.11 or newer.

```bash
git clone https://github.com/hiraa001/invoice-extractor-ai.git
cd invoice-extractor-ai
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[preview]"        # [preview] renders PDF pages in the HTML report
```

### 1. Demo mode (no API key)

```bash
invoice-extractor extract "samples/*" --out out --demo
```

**Demo mode does not call Claude.** Each sample still goes through the real request builder, but
a stand-in client answers with canned JSON stored in
[`demo_data/recordings.json`](src/invoice_extractor/demo_data/recordings.json). Those answers were
written to match the synthetic samples; they are not captured model output. Demo mode only knows
the files in `samples/`.

```text
Demo mode: canned responses for the bundled samples, no API calls.

ok      samples/brookside-plumbing-receipt-r-55821.png  Brookside Plumbing Supplies (sample)  R-55821  GBP 110.62
REVIEW  samples/harbour-timber-inv-2291.pdf  Harbour Timber & Fixings Ltd (sample)  INV-2291  GBP 859.80
        - [TOTAL_NET_MISMATCH] Line items add up to 671.50 net, but the document's total net is 716.50 (difference 45.00).
        - [TOTAL_VAT_MISMATCH] Line items add up to 134.30 VAT, but the document's total VAT is 143.30 (difference 9.00).
        - [TOTAL_GROSS_MISMATCH] Line items add up to 805.80 gross, but the document's total gross is 859.80 (difference 54.00).
REVIEW  samples/kestrel-electrical-inv-0077.pdf  Kestrel Electrical Wholesale (sample)  INV-0077  GBP 408.00
        - [LINE_VAT_MISMATCH] Line 2 (Consumer unit, 10-way dual RCD): VAT at 20% of 89.50 is 17.90, but the line says 18.90.
        - [VAT_NUMBER_CHECKSUM] VAT number 'GB 987 6543 21' has the right shape but its check digits are wrong (likely a typo or a misread digit).
ok      samples/northfield-building-supplies-inv-10482.pdf  Northfield Building Supplies Ltd (sample)  INV-10482  GBP 1,125.36
```

Open `out/report.html` to see the page in the screenshot above.

### 2. With the Claude API

```bash
export ANTHROPIC_API_KEY=sk-ant-...      # PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-..."
invoice-extractor extract "samples/*" --out out
invoice-extractor extract "bills/*.pdf" --out out --model claude-opus-5-5 --effort high
```

| Setting | Default | How to change |
|---|---|---|
| Model | `claude-sonnet-5-5` | `--model` or `ANTHROPIC_MODEL` |
| Effort | `medium` | `--effort low`, `medium`, `high`, `xhigh`, `max`, or `--effort ""` to leave it out |
| Server-side fallback | on | `--no-fallback` |
| Xero account code | `300` | `--xero-account-code` |

See [`.env.example`](.env.example) for the environment variables.

## The samples

All four documents in [`samples/`](samples/) are synthetic. The companies, addresses, VAT
numbers, phone numbers and bank details are made up, and every page is marked "SAMPLE".
[`scripts/make_samples.py`](scripts/make_samples.py) regenerates them byte for byte.

| File | What it is | Expected result |
|---|---|---|
| `northfield-building-supplies-inv-10482.pdf` | Builder's merchant invoice, five lines at 20% VAT | ok |
| `brookside-plumbing-receipt-r-55821.png` | Photo-style trade counter receipt, paid by card | ok |
| `harbour-timber-inv-2291.pdf` | Timber invoice whose printed subtotal was keyed wrong | needs review: totals do not match the lines |
| `kestrel-electrical-inv-0077.pdf` | Electrical invoice with a zero-rated book line | needs review: one line's VAT is wrong, and the VAT number fails its check digits |

## Example output

One entry from `out/results.json` (line items cut to one):

```json
{
  "source": "samples/kestrel-electrical-inv-0077.pdf",
  "extracted_with": "demo (canned responses, no API call)",
  "status": "needs review",
  "invoice": {
    "document_type": "invoice",
    "supplier": {
      "name": "Kestrel Electrical Wholesale (sample)",
      "vat_number": "GB 987 6543 21",
      "address": "5 Falcon Way, Kestrel Park, KP3 9DD"
    },
    "invoice_number": "INV-0077",
    "issue_date": "2026-11-21",
    "due_date": "2026-12-21",
    "currency": "GBP",
    "line_items": [
      {
        "description": "Consumer unit, 10-way dual RCD",
        "quantity": 1.0,
        "unit_price": 89.5,
        "vat_rate": 20.0,
        "net": 89.5,
        "vat": 18.9,
        "gross": 108.4
      }
    ],
    "totals": { "net": 344.5, "vat": 63.5, "gross": 408.0 },
    "payment": {
      "method": "BACS bank transfer",
      "sort_code": "11-22-33",
      "account_number": "00055501",
      "reference": "KEW-0077",
      "terms": "30 days end of month"
    },
    "confidence": 0.94,
    "notes": []
  },
  "warnings": [
    {
      "code": "LINE_VAT_MISMATCH",
      "message": "Line 2 (Consumer unit, 10-way dual RCD): VAT at 20% of 89.50 is 17.90, but the line says 18.90.",
      "field": "line_items[1].vat"
    },
    {
      "code": "VAT_NUMBER_CHECKSUM",
      "message": "VAT number 'GB 987 6543 21' has the right shape but its check digits are wrong (likely a typo or a misread digit).",
      "field": "supplier.vat_number"
    }
  ]
}
```

## Validation rules

A document with no warnings is `ok`. Any warning makes it `needs review`.

| Code | Passes when |
|---|---|
| `LINE_NET_MISMATCH` | quantity × unit price = line net (within 1p) |
| `LINE_VAT_MISMATCH` | line VAT = net × rate, rounded to the penny (within 1p) |
| `LINE_GROSS_MISMATCH` | line gross = net + VAT (within 1p) |
| `TOTAL_NET_MISMATCH`, `TOTAL_VAT_MISMATCH`, `TOTAL_GROSS_MISMATCH` | the lines add up to the printed totals (within 2p, because VAT may be rounded per line or per invoice) |
| `TOTALS_DO_NOT_ADD_UP` | printed net + VAT = printed total due |
| `NO_LINE_ITEMS` | at least one line was read |
| `ISSUE_DATE_MISSING`, `ISSUE_DATE_INVALID`, `DUE_DATE_INVALID` | dates are present and are real `YYYY-MM-DD` dates (`2026-02-30` fails) |
| `DUE_BEFORE_ISSUE` | the due date is on or after the issue date |
| `INVOICE_NUMBER_MISSING` | an invoice has a number (receipts may not) |
| `CURRENCY_INVALID` | the currency is a three-letter ISO 4217 code |
| `VAT_NUMBER_FORMAT` | a UK VAT number is `GB` + 9 or 12 digits, `GBGD` + 000–499 or `GBHA` + 500–999 (`XI` for Northern Ireland). Other countries' numbers are not checked. |
| `VAT_NUMBER_CHECKSUM` | the 9-digit number passes HMRC's modulus 97 check (old and "9755" series) |
| `LOW_CONFIDENCE` | the model's own confidence is 0.7 or more |
| `DUPLICATE` | no earlier document has the same supplier and invoice number (for receipts without a number: same supplier, date and total). Names are compared ignoring case, punctuation and "Ltd"/"Limited". |

Tolerances live at the top of [`validation.py`](src/invoice_extractor/validation.py).

## Export formats

`invoice-extractor extract` writes these to `--out`:

| File | Contents |
|---|---|
| `results.json` | Every result (fields, warnings, status) and any files that failed |
| `invoices.csv` | One row per document: status, warnings, supplier, dates, totals, payment details |
| `line_items.csv` | One row per line item, with the source file and invoice number |
| `invoices.xlsx` | Sheets **Invoices** and **Line items**: real dates, `#,##0.00` money, frozen header, filters, status colour |
| `xero_bills.csv` | Bills in the layout of Xero's bill import template, **only for documents that are `ok`** |
| `report.html` | The results page shown above |

CSV files are UTF-8 with a byte order mark so Excel opens them cleanly.

### Xero bills CSV mapping

The file follows the column layout of Xero's bill import template. Nothing is sent to Xero: you
import the file yourself. Check it against the template in your own Xero organisation first,
because tax rate names and account codes vary between organisations.

| Xero column | Filled from |
|---|---|
| `*ContactName` | `supplier.name` |
| `POAddressLine1` | `supplier.address` |
| `*InvoiceNumber` | `invoice_number`, or `RCPT-<file name>` for a receipt without one |
| `*InvoiceDate` | `issue_date` as DD/MM/YYYY |
| `*DueDate` | `due_date`, or the issue date for a receipt (already paid) |
| `Description` | line `description` |
| `*Quantity` | line `quantity` |
| `*UnitAmount` | line `unit_price` (excluding VAT, so choose "tax exclusive" when importing) |
| `*AccountCode` | `--xero-account-code` (default `300`) |
| `*TaxType` | 20% → `20% (VAT on Expenses)`, 5% → `5% (VAT on Expenses)`, 0% → `Zero Rated Expenses` |
| `Currency` | `currency` |
| other columns | left blank |

## API usage

```bash
invoice-extractor serve --demo          # or without --demo, with ANTHROPIC_API_KEY set
```

Open <http://127.0.0.1:8000> for the upload page, or <http://127.0.0.1:8000/docs> for the
OpenAPI docs. From the command line:

```bash
curl -F "file=@samples/harbour-timber-inv-2291.pdf" http://127.0.0.1:8000/extract
```

`POST /extract` takes one file (multipart field `file`) and returns the same JSON as one entry of
`results.json`.

| Status | When |
|---|---|
| 200 | Read and checked (look at `status` and `warnings`) |
| 400 | Empty upload |
| 413 | Over 20 MB |
| 415 | Not a PDF, PNG, JPEG, GIF or WebP (judged by content, not the header) |
| 422 | The document could not be read (declined, truncated, or did not match the schema) |

While the server runs it remembers what it has read, so the same invoice uploaded twice gets a
`DUPLICATE` warning. That memory is in-process only and resets on restart. Under another ASGI
server, `create_app()` reads `INVOICE_EXTRACTOR_DEMO=1` to switch on demo mode.

## Tests

```bash
pip install -e ".[dev]"
pytest          # 102 tests, no network or API key needed
ruff check . && ruff format --check .
```

The tests cover the schema rules (closed objects, no unsupported keywords, union limit), every
validation rule with edge cases (penny rounding, tolerance boundaries, impossible dates, VAT check
digits, duplicate matching), the request the extractor builds, reply handling (thinking blocks,
refusals, truncation, schema mismatch), demo mode, all exports (including reading the XLSX back
with openpyxl), the API through FastAPI's `TestClient`, and the CLI end to end. CI runs them on
Python 3.11 and 3.12, then runs the demo.

## Limitations

- **Accuracy.** Vision models misread things: a smudged digit, a total on a second page, a
  handwritten note. The checks catch many errors because invoices carry their own arithmetic,
  but not all (for example a misread unit price on a line that still adds up). Keep a person in
  the loop for anything flagged, and spot-check the rest.
- **Privacy and data handling.** Outside demo mode every document is sent to the Anthropic API.
  Invoices contain names, addresses and bank details. Before using real documents, check that
  sending them fits your data protection obligations and your agreement with Anthropic, review
  the data retention terms for your API account, and never commit real invoices or `out/`
  folders to a repository. Demo mode sends nothing.
- **UK focus.** The VAT number check, the VAT rates in the Xero mapping and the date guidance in
  the prompt are UK specific. Other countries' VAT numbers pass through unchecked.
- **Duplicates** are found within one batch (CLI) or one server run (API), not against your
  accounting system.
- **One document per file.** A PDF holding several invoices is read as one.
- **Demo mode** only replays answers for the four samples.

## Roadmap

- Large backlogs through the Message Batches API, at lower cost.
- Duplicate checks against previously exported bills (a small SQLite index).
- Multi-invoice PDFs: split by page before extraction.
- Supplier memory: remember each supplier's VAT number and flag a change.
- QuickBooks and Sage export formats.

## License

[MIT](LICENSE) © 2026 Hira Tanveer
