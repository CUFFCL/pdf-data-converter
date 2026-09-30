"""Shared fixtures: synthetic PDFs are generated once per test session."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from pdf_data_converter.core.analyzer import PdfAnalyzer
from pdf_data_converter.core.models import (
    AnalysisResult,
    DocumentInfo,
    ExtractedTable,
    ExtractionMethod,
)
from tests import pdf_factory

SAMPLES: dict[str, Callable[[Path], Path]] = {
    "invoice": pdf_factory.invoice_pdf,
    "statement": pdf_factory.statement_pdf,
    "multi": pdf_factory.multi_table_pdf,
    "prose": pdf_factory.prose_pdf,
    "image_only": pdf_factory.image_only_pdf,
    "chart": pdf_factory.chart_pdf,
    "watermark": pdf_factory.watermarked_invoice_pdf,
    "continued": pdf_factory.continued_table_pdf,
    "long": pdf_factory.long_pdf,
    "bank": pdf_factory.bank_statement_pdf,
}


@pytest.fixture(scope="session")
def pdfs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("pdfs")
    return {name: build(folder / f"{name}.pdf") for name, build in SAMPLES.items()}


@pytest.fixture(scope="session")
def analyses(pdfs: dict[str, Path]) -> dict[str, AnalysisResult]:
    analyzer = PdfAnalyzer()
    return {name: analyzer.analyze(pdfs[name]) for name in ("invoice", "statement", "multi")}


@pytest.fixture(autouse=True)
def _isolated_app_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never let tests touch the real user config/log directories."""
    monkeypatch.setenv("PDF_DATA_CONVERTER_HOME", str(tmp_path / "app-home"))


def make_table(
    header: tuple[str, ...] = ("Name", "Amount"),
    rows: tuple[tuple[str, ...], ...] = (("A", "1.50"), ("B", "2.25")),
    *,
    table_id: int = 1,
    page: int = 1,
    page_end: int | None = None,
) -> ExtractedTable:
    return ExtractedTable(
        table_id=table_id,
        page_start=page,
        page_end=page_end or page,
        index_on_page=1,
        header=header,
        rows=rows,
        method=ExtractionMethod.LATTICE,
        confidence=0.9,
    )


def make_document(path: Path | None = None) -> DocumentInfo:
    return DocumentInfo(path=path or Path("sample.pdf"), file_size=1234, page_count=3)
