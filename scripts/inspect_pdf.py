"""Explain what the extraction pipeline sees in a PDF (debugging / learning tool).

Runs the *real* per-page pipeline in the current process (no worker process,
so PyCharm breakpoints in ``core/`` are hit directly) and prints, per page:

* image and character counts (images are only counted, never read),
* every candidate each strategy proposed — including REJECTED ones — with its
  score versus the strategy's threshold,
* the normalized tables that survive, and
* how the Excel exporter would type each column (text / number / date), and
* every multi-page join decision with its evidence score.

Usage:
    python scripts/inspect_pdf.py examples/bank-statement-borderless.pdf
    python scripts/inspect_pdf.py some.pdf --page 3 --rows 5
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pdf_data_converter.core import extractor  # noqa: E402
from pdf_data_converter.core.analyzer import PdfAnalyzer, open_pdf  # noqa: E402
from pdf_data_converter.core.cell_types import ColumnKind, profile_column  # noqa: E402
from pdf_data_converter.core.table_detector import (  # noqa: E402
    AlignmentStrategy,
    LatticeStrategy,
    TableCandidate,
    TableStrategy,
    TextFallbackStrategy,
)
from pdf_data_converter.utils.validation import validate_pdf_path  # noqa: E402


def describe(label: str, strategy: TableStrategy, candidates: list[TableCandidate]) -> None:
    if not candidates:
        print(f"    {label:<10} no candidates")
        return
    for candidate in candidates:
        verdict = "ACCEPT" if candidate.score >= strategy.threshold else "reject"
        rows = len(candidate.rows)
        cols = max((len(r) for r in candidate.rows), default=0)
        x0, top, x1, bottom = (round(v) for v in candidate.bbox)
        print(
            f"    {label:<10} {verdict}  score {candidate.score:.3f} vs threshold "
            f"{strategy.threshold:.2f}  raw grid {rows}x{cols}  bbox ({x0},{top})-({x1},{bottom})"
        )


def column_types(header: tuple[str, ...], rows: tuple[tuple[str, ...], ...]) -> str:
    parts = []
    for index, name in enumerate(header):
        profile = profile_column(row[index] for row in rows)
        if profile.kind is ColumnKind.NUMBER:
            confirmed = "confirmed" if profile.style_confirmed else "unconfirmed"
            kind = f"number ({profile.number_style}, {confirmed})"
        elif profile.kind is ColumnKind.DATE:
            kind = f"date ({profile.date_order})"
        else:
            kind = "text"
        parts.append(f"{name} → {kind}")
    return "; ".join(parts)


def inspect_page(page: Any, number: int, preview_rows: int) -> None:
    print(f"\nPage {number}: {len(page.images)} image(s) ignored, {len(page.chars)} characters")
    # Mirror TableExtractor.find_candidates, but keep rejected candidates visible.
    clean = extractor._without_watermarks(page)
    lattice_strategy = LatticeStrategy()
    lattice = lattice_strategy.find(clean)
    describe("lattice", lattice_strategy, lattice)
    claimed = [c.bbox for c in lattice if c.score >= lattice_strategy.threshold]
    remaining = extractor._remaining_text(clean, claimed)
    alignment_strategy = AlignmentStrategy()
    aligned = alignment_strategy.find(remaining)
    describe("alignment", alignment_strategy, aligned)
    accepted = claimed or [c for c in aligned if c.score >= alignment_strategy.threshold]
    words = len(remaining.extract_words())
    if accepted:
        print("    fallback   skipped (other strategies already found tables)")
    elif words < extractor.MIN_WORDS_FOR_FALLBACK:
        print(f"    fallback   skipped (only {words} words left)")
    else:
        fallback_strategy = TextFallbackStrategy()
        describe("fallback", fallback_strategy, fallback_strategy.find(remaining))

    for index, page_table in enumerate(extractor.TableExtractor().extract_page(page), start=1):
        table = page_table.table
        header_note = "detected" if table.has_detected_header else "generated"
        print(
            f"  → Table {index}: {len(table.header)} columns x {len(table.rows)} rows, "
            f"method={page_table.method.value}, confidence={page_table.confidence:.2f}, "
            f"header {header_note}"
        )
        print(f"     Excel typing: {column_types(table.header, table.rows)}")
        print(f"     | {' | '.join(table.header)} |")
        for row in table.rows[:preview_rows]:
            print(f"     | {' | '.join(row)} |")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--page", type=int, help="only inspect this 1-based page")
    parser.add_argument("--rows", type=int, default=3, help="preview rows per table")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # table text may contain any Unicode

    path = validate_pdf_path(args.pdf)
    with open_pdf(path) as pdf:
        print(f"{path.name}: {len(pdf.pages)} page(s)")
        for number, page in enumerate(pdf.pages, start=1):
            if args.page is None or args.page == number:
                inspect_page(page, number, args.rows)
                page.close()
    if args.page is None:
        explain_continuations(path)


def explain_continuations(path: Path) -> None:
    """Show every multi-page join decision and the resulting logical tables."""
    print()
    print("Continuation decisions (pieces on consecutive pages):")
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("    %(message)s"))
    join_logger = logging.getLogger("pdf_data_converter.core.continuation")
    join_logger.addHandler(handler)
    join_logger.setLevel(logging.DEBUG)
    try:
        result = PdfAnalyzer().analyze(path)
    finally:
        join_logger.removeHandler(handler)
    print()
    print("Logical tables:")
    for table in result.tables:
        joined = f", joined from {table.part_count} page parts" if table.is_joined else ""
        print(f"  {table.title}: {table.row_count} rows x {table.column_count} columns{joined}")


if __name__ == "__main__":
    main()
