"""Export options card: format, CSV delimiter, output name/folder and actions."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import customtkinter as ctk

from pdf_data_converter.exporters.base import CsvDelimiter, ExportFormat
from pdf_data_converter.gui import theme

FORMAT_LABELS = {ExportFormat.XLSX: "Excel (.xlsx)", ExportFormat.CSV: "CSV (.csv)"}
DELIMITER_LABELS = {d.label: d for d in CsvDelimiter}


@dataclass(frozen=True, slots=True)
class ExportPanelState:
    export_format: ExportFormat
    delimiter: CsvDelimiter
    output_name: str
    folder_text: str
    planned_text: str
    planned_ok: bool
    name_enabled: bool
    options_enabled: bool
    can_analyze: bool
    can_convert: bool
    can_convert_all: bool
    convert_all_count: int


@dataclass(frozen=True, slots=True)
class ExportPanelCallbacks:
    on_format: Callable[[ExportFormat], None]
    on_delimiter: Callable[[CsvDelimiter], None]
    on_name: Callable[[str], None]
    on_choose_folder: Callable[[], None]
    on_reset_folder: Callable[[], None]
    on_analyze: Callable[[], None]
    on_convert: Callable[[], None]
    on_convert_all: Callable[[], None]


class ExportPanel(ctk.CTkFrame):
    def __init__(
        self, master: tk.Misc, fonts: theme.Fonts, callbacks: ExportPanelCallbacks
    ) -> None:
        super().__init__(master, fg_color=theme.SURFACE, corner_radius=theme.RADIUS)
        self._callbacks = callbacks
        self._syncing = False
        self._applied: ExportPanelState | None = None
        self.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Export", font=fonts.heading).grid(
            row=0, column=0, sticky="w", padx=theme.PAD, pady=(12, 4)
        )
        self._format = ctk.CTkSegmentedButton(
            self, values=list(FORMAT_LABELS.values()), command=self._format_changed, height=32
        )
        self._format.grid(row=1, column=0, sticky="w", padx=(theme.PAD, 8))
        self._format_hint = ctk.CTkLabel(
            self, text="Excel is recommended", font=fonts.small, text_color=theme.MUTED
        )
        self._format_hint.grid(row=2, column=0, sticky="w", padx=theme.PAD)

        self._delimiter = ctk.CTkOptionMenu(
            self,
            values=list(DELIMITER_LABELS),
            width=140,
            height=32,
            command=lambda label: self._callbacks.on_delimiter(DELIMITER_LABELS[label]),
        )
        self._delimiter.grid(row=1, column=1, sticky="w", padx=(0, 8))
        self._delimiter_hint = ctk.CTkLabel(
            self, text="CSV delimiter", font=fonts.small, text_color=theme.MUTED
        )
        self._delimiter_hint.grid(row=2, column=1, sticky="w")

        self._name_var = tk.StringVar()
        self._name_var.trace_add("write", self._name_changed)
        self._name = ctk.CTkEntry(
            self, textvariable=self._name_var, height=32, placeholder_text="Output file name"
        )
        self._name.grid(row=1, column=2, sticky="ew", padx=(0, theme.GAP))
        ctk.CTkLabel(
            self, text="Output name (without extension)", font=fonts.small, text_color=theme.MUTED
        ).grid(row=2, column=2, sticky="w")

        folder_row = ctk.CTkFrame(self, fg_color="transparent")
        folder_row.grid(row=3, column=0, columnspan=4, sticky="ew", padx=theme.PAD, pady=(8, 0))
        folder_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(folder_row, text="Save to:", font=fonts.body_bold).grid(row=0, column=0)
        self._folder = ctk.CTkLabel(folder_row, text="", anchor="w", font=fonts.body)
        self._folder.grid(row=0, column=1, sticky="ew", padx=8)
        self._choose = self._neutral_button(folder_row, "Change…", callbacks.on_choose_folder)
        self._choose.grid(row=0, column=2, padx=(0, 6))
        self._reset = self._neutral_button(folder_row, "Same as PDF", callbacks.on_reset_folder)
        self._reset.grid(row=0, column=3)
        self._planned = ctk.CTkLabel(self, text="", anchor="w", font=fonts.small)
        self._planned.grid(
            row=4, column=0, columnspan=4, sticky="ew", padx=theme.PAD, pady=(0, theme.PAD - 4)
        )

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=1, column=3, rowspan=2, sticky="ne", padx=(0, theme.PAD))
        self._analyze = self._neutral_button(actions, "Analyze", callbacks.on_analyze, width=96)
        self._analyze.grid(row=0, column=0, padx=(0, 8))
        self._convert_all = self._neutral_button(
            actions, "Convert all", callbacks.on_convert_all, width=120
        )
        self._convert_all.grid(row=0, column=1, padx=(0, 8))
        self._convert = ctk.CTkButton(
            actions,
            text="Convert",
            width=160,
            height=36,
            font=fonts.body_bold,
            command=callbacks.on_convert,
        )
        self._convert.grid(row=0, column=2)

    @staticmethod
    def _neutral_button(
        master: tk.Misc, text: str, command: Callable[[], None], width: int = 100
    ) -> ctk.CTkButton:
        return ctk.CTkButton(
            master,
            text=text,
            command=command,
            width=width,
            height=32,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT,
        )

    def _format_changed(self, label: str) -> None:
        if not self._syncing:
            chosen = next(f for f, text in FORMAT_LABELS.items() if text == label)
            self._callbacks.on_format(chosen)

    def _name_changed(self, *_args: object) -> None:
        if not self._syncing:
            self._callbacks.on_name(self._name_var.get())

    def apply(self, state: ExportPanelState) -> None:
        if state == self._applied:
            return  # CTk option menus redraw on every configure; skip no-op updates
        self._applied = state
        self._syncing = True
        try:
            self._format.set(FORMAT_LABELS[state.export_format])
            self._delimiter.set(state.delimiter.label)
            if self._name_var.get() != state.output_name:
                self._name_var.set(state.output_name)
        finally:
            self._syncing = False
        csv_mode = state.export_format is ExportFormat.CSV
        for widget in (self._delimiter, self._delimiter_hint):
            (widget.grid if csv_mode else widget.grid_remove)()
        self._format_hint.configure(
            text="UTF-8 with BOM · opens cleanly in Excel" if csv_mode else "Excel is recommended"
        )
        options = "normal" if state.options_enabled else "disabled"
        for widget in (self._format, self._delimiter, self._choose, self._reset):
            widget.configure(state=options)
        self._name.configure(state="normal" if state.name_enabled else "disabled")
        self._folder.configure(text=state.folder_text)
        self._planned.configure(
            text=state.planned_text,
            text_color=theme.MUTED if state.planned_ok else theme.DANGER,
        )
        target = "Excel" if state.export_format is ExportFormat.XLSX else "CSV"
        self._convert.configure(
            text=f"Convert to {target}", state="normal" if state.can_convert else "disabled"
        )
        self._analyze.configure(state="normal" if state.can_analyze else "disabled")
        count = state.convert_all_count
        all_text = f"Convert all ({count})" if count >= 2 else "Convert all"
        self._convert_all.configure(
            text=all_text, state="normal" if state.can_convert_all else "disabled"
        )

    def update_planned(self, text: str, ok: bool) -> None:
        self._planned.configure(text=text, text_color=theme.MUTED if ok else theme.DANGER)
