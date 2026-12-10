# PaperTrail — Local Document Intelligence

**Upload, extract, search, and analyze documents — all local, no cloud.**

PaperTrail merges three existing tools into one unified platform:

| Source                  | Domain              | Core Capability                                             |
| ----------------------- | ------------------- | ----------------------------------------------------------- |
| **ArchPlanReview**      | Plans & PDFs        | Upload PDFs/images, extract text (PyMuPDF/OCR), FTS5 search |
| **Knowledge Assistant** | Notes & Docs        | Ingest text, chunk, keyword-retrieval Q&A with citations    |
| **ScanExcel**           | Receipts & Invoices | Parse unstructured text into structured rows, CSV export    |

**What they share:** FastAPI backend, SQLite storage, no cloud, no API keys.

---

## Quick Start

```bash
cd papertrail
pip install -e .
uvicorn papertrail:app --host 127.0.0.1 --port 8000 --reload
```

Open **http://127.0.0.1:8000** for the document inbox or **http://127.0.0.1:8000/docs** for the interactive API browser.

### Optional Extras

```bash
pip install -e ".[plans]"   # Extract embedded text from PDFs
pip install -e ".[ocr]"     # Extract text from images (requires Tesseract binary)
pip install -e ".[dev]"     # Development dependencies
```

### Review a file

Drop a PDF, an image, or a UTF-8 `.txt` receipt into the inbox. Search for a
phrase from the document and select its page citation to read the extracted
text or open the original at that page. Image extraction requires the OCR extra
and a locally installed Tesseract binary.

To review a receipt, upload a text file, paste receipt text, or extract rows from
an open source page. Each row shows the original line while you correct the date,
description, and amount. Save each edited row before downloading the current
receipt or exporting all receipts. Corrections persist in the local database.

See the [labeled benchmark](benchmarks/README.md) for reproducible citation and
receipt accuracy results.

---

## API

All endpoints under `/api/v1/`.

| Method | Endpoint                           | Description                                  |
| ------ | ---------------------------------- | -------------------------------------------- |
| GET    | `/api/v1/health`                   | Health check with document counts by domain  |
| POST   | `/api/v1/documents`                | Upload PDF/image for text extraction         |
| GET    | `/api/v1/documents`                | List uploaded plan documents                 |
| GET    | `/api/v1/documents/{id}/pages/{n}` | Get extracted page text                      |
| GET    | `/api/v1/documents/{id}/file`      | Open the original PDF/image                  |
| POST   | `/api/v1/ingest`                   | Ingest text as knowledge chunks              |
| POST   | `/api/v1/ask`                      | Ask a question against ingested chunks       |
| POST   | `/api/v1/process`                  | Parse unstructured text into structured rows |
| POST   | `/api/v1/upload`                   | Upload a UTF-8 text file for row extraction  |
| GET    | `/api/v1/receipts`                 | List stored receipts                         |
| GET    | `/api/v1/receipts/{id}`            | Read current rows for a receipt              |
| PATCH  | `/api/v1/receipts/{id}/rows/{n}`   | Save a row correction (rows start at 1)      |
| GET    | `/api/v1/receipts/{id}/export.csv` | Export one receipt as CSV                    |
| GET    | `/api/v1/export.csv`               | Export all receipt rows as CSV               |
| GET    | `/api/v1/search`                   | Full-text search across all domains          |

For a plan-page search result, use `document_id` and `page_number` to retrieve
the matching page from `/api/v1/documents/{id}/pages/{n}`.

---

## Architecture

```
papertrail/
├── papertrail/
│   ├── __init__.py        # create_app() factory + module-level app
│   ├── core/
│   │   ├── config.py      # Settings (paths, tunables)
│   │   ├── database.py    # Unified SQLite + FTS5 schema
│   │   └── models.py      # Pydantic models + dataclasses
│   ├── adapters/
│   │   ├── search.py      # FTS5 SearchIndex + PyMuPDF/OCR extractors
│   │   ├── knowledge.py   # Chunking, keyword scoring, Q&A
│   │   └── scan.py        # Receipt/invoice regex parsing, CSV export
│   └── api/
│       ├── health.py      # GET /api/v1/health
│       ├── documents.py   # Upload, list, get page
│       ├── knowledge.py   # POST /api/v1/ingest, /ask
│       ├── scan.py        # POST /api/v1/process, /upload, GET /export.csv
│       └── search.py      # GET /api/v1/search
├── tests/
├── pyproject.toml
└── README.md
```

## Storage

Single SQLite database with a `documents` table using a `domain` discriminator:

| Domain            | What It Stores                                |
| ----------------- | --------------------------------------------- |
| `plan`            | A parent document (PDF/image upload)          |
| `plan_page`       | One page of extracted plan text               |
| `knowledge_chunk` | A text chunk from ingested notes              |
| `receipt`         | A parsed receipt/invoice with structured rows |

A unified FTS5 index (`documents_fts`) enables cross-domain search via BM25 ranking. All data stays on your machine.
