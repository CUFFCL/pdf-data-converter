"""Document-level analysis: open a PDF, walk its pages, collect tables and stats.

PDFs are untrusted input. They are only *parsed* (never executed): pdfplumber /
pdfminer read text, lines and object metadata. Embedded images are counted
(so the user can see they were ignored) but their pixel data is never
decoded, extracted or OCR'd.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect
from pdfplumber.utils.exceptions import PdfminerException

from pdf_data_converter.core.continuation import TableFragment, build_tables
from pdf_data_converter.core.errors import EncryptedPdfError, PdfReadError
from pdf_data_converter.core.extractor import TableExtractor
from pdf_data_converter.core.models import AnalysisResult, DocumentInfo, PageSummary
from pdf_data_converter.core.progress import (
    CancellationToken,
    ProgressCallback,
    ProgressUpdate,
    ignore_progress,
)
from pdf_data_converter.utils.validation import validate_pdf_path

logger = logging.getLogger(__name__)

ANALYZING = "Analyzing PDF…"
_METADATA_KEYS = ("Title", "Author", "Subject", "Creator", "Producer", "CreationDate", "ModDate")
_MAX_METADATA_LENGTH = 200


@dataclass(frozen=True, slots=True)
class AnalysisOptions:
    join_continued_tables: bool = True
    """Join table pieces that continue on the next page (see core/continuation.py)."""


def _translate_open_error(exc: BaseException, path: Path) -> PdfReadError:
    cause = exc.args[0] if isinstance(exc, PdfminerException) and exc.args else exc
    if isinstance(cause, PDFPasswordIncorrect | PDFEncryptionError):
        return EncryptedPdfError(
            f"“{path.name}” is password protected.",
            hints=("Remove the password (e.g. print to a new PDF) and try again.",),
        )
    return PdfReadError(f"“{path.name}” could not be read.", hints=PdfReadError.DEFAULT_HINTS)


@contextmanager
def open_pdf(path: Path) -> Iterator[Any]:
    """Open a PDF with pdfplumber, translating library errors to user errors."""
    try:
        pdf = pdfplumber.open(path)
    except (PdfminerException, PDFPasswordIncorrect, PDFEncryptionError, OSError) as exc:
        logger.warning("Failed to open %s: %r", path.name, exc)
        raise _translate_open_error(exc, path) from exc
    try:
        yield pdf
    finally:
        pdf.close()


def _metadata_text(value: object) -> str:
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    text = str(value).strip()
    if text.startswith("D:") and len(text) >= 10 and text[2:10].isdigit():
        text = f"{text[2:6]}-{text[6:8]}-{text[8:10]}"
    return text[:_MAX_METADATA_LENGTH]


def _read_metadata(pdf: Any) -> tuple[tuple[str, str], ...]:
    raw = getattr(pdf, "metadata", None) or {}
    items = []
    for key in _METADATA_KEYS:
        if key in raw and (text := _metadata_text(raw[key])):
            items.append((key, text))
    return tuple(items)


class PdfAnalyzer:
    def __init__(self, extractor: TableExtractor | None = None) -> None:
        self._extractor = extractor or TableExtractor()

    def analyze(
        self,
        path: Path,
        options: AnalysisOptions | None = None,
        *,
        progress: ProgressCallback = ignore_progress,
        cancel: CancellationToken | None = None,
    ) -> AnalysisResult:
        """Analyze ``path`` page by page.

        Raises :class:`~pdf_data_converter.core.errors.ConverterError`
        subclasses for unusable files and
        :class:`~pdf_data_converter.core.errors.OperationCancelled` on cancel.
        """
        options = options or AnalysisOptions()
        cancel = cancel or CancellationToken()
        path = validate_pdf_path(path)
        started = time.perf_counter()
        logger.info("Analyzing %s", path.name)

        fragments: list[TableFragment] = []
        pages: list[PageSummary] = []
        with open_pdf(path) as pdf:
            try:
                page_objects = pdf.pages
            except Exception as exc:  # broken page tree in an untrusted file
                logger.warning("Could not enumerate pages of %s: %r", path.name, exc)
                raise _translate_open_error(exc, path) from exc
            page_count = len(page_objects)
            document = DocumentInfo(path, path.stat().st_size, page_count, _read_metadata(pdf))
            for number, page in enumerate(page_objects, start=1):
                cancel.raise_if_cancelled()
                progress(
                    ProgressUpdate(
                        ANALYZING, f"Page {number} of {page_count}", number - 1, page_count
                    )
                )
                pages.append(self._analyze_page(page, number, fragments))
            progress(
                ProgressUpdate(
                    ANALYZING, f"Page {page_count} of {page_count}", page_count, page_count
                )
            )

        result_tables, _decisions = build_tables(fragments, join=options.join_continued_tables)
        result = AnalysisResult(
            document=document,
            pages=tuple(pages),
            tables=result_tables,
            duration_seconds=time.perf_counter() - started,
        )
        logger.info(
            "Analyzed %s: %d pages, %d tables, %d rows, %d images ignored, %.2fs",
            path.name,
            page_count,
            len(result.tables),
            result.total_rows,
            result.images_ignored,
            result.duration_seconds,
        )
        return result

    def _analyze_page(self, page: Any, number: int, fragments: list[TableFragment]) -> PageSummary:
        """Extract one page, appending its table pieces to ``fragments``.

        A malformed page must not abort the whole document, so any parsing
        failure is logged and reported on the page summary instead.
        """
        image_count = char_count = 0
        page_height = float(page.height)
        try:
            image_count = len(page.images)
            char_count = len(page.chars)
            found = self._extractor.extract_page(page)
        except Exception:
            logger.warning("Page %d could not be processed", number, exc_info=True)
            return PageSummary(
                number, 0, 0, image_count, char_count, error="Page could not be read"
            )
        finally:
            page.close()

        for index, page_table in enumerate(found, start=1):
            fragments.append(
                TableFragment(
                    page_number=number,
                    index_on_page=index,
                    tables_on_page=len(found),
                    page_height=page_height,
                    bbox=page_table.bbox,
                    table=page_table.table,
                    method=page_table.method,
                    confidence=page_table.confidence,
                    column_spans=page_table.column_spans,
                    title=page_table.title,
                    page_lines=page_table.page_lines,
                )
            )
        rows = sum(len(p.table.rows) for p in found)
        return PageSummary(number, len(found), rows, image_count, char_count)
