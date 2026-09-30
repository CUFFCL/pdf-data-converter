"""Clean-up of raw extracted grids into rectangular, well-labelled tables.

The normalizer fixes *structural* problems (``None`` cells, ragged rows, empty
rows/columns, duplicate or missing headers, repeated header rows, embedded line
breaks). It never rewrites cell *content* beyond whitespace, because guessing
wrong would silently change the meaning of the data.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from pdf_data_converter.core.cell_types import looks_like_value

RawTable = Sequence[Sequence[object | None]]

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE = re.compile(r"\s+")
_YEAR = re.compile(r"(19|20)\d{2}")

HEADER_MIN_FILL = 0.5
HEADER_VALUE_MARGIN = 0.25


@dataclass(frozen=True, slots=True)
class NormalizedTable:
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    has_detected_header: bool
    kept_columns: tuple[int, ...] = ()
    """Indices of the raw grid columns that survived (empty ones are dropped)."""


def clean_cell(value: object | None) -> str:
    """Normalize one cell: ``None`` → ``""``, strip control characters and
    collapse all whitespace (including line breaks inside cells) to single spaces."""
    if value is None:
        return ""
    text = _CONTROL_CHARS.sub("", str(value))
    return _WHITESPACE.sub(" ", text).strip()


def _rectangular(rows: list[list[str]]) -> list[list[str]]:
    width = max(len(row) for row in rows)
    return [row + [""] * (width - len(row)) for row in rows]


def _non_empty_columns(rows: list[list[str]]) -> list[int]:
    return [i for i in range(len(rows[0])) if any(row[i] for row in rows)]


def _value_ratio(cells: Sequence[str]) -> float:
    filled = [cell for cell in cells if cell]
    if not filled:
        return 0.0
    return sum(1 for cell in filled if looks_like_value(cell)) / len(filled)


def looks_like_header(rows: Sequence[Sequence[str]]) -> bool:
    """Heuristic: is the first row a header rather than data?

    A header row is mostly filled and contains clearly fewer numbers/dates
    than the body (so year headers like ``2024 | 2025`` still qualify when the
    body is numeric-heavy but a numeric first data row does not).
    """
    if len(rows) < 2:
        return False
    first = rows[0]
    filled = sum(1 for cell in first if cell)
    if not first or filled / len(first) < HEADER_MIN_FILL:
        return False
    head_ratio = _value_ratio(first)
    if head_ratio == 0.0:
        return True
    if _has_year_headers(rows):
        return True
    body_ratio = _value_ratio([cell for row in rows[1:] for cell in row])
    return head_ratio + HEADER_VALUE_MARGIN <= body_ratio


def _has_year_headers(rows: Sequence[Sequence[str]]) -> bool:
    """``Metric | 2024 | 2025`` over non-year values: years label the columns."""
    value_columns = [i for i, cell in enumerate(rows[0]) if looks_like_value(cell)]
    if not all(_YEAR.fullmatch(rows[0][i]) for i in value_columns):
        return False
    return all(
        any(row[i] and not _YEAR.fullmatch(row[i]) for row in rows[1:]) for i in value_columns
    )


def make_unique_headers(names: Sequence[str]) -> tuple[str, ...]:
    """Fill blank names with ``Column N`` and suffix duplicates with ``(2)``, ``(3)``…"""
    result: list[str] = []
    seen: set[str] = set()
    for index, raw in enumerate(names, start=1):
        base = raw or f"Column {index}"
        candidate, counter = base, 2
        while candidate.casefold() in seen:
            candidate = f"{base} ({counter})"
            counter += 1
        seen.add(candidate.casefold())
        result.append(candidate)
    return tuple(result)


def _is_repeated_header(row: Sequence[str], header: Sequence[str]) -> bool:
    return [cell.casefold() for cell in row] == [cell.casefold() for cell in header]


def normalize_table(raw: RawTable, *, detect_header: bool = True) -> NormalizedTable | None:
    """Turn a raw extracted grid into a :class:`NormalizedTable`.

    Returns ``None`` when nothing meaningful is left (all cells empty).
    """
    rows = [[clean_cell(cell) for cell in row] for row in raw]
    rows = [row for row in rows if any(row)]
    if not rows:
        return None
    rows = _rectangular(rows)
    keep = _non_empty_columns(rows)
    rows = [[row[i] for i in keep] for row in rows]
    if not rows[0]:
        return None

    header_detected = detect_header and looks_like_header(rows)
    if header_detected:
        raw_header, body = rows[0], rows[1:]
        body = [row for row in body if not _is_repeated_header(row, raw_header)]
    else:
        raw_header, body = [""] * len(rows[0]), rows
    return NormalizedTable(
        header=make_unique_headers(raw_header),
        rows=tuple(tuple(row) for row in body),
        has_detected_header=header_detected,
        kept_columns=tuple(keep),
    )
