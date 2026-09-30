"""Immutable data models produced by the analysis/extraction pipeline.

All models are frozen dataclasses built from tuples. They cross the process
boundary (pickled from the worker process to the GUI) and cannot be mutated
afterwards, so GUI code can share them freely.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class ExtractionMethod(StrEnum):
    """How a table was located on the page."""

    LATTICE = "lattice"
    """Cell borders / ruling lines drawn in the PDF."""

    ALIGNMENT = "alignment"
    """Text laid out in vertically aligned columns separated by whitespace."""

    TEXT_FALLBACK = "text"
    """pdfplumber's generic text strategy, used only when nothing else matched."""

    @property
    def label(self) -> str:
        return {
            ExtractionMethod.LATTICE: "Ruled lines",
            ExtractionMethod.ALIGNMENT: "Column alignment",
            ExtractionMethod.TEXT_FALLBACK: "Text fallback",
        }[self]


class ConfidenceLevel(StrEnum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"

    @classmethod
    def from_score(cls, score: float) -> ConfidenceLevel:
        if score >= 0.75:
            return cls.HIGH
        if score >= 0.5:
            return cls.MEDIUM
        return cls.LOW


@dataclass(frozen=True, slots=True)
class TablePart:
    """One page-level piece of a (possibly multi-page) table."""

    page: int
    index_on_page: int
    row_count: int
    method: ExtractionMethod
    confidence: float
    title: str | None = None
    join_score: float | None = None
    """Evidence score that attached this part to the previous one.

    ``None`` for the first part of a table and for manual joins.
    """


@dataclass(frozen=True, slots=True)
class ExtractedTable:
    """A single normalized table found in a PDF."""

    table_id: int
    """1-based, unique within one analysis result."""

    page_start: int
    page_end: int
    index_on_page: int
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    method: ExtractionMethod
    confidence: float
    has_detected_header: bool = True
    name: str | None = None
    """Heading directly above the table, only when reliably detected."""

    parts: tuple[TablePart, ...] = ()
    """Page pieces this table was built from (more than one = joined)."""

    @property
    def row_count(self) -> int:
        """Number of data rows (the header row is not counted)."""
        return len(self.rows)

    @property
    def column_count(self) -> int:
        return len(self.header)

    @property
    def confidence_level(self) -> ConfidenceLevel:
        return ConfidenceLevel.from_score(self.confidence)

    @property
    def page_label(self) -> str:
        if self.page_start == self.page_end:
            return f"Page {self.page_start}"
        return f"Pages {self.page_start}–{self.page_end}"

    @property
    def part_count(self) -> int:
        return max(1, len(self.parts))

    @property
    def is_joined(self) -> bool:
        """True when rows from several page pieces were combined."""
        return len(self.parts) > 1

    @property
    def display_name(self) -> str:
        return self.name or f"Table {self.table_id}"

    @property
    def title(self) -> str:
        return f"{self.display_name} — {self.page_label}"


@dataclass(frozen=True, slots=True)
class PageSummary:
    """Per-page analysis statistics."""

    page_number: int
    table_count: int
    row_count: int
    image_count: int
    char_count: int
    error: str | None = None

    @property
    def looks_image_based(self) -> bool:
        """True when the page has (almost) no text layer but does carry images."""
        return self.char_count < 20 and self.image_count > 0


@dataclass(frozen=True, slots=True)
class DocumentInfo:
    """File-level facts about the analysed PDF. Contains no page content."""

    path: Path
    file_size: int
    page_count: int
    metadata: tuple[tuple[str, str], ...] = ()

    @property
    def name(self) -> str:
        return self.path.name


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    document: DocumentInfo
    pages: tuple[PageSummary, ...]
    tables: tuple[ExtractedTable, ...]
    duration_seconds: float = 0.0

    @property
    def total_rows(self) -> int:
        return sum(table.row_count for table in self.tables)

    @property
    def images_ignored(self) -> int:
        return sum(page.image_count for page in self.pages)

    @property
    def total_chars(self) -> int:
        return sum(page.char_count for page in self.pages)

    @property
    def failed_pages(self) -> tuple[int, ...]:
        return tuple(page.page_number for page in self.pages if page.error)

    @property
    def likely_scanned(self) -> bool:
        """Heuristic: most pages have no usable text layer.

        A document with essentially no extractable text at all is also flagged,
        even without images, because standard extraction cannot work on it.
        """
        if not self.pages:
            return False
        if self.total_chars < 20:
            return True
        image_pages = sum(1 for page in self.pages if page.looks_image_based)
        return image_pages / len(self.pages) >= 0.5
