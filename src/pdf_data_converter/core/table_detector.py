"""Table detection strategies and quality scoring.

Each strategy proposes :class:`TableCandidate` objects for a page. Candidates
are scored by :func:`score_grid` and only kept when they clear a per-strategy
threshold, so a strategy that is prone to false positives (the generic text
fallback) must produce very convincing output before it is trusted.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from pdf_data_converter.core.alignment import AlignmentSettings, Word, detect_aligned_tables
from pdf_data_converter.core.models import ExtractionMethod
from pdf_data_converter.core.normalizer import clean_cell

logger = logging.getLogger(__name__)

BBox = tuple[float, float, float, float]
Span = tuple[float, float]
Grid = Sequence[Sequence[object | None]]

PROSE_CELL_CHARS = 45
PROSE_CELL_WORDS = 7


@dataclass(frozen=True, slots=True)
class TableCandidate:
    rows: tuple[tuple[str | None, ...], ...]
    bbox: BBox
    method: ExtractionMethod
    score: float
    column_spans: tuple[Span, ...] = ()
    """x-range of every raw grid column; empty when unknown."""


def _plumber_spans(table: Any, width: int) -> tuple[Span, ...]:
    """Column x-ranges of a pdfplumber table, if they match the grid width."""
    try:
        spans = tuple((float(c.bbox[0]), float(c.bbox[2])) for c in table.columns)
    except (AttributeError, TypeError, IndexError):
        return ()
    return spans if len(spans) == width else ()


def _grid_width(grid: Grid) -> int:
    return max((len(row) for row in grid), default=0)


def score_grid(grid: Grid) -> float:
    """Rate how table-like a raw grid is, from 0 (not a table) to 1.

    Rewards: well-filled cells, rows that use several columns, and size.
    Penalizes: prose-like cells (long runs of words), which is how page text
    wrongly captured as a "table" usually shows up.
    """
    rows = [[clean_cell(cell) for cell in row] for row in grid]
    rows = [row for row in rows if any(row)]
    if len(rows) < 2:
        return 0.0
    width = max(len(row) for row in rows)
    active_columns = sum(1 for i in range(width) if any(i < len(r) and r[i] for r in rows))
    if active_columns < 2:
        return 0.0

    filled = [cell for row in rows for cell in row if cell]
    fill_ratio = len(filled) / (len(rows) * active_columns)
    multi_cell_rows = sum(1 for row in rows if sum(1 for c in row if c) >= 2) / len(rows)
    size = min(1.0, (len(rows) - 1) / 4) * min(1.0, (active_columns - 1) / 2)
    prose = sum(
        1
        for cell in filled
        if len(cell) >= PROSE_CELL_CHARS and cell.count(" ") + 1 >= PROSE_CELL_WORDS
    ) / len(filled)

    score = 0.4 * min(fill_ratio, 1.0) + 0.35 * multi_cell_rows + 0.25 * size - 0.8 * prose
    return round(min(max(score, 0.0), 1.0), 3)


def _as_rows(grid: Grid) -> tuple[tuple[str | None, ...], ...]:
    return tuple(tuple(None if c is None else str(c) for c in row) for row in grid)


class TableStrategy(Protocol):
    method: ExtractionMethod
    threshold: float

    def find(self, page: Any) -> list[TableCandidate]:
        """Return scored candidates found on a pdfplumber page."""
        ...


class LatticeStrategy:
    """Tables whose cells are delimited by drawn lines or rectangle edges."""

    method = ExtractionMethod.LATTICE
    threshold = 0.35
    settings: dict[str, Any] = {  # noqa: RUF012 - read-only class constant
        "vertical_strategy": "lines",
        "horizontal_strategy": "lines",
        "snap_tolerance": 3,
        "join_tolerance": 3,
        "intersection_tolerance": 3,
        "edge_min_length": 10,
    }

    def find(self, page: Any) -> list[TableCandidate]:
        candidates = []
        for table in page.find_tables(self.settings):
            grid = table.extract()
            spans = _plumber_spans(table, _grid_width(grid))
            candidates.append(
                TableCandidate(
                    _as_rows(grid), tuple(table.bbox), self.method, score_grid(grid), spans
                )
            )
        return candidates


class AlignmentStrategy:
    """Borderless tables detected from whitespace column alignment."""

    method = ExtractionMethod.ALIGNMENT
    threshold = 0.5

    def __init__(self, settings: AlignmentSettings | None = None) -> None:
        self._settings = settings or AlignmentSettings()

    def find(self, page: Any) -> list[TableCandidate]:
        words = [Word.from_mapping(w) for w in page.extract_words(keep_blank_chars=False)]
        return [
            TableCandidate(
                _as_rows(t.rows), t.bbox, self.method, score_grid(t.rows), tuple(t.columns)
            )
            for t in detect_aligned_tables(words, self._settings)
        ]


class TextFallbackStrategy:
    """pdfplumber's generic text strategy. Prone to false positives, so it is
    only consulted when the other strategies found nothing and it must score
    highly to be accepted."""

    method = ExtractionMethod.TEXT_FALLBACK
    threshold = 0.7
    settings: dict[str, Any] = {  # noqa: RUF012 - read-only class constant
        "vertical_strategy": "text",
        "horizontal_strategy": "text",
        "min_words_vertical": 3,
        "min_words_horizontal": 2,
    }

    def find(self, page: Any) -> list[TableCandidate]:
        words = [Word.from_mapping(w) for w in page.extract_words()]
        candidates = []
        for table in page.find_tables(self.settings):
            grid = table.extract()
            cells = [tuple(cell) for cell in table.cells if cell is not None]
            score = 0.0 if cuts_through_words(cells, words) else score_grid(grid)
            spans = _plumber_spans(table, _grid_width(grid))
            candidates.append(
                TableCandidate(_as_rows(grid), tuple(table.bbox), self.method, score, spans)
            )
        return candidates


def cuts_through_words(
    cells: Sequence[BBox], words: Sequence[Word], tolerance: float = 0.02
) -> bool:
    """True if column boundaries split words apart (e.g. ``"This qua" | "rterly"``).

    Genuine table columns are separated by whitespace, so a boundary running
    through the middle of words is proof that prose was misread as a table.
    """
    if not cells:
        return False
    left = min(c[0] for c in cells)
    right = max(c[2] for c in cells)
    top = min(c[1] for c in cells)
    bottom = max(c[3] for c in cells)
    boundaries = {round(x, 1) for c in cells for x in (c[0], c[2])} - {
        round(left, 1),
        round(right, 1),
    }
    inside = [
        w for w in words if left <= w.center_x <= right and top <= (w.top + w.bottom) / 2 <= bottom
    ]
    if not inside or not boundaries:
        return False
    cut = sum(1 for w in inside if any(w.x0 + 1 < b < w.x1 - 1 for b in boundaries))
    return cut / len(inside) > tolerance


def overlap_ratio(a: BBox, b: BBox) -> float:
    """Intersection area divided by the smaller box's area."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return (width * height) / smaller if smaller > 0 else 0.0


def select_non_overlapping(
    candidates: Sequence[TableCandidate], max_overlap: float = 0.3
) -> list[TableCandidate]:
    """Keep the best-scoring candidate of every group of overlapping ones."""
    kept: list[TableCandidate] = []
    for candidate in sorted(candidates, key=lambda c: c.score, reverse=True):
        if all(overlap_ratio(candidate.bbox, k.bbox) <= max_overlap for k in kept):
            kept.append(candidate)
    return kept
