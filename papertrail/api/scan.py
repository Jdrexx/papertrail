"""PaperTrail — receipt/invoice scanning and CSV export."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Path, Request, UploadFile
from fastapi.responses import StreamingResponse

from papertrail.core.models import (
    ExtractedRow,
    ProcessRequest,
    ProcessResponse,
    ReceiptRowEdit,
    ReceiptSummary,
)

router = APIRouter(prefix="/api/v1", tags=["scan"])


@router.post("/process", response_model=ProcessResponse)
def process(req: ProcessRequest, request: Request):
    parser = request.app.state.receipt_parser
    receipt_id, rows = parser.process_and_store(req.text, req.source)
    return ProcessResponse(receipt_id=receipt_id, row_count=len(rows), rows=rows)


@router.post("/upload", response_model=ProcessResponse)
def upload_scan(request: Request, file: Annotated[UploadFile, File()]):
    """Parse and store a bounded UTF-8 receipt upload."""
    settings = request.app.state.settings
    content = file.file.read(settings.MAX_UPLOAD_BYTES + 1)
    if len(content) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.MAX_UPLOAD_BYTES}-byte upload limit",
        )
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=422, detail="Expected a UTF-8 text file"
        ) from exc
    parser = request.app.state.receipt_parser
    receipt_id, rows = parser.process_and_store(text, file.filename or "upload")
    return ProcessResponse(receipt_id=receipt_id, row_count=len(rows), rows=rows)


@router.get("/receipts", response_model=list[ReceiptSummary])
def list_receipts(request: Request):
    """List the receipts available for review."""
    return request.app.state.receipt_parser.list_receipts()


@router.get("/receipts/{receipt_id}", response_model=ProcessResponse)
def get_receipt(request: Request, receipt_id: int):
    """Read the current rows for a saved receipt."""
    rows = request.app.state.receipt_parser.get_receipt(receipt_id)
    if rows is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return ProcessResponse(receipt_id=receipt_id, row_count=len(rows), rows=rows)


@router.patch("/receipts/{receipt_id}/rows/{row_number}", response_model=ExtractedRow)
def update_receipt_row(
    request: Request,
    receipt_id: int,
    row_number: Annotated[int, Path(ge=1)],
    edit: ReceiptRowEdit,
):
    """Save corrections to one receipt row."""
    row = request.app.state.receipt_parser.update_row(receipt_id, row_number, edit)
    if row is None:
        raise HTTPException(status_code=404, detail="Receipt row not found")
    return row


@router.get("/receipts/{receipt_id}/export.csv")
def export_receipt(request: Request, receipt_id: int):
    """Download one receipt as CSV."""
    parser = request.app.state.receipt_parser
    rows = parser.get_receipt(receipt_id)
    if rows is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return _csv_response(parser.to_csv(rows), f"papertrail-receipt-{receipt_id}.csv")


@router.get("/export.csv")
def export_csv(request: Request):
    csv_content = request.app.state.receipt_parser.to_csv()
    return _csv_response(csv_content, "papertrail_export.csv")


def _csv_response(csv_content: str, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iter([csv_content]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
