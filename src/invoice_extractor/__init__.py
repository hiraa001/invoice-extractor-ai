"""Read invoices and receipts with Claude and turn them into validated, structured data."""

from .extractor import Document, ExtractionError, InvoiceExtractor
from .models import ExtractionResult, InvoiceData, LineItem, Supplier, Totals, ValidationWarning
from .validation import DuplicateIndex, validate_invoice

__all__ = [
    "Document",
    "DuplicateIndex",
    "ExtractionError",
    "ExtractionResult",
    "InvoiceData",
    "InvoiceExtractor",
    "LineItem",
    "Supplier",
    "Totals",
    "ValidationWarning",
    "validate_invoice",
]

__version__ = "0.1.0"
