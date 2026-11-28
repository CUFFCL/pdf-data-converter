# PDF Data Converter

**Turn PDF tables into clean Excel or CSV data — fully offline.**

![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
[![CI](https://github.com/CUFFCL/pdf-data-converter/actions/workflows/ci.yml/badge.svg)](https://github.com/CUFFCL/pdf-data-converter/actions/workflows/ci.yml)

PDF Data Converter is a desktop application that finds the tables inside PDF
documents (invoices, bank statements, reports, price lists…), lets you preview
and choose them, and exports them as a formatted Excel workbook or as CSV
files.

> 🔒 **Your documents never leave your computer.** No uploads, no cloud
> services, no analytics, no telemetry.

![Screenshot](assets/screenshot.png)

---

## Features

- **Drag & drop or browse** one or many PDFs (batch queue with per-file status).
- **Automatic analysis** in a background process — the window never freezes,
  with a progress bar (`Page 4 of 12`) and a **Cancel** button.
- **Multi-page tables become one table.** A table that continues over many
  pages (with or without a repeated header) is joined into one sheet / one CSV,
  but only with strong evidence — same layout and columns, no new heading,
  consistent values. Unrelated tables stay separate; **Split** and **Join ↑**
  correct any decision. Tables with a clear heading are named after it
  (`Transactions`, `Yearly_Summary`).
- **Three detection strategies**, scored before anything is shown to you:
  1. *Ruled lines* – tables with drawn borders/cell lines;
  2. *Column alignment* – borderless tables laid out in whitespace columns;
  3. *Text fallback* – used only when nothing else matched and only if the
     result is convincing (column boundaries must never cut through words).
- **Analysis summary** – pages, tables, rows, images ignored and a
  per-page breakdown; PDF metadata and timing in a Details tab.
- **Spreadsheet-style preview** of every table (first 50 rows, searchable),
  with a confidence indicator; include/exclude tables before exporting.
- **Excel (.xlsx, recommended)** – one sheet per table (`Table_1`, `Table_2`, …),
  bold frozen header, auto-filter, sensible column widths, real numbers and
  dates where they are *safely* detectable, and an optional `Summary` sheet.
- **CSV** – one file for one table, a folder (`name_export/table_001_page_001.csv`, …)
  for several. UTF-8 with BOM by default (opens cleanly in Excel);
  comma, **semicolon** or tab delimiter.
- **Images are never exported.** Logos, signatures, photos, stamps, QR codes,
  charts and backgrounds are ignored; nothing is OCR'd.
- **Safe output handling** – files are written to a hidden temp file and only
  published when complete; existing files are never overwritten
  (`report.xlsx` → `report (1).xlsx`).
- **Friendly errors** for encrypted, damaged, empty or non-PDF files; technical
  details go to a log file, never into the UI.
- Dark / light / system theme, remembered preferences, keyboard shortcuts.

### Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+O` | Browse for PDFs |
| `F5` | Analyze |
| `Ctrl+E` | Convert the selected PDF |
| `Ctrl+Shift+E` | Convert all ready PDFs |
| `Esc` | Cancel the running job |
| `Ctrl+F` | Search the preview |
| `Ctrl+,` | Settings |
| `Space` (table list) | Include/exclude the highlighted table |

## Installation

Requires **Python 3.12+**. On Windows, the [python.org installer](https://www.python.org/downloads/)
is recommended (see *Troubleshooting* for the Microsoft Store build).

```bash
git clone https://github.com/CUFFCL/pdf-data-converter.git
cd pdf-data-converter
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
python main.py                    # or: pip install -e .  then  pdf-data-converter
python main.py invoice.pdf        # open PDFs directly
```

1. Drop one or more PDFs on the window (or click **Browse PDF…**).
2. Analysis starts automatically; review the tables and the preview.
3. Untick tables you don't need.
4. Choose **Excel** or **CSV**, an output name and folder.
5. Click **Convert**, then **Open output** / **Open folder**.

By default exports are saved next to the source PDF; use **Change…** to pick
another folder.

## Supported PDF types

| Works well | Limited / not supported |
|---|---|
| Digitally generated PDFs (exported from Word, Excel, accounting, banking or ERP software) | Scanned paper / photographed pages (image-only) — detected and reported, not converted |
| Bordered tables | Tables drawn as images |
| Borderless tables with clear column spacing | Columns separated by very little space (< ~7 pt) |
| Multiple tables per page, many pages | Complex merged-cell layouts may need tidying |
| Owner-password (print/copy-restricted) PDFs | PDFs that require a password to open |

## Limitations

- **No OCR.** Image-only (scanned) PDFs are recognized and you get a clear
  message instead of garbage output. The architecture keeps OCR as a separate
  future module (see *Roadmap*).
- **Multi-line headers** are read as a header plus a first data row.
- **Tables spanning pages** are joined into one table automatically, but only
  with strong evidence (consecutive pages, same layout and columns, repeated or
  missing header, no new heading, consistent value types). When the evidence is
  insufficient they stay separate — use **Join ↑** / **Split** to correct.
- **Ambiguous dates** such as `03/04/2026` stay text unless the same column
  proves the order (e.g. a `13/04/2026` elsewhere) or you pick an order in
  Settings. Ambiguous numbers such as `1,234` follow the same rule.
- Rotated text in tables is ignored; diagonal watermarks are filtered out.

## Privacy & security

- Everything runs locally. There is no network code in the application.
- PDFs are treated as **untrusted input**: they are only parsed (never
  executed), and a malformed page cannot abort the whole document.
- Parsing happens in a separate worker process; a PDF that hangs the parser is
  force-stopped after Cancel, and a parser crash cannot take the app down.
- Cell text that a spreadsheet would run as a formula (`=…`, `@…`, `+cmd…`) is
  stored as literal text in Excel and neutralized with a leading `'` in CSV
  (configurable). Real numbers like `-12.50` are untouched.
- Logs record *what the app did* (file names, counts, timings, errors) — never
  the extracted contents. Only non-sensitive preferences are stored; no recent
  file list is kept.

Log and settings locations (via `platformdirs`):

| OS | Settings | Log |
|---|---|---|
| Windows | `%APPDATA%\PDFDataConverter\` | `%LOCALAPPDATA%\PDFDataConverter\Logs\pdf_data_converter.log` |
| macOS | `~/Library/Application Support/PDFDataConverter/` | `~/Library/Logs/PDFDataConverter/` |
| Linux | `~/.config/PDFDataConverter/` | `~/.local/state/PDFDataConverter/log/` |

Set `PDF_DATA_CONVERTER_HOME` to keep both in one folder (portable/dev use).
**Settings → Open log folder** opens the log directory.

## Development

```bash
pip install -e ".[dev]"      # or: pip install -r requirements-dev.txt && pip install -e .
pytest                       # full suite, incl. worker-process and GUI tests
ruff check src tests scripts main.py
ruff format src tests scripts main.py
mypy
```

- GUI tests (`tests/test_gui.py`, marker `gui`) drive the real window; run
  `pytest -m "not gui"` to skip them. CI runs them under `xvfb` on Linux.
- Test PDFs are generated on the fly by `tests/pdf_factory.py` (reportlab):
  invoices with logos and signatures, borderless statements, charts,
  watermarks, image-only "scans", multi-page tables.
- `python scripts/capture_screenshot.py` launches the app with sample PDFs in
  an isolated profile and saves `assets/screenshot.png`.
- `python scripts/make_samples.py` writes sample PDFs to `examples/`.
- `python scripts/inspect_pdf.py some.pdf` explains every extraction decision
  (all candidates per strategy, accepted/rejected scores, normalized tables,
  Excel column types). Runs in-process, so debugger breakpoints in `core/` hit.
- `python scripts/benchmark_worker.py` compares the worker process with a
  thread-based runner inside the real app.

### Architecture

```
src/pdf_data_converter/
├── app.py                  entry point: logging, settings, window
├── core/                   PDF → tables. No GUI, fully unit-tested
│   ├── models.py           frozen dataclasses: ExtractedTable, AnalysisResult…
│   ├── analyzer.py         opens PDFs, walks pages, stats, error translation
│   ├── extractor.py        per-page pipeline: watermark filter → strategies → normalize
│   ├── table_detector.py   lattice / alignment / text-fallback strategies + scoring
│   ├── alignment.py        whitespace-column detector (pure geometry)
│   ├── normalizer.py       empty rows/cols, ragged rows, headers, duplicates
│   ├── cell_types.py       conservative number/date detection (per column)
│   ├── continuation.py     optional merge of tables continued across pages
│   ├── progress.py         progress updates + cancellation token
│   └── errors.py           user-facing error hierarchy
├── exporters/              tables → files (atomic, never overwrite)
│   ├── base.py             options, request/result models, staging
│   ├── excel_exporter.py
│   └── csv_exporter.py
├── services/               application layer, GUI-independent
│   ├── tasks.py            worker process + event queue (start/poll/cancel)
│   ├── conversion.py       batch analyze/export jobs, output planning
│   ├── session.py          document queue state (batch mode)
│   └── settings.py         persisted preferences
├── gui/                    CustomTkinter views + one controller
│   ├── main_window.py, controller.py, drop_zone.py, file_queue.py,
│   ├── document_panel.py, preview.py, export_panel.py, status_bar.py,
│   └── dialogs.py, theme.py, formatting.py
└── utils/                  paths, validation, logging, opening files
```

### Design decisions

- **Worker process, not thread.** PDF parsing is CPU-bound pure Python. In a
  thread it competes with the Tk loop for the GIL. Measured in the real app
  (`scripts/benchmark_worker.py`): 60 pages 0.63 s (process) vs 1.76 s
  (thread), 250 pages 2.11 s vs 3.21 s, with UI stalls up to 4× longer for the
  thread. A persistent `spawn` worker also allows force-stopping a hung parse
  and isolates crashes. Workers never touch Tk; the GUI drains an event queue
  on its own thread.
- **Own borderless detector.** pdfplumber's generic text strategy turns prose
  into "tables" that split words (`"This qua" | "rterly"`). The alignment
  detector only builds tables from runs of lines with multiple
  whitespace-separated segments, and the fallback is rejected whenever a
  column boundary cuts through a word.
- **No pandas.** Its type inference is exactly the aggressive conversion this
  app avoids (e.g. dropping leading zeros from codes); the data is simple
  rows of strings, and leaving it out keeps the executable much smaller.
- **Conservative typing.** Values become Excel numbers/dates only when the
  column proves the format; CSV always keeps the exact extracted text.
- **Views stay thin.** Widgets call the controller; all decisions live in
  `core/` and `services/`, which are tested without a display.


## Building a Windows executable

```bash
pip install -r requirements-build.txt
pip install --no-deps -e .
pyinstaller packaging/pdf_data_converter.spec --noconfirm
```

The *Windows build* workflow does the same on GitHub: it runs for pull requests that
touch packaging, can be started by hand, and for a `v*` tag it attaches the zipped
executable and its SHA-256 checksum to a **draft** release for review.

Output: `dist/PDFDataConverter.exe` — a single file with no console window.
Distribute `dist/THIRD_PARTY_NOTICES/` alongside it for readable dependency notices.
Build artifacts (`build/`, `dist/`) are git-ignored.

## Troubleshooting

- **Drag & drop does nothing** – the native `tkdnd` library could not be
  loaded (logged as a warning). *Browse PDF…* always works.
- **`Can't find a usable init.tcl` / `tk.tcl`** – the Microsoft Store build of
  Python occasionally fails to read its own Tcl/Tk files. Install Python from
  python.org, or use the packaged `.exe`, which bundles its own Tcl/Tk.
- **"This PDF appears to be scanned or image-based"** – the PDF has no text
  layer. Run it through an OCR tool first (many PDF editors can do this
  locally), then convert the OCR'd PDF.

## Roadmap (V2 ideas)

- Optional local OCR module (e.g. Tesseract/OCRmyPDF) behind a clear opt-in.
- Multi-line header detection and manual header-row selection.
- Page-range selection and per-table renaming (custom sheet names).
- Editable preview (fix a cell before export); manual Split / Join already exists.
- Signed Windows installer and auto-update-free release builds.

## Contributing

Issues and pull requests are welcome. Please:

1. Open an issue first for larger changes.
2. Add tests for new behaviour (core logic must stay testable without a GUI).
3. Run `pytest`, `ruff check`, `ruff format --check` and `mypy` before submitting.
4. Never add network calls or telemetry.

To report a security problem, see [SECURITY.md](SECURITY.md); please do not
open a public issue for it.

## License

**MIT License** — see [LICENSE](LICENSE). © 2026 CUFFCL.

The MIT licence covers the code and content written for this project.
Third-party dependencies keep their own licences; see
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) (including what must
accompany a redistributed `.exe`).
