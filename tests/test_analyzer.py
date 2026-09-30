from pathlib import Path

import pytest
from reportlab.lib import pdfencrypt
from reportlab.pdfgen.canvas import Canvas

from pdf_data_converter.core.analyzer import AnalysisOptions, PdfAnalyzer
from pdf_data_converter.core.errors import (
    EncryptedPdfError,
    InvalidInputError,
    OperationCancelled,
    PdfReadError,
)
from pdf_data_converter.core.progress import CancellationToken, ProgressUpdate


@pytest.fixture
def analyzer() -> PdfAnalyzer:
    return PdfAnalyzer()


def test_page_and_image_statistics(analyzer: PdfAnalyzer, pdfs: dict[str, Path]) -> None:
    result = analyzer.analyze(pdfs["invoice"])
    assert result.document.page_count == 1
    assert result.document.file_size == pdfs["invoice"].stat().st_size
    assert result.images_ignored == 2  # logo + signature, counted but never extracted
    assert result.total_rows == 6
    assert not result.likely_scanned


def test_pdf_without_tables_is_not_an_error(analyzer: PdfAnalyzer, pdfs: dict[str, Path]) -> None:
    for name in ("prose", "chart"):
        result = analyzer.analyze(pdfs[name])
        assert result.tables == ()
        assert not result.likely_scanned


def test_image_only_pdf_is_flagged_as_scanned(analyzer: PdfAnalyzer, pdfs: dict[str, Path]) -> None:
    result = analyzer.analyze(pdfs["image_only"])
    assert result.likely_scanned
    assert result.tables == ()
    assert all(page.looks_image_based for page in result.pages)


def test_progress_reports_every_page(analyzer: PdfAnalyzer, pdfs: dict[str, Path]) -> None:
    updates: list[ProgressUpdate] = []
    analyzer.analyze(pdfs["multi"], progress=updates.append)
    details = [u.detail for u in updates]
    assert details[:3] == ["Page 1 of 3", "Page 2 of 3", "Page 3 of 3"]
    assert updates[-1].fraction == 1.0


def test_cancellation_stops_analysis(analyzer: PdfAnalyzer, pdfs: dict[str, Path]) -> None:
    token = CancellationToken()
    seen: list[ProgressUpdate] = []

    def cancel_on_third_page(update: ProgressUpdate) -> None:
        seen.append(update)
        if update.current == 2:
            token.cancel()

    with pytest.raises(OperationCancelled):
        analyzer.analyze(pdfs["long"], progress=cancel_on_third_page, cancel=token)
    assert len(seen) == 3


def test_continued_tables_are_joined_by_default(
    analyzer: PdfAnalyzer, pdfs: dict[str, Path]
) -> None:
    joined = analyzer.analyze(pdfs["continued"])
    split = analyzer.analyze(pdfs["continued"], AnalysisOptions(join_continued_tables=False))
    assert len(split.tables) > 1
    assert len(joined.tables) == 1
    assert joined.tables[0].row_count == split.total_rows == 89
    assert joined.tables[0].page_label == f"Pages 1–{split.tables[-1].page_end}"
    assert joined.tables[0].part_count == len(split.tables)


def test_encrypted_pdf(analyzer: PdfAnalyzer, tmp_path: Path) -> None:
    path = tmp_path / "locked.pdf"
    canvas = Canvas(str(path), encrypt=pdfencrypt.StandardEncryption("secret"))
    canvas.drawString(100, 700, "secret data")
    canvas.save()
    with pytest.raises(EncryptedPdfError):
        analyzer.analyze(path)


def test_corrupt_pdf(analyzer: PdfAnalyzer, tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"%PDF-1.7\nthis is not really a pdf\n%%EOF")
    with pytest.raises(PdfReadError) as info:
        analyzer.analyze(path)
    assert info.value.hints  # user gets possible causes, not a traceback


@pytest.mark.parametrize(
    ("name", "content", "error"),
    [
        ("notes.txt", b"%PDF-1.4", InvalidInputError),
        ("empty.pdf", b"", PdfReadError),
        ("fake.pdf", b"PK\x03\x04 zip data", PdfReadError),
    ],
)
def test_invalid_inputs(
    analyzer: PdfAnalyzer, tmp_path: Path, name: str, content: bytes, error: type[Exception]
) -> None:
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(error):
        analyzer.analyze(path)


def test_missing_file(analyzer: PdfAnalyzer, tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError):
        analyzer.analyze(tmp_path / "missing.pdf")
