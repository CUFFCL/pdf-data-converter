"""Conservative detection of numbers and dates inside extracted text cells.

Extracted PDF text is always a string. For Excel output we convert cells to real
numbers/dates, but *only* when that is safe. Decisions are made per column, so
that evidence from one cell (``"1.234,56"`` proves comma decimals) can resolve
ambiguity in another (``"1,234"``). When a column stays ambiguous, its values
remain text: preserving meaning beats being clever.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum

MAX_SIGNIFICANT_DIGITS = 15
"""Excel stores IEEE doubles; longer digit strings (IBANs, IDs) stay text."""

COLUMN_TYPE_THRESHOLD = 0.8
"""Share of non-empty cells that must convert before a column is typed."""

DATE_NUMBER_FORMAT = "yyyy-mm-dd"


class NumberStyle(StrEnum):
    POINT_DECIMAL = "point"  # 1,234.56
    COMMA_DECIMAL = "comma"  # 1.234,56


class DateOrder(StrEnum):
    """How to read numeric dates like ``03/04/2026`` when nothing disambiguates them."""

    KEEP_TEXT = "keep_text"
    DAY_FIRST = "day_first"
    MONTH_FIRST = "month_first"


class ColumnKind(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"


@dataclass(frozen=True, slots=True)
class ColumnProfile:
    kind: ColumnKind
    number_style: NumberStyle | None = None
    style_confirmed: bool = False
    date_order: DateOrder = DateOrder.KEEP_TEXT


TEXT_PROFILE = ColumnProfile(ColumnKind.TEXT)

CellValue = str | int | float | date


@dataclass(frozen=True, slots=True)
class TypedValue:
    value: CellValue
    number_format: str | None = None


# --------------------------------------------------------------------------- numbers

_CURRENCIES = ("EUR", "USD", "GBP", "CHF", "€", "$", "£", "¥")
_MINUS_SIGNS = ("-", "\u2212")  # ASCII hyphen, Unicode minus sign
_GROUP_CHARS = " \u00a0\u202f'"  # space, no-break space, narrow no-break space, apostrophe
_ALLOWED_NUMBER_CHARS = frozenset("0123456789.," + _GROUP_CHARS)

_POINT_PATTERNS = (
    re.compile(r"^\d+(?:\.\d+)?$"),
    re.compile(r"^\d{1,3}(?P<g>[, \u00a0\u202f'])\d{3}(?:(?P=g)\d{3})*(?:\.\d+)?$"),
)
_COMMA_PATTERNS = (
    re.compile(r"^\d+(?:,\d+)?$"),
    re.compile(r"^\d{1,3}(?P<g>[. \u00a0\u202f'])\d{3}(?:(?P=g)\d{3})*(?:,\d+)?$"),
)


@dataclass(frozen=True, slots=True)
class _NumberText:
    digits: str
    negative: bool = False
    percent: bool = False
    currency: str | None = None
    currency_prefix: bool = True


@dataclass(frozen=True, slots=True)
class _ParsedNumber:
    value: Decimal
    decimals: int
    grouped: bool


def _strip_currency(text: str) -> tuple[str, str | None, bool]:
    for code in _CURRENCIES:
        if text.startswith(code):
            return text[len(code) :].strip(), code, True
        if text.endswith(code):
            return text[: -len(code)].strip(), code, False
    return text, None, True


def _split_number_text(text: str) -> _NumberText | None:
    """Separate sign, currency and percent affixes from the digit core."""
    s = text.strip()
    negative = False
    if len(s) > 2 and s[0] == "(" and s[-1] == ")":
        negative, s = True, s[1:-1].strip()
    if s.endswith(_MINUS_SIGNS) and len(s) > 1:  # accounting style "123.45-"
        negative, s = True, s[:-1].strip()
    percent = s.endswith("%")
    if percent:
        s = s[:-1].strip()
    s, currency, prefix = _strip_currency(s)
    if s[:1] in ("+", *_MINUS_SIGNS):
        negative = negative or s[0] != "+"
        s = s[1:].strip()
    if currency is None:
        s, currency, prefix = _strip_currency(s)
    if percent and currency:
        return None
    if not s or not s[0].isdigit() or not s[-1].isdigit():
        return None
    if not set(s) <= _ALLOWED_NUMBER_CHARS:
        return None
    return _NumberText(s, negative, percent, currency, prefix)


def _parse_digits(digits: str, style: NumberStyle) -> _ParsedNumber | None:
    patterns = _POINT_PATTERNS if style is NumberStyle.POINT_DECIMAL else _COMMA_PATTERNS
    if not any(p.match(digits) for p in patterns):
        return None
    decimal_sep = "." if style is NumberStyle.POINT_DECIMAL else ","
    integer_part, _, fraction = digits.partition(decimal_sep)
    integer_digits = "".join(ch for ch in integer_part if ch.isdigit())
    if len(integer_digits) > 1 and integer_digits.startswith("0"):
        return None  # leading zeros: codes/IDs, not quantities
    if len(integer_digits) + len(fraction) > MAX_SIGNIFICANT_DIGITS:
        return None
    try:
        value = Decimal(f"{integer_digits}.{fraction}" if fraction else integer_digits)
    except InvalidOperation:
        return None
    return _ParsedNumber(value, len(fraction), integer_digits != integer_part)


def _valid_styles(digits: str) -> dict[NumberStyle, _ParsedNumber]:
    styles: dict[NumberStyle, _ParsedNumber] = {}
    for style in NumberStyle:
        parsed = _parse_digits(digits, style)
        if parsed is not None:
            styles[style] = parsed
    return styles


def _style_evidence(digits: str) -> tuple[bool, NumberStyle | None, bool]:
    """Return ``(is_number, evidence, ambiguous)`` for a digit core."""
    styles = _valid_styles(digits)
    if not styles:
        return False, None, False
    if len(styles) == 1:
        return True, next(iter(styles)), False
    point, comma = styles[NumberStyle.POINT_DECIMAL], styles[NumberStyle.COMMA_DECIMAL]
    return True, None, point.value != comma.value


def _number_format(parsed: _ParsedNumber, text: _NumberText) -> str | None:
    base = "#,##0" if parsed.grouped else "0"
    if parsed.decimals:
        base += "." + "0" * parsed.decimals
    if text.percent:
        return base + "%"
    if text.currency:
        symbol = f'"{text.currency}"'
        return f"{symbol} {base}" if text.currency_prefix else f"{base} {symbol}"
    if not parsed.grouped and not parsed.decimals:
        return None  # plain integer: Excel's General format is right
    return base


def _to_number(parsed: _ParsedNumber, text: _NumberText) -> int | float:
    value = -parsed.value if text.negative else parsed.value
    if text.percent:
        return float(value / 100)
    if parsed.decimals == 0:
        return int(value)
    return float(value)


# --------------------------------------------------------------------------- dates

_MONTHS = {
    "jan": 1,
    "january": 1,
    "januari": 1,
    "feb": 2,
    "february": 2,
    "februari": 2,
    "mar": 3,
    "march": 3,
    "maart": 3,
    "mrt": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "mei": 5,
    "jun": 6,
    "june": 6,
    "juni": 6,
    "jul": 7,
    "july": 7,
    "juli": 7,
    "aug": 8,
    "august": 8,
    "augustus": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "okt": 10,
    "oktober": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_NUMERIC_DATE = re.compile(r"^(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})$")
_DAY_MONTH_NAME = re.compile(r"^(\d{1,2})[\s.\-]+([A-Za-z]{3,9})\.?[\s.\-,]+(\d{4})$")
_MONTH_NAME_DAY = re.compile(r"^([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})$")


@dataclass(frozen=True, slots=True)
class _DateText:
    fixed: date | None = None
    """Set when the text has exactly one valid reading."""

    first: int = 0
    second: int = 0
    year: int = 0
    """For ambiguous ``a/b/yyyy`` values."""


def _make_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _classify_date(text: str) -> _DateText | None:
    s = text.strip()
    if match := _ISO_DATE.match(s):
        fixed = _make_date(int(match[1]), int(match[2]), int(match[3]))
        return _DateText(fixed=fixed) if fixed else None
    if match := _DAY_MONTH_NAME.match(s):
        month = _MONTHS.get(match[2].lower())
        fixed = _make_date(int(match[3]), month, int(match[1])) if month else None
        return _DateText(fixed=fixed) if fixed else None
    if match := _MONTH_NAME_DAY.match(s):
        month = _MONTHS.get(match[1].lower())
        fixed = _make_date(int(match[3]), month, int(match[2])) if month else None
        return _DateText(fixed=fixed) if fixed else None
    if match := _NUMERIC_DATE.match(s):
        first, separator, second, year = int(match[1]), match[2], int(match[3]), int(match[4])
        if separator == ".":  # dotted dates are day-first by convention (DE/NL/…)
            fixed = _make_date(year, second, first)
            return _DateText(fixed=fixed) if fixed else None
        if first > 12 and second > 12:
            return None
        if first > 12 or second > 12:
            day, month = (first, second) if first > 12 else (second, first)
            fixed = _make_date(year, month, day)
            return _DateText(fixed=fixed) if fixed else None
        if _make_date(year, second, first) is None and _make_date(year, first, second) is None:
            return None
        return _DateText(first=first, second=second, year=year)
    return None


def _date_order_evidence(text: str) -> DateOrder | None:
    match = _NUMERIC_DATE.match(text.strip())
    if not match or match[2] == ".":
        return None
    first, second = int(match[1]), int(match[3])
    if first > 12 >= second:
        return DateOrder.DAY_FIRST
    if second > 12 >= first:
        return DateOrder.MONTH_FIRST
    return None


def _resolve_date(parsed: _DateText, order: DateOrder) -> date | None:
    if parsed.fixed is not None:
        return parsed.fixed
    if order is DateOrder.DAY_FIRST:
        return _make_date(parsed.year, parsed.second, parsed.first)
    if order is DateOrder.MONTH_FIRST:
        return _make_date(parsed.year, parsed.first, parsed.second)
    return None


# --------------------------------------------------------------------------- public API


def looks_like_value(text: str) -> bool:
    """True if ``text`` reads as a number or a date under any convention."""
    if not text:
        return False
    if _classify_date(text) is not None:
        return True
    parts = _split_number_text(text)
    return parts is not None and bool(_valid_styles(parts.digits))


def _profile_numbers(values: list[str]) -> ColumnProfile | None:
    evidence: set[NumberStyle] = set()
    classified: list[tuple[bool, bool]] = []  # (is_number, ambiguous)
    for value in values:
        parts = _split_number_text(value)
        if parts is None:
            classified.append((False, False))
            continue
        is_number, style, ambiguous = _style_evidence(parts.digits)
        classified.append((is_number, ambiguous))
        if style is not None:
            evidence.add(style)
    if len(evidence) > 1:
        return None  # mixed conventions in one column: leave it alone
    confirmed = bool(evidence)
    style = evidence.pop() if evidence else NumberStyle.POINT_DECIMAL
    convertible = sum(
        1 for is_number, ambiguous in classified if is_number and (confirmed or not ambiguous)
    )
    if convertible / len(values) < COLUMN_TYPE_THRESHOLD:
        return None
    return ColumnProfile(ColumnKind.NUMBER, number_style=style, style_confirmed=confirmed)


def _profile_dates(values: list[str], preferred: DateOrder) -> ColumnProfile | None:
    parsed = [_classify_date(value) for value in values]
    if sum(1 for p in parsed if p is not None) / len(values) < COLUMN_TYPE_THRESHOLD:
        return None
    evidence = {e for value in values if (e := _date_order_evidence(value)) is not None}
    if len(evidence) > 1:
        order = DateOrder.KEEP_TEXT  # contradictory: only unambiguous dates convert
    elif evidence:
        order = evidence.pop()
    else:
        order = preferred
    convertible = sum(1 for p in parsed if p is not None and _resolve_date(p, order))
    if convertible / len(values) < COLUMN_TYPE_THRESHOLD:
        return None
    return ColumnProfile(ColumnKind.DATE, date_order=order)


def profile_column(
    values: Iterable[str], date_order: DateOrder = DateOrder.KEEP_TEXT
) -> ColumnProfile:
    """Decide whether a column is text, numeric or date-valued."""
    non_empty = [value for value in values if value]
    if not non_empty:
        return TEXT_PROFILE
    return _profile_dates(non_empty, date_order) or _profile_numbers(non_empty) or TEXT_PROFILE


def convert_cell(text: str, profile: ColumnProfile) -> TypedValue:
    """Convert one cell according to its column profile; fall back to the text."""
    if not text or profile.kind is ColumnKind.TEXT:
        return TypedValue(text)
    if profile.kind is ColumnKind.DATE:
        parsed_date = _classify_date(text)
        resolved = _resolve_date(parsed_date, profile.date_order) if parsed_date else None
        return TypedValue(resolved, DATE_NUMBER_FORMAT) if resolved else TypedValue(text)
    parts = _split_number_text(text)
    if parts is None or profile.number_style is None:
        return TypedValue(text)
    is_number, _, ambiguous = _style_evidence(parts.digits)
    if not is_number or (ambiguous and not profile.style_confirmed):
        return TypedValue(text)
    parsed = _parse_digits(parts.digits, profile.number_style)
    if parsed is None:
        return TypedValue(text)
    return TypedValue(_to_number(parsed, parts), _number_format(parsed, parts))
