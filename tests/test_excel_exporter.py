import zipfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

from pdf_data_converter.core.errors import InvalidInputError, OperationCancelled
from pdf_data_converter.core.models import AnalysisResult
from pdf_data_converter.core.progress import CancellationToken, ProgressUpdate
from pdf_data_converter.exporters.base import ExcelOptions, ExportFormat, ExportRequest
from pdf_data_converter.exporters.excel_exporter import ExcelExporter, sanitize_sheet_name
from tests.conftest import make_document, make_table


def request_for(tmp_path: Path, tables: tuple, **kwargs: object) -> ExportRequest:
    return ExportRequest(
        document=make_document(),
        tables=tables,
        output_dir=tmp_path,
        base_name="report",
        format=ExportFormat.XLSX,
        **kwargs,  # type: ignore[arg-type]
    )


class TestSheetNames:
    def test_invalid_characters_replaced(self) -> None:
        assert sanitize_sheet_name("Q1/Q2: [draft]*?", set()) == "Q1_Q2_ _draft___"

    def test_length_limit_and_uniqueness(self) -> None:
        used: set[str] = set()
        first = sanitize_sheet_name("A" * 40, used)
        second = sanitize_sheet_name("a" * 40, used)
        assert len(first) == 31
        assert len(second) == 31
        assert second.endswith("(2)")

    def test_reserved_and_empty_names(self) -> None:
        assert sanitize_sheet_name("History", set()) == "History_"
        assert sanitize_sheet_name("''", set()) == "Sheet"


def test_export_formats_workbook(tmp_path: Path) -> None:
    table = make_table(
        header=("Date", "Item", "Amount"),
        rows=(("13/09/2026", "Größe XL – 東京", "1,234.50"), ("14/09/2026", "=SUM(A1)", "7.00")),
    )
    result = ExcelExporter().export(request_for(tmp_path, (table,)))
    assert result.output_path == tmp_path / "report.xlsx"

    workbook = openpyxl.load_workbook(result.output_path)
    assert workbook.sheetnames == ["Data", "Summary"]
    sheet = workbook["Data"]
    assert [c.value for c in sheet[1]] == ["Date", "Item", "Amount"]
    assert all(c.font.bold for c in sheet[1])
    assert sheet.freeze_panes == "A2"
    assert sheet.auto_filter.ref == "A1:C3"
    assert sheet["A2"].value == datetime(2026, 9, 13)
    assert sheet["B2"].value == "Größe XL – 東京"
    assert sheet["C2"].value == 1234.5
    assert sheet["C2"].number_format == "#,##0.00"
    assert sheet["B3"].value == "=SUM(A1)"
    assert sheet["B3"].data_type == "s"  # stored as text, never as a live formula
    assert sheet.column_dimensions["B"].width >= 10


def test_options_can_disable_formatting_and_conversion(tmp_path: Path) -> None:
    options = ExcelOptions(
        autosize_columns=False,
        freeze_header=False,
        auto_filter=False,
        convert_values=False,
        include_summary=False,
    )
    result = ExcelExporter().export(request_for(tmp_path, (make_table(),), excel=options))
    workbook = openpyxl.load_workbook(result.output_path)
    sheet = workbook["Data"]
    assert workbook.sheetnames == ["Data"]
    assert sheet.freeze_panes is None
    assert sheet.auto_filter.ref is None
    assert sheet["B2"].value == "1.50"


def test_multiple_tables_append_in_document_order(
    tmp_path: Path, analyses: dict[str, AnalysisResult]
) -> None:
    analysis = analyses["multi"]
    request = replace(request_for(tmp_path, analysis.tables), document=analysis.document)
    result = ExcelExporter().export(request)
    workbook = openpyxl.load_workbook(result.output_path)
    assert workbook.sheetnames == ["Data", "Summary"]
    sheet = workbook["Data"]
    # Different layouts retain their own headers, columns and all data rows.
    assert sheet.max_row == sum(t.row_count + 1 for t in analysis.tables) + 2
    assert [sheet.cell(row=1, column=i).value for i in range(1, 5)] == list(
        analysis.tables[0].header
    )
    second_header = analysis.tables[0].row_count + 3
    assert [sheet.cell(row=second_header, column=i).value for i in range(1, 4)] == list(
        analysis.tables[1].header
    )
    third_header = second_header + analysis.tables[1].row_count + 2
    assert [sheet.cell(row=third_header, column=i).value for i in range(1, 6)] == list(
        analysis.tables[2].header
    )
    assert sheet.auto_filter.ref == f"A1:D{analysis.tables[0].row_count + 1}"
    assert result.table_count == 3


