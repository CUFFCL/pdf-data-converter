"""Borderless table detection based on whitespace column alignment.

Many real-world tables (bank statements, reports) have no ruling lines. This
module finds them from word geometry alone:

1. Words are grouped into visual *lines*.
2. Each line is split into *segments* wherever the horizontal gap between
   words is much wider than normal word spacing.
3. Runs of consecutive lines with two or more segments form candidate
   *blocks*. Prose has one segment per line and therefore never starts a block.
4. Column boundaries are the whitespace "rivers" shared by the block's lines.
5. Words are assigned to columns, producing a raw grid for scoring/normalizing.

Everything here is pure geometry on :class:`Word` objects, so it is unit
testable without a PDF.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pdf_data_converter.core.cell_types import looks_like_value

BBox = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def height(self) -> float:
        return max(self.bottom - self.top, 0.1)

    @property
    def center_x(self) -> float:
        return (self.x0 + self.x1) / 2

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> Word:
        """Build from a pdfplumber ``extract_words`` dictionary."""
        return cls(
            text=str(data["text"]),
            x0=float(data["x0"]),  # type: ignore[arg-type]
            x1=float(data["x1"]),  # type: ignore[arg-type]
            top=float(data["top"]),  # type: ignore[arg-type]
            bottom=float(data["bottom"]),  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class Segment:
    words: tuple[Word, ...]

    @property
    def x0(self) -> float:
        return self.words[0].x0

    @property
    def x1(self) -> float:
        return self.words[-1].x1

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)


@dataclass(frozen=True, slots=True)
class Line:
    segments: tuple[Segment, ...]
    top: float
    bottom: float

    @property
    def is_tabular(self) -> bool:
        return len(self.segments) >= 2

    @property
    def x0(self) -> float:
        return self.segments[0].x0

    @property
    def x1(self) -> float:
        return self.segments[-1].x1

    @property
    def height(self) -> float:
        return max(self.bottom - self.top, 0.1)


@dataclass(frozen=True, slots=True)
class AlignmentSettings:
    min_gap: float = 7.0
    """Minimum horizontal gap (points) that can separate two columns."""

    gap_char_factor: float = 1.8
    """Column gap threshold as a multiple of the median character width."""

    min_tabular_lines: int = 3
    """A block needs at least this many multi-segment lines to count as a table."""

    max_continuation_lines: int = 2
    """Single-segment lines tolerated inside a block (wrapped cells, subtotals)."""

    max_line_gap_factor: float = 2.0
    """Vertical gap (in median line heights) that ends a block."""

    continuation_max_width: float = 0.6
    """Single-segment lines wider than this share of the block are prose."""


@dataclass(slots=True)
class AlignedTable:
    rows: list[list[str]]
    bbox: BBox
    columns: list[tuple[float, float]]
    """x-range of each column (same order as the cells in ``rows``)."""


# --------------------------------------------------------------------------- lines


def group_lines(words: Sequence[Word]) -> list[list[Word]]:
    """Group words into visual lines (top-to-bottom, each left-to-right)."""
    lines: list[list[Word]] = []
    line_top = line_height = 0.0
    for word in sorted(words, key=lambda w: (w.top, w.x0)):
        if lines and word.top < line_top + 0.6 * line_height:
            lines[-1].append(word)
            continue
        lines.append([word])
        line_top, line_height = word.top, word.height
    return [sorted(line, key=lambda w: w.x0) for line in lines]


def column_gap_threshold(words: Sequence[Word], settings: AlignmentSettings) -> float:
    widths = [(w.x1 - w.x0) / len(w.text) for w in words if len(w.text) >= 2]
    if not widths:
        return settings.min_gap
    return max(settings.min_gap, settings.gap_char_factor * statistics.median(widths))


def split_segments(line_words: Sequence[Word], gap: float) -> Line:
    segments: list[list[Word]] = []
    for word in line_words:
        if segments and word.x0 - segments[-1][-1].x1 <= gap:
            segments[-1].append(word)
        else:
            segments.append([word])
    return Line(
        segments=tuple(Segment(tuple(seg)) for seg in segments),
        top=min(w.top for w in line_words),
        bottom=max(w.bottom for w in line_words),
    )


# --------------------------------------------------------------------------- blocks


def find_blocks(lines: Sequence[Line], settings: AlignmentSettings) -> list[list[Line]]:
    """Split lines into runs that look tabular."""
    if not lines:
        return []
    median_height = statistics.median(line.height for line in lines)
    max_gap = settings.max_line_gap_factor * median_height
    blocks: list[list[Line]] = []
    current: list[Line] = []
    pending: list[Line] = []

    def flush() -> None:
        if sum(1 for line in current if line.is_tabular) >= settings.min_tabular_lines:
            blocks.append(list(current))
        current.clear()
        pending.clear()

    for line in lines:
        previous = (pending or current)[-1] if current else None
        close = previous is not None and line.top - previous.bottom <= max_gap
        if line.is_tabular:
            if not close:
                flush()
            current.extend(pending)
            pending.clear()
            current.append(line)
            continue
        block_width = (
            max(ln.x1 for ln in current) - min(ln.x0 for ln in current) if current else 0.0
        )
        is_continuation = (
            close
            and len(pending) < settings.max_continuation_lines
            and (line.x1 - line.x0) <= settings.continuation_max_width * block_width
        )
        if is_continuation:
            pending.append(line)
        else:
            flush()
    flush()
    return blocks


# --------------------------------------------------------------------------- columns


def _merge_intervals(intervals: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for x0, x1 in sorted(intervals):
        if merged and x0 <= merged[-1][1] + 1.0:
            merged[-1] = (merged[-1][0], max(merged[-1][1], x1))
        else:
            merged.append((x0, x1))
    return merged


def _overlaps(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def column_intervals(block: Sequence[Line]) -> list[tuple[float, float]]:
    """Derive column x-ranges from the lines with the most common segment count.

    Using the modal lines keeps a single header cell that spans two columns
    from fusing them; segments of other lines that fall in otherwise empty
    x-ranges (sparse columns) are then added as extra columns.
    """
    tabular = [line for line in block if line.is_tabular]
    counts = Counter(len(line.segments) for line in tabular)
    modal = max(counts, key=lambda n: (counts[n], n))
    core = [line for line in tabular if len(line.segments) == modal]
    if len(core) < 2:
        core = tabular
    core_ids = {id(line) for line in core}
    columns = _merge_intervals([(s.x0, s.x1) for line in core for s in line.segments])
    extra = [
        (s.x0, s.x1)
        for line in tabular
        if id(line) not in core_ids
        for s in line.segments
        if not any(_overlaps((s.x0, s.x1), col) for col in columns)
    ]
    return _merge_intervals(columns + extra) if extra else columns


def _nearest_column(x: float, columns: Sequence[tuple[float, float]]) -> int:
    def distance(col: tuple[float, float]) -> float:
        if col[0] <= x <= col[1]:
            return 0.0
        return min(abs(x - col[0]), abs(x - col[1]))

    return min(range(len(columns)), key=lambda i: distance(columns[i]))


def assign_cells(line: Line, columns: Sequence[tuple[float, float]]) -> list[str]:
    cells: list[list[str]] = [[] for _ in columns]
    for segment in line.segments:
        hits = [i for i, col in enumerate(columns) if _overlaps((segment.x0, segment.x1), col)]
        if len(hits) == 1:
            cells[hits[0]].append(segment.text)
            continue
        if not hits:
            center = (segment.x0 + segment.x1) / 2
            cells[_nearest_column(center, columns)].append(segment.text)
            continue
        for word in segment.words:  # segment bridges columns: split per word
            cells[_nearest_column(word.center_x, columns)].append(word.text)
    return [" ".join(parts) for parts in cells]


def _is_wrapped_text(cells: Sequence[str], previous: Sequence[str]) -> int | None:
    """Index of the cell a single-segment line continues, if it is a wrapped cell."""
    filled = [i for i, cell in enumerate(cells) if cell]
    if len(filled) != 1:
        return None
    index = filled[0]
    if index == 0 or not previous[index]:
        return None
    if looks_like_value(cells[index]) or looks_like_value(previous[index]):
        return None
    return index


def block_to_table(block: Sequence[Line]) -> AlignedTable:
    columns = column_intervals(block)
    rows: list[list[str]] = []
    for line in block:
        cells = assign_cells(line, columns)
        if not line.is_tabular and rows:
            wrapped = _is_wrapped_text(cells, rows[-1])
            if wrapped is not None:
                rows[-1][wrapped] = f"{rows[-1][wrapped]} {cells[wrapped]}"
                continue
        rows.append(cells)
    bbox = (
        min(line.x0 for line in block),
        block[0].top,
        max(line.x1 for line in block),
        block[-1].bottom,
    )
    return AlignedTable(rows=rows, bbox=bbox, columns=list(columns))


def detect_aligned_tables(
    words: Sequence[Word], settings: AlignmentSettings | None = None
) -> list[AlignedTable]:
    """Find whitespace-aligned tables among ``words``."""
    settings = settings or AlignmentSettings()
    if not words:
        return []
    gap = column_gap_threshold(words, settings)
    lines = [split_segments(line, gap) for line in group_lines(words)]
    return [block_to_table(block) for block in find_blocks(lines, settings)]
