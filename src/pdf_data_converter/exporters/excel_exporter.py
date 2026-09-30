"""Excel (.xlsx) export with professional, data-only formatting.

One ``Data`` worksheet containing all selected tables in document order, plus
an optional ``Summary`` sheet. Only cell values and
styles are written: the workbook never contains images, drawings, embedded
PDF pages or formulas.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Sequence

from openpyxl import Workbook
from openpyxl.cell.cell import Cell, MergedCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from pdf_data_converter import APP_TITLE
from pdf_data_converter.core.cell_types import (
    TEXT_PROFILE,
    ColumnProfile,
    convert_cell,
    profile_column,
)
from pdf_data_converter.core.models import DocumentInfo, ExtractedTable
from pdf_data_converter.core.progress import (
    CancellationToken,
    ProgressCallback,
    ProgressUpdate,
    ignore_progress,
)
from pdf_data_converter.exporters.base import (
    EXPORTING,
    ExcelOptions,
    ExportFormat,
    ExportRequest,
    ExportResult,
    staged_output,
    validate_request,
)
from pdf_data_converter.utils.paths import finalize_no_overwrite

logger = logging.getLogger(__name__)

MAX_SHEET_NAME = 31
MAX_CELL_CHARS = 32_767
SUMMARY_SHEET = "Summary"
DATA_SHEET = "Data"
MIN_COLUMN_WIDTH = 8
MAX_COLUMN_WIDTH = 60
WIDTH_SAMPLE_ROWS = 500

_INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
_ILLEGAL_XML_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_HEADER_FONT = Font(bold=True)
_HEADER_FILL = PatternFill("solid", fgColor="E8EDF3")
_HEADER_BORDER = Border(bottom=Side(style="thin", color="8A94A6"))
_HEADER_ALIGNMENT = Alignment(vertical="center", wrap_text=False)


def sanitize_sheet_name(name: str, used: set[str]) -> str:
    """Make ``name`` a valid, unique (case-insensitive) Excel sheet name.

    ``used`` holds casefolded names already taken and is updated in place.
    """
    cleaned = _ILLEGAL_XML_CHARS.sub("", _INVALID_SHEET_CHARS.sub("_", name))
    cleaned = cleaned.strip().strip("'").strip() or "Sheet"
    if cleaned.casefold() == "history":  # reserved by Excel
        cleaned = "History_"
    cleaned = cleaned[:MAX_SHEET_NAME]
    candidate, counter = cleaned, 2
    while candidate.casefold() in used:
        suffix = f" ({counter})"
        candidate = cleaned[: MAX_SHEET_NAME - len(suffix)] + suffix
        counter += 1
    used.add(candidate.casefold())
    return candidate


def excel_text(value: str) -> str:
    """Strip characters that are illegal in XLSX XML and enforce Excel's cell limit."""
    return _ILLEGAL_XML_CHARS.sub("", value)[:MAX_CELL_CHARS]


def _set_text(cell: Cell | MergedCell, value: str) -> None:
    # Assigning "=..." makes openpyxl store a formula; force a literal string so
    # untrusted PDF text can never become an executable formula.
    cell.value = excel_text(value)
    cell.data_type = "s"


def _column_profiles(table: ExtractedTable, options: ExcelOptions) -> list[ColumnProfile]:
    if not options.convert_values:
        return [TEXT_PROFILE] * table.column_count
    return [
        profile_column((row[i] for row in table.rows), options.date_order)
        for i in range(table.column_count)
    ]


def _write_header(sheet: Worksheet, header: Sequence[str], row_index: int) -> None:
    for column, name in enumerate(header, start=1):
        cell = sheet.cell(row=row_index, column=column)
        _set_text(cell, name)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.border = _HEADER_BORDER
        cell.alignment = _HEADER_ALIGNMENT


def _autosize(sheet: Worksheet, table: ExtractedTable) -> None:
    for index in range(table.column_count):
        sample = [table.header[index], *(row[index] for row in table.rows[:WIDTH_SAMPLE_ROWS])]
        longest = max((len(text) for text in sample), default=0)
        width: float = min(MAX_COLUMN_WIDTH, max(MIN_COLUMN_WIDTH, longest + 2))
        letter = get_column_letter(index + 1)
        if letter in sheet.column_dimensions:
            width = max(width, sheet.column_dimensions[letter].width)
        sheet.column_dimensions[letter].width = width


def _same_header(first: Sequence[str], second: Sequence[str]) -> bool:
    return len(first) == len(second) and all(
        a.strip().casefold() == b.strip().casefold() for a, b in zip(first, second, strict=True)
    )


def _append_table(
    sheet: Worksheet,
    table: ExtractedTable,
    options: ExcelOptions,
    row_index: int,
    *,
    include_header: bool,
) -> int:
    if include_header:
        _write_header(sheet, table.header, row_index)
        row_index += 1
    profiles = _column_profiles(table, options)
    for row_number, row in enumerate(table.rows, start=row_index):
        for column_index, text in enumerate(row, start=1):
            if not text:
                continue
            typed = convert_cell(text, profiles[column_index - 1])
            cell = sheet.cell(row=row_number, column=column_index)
            if isinstance(typed.value, str):
                _set_text(cell, typed.value)
            else:
                cell.value = typed.value
            if typed.number_format:
                cell.number_format = typed.number_format
    if options.autosize_columns:
        _autosize(sheet, table)
    return row_index + table.row_count


