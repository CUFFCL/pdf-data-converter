"""Launch the real GUI with sample PDFs and save a screenshot (for docs/QA).

Uses an isolated temporary app profile, so your own settings are untouched.

Usage:
    python scripts/capture_screenshot.py [output.png] [--theme Dark|Light] [--csv]
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", nargs="?", default=str(ROOT / "assets" / "screenshot.png"))
    parser.add_argument("--theme", default="Dark", choices=["Dark", "Light"])
    parser.add_argument("--csv", action="store_true", help="show the CSV format selected")
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="pdc-shot-"))
    os.environ["PDF_DATA_CONVERTER_HOME"] = str(workdir / "home")

    from PIL import ImageGrab
    from tests import pdf_factory

    from pdf_data_converter.exporters.base import ExportFormat
    from pdf_data_converter.gui.main_window import MainWindow
    from pdf_data_converter.services.settings import AppSettings, SettingsStore, ThemeMode

    pdfs = [
        pdf_factory.statement_pdf(workdir / "statement-september.pdf"),
        pdf_factory.bank_statement_pdf(workdir / "example-bank-2026.pdf"),
        pdf_factory.invoice_pdf(workdir / "invoice-2026-0042.pdf"),
    ]
    # A neutral, non-existent folder: the "Will be saved as" line must never show
    # a real user directory (screenshots are published).
    neutral_output = Path(Path.home().anchor or "/") / "Exports"
    settings = AppSettings(
        output_dir=str(neutral_output),
        theme=ThemeMode(args.theme),
        export_format=ExportFormat.CSV if args.csv else ExportFormat.XLSX,
    )
    window = MainWindow(SettingsStore(workdir / "home" / "settings.json"), settings)
    window.controller.add_files(pdfs)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        window.update()
        if not window.controller.runner.busy and not window.controller.queue.pending():
            break
        time.sleep(0.02)
    window.controller.select(window.controller.queue.entries[1].entry_id)
    for _ in range(40):
        window.update()
        time.sleep(0.02)
    window.lift()
    window.attributes("-topmost", True)
    window.update()
    time.sleep(0.5)
    x, y = window.winfo_rootx(), window.winfo_rooty()
    image = ImageGrab.grab(bbox=(x, y, x + window.winfo_width(), y + window.winfo_height()))
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    image.save(args.output)
    print(f"Saved {args.output} ({image.width}x{image.height})")
    window.destroy()


if __name__ == "__main__":
    main()
