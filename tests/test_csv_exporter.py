import csv
from pathlib import Path

import pytest

from pdf_data_converter.core.errors import OperationCancelled
from pdf_data_converter.core.progress import CancellationToken, ProgressUpdate
from pdf_data_converter.exporters.base import (
    CsvDelimiter,
    CsvEncoding,
    CsvOptions,
    ExportFormat,
    ExportRequest,
)
from pdf_data_converter.exporters.csv_exporter import CsvExporter, csv_file_name, protect_formula
from tests.conftest import make_document, make_table


def request_for(tmp_path: Path, tables: tuple, options: CsvOptions | None = None) -> ExportRequest:
    return ExportRequest(
        document=make_document(),
        tables=tables,
        output_dir=tmp_path,
        base_name="document",
        format=ExportFormat.CSV,
        csv=options or CsvOptions(),
    )


def read_rows(path: Path, delimiter: str = ",", encoding: str = "utf-8-sig") -> list[list[str]]:
    with path.open(encoding=encoding, newline="") as handle:
        return list(csv.reader(handle, delimiter=delimiter))


def test_single_table_creates_one_file_with_bom(tmp_path: Path) -> None:
    table = make_table(rows=(("Größe", "1.50"), ("東京", "2.25")))
    result = CsvExporter().export(request_for(tmp_path, (table,)))
    assert result.output_path == tmp_path / "document.csv"
    assert not result.is_directory
    raw = result.output_path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert read_rows(result.output_path) == [
        ["Name", "Amount"],
        ["Größe", "1.50"],
        ["東京", "2.25"],
    ]


def test_multiple_tables_create_folder(tmp_path: Path) -> None:
    tables = (
        make_table(table_id=1, page=1),
        make_table(table_id=2, page=3),
        make_table(table_id=3, page=4, page_end=6),
    )
    result = CsvExporter().export(request_for(tmp_path, tables))
    assert result.is_directory
    assert result.output_path == tmp_path / "document_export"
    assert sorted(p.name for p in result.output_path.iterdir()) == [
        "table_001_page_001.csv",
        "table_002_page_003.csv",
        "table_003_pages_004-006.csv",
    ]
    assert result.files == tuple(result.output_path / csv_file_name(t) for t in tables)


@pytest.mark.parametrize("delimiter", list(CsvDelimiter))
def test_configurable_delimiter(tmp_path: Path, delimiter: CsvDelimiter) -> None:
    table = make_table(rows=(("a, b; c", "1,50"),))
    result = CsvExporter().export(request_for(tmp_path, (table,), CsvOptions(delimiter=delimiter)))
    assert read_rows(result.output_path, delimiter.value)[1] == ["a, b; c", "1,50"]


def test_plain_utf8_has_no_bom(tmp_path: Path) -> None:
    options = CsvOptions(encoding=CsvEncoding.UTF8)
    result = CsvExporter().export(request_for(tmp_path, (make_table(),), options))
    assert not result.output_path.read_bytes().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('=HYPERLINK("x")', '\'=HYPERLINK("x")'),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("+cmd|' /C calc'!A0", "'+cmd|' /C calc'!A0"),
        ("-12.50", "-12.50"),
        ("+5", "+5"),
        ("-", "-"),
        ("plain", "plain"),
        ("", ""),
    ],
)
def test_protect_formula(value: str, expected: str) -> None:
    assert protect_formula(value) == expected


def test_formula_protection_can_be_disabled(tmp_path: Path) -> None:
    table = make_table(rows=(("=1+1", "2"),))
    options = CsvOptions(protect_formulas=False)
    result = CsvExporter().export(request_for(tmp_path, (table,), options))
    assert read_rows(result.output_path)[1][0] == "=1+1"


def test_collisions_for_files_and_folders(tmp_path: Path) -> None:
    (tmp_path / "document.csv").write_text("keep me")
    (tmp_path / "document_export").mkdir()
    single = CsvExporter().export(request_for(tmp_path, (make_table(),)))
    multi = CsvExporter().export(request_for(tmp_path, (make_table(), make_table(table_id=2))))
    assert single.output_path.name == "document (1).csv"
    assert multi.output_path.name == "document_export (1)"
    assert (tmp_path / "document.csv").read_text() == "keep me"


def test_cancel_removes_partial_folder(tmp_path: Path) -> None:
    token = CancellationToken()

    def cancel_on_second(update: ProgressUpdate) -> None:
        if update.current == 1:
            token.cancel()

    tables = tuple(make_table(table_id=i) for i in range(1, 4))
    with pytest.raises(OperationCancelled):
        CsvExporter().export(request_for(tmp_path, tables), progress=cancel_on_second, cancel=token)
    assert list(tmp_path.iterdir()) == []


def test_images_never_reach_csv(tmp_path: Path, analyses: dict) -> None:
    analysis = analyses["invoice"]  # PDF contains logo + signature images
    request = request_for(tmp_path, analysis.tables)
    path = CsvExporter().export(request).output_path
    data = path.read_bytes()
    assert b"\x89PNG" not in data
    assert b"\xff\xd8\xff" not in data
    rows = read_rows(path)
    assert rows[0] == ["Date", "Description", "Qty", "Amount"]
    assert len(rows) == 7