def write_data_sheet(
    sheet: Worksheet,
    tables: Sequence[ExtractedTable],
    options: ExcelOptions,
    *,
    progress: ProgressCallback,
    cancel: CancellationToken,
) -> None:
    next_row = 1
    previous_header: Sequence[str] | None = None
    filter_end = 0
    filter_open = True
    for index, table in enumerate(tables, start=1):
        cancel.raise_if_cancelled()
        progress(
            ProgressUpdate(EXPORTING, f"Table {index} of {len(tables)}", index - 1, len(tables))
        )
        same_structure = previous_header is not None and _same_header(previous_header, table.header)
        if previous_header is not None and not same_structure:
            next_row += 1  # one separator, then a fresh header for a new structure
        next_row = _append_table(sheet, table, options, next_row, include_header=not same_structure)
        if index > 1 and not same_structure:
            filter_open = False
        if filter_open:
            filter_end = next_row - 1
        previous_header = table.header
    if options.freeze_header:
        sheet.freeze_panes = "A2"
    if options.auto_filter:
        # An Excel filter has one rectangular range. Stop before a new layout.
        sheet.auto_filter.ref = f"A1:{get_column_letter(tables[0].column_count)}{filter_end}"


def write_summary_sheet(
    sheet: Worksheet,
    document: DocumentInfo,
    tables: Sequence[ExtractedTable],
    sheet_names: Sequence[str],
) -> None:
    facts = [
        ("Source file", document.name),
        ("Pages in PDF", str(document.page_count)),
        ("Tables exported", str(len(tables))),
        ("Note", "Images, logos and other graphics in the PDF are intentionally not exported."),
    ]
    for row, (label, value) in enumerate(facts, start=1):
        _set_text(sheet.cell(row=row, column=1), label)
        sheet.cell(row=row, column=1).font = _HEADER_FONT
        _set_text(sheet.cell(row=row, column=2), value)

    header_row = len(facts) + 2
    columns = ("Sheet", "Pages", "Rows", "Columns", "Detection", "Confidence", "Page parts")
    for column, name in enumerate(columns, start=1):
        cell = sheet.cell(row=header_row, column=column)
        _set_text(cell, name)
        cell.font, cell.fill, cell.border = _HEADER_FONT, _HEADER_FILL, _HEADER_BORDER
    for offset, (table, sheet_name) in enumerate(zip(tables, sheet_names, strict=True), start=1):
        row = header_row + offset
        _set_text(sheet.cell(row=row, column=1), sheet_name)
        _set_text(sheet.cell(row=row, column=2), table.page_label)
        sheet.cell(row=row, column=3, value=table.row_count)
        sheet.cell(row=row, column=4, value=table.column_count)
        _set_text(sheet.cell(row=row, column=5), table.method.label)
        _set_text(sheet.cell(row=row, column=6), table.confidence_level.value)
        sheet.cell(row=row, column=7, value=table.part_count)
    for letter, width in zip("ABCDEFG", (18, 14, 8, 10, 18, 12, 11), strict=True):
        sheet.column_dimensions[letter].width = width
    sheet.column_dimensions["B"].width = max(14, min(60, len(document.name) + 2))


class ExcelExporter:
    def export(
        self,
        request: ExportRequest,
        *,
        progress: ProgressCallback = ignore_progress,
        cancel: CancellationToken | None = None,
    ) -> ExportResult:
        base_name = validate_request(request)
        cancel = cancel or CancellationToken()
        started = time.perf_counter()
        tables = request.tables
        total = len(tables)
        target = request.output_dir / f"{base_name}{ExportFormat.XLSX.extension}"

        workbook = Workbook()
        workbook.remove(workbook.active)  # type: ignore[arg-type]
        workbook.properties.creator = APP_TITLE
        workbook.properties.title = excel_text(request.document.name)
        used: set[str] = set()
        data_name = sanitize_sheet_name(DATA_SHEET, used)
        write_data_sheet(
            workbook.create_sheet(data_name),
            tables,
            request.excel,
            progress=progress,
            cancel=cancel,
        )
        if request.excel.include_summary:
            summary = workbook.create_sheet(sanitize_sheet_name(SUMMARY_SHEET, used))
            write_summary_sheet(summary, request.document, tables, [data_name] * total)

        cancel.raise_if_cancelled()
        progress(ProgressUpdate(EXPORTING, "Saving workbook…", total, total))
        with staged_output(target, directory=False) as temp:
            workbook.save(temp)
            cancel.raise_if_cancelled()
            final = finalize_no_overwrite(temp, target)

        result = ExportResult(
            output_path=final,
            format=ExportFormat.XLSX,
            files=(final,),
            table_count=total,
            row_count=sum(t.row_count for t in tables),
            is_directory=False,
            duration_seconds=time.perf_counter() - started,
        )
        logger.info("Exported %d table(s) to %s", total, final.name)
        return result
