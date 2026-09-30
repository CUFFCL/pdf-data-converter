"""Main application window: layout, shortcuts and view-level helpers."""

from __future__ import annotations

import logging
import re
import sys
import tkinter as tk
from importlib import resources
from pathlib import Path
from types import TracebackType

import customtkinter as ctk

from pdf_data_converter import APP_TITLE
from pdf_data_converter.core.errors import ConverterError, unexpected_error
from pdf_data_converter.gui import dialogs, theme
from pdf_data_converter.gui.controller import AppController
from pdf_data_converter.gui.document_panel import DocumentSummary, ReadOnlyText
from pdf_data_converter.gui.drop_zone import DropZone
from pdf_data_converter.gui.export_panel import ExportPanel, ExportPanelCallbacks
from pdf_data_converter.gui.file_queue import FileQueuePanel
from pdf_data_converter.gui.preview import PreviewTable, TableList
from pdf_data_converter.gui.status_bar import StatusBar
from pdf_data_converter.services.settings import AppSettings, SettingsStore, ThemeMode

logger = logging.getLogger(__name__)

DEFAULT_SIZE = (1320, 860)
MIN_SIZE = (1100, 720)
SIDEBAR_WIDTH = 330
_GEOMETRY = re.compile(r"^(\d{3,5})x(\d{3,5})$")


def _load_drag_and_drop(root: tk.Tk) -> bool:
    try:
        from tkinterdnd2 import TkinterDnD

        TkinterDnD._require(root)
    except (ImportError, RuntimeError, tk.TclError):
        logger.warning("Drag and drop unavailable; Browse still works", exc_info=True)
        return False
    return True


