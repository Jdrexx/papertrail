"""Measure PaperTrail's public search and receipt APIs on labeled fixtures."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections import Counter
from contextlib import chdir
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from httpx import ASGITransport, AsyncClient, Response
from PIL import Image, ImageDraw, ImageFont

FIXTURES = Path(__file__).with_name("cases.json").resolve()
RECEIPT_FIELDS = ("date", "description", "amount")


def pdf_bytes(pages: list[str]) -> bytes:
    with pymupdf.open() as document:
        for text in pages:
            document.new_page().insert_text((72, 72), text)
        return document.tobytes()


def image_bytes(text: str) -> bytes:
    with Image.new("RGB", (900, 270), "white") as image:
        font = ImageFont.load_default(size=36)
        ImageDraw.Draw(image).multiline_text((48, 52), text, fill="black", font=font)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def checked_json(response: Response) -> dict:
    response.raise_for_status()
    return response.json()


async def citation_metrics(client: AsyncClient, cases: dict, with_ocr: bool) -> dict:
    source_ids = {}
    for source in cases["documents"]:
        name = source["name"]
        if "pages" in source:
            payload = pdf_bytes(source["pages"])
            media = "application/pdf"
        elif with_ocr:
            payload = image_bytes(source["image_text"])
            media = "image/png"
        else:
            continue
        response = await client.post(
            "/api/v1/documents", files={"file": (name, payload, media)}
        )
        source_ids[name] = checked_json(response)["id"]

    evaluated = []
    skipped = 0
    for item in cases["queries"]:
        if item["source"] not in source_ids:
            skipped += 1
            continue
        response = await client.get(
            "/api/v1/search", params={"q": item["query"], "limit": 3}
        )
        results = checked_json(response)["results"]
        target = (source_ids[item["source"]], item["page"])
        rank = next(
            (
                i
                for i, hit in enumerate(results, 1)
                if (hit["document_id"], hit["page_number"]) == target
            ),
            None,
        )
        evaluated.append({**item, "rank_in_top_three": rank})
    return {
        "evaluated": len(evaluated),
        "skipped_ocr_queries": skipped,
        "top_3_hits": sum(case["rank_in_top_three"] is not None for case in evaluated),
        "top_1_hits": sum(case["rank_in_top_three"] == 1 for case in evaluated),
        "queries": evaluated,
    }


def comparable(field: str, value: str) -> str | Decimal | None:
    if field == "amount":
        try:
            return Decimal(value)
        except InvalidOperation:
            return None
    return " ".join(value.split())


async def receipt_metrics(client: AsyncClient, cases: dict) -> dict:
    field_correct: Counter[str] = Counter()
    predicted = expected = matched = 0
    receipts = []
    for case in cases["receipts"]:
        payload = {"source": case["source"], "text": case["text"]}
        rows = checked_json(await client.post("/api/v1/process", json=payload))["rows"]
        actual = {row["raw"]: row for row in rows}
        labels = {row["raw"]: row for row in case["rows"]}
        predicted += len(actual)
        expected += len(labels)
        matched += len(actual.keys() & labels.keys())
        errors = []
        for raw, truth in labels.items():
            if raw not in actual:
                errors.append({"raw": raw, "issue": "missing row"})
                continue
            for field in RECEIPT_FIELDS:
                candidate = actual[raw][field]
                if comparable(field, candidate) == comparable(field, truth[field]):
                    field_correct[field] += 1
                else:
                    errors.append(
                        {
                            "raw": raw,
                            "field": field,
                            "expected": truth[field],
                            "actual": candidate,
                        }
                    )
        errors.extend(
            {"raw": raw, "issue": "extra row"}
            for raw in sorted(actual.keys() - labels.keys())
        )
        receipts.append({"source": case["source"], "errors": errors})
    return {
        "expected_rows": expected,
        "predicted_rows": predicted,
        "matched_rows": matched,
        "correct_fields": {field: field_correct[field] for field in RECEIPT_FIELDS},
        "receipts": receipts,
    }


async def run() -> dict:
    cases = json.loads(FIXTURES.read_text(encoding="utf-8"))
    with_ocr = shutil.which("tesseract") is not None
    with (
        TemporaryDirectory(prefix="papertrail-benchmark-") as temporary,
        chdir(temporary),
    ):
        from papertrail import create_app

        app = create_app(data_dir=Path(temporary) / "corpus")
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://papertrail"
        ) as client:
            return {
                "image_ocr_used": with_ocr,
                "citation_retrieval": await citation_metrics(client, cases, with_ocr),
                "receipt_extraction": await receipt_metrics(client, cases),
            }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), indent=2, ensure_ascii=False))
