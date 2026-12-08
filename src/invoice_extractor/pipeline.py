"""Run a batch: extract each document, check it, and write every output file."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .exports import DEFAULT_XERO_ACCOUNT_CODE, write_csv, write_xero_bills_csv, write_xlsx
from .extractor import Document, ExtractionError, InvoiceExtractor
from .models import ExtractionResult
from .report import render_report
from .validation import DuplicateIndex, finalise


@dataclass
class Failure:
    source: str
    error: str


@dataclass
class Batch:
    results: list[ExtractionResult] = field(default_factory=list)
    failures: list[Failure] = field(default_factory=list)
    documents: dict[str, Document] = field(default_factory=dict)


def process(documents: Iterable[Document], extractor: InvoiceExtractor) -> Batch:
    """Extract and validate each document. One bad file does not stop the batch."""
    batch = Batch()
    duplicates = DuplicateIndex()
    for document in documents:
        batch.documents[document.name] = document
        try:
            invoice = extractor.extract(document)
        except ExtractionError as error:
            batch.failures.append(Failure(document.name, str(error)))
            continue
        except Exception as error:  # e.g. anthropic.APIError: report it, keep going.
            batch.failures.append(Failure(document.name, f"{type(error).__name__}: {error}"))
            continue
        batch.results.append(finalise(document.name, invoice, extractor.label, duplicates))
    return batch


def write_outputs(
    batch: Batch,
    out_dir: Path,
    *,
    xero_account_code: str = DEFAULT_XERO_ACCOUNT_CODE,
    demo: bool = False,
) -> dict[str, Path]:
    """Write results.json, the CSVs, the workbook, the Xero file and report.html."""
    out_dir.mkdir(parents=True, exist_ok=True)

    results_path = out_dir / "results.json"
    payload = {
        "results": [r.model_dump(mode="json") for r in batch.results],
        "failures": [{"source": f.source, "error": f.error} for f in batch.failures],
    }
    results_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    invoices_csv, lines_csv = write_csv(batch.results, out_dir)
    xero_path, _skipped = write_xero_bills_csv(
        batch.results, out_dir / "xero_bills.csv", xero_account_code
    )
    report_path = out_dir / "report.html"
    report_path.write_text(
        render_report(batch.results, batch.failures, batch.documents, demo=demo),
        encoding="utf-8",
    )
    return {
        "results": results_path,
        "invoices_csv": invoices_csv,
        "line_items_csv": lines_csv,
        "xlsx": write_xlsx(batch.results, out_dir / "invoices.xlsx"),
        "xero": xero_path,
        "report": report_path,
    }
