"""Export request/result models and machinery shared by all exporters."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from pdf_data_converter.core.cell_types import DateOrder
from pdf_data_converter.core.errors import ExportError, InvalidInputError
from pdf_data_converter.core.models import DocumentInfo, ExtractedTable
from pdf_data_converter.core.progress import CancellationToken, ProgressCallback
from pdf_data_converter.utils.paths import remove_path, temp_dir_for, temp_file_for
from pdf_data_converter.utils.validation import validate_base_name, validate_output_dir

logger = logging.getLogger(__name__)

EXPORTING = "Exporting…"


class ExportFormat(StrEnum):
    XLSX = "xlsx"
    CSV = "csv"

    @property
    def label(self) -> str:
        return "Excel (.xlsx)" if self is ExportFormat.XLSX else "CSV (.csv)"

    @property
    def extension(self) -> str:
        return f".{self.value}"


class CsvDelimiter(StrEnum):
    COMMA = ","
    SEMICOLON = ";"
    TAB = "\t"

    @property
    def label(self) -> str:
        return {
            CsvDelimiter.COMMA: "Comma (,)",
            CsvDelimiter.SEMICOLON: "Semicolon (;)",
            CsvDelimiter.TAB: "Tab",
        }[self]


class CsvEncoding(StrEnum):
    UTF8_SIG = "utf-8-sig"
    UTF8 = "utf-8"

    @property
    def label(self) -> str:
        return "UTF-8 with BOM (Excel)" if self is CsvEncoding.UTF8_SIG else "UTF-8"


@dataclass(frozen=True, slots=True)
class CsvOptions:
    delimiter: CsvDelimiter = CsvDelimiter.COMMA
    encoding: CsvEncoding = CsvEncoding.UTF8_SIG
    protect_formulas: bool = True
    """Prefix cells that spreadsheet apps would run as formulas with ``'``."""


@dataclass(frozen=True, slots=True)
class ExcelOptions:
    autosize_columns: bool = True
    freeze_header: bool = True
    auto_filter: bool = True
    convert_values: bool = True
    """Store detectable numbers/dates as real Excel numbers/dates."""

    include_summary: bool = True
    date_order: DateOrder = DateOrder.KEEP_TEXT


@dataclass(frozen=True, slots=True)
class ExportRequest:
    document: DocumentInfo
    tables: tuple[ExtractedTable, ...]
    output_dir: Path
    base_name: str
    format: ExportFormat
    csv: CsvOptions = field(default_factory=CsvOptions)
    excel: ExcelOptions = field(default_factory=ExcelOptions)


@dataclass(frozen=True, slots=True)
class ExportResult:
    output_path: Path
    format: ExportFormat
    files: tuple[Path, ...]
    table_count: int
    row_count: int
    is_directory: bool
    duration_seconds: float

    @property
    def containing_folder(self) -> Path:
        return self.output_path.parent


class Exporter(Protocol):
    def export(
        self,
        request: ExportRequest,
        *,
        progress: ProgressCallback = ...,
        cancel: CancellationToken | None = None,
    ) -> ExportResult:
        """Write the requested tables and return where they ended up."""
        ...


def validate_request(request: ExportRequest) -> str:
    """Validate a request up front and return the cleaned base name."""
    if not request.tables:
        raise InvalidInputError("Select at least one table to export.", title="Nothing to export")
    validate_output_dir(request.output_dir)
    return validate_base_name(request.base_name)


@contextmanager
def staged_output(target: Path, *, directory: bool) -> Iterator[Path]:
    """Yield a hidden temp file/dir next to ``target``; delete it on any failure.

    The caller writes into the temp location and finalizes it (see
    :func:`~pdf_data_converter.utils.paths.finalize_no_overwrite`) as its last
    step, so a cancelled or failed export never leaves a half-written file
    under the real name.
    """
    try:
        temp = temp_dir_for(target) if directory else temp_file_for(target)
    except OSError as exc:
        raise _write_error(target) from exc
    try:
        yield temp
    except OSError as exc:
        remove_path(temp)
        logger.warning("Export to %s failed: %r", target.name, exc)
        raise _write_error(target) from exc
    except BaseException:
        remove_path(temp)
        raise


def _write_error(target: Path) -> ExportError:
    return ExportError(
        f"“{target.name}” could not be written.",
        hints=(
            "The disk may be full.",
            "The folder may be read-only or the file locked by another program.",
        ),
    )
