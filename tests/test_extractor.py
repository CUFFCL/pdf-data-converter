"""End-to-end extraction on generated PDFs that mix tables with images/prose."""

from pdf_data_converter.core.models import AnalysisResult, ExtractionMethod
from tests.pdf_factory import INVOICE_ROWS, STATEMENT_ROWS


def test_bordered_table_is_extracted_exactly(analyses: dict[str, AnalysisResult]) -> None:
    result = analyses["invoice"]
    assert len(result.tables) == 1
    table = result.tables[0]
    assert table.method is ExtractionMethod.LATTICE
    assert list(table.header) == INVOICE_ROWS[0]
    assert [list(row) for row in table.rows] == INVOICE_ROWS[1:]
    assert table.confidence >= 0.75


def test_borderless_table_is_extracted_by_alignment(analyses: dict[str, AnalysisResult]) -> None:
    table = analyses["statement"].tables[0]
    assert table.method is ExtractionMethod.ALIGNMENT
    assert list(table.header) == STATEMENT_ROWS[0]
    assert [list(row) for row in table.rows] == STATEMENT_ROWS[1:]


def test_surrounding_prose_is_not_part_of_tables(analyses: dict[str, AnalysisResult]) -> None:
    for result in analyses.values():
        for table in result.tables:
            text = " ".join(" ".join(row) for row in table.rows)
            assert "quarterly statement" not in text


def test_multiple_tables_across_pages(analyses: dict[str, AnalysisResult]) -> None:
    result = analyses["multi"]
    assert [(t.page_start, t.index_on_page) for t in result.tables] == [(1, 1), (1, 2), (3, 1)]
    assert [t.table_id for t in result.tables] == [1, 2, 3]
    assert result.pages[1].table_count == 0  # prose-only page


def test_watermark_text_does_not_leak_into_cells(pdfs: dict) -> None:
    from pdf_data_converter.core.analyzer import PdfAnalyzer

    table = PdfAnalyzer().analyze(pdfs["watermark"]).tables[0]
    assert [list(row) for row in table.rows] == INVOICE_ROWS[1:]
    cells = " ".join(" ".join(row) for row in table.rows)
    assert "CONFIDENTIAL" not in cells
