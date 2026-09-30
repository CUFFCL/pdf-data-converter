from pathlib import Path

import pytest

from pdf_data_converter.core.models import PageSummary
from pdf_data_converter.gui.formatting import (
    analysis_status,
    document_meta,
    format_bytes,
    page_line,
    plural,
)
from pdf_data_converter.services.session import DocumentQueue


@pytest.mark.parametrize(
    ("size", "text"),
    [
        (0, "0 bytes"),
        (999, "999 bytes"),
        (2048, "2.0 KB"),
        (1_887_437, "1.8 MB"),
        (5 * 1024**3, "5.0 GB"),
    ],
)
def test_format_bytes(size: int, text: str) -> None:
    assert format_bytes(size) == text


def test_plural() -> None:
    assert plural(1, "table") == "1 table"
    assert plural(7, "table") == "7 tables"


def test_page_lines() -> None:
    assert page_line(PageSummary(1, 1, 12, 0, 500)) == "Page 1     1 table (12 rows)"
    assert page_line(PageSummary(2, 0, 0, 0, 500)) == "Page 2     No structured table"
    assert "image/scanned" in page_line(PageSummary(3, 0, 0, 1, 0))
    assert "2 images ignored" in page_line(PageSummary(4, 0, 0, 2, 900))


def test_analysis_status_messages(analyses: dict, pdfs: dict[str, Path]) -> None:
    assert analysis_status(analyses["invoice"]) == ("✓ Analysis complete", "success")
    from pdf_data_converter.core.analyzer import PdfAnalyzer

    scanned = PdfAnalyzer().analyze(pdfs["image_only"])
    text, severity = analysis_status(scanned)
    assert "scanned or image-based" in text
    assert severity == "warning"


def test_document_meta(pdfs: dict[str, Path], analyses: dict) -> None:
    (entry,) = DocumentQueue().add([pdfs["invoice"]]).added
    assert document_meta(entry).endswith("KB")
    entry.apply_analysis(analyses["invoice"])
    assert document_meta(entry).startswith("1 page • ")


def test_cancel_note_is_honest_about_forced_stops() -> None:
    from pdf_data_converter.gui.controller import ANALYZE, EXPORT, _cancel_note

    assert _cancel_note(EXPORT, forced=False) == "No partial files were left behind."
    assert ".partial" in _cancel_note(EXPORT, forced=True)
    assert _cancel_note(ANALYZE, forced=True) == ""
