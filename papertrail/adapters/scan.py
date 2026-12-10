"""PaperTrail — Receipt/Invoice Scanner (regex-based extraction).

Merged from the original ``scanexcel``: parse unstructured text into
structured rows and export as CSV.
"""

from __future__ import annotations

import csv
import io
import json
import re

from papertrail.core.database import Database
from papertrail.core.models import ExtractedRow, ReceiptRowEdit

# Spreadsheet formula-injection guard: Excel/Sheets evaluate cells that begin
# with these characters as formulas. Receipt descriptions come from untrusted
# text (scanned lines, uploaded files), so a line like "=HYPERLINK(...)" would
# execute when the export is opened. Prefixing with a single quote forces
# text interpretation. Applies to every CSV field, not just descriptions.
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
_AMOUNT_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
_AMOUNT = re.compile(
    rf"(?<![\w.,])-?(?:\${_AMOUNT_NUMBER}(?:\.\d{{2}})?|{_AMOUNT_NUMBER}\.\d{{2}})(?!\w|[.,]\d)"
)
_DATE = re.compile(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b")


def _csv_safe(value: object) -> object:
    text = str(value)
    if text.startswith(_CSV_FORMULA_PREFIXES) or text.lstrip().startswith(
        _CSV_FORMULA_PREFIXES
    ):
        return "'" + text
    return value


class ReceiptParser:
    """Extract table rows from receipt/invoice text using regex heuristics."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def parse(self, text: str, source: str = "manual") -> list[ExtractedRow]:
        """Parse unstructured text into structured rows."""
        rows: list[ExtractedRow] = []
        for line in (l.strip() for l in text.splitlines() if l.strip()):
            row = self._parse_line(line)
            if row is not None:
                rows.append(row)
        return rows

    def process_and_store(
        self, text: str, source: str = "manual"
    ) -> tuple[int, list[ExtractedRow]]:
        """Store parsed rows and return the new receipt ID and rows."""
        rows = self.parse(text, source)
        payload = {"rows": [r.model_dump() for r in rows], "source": source}
        receipt_id = self.db.insert_document(
            domain="receipt",
            title=source,
            text_content="\n".join(r.raw for r in rows),
            payload=payload,
            source=source,
        )
        return receipt_id, rows

    def list_receipts(self) -> list[dict]:
        """List stored receipts and their row counts."""
        return [
            {
                "id": receipt["id"],
                "source": receipt["source"] or receipt["title"],
                "row_count": len(json.loads(receipt["payload"]).get("rows", [])),
            }
            for receipt in self.db.list_documents(domain="receipt")
        ]

    def get_receipt(self, receipt_id: int) -> list[ExtractedRow] | None:
        """Return a receipt's original or reviewed rows."""
        receipt = self.db.get_document(receipt_id)
        if receipt is None or receipt["domain"] != "receipt":
            return None
        return [
            ExtractedRow(**row)
            for row in json.loads(receipt["payload"]).get("rows", [])
        ]

    def update_row(
        self, receipt_id: int, row_number: int, edit: ReceiptRowEdit
    ) -> ExtractedRow | None:
        """Update one row while keeping its original source line and score."""
        with self.db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            record = conn.execute(
                "SELECT payload FROM documents WHERE id = ? AND domain = 'receipt'",
                (receipt_id,),
            ).fetchone()
            if record is None:
                return None
            payload = json.loads(record["payload"])
            rows = payload.get("rows", [])
            if not 1 <= row_number <= len(rows):
                return None
            row_index = row_number - 1
            updated = ExtractedRow(**{**rows[row_index], **edit.model_dump()})
            reviewed = [*rows[:row_index], updated.model_dump(), *rows[row_index + 1 :]]
            conn.execute(
                "UPDATE documents SET payload = ? WHERE id = ?",
                (json.dumps({**payload, "rows": reviewed}), receipt_id),
            )
        return updated

    def to_csv(self, rows: list[ExtractedRow] | None = None) -> str:
        """Build CSV for the specified receipt or all stored receipts."""
        if rows is None:
            rows = [
                ExtractedRow(**row)
                for receipt in self.db.list_documents(domain="receipt")
                for row in json.loads(receipt["payload"]).get("rows", [])
            ]
        out = io.StringIO()
        writer = csv.DictWriter(
            out, fieldnames=["date", "description", "amount", "confidence", "raw"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    **row.model_dump(),
                    "date": _csv_safe(row.date),
                    "description": _csv_safe(row.description),
                    "raw": _csv_safe(row.raw),
                }
            )
        out.seek(0)
        return out.getvalue()

    def _parse_line(self, line: str) -> ExtractedRow | None:
        date_m = _DATE.search(line)
        undated = _DATE.sub("", line)
        amounts = _AMOUNT.findall(undated)
        if not amounts:
            return None
        amount = amounts[-1].replace("$", "").replace(",", "")
        rest = _AMOUNT.sub("", undated).strip(" -,:\t")
        return ExtractedRow(
            date=date_m.group(0) if date_m else "",
            description=rest or line[:60],
            amount=amount,
            confidence=0.86 if amount else 0.62,
            raw=line,
        )
