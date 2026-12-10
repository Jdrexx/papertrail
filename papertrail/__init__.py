"""PaperTrail — Unified Document Intelligence Platform."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from papertrail.adapters.knowledge import KnowledgeEngine
from papertrail.adapters.scan import ReceiptParser
from papertrail.adapters.search import SearchIndex
from papertrail.api import documents, health, knowledge, scan, search
from papertrail.core.config import Settings
from papertrail.core.database import Database

__version__ = "0.2.0"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan — clean up resources on shutdown."""
    yield
    if hasattr(app.state, "db"):
        app.state.db.close_all()


def create_app(data_dir: str | Path | None = None) -> FastAPI:
    """Factory: build a configured PaperTrail FastAPI application."""
    settings = Settings()
    if data_dir is not None:
        settings.DATA_DIR = Path(data_dir)

    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)

    db = Database(settings.db_path)
    db.init_schema()

    app = FastAPI(
        title="PaperTrail",
        description="Local-first document intelligence: upload, extract, search, and analyze documents.",
        version=__version__,
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.db = db
    app.state.search_index = SearchIndex(db, settings)
    app.state.knowledge_engine = KnowledgeEngine(db, settings)
    app.state.receipt_parser = ReceiptParser(db)

    app.include_router(health.router)
    app.include_router(documents.router)
    app.include_router(knowledge.router)
    app.include_router(scan.router)
    app.include_router(search.router)

    assets = Path(__file__).parent / "web"
    app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/", include_in_schema=False)
    def inbox():
        return FileResponse(
            assets / "index.html",
            headers={
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; base-uri 'none'; object-src 'none'; frame-ancestors 'none'",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return app


app = create_app()
