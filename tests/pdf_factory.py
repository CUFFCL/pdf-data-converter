"""Builders for synthetic test PDFs (requires the ``reportlab`` dev dependency).

Every document deliberately mixes tables with non-table content (logos,
signatures, photos, charts, prose, watermarks) so tests can prove that only
the tabular text data ends up in exports.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Image as FlowImage,
)
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

LOREM = (
    "This quarterly statement summarises the activity on your account. Please review "
    "all transactions carefully and contact our support team within thirty days if you "
    "notice anything unexpected. Amounts are shown in euro and include VAT where applicable."
)

INVOICE_ROWS = [
    ["Date", "Description", "Qty", "Amount"],
    ["01/09/2026", "Product A", "2", "29.95"],
    ["02/09/2026", "Product B", "1", "14.50"],
    ["13/09/2026", "Consulting hours", "8", "1,240.00"],
    ["15/09/2026", "Shipping", "1", "7.99"],
    ["21/09/2026", "Product C – Größe XL", "3", "89.70"],
    ["28/09/2026", "Support plan", "1", "120.00"],
]

STATEMENT_ROWS = [
    ["Datum", "Omschrijving", "Debet", "Credit", "Saldo"],
    ["01-09-2026", "Beginsaldo", "", "", "1.250,00"],
    ["03-09-2026", "Supermarkt De Linde", "45,20", "", "1.204,80"],
    ["05-09-2026", "Salaris september", "", "2.450,00", "3.654,80"],
    ["08-09-2026", "Huur appartement", "950,00", "", "2.704,80"],
    ["12-09-2026", "Treinkaartje Voorbeeld", "12,40", "", "2.692,40"],
    ["15-09-2026", "Terugbetaling", "", "18,99", "2.711,39"],
    ["20-09-2026", "Energie", "88,00", "", "2.623,39"],
    ["25-09-2026", "Zorgverzekering", "132,50", "", "2.490,89"],
]


def _png(size: tuple[int, int], color: str, label_shapes: bool = True) -> io.BytesIO:
    image = Image.new("RGB", size, color)
    if label_shapes:
        draw = ImageDraw.Draw(image)
        draw.ellipse((5, 5, size[0] // 3, size[1] - 5), fill="white")
        draw.rectangle((size[0] // 2, 10, size[0] - 10, size[1] - 10), outline="black", width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def logo() -> FlowImage:
    return FlowImage(_png((240, 80), "#1f6feb"), width=4 * cm, height=1.3 * cm)


def signature() -> FlowImage:
    return FlowImage(_png((300, 90), "#f5f5f5"), width=5 * cm, height=1.5 * cm)


def bordered(rows: Sequence[Sequence[str]]) -> Table:
    table = Table([list(r) for r in rows])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ]
        )
    )
    return table


def borderless(rows: Sequence[Sequence[str]]) -> Table:
    table = Table([list(r) for r in rows], hAlign="LEFT")
    table.setStyle(TableStyle([("ALIGN", (2, 0), (-1, -1), "RIGHT")]))
    return table


def _build(path: Path, story: list[object]) -> Path:
    SimpleDocTemplate(str(path), pagesize=A4).build(story)
    return path


def invoice_pdf(path: Path) -> Path:
    """One bordered table surrounded by a logo, prose and a signature image."""
    styles = getSampleStyleSheet()
    return _build(
        path,
        [
            logo(),
            Paragraph("Invoice INV-2026-0042", styles["Title"]),
            Paragraph(LOREM, styles["BodyText"]),
            Spacer(1, 12),
            bordered(INVOICE_ROWS),
            Spacer(1, 12),
            Paragraph("Thank you for your business.", styles["BodyText"]),
            signature(),
        ],
    )


def statement_pdf(path: Path) -> Path:
    """A borderless (whitespace aligned) table with European number formats."""
    styles = getSampleStyleSheet()
    return _build(
        path,
        [
            logo(),
            Paragraph("Rekeningoverzicht september 2026", styles["Title"]),
            Paragraph(LOREM, styles["BodyText"]),
            Spacer(1, 12),
            borderless(STATEMENT_ROWS),
            Spacer(1, 18),
            Paragraph(LOREM, styles["BodyText"]),
        ],
    )


def multi_table_pdf(path: Path) -> Path:
    """Page 1: two bordered tables. Page 2: prose only. Page 3: borderless table."""
    styles = getSampleStyleSheet()
    second = [
        ["Code", "Region", "Units"],
        ["A-1", "North", "120"],
        ["B-2", "South", "85"],
        ["C-3", "East", "42"],
    ]
    return _build(
        path,
        [
            Paragraph("Report", styles["Title"]),
            bordered(INVOICE_ROWS),
            Spacer(1, 24),
            Paragraph("Regional overview", styles["Heading2"]),
            bordered(second),
            PageBreak(),
            Paragraph(LOREM, styles["BodyText"]),
            Paragraph(LOREM, styles["BodyText"]),
            PageBreak(),
            borderless(STATEMENT_ROWS),
        ],
    )


def prose_pdf(path: Path) -> Path:
    styles = getSampleStyleSheet()
    story: list[object] = [Paragraph("Terms and conditions", styles["Title"])]
    for _ in range(6):
        story += [Paragraph(LOREM, styles["BodyText"]), Spacer(1, 6)]
    story.append(logo())
    return _build(path, story)


def image_only_pdf(path: Path, pages: int = 2) -> Path:
    """Simulates a scanned document: every page is one big image, no text layer."""
    canvas = Canvas(str(path), pagesize=A4)
    width, height = A4
    for _ in range(pages):
        canvas.drawImage(ImageReader(_png((600, 840), "#eeeeee")), 0, 0, width, height)
        canvas.showPage()
    canvas.save()
    return path


def chart_pdf(path: Path) -> Path:
    """A vector bar chart with gridlines and axis labels, plus a photo."""
    canvas = Canvas(str(path), pagesize=A4)
    canvas.drawString(72, 780, "Revenue per quarter")
    for i in range(6):  # horizontal gridlines
        y = 450 + i * 50
        canvas.line(100, y, 500, y)
        canvas.drawString(70, y - 3, str(i * 100))
    for i, value in enumerate((120, 260, 180, 310)):
        canvas.rect(130 + i * 90, 450, 50, value, fill=1)
        canvas.drawString(140 + i * 90, 435, f"Q{i + 1}")
    canvas.drawImage(ImageReader(_png((300, 200), "#88aa55")), 72, 150, 200, 130)
    canvas.save()
    return path


def watermarked_invoice_pdf(path: Path) -> Path:
    """The invoice with a diagonal 'CONFIDENTIAL' watermark across the table."""
    styles = getSampleStyleSheet()

    def watermark(canvas: Canvas, _doc: object) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 60)
        canvas.setFillColor(colors.Color(0.8, 0.8, 0.8, alpha=0.5))
        canvas.translate(300, 450)
        canvas.rotate(45)
        canvas.drawCentredString(0, 0, "CONFIDENTIAL")
        canvas.restoreState()

    SimpleDocTemplate(str(path), pagesize=A4).build(
        [Paragraph("Invoice", styles["Title"]), bordered(INVOICE_ROWS)],
        onFirstPage=watermark,
    )
    return path


def long_pdf(path: Path, pages: int = 30) -> Path:
    """Many pages, each with one bordered table (for progress/cancel tests)."""
    story: list[object] = []
    for page in range(pages):
        rows = [["Item", "Value"]] + [[f"Row {page}-{i}", str(i * 3)] for i in range(20)]
        story += [bordered(rows), PageBreak()]
    return _build(path, story)


def continued_table_pdf(path: Path) -> Path:
    """One long bordered table that reportlab splits over pages (header repeated)."""
    rows = [["Invoice", "Customer", "Total"]] + [
        [f"INV-{i:04d}", f"Customer {i}", f"{i * 10}.00"] for i in range(1, 90)
    ]
    table = Table(rows, repeatRows=1)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    return _build(path, [table])


# --------------------------------------------------------------------------- multi-page tables
#
# All names, accounts and amounts below are fictional and generated.

ROW_HEIGHT_TABLE_STYLE = TableStyle(
    [
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
)


@dataclass(frozen=True)
class TableSpec:
    """One table drawn on one page by :func:`page_tables_pdf`."""

    rows: Sequence[Sequence[str]]
    """Rows to draw, header included when the page repeats/shows it."""

    col_widths: Sequence[float]
    bordered: bool = True
    heading: str | None = None


def _spec_table(spec: TableSpec) -> Table:
    table = Table([list(r) for r in spec.rows], colWidths=list(spec.col_widths), hAlign="LEFT")
    commands = [("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (-1, 0), (-1, -1), "RIGHT")]
    if spec.bordered:
        commands.append(("GRID", (0, 0), (-1, -1), 0.5, colors.black))
    table.setStyle(TableStyle(commands))
    return table


def page_tables_pdf(path: Path, pages: Sequence[Sequence[TableSpec]]) -> Path:
    """Draw exactly the given tables on each page (one PageBreak between pages).

    Gives tests precise control over what continues across a page break.
    """
    styles = getSampleStyleSheet()
    story: list[object] = []
    for page_number, specs in enumerate(pages):
        if page_number:
            story.append(PageBreak())
        for position, spec in enumerate(specs):
            if position:
                story.append(Spacer(1, 18))
            if spec.heading:
                story.append(Paragraph(spec.heading, styles["Heading2"]))
            story.append(_spec_table(spec))
    return _build(path, story)


TRANSACTION_HEADER = ["Date", "Description", "Amount"]


def transaction_rows(count: int, start: int = 0) -> list[list[str]]:
    """Fictional ledger rows: ISO dates, generic descriptions, point-decimal amounts."""
    rows = []
    for i in range(start, start + count):
        day = date(2026, 1, 1).toordinal() + i
        rows.append(
            [
                date.fromordinal(day).isoformat(),
                f"Item {i + 1:04d}",
                f"{(i * 7) % 900 + 10}.{i % 100:02d}",
            ]
        )
    return rows


ROWS_PER_FULL_PAGE = 36
"""Enough 9 pt rows (plus a header) to reach the bottom margin of an A4 page."""


def _letterhead(canvas: Canvas, doc: object) -> None:
    width, height = A4
    canvas.saveState()
    canvas.drawImage(ImageReader(_png((160, 60), "#0f766e")), 72, height - 62, 80, 30)
    canvas.setFont("Helvetica-Bold", 11)
    canvas.drawString(170, height - 45, "EXAMPLE BANK")
    canvas.setFont("Helvetica", 8)
    canvas.drawString(
        170, height - 56, "Account statement 2026 · Sample Customer · NL00 EXMP 0000 0000 00"
    )
    canvas.drawRightString(width - 72, 40, f"Page {canvas.getPageNumber()}")
    canvas.restoreState()


def bank_statement_pdf(path: Path, transactions: int = 430) -> Path:
    """A realistic 14-page fictional bank statement.

    * running letterhead + logo image on every page (images must be ignored);
    * "Transactions": one borderless table, split by the page breaks with the
      header repeated on every page (pages 1–11);
    * "Yearly Summary": a second, bordered table over two pages (pages 12–13);
    * "Fees": a small unrelated table on the last page.
    """
    styles = getSampleStyleSheet()
    ledger = Table(
        [["Date", "Description", "Debit", "Credit", "Balance"], *_ledger_rows(transactions)],
        colWidths=[70, 200, 70, 70, 80],
        repeatRows=1,
        hAlign="LEFT",
    )
    ledger.setStyle(
        TableStyle(
            [
                *ROW_HEIGHT_TABLE_STYLE.getCommands(),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ]
        )
    )
    weeks = [["Week", "Income", "Expenses", "Net"]] + [
        [f"Week {w:02d}", f"{1000 + w * 13},00", f"{800 + w * 11},50", f"{200 + w * 2},50"]
        for w in range(1, 53)
    ]
    summary = Table(weeks, colWidths=[80, 90, 90, 90], repeatRows=1, hAlign="LEFT")
    summary.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    fees = bordered(
        [
            ["Date", "Fee", "Amount"],
            ["2026-03-31", "Account maintenance Q1", "4,50"],
            ["2026-06-30", "Account maintenance Q2", "4,50"],
            ["2026-09-30", "Account maintenance Q3", "4,50"],
            ["2026-12-31", "Account maintenance Q4", "4,50"],
        ]
    )
    story: list[object] = [
        Paragraph("Transactions", styles["Heading2"]),
        ledger,
        PageBreak(),
        Paragraph("Yearly Summary", styles["Heading2"]),
        summary,
        PageBreak(),
        Paragraph("Fees", styles["Heading2"]),
        fees,
    ]
    SimpleDocTemplate(str(path), pagesize=A4, topMargin=80).build(
        story, onFirstPage=_letterhead, onLaterPages=_letterhead
    )
    return path


def _ledger_rows(count: int) -> list[list[str]]:
    rows = []
    balance = 2500.0
    for i in range(count):
        day = date.fromordinal(date(2026, 1, 1).toordinal() + i * 3 // 4)
        amount = (i * 37) % 250 + 5 + (i % 100) / 100
        debit = i % 3 != 0
        balance += -amount if debit else amount
        rows.append(
            [
                day.strftime("%d-%m-%Y"),
                f"Payment reference {1000 + i}",
                _eu(amount) if debit else "",
                "" if debit else _eu(amount),
                _eu(balance),
            ]
        )
    return rows


def _eu(value: float) -> str:
    """European number format: 1.234,56"""
    text = f"{value:,.2f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")