class MainWindow(ctk.CTk):
    def __init__(self, store: SettingsStore, settings: AppSettings) -> None:
        ctk.set_appearance_mode(settings.theme.value)
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=theme.BACKGROUND)
        self.title(APP_TITLE)
        self.minsize(*MIN_SIZE)
        self.geometry(self._initial_size(settings.window_geometry))
        self._set_icon()
        dnd = _load_drag_and_drop(self)
        self.fonts = theme.Fonts()
        self.controller = AppController(self, store, settings)
        self._build(dnd)
        self._bind_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.controller.start()

    # ------------------------------------------------------------------ layout
    def _build(self, dnd: bool) -> None:
        c = self.controller
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_header()

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=theme.PAD, pady=(0, theme.GAP))
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        sidebar = ctk.CTkFrame(
            body, fg_color=theme.SURFACE, corner_radius=theme.RADIUS, width=SIDEBAR_WIDTH
        )
        sidebar.grid(row=0, column=0, sticky="nsw", padx=(0, theme.GAP))
        sidebar.grid_propagate(False)
        sidebar.grid_columnconfigure(0, weight=1)
        sidebar.grid_rowconfigure(1, weight=1)
        self.drop_zone = DropZone(sidebar, self.fonts, c.add_files, c.browse, dnd_available=dnd)
        self.drop_zone.grid(
            row=0, column=0, sticky="ew", padx=theme.PAD, pady=(theme.PAD, theme.GAP)
        )
        self.file_queue = FileQueuePanel(sidebar, self.fonts, c.select, c.remove, c.clear)
        self.file_queue.grid(
            row=1, column=0, sticky="nsew", padx=(theme.PAD, 6), pady=(0, theme.PAD)
        )

        main = ctk.CTkFrame(body, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)
        self.summary = DocumentSummary(main, self.fonts)
        self.summary.grid(row=0, column=0, sticky="ew", pady=(0, theme.GAP))
        self._build_tabs(main)
        callbacks = ExportPanelCallbacks(
            on_format=c.set_format,
            on_delimiter=c.set_delimiter,
            on_name=c.set_output_name,
            on_choose_folder=c.choose_output_folder,
            on_reset_folder=c.reset_output_folder,
            on_analyze=c.analyze,
            on_convert=c.convert,
            on_convert_all=c.convert_all,
        )
        self.export_panel = ExportPanel(main, self.fonts, callbacks)
        self.export_panel.grid(row=2, column=0, sticky="ew")

        self.status = StatusBar(self, self.fonts, c.cancel, c.open_output, c.open_output_folder)
        self.status.grid(row=2, column=0, sticky="ew", padx=theme.PAD, pady=(0, theme.PAD))

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=theme.PAD + 4, pady=(theme.PAD, theme.GAP))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text=APP_TITLE, font=self.fonts.title).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkLabel(
            header,
            text="Turn PDF tables into clean Excel or CSV data.",
            font=self.fonts.subtitle,
            text_color=theme.MUTED,
        ).grid(row=1, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="●  Offline · your documents never leave this computer",
            font=self.fonts.small,
            text_color=theme.SUCCESS,
        ).grid(row=0, column=1, rowspan=2, padx=theme.PAD)
        ctk.CTkButton(
            header,
            text="⚙  Settings",
            width=110,
            height=34,
            command=self.open_settings,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT,
        ).grid(row=0, column=2, rowspan=2)

    def _build_tabs(self, master: ctk.CTkFrame) -> None:
        c = self.controller
        tabs = ctk.CTkTabview(
            master,
            fg_color=theme.SURFACE,
            corner_radius=theme.RADIUS,
            segmented_button_selected_color=theme.ACCENT,
        )
        tabs.grid(row=1, column=0, sticky="nsew", pady=(0, theme.GAP))
        tables_tab = tabs.add("Tables & preview")
        pages_tab = tabs.add("Pages")
        details_tab = tabs.add("Details")

        tables_tab.grid_columnconfigure(1, weight=1)
        tables_tab.grid_rowconfigure(0, weight=1)
        self.table_list = TableList(
            tables_tab,
            self.fonts,
            c.toggle_table,
            c.preview_table,
            c.select_all_tables,
            c.split_previewed_table,
            c.join_previewed_with_previous,
        )
        self.table_list.grid(row=0, column=0, sticky="nsw", padx=(4, theme.GAP), pady=4)
        self.preview = PreviewTable(tables_tab, self.fonts)
        self.preview.grid(row=0, column=1, sticky="nsew", padx=(0, 4), pady=4)

        for tab in (pages_tab, details_tab):
            tab.grid_columnconfigure(0, weight=1)
            tab.grid_rowconfigure(0, weight=1)
        self.pages_view = ReadOnlyText(pages_tab, self.fonts.mono)
        self.pages_view.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self.details_view = ReadOnlyText(details_tab, self.fonts.mono)
        self.details_view.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

    def _bind_shortcuts(self) -> None:
        c = self.controller
        bindings = {
            "<Control-o>": c.browse,
            "<F5>": c.analyze,
            "<Control-e>": c.convert,
            "<Control-E>": c.convert_all,  # Ctrl+Shift+E
            "<Escape>": c.cancel,
            "<Control-comma>": self.open_settings,
            "<Control-f>": self.preview.search.focus_set,
        }
        for sequence, action in bindings.items():
            self.bind(sequence, lambda _e, run=action: run())

    # ------------------------------------------------------------------ window chrome
    @staticmethod
    def _initial_size(saved: str | None) -> str:
        if saved and (match := _GEOMETRY.match(saved)):
            width, height = int(match[1]), int(match[2])
            if width >= MIN_SIZE[0] and height >= MIN_SIZE[1]:
                return f"{width}x{height}"
        return f"{DEFAULT_SIZE[0]}x{DEFAULT_SIZE[1]}"

    def saved_geometry(self) -> str:
        """Window size only; restoring positions breaks when monitors change."""
        return str(self.geometry()).split("+", 1)[0]

    def _set_icon(self) -> None:
        folder = resources.files("pdf_data_converter") / "resources"
        try:
            if sys.platform == "win32":
                with resources.as_file(folder / "app.ico") as icon:
                    self.iconbitmap(str(icon))
            else:
                with resources.as_file(folder / "app.png") as icon:
                    self.iconphoto(True, tk.PhotoImage(file=str(icon)))
        except (OSError, tk.TclError):
            logger.warning("Application icon could not be loaded", exc_info=True)

    def apply_theme(self, mode: ThemeMode) -> None:
        ctk.set_appearance_mode(mode.value)

    def _on_close(self) -> None:
        self.controller.shutdown()
        self.destroy()

    # ------------------------------------------------------------------ dialogs
    def ask_open_pdfs(self) -> list[Path]:
        return dialogs.ask_open_pdfs(self)

    def ask_directory(self, initial: Path | None) -> Path | None:
        return dialogs.ask_directory(self, initial)

    def show_error(self, error: ConverterError) -> None:
        dialogs.show_error(self, self.fonts, error, self.controller.open_log_folder)

    def open_settings(self) -> None:
        dialogs.SettingsDialog(
            self,
            self.fonts,
            self.controller.settings,
            self.controller.apply_settings,
            self.controller.open_log_folder,
        )

    def report_callback_exception(
        self, exc: type[BaseException], val: BaseException, tb: TracebackType | None
    ) -> None:
        """Tk callback errors: full details to the log, a friendly dialog to the user."""
        logger.error("Unhandled error in UI callback", exc_info=(exc, val, tb))
        self.show_error(unexpected_error())
