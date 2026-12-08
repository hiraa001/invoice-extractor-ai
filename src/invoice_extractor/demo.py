"""Offline demo mode: a stand-in for the Anthropic client.

``FakeClient`` answers ``messages.create`` with canned JSON replies for the bundled
sample documents, so the whole pipeline (request building, schema validation, checks,
exports, report) runs without an API key or network.

The canned answers live in ``demo_data/recordings.json``, keyed by the SHA-256 of each
sample file. They were written to match the synthetic samples (see
``scripts/make_samples.py``); they are not output captured from a live model.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any

from .extractor import ExtractionError, InvoiceExtractor

DEMO_LABEL = "demo (canned responses, no API call)"


@dataclass
class FakeText:
    text: str
    type: str = "text"


@dataclass
class FakeMessage:
    content: list[Any]
    stop_reason: str = "end_turn"
    stop_details: Any = None


@cache
def recordings() -> dict[str, dict[str, Any]]:
    text = (
        resources.files("invoice_extractor")
        .joinpath("demo_data/recordings.json")
        .read_text(encoding="utf-8")
    )
    return json.loads(text)


def _document_digest(request: dict[str, Any]) -> str:
    for block in request["messages"][-1]["content"]:
        if block["type"] in ("document", "image"):
            return hashlib.sha256(base64.b64decode(block["source"]["data"])).hexdigest()
    raise ExtractionError("The request contains no document or image block.")


@dataclass
class _FakeMessages:
    owner: FakeClient

    def create(self, **request: Any) -> FakeMessage:
        self.owner.requests.append(request)
        recording = recordings().get(_document_digest(request))
        if recording is None:
            raise ExtractionError(
                "Demo mode only knows the bundled sample documents in samples/. "
                "Set ANTHROPIC_API_KEY and drop --demo to read your own files."
            )
        return FakeMessage(content=[FakeText(json.dumps(recording["output"]))])


@dataclass
class _FakeBeta:
    messages: _FakeMessages


@dataclass
class FakeClient:
    """Implements the ``messages.create`` / ``beta.messages.create`` calls the extractor makes."""

    requests: list[dict[str, Any]] = field(default_factory=list)

    @property
    def messages(self) -> _FakeMessages:
        return _FakeMessages(self)

    @property
    def beta(self) -> _FakeBeta:
        return _FakeBeta(_FakeMessages(self))


class DemoExtractor(InvoiceExtractor):
    """The real extractor wired to ``FakeClient``: same request, canned answer."""

    def __init__(self) -> None:
        super().__init__(FakeClient())

    @property
    def label(self) -> str:
        return DEMO_LABEL
