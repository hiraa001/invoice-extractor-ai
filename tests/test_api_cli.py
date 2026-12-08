from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from conftest import SAMPLES
from invoice_extractor.api import create_app
from invoice_extractor.cli import expand_paths, main
from invoice_extractor.demo import DemoExtractor
from invoice_extractor.extractor import MAX_DOCUMENT_BYTES

HARBOUR = SAMPLES / "harbour-timber-inv-2291.pdf"
NORTHFIELD = SAMPLES / "northfield-building-supplies-inv-10482.pdf"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(DemoExtractor()))


def upload(client: TestClient, name: str, data: bytes, content_type: str = "application/pdf"):
    return client.post("/extract", files={"file": (name, data, content_type)})


def test_upload_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "<form" in response.text and "/extract" in response.text


def test_extract_returns_checked_json(client):
    response = upload(client, HARBOUR.name, HARBOUR.read_bytes())
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "needs review"
    assert body["invoice"]["invoice_number"] == "INV-2291"
    assert body["invoice"]["totals"]["gross"] == 859.8
    assert "TOTAL_NET_MISMATCH" in [w["code"] for w in body["warnings"]]
    assert body["extracted_with"].startswith("demo")


def test_same_invoice_uploaded_twice_is_flagged(client):
    first = upload(client, NORTHFIELD.name, NORTHFIELD.read_bytes()).json()
    second = upload(client, "copy.pdf", NORTHFIELD.read_bytes()).json()
    assert first["status"] == "ok"
    assert [w["code"] for w in second["warnings"]] == ["DUPLICATE"]


def test_upload_type_comes_from_content_not_header(client):
    response = upload(client, "notes.pdf", b"just some text", "application/pdf")
    assert response.status_code == 415


def test_empty_upload(client):
    assert upload(client, "empty.pdf", b"").status_code == 400


def test_oversized_upload(client):
    data = b"%PDF-" + b"0" * MAX_DOCUMENT_BYTES
    assert upload(client, "big.pdf", data).status_code == 413


def test_extraction_failure_is_a_422(client):
    response = upload(client, "unknown.pdf", b"%PDF-1.4 not a sample")
    assert response.status_code == 422
    assert "Demo mode only knows" in response.json()["detail"]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


# --- CLI -----------------------------------------------------------------------------


def test_cli_demo_run_writes_every_output(tmp_path, capsys):
    out = tmp_path / "out"
    code = main(["extract", str(SAMPLES / "*"), "--out", str(out), "--demo"])
    assert code == 0

    expected = {
        "results.json",
        "invoices.csv",
        "line_items.csv",
        "invoices.xlsx",
        "xero_bills.csv",
        "report.html",
    }
    assert {p.name for p in out.iterdir()} == expected

    payload = json.loads((out / "results.json").read_text(encoding="utf-8"))
    statuses = {r["invoice"]["invoice_number"]: r["status"] for r in payload["results"]}
    assert statuses == {
        "R-55821": "ok",
        "INV-10482": "ok",
        "INV-2291": "needs review",
        "INV-0077": "needs review",
    }
    report = (out / "report.html").read_text(encoding="utf-8")
    assert "Demo mode." in report and "data:image/png;base64," in report

    printed = capsys.readouterr().out
    assert "Demo mode" in printed and "VAT_NUMBER_CHECKSUM" in printed


def test_cli_reports_unreadable_files_without_stopping(tmp_path, capsys):
    stray = tmp_path / "scan.pdf"
    stray.write_bytes(b"%PDF-1.4 not one of the samples")
    code = main(["extract", str(HARBOUR), str(stray), "--out", str(tmp_path / "o"), "--demo"])
    assert code == 1
    payload = json.loads((tmp_path / "o" / "results.json").read_text(encoding="utf-8"))
    assert len(payload["results"]) == 1 and len(payload["failures"]) == 1
    assert "FAILED" in capsys.readouterr().out


def test_cli_rejects_a_pattern_that_matches_nothing(tmp_path, capsys):
    assert main(["extract", str(tmp_path / "*.pdf"), "--demo"]) == 2
    assert "No files match" in capsys.readouterr().err


def test_expand_paths_globs_and_drops_repeats():
    paths = expand_paths([str(SAMPLES / "*.pdf"), str(HARBOUR)])
    assert len(paths) == 3
    assert paths == sorted(paths)
