from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from conftest import SAMPLES, invoice_dict
from invoice_extractor.demo import DemoExtractor, FakeClient, recordings
from invoice_extractor.extractor import (
    DEFAULT_MODEL,
    FALLBACK_BETA,
    MAX_DOCUMENT_BYTES,
    Document,
    ExtractionError,
    InvoiceExtractor,
    sniff_media_type,
)

PDF = b"%PDF-1.4 minimal"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def text(value: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=value)


@dataclass
class ScriptedClient:
    """Returns prepared responses in order and records every request."""

    responses: list[Any]
    requests: list[dict[str, Any]] = field(default_factory=list)
    used_beta: list[bool] = field(default_factory=list)

    def _create(self, beta: bool):
        def create(**kwargs: Any) -> Any:
            self.requests.append(kwargs)
            self.used_beta.append(beta)
            return self.responses.pop(0)

        return create

    @property
    def messages(self):
        return SimpleNamespace(create=self._create(beta=False))

    @property
    def beta(self):
        return SimpleNamespace(messages=SimpleNamespace(create=self._create(beta=True)))


def reply(*content: Any, stop_reason: str = "end_turn", stop_details: Any = None):
    return SimpleNamespace(
        content=list(content), stop_reason=stop_reason, stop_details=stop_details
    )


# --- documents -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "media_type"),
    [
        (PDF, "application/pdf"),
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0rest", "image/jpeg"),
        (b"GIF89a....", "image/gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"hello", None),
    ],
)
def test_media_type_comes_from_the_bytes(data, media_type):
    assert sniff_media_type(data) == media_type


def test_file_name_does_not_decide_the_type():
    document = Document.from_bytes("invoice.png", PDF)
    assert document.media_type == "application/pdf"


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"", "empty"), (b"plain text", "not a PDF"), (PDF + b"x" * MAX_DOCUMENT_BYTES, "limit")],
)
def test_unusable_files_are_rejected(data, message):
    with pytest.raises(ExtractionError, match=message):
        Document.from_bytes("f", data)


def test_pdf_becomes_a_base64_document_block():
    block = Document.from_bytes("a.pdf", PDF).content_block()
    assert block["type"] == "document"
    assert block["source"] == {
        "type": "base64",
        "media_type": "application/pdf",
        "data": base64.standard_b64encode(PDF).decode(),
    }


def test_image_becomes_a_base64_image_block():
    block = Document.from_bytes("a.png", PNG).content_block()
    assert block["type"] == "image"
    assert block["source"]["media_type"] == "image/png"
    assert "\n" not in block["source"]["data"]


# --- request -------------------------------------------------------------------------


def test_request_shape_uses_structured_outputs():
    extractor = InvoiceExtractor(ScriptedClient([]))
    request = extractor.build_request(Document.from_bytes("a.pdf", PDF))

    assert request["model"] == DEFAULT_MODEL == "claude-sonnet-5-5"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert request["output_config"]["effort"] == "medium"
    # Nothing the newest models reject: no forced tool use, no sampling parameters.
    for key in ("tools", "tool_choice", "temperature", "top_p", "top_k"):
        assert key not in request
    # The document comes before the instruction; no assistant prefill.
    [message] = request["messages"]
    assert message["role"] == "user"
    assert [block["type"] for block in message["content"]] == ["document", "text"]


def test_server_fallback_is_opt_out():
    document = Document.from_bytes("a.pdf", PDF)
    with_fallback = InvoiceExtractor(ScriptedClient([])).build_request(document)
    without = InvoiceExtractor(ScriptedClient([]), server_fallback=False).build_request(document)
    assert with_fallback["betas"] == [FALLBACK_BETA]
    assert with_fallback["fallbacks"] == "default"
    assert "betas" not in without and "fallbacks" not in without


def test_effort_can_be_left_out():
    request = InvoiceExtractor(ScriptedClient([]), effort=None).build_request(
        Document.from_bytes("a.png", PNG)
    )
    assert "effort" not in request["output_config"]


# --- response handling ---------------------------------------------------------------


def test_extract_parses_the_json_reply_and_skips_thinking_blocks():
    client = ScriptedClient(
        [reply(SimpleNamespace(type="thinking", thinking=""), text(json.dumps(invoice_dict())))]
    )
    invoice = InvoiceExtractor(client).extract(Document.from_bytes("a.pdf", PDF))
    assert invoice.invoice_number == "INV-1"
    assert client.used_beta == [True]


def test_without_fallback_the_plain_messages_api_is_used():
    client = ScriptedClient([reply(text(json.dumps(invoice_dict())))])
    InvoiceExtractor(client, server_fallback=False).extract(Document.from_bytes("a.pdf", PDF))
    assert client.used_beta == [False]
    assert "betas" not in client.requests[0]


def test_refusal_is_reported_with_its_category():
    client = ScriptedClient(
        [reply(stop_reason="refusal", stop_details=SimpleNamespace(category="general_harms"))]
    )
    with pytest.raises(ExtractionError, match=r"declined.*general_harms"):
        InvoiceExtractor(client).extract(Document.from_bytes("a.pdf", PDF))


def test_truncated_reply_is_an_error():
    client = ScriptedClient([reply(text('{"document_type": "inv'), stop_reason="max_tokens")])
    with pytest.raises(ExtractionError, match="max_tokens"):
        InvoiceExtractor(client).extract(Document.from_bytes("a.pdf", PDF))


def test_reply_that_breaks_the_schema_is_an_error():
    bad = invoice_dict(confidence=3)
    client = ScriptedClient([reply(text(json.dumps(bad)))])
    with pytest.raises(ExtractionError, match="did not match"):
        InvoiceExtractor(client).extract(Document.from_bytes("a.pdf", PDF))


def test_reply_without_text_is_an_error():
    client = ScriptedClient([reply()])
    with pytest.raises(ExtractionError, match="no JSON"):
        InvoiceExtractor(client).extract(Document.from_bytes("a.pdf", PDF))


# --- demo mode -----------------------------------------------------------------------


def test_every_sample_has_a_recording():
    sources = {r["source"] for r in recordings().values()}
    assert sources == {p.name for p in SAMPLES.iterdir() if p.is_file()}


def test_demo_extractor_reads_each_sample_through_the_real_request_path():
    extractor = DemoExtractor()
    for path in sorted(SAMPLES.iterdir()):
        invoice = extractor.extract(Document.from_path(path))
        assert invoice.supplier.name.endswith("(sample)")
    assert isinstance(extractor.client, FakeClient)
    assert len(extractor.client.requests) == 4
    assert all("output_config" in r for r in extractor.client.requests)


def test_demo_mode_refuses_unknown_files():
    with pytest.raises(ExtractionError, match="Demo mode only knows"):
        DemoExtractor().extract(Document.from_bytes("mine.pdf", PDF))
