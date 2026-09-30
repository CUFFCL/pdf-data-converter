from pdf_data_converter.core.normalizer import (
    clean_cell,
    looks_like_header,
    make_unique_headers,
    normalize_table,
)


def test_clean_cell_handles_none_whitespace_and_line_breaks() -> None:
    assert clean_cell(None) == ""
    assert clean_cell("  Unit\nPrice \t ") == "Unit Price"
    assert clean_cell("a\x00b\x07c") == "abc"
    assert clean_cell("Größe – 東京") == "Größe – 東京"


def test_empty_rows_and_columns_are_removed() -> None:
    table = normalize_table(
        [
            ["Name", None, "Qty"],
            [None, None, None],
            ["Apple", "", "3"],
            ["", "  ", ""],
            ["Pear", None, "5"],
        ]
    )
    assert table is not None
    assert table.header == ("Name", "Qty")
    assert table.rows == (("Apple", "3"), ("Pear", "5"))


def test_uneven_rows_are_padded() -> None:
    table = normalize_table([["A", "B", "C"], ["1"], ["2", "3", "4", "5"]])
    assert table is not None
    assert len(table.header) == 4
    assert all(len(row) == 4 for row in table.rows)
    assert table.header[3] == "Column 4"


def test_duplicate_and_blank_headers_are_made_unique() -> None:
    assert make_unique_headers(["Amount", "amount", "", "Amount"]) == (
        "Amount",
        "amount (2)",
        "Column 3",
        "Amount (3)",
    )


def test_generated_names_do_not_collide_with_real_ones() -> None:
    assert make_unique_headers(["Column 2", ""]) == ("Column 2", "Column 2 (2)")


def test_repeated_header_rows_are_dropped() -> None:
    table = normalize_table(
        [["Date", "Amount"], ["2026-01-01", "5"], ["date", "AMOUNT"], ["2026-01-02", "6"]]
    )
    assert table is not None
    assert table.rows == (("2026-01-01", "5"), ("2026-01-02", "6"))


def test_numeric_first_row_is_not_a_header() -> None:
    rows = [["1", "2.50"], ["2", "3.75"], ["3", "1.00"]]
    table = normalize_table(rows)
    assert table is not None
    assert not table.has_detected_header
    assert table.header == ("Column 1", "Column 2")
    assert len(table.rows) == 3


def test_year_headers_still_detected_over_numeric_body() -> None:
    rows = [
        ["Metric", "2024", "2025"],
        ["Revenue", "1,200.00", "1,350.50"],
        ["Cost", "800.00", "900.10"],
    ]
    assert looks_like_header(rows)


def test_all_empty_table_returns_none() -> None:
    assert normalize_table([[None, ""], ["", None]]) is None
    assert normalize_table([]) is None


def test_meaning_is_preserved() -> None:
    table = normalize_table([["Code", "Note"], ["007", "  keep  this  "], ["-", "N/A"]])
    assert table is not None
    assert table.rows == (("007", "keep this"), ("-", "N/A"))
