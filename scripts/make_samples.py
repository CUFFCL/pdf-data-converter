"""Write the synthetic sample PDFs used in tests to ``examples/`` for manual testing.

Usage: python scripts/make_samples.py   (requires the dev dependency reportlab)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from tests import pdf_factory  # noqa: E402

SAMPLES = {
    "invoice-bordered-table.pdf": pdf_factory.invoice_pdf,
    "bank-statement-borderless.pdf": pdf_factory.statement_pdf,
    "report-multiple-tables.pdf": pdf_factory.multi_table_pdf,
    "table-across-pages.pdf": pdf_factory.continued_table_pdf,
    "multi-page-bank-statement.pdf": pdf_factory.bank_statement_pdf,
    "watermarked-invoice.pdf": pdf_factory.watermarked_invoice_pdf,
    "no-tables-prose.pdf": pdf_factory.prose_pdf,
    "chart-and-photo.pdf": pdf_factory.chart_pdf,
    "scanned-image-only.pdf": pdf_factory.image_only_pdf,
}


def main() -> None:
    folder = ROOT / "examples"
    folder.mkdir(exist_ok=True)
    for name, build in SAMPLES.items():
        build(folder / name)
        print(f"wrote examples/{name}")


if __name__ == "__main__":
    main()
