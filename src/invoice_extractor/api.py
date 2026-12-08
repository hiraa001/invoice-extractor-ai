"""A small web API: ``POST /extract`` takes one upload and returns the checked JSON.

Run it with ``invoice-extractor serve`` (add ``--demo`` to try it without an API key).
"""

from __future__ import annotations

import os
from collections.abc import Callable

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from .extractor import (
    MAX_DOCUMENT_BYTES,
    Document,
    ExtractionError,
    InvoiceExtractor,
    create_client,
    model_from_env,
    sniff_media_type,
)
from .models import ExtractionResult
from .validation import DuplicateIndex, finalise


def _extractor_from_env() -> InvoiceExtractor:
    if os.environ.get("INVOICE_EXTRACTOR_DEMO") == "1":
        from .demo import DemoExtractor

        return DemoExtractor()
    return InvoiceExtractor(create_client(), model=model_from_env())


def create_app(extractor: InvoiceExtractor | None = None) -> FastAPI:
    app = FastAPI(
        title="invoice-extractor-ai",
        summary="Read an invoice or receipt with Claude and return validated data.",
    )
    get_extractor: Callable[[], InvoiceExtractor]
    if extractor is not None:
        get_extractor = lambda: extractor  # noqa: E731
    else:
        cached: list[InvoiceExtractor] = []

        def get_extractor() -> InvoiceExtractor:
            # Built on first use, so the page loads even before a key is configured.
            if not cached:
                cached.append(_extractor_from_env())
            return cached[0]

    # Flags the same invoice uploaded twice while this server is running (in memory only).
    duplicates = DuplicateIndex()

    @app.get("/", response_class=HTMLResponse)
    def upload_page() -> str:
        return UPLOAD_PAGE

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/extract")
    async def extract(file: UploadFile = File(...)) -> ExtractionResult:  # noqa: B008
        data = await file.read(MAX_DOCUMENT_BYTES + 1)
        name = file.filename or "upload"
        if not data:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
        if len(data) > MAX_DOCUMENT_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Files up to {MAX_DOCUMENT_BYTES // 1_048_576} MB are accepted.",
            )
        if sniff_media_type(data) is None:
            raise HTTPException(
                status_code=415, detail="Upload a PDF, PNG, JPEG, GIF or WebP file."
            )

        current = get_extractor()
        try:
            invoice = current.extract(Document.from_bytes(name, data))
        except ExtractionError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return finalise(name, invoice, current.label, duplicates)

    return app


UPLOAD_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Invoice extractor</title>
<style>
:root { --bg:#f6f7f9; --card:#fff; --ink:#1d2433; --muted:#667085; --line:#e4e7ec;
  --accent:#3538cd; --ok:#067647; --rv:#93370d; }
@media (prefers-color-scheme: dark) { :root { --bg:#0f131a; --card:#171c26; --ink:#e6e9ef;
  --muted:#98a2b3; --line:#2a3140; --accent:#a4bcfd; --ok:#75e0a7; --rv:#fec84b; } }
body { margin:0; background:var(--bg); color:var(--ink);
  font:15px/1.5 "Segoe UI", system-ui, -apple-system, sans-serif; }
main { max-width:760px; margin:0 auto; padding:32px 16px; }
form { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:20px;
  display:flex; gap:12px; flex-wrap:wrap; align-items:center; }
button { background:var(--accent); color:#fff; border:0; border-radius:8px; padding:9px 18px;
  font:inherit; cursor:pointer; }
button:disabled { opacity:.6; cursor:wait; }
.muted { color:var(--muted); }
#status { font-weight:600; margin:18px 0 6px; }
.ok { color:var(--ok); } .review { color:var(--rv); }
pre { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px;
  overflow:auto; font-size:13px; max-height:60vh; }
</style></head>
<body><main>
<h1>Invoice extractor</h1>
<p class="muted">Upload one invoice or receipt (PDF, PNG, JPEG, GIF or WebP). The file is sent
to the Claude API to be read, then checked. Use synthetic or non-sensitive documents when trying
it out.</p>
<form id="form"><input type="file" name="file" accept=".pdf,image/*" required>
<button type="submit">Extract</button></form>
<p id="status"></p><ul id="warnings"></ul><pre id="output" hidden></pre>
<script>
const form = document.getElementById("form");
const status = document.getElementById("status");
const warnings = document.getElementById("warnings");
const output = document.getElementById("output");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true; status.textContent = "Reading..."; status.className = "";
  warnings.replaceChildren(); output.hidden = true;
  try {
    const response = await fetch("/extract", { method: "POST", body: new FormData(form) });
    const body = await response.json();
    if (!response.ok) { status.textContent = "Error: " + (body.detail || response.status); return; }
    status.textContent = "Status: " + body.status;
    status.className = body.status === "ok" ? "ok" : "review";
    for (const w of body.warnings) {
      const li = document.createElement("li");
      li.textContent = w.code + ": " + w.message;
      warnings.append(li);
    }
    output.textContent = JSON.stringify(body, null, 2); output.hidden = false;
  } catch (error) {
    status.textContent = "Error: " + error;
  } finally { button.disabled = false; }
});
</script>
</main></body></html>
"""
