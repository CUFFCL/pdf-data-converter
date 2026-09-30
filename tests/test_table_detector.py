from pdf_data_converter.core.alignment import Word
from pdf_data_converter.core.models import ExtractionMethod
from pdf_data_converter.core.table_detector import (
    TableCandidate,
    cuts_through_words,
    overlap_ratio,
    score_grid,
    select_non_overlapping,
)

TABLE = [
    ["Date", "Item", "Amount"],
    ["01", "A", "1.00"],
    ["02", "B", "2.00"],
    ["03", "C", "3.00"],
    ["04", "D", "4.00"],
]
PROSE = "This sentence is long prose text that clearly belongs in a paragraph not a cell"


def test_good_table_scores_high() -> None:
    assert score_grid(TABLE) >= 0.9


def test_single_row_or_column_scores_zero() -> None:
    assert score_grid([["only", "one", "row"]]) == 0.0
    assert score_grid([["a"], ["b"], ["c"]]) == 0.0


def test_prose_grid_scores_low() -> None:
    grid = [[PROSE, PROSE] for _ in range(5)]
    assert score_grid(grid) < 0.5


def test_sparse_grid_scores_lower_than_dense() -> None:
    sparse = [["x", None, None, None], [None, None, None, "y"], [None, "z", None, None]]
    assert score_grid(sparse) < score_grid(TABLE)


def test_cuts_through_words() -> None:
    words = [Word("quarterly", 10, 60, 0, 10), Word("statement", 70, 120, 0, 10)]
    splitting_cells = [(0, 0, 35, 10), (35, 0, 130, 10)]
    clean_cells = [(0, 0, 65, 10), (65, 0, 130, 10)]
    assert cuts_through_words(splitting_cells, words)
    assert not cuts_through_words(clean_cells, words)


def test_overlap_and_selection_keeps_best() -> None:
    a = TableCandidate((), (0, 0, 100, 100), ExtractionMethod.LATTICE, 0.9)
    b = TableCandidate((), (10, 10, 90, 90), ExtractionMethod.TEXT_FALLBACK, 0.7)
    c = TableCandidate((), (0, 200, 100, 300), ExtractionMethod.ALIGNMENT, 0.6)
    assert overlap_ratio(a.bbox, b.bbox) == 1.0
    assert overlap_ratio(a.bbox, c.bbox) == 0.0
    assert select_non_overlapping([b, a, c]) == [a, c]
