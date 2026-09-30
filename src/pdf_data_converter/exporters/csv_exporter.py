"""CSV export: one file for one table, a folder of files for several.

CSV cells are written as the exact normalized text (no number/date
conversion), which is the most faithful representation of the source.
"""

from __future__ import annotations

import csv
import logging
import re
import time
from collections.abc import Iterable
from pathlib import Path

from pdf_data_converter.core.cell_types import looks_like_value
from pdf_data_converter.core.models import ExtractedTable
from pdf_data_converter.core.progress import (
    CancellationToken,
    ProgressCallback,
    ProgressUpdate,
    ignore_progress,
)
from pdf_data_converter.exporters.base import (
    EXPORTING,
    CsvOptions,
    ExportFormat,
    ExportRequest,
    ExportResult,
    staged_output,
    validate_request,
)
from pdf_data_converter.utils.paths import finalize_no_overwrite

logger = logging.getLogger(__name__)

MULTI_TABLE_DIR_SUFFIX = "_export"


def csv_file_name(table: ExtractedTable) -> str:
    """``table_003_page_003.csv``, ``table_004_pages_004-016.csv`` or, for a table
    with a reliably detected heading, ``table_001_transactions_pages_001-012.csv``."""
    if table.page_start == table.page_end:
        pages = f"page_{table.page_start:03d}"
    else:
        pages = f"pages_{table.page_start:03d}-{table.page_end:03d}"
    slug = _slug(table.name) if table.name else ""
    middle = f"_{slug}" if slug else ""
    return f"table_{table.table_id:03d}{middle}_{pages}.csv"


def _slug(text: str) -> str:
    """Lower-case ASCII file-name fragment, e.g. ``"Yearly summary"`` → ``yearly_summary``."""
    ascii_text = text.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_")[:40]


def protect_formula(value: str) -> str:
    """Neutralize text that spreadsheet apps would execute as a formula.

    PDFs are untrusted: a cell such as ``=HYPERLINK(...)`` must not become a
    live formula when the CSV is opened. Real numbers such as ``-12.50`` are
    left untouched.
    """
    if not value:
        return value
    first = value[0]
    if first in "=@\t\r" or (first in "+-" and len(value) > 1 and not looks_like_value(value)):
        return "'" + value
    return value


def write_table_csv(path: Path, table: ExtractedTable, options: CsvOptions) -> None:
    def prepare(cells: Iterable[str]) -> list[str]:
        return [protect_formula(c) for c in cells] if options.protect_formulas else list(cells)

    with path.open("w", encoding=options.encoding.value, errors="replace", newline="") as handle:
        writer = csv.writer(handle, delimiter=options.delimiter.value, lineterminator="\r\n")
        writer.writerow(prepare(table.header))
        writer.writerows(prepare(row) for row in table.rows)


class CsvExporter:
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
        single = total == 1
        suffix = ExportFormat.CSV.extension if single else MULTI_TABLE_DIR_SUFFIX
        target = request.output_dir / f"{base_name}{suffix}"

        with staged_output(target, directory=not single) as temp:
            for index, table in enumerate(tables, start=1):
                cancel.raise_if_cancelled()
                progress(ProgressUpdate(EXPORTING, f"Table {index} of {total}", index - 1, total))
                destination = temp if single else temp / csv_file_name(table)
                write_table_csv(destination, table, request.csv)
            cancel.raise_if_cancelled()
            final = finalize_no_overwrite(temp, target)
        progress(ProgressUpdate(EXPORTING, f"Table {total} of {total}", total, total))

        files = (final,) if single else tuple(final / csv_file_name(t) for t in tables)
        result = ExportResult(
            output_path=final,
            format=ExportFormat.CSV,
            files=files,
            table_count=total,
            row_count=sum(t.row_count for t in tables),
            is_directory=not single,
            duration_seconds=time.perf_counter() - started,
        )
        logger.info("Exported %d table(s) to %s", total, final.name)
        return result
