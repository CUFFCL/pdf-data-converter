"""Pure text-formatting helpers for the GUI (unit-testable without Tk)."""

from __future__ import annotations

from pathlib import Path

from pdf_data_converter.core.models import AnalysisResult, ExtractedTable, PageSummary
from pdf_data_converter.services.session import DocumentEntry


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("bytes", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{int(value)} {unit}" if unit == "bytes" else f"{value:.1f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")  # pragma: no cover


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def file_size_of(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def document_meta(entry: DocumentEntry) -> str:
    """``12 pages • 1.8 MB`` (pages only once analyzed)."""
    parts = []
    if entry.analysis is not None:
        parts.append(plural(entry.analysis.document.page_count, "page"))
        size: int | None = entry.analysis.document.file_size
    else:
        size = file_size_of(entry.path)
    if size is not None:
        parts.append(format_bytes(size))
    return " • ".join(parts)


def page_range(table: ExtractedTable) -> str:
    """``3`` or ``1–14`` (en dash)."""
    if table.page_start == table.page_end:
        return str(table.page_start)
    return f"{table.page_start}–{table.page_end}"


def page_line(page: PageSummary, joined_into: ExtractedTable | None = None) -> str:
    if page.error:
        status = f"⚠ {page.error}"
    elif page.table_count:
        status = f"{plural(page.table_count, 'table')} ({plural(page.row_count, 'row')})"
    elif page.looks_image_based:
        status = "No text layer (image/scanned page)"
    else:
        status = "No structured table"
    images = f"   · {plural(page.image_count, 'image')} ignored" if page.image_count else ""
    group = (
        f"   · part of {joined_into.display_name} (pages {page_range(joined_into)})"
        if joined_into is not None
        else ""
    )
    return f"Page {page.page_number:<6}{status}{images}{group}"


def analysis_status(result: AnalysisResult) -> tuple[str, str]:
    """Headline and severity (``success``/``warning``/``danger``) for a finished analysis."""
    if result.likely_scanned:
        return (
            "This PDF appears to be scanned or image-based. "
            "Standard table extraction may not work.",
            "warning",
        )
    if not result.tables:
        return ("Analysis complete — no structured tables found.", "warning")
    if result.failed_pages:
        pages = ", ".join(str(p) for p in result.failed_pages[:5])
        return (f"Analysis complete, but some pages could not be read ({pages}).", "warning")
    return ("✓ Analysis complete", "success")
