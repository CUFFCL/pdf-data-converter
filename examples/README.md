# Example PDFs

Synthetic documents (no real data) for trying the app and for manual QA.
Regenerate them with `python scripts/make_samples.py`.

| File | What it demonstrates |
|---|---|
| `invoice-bordered-table.pdf` | Bordered table between a logo, prose and a signature image |
| `bank-statement-borderless.pdf` | Borderless table, European number format (`1.234,56`), dates |
| `report-multiple-tables.pdf` | Two tables on page 1, prose-only page 2, borderless table on page 3 |
| `multi-page-bank-statement.pdf` | Fictional 14-page statement: running letterhead + logo on every page, one 11-page transactions table (repeated headers), a 2-page summary, a fees table → 3 logical tables |
| `table-across-pages.pdf` | One long bordered table split over 3 pages → joined into one table |
| `watermarked-invoice.pdf` | Diagonal "CONFIDENTIAL" watermark that must not leak into cells |
| `no-tables-prose.pdf` | No structured tables — graceful "No tables" result |
| `chart-and-photo.pdf` | Vector chart with gridlines + photo — must not become a table |
| `scanned-image-only.pdf` | Image-only pages — reported as scanned, nothing exported |
