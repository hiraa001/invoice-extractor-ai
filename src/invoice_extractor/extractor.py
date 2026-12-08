"""Send one document to Claude and get an ``InvoiceData`` back.

One Messages API call per document:

* the document itself goes in as a base64 ``document`` block (PDF) or ``image`` block
  (PNG, JPEG, GIF, WebP), followed by a short text instruction;
* ``output_config.format`` carries the invoice JSON schema (structured outputs), so the
  reply is JSON that matches the schema rather than free text;
* the reply is parsed and validated with the same Pydantic model.

Why structured outputs and not a forced tool call: forcing a tool with
``tool_choice: {"type": "tool"}`` used to be the usual way to get JSON back, but the
newest models (including the default, Claude Sonnet 5.5) reject forced tool use with a
400. Structured outputs work on every current model and constrain the output to the
schema, so they are the simpler and more reliable choice here.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from .models import InvoiceData
from .schema import invoice_output_format

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_EFFORT = "medium"
# Base64 grows a file by a third; this keeps a request well inside the API's size limit.
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024

# Opt-in server-side retry on another model if the requested one declines a request.
# On a model without a fallback configured, "default" simply runs the model alone.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = """\
You read supplier invoices and till receipts for a small business's bookkeeping and
return what each document says as JSON in the required format.

Rules:
- Copy names, numbers and amounts exactly as printed. Never correct the document's
  arithmetic: if its totals do not add up, record the printed figures and say so in notes.
- Amounts are plain numbers without currency symbols or thousands separators.
- Dates are YYYY-MM-DD. UK documents write dates day first (03/11/2026 is 3 November 2026).
- vat_rate is a percentage: 20 for 20%, 5 for 5%, 0 for zero-rated or exempt lines.
- If a line shows no quantity, use 1 and put the line amount in unit_price.
- If a line shows no VAT amount, work it out from the line's rate.
- Use null for anything the document does not show; do not guess.
- confidence is low when text is blurred, cut off or handwritten."""

USER_INSTRUCTION = "Extract this document."

_MEDIA_SIGNATURES: list[tuple[bytes, str]] = [
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
]


class ExtractionError(Exception):
    """The document could not be turned into an ``InvoiceData``."""


def sniff_media_type(data: bytes) -> str | None:
    """Work out the file type from its first bytes, not from its name."""
    for signature, media_type in _MEDIA_SIGNATURES:
        if data.startswith(signature):
            return media_type
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True)
class Document:
    name: str
    media_type: str
    data: bytes

    @classmethod
    def from_bytes(cls, name: str, data: bytes) -> Document:
        if not data:
            raise ExtractionError(f"{name}: the file is empty.")
        if len(data) > MAX_DOCUMENT_BYTES:
            raise ExtractionError(
                f"{name}: the file is {len(data) / 1_048_576:.1f} MB; the limit is "
                f"{MAX_DOCUMENT_BYTES // 1_048_576} MB."
            )
        media_type = sniff_media_type(data)
        if media_type is None:
            raise ExtractionError(f"{name}: not a PDF, PNG, JPEG, GIF or WebP file.")
        return cls(name=name, media_type=media_type, data=data)

    @classmethod
    def from_path(cls, path: str | Path) -> Document:
        path = Path(path)
        return cls.from_bytes(path.as_posix(), path.read_bytes())

    def content_block(self) -> dict[str, Any]:
        """The Messages API content block for this file."""
        encoded = base64.standard_b64encode(self.data).decode("ascii")
        block_type = "document" if self.media_type == "application/pdf" else "image"
        return {
            "type": block_type,
            "source": {"type": "base64", "media_type": self.media_type, "data": encoded},
        }


class _MessagesAPI(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class _Beta(Protocol):
    @property
    def messages(self) -> _MessagesAPI: ...


class MessagesClient(Protocol):
    """The slice of ``anthropic.Anthropic`` this module uses (so tests can fake it)."""

    @property
    def messages(self) -> _MessagesAPI: ...

    @property
    def beta(self) -> _Beta: ...


class InvoiceExtractor:
    """Turns one ``Document`` into ``InvoiceData`` with a single Messages API call."""

    def __init__(
        self,
        client: MessagesClient,
        model: str = DEFAULT_MODEL,
        *,
        effort: str | None = DEFAULT_EFFORT,
        max_tokens: int = 16000,
        server_fallback: bool = True,
    ) -> None:
        self.client = client
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.server_fallback = server_fallback

    @property
    def label(self) -> str:
        return self.model

    def build_request(self, document: Document) -> dict[str, Any]:
        """Keyword arguments for ``messages.create`` (kept separate so it can be tested)."""
        output_config: dict[str, Any] = {"format": invoice_output_format()}
        if self.effort:
            output_config["effort"] = self.effort

        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": SYSTEM_PROMPT,
            "output_config": output_config,
            "messages": [
                {
                    "role": "user",
                    # The document goes before the instruction, as the PDF docs recommend.
                    "content": [
                        document.content_block(),
                        {"type": "text", "text": USER_INSTRUCTION},
                    ],
                }
            ],
        }
        if self.server_fallback:
            request["betas"] = [FALLBACK_BETA]
            request["fallbacks"] = "default"
        return request

    def extract(self, document: Document) -> InvoiceData:
        request = self.build_request(document)
        # Server-side fallback is a beta parameter, so it goes through client.beta.
        api = self.client.beta.messages if self.server_fallback else self.client.messages
        response = api.create(**request)

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
            raise ExtractionError(
                f"{document.name}: the model declined the request (category: {category})."
            )
        if response.stop_reason == "max_tokens":
            raise ExtractionError(
                f"{document.name}: the reply hit max_tokens ({self.max_tokens}) before the "
                "JSON was complete."
            )

        # Thinking blocks may come first; the JSON answer is the text block.
        text = next((block.text for block in response.content if block.type == "text"), None)
        if text is None:
            raise ExtractionError(f"{document.name}: the reply contained no JSON text.")
        try:
            return InvoiceData.model_validate_json(text)
        except ValidationError as error:
            raise ExtractionError(
                f"{document.name}: the reply did not match the invoice schema: {error}"
            ) from error


def create_client() -> MessagesClient:
    """A real Anthropic client. Reads ANTHROPIC_API_KEY (or other SDK credentials)."""
    import anthropic

    return anthropic.Anthropic()


def model_from_env() -> str:
    return os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
