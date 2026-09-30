from datetime import date

import pytest

from pdf_data_converter.core.cell_types import (
    ColumnKind,
    DateOrder,
    NumberStyle,
    convert_cell,
    looks_like_value,
    profile_column,
)


def convert_column(values: list[str], order: DateOrder = DateOrder.KEEP_TEXT) -> list[object]:
    profile = profile_column(values, order)
    return [convert_cell(v, profile).value for v in values]


class TestNumbers:
    def test_point_decimal_column(self) -> None:
        assert convert_column(["1,234.56", "29.95", "7"]) == [1234.56, 29.95, 7]

    def test_comma_decimal_column(self) -> None:
        assert convert_column(["1.234,56", "45,20", "3"]) == [1234.56, 45.2, 3]

    def test_ambiguous_thousands_resolved_by_column_evidence(self) -> None:
        assert convert_column(["1,234", "12,50"]) == [1.234, 12.5]
        assert convert_column(["1,234", "12.50"]) == [1234, 12.5]

    def test_ambiguous_without_evidence_stays_text(self) -> None:
        values = ["1,234", "5,678", "9,999"]
        assert convert_column(values) == values

    def test_mixed_conventions_stay_text(self) -> None:
        values = ["1.234,56", "1,234.56"]
        assert profile_column(values).kind is ColumnKind.TEXT

    def test_leading_zero_codes_stay_text(self) -> None:
        values = ["00123", "00456", "00789"]
        assert convert_column(values) == values

    def test_long_digit_strings_stay_text(self) -> None:
        values = ["1234567890123456", "1234567890123457"]
        assert convert_column(values) == values

    @pytest.mark.parametrize(
        ("text", "expected", "fmt"),
        [
            ("(1,234.50)", -1234.5, "#,##0.00"),
            ("-12.50", -12.5, "0.00"),
            ("99.90-", -99.9, "0.00"),
            ("€ 29.95", 29.95, '"€" 0.00'),
            ("29.95 EUR", 29.95, '0.00 "EUR"'),
            ("12.5%", 0.125, "0.0%"),
            ("42", 42, None),
        ],
    )
    def test_affixes(self, text: str, expected: float, fmt: str | None) -> None:
        profile = profile_column([text])
        typed = convert_cell(text, profile)
        assert typed.value == pytest.approx(expected)
        assert typed.number_format == fmt

    def test_phone_numbers_are_not_numbers(self) -> None:
        values = ["+44 7700 900123", "+44 20 7946 0958"]
        assert convert_column(values) == values

    def test_column_threshold(self) -> None:
        values = ["1", "2", "n/a", "x", "y"]
        assert profile_column(values).kind is ColumnKind.TEXT
        mostly = ["1", "2", "3", "4", "n/a"]
        assert convert_column(mostly) == [1, 2, 3, 4, "n/a"]

    def test_style_confirmation_recorded(self) -> None:
        profile = profile_column(["1.234,56"])
        assert profile.number_style is NumberStyle.COMMA_DECIMAL
        assert profile.style_confirmed


class TestDates:
    def test_iso_dates(self) -> None:
        assert convert_column(["2026-09-01", "2026-12-31"]) == [
            date(2026, 9, 1),
            date(2026, 12, 31),
        ]

    def test_day_first_evidence(self) -> None:
        assert convert_column(["01/09/2026", "13/09/2026"]) == [date(2026, 9, 1), date(2026, 9, 13)]

    def test_month_first_evidence(self) -> None:
        assert convert_column(["09/01/2026", "09/13/2026"]) == [date(2026, 9, 1), date(2026, 9, 13)]

    def test_ambiguous_dates_stay_text_by_default(self) -> None:
        values = ["01/09/2026", "02/09/2026"]
        assert convert_column(values) == values

    def test_ambiguous_dates_follow_preference(self) -> None:
        assert convert_column(["01/09/2026"], DateOrder.DAY_FIRST) == [date(2026, 9, 1)]
        assert convert_column(["01/09/2026"], DateOrder.MONTH_FIRST) == [date(2026, 1, 9)]

    def test_contradictory_evidence_keeps_ambiguous_values_as_text(self) -> None:
        values = ["13/01/2026", "01/13/2026", "02/03/2026", "2026-01-05", "2026-01-06"]
        converted = convert_column(values)
        assert "02/03/2026" in converted
        assert "13/01/2026" not in converted  # unambiguous values still convert

    def test_dotted_dates_are_day_first(self) -> None:
        assert convert_column(["01.09.2026", "02.09.2026"]) == [date(2026, 9, 1), date(2026, 9, 2)]

    def test_month_names_english_and_dutch(self) -> None:
        values = ["1 Sep 2026", "Sep 2, 2026", "3 mei 2026", "4 okt 2026"]
        assert convert_column(values) == [
            date(2026, 9, 1),
            date(2026, 9, 2),
            date(2026, 5, 3),
            date(2026, 10, 4),
        ]

    def test_invalid_dates_are_text(self) -> None:
        values = ["31/02/2026", "32/01/2026"]
        assert convert_column(values) == values


@pytest.mark.parametrize(
    ("text", "expected"),
    [("12.5", True), ("1.234,56", True), ("2026-01-01", True), ("Amount", False), ("", False)],
)
def test_looks_like_value(text: str, expected: bool) -> None:
    assert looks_like_value(text) is expected


def test_non_breaking_space_grouping_and_unicode_minus() -> None:
    # Guards the \u escapes in cell_types: NBSP / narrow NBSP thousands separators
    # (common in French/European PDFs) and the Unicode minus sign.
    assert convert_column(["1 234,56", "7,50"]) == [1234.56, 7.5]
    assert convert_column(["1 234.50", "2.25"]) == [1234.5, 2.25]
    assert convert_column(["−12.50", "3.00"]) == [-12.5, 3.0]
