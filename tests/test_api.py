"""PaperTrail test utilities and fixtures."""

from __future__ import annotations

import csv
import io
import sqlite3
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from papertrail import create_app


@pytest.fixture
def tmp_data_dir():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        yield Path(d)


@pytest.fixture
def app(tmp_data_dir):
    return create_app(data_dir=tmp_data_dir)


@pytest_asyncio.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


def _pdf_with_pages(*texts: str) -> bytes:
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as pdf:
        for text in texts:
            pdf.new_page().insert_text((72, 72), text)
        return pdf.tobytes()


@pytest.mark.asyncio
async def test_health(client):
    resp = await client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["app"] == "PaperTrail"


@pytest.mark.asyncio
async def test_ingest_and_ask(client):
    resp = await client.post(
        "/api/v1/ingest",
        json={
            "title": "test",
            "text": "FastAPI is a modern web framework for building APIs with Python.",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["chunks"] >= 1

    resp = await client.post("/api/v1/ask", json={"question": "What is FastAPI?"})
    assert resp.status_code == 200
    answer = resp.json()
    assert "answer" in answer
    assert "citations" in answer


@pytest.mark.asyncio
async def test_process_scan(client):
    resp = await client.post(
        "/api/v1/process",
        json={
            "text": "1/15 Office Depot $42.18\n1/16 GitHub Pro $4.00",
            "source": "test_receipt",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["row_count"] >= 1
    assert len(data["rows"]) >= 1


@pytest.mark.asyncio
async def test_export_csv(client):
    await client.post(
        "/api/v1/process",
        json={"text": "1/15 Office Depot $42.18", "source": "csv_test"},
    )
    resp = await client.get("/api/v1/export.csv")
    assert resp.status_code == 200
    assert "csv" in resp.headers.get("content-type", "")
    body = resp.text
    assert "date" in body


@pytest.mark.asyncio
async def test_search(client):
    await client.post(
        "/api/v1/ingest",
        json={"title": "search_test", "text": "Python is a programming language."},
    )
    resp = await client.get("/api/v1/search", params={"q": "python"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["query"] == "python"
    assert isinstance(data["results"], list)


@pytest.mark.asyncio
async def test_404(client):
    resp = await client.get("/api/v1/documents/999/pages/1")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_csv_export_neutralizes_formula_injection(client):
    # A receipt line whose description starts with "=" must not round-trip as a
    # live spreadsheet formula; the export must prefix it with "'".
    await client.post(
        "/api/v1/process",
        json={
            "text": '=HYPERLINK("http://evil.example","x") 1/15 $42.18',
            "source": "inj",
        },
    )
    resp = await client.get("/api/v1/export.csv")
    assert resp.status_code == 200
    body = resp.text
    assert "=HYPERLINK" not in body or "'=HYPERLINK" in body
    assert ",'=HYPERLINK" in body or "'=HYPERLINK" in body


@pytest.mark.asyncio
async def test_upload_scan_rejects_oversized_file(client):
    resp = await client.post(
        "/api/v1/upload",
        files={"file": ("big.txt", b"x" * (26 * 1024 * 1024), "text/plain")},
    )
    assert resp.status_code == 413


@pytest.mark.asyncio
async def test_ingest_rejects_oversized_text(client):
    resp = await client.post(
        "/api/v1/ingest",
        json={"title": "big", "text": "x" * 200_001},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_pdf_search_links_to_original_page_and_keeps_blank_pages(client):
    pdf = _pdf_with_pages("", "Structural beam schedule")
    upload = await client.post(
        "/api/v1/documents", files={"file": ("plans.pdf", pdf, "application/pdf")}
    )
    assert upload.status_code == 201
    document = upload.json()
    assert document["page_count"] == 2

    listed = (await client.get("/api/v1/documents")).json()
    assert listed[0]["page_count"] == 2

    found = await client.get("/api/v1/search", params={"q": "beam"})
    hit = found.json()["results"][0]
    assert hit["document_id"] == document["id"]
    assert hit["page_number"] == 2
    page = await client.get(
        f"/api/v1/documents/{hit['document_id']}/pages/{hit['page_number']}"
    )
    assert page.json()["text"] == "Structural beam schedule"

    blank = await client.get(f"/api/v1/documents/{document['id']}/pages/1")
    assert blank.status_code == 200
    assert blank.json()["text"] == ""


@pytest.mark.asyncio
async def test_pdf_indexing_rolls_back_if_a_page_cannot_be_saved(
    client, app, monkeypatch
):
    pdf = _pdf_with_pages("Foundation", "Elevations")
    db = app.state.db
    insert_document = db.insert_document

    def fail_on_second_page(*args, **kwargs):
        if kwargs.get("page_number") == 2:
            raise sqlite3.OperationalError("fixture write failure")
        return insert_document(*args, **kwargs)

    monkeypatch.setattr(db, "insert_document", fail_on_second_page)
    response = await client.post(
        "/api/v1/documents", files={"file": ("plans.pdf", pdf, "application/pdf")}
    )
    assert (await client.get("/api/v1/documents")).json() == []
    found = await client.get("/api/v1/search", params={"q": "foundation"})
    assert found.json()["results"] == []
    assert not list(app.state.settings.upload_dir.iterdir())
    assert response.status_code == 500
    assert "fixture write failure" not in response.text


@pytest.mark.asyncio
async def test_corrupt_image_upload_is_not_indexed(client, app):
    pytest.importorskip("pytesseract")
    response = await client.post(
        "/api/v1/documents", files={"file": ("broken.png", b"invalid", "image/png")}
    )
    assert response.status_code == 422
    assert (await client.get("/api/v1/documents")).json() == []
    assert not list(app.state.settings.upload_dir.iterdir())


@pytest.mark.asyncio
async def test_search_matches_non_ascii_terms(client):
    await client.post(
        "/api/v1/ingest", json={"title": "notes", "text": "東京の交通情報"}
    )
    response = await client.get("/api/v1/search", params={"q": "東京"})
    assert response.status_code == 200
    assert response.json()["results"][0]["filename"] == "notes #1"


@pytest.mark.asyncio
async def test_receipt_upload_checks_raw_byte_limit(client, app):
    app.state.settings.MAX_UPLOAD_BYTES = 16
    accepted = await client.post(
        "/api/v1/upload",
        files={"file": ("ok.txt", b"Target $25" + b" " * 6, "text/plain")},
    )
    assert accepted.status_code == 200

    rejected = await client.post(
        "/api/v1/upload", files={"file": ("too-large.txt", b"\xff" * 17, "text/plain")}
    )
    assert rejected.status_code == 413


@pytest.mark.asyncio
async def test_receipt_export_preserves_grouped_amounts_and_negative_dollars(client):
    response = await client.post(
        "/api/v1/process", json={"text": "1/15 Target $1,234.56\n1/16 Refund -$12"}
    )
    assert response.status_code == 200
    rows = response.json()["rows"]
    assert [(r["description"], r["amount"]) for r in rows] == [
        ("Target", "1234.56"),
        ("Refund", "-12"),
    ]
    exported = await client.get("/api/v1/export.csv")
    assert [r["amount"] for r in csv.DictReader(io.StringIO(exported.text))] == [
        "1234.56",
        "-12",
    ]


@pytest.mark.asyncio
async def test_workspace_serves_local_assets_and_original_pdf(client):
    response = await client.get("/")
    assert response.status_code == 200
    assert "Document inbox" in response.text
    assert (await client.get("/assets/inbox.js")).status_code == 200

    pdf = _pdf_with_pages("Page one")
    uploaded = await client.post(
        "/api/v1/documents", files={"file": ("plans.pdf", pdf, "application/pdf")}
    )
    document_id = uploaded.json()["id"]
    original = await client.get(f"/api/v1/documents/{document_id}/file")
    assert original.content == pdf
    assert original.headers["content-type"] == "application/pdf"
    assert original.headers["content-disposition"].startswith("inline;")


@pytest.mark.asyncio
async def test_reviewed_receipt_persists_and_exports_safely(client):
    parsed = await client.post(
        "/api/v1/upload", files={"file": ("shop.txt", b"1/15 Coffee $4.00")}
    )
    receipt_id = parsed.json()["receipt_id"]
    receipt = f"/api/v1/receipts/{receipt_id}"
    assert (await client.get("/api/v1/receipts")).json()[0]["source"] == "shop.txt"

    correction = {"date": "=1+1", "description": "=1+2", "amount": "-5.25"}
    invalid = await client.patch(
        f"{receipt}/rows/1", json={**correction, "amount": "=1+1"}
    )
    assert invalid.status_code == 422
    updated = await client.patch(f"{receipt}/rows/1", json=correction)
    assert updated.status_code == 200
    saved = (await client.get(receipt)).json()["rows"][0]
    assert {key: saved[key] for key in correction} == correction
    assert saved["raw"] == "1/15 Coffee $4.00"
    assert (await client.get("/api/v1/receipts/999")).status_code == 404
    assert (await client.patch(f"{receipt}/rows/2", json=correction)).status_code == 404

    await client.post("/api/v1/process", json={"text": "Unrelated item $2.00"})
    scoped = await client.get(f"{receipt}/export.csv")
    rows = list(csv.DictReader(io.StringIO(scoped.text)))
    assert len(rows) == 1
    assert (rows[0]["date"], rows[0]["description"], rows[0]["amount"]) == (
        "'=1+1",
        "'=1+2",
        "-5.25",
    )
