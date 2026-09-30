"""End-to-end tests that drive the real window (skipped without a display)."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable, Iterator
from pathlib import Path

import openpyxl
import pytest

from pdf_data_converter.core.errors import ConverterError, InvalidInputError
from pdf_data_converter.exporters.base import ExportFormat
from pdf_data_converter.services.session import DocumentStatus
from pdf_data_converter.services.settings import AppSettings, SettingsStore
from tests import pdf_factory

pytestmark = pytest.mark.gui


def _display_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.destroy()
    return True


if not _display_available():  # pragma: no cover - depends on environment
    pytest.skip("no display available", allow_module_level=True)

from pdf_data_converter.gui.main_window import MainWindow  # noqa: E402


class Harness:
    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.controller = window.controller
        self.errors: list[ConverterError] = []
        window.show_error = self.errors.append  # type: ignore[method-assign]

    def pump_until(self, condition: Callable[[], bool], timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.window.update()
            if condition():
                return
            time.sleep(0.01)
        raise AssertionError("condition not reached in time")

    def idle(self) -> bool:
        return not self.controller.runner.busy


def create_window(store: SettingsStore, settings: AppSettings) -> MainWindow:
    """Create the window; skip (visibly) on a known Tcl bootstrap flake.

    The Microsoft Store build of Python intermittently fails to read its own
    Tcl/Tk library files (``init.tcl``, ``tk.tcl``) when one process creates
    several Tk interpreters. Tk reports this as "Can't find a usable ...". It
    is unrelated to this app and absent from PyInstaller builds (which bundle
    their own Tcl/Tk). Retrying in the same process is unsafe (half-initialized
    interpreter state), so the test is skipped with an explicit reason.
    """
    try:
        return MainWindow(store, settings)
    except tk.TclError as exc:
        if "Can't find a usable" in str(exc):
            pytest.skip(f"Tcl/Tk bootstrap failed in this Python install: {str(exc)[:80]}")
        raise


@pytest.fixture
def app(tmp_path: Path) -> Iterator[Harness]:
    settings = AppSettings(output_dir=str(tmp_path / "out"))
    (tmp_path / "out").mkdir()
    window = create_window(SettingsStore(tmp_path / "settings.json"), settings)
    harness = Harness(window)
    yield harness
    window.controller.shutdown()
    window.destroy()


def test_pdf_to_excel_and_csv(app: Harness, pdfs: dict[str, Path], tmp_path: Path) -> None:
    c = app.controller
    c.add_files([pdfs["multi"]])
    app.pump_until(lambda: app.idle() and c.queue.current.status is DocumentStatus.READY)
    entry = c.queue.current
    assert entry is not None and entry.analysis is not None
    assert len(entry.analysis.tables) == 3

    c.convert()
    app.pump_until(lambda: app.idle() and entry.last_export is not None)
    xlsx = tmp_path / "out" / "multi.xlsx"
    assert entry.last_export.output_path == xlsx
    assert openpyxl.load_workbook(xlsx).sheetnames == ["Data", "Summary"]

    c.set_format(ExportFormat.CSV)
    c.toggle_table(2, False)
    c.convert()
    app.pump_until(lambda: app.idle() and entry.last_export.format is ExportFormat.CSV)
    folder = tmp_path / "out" / "multi_export"
    assert sorted(p.name for p in folder.iterdir()) == [
        "table_001_report_page_001.csv",
        "table_003_page_003.csv",
    ]

    c.set_format(ExportFormat.XLSX)
    c.convert()  # same name again: must not overwrite
    app.pump_until(lambda: app.idle() and entry.last_export.output_path.name == "multi (1).xlsx")
    assert app.errors == []


def test_scanned_and_corrupt_pdfs_fail_gracefully(
    app: Harness, pdfs: dict[str, Path], tmp_path: Path
) -> None:
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"%PDF-1.7\n garbage \n%%EOF")
    c = app.controller
    c.add_files([pdfs["image_only"], corrupt])
    app.pump_until(lambda: app.idle() and not c.queue.pending())
    scanned, broken = c.queue.entries
    assert scanned.status is DocumentStatus.NO_TABLES
    assert scanned.analysis is not None and scanned.analysis.likely_scanned
    assert broken.status is DocumentStatus.FAILED
    assert len(app.errors) == 1  # one friendly dialog, no traceback
    assert "could not be read" in app.errors[0].user_message


def test_ui_stays_responsive_and_cancel_restores_state(app: Harness, tmp_path: Path) -> None:
    big = pdf_factory.long_pdf(tmp_path / "big.pdf", pages=400)
    c = app.controller
    app.pump_until(lambda: c.runner._process is not None and c.runner._process.is_alive())
    gaps: list[float] = []
    last = time.perf_counter()

    def heartbeat() -> None:
        nonlocal last
        now = time.perf_counter()
        gaps.append(now - last)
        last = now
        app.window.after(20, heartbeat)

    app.window.after(20, heartbeat)
    c.add_files([big])
    app.pump_until(lambda: c.runner.busy)
    started = time.monotonic()
    app.pump_until(lambda: time.monotonic() - started > 0.8)
    c.cancel()
    app.pump_until(app.idle, timeout=15)
    entry = c.queue.current
    assert entry is not None
    assert entry.status is DocumentStatus.PENDING
    assert entry.analysis is None
    assert max(gaps) < 0.5, f"UI loop stalled for {max(gaps):.2f}s"


def test_invalid_output_name_blocks_export(
    app: Harness, pdfs: dict[str, Path], tmp_path: Path
) -> None:
    c = app.controller
    c.add_files([pdfs["invoice"]])
    app.pump_until(lambda: app.idle() and c.queue.current.status is DocumentStatus.READY)
    c.set_output_name("bad:name")
    c.convert()
    app.window.update()
    assert isinstance(app.errors[-1], InvalidInputError)
    assert list((tmp_path / "out").iterdir()) == []


def test_settings_dialog_saves_and_persists(app: Harness, tmp_path: Path) -> None:
    from pdf_data_converter.exporters.base import CsvDelimiter
    from pdf_data_converter.gui import dialogs
    from pdf_data_converter.services.settings import ThemeMode

    saved: list[AppSettings] = []
    dialog = dialogs.SettingsDialog(
        app.window, app.window.fonts, app.controller.settings, saved.append, lambda: None
    )
    app.window.update()
    dialog._theme.set("Light")
    dialog._delimiter.set(CsvDelimiter.SEMICOLON.label)
    dialog._merge.deselect()
    dialog._save()
    (updated,) = saved
    assert updated.theme is ThemeMode.LIGHT
    assert updated.csv_delimiter is CsvDelimiter.SEMICOLON
    assert updated.join_continued_tables is False
    app.controller.apply_settings(updated)
    persisted = SettingsStore(tmp_path / "settings.json").load()
    assert persisted.csv_delimiter is CsvDelimiter.SEMICOLON
    assert persisted.theme is ThemeMode.LIGHT


def test_error_dialog_renders_hints(app: Harness) -> None:
    import customtkinter as ctk

    from pdf_data_converter.gui import dialogs

    dialog = dialogs.MessageDialog(
        app.window,
        app.window.fonts,
        "Could not read this PDF",
        "“x.pdf” could not be read.",
        ("The PDF is damaged.", "The file is password protected."),
        extra_action=("Open log folder", lambda: None),
    )
    app.window.update()
    texts = [w.cget("text") for w in dialog.winfo_children() if isinstance(w, ctk.CTkLabel)]
    assert any("Possible causes" in str(t) for t in texts)
    assert not any("Traceback" in str(t) for t in texts)
    dialog.destroy()


def test_continuation_groups_in_the_ui(app: Harness, pdfs: dict[str, Path]) -> None:
    c = app.controller
    c.add_files([pdfs["bank"]])
    app.pump_until(lambda: app.idle() and c.queue.current.status is DocumentStatus.READY)
    entry = c.queue.current
    assert entry is not None and entry.analysis is not None
    assert [t.display_name for t in entry.analysis.tables] == [
        "Transactions",
        "Yearly Summary",
        "Fees",
    ]
    tree = app.window.table_list._tree
    assert tree.set("1", "pages") == "1–11 (11)"
    assert tree.set("1", "table") == "Transactions"

    c.preview_table(1)
    c.split_previewed_table()
    assert len(entry.analysis.tables) == 13
    assert entry.selected_table_ids == set(range(1, 14))  # selection follows the split

    c.preview_table(2)
    c.join_previewed_with_previous()
    assert entry.analysis.tables[0].part_count == 2
    assert len(entry.analysis.tables) == 12

    # Regression: switching from a joined table (extra "Page" column) to a
    # document without analysis used to crash the preview ("Invalid column index").
    c.preview_table(1)
    c.add_files([pdfs["invoice"]])
    app.window.update()
    assert app.errors == []