def test_repeated_header_is_written_once_without_losing_rows(tmp_path: Path) -> None:
    tables = (
        make_table(header=("Date", "Amount"), rows=(("2026-01-01", "1.50"),)),
        make_table(
            header=(" date ", "AMOUNT"),
            rows=(("2026-01-02", "2.25"),),
            table_id=2,
        ),
        make_table(header=("Code", "Notes", "Count"), rows=(("007", "X", "3"),), table_id=3),
        make_table(header=("Date", "Amount"), rows=(("2026-01-03", "4.50"),), table_id=4),
    )
    result = ExcelExporter().export(request_for(tmp_path, tables))
    sheet = openpyxl.load_workbook(result.output_path)["Data"]
    assert sheet.max_row == 9
    assert [tuple(c.value for c in row) for row in sheet.iter_rows()] == [
        ("Date", "Amount", None),
        (datetime(2026, 1, 1), 1.5, None),
        (datetime(2026, 1, 2), 2.25, None),
        (None, None, None),
        ("Code", "Notes", "Count"),
        ("007", "X", 3),
        (None, None, None),
        ("Date", "Amount", None),
        (datetime(2026, 1, 3), 4.5, None),
    ]
    assert result.row_count == 4


def test_no_images_or_drawings_in_workbook(
    tmp_path: Path, analyses: dict[str, AnalysisResult]
) -> None:
    analysis = analyses["invoice"]  # the source PDF contains a logo and a signature image
    assert analysis.images_ignored == 2
    request = replace(request_for(tmp_path, analysis.tables), document=analysis.document)
    path = ExcelExporter().export(request).output_path
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        content_types = archive.read("[Content_Types].xml").decode()
    assert not [n for n in names if "media" in n or "drawing" in n or "embeddings" in n]
    assert "image/" not in content_types
    workbook = openpyxl.load_workbook(path)
    assert all(not sheet._images for sheet in workbook.worksheets)


def test_existing_file_is_never_overwritten(tmp_path: Path) -> None:
    existing = tmp_path / "report.xlsx"
    existing.write_bytes(b"precious")
    first = ExcelExporter().export(request_for(tmp_path, (make_table(),)))
    second = ExcelExporter().export(request_for(tmp_path, (make_table(),)))
    assert existing.read_bytes() == b"precious"
    assert first.output_path.name == "report (1).xlsx"
    assert second.output_path.name == "report (2).xlsx"


def test_cancel_leaves_no_files(tmp_path: Path) -> None:
    token = CancellationToken()

    def cancel_at_save(update: ProgressUpdate) -> None:
        if update.detail.startswith("Saving"):
            token.cancel()

    tables = (make_table(), make_table(table_id=2))
    with pytest.raises(OperationCancelled):
        ExcelExporter().export(request_for(tmp_path, tables), progress=cancel_at_save, cancel=token)
    assert list(tmp_path.iterdir()) == []


def test_progress_per_table(tmp_path: Path) -> None:
    updates: list[ProgressUpdate] = []
    tables = tuple(make_table(table_id=i) for i in range(1, 4))
    ExcelExporter().export(request_for(tmp_path, tables), progress=updates.append)
    assert [u.detail for u in updates[:3]] == ["Table 1 of 3", "Table 2 of 3", "Table 3 of 3"]


def test_empty_selection_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError):
        ExcelExporter().export(request_for(tmp_path, ()))


def test_invalid_output_folder_is_rejected(tmp_path: Path) -> None:
    request = replace(request_for(tmp_path, (make_table(),)), output_dir=tmp_path / "missing")
    with pytest.raises(InvalidInputError):
        ExcelExporter().export(request)
