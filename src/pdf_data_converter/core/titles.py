"""Conservative inference of a table's name from the heading directly above it.

A name is only returned when the evidence is strong: a short line of text that
sits immediately above the table (within a few body-text line heights), starts
left of the table's right edge, and is visually emphasized (bold or clearly
larger than the table's own text). Anything else yields ``None`` and the table keeps a
neutral ``Table_N`` name — a wrong name is worse than a generic one.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Mapping, Sequence

MAX_TITLE_WORDS = 6
MAX_TITLE_CHARS = 50
GAP_IN_BODY_LINES = 3.0
"""How far above the table (in body font sizes) a heading may sit."""

EMPHASIS_SIZE_RATIO = 1.15
_BOLD_HINTS = ("bold", "black", "heavy", "semibold", "demi")
_CONTINUED = re.compile(r"\s*[\(\[]?\s*(continued|cont\.?|vervolg|suite)\s*[\)\]]?\s*$", re.I)

WordMap = Mapping[str, object]
BBox = tuple[float, float, float, float]


def _num(word: WordMap, key: str) -> float:
    return float(word[key])  # type: ignore[arg-type]


def _center_inside(word: WordMap, bbox: BBox) -> bool:
    x0, top, x1, bottom = bbox
    cx = (_num(word, "x0") + _num(word, "x1")) / 2
    cy = (_num(word, "top") + _num(word, "bottom")) / 2
    return x0 <= cx <= x1 and top <= cy <= bottom


def _is_emphasized(line: Sequence[WordMap], body_size: float) -> bool:
    bold = any(
        hint in str(word.get("fontname", "")).lower() for word in line for hint in _BOLD_HINTS
    )
    size = statistics.median(_num(word, "size") for word in line)
    return bold or size >= body_size * EMPHASIS_SIZE_RATIO


def _looks_like_title(text: str) -> bool:
    words = text.split()
    return (
        0 < len(words) <= MAX_TITLE_WORDS
        and 2 <= len(text) <= MAX_TITLE_CHARS
        and text[0].isalpha()
        and not text.endswith((".", ",", ";"))
        and sum(ch.isalpha() for ch in text) >= len(text.replace(" ", "")) / 2
    )


def infer_title(words: Sequence[WordMap], bbox: BBox) -> str | None:
    """Return the heading directly above ``bbox`` if it clearly names the table.

    ``words`` are pdfplumber word dictionaries extracted with
    ``extra_attrs=["size", "fontname"]``.
    """
    sizes = [_num(w, "size") for w in words if "size" in w and _center_inside(w, bbox)]
    if not sizes:
        return None
    body_size = statistics.median(sizes)
    _, top, x1, _ = bbox
    lowest = top - GAP_IN_BODY_LINES * body_size
    above = [
        w
        for w in words
        if "size" in w and lowest <= _num(w, "bottom") <= top + 0.5 and _num(w, "top") < top
    ]
    if not above:
        return None
    line_bottom = max(_num(w, "bottom") for w in above)
    line = sorted(
        (w for w in above if abs(_num(w, "bottom") - line_bottom) <= 2.0),
        key=lambda w: _num(w, "x0"),
    )
    if _num(line[0], "x0") > x1:
        return None  # starts right of the table: belongs to something else
    # Headings are usually left-aligned at the margin while tables may be
    # centred, so horizontal overlap is not required — only that it starts left
    # of the table's right edge.
    text = " ".join(str(w["text"]) for w in line).strip().rstrip(":").strip()
    if not _looks_like_title(text) or not _is_emphasized(line, body_size):
        return None
    return text


def title_key(text: str) -> str:
    """Comparison key: case-insensitive, whitespace-normalized, no "(continued)"."""
    return " ".join(_CONTINUED.sub("", text).casefold().split())


def same_title(a: str | None, b: str | None) -> bool:
    """Compare two headings, ignoring case and a trailing "(continued)"."""
    if a is None or b is None:
        return a is b
    return title_key(a) == title_key(b)


def short_lines(words: Sequence[WordMap]) -> frozenset[str]:
    """Keys of every short text line on a page (to recognise running headers)."""
    lines: dict[int, list[WordMap]] = {}
    for word in words:
        lines.setdefault(round(_num(word, "bottom")), []).append(word)
    keys = set()
    for line in lines.values():
        ordered = sorted(line, key=lambda w: _num(w, "x0"))
        text = " ".join(str(w["text"]) for w in ordered).strip().rstrip(":")
        if 0 < len(text.split()) <= MAX_TITLE_WORDS:
            keys.add(title_key(text))
    return frozenset(keys)
