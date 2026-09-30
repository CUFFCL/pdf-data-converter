"""Bottom bar: status message, progress bar, Cancel and Open buttons."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

import customtkinter as ctk

from pdf_data_converter.core.progress import ProgressUpdate
from pdf_data_converter.gui import theme


class StatusBar(ctk.CTkFrame):
    def __init__(
        self,
        master: tk.Misc,
        fonts: theme.Fonts,
        on_cancel: Callable[[], None],
        on_open_output: Callable[[], None],
        on_open_folder: Callable[[], None],
    ) -> None:
        super().__init__(master, fg_color=theme.SURFACE, corner_radius=theme.RADIUS)
        self.grid_columnconfigure(0, weight=1)
        text_row = ctk.CTkFrame(self, fg_color="transparent")
        text_row.grid(row=0, column=0, sticky="ew", padx=theme.PAD, pady=(10, 0))
        self._message = ctk.CTkLabel(text_row, text="Ready", font=fonts.body_bold, anchor="w")
        self._message.pack(side="left")
        self._detail = ctk.CTkLabel(
            text_row, text="", font=fonts.small, text_color=theme.MUTED, anchor="w"
        )
        self._detail.pack(side="left", padx=(12, 0))
        self._progress = ctk.CTkProgressBar(self, height=8)
        self._progress.grid(row=1, column=0, sticky="ew", padx=theme.PAD, pady=(6, 12))
        self._progress.set(0)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=0, column=1, rowspan=2, padx=theme.PAD)
        self._cancel = self._neutral(buttons, "Cancel", on_cancel)
        self._cancel.grid(row=0, column=0, padx=(0, 8))
        self._open_output = self._neutral(buttons, "Open output", on_open_output)
        self._open_output.grid(row=0, column=1, padx=(0, 8))
        self._open_folder = self._neutral(buttons, "Open folder", on_open_folder)
        self._open_folder.grid(row=0, column=2)
        self._busy = True
        self.set_busy(False)

    @staticmethod
    def _neutral(master: tk.Misc, text: str, command: Callable[[], None]) -> ctk.CTkButton:
        return ctk.CTkButton(
            master,
            text=text,
            width=110,
            height=32,
            command=command,
            fg_color=theme.NEUTRAL_BUTTON,
            hover_color=theme.NEUTRAL_BUTTON_HOVER,
            text_color=theme.TEXT,
        )

    def set_busy(self, busy: bool) -> None:
        if busy == self._busy:
            return
        self._busy = busy
        self._cancel.configure(
            state="normal" if busy else "disabled",
            fg_color=theme.DANGER if busy else theme.NEUTRAL_BUTTON,
            hover_color=("#991b1b", "#ef4444") if busy else theme.NEUTRAL_BUTTON_HOVER,
            text_color=("#ffffff", "#ffffff") if busy else theme.TEXT,
        )
        if busy:
            self._progress.configure(mode="indeterminate")
            self._progress.start()
        else:
            self._progress.stop()
            self._progress.configure(mode="determinate")

    def show_progress(self, update: ProgressUpdate) -> None:
        self._message.configure(text=update.phase, text_color=theme.TEXT)
        self._detail.configure(text=update.detail)
        fraction = update.fraction
        if fraction is not None:
            if self._progress.cget("mode") != "determinate":
                self._progress.stop()
                self._progress.configure(mode="determinate")
            self._progress.set(fraction)

    def show_message(
        self,
        text: str,
        detail: str = "",
        *,
        color: theme.Color = theme.TEXT,
        progress: float | None = None,
    ) -> None:
        self._message.configure(text=text, text_color=color)
        self._detail.configure(text=detail)
        if progress is not None and not self._busy:
            self._progress.set(progress)

    def set_open_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self._open_output.configure(state=state)
        self._open_folder.configure(state=state)

    def set_cancel_enabled(self, enabled: bool) -> None:
        self._cancel.configure(state="normal" if enabled else "disabled")
