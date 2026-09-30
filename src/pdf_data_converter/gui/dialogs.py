"""Modal dialogs: friendly messages (never tracebacks) and the Settings dialog."""

from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from pdf_data_converter.core.cell_types import DateOrder
from pdf_data_converter.core.errors import ConverterError
from pdf_data_converter.exporters.base import CsvDelimiter, CsvEncoding
from pdf_data_converter.gui import theme
from pdf_data_converter.services.settings import AppSettings, ThemeMode

logger = logging.getLogger(__name__)

DATE_ORDER_LABELS = {
    DateOrder.KEEP_TEXT: "Keep as text (safest)",
    DateOrder.DAY_FIRST: "Day first (DD/MM/YYYY)",
    DateOrder.MONTH_FIRST: "Month first (MM/DD/YYYY)",
}


def ask_open_pdfs(parent: tk.Misc) -> list[Path]:
    names = filedialog.askopenfilenames(
        parent=parent, title="Choose PDF files", filetypes=[("PDF files", "*.pdf *.PDF")]
    )
    return [Path(name) for name in names]


def ask_directory(parent: tk.Misc, initial: Path | None) -> Path | None:
    name = filedialog.askdirectory(
        parent=parent,
        title="Choose output folder",
        initialdir=str(initial) if initial else None,
        mustexist=True,
    )
    return Path(name) if name else None


class _ModalDialog(ctk.CTkToplevel):
    def __init__(self, parent: ctk.CTk, title: str, width: int, height: int) -> None:
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.configure(fg_color=theme.SURFACE)
        self.transient(parent)
        parent.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 3
        self.geometry(f"{width}x{height}+{max(x, 0)}+{max(y, 0)}")
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Escape>", lambda _e: self.destroy())
        # CTkToplevel may open behind its parent on Windows; activate after mapping.
        self.after(120, self._activate)

    def _activate(self) -> None:
        if not self.winfo_exists():
            return
        self.lift()
        self.focus_force()
        try:
            self.grab_set()
        except tk.TclError:  # another grab is active; the dialog stays usable
            logger.debug("Could not grab focus for dialog", exc_info=True)


class MessageDialog(_ModalDialog):
    def __init__(
        self,
        parent: ctk.CTk,
        fonts: theme.Fonts,
        title: str,
        message: str,
        hints: Sequence[str] = (),
        *,
        extra_action: tuple[str, Callable[[], None]] | None = None,
    ) -> None:
        height = 190 + 22 * len(hints) + (18 if len(message) > 70 else 0)
        super().__init__(parent, title, 480, min(height, 560))
        self.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self, text="✕", font=fonts.icon, text_color=theme.DANGER, width=48).grid(
            row=0, column=0, rowspan=2, padx=(theme.PAD, 4), pady=theme.PAD, sticky="n"
        )
        ctk.CTkLabel(self, text=title, font=fonts.heading, anchor="w").grid(
            row=0, column=1, sticky="w", padx=(0, theme.PAD), pady=(theme.PAD, 2)
        )
        body = message
        if hints:
            body += "\n\nPossible causes:\n" + "\n".join(f"•  {hint}" for hint in hints)
        ctk.CTkLabel(
            self, text=body, font=fonts.body, justify="left", anchor="w", wraplength=380
        ).grid(row=1, column=1, sticky="nw", padx=(0, theme.PAD))
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=2, column=0, columnspan=2, sticky="e", padx=theme.PAD, pady=theme.PAD)
        if extra_action is not None:
            label, action = extra_action
            ctk.CTkButton(
                buttons,
                text=label,
                command=action,
                width=130,
                fg_color=theme.NEUTRAL_BUTTON,
                hover_color=theme.NEUTRAL_BUTTON_HOVER,
                text_color=theme.TEXT,
            ).grid(row=0, column=0, padx=(0, 8))
        ok = ctk.CTkButton(buttons, text="OK", width=90, command=self.destroy)
        ok.grid(row=0, column=1)
        self.bind("<Return>", lambda _e: self.destroy())
        self.grid_rowconfigure(1, weight=1)


def show_error(
    parent: ctk.CTk,
    fonts: theme.Fonts,
    error: ConverterError,
    on_open_logs: Callable[[], None] | None = None,
) -> None:
    MessageDialog(
        parent,
        fonts,
        error.title,
        error.user_message,
        error.hints,
        extra_action=("Open log folder", on_open_logs) if on_open_logs else None,
    )


