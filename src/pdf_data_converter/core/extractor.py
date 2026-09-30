"""Per-page table extraction pipeline.

Order of operations for one page:

1. Drop diagonal text (watermarks such as "CONFIDENTIAL") so it cannot leak
   into cells.
2. Ruled-line (lattice) tables are found first: borders are the strongest
   evidence a table exists.
3. The text inside accepted lattice tables is removed, then the remaining text
   is searched for whitespace-aligned (borderless) tables.
4. Only if nothing was found so far, the generic text fallback is consulted.
5. Candidates are de-duplicated, ordered top-to-bottom and normalized.

Only text characters and drawn lines are ever consulted. Images, logos,
photos, signatures and other raster content are never read or processed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pdf_data_converter.core.models import ExtractionMethod
from pdf_data_converter.core.normalizer import NormalizedTable, normalize_table
from pdf_data_converter.core.table_detector import (
    AlignmentStrategy,
    BBox,
    LatticeStrategy,
    Span,
    TableCandidate,
    TableStrategy,
    TextFallbackStrategy,
    select_non_overlapping,
)
from pdf_data_converter.core.titles import infer_title, short_lines

CONFIDENCE_ADJUSTMENT = {
    ExtractionMethod.LATTICE: 0.15,
    ExtractionMethod.ALIGNMENT: 0.0,
    ExtractionMethod.TEXT_FALLBACK: -0.1,
}
MIN_WORDS_FOR_FALLBACK = 12


@dataclass(frozen=True, slots=True)
class PageTable:
    table: NormalizedTable
    method: ExtractionMethod
    confidence: float
    bbox: BBox
    column_spans: tuple[Span, ...] = ()
    """x-range of each normalized column; empty when unknown."""

    title: str | None = None
    page_lines: frozenset[str] = frozenset()
    """Short text lines of the page (running headers/footers are recognised by them)."""


def _kept_spans(candidate: TableCandidate, table: NormalizedTable) -> tuple[Span, ...]:
    spans = candidate.column_spans
    if not spans or any(i >= len(spans) for i in table.kept_columns):
        return ()
    return tuple(spans[i] for i in table.kept_columns)


def _is_skewed(obj: dict[str, Any]) -> bool:
    """True for characters rotated by a non-right angle (typical watermarks)."""
    matrix = obj.get("matrix")
    if not matrix:
        return False
    a, b = float(matrix[0]), float(matrix[1])
    norm = math.hypot(a, b) or 1.0
    return abs(a) > 0.1 * norm and abs(b) > 0.1 * norm


def _center_inside(obj: dict[str, Any], boxes: Sequence[BBox]) -> bool:
    cx = (obj["x0"] + obj["x1"]) / 2
    cy = (obj["top"] + obj["bottom"]) / 2
    return any(x0 <= cx <= x1 and top <= cy <= bottom for x0, top, x1, bottom in boxes)


def _without_watermarks(page: Any) -> Any:
    return page.filter(lambda obj: obj.get("object_type") != "char" or not _is_skewed(obj))


def _remaining_text(page: Any, claimed: Sequence[BBox]) -> Any:
    """Upright text not already claimed by an accepted table."""

    def keep(obj: dict[str, Any]) -> bool:
        if obj.get("object_type") != "char":
            return True
        return bool(obj.get("upright", True)) and not _center_inside(obj, claimed)

    return page.filter(keep)


class TableExtractor:
    """Runs the detection strategies on one page and returns normalized tables."""

    def __init__(
        self,
        lattice: TableStrategy | None = None,
        alignment: TableStrategy | None = None,
        fallback: TableStrategy | None = None,
        *,
        use_fallback: bool = True,
    ) -> None:
        self._lattice = lattice or LatticeStrategy()
        self._alignment = alignment or AlignmentStrategy()
        self._fallback = (fallback or TextFallbackStrategy()) if use_fallback else None

    @staticmethod
    def _accepted(strategy: TableStrategy, page: Any) -> list[TableCandidate]:
        return [c for c in strategy.find(page) if c.score >= strategy.threshold]

    def find_candidates(self, page: Any) -> list[TableCandidate]:
        page = _without_watermarks(page)
        lattice = self._accepted(self._lattice, page)
        remaining = _remaining_text(page, [c.bbox for c in lattice])
        aligned = self._accepted(self._alignment, remaining)
        found = lattice + aligned
        use_fallback = not found and self._fallback is not None
        if use_fallback and len(remaining.extract_words()) >= MIN_WORDS_FOR_FALLBACK:
            found = self._accepted(self._fallback, remaining)  # type: ignore[arg-type]
        selected = select_non_overlapping(found)
        return sorted(selected, key=lambda c: (round(c.bbox[1]), c.bbox[0]))

    def extract_page(self, page: Any) -> list[PageTable]:
        results = []
        candidates = self.find_candidates(page)
        words: list[dict[str, Any]] = []
        lines: frozenset[str] = frozenset()
        if candidates:  # font info is only needed to look for headings
            clean = _without_watermarks(page)
            words = clean.extract_words(extra_attrs=["size", "fontname"])
            lines = short_lines(words)
        for candidate in candidates:
            normalized = normalize_table(candidate.rows)
            if normalized is None or len(normalized.header) < 2 or not normalized.rows:
                continue
            confidence = candidate.score + CONFIDENCE_ADJUSTMENT[candidate.method]
            results.append(
                PageTable(
                    table=normalized,
                    method=candidate.method,
                    confidence=round(min(max(confidence, 0.0), 1.0), 3),
                    bbox=candidate.bbox,
                    column_spans=_kept_spans(candidate, normalized),
                    title=infer_title(words, candidate.bbox),
                    page_lines=lines,
                )
            )
        return results
