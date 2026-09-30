"""Joining table pieces that continue across page breaks — conservatively.

A long PDF table is split by page breaks into page-level *fragments*. This
module decides, for each pair "last fragment of the current table" → "next
fragment", whether the next one continues the same logical table.

The decision is evidence-based (:func:`evaluate_join`):

* **Vetoes** — any one keeps the tables separate: not on the next page; not the
  last/first table on its page; different column layout; a different header on
  the new page; a new heading above it; bordered vs. borderless; a column that
  holds dates on one page and numbers on the other.
* **Signals** add or subtract evidence: repeated header, aligned column
  positions, the previous piece ending near the bottom of its page, the next
  piece starting near the top, consistent value types, same detection method.
* Only a total of at least :data:`JOIN_THRESHOLD` joins the pieces.

False merges are worse than a table that stays split (which the user can join
manually), so every rule leans towards "keep separate". The reasons for each
decision are kept for debugging and never contain document text.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher

from pdf_data_converter.core.cell_types import ColumnKind, profile_column
from pdf_data_converter.core.models import ExtractedTable, ExtractionMethod, TablePart
from pdf_data_converter.core.normalizer import NormalizedTable
from pdf_data_converter.core.titles import same_title, title_key

logger = logging.getLogger(__name__)

BBox = tuple[float, float, float, float]
Span = tuple[float, float]

JOIN_THRESHOLD = 0.65

W_HEADER_REPEATED = 0.35
W_HEADER_SIMILAR = 0.25
W_COLUMNS_ALIGNED = 0.30
W_ENDS_NEAR_BOTTOM = 0.10
W_STARTS_NEAR_TOP = 0.10
W_TYPES_CONSISTENT = 0.15
W_SAME_METHOD = 0.05
W_SAME_TITLE = 0.05
P_ENDED_EARLY = -0.35
P_STARTS_LOW = -0.10
P_TYPE_UNCLEAR = -0.10

NEAR_BOTTOM = 0.30
"""The previous piece "reaches the bottom" if at most this share of the page is left below it."""

ENDED_EARLY = 0.35
"""More free space than this below the previous piece suggests its table ended there."""

NEAR_TOP = 0.40
"""The next piece "starts at the top" if it begins in this upper share of its page."""

HEADER_SIMILARITY = 0.85
SAME_COLUMN_OVERLAP = 0.5
MAX_NEIGHBOUR_OVERLAP = 0.25
TYPE_SAMPLE_ROWS = 300

_PUNCTUATION = re.compile(r"[^\w\s]")


@dataclass(frozen=True, slots=True)
class TableFragment:
    """A normalized table found on one page, plus the layout facts joining needs."""

    page_number: int
    index_on_page: int
    tables_on_page: int
    page_height: float
    bbox: BBox
    table: NormalizedTable
    method: ExtractionMethod
    confidence: float
    column_spans: tuple[Span, ...] = ()
    title: str | None = None
    page_lines: frozenset[str] = frozenset()

    @property
    def is_first_on_page(self) -> bool:
        return self.index_on_page == 1

    @property
    def is_last_on_page(self) -> bool:
        return self.index_on_page == self.tables_on_page

    @property
    def label(self) -> str:
        return f"p{self.page_number}#{self.index_on_page}"


@dataclass(frozen=True, slots=True)
class JoinDecision:
    join: bool
    score: float
    reasons: tuple[str, ...]
    column_map: tuple[int, ...] = ()
    """For each column of the next piece, the column of the table it continues."""


# --------------------------------------------------------------------------- helpers


def _header_key(cell: str) -> str:
    return " ".join(_PUNCTUATION.sub(" ", cell).casefold().split())


def header_relation(group: NormalizedTable, piece: NormalizedTable) -> str:
    """``"repeated"``, ``"similar"``, ``"missing"`` or ``"different"``."""
    if not piece.has_detected_header:
        return "missing"
    if not group.has_detected_header or len(group.header) != len(piece.header):
        return "different"
    a = [_header_key(c) for c in group.header]
    b = [_header_key(c) for c in piece.header]
    if a == b:
        return "repeated"
    ratios = [SequenceMatcher(None, x, y).ratio() for x, y in zip(a, b, strict=True)]
    if sum(ratios) / len(ratios) >= HEADER_SIMILARITY and min(ratios) >= 0.6:
        return "similar"
    return "different"


def _overlap_fraction(a: Span, b: Span) -> float:
    overlap = min(a[1], b[1]) - max(a[0], b[0])
    if overlap <= 0:
        return 0.0
    return overlap / max(min(a[1] - a[0], b[1] - b[0]), 0.1)


def map_columns(previous: Sequence[Span], nxt: Sequence[Span]) -> tuple[int, ...] | None:
    """Map each column of ``nxt`` onto the column of ``previous`` it lines up with.

    Returns ``None`` when the layouts don't line up: a column overlaps no
    column (or several) of the other page, or the order is not preserved.
    """
    mapping: list[int] = []
    for span in nxt:
        hits = [
            i
            for i, prev in enumerate(previous)
            if _overlap_fraction(span, prev) >= SAME_COLUMN_OVERLAP
        ]
        if len(hits) != 1:
            return None
        index = hits[0]
        neighbours = [previous[j] for j in (index - 1, index + 1) if 0 <= j < len(previous)]
        if any(_overlap_fraction(span, other) > MAX_NEIGHBOUR_OVERLAP for other in neighbours):
            return None
        if mapping and index <= mapping[-1]:
            return None
        mapping.append(index)
    return tuple(mapping)


def _column_kinds(rows: Sequence[Sequence[str]], width: int) -> list[ColumnKind | None]:
    """Value type per column; ``None`` for a column without any values (no evidence)."""
    sample = rows[-TYPE_SAMPLE_ROWS:]
    kinds: list[ColumnKind | None] = []
    for i in range(width):
        values = [row[i] for row in sample if row[i]]
        kinds.append(profile_column(values).kind if values else None)
    return kinds


# --------------------------------------------------------------------------- decision


@dataclass(slots=True)
class _Group:
    fragments: list[TableFragment]
    rows: list[tuple[str, ...]] = field(default_factory=list)
    scores: list[float | None] = field(default_factory=list)

    @property
    def first(self) -> TableFragment:
        return self.fragments[0]

    @property
    def last(self) -> TableFragment:
        return self.fragments[-1]


def _veto(reason: str) -> JoinDecision:
    return JoinDecision(join=False, score=0.0, reasons=(f"keep separate: {reason}",))


def evaluate_join(
    first: TableFragment,
    last: TableFragment,
    group_rows: Sequence[Sequence[str]],
    piece: TableFragment,
) -> JoinDecision:
    """Decide whether ``piece`` continues the table that started with ``first``
    and currently ends with ``last`` (rows so far: ``group_rows``)."""
    if piece.page_number != last.page_number + 1:
        return _veto("not on the next page")
    if not last.is_last_on_page:
        return _veto("previous table is followed by another table on its page")
    if not piece.is_first_on_page:
        return _veto("another table precedes it on its page")
    if (last.method is ExtractionMethod.LATTICE) != (piece.method is ExtractionMethod.LATTICE):
        return _veto("bordered and borderless tables")
    new_heading = piece.title is not None and not same_title(piece.title, first.title)
    if new_heading and title_key(piece.title or "") not in last.page_lines:
        # (a heading that also appears on the previous page is a running header)
        return _veto("a new heading above it")

    relation = header_relation(first.table, piece.table)
    if relation == "different":
        return _veto("different header")

    width = len(first.table.header)
    same_width = len(piece.table.header) == width
    column_map: tuple[int, ...] | None = tuple(range(width)) if same_width else None
    if last.column_spans and piece.column_spans:
        mapped = map_columns(last.column_spans, piece.column_spans)
        if mapped is None:
            return _veto("column positions don't line up")
        if len(piece.table.header) != width and relation != "missing":
            return _veto("different number of columns")
        column_map = mapped
    elif column_map is None:
        return _veto("different number of columns")

    score = 0.0
    reasons: list[str] = []

    def add(weight: float, reason: str) -> None:
        nonlocal score
        score += weight
        reasons.append(f"{reason} ({weight:+.2f})")

    if relation == "repeated":
        add(W_HEADER_REPEATED, "header repeated")
    elif relation == "similar":
        add(W_HEADER_SIMILAR, "header nearly identical")
    else:
        reasons.append("no header on the new page (+0.00)")

    if last.column_spans and piece.column_spans:
        empty = width - len(column_map)
        note = f", {empty} empty column(s) on this page" if empty else ""
        add(W_COLUMNS_ALIGNED, f"column positions line up{note}")
    else:
        reasons.append("column positions unknown (+0.00)")

    space_below = (last.page_height - last.bbox[3]) / last.page_height
    if space_below <= NEAR_BOTTOM:
        add(W_ENDS_NEAR_BOTTOM, "previous piece reaches the bottom of its page")
    elif space_below > ENDED_EARLY:
        add(P_ENDED_EARLY, "previous piece ends high on its page")
    start = piece.bbox[1] / piece.page_height
    if start <= NEAR_TOP:
        add(W_STARTS_NEAR_TOP, "new piece starts near the top")
    elif start > 0.6:
        add(P_STARTS_LOW, "new piece starts low on its page")

    before = _column_kinds(group_rows, width)
    after_rows = [_expand(row, column_map, width) for row in piece.table.rows]
    after = _column_kinds(after_rows, width)
    unclear = 0
    for kind_before, kind_after in zip(before, after, strict=True):
        if kind_before is None or kind_after is None:
            continue  # an empty column on one side says nothing about its type
        if {kind_before, kind_after} == {ColumnKind.DATE, ColumnKind.NUMBER}:
            return _veto("a column switches between dates and numbers")
        if kind_before is not kind_after:
            unclear += 1
    if unclear == 0:
        add(W_TYPES_CONSISTENT, "value types consistent")
    else:
        add(P_TYPE_UNCLEAR * min(unclear, 2), f"{unclear} column(s) with different value types")

    if last.method is piece.method:
        add(W_SAME_METHOD, "same detection method")
    if piece.title is not None and same_title(piece.title, first.title):
        add(W_SAME_TITLE, "same heading")

    score = round(min(max(score, 0.0), 1.0), 3)
    joined = score >= JOIN_THRESHOLD
    verdict = "join" if joined else f"keep separate (needs {JOIN_THRESHOLD:.2f})"
    reasons.append(f"total {score:.2f} -> {verdict}")
    return JoinDecision(joined, score, tuple(reasons), column_map)


def _expand(row: Sequence[str], column_map: Sequence[int], width: int) -> tuple[str, ...]:
    """Place a row of the next piece into the full column layout of the table."""
    if len(column_map) == width and list(column_map) == list(range(width)):
        return tuple(row)
    cells = [""] * width
    for value, index in zip(row, column_map, strict=True):
        cells[index] = value
    return tuple(cells)


def _is_header_row(row: Sequence[str], header: Sequence[str]) -> bool:
    return [_header_key(c) for c in row] == [_header_key(c) for c in header]


# --------------------------------------------------------------------------- building tables


def _part(fragment: TableFragment, row_count: int, score: float | None) -> TablePart:
    return TablePart(
        page=fragment.page_number,
        index_on_page=fragment.index_on_page,
        row_count=row_count,
        method=fragment.method,
        confidence=fragment.confidence,
        title=fragment.title,
        join_score=score,
    )


def build_tables(
    fragments: Sequence[TableFragment], *, join: bool = True
) -> tuple[tuple[ExtractedTable, ...], tuple[JoinDecision, ...]]:
    """Turn page fragments (document order) into logical tables.

    Returns the tables and every join decision that was evaluated.
    """
    groups: list[_Group] = []
    counts: list[list[int]] = []
    decisions: list[JoinDecision] = []
    for fragment in fragments:
        if join and groups:
            current = groups[-1]
            decision = evaluate_join(current.first, current.last, current.rows, fragment)
            decisions.append(decision)
            logger.debug(
                "Join %s -> %s: %s", current.last.label, fragment.label, "; ".join(decision.reasons)
            )
            if decision.join:
                width = len(current.first.table.header)
                header = current.first.table.header
                added = [
                    row
                    for row in (_expand(r, decision.column_map, width) for r in fragment.table.rows)
                    if not _is_header_row(row, header)
                ]
                current.fragments.append(fragment)
                current.rows.extend(added)
                current.scores.append(decision.score)
                counts[-1].append(len(added))
                continue
        groups.append(_Group([fragment], list(fragment.table.rows), [None]))
        counts.append([len(fragment.table.rows)])
    tables = []
    for table_id, (group, group_counts) in enumerate(zip(groups, counts, strict=True), start=1):
        tables.append(_build(table_id, group, group_counts))
    return tuple(tables), tuple(decisions)


def _build(table_id: int, group: _Group, row_counts: list[int]) -> ExtractedTable:
    first = group.first
    parts = tuple(
        _part(fragment, count, score)
        for fragment, score, count in zip(group.fragments, group.scores, row_counts, strict=True)
    )
    return ExtractedTable(
        table_id=table_id,
        page_start=first.page_number,
        page_end=group.last.page_number,
        index_on_page=first.index_on_page,
        header=first.table.header,
        rows=tuple(group.rows),
        method=first.method,
        confidence=min(f.confidence for f in group.fragments),
        has_detected_header=first.table.has_detected_header,
        name=first.title,
        parts=parts,
    )


# --------------------------------------------------------------------------- manual edits

IdMap = dict[int, tuple[int, ...]]


def _renumber(tables: Sequence[ExtractedTable]) -> tuple[ExtractedTable, ...]:
    return tuple(replace(t, table_id=i) for i, t in enumerate(tables, start=1))


def split_table(
    tables: Sequence[ExtractedTable], table_id: int
) -> tuple[tuple[ExtractedTable, ...], IdMap]:
    """Split a joined table back into its page parts.

    Returns the renumbered tables and a map ``old id → new id(s)``.
    """
    result: list[ExtractedTable] = []
    sources: list[int] = []
    for table in tables:
        if table.table_id != table_id or not table.is_joined:
            result.append(table)
            sources.append(table.table_id)
            continue
        offset = 0
        for part in table.parts:
            rows = table.rows[offset : offset + part.row_count]
            offset += part.row_count
            result.append(
                replace(
                    table,
                    page_start=part.page,
                    page_end=part.page,
                    index_on_page=part.index_on_page,
                    rows=rows,
                    method=part.method,
                    confidence=part.confidence,
                    name=part.title if part.title is not None else table.name,
                    parts=(replace(part, join_score=None),),
                )
            )
            sources.append(table.table_id)
    return _renumber(result), _id_map(sources)


def can_join(first: ExtractedTable, second: ExtractedTable) -> bool:
    """Manual join is allowed only when the result is unambiguous."""
    if first.column_count != second.column_count:
        return False
    if not second.has_detected_header:
        return True
    return [_header_key(c) for c in first.header] == [_header_key(c) for c in second.header]


def join_tables(
    tables: Sequence[ExtractedTable], first_id: int, second_id: int
) -> tuple[tuple[ExtractedTable, ...], IdMap]:
    """Manually append table ``second_id`` to the table directly before it."""
    ids = [t.table_id for t in tables]
    index = ids.index(first_id)
    if index + 1 >= len(tables) or tables[index + 1].table_id != second_id:
        raise ValueError("Only a table and the one directly after it can be joined.")
    first, second = tables[index], tables[index + 1]
    if not can_join(first, second):
        raise ValueError("These tables have different columns or headers.")
    added = tuple(row for row in second.rows if not _is_header_row(row, first.header))
    first_parts = first.parts or (_single_part(first),)
    second_parts = tuple(
        replace(p, join_score=None) for p in (second.parts or (_single_part(second),))
    )
    if second_parts:
        extra = len(second.rows) - len(added)
        head = second_parts[0]
        second_parts = (replace(head, row_count=max(head.row_count - extra, 0)), *second_parts[1:])
    joined = replace(
        first,
        page_end=max(first.page_end, second.page_end),
        rows=first.rows + added,
        confidence=min(first.confidence, second.confidence),
        parts=first_parts + second_parts,
    )
    result = [*tables[:index], joined, *tables[index + 2 :]]
    sources = [*ids[:index], first_id, *ids[index + 2 :]]
    renumbered = _renumber(result)
    id_map = _id_map(sources)
    id_map[second_id] = id_map[first_id]
    return renumbered, id_map


def _single_part(table: ExtractedTable) -> TablePart:
    return TablePart(
        page=table.page_start,
        index_on_page=table.index_on_page,
        row_count=table.row_count,
        method=table.method,
        confidence=table.confidence,
        title=table.name,
    )


def _id_map(sources: Sequence[int]) -> IdMap:
    mapping: dict[int, list[int]] = {}
    for new_id, old_id in enumerate(sources, start=1):
        mapping.setdefault(old_id, []).append(new_id)
    return {old: tuple(new) for old, new in mapping.items()}