class SettingsDialog(_ModalDialog):
    def __init__(
        self,
        parent: ctk.CTk,
        fonts: theme.Fonts,
        settings: AppSettings,
        on_save: Callable[[AppSettings], None],
        on_open_logs: Callable[[], None],
    ) -> None:
        super().__init__(parent, "Settings", 520, 640)
        self._settings = settings
        self._on_save = on_save
        self._fonts = fonts
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew", padx=theme.PAD, pady=(theme.PAD, 0))
        body.grid_columnconfigure(1, weight=1)
        self._row = 0

        self._section(body, "Appearance")
        self._theme = self._option(
            body, "Theme", [m.value for m in ThemeMode], settings.theme.value
        )

        self._section(body, "CSV")
        self._delimiter = self._option(
            body, "Delimiter", [d.label for d in CsvDelimiter], settings.csv_delimiter.label
        )
        self._encoding = self._option(
            body, "Encoding", [e.label for e in CsvEncoding], settings.csv_encoding.label
        )
        self._protect = self._switch(
            body, "Neutralize formula-like cells (=, +, -, @)", settings.csv_protect_formulas
        )

        self._section(body, "Excel")
        self._autosize = self._switch(body, "Auto-size columns", settings.excel_autosize)
        self._freeze = self._switch(body, "Freeze header row", settings.excel_freeze_header)
        self._filters = self._switch(body, "Enable filters", settings.excel_auto_filter)
        self._convert = self._switch(
            body, "Store numbers and dates as real values", settings.excel_convert_values
        )
        self._summary = self._switch(body, "Add a Summary sheet", settings.excel_summary_sheet)
        self._dates = self._option(
            body,
            "Ambiguous dates",
            list(DATE_ORDER_LABELS.values()),
            DATE_ORDER_LABELS[settings.date_order],
        )

        self._section(body, "Analysis")
        self._auto = self._switch(
            body, "Analyze PDFs as soon as they are added", settings.analyze_on_add
        )
        self._merge = self._switch(
            body,
            "Join tables that continue on the next page (recommended)",
            settings.join_continued_tables,
        )

        self._section(body, "Export")
        self._open = self._switch(body, "Open output after conversion", settings.open_after_export)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=1, column=0, sticky="ew", padx=theme.PAD, pady=theme.PAD)
        buttons.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(
            buttons,
            text="Open log folder",
            command=on_open_logs,
            width=130,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT,
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            buttons,
            text="Cancel",
            command=self.destroy,
            width=90,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT,
        ).grid(row=0, column=1, padx=8)
        ctk.CTkButton(buttons, text="Save", command=self._save, width=90).grid(row=0, column=2)

    def _section(self, master: tk.Misc, title: str) -> None:
        pady = (4, 4) if self._row == 0 else (16, 4)
        ctk.CTkLabel(master, text=title, font=self._fonts.heading).grid(
            row=self._row, column=0, columnspan=2, sticky="w", pady=pady
        )
        self._row += 1

    def _option(
        self, master: tk.Misc, label: str, values: list[str], current: str
    ) -> ctk.CTkOptionMenu:
        ctk.CTkLabel(master, text=label, font=self._fonts.body).grid(
            row=self._row, column=0, sticky="w", pady=4
        )
        menu = ctk.CTkOptionMenu(master, values=values, width=230)
        menu.set(current)
        menu.grid(row=self._row, column=1, sticky="e", pady=4)
        self._row += 1
        return menu

    def _switch(self, master: tk.Misc, label: str, value: bool) -> ctk.CTkSwitch:
        switch = ctk.CTkSwitch(master, text=label, font=self._fonts.body)
        if value:
            switch.select()
        switch.grid(row=self._row, column=0, columnspan=2, sticky="w", pady=4)
        self._row += 1
        return switch

    def _save(self) -> None:
        by_label = {d.label: d for d in CsvDelimiter}
        encodings = {e.label: e for e in CsvEncoding}
        dates = {label: order for order, label in DATE_ORDER_LABELS.items()}
        updated = replace(
            self._settings,
            theme=ThemeMode(self._theme.get()),
            csv_delimiter=by_label[self._delimiter.get()],
            csv_encoding=encodings[self._encoding.get()],
            csv_protect_formulas=bool(self._protect.get()),
            excel_autosize=bool(self._autosize.get()),
            excel_freeze_header=bool(self._freeze.get()),
            excel_auto_filter=bool(self._filters.get()),
            excel_convert_values=bool(self._convert.get()),
            excel_summary_sheet=bool(self._summary.get()),
            date_order=dates[self._dates.get()],
            analyze_on_add=bool(self._auto.get()),
            join_continued_tables=bool(self._merge.get()),
            open_after_export=bool(self._open.get()),
        )
        self.destroy()
        self._on_save(updated)
