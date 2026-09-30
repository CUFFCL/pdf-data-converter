"""Geometry-level tests for borderless table detection (no PDFs needed)."""

from collections.abc import Sequence

from pdf_data_converter.core.alignment import (
    AlignmentSettings,
    Word,
    detect_aligned_tables,
    group_lines,
)

CHAR_WIDTH = 5.0
LINE_HEIGHT = 14.0


def line_words(y: float, cells: Sequence[tuple[float, str]]) -> list[Word]:
    """Build words for one line from ``(x, text)`` cells; spaces split words."""
    words: list[Word] = []
    for x, text in cells:
        cursor = x
        for token in text.split():
            width = len(token) * CHAR_WIDTH
            words.append(Word(token, cursor, cursor + width, y, y + 10))
            cursor += width + CHAR_WIDTH * 0.55
    return words


def table_words(
    rows: Sequence[Sequence[str]], columns: Sequence[float], y0: float = 100
) -> list[Word]:
    words: list[Word] = []
    for i, row in enumerate(rows):
        words += line_words(y0 + i * LINE_HEIGHT, list(zip(columns, row, strict=True)))
    return words


ROWS = [
    ["Date", "Description", "Amount"],
    ["2026-09-01", "Coffee beans", "12.50"],
    ["2026-09-02", "Train ticket", "4.20"],
    ["2026-09-03", "Books", "30.00"],
]
COLUMNS = (50.0, 150.0, 300.0)


def test_group_lines_orders_words() -> None:
    words = line_words(100, [(200, "right")]) + line_words(101, [(50, "left")])
    lines = group_lines(words)
    assert len(lines) == 1
    assert [w.text for w in lines[0]] == ["left", "right"]


def test_detects_simple_aligned_table() -> None:
    tables = detect_aligned_tables(table_words(ROWS, COLUMNS))
    assert len(tables) == 1
    assert tables[0].rows == ROWS


def test_prose_is_not_a_table() -> None:
    sentence = "This paragraph of ordinary prose contains words separated by normal spaces only"
    words: list[Word] = []
    for i in range(8):
        words += line_words(100 + i * LINE_HEIGHT, [(50, sentence)])
    assert detect_aligned_tables(words) == []


def test_too_few_tabular_lines_is_rejected() -> None:
    assert detect_aligned_tables(table_words(ROWS[:2], COLUMNS)) == []


def test_wrapped_description_is_merged_into_previous_row() -> None:
    words = table_words(ROWS[:2], COLUMNS)
    words += line_words(100 + 2 * LINE_HEIGHT, [(150, "and filters")])
    words += table_words(ROWS[2:], COLUMNS, y0=100 + 3 * LINE_HEIGHT)
    tables = detect_aligned_tables(words)
    assert len(tables) == 1
    assert tables[0].rows[1] == ["2026-09-01", "Coffee beans and filters", "12.50"]
    assert len(tables[0].rows) == 4


def test_sparse_column_is_kept_separate() -> None:
    rows = [
        ["Date", "Description", "Amount"],
        ["2026-09-01", "Coffee", "12.50"],
        ["2026-09-02", "Train", "4.20"],
        ["2026-09-03", "Books", "30.00"],
    ]
    words = table_words(rows, COLUMNS)
    words += line_words(
        100 + 4 * LINE_HEIGHT, [(50, "2026-09-04"), (150, "Refund"), (300, "5.00"), (400, "note")]
    )
    tables = detect_aligned_tables(words)
    assert len(tables) == 1
    assert tables[0].rows[-1] == ["2026-09-04", "Refund", "5.00", "note"]
    assert tables[0].rows[1][-1] == ""


def test_distant_blocks_become_separate_tables() -> None:
    words = table_words(ROWS, COLUMNS, y0=100) + table_words(ROWS, COLUMNS, y0=400)
    assert len(detect_aligned_tables(words)) == 2


def test_min_gap_setting_controls_column_split() -> None:
    settings = AlignmentSettings(min_gap=500)
    assert detect_aligned_tables(table_words(ROWS, COLUMNS), settings) == []
