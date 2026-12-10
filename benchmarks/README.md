# PaperTrail accuracy benchmark

Run from the checkout with the locked dependencies. Install Tesseract and its
English language data to include the PNG scan cases.

```sh
uv run --locked --extra dev --extra plans --extra ocr python -m benchmarks.run
```

The runner generates three text PDFs and two raster images from
[the labeled fixtures](cases.json), uploads them through the application API,
and evaluates exact source and page matches. It also sends five receipt samples
through the parser. The run uses a temporary database and prints per-case ranks
and errors as JSON. If Tesseract is unavailable, the output counts the skipped
image queries separately.

## Measured results

December 9, 2026 · CPython 3.13.14 · PyMuPDF 1.28.2 · Tesseract 5.5.0 with English data

| Metric                                               |        Result |
| ---------------------------------------------------- | ------------: |
| Citation hit in the first three results, all sources |    8/10 (80%) |
| Citation hit in the first result, all sources        |    8/10 (80%) |
| Citation hit in first three, text PDFs               |   6/7 (85.7%) |
| Citation hit in first three, raster image OCR        |   2/3 (66.7%) |
| Receipt row precision                                |   7/8 (87.5%) |
| Receipt row recall                                   |   7/8 (87.5%) |
| Receipt date accuracy                                |     6/8 (75%) |
| Receipt description accuracy                         |   5/8 (62.5%) |
| Receipt amount accuracy                              |     6/8 (75%) |
| Combined receipt field accuracy                      | 17/24 (70.8%) |

A citation counts when both the source ID and the page number match the label.
Receipt rows are aligned by the raw input line within each receipt. Missing rows
count against all three field scores. Extra rows count against precision. Field
comparison collapses runs of whitespace in text and compares amounts as decimal
numbers.

Both citation misses used synonyms with no matching text in the source. Receipt
errors included a total misclassified as a line item, an accounting-style refund
treated as positive, an OCR-like date typo, and an unsupported decimal-comma
amount. These are small synthetic fixtures with clean raster images. The scores
describe this corpus and do not estimate accuracy on real scans or receipts.
