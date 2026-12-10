"""PaperTrail — document upload and management (plans domain)."""

from __future__ import annotations

import logging
import sqlite3
import uuid
from contextlib import ExitStack
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from papertrail.adapters.search import ExtractionUnavailable
from papertrail.core.models import DocumentInfo, UploadResponse

router = APIRouter(prefix="/api/v1", tags=["documents"])
logger = logging.getLogger(__name__)


@router.get("/documents", response_model=list[DocumentInfo])
def list_documents(request: Request):
    return request.app.state.search_index.list_documents()


@router.post("/documents", response_model=UploadResponse, status_code=201)
def upload_document(request: Request, file: Annotated[UploadFile, File()]):
    """Save and index an uploaded plan after extracting its page text."""
    idx = request.app.state.search_index
    settings = request.app.state.settings

    filename = Path(file.filename or "document.pdf").name
    ext = Path(filename).suffix.lower()
    if ext not in settings.SUPPORTED_PLAN_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format {ext}. Supported: {', '.join(sorted(settings.SUPPORTED_PLAN_EXTENSIONS))}",
        )

    stored_name = f"{uuid.uuid4().hex}{ext}"
    stored_path = settings.upload_dir / stored_name
    with ExitStack() as cleanup:
        _save_upload(file, stored_path, settings.MAX_UPLOAD_BYTES, cleanup)
        try:
            pages = idx.extract_pages(stored_path)
        except ExtractionUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Document text extraction failed")
            raise HTTPException(
                status_code=422, detail="Could not process document"
            ) from exc

        try:
            document_id = idx.add_pdf_pages(filename, pages, str(stored_path))
        except sqlite3.Error as exc:
            logger.exception("Document indexing failed")
            raise HTTPException(
                status_code=500, detail="Could not save document"
            ) from exc
        cleanup.pop_all()

    return UploadResponse(id=document_id, filename=filename, page_count=len(pages))


def _save_upload(
    file: UploadFile, path: Path, max_bytes: int, cleanup: ExitStack
) -> None:
    bytes_written = 0
    with path.open("xb") as out:
        cleanup.callback(path.unlink, missing_ok=True)
        while chunk := file.file.read(1024 * 1024):
            bytes_written += len(chunk)
            if bytes_written > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds the {max_bytes}-byte upload limit",
                )
            out.write(chunk)


@router.get("/documents/{document_id}/pages/{page_number}")
def get_page(request: Request, document_id: int, page_number: int):
    text = request.app.state.search_index.get_page_text(document_id, page_number)
    if text is None:
        raise HTTPException(status_code=404, detail="Page not found")
    return {"document_id": document_id, "page_number": page_number, "text": text}


@router.get("/documents/{document_id}/file", response_class=FileResponse)
def get_original(request: Request, document_id: int):
    """Open the locally stored source document."""
    doc = request.app.state.db.get_document(document_id)
    if not doc or doc["domain"] != "plan" or not doc["storage_path"]:
        raise HTTPException(status_code=404, detail="Source file not found")

    path = Path(doc["storage_path"]).resolve()
    upload_root = request.app.state.settings.upload_dir.resolve()
    if not path.is_relative_to(upload_root) or not path.is_file():
        raise HTTPException(status_code=404, detail="Source file not found")
    return FileResponse(
        path,
        filename=doc["title"],
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )
