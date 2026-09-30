"""Multi-page table continuation: joining, conservative vetoes, export, manual split/join."""

from __future__ import annotations

import csv
import zipfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

from pdf_data_converter.core.analyzer import AnalysisOptions, PdfAnalyzer
from pdf_data_converter.core.continuation import (
    TableFragment,
    build_tables,
    can_join,
    evaluate_join,
    join_tables,
    map_columns,
    split_table,
)
from pdf_data_converter.core.models import AnalysisResult, ExtractedTable, ExtractionMethod
from pdf_data_converter.core.normalizer import NormalizedTable
from pdf_data_converter.core.titles import infer_title
from pdf_data_converter.exporters import create_exporter
from pdf_data_converter.exporters.base import ExportFormat, ExportRequest
from tests.pdf_factory import (
    ROWS_PER_FULL_PAGE,
    TRANSACTION_HEADER,
    TableSpec,
    page_tables_pdf,
    transaction_rows,
)

H = TRANSACTION_HEADER
WIDTHS = [80, 200, 80]
FULL = ROWS_PER_FULL_PAGE


def analyze(path: Path, **options: bool) -> AnalysisResult:
    return PdfAnalyzer().analyze(path, AnalysisOptions(**options))


def spec(rows: Sequence[Sequence[str]], **kwargs: object) -> TableSpec:
    return TableSpec(rows=rows, col_widths=kwargs.pop("col_widths", WIDTHS), **kwargs)  # type: ignore[arg-type]


def assert_no_header_rows(table: ExtractedTable) -> None:
    lowered = [c.casefold() for c in table.header]
    assert not [row for row in table.rows if [c.casefold() for c in row] == lowered]


# ------------------------------------------------------------------ PDF scenarios


def test_two_page_continuation_with_repeated_header(tmp_path: Path) -> None:
    pdf = page_tables_pdf(
        tmp_path / "two.pdf",
        [[spec([H, *transaction_rows(FULL)])], [spec([H, *transaction_rows(10, start=FULL)])]],
    )
    (table,) = analyze(pdf).tables
    assert table.page_label == "Pages 1–2"
    assert table.part_count == 2
    assert table.row_count == FULL + 10
    assert list(table.header) == H
    assert_no_header_rows(table)
    assert list(table.rows) == [tuple(r) for r in transaction_rows(FULL + 10)]


def test_ten_plus_page_bank_statement(pdfs: dict[str, Path]) -> None:
    result = analyze(pdfs["bank"])
    names = [(t.name, t.page_start, t.page_end) for t in result.tables]
    assert names == [("Transactions", 1, 11), ("Yearly Summary", 12, 13), ("Fees", 14, 14)]
    transactions = result.tables[0]
    assert transactions.part_count == 11
    assert transactions.row_count == 430
    assert_no_header_rows(transactions)
    assert result.tables[1].row_count == 52


def test_missing_repeated_header_still_joins(tmp_path: Path) -> None:
    pdf = page_tables_pdf(
        tmp_path / "noheader.pdf",
        [[spec([H, *transaction_rows(FULL)])], [spec(transaction_rows(12, start=FULL))]],
    )
    (table,) = analyze(pdf).tables
    assert table.row_count == FULL + 12
    assert table.rows[FULL] == tuple(transaction_rows(1, start=FULL)[0])  # first row kept as data


def test_slightly_different_column_widths_still_join(tmp_path: Path) -> None:
    pdf = page_tables_pdf(
        tmp_path / "widths.pdf",
        [
            [spec([H, *transaction_rows(FULL)])],
            [spec([H, *transaction_rows(10, start=FULL)], col_widths=[83, 196, 82])],
        ],
    )
    (table,) = analyze(pdf).tables
    assert table.part_count == 2


def test_unrelated_tables_with_same_column_count_stay_separate(tmp_path: Path) -> None:
    other = [["Code", "Region", "Units"], *[[f"C-{i}", "North", str(i)] for i in range(10)]]
    pdf = page_tables_pdf(
        tmp_path / "unrelated.pdf",
        [[spec([H, *transaction_rows(FULL)])], [spec(other)]],
    )
    tables = analyze(pdf).tables
    assert [t.header[0] for t in tables] == ["Date", "Code"]


def test_new_table_with_heading_on_next_page_stays_separate(tmp_path: Path) -> None:
    pdf = page_tables_pdf(
        tmp_path / "heading.pdf",
        [
            [spec([H, *transaction_rows(FULL)])],
            [spec([H, *transaction_rows(5, start=FULL)], heading="Fees")],
        ],
    )
    tables = analyze(pdf).tables
    assert len(tables) == 2
    assert tables[1].name == "Fees"


def test_table_ending_mid_page_is_not_joined(tmp_path: Path) -> None:
    pdf = page_tables_pdf(
        tmp_path / "early.pdf",
        [[spec([H, *transaction_rows(5)])], [spec([H, *transaction_rows(5, start=5)])]],
    )
    assert len(analyze(pdf).tables) == 2


def test_bordered_and_borderless_are_not_joined(tmp_path: Path) -> None:
    pdf = page_tables_pdf(
        tmp_path / "mixed.pdf",
        [
            [spec([H, *transaction_rows(FULL)])],
            [spec([H, *transaction_rows(10, start=FULL)], bordered=False)],
        ],
    )
    assert len(analyze(pdf).tables) == 2


def test_page_with_multiple_tables(tmp_path: Path) -> None:
    small = [["Code", "Region", "Units"], *[[f"C-{i}", "North", str(i)] for i in range(4)]]
    pdf = page_tables_pdf(
        tmp_path / "multi.pdf",
        [
            [spec(small, col_widths=[80, 120, 80]), spec([H, *transaction_rows(28)])],
            [spec([H, *transaction_rows(12, start=28)])],
        ],
    )
    tables = analyze(pdf).tables
    assert [(t.header[0], t.page_label, t.row_count) for t in tables] == [
        ("Code", "Page 1", 4),
        ("Date", "Pages 1–2", 40),
    ]


def test_continuation_followed_by_unrelated_table(tmp_path: Path) -> None:
    fees = [["Date", "Fee", "Charge"], ["2026-03-31", "Maintenance", "4.50"]]
    pdf = page_tables_pdf(
        tmp_path / "then_fees.pdf",
        [
            [spec([H, *transaction_rows(FULL)])],
            [spec([H, *transaction_rows(FULL, start=FULL)])],
            [spec(fees, heading="Fees")],
        ],
    )
    tables = analyze(pdf).tables
    assert [(t.page_label, t.row_count) for t in tables] == [("Pages 1–2", 2 * FULL), ("Page 3", 1)]


def test_joining_can_be_switched_off(pdfs: dict[str, Path]) -> None:
    assert len(analyze(pdfs["bank"], join_continued_tables=False).tables) == 14


# ------------------------------------------------------------------ export of joined tables


@pytest.fixture(scope="module")
def bank_result(pdfs: dict[str, Path]) -> AnalysisResult:
    return analyze(pdfs["bank"])


def export(result: AnalysisResult, fmt: ExportFormat, folder: Path) -> Path:
    request = ExportRequest(result.document, result.tables, folder, "statement", fmt)
    return create_exporter(fmt).export(request).output_path


def test_excel_all_logical_tables_share_one_data_sheet(
    bank_result: AnalysisResult, tmp_path: Path
) -> None:
    path = export(bank_result, ExportFormat.XLSX, tmp_path)
    workbook = openpyxl.load_workbook(path)
    assert workbook.sheetnames == ["Data", "Summary"]
    sheet = workbook["Data"]
    assert sheet.max_row == 491  # 486 data rows, three headers, two separators
    assert [c.value for c in sheet[1]] == ["Date", "Description", "Debit", "Credit", "Balance"]
    assert [c.value for c in sheet[433][:4]] == ["Week", "Income", "Expenses", "Net"]
    assert [c.value for c in sheet[487][:3]] == ["Date", "Fee", "Amount"]


def test_numbers_and_dates_survive_the_join(bank_result: AnalysisResult, tmp_path: Path) -> None:
    sheet = openpyxl.load_workbook(export(bank_result, ExportFormat.XLSX, tmp_path))["Data"]
    last_row = 431  # a row from page 11, before the next table's header
    assert isinstance(sheet.cell(row=last_row, column=1).value, datetime)
    assert isinstance(sheet.cell(row=last_row, column=5).value, float | int)
    assert all(
        isinstance(sheet.cell(row=r, column=1).value, datetime) for r in range(2, last_row + 1)
    )


def test_images_still_ignored(bank_result: AnalysisResult, tmp_path: Path) -> None:
    assert bank_result.images_ignored == 14  # one logo per page
    with zipfile.ZipFile(export(bank_result, ExportFormat.XLSX, tmp_path)) as archive:
        assert not [n for n in archive.namelist() if "media" in n or "drawing" in n]


def test_csv_one_file_per_logical_table(bank_result: AnalysisResult, tmp_path: Path) -> None:
    folder = export(bank_result, ExportFormat.CSV, tmp_path)
    names = sorted(p.name for p in folder.iterdir())
    assert names == [
        "table_001_transactions_pages_001-011.csv",
        "table_002_yearly_summary_pages_012-013.csv",
        "table_003_fees_page_014.csv",
    ]
    with (folder / names[0]).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert len(rows) == 431
    assert rows.count(rows[0]) == 1  # the header appears exactly once


# ------------------------------------------------------------------ decision rules (synthetic)


def fragment(
    page: int,
    header: Sequence[str] | None,
    rows: Sequence[Sequence[str]],
    *,
    top: float = 80,
    bottom: float = 760,
    spans: tuple[tuple[float, float], ...] = ((70, 150), (160, 360), (370, 450)),
    title: str | None = None,
    page_lines: frozenset[str] = frozenset(),
    method: ExtractionMethod = ExtractionMethod.ALIGNMENT,
) -> TableFragment:
    width = len(spans) if spans else len(rows[0])
    table = NormalizedTable(
        header=tuple(header) if header else tuple(f"Column {i + 1}" for i in range(width)),
        rows=tuple(tuple(r) for r in rows),
        has_detected_header=header is not None,
    )
    return TableFragment(
        page_number=page,
        index_on_page=1,
        tables_on_page=1,
        page_height=842,
        bbox=(70, top, 450, bottom),
        table=table,
        method=method,
        confidence=0.9,
        column_spans=spans,
        title=title,
        page_lines=page_lines,
    )


ROWS = [["2026-01-01", "Item", "10.00"], ["2026-01-02", "Item", "20.00"]]


def decide(first: TableFragment, piece: TableFragment):  # type: ignore[no-untyped-def]
    return evaluate_join(first, first, first.table.rows, piece)


def test_full_evidence_joins_with_reasons() -> None:
    decision = decide(fragment(1, H, ROWS), fragment(2, H, ROWS))
    assert decision.join
    assert decision.score == 1.0
    assert any("header repeated" in r for r in decision.reasons)


def test_missing_header_without_geometry_stays_separate() -> None:
    decision = decide(fragment(1, H, ROWS, spans=()), fragment(2, None, ROWS, spans=()))
    assert not decision.join
    assert decision.score < 0.65


def test_date_number_conflict_is_a_veto() -> None:
    numbers = [["5", "Item", "10.00"], ["6", "Item", "11.00"]]
    decision = decide(fragment(1, H, ROWS), fragment(2, H, numbers))
    assert not decision.join
    assert "dates and numbers" in decision.reasons[0]


def test_misaligned_columns_are_a_veto() -> None:
    shifted = ((70, 250), (260, 330), (340, 450))
    decision = decide(fragment(1, H, ROWS), fragment(2, H, ROWS, spans=shifted))
    assert not decision.join


def test_running_page_header_is_not_a_new_heading() -> None:
    lines = frozenset({"account statement"})
    first = fragment(1, H, ROWS, title="Transactions", page_lines=lines)
    piece = fragment(2, H, ROWS, title="Account statement", page_lines=lines)
    assert decide(first, piece).join


def test_empty_column_on_continuation_page_is_mapped() -> None:
    five = ((70, 120), (130, 300), (310, 360), (370, 420), (430, 480))
    ledger = [
        ["2026-01-01", "Salary", "", "2.000,00", "2.000,00"],
        ["2026-01-02", "Rent", "900,00", "", "1.100,00"],
    ]
    first = fragment(1, ["Date", "Text", "Debit", "Credit", "Balance"], ledger, spans=five)
    piece = fragment(
        2, None, [["2026-01-03", "Rent", "900,00", "1.200,00"]], spans=five[:3] + five[4:]
    )
    decision = decide(first, piece)
    assert decision.join
    assert decision.column_map == (0, 1, 2, 4)
    tables, _ = build_tables([first, piece])
    assert tables[0].rows[-1] == ("2026-01-03", "Rent", "900,00", "", "1.200,00")


def test_map_columns_rejects_reordered_layouts() -> None:
    assert map_columns(((0, 10), (20, 30)), ((20, 30), (0, 10))) is None


# ------------------------------------------------------------------ manual split / join


def test_split_and_join_round_trip(bank_result: AnalysisResult) -> None:
    split, id_map = split_table(bank_result.tables, 1)
    assert len(split) == 13  # 11 transaction pages + summary + fees
    assert id_map[1] == tuple(range(1, 12))
    assert id_map[2] == (12,)
    assert sum(t.row_count for t in split[:11]) == 430
    assert all(
        list(t.header) == ["Date", "Description", "Debit", "Credit", "Balance"] for t in split[:11]
    )

    rejoined = split
    for _ in range(10):
        rejoined, _ = join_tables(rejoined, 1, 2)
    assert rejoined[0].rows == bank_result.tables[0].rows
    assert rejoined[0].part_count == 11


def test_manual_join_requires_matching_columns(bank_result: AnalysisResult) -> None:
    transactions, summary = bank_result.tables[0], bank_result.tables[1]
    assert not can_join(transactions, summary)
    with pytest.raises(ValueError):
        join_tables(bank_result.tables, 1, 2)


# ------------------------------------------------------------------ table names


def word(text: str, x0: float, top: float, size: float = 10, font: str = "Helvetica") -> dict:
    return {
        "text": text,
        "x0": x0,
        "x1": x0 + 6 * len(text),
        "top": top,
        "bottom": top + size,
        "size": size,
        "fontname": font,
    }


TABLE_BOX = (70.0, 100.0, 400.0, 300.0)
BODY = [word("Date", 72, 110), word("Amount", 300, 110)]


def test_bold_heading_directly_above_names_the_table() -> None:
    words = [
        word("Yearly", 72, 80, 12, "Helvetica-Bold"),
        word("Summary", 120, 80, 12, "Helvetica-Bold"),
        *BODY,
    ]
    assert infer_title(words, TABLE_BOX) == "Yearly Summary"


def test_plain_or_distant_text_is_not_a_name() -> None:
    plain = [word("Please", 72, 86), word("review", 120, 86), *BODY]
    distant = [word("Fees", 72, 20, 12, "Helvetica-Bold"), *BODY]
    sentence = [
        word("This", 72, 86, 12, "Helvetica-Bold"),
        word("is.", 110, 86, 12, "Helvetica-Bold"),
        *BODY,
    ]
    assert infer_title(plain, TABLE_BOX) is None
    assert infer_title(distant, TABLE_BOX) is None
    assert infer_title(sentence, TABLE_BOX) is None
